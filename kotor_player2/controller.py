"""One game-control owner, optional Player2 decisions, deterministic intent execution."""
from concurrent.futures import ThreadPoolExecutor
import copy
import queue
import threading
import time

from .engine import GameBridge, say
from .persona import INTRODUCTION, resolve_creation
from .player2 import EMBED_MODEL, Player2Client, Player2Error, validate_decision
from .recall import VectorIndex, remember_for, unit
from .record import Record
from .witness import Witness


def new_chat_lines(previous,current):
    for count in range(min(len(previous),len(current)),0,-1):
        if previous[-count:]==current[:count]:
            return current[count:]
    return current if previous else []


class Controller:
    def __init__(self,root,profile,*,bridge=None,client_factory=Player2Client):
        self.profile=profile
        self.bridge=bridge or GameBridge(root,profile)
        self.client_factory=client_factory
        self.queue=queue.Queue(maxsize=24)
        self.lock=threading.RLock()
        self.stop_event=threading.Event()
        self.executor=ThreadPoolExecutor(max_workers=1,thread_name_prefix='player2-text')
        self.pending=None
        self.epoch=0
        self.intent=dict(kind='wait',target_id=None,skill=None)
        self.previous_chat=[]
        self.last_observe=self.last_chat=self.last_think=0
        self.health_executor=ThreadPoolExecutor(max_workers=1,thread_name_prefix='player2-health')
        self.health_pending=None
        self.last_health=float('-inf')
        # Memory: the record of the journey, opened on first use beside the profile.
        self.record=None
        self.witness=None
        self.vector_index=VectorIndex()
        self.memory_executor=ThreadPoolExecutor(max_workers=1,thread_name_prefix='player2-memory')
        self.index_pending=None
        self.last_index=0
        self.last_recalled=0
        self.state=dict(mode='off',autonomy=False,busy=False,connected=False,player2='Not checked yet.',memory='Nothing remembered yet.',
                        last_action='Not connected; the existing demo is untouched.',error='',context={})
        self.thread=threading.Thread(target=self.run,name='companion-control',daemon=True)

    def start(self):
        self.thread.start()

    def snapshot(self):
        with self.lock:
            result=copy.deepcopy(self.state)
        result['profile']=self.profile.snapshot()
        return result

    def submit(self,verb,payload=None):
        if verb not in ('configure','mode','connect','chat','autonomy','create'):
            raise ValueError('Unknown companion action.')
        self.queue.put_nowait((verb,payload))

    def _set(self,**changes):
        with self.lock:
            self.state.update(changes)

    def _chat(self,message):
        if self.state['mode']!='player2':
            raise ValueError('Select Player2 control before sending a message.')
        if self.pending:
            raise ValueError('The companion is still answering the previous message.')
        if not isinstance(message,str) or not 1<=len(message.strip())<=2000:
            raise ValueError('Message must contain 1-2000 characters.')
        profile=self.profile.snapshot()
        client=self.client_factory(profile['game_client_id'])
        context=copy.deepcopy(self.state['context'])
        context['custom_skill_controls_available']=bool(profile['actual_build'] and
            profile['actual_build'].get('custom_skills_supported'))
        future=self.executor.submit(self._think,client,profile,message,context)
        self.pending=(future,self.epoch,message)
        self.last_think=time.monotonic()
        self._set(busy=True,error='')

    # Memory

    def _memory(self):
        """The companion's record of the journey, opened on first use beside its profile."""
        with self.lock:
            if self.record is None:
                path=self.profile.path
                self.record=Record(path.with_name(path.stem+'.record.sqlite'))
                self.witness=Witness(self.record,self.profile.snapshot()['name'])
            return self.record

    def close_memory(self):
        with self.lock:
            if self.record is not None:
                self.record.close()
                self.record=self.witness=None
                self.vector_index=VectorIndex()

    def _retire_memory(self):
        """A new person starts with no memories. The old record is set aside, never deleted."""
        self.close_memory()
        path=self.profile.path.with_name(self.profile.path.stem+'.record.sqlite')
        if path.exists():
            path.rename(path.with_name(path.stem+'-retired-'+time.strftime('%Y%m%dT%H%M%S')+'.sqlite'))

    def _memory_line(self):
        count=self.record.count() if self.record is not None else 0
        if not count:
            return 'Nothing remembered yet.'
        hours=(self.record.last_played or 0)/3600.0
        line=f'Remembers {count} things'+(f' over {hours:.1f} hours of play.' if hours>=0.1 else '.')
        return line+(f' The last reply drew on {self.last_recalled} of them.' if self.last_recalled else '')

    def _witness(self,context):
        """Write what just happened into the record. A memory fault never stops the companion."""
        host=getattr(self.bridge,'last_host_state',None)
        if not host or not context.get('connected'):
            return
        try:
            self._memory()
            own=(context.get('own') or {}).get('id')
            if self.witness.see(host,getattr(self.bridge,'last_place',None),own_id=own):
                self._set(memory=self._memory_line())
        except Exception as error:
            self._set(memory='Memory could not be written: '+str(error)[:160])

    def _think(self,client,profile,message,context):
        """Off the game loop: gather what bears on the message from memory, then ask for the reply."""
        memory=None
        try:
            record=self._memory()
            if record.count():
                mode=profile.get('long_memory','full')
                now=record.last_played or 0
                try:
                    memory=remember_for(record,message,now,mode=mode,embed=client.embed if mode=='full' else None,
                                        model=EMBED_MODEL,index=self.vector_index)
                except (Player2Error,AttributeError):
                    # Meaning search needs Player2; words alone still work without it.
                    memory=remember_for(record,message,now,mode='keyword' if mode=='full' else mode)
        except Exception as error:
            self._set(memory='Memory was unavailable for this reply: '+str(error)[:160])
            memory=None
        if memory is None:
            return client.decide(profile,message,context)
        self.last_recalled=len(memory['recalled'])
        return client.decide(profile,message,context,memory=memory)

    def _remember_turn(self,message,decision):
        """What was said goes into the record word for word, with what the companion noted."""
        try:
            record=self._memory()
            module=self.state['context'].get('module') or ''
            area=(getattr(self.bridge,'last_place',None) or {}).get('areaName') or ''
            if not message.startswith('['):
                record.append('said_player','"'+message[:900]+'"',how='told',module=module,area=area)
            record.append('said_self','"'+decision['reply']+'"',how='said',module=module,area=area)
            for fact in decision['remember']:
                record.append('noted',fact,how='concluded',module=module,area=area)
            self._set(memory=self._memory_line())
        except Exception as error:
            self._set(memory='Memory could not be written: '+str(error)[:160])

    def _index(self,now):
        """Keep the search-by-meaning index up with the record, a batch at a time, in the background."""
        if self.index_pending and self.index_pending.done():
            future,self.index_pending=self.index_pending,None
            try:
                future.result()
            except Exception as error:
                self._set(memory='Memory search by meaning is unavailable: '+str(error)[:120])
        if (self.index_pending or self.record is None or self.state['mode']!='player2' or now-self.last_index<20):
            return
        profile=self.profile.snapshot()
        if profile.get('long_memory','full')!='full' or not profile['game_client_id']:
            return
        self.last_index=now
        client=self.client_factory(profile['game_client_id'])
        self.index_pending=self.memory_executor.submit(self._index_batch,client,self.record)

    @staticmethod
    def _index_batch(client,record):
        waiting=record.without_vectors(EMBED_MODEL,64)
        if not waiting:
            return 0
        vectors=client.embed([w['text'] for w in waiting])
        record.store_vectors(EMBED_MODEL,len(vectors[0]),{w['id']:unit(v).tobytes() for w,v in zip(waiting,vectors)})
        return len(waiting)

    def _create(self,choices):
        """Write the character sheet: resolve anything left to chance, then ask Player2 in the background."""
        if self.pending:
            raise ValueError('Wait for the current answer before creating a character.')
        seed=resolve_creation(choices if choices is not None else {})
        profile=self.profile.snapshot()
        note=''
        if profile['actual_build']:
            # The body already exists in the game: its name, class and gender are fixed.
            seed.update(name=profile['name'],class_name=profile['build']['class_name'],gender=profile['build']['gender'])
            note=' They already exist in the game, so their name, class and gender were kept.'
        else:
            changes=dict(build=dict(profile['build'],class_name=seed['class_name'],gender=seed['gender']))
            if seed['name']:
                changes['name']=seed['name']
            self.profile.configure(changes)
        client=self.client_factory(profile['game_client_id'])
        future=self.executor.submit(client.create_sheet,seed)
        self.epoch+=1
        self.pending=(future,self.epoch,('create',seed,note))
        self.last_think=time.monotonic()
        self._set(busy=True,error='',last_action='Writing the character. This takes a few seconds.')

    def _finish_creation(self,future,epoch,seed,note):
        if epoch!=self.epoch:
            self._set(last_action='Discarded a character written before the settings changed.')
            return
        sheet=future.result()
        if not note:
            self._retire_memory()  # a new person, so a new record; the old one is kept on disk
        profile=self.profile.set_sheet(sheet)
        self.epoch+=1
        self._set(error='',last_action=profile['name']+' has been written: a '+seed['gender']+' '+seed['class_name']+
                  ' from '+profile['sheet']['identity']['homeworld']+'.'+note)

    def _maybe_introduce(self,context,now):
        """Development behaviour: they introduce themselves as soon as they stand beside the player.
        (The shipped game will hold this until the Taris hideout.) Paced like any unprompted speech,
        so a failing backend is not asked again every second."""
        if (self.state['mode']!='player2' or self.pending or not context.get('connected') or
            not context.get('actions_allowed') or now-self.last_think<30):
            return
        profile=self.profile.snapshot()
        if profile.get('sheet') and not profile.get('introduced'):
            self._chat(INTRODUCTION)

    def _finish(self):
        if not self.pending or not self.pending[0].done():
            return
        future,epoch,message=self.pending
        self.pending=None
        self._set(busy=False)
        if isinstance(message,tuple):
            self._finish_creation(future,epoch,message[1],message[2])
            return
        if epoch!=self.epoch or self.state['mode']!='player2':
            self._set(last_action='Discarded a stale decision after control/settings changed.')
            return
        decision=validate_decision(future.result())
        self.profile.record_turn(message,decision['reply'],decision['remember'],decision['build'])
        if message==INTRODUCTION:
            self.profile.mark_introduced()
        self._remember_turn(message,decision)
        intent=decision['intent']
        if intent['kind']!='keep':
            self.intent=intent
        action='Conversation only.'
        if self.bridge.guest and intent['kind']!='keep':
            action=self.bridge.intent(intent)
        elif not self.bridge.guest:
            action='Preferences and conversation saved; companion not connected yet.'
        if decision['build'] and self.profile.snapshot()['actual_build']:
            action+=' Build preferences updated for future choices; no class respec was performed.'
        self._set(last_action=action,error='')
        if self.bridge.guest:
            say(self.bridge.guest,decision['reply'])

    def _handle(self,verb,payload):
        if verb=='configure':
            self.profile.configure(payload)
            self.epoch+=1
            self._set(last_action='Personality/build settings saved privately.',error='')
        elif verb=='mode':
            if payload not in ('off','scripted','player2'):
                raise ValueError('Invalid controller mode.')
            self.epoch+=1
            self._set(mode=payload,error='',last_action='Control mode: '+payload)
            self.intent=dict(kind='follow' if payload=='scripted' else 'wait',target_id=None,skill=None)
            if self.bridge.guest:
                self.bridge.guest.cmd('coopcancel')
        elif verb=='autonomy':
            if type(payload) is not bool:
                raise ValueError('Autonomy must be true or false.')
            self._set(autonomy=payload,error='')
        elif verb=='connect':
            if self.pending:
                raise ValueError('Wait for the current answer before connecting the character.')
            action=self.bridge.join()
            self._set(last_action=action,error='')
            if self.bridge.guest:
                self.previous_chat=self.bridge.guest.cmd('coopchat 30').get('output',[])
        elif verb=='chat':
            self._chat(payload)
        elif verb=='create':
            self._create(payload)

    def tick(self):
        try:
            verb,payload=self.queue.get_nowait()
        except queue.Empty:
            pass
        else:
            self._handle(verb,payload)
        self._finish()
        now=time.monotonic()
        self._heartbeat(now)
        self._index(now)
        if self.bridge.host and self.bridge.guest and now-self.last_observe>1:
            context=self.bridge.observe()
            self._set(context=context,connected=context.get('connected',False))
            self.last_observe=now
            # The companion never holds up an area exit, whatever mode it is in.
            if self.bridge.ready():
                self._set(last_action='Voted ready for the area exit.')
            if self.state['mode']!='off' and self.intent['kind']=='follow':
                self.bridge.follow()
            self._witness(context)
            self._maybe_introduce(context,now)
        if self.bridge.guest and now-self.last_chat>2:
            lines=self.bridge.guest.cmd('coopchat 30').get('output',[])
            fresh=new_chat_lines(self.previous_chat,lines)
            self.previous_chat=lines
            self.last_chat=now
            # Engine chat has no stable message IDs. Only host lines are input;
            # own replies cannot feed back into another completion.
            text='\n'.join(x.partition(': ')[2] for x in fresh if x.startswith('HostPlayer: '))
            if text and self.state['mode']=='player2' and not self.pending:
                self._chat(text[:2000])
        if (self.state['mode']=='player2' and self.state['autonomy'] and not self.pending and
            self.state['context'].get('actions_allowed') and now-self.last_think>=30):
            self._chat('[World observation, not a new player command] Choose a useful next intent from the observed state, or keep the current one. Speak only if you have something useful to say.')

    def _heartbeat(self,now):
        """Ping Player2 every 60 s while Player2 mode is on, off the game-control loop."""
        if self.health_pending and self.health_pending.done():
            future,self.health_pending=self.health_pending,None
            try:
                self._set(player2='Player2 app '+future.result()+' reachable.')
            except Exception as error:
                self._set(player2=str(error))
        if self.state['mode']!='player2' or self.health_pending or now-self.last_health<60:
            return
        game_id=self.profile.snapshot()['game_client_id']
        if not game_id:
            self._set(player2='No Game Client ID saved.')
            return
        self.last_health=now
        self.health_pending=self.health_executor.submit(lambda:self.client_factory(game_id).health())

    def run(self):
        while not self.stop_event.wait(0.15):
            try:
                self.tick()
            except Exception as error:
                self._set(error=str(error),autonomy=False)
                # Failure must not be replaced by invented AI dialogue.
        self.bridge.close()
        self.executor.shutdown(wait=False,cancel_futures=True)
        self.health_executor.shutdown(wait=False,cancel_futures=True)
        self.memory_executor.shutdown(wait=False,cancel_futures=True)
        self.close_memory()

    def stop(self):
        self.stop_event.set()
        if self.thread.is_alive():
            self.thread.join(timeout=12)
