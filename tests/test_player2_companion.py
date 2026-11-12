import copy
from concurrent.futures import Future
import io
import json
from pathlib import Path
import tempfile
import threading
import unittest
from urllib.error import HTTPError
from urllib.request import Request,urlopen

from kotor_player2.controller import Controller,new_chat_lines
from kotor_player2.engine import ENGINE_SHA256,GameBridge,engine_set,say,verify_engine
from kotor_player2.player2 import Player2Client,Player2Error,validate_decision
from kotor_player2.profile import ProfileStore
from kotor_player2.server import make_server

GAME_ID='12345678-1234-4234-8234-123456789abc'


def private_temp():
    root=Path(__file__).resolve().parents[1]/'local/unit-tests'
    root.mkdir(parents=True,exist_ok=True)
    value=tempfile.TemporaryDirectory(dir=root)
    if not Path(value.name).resolve().is_relative_to(root.resolve()):
        raise RuntimeError('Unexpected temporary test path.')
    return value


def decision(kind='follow',target=None,skill=None):
    return dict(reply='I will stay nearby.',intent=dict(kind=kind,target_id=target,skill=skill),
                build=None,remember=['The player prefers careful exploration.'])


class StubGuest:
    def __init__(self): self.commands=[]
    def cmd(self,command):
        self.commands.append(command)
        return dict(ok=True,output=[])


class StubBridge:
    def __init__(self): self.host=self.guest=None;self.applied=[]
    def intent(self,intent):self.applied.append(intent);return 'queued'
    def close(self):pass


class ProfileTests(unittest.TestCase):
    def setUp(self):
        self.temp=private_temp()
        self.path=Path(self.temp.name)/'profile.json'
        self.store=ProfileStore(self.path)
    def tearDown(self):self.temp.cleanup()

    def test_personality_build_and_memories_survive_reload(self):
        self.store.configure(dict(personality='An independent and witty mechanic.',game_client_id=GAME_ID))
        build=dict(class_name='scoundrel',gender='male',skill_priority=['security','repair'])
        self.store.record_turn('Focus on locks.','Agreed.',['We value locked-door access.'],build)
        reloaded=ProfileStore(self.path).snapshot()
        self.assertEqual(reloaded['build'],build)
        self.assertEqual(reloaded['memories'],['We value locked-door access.'])
        self.assertEqual(reloaded['personality'],'An independent and witty mechanic.')

    def test_invalid_build_does_not_change_existing_profile(self):
        before=self.store.snapshot()
        with self.assertRaises(ValueError):
            self.store.configure(dict(build=dict(class_name='sithlord',gender='male',skill_priority=['repair'])))
        self.assertEqual(self.store.snapshot(),before)

    def test_saved_identity_cannot_silently_be_replaced(self):
        self.store.record_actual(dict(class_name='scout'))
        with self.assertRaises(ValueError):self.store.configure(dict(name='AnotherPerson'))

    def test_profile_name_cannot_escape_private_directory(self):
        for name in ('../outside','x;quit','two words',''):
            with self.subTest(name=name),self.assertRaises(ValueError):self.store.configure(dict(name=name))

    def test_history_and_memory_are_bounded(self):
        for number in range(40):self.store.record_turn(str(number),'reply',[str(number)])
        state=self.store.snapshot()
        self.assertEqual(len(state['history']),30)
        self.assertEqual(len(state['memories']),24)


class DecisionTests(unittest.TestCase):
    def test_supported_decision_passes(self):self.assertEqual(validate_decision(decision()),decision())
    def test_raw_console_field_is_rejected(self):
        value=decision();value['console']='quit'
        with self.assertRaises(ValueError):validate_decision(value)
    def test_unknown_action_is_rejected(self):
        with self.assertRaises(ValueError):validate_decision(decision('console'))
    def test_target_cannot_inject_a_command(self):
        with self.assertRaises(ValueError):validate_decision(decision('attack','1;quit'))
    def test_boolean_target_is_not_an_integer_id(self):
        with self.assertRaises(ValueError):validate_decision(decision('attack',True))
    def test_targeted_action_requires_a_target(self):
        with self.assertRaises(ValueError):validate_decision(decision('interact'))
    def test_unsupported_guest_skill_is_rejected(self):
        with self.assertRaises(ValueError):validate_decision(decision('use_skill',2,'persuade'))


class BackendTests(unittest.TestCase):
    def test_exact_game_attribution_and_structured_contract(self):
        class Opener:
            def open(self,request,timeout):
                self.request=request
                raw=json.dumps({'choices':[{'message':{'content':json.dumps(decision())}}]}).encode()
                return io.BytesIO(raw)
        with private_temp() as temp:
            profile=ProfileStore(Path(temp)/'p.json').snapshot()
            opener=Opener()
            result=Player2Client(GAME_ID,opener=opener).decide(profile,'Follow me.',dict(connected=False))
        headers=dict((k.lower(),v) for k,v in opener.request.header_items())
        self.assertEqual(headers['player2-game-key'],GAME_ID)
        self.assertEqual(headers['player2-resource'],'companion-intent')
        self.assertTrue(opener.request.full_url.startswith('http://127.0.0.1:'))
        payload=json.loads(opener.request.data)
        self.assertEqual(payload['response_format']['type'],'json_object')
        self.assertFalse(payload['stream'])
        self.assertEqual(result['intent']['kind'],'follow')

    def test_missing_game_id_does_not_make_an_unattributed_call(self):
        with self.assertRaises(Player2Error):Player2Client('')

    def test_credit_failure_is_reported_without_fake_reply(self):
        class Opener:
            def open(self,*args,**kwargs):raise HTTPError('local',402,'payment',{},None)
        with private_temp() as temp:
            profile=ProfileStore(Path(temp)/'p.json').snapshot()
            with self.assertRaisesRegex(Player2Error,'insufficient credits'):
                Player2Client(GAME_ID,opener=Opener()).decide(profile,'Hello',{})


class EngineBoundaryTests(unittest.TestCase):
    def bridge(self,context):
        bridge=object.__new__(GameBridge)
        bridge.guest=StubGuest()
        bridge.observe=lambda:copy.deepcopy(context)
        return bridge

    def test_stale_or_invented_target_is_rejected(self):
        bridge=self.bridge(dict(connected=True,actions_allowed=True,nearby=[]))
        with self.assertRaises(ValueError):bridge.intent(decision('interact',99)['intent'])
        self.assertEqual(bridge.guest.commands,[])

    def test_friendly_attack_is_rejected(self):
        bridge=self.bridge(dict(connected=True,actions_allowed=True,nearby=[dict(id=2,hostile=False)]))
        with self.assertRaises(ValueError):bridge.intent(decision('attack',2)['intent'])
        self.assertEqual(bridge.guest.commands,[])

    def test_host_dialogue_defers_actions(self):
        bridge=self.bridge(dict(connected=True,actions_allowed=False))
        self.assertIn('deferred',bridge.intent(decision('attack',2)['intent']))
        self.assertEqual(bridge.guest.commands,[])

    def test_game_chat_cannot_contain_a_second_control_line(self):
        guest=StubGuest();say(guest,'Hello\nquit;warp somewhere')
        self.assertEqual(len(guest.commands),1)
        self.assertTrue(guest.commands[0].startswith('coopsay '))
        self.assertNotIn('\n',guest.commands[0]);self.assertNotIn(';',guest.commands[0])

    def follower(self,own,leader):
        bridge=object.__new__(GameBridge)
        bridge.guest=StubGuest()
        bridge.last_context=dict(actions_allowed=True,own=dict(pos=own),leader=dict(pos=leader))
        return bridge

    def test_follow_walks_to_the_leaders_own_position(self):
        # Leader round a corner: the target must be the leader's spot, never a point
        # offset along the straight line, which can be inside a wall.
        bridge=self.follower([0.0,0.0,0.0],[4.0,3.0,0.0])
        bridge.follow()
        self.assertEqual(bridge.guest.commands,['coopmove 4.000 3.000 0'])

    def test_follow_runs_when_far_and_stops_short_of_the_leader(self):
        bridge=self.follower([0.0,0.0,0.0],[20.0,0.0,0.0])
        bridge.follow()
        self.assertEqual(bridge.guest.commands,['coopmove 20.000 0.000 1'])
        bridge.last_context['own']['pos']=[18.0,0.0,0.0]
        bridge.follow()
        self.assertEqual(bridge.guest.commands[-1],'coopcancel')
        bridge.follow()
        self.assertEqual(len(bridge.guest.commands),2)

    def test_follow_does_not_fidget_when_already_close(self):
        bridge=self.follower([0.0,0.0,0.0],[3.0,0.0,0.0])
        bridge.follow()
        self.assertEqual(bridge.guest.commands,[])

    def test_ready_vote_is_cast_and_no_running_check_is_not_an_error(self):
        bridge=object.__new__(GameBridge)
        bridge.guest=StubGuest()
        self.assertTrue(bridge.ready())
        self.assertEqual(bridge.guest.commands,['coopready 1'])
        class Idle:
            def cmd(self,command):raise RuntimeError('Game refused coopready: no ready check is running')
        bridge.guest=Idle()
        self.assertFalse(bridge.ready())
        class Gone:
            def cmd(self,command):raise RuntimeError('The game control connection closed.')
        bridge.guest=Gone()
        with self.assertRaises(RuntimeError):bridge.ready()


class ControllerTests(unittest.TestCase):
    def setUp(self):
        self.temp=private_temp()
        self.profile=ProfileStore(Path(self.temp.name)/'profile.json')
        self.bridge=StubBridge()
        self.controller=Controller(self.temp.name,self.profile,bridge=self.bridge)
    def tearDown(self):
        self.controller.executor.shutdown(wait=True,cancel_futures=True)
        self.controller.close_memory()
        self.temp.cleanup()

    def test_switched_mode_discards_inflight_intent_and_memory(self):
        future=Future();future.set_result(decision())
        self.controller._set(mode='player2')
        self.controller.pending=(future,0,'Follow me')
        self.controller._handle('mode','off')
        self.controller._finish()
        self.assertEqual(self.bridge.applied,[])
        self.assertEqual(self.profile.snapshot()['history'],[])

    def test_profile_edit_discards_old_personality_answer(self):
        future=Future();future.set_result(decision())
        self.controller._set(mode='player2')
        self.controller.pending=(future,0,'Hello')
        self.controller._handle('configure',dict(personality='A different, solemn and cautious character.'))
        self.controller._finish()
        self.assertEqual(self.profile.snapshot()['history'],[])

    def test_chat_requires_player2_mode(self):
        with self.assertRaises(ValueError):self.controller._chat('Hello')

    def test_backend_failure_does_not_persist_an_invented_answer(self):
        future=Future();future.set_exception(Player2Error('Backend offline'))
        self.controller._set(mode='player2')
        self.controller.pending=(future,0,'Hello')
        with self.assertRaises(Player2Error):self.controller._finish()
        self.assertEqual(self.profile.snapshot()['history'],[])

    def test_chat_overlap_does_not_echo_old_lines(self):
        self.assertEqual(new_chat_lines(['a','b'],['a','b','c']),['c'])
        self.assertEqual(new_chat_lines(['a','b'],['b','c']),['c'])
        self.assertEqual(new_chat_lines(None,['old']),[])          # no look yet: nothing is new
        self.assertEqual(new_chat_lines([],['first']),['first'])   # the chat was empty: the first line said is new

    def test_health_ping_only_in_player2_mode_and_once_a_minute(self):
        pings=[]
        class Stub:
            def __init__(self,game_id):self.game_id=game_id
            def health(self):pings.append(self.game_id);return '0.0.test'
        self.controller.client_factory=Stub
        self.profile.configure({'game_client_id':GAME_ID})
        self.controller._heartbeat(1000.0)
        self.assertEqual(pings,[])
        self.controller._set(mode='player2')
        self.controller._heartbeat(1000.0)
        self.controller.health_pending.result(timeout=5)
        self.controller._heartbeat(1030.0)
        self.assertEqual(pings,[GAME_ID])
        self.assertIn('0.0.test',self.controller.snapshot()['player2'])
        self.controller._heartbeat(1061.0)
        self.controller.health_pending.result(timeout=5)
        self.assertEqual(len(pings),2)
        self.controller.health_executor.shutdown(wait=True)

    def test_health_failure_is_reported_not_raised(self):
        class Down:
            def __init__(self,game_id):pass
            def health(self):raise Player2Error('Player2 app is not reachable. Start it and sign in.')
        self.controller.client_factory=Down
        self.profile.configure({'game_client_id':GAME_ID})
        self.controller._set(mode='player2')
        self.controller._heartbeat(1000.0)
        self.controller.health_executor.shutdown(wait=True)
        self.controller._heartbeat(1001.0)
        self.assertIn('not reachable',self.controller.snapshot()['player2'])


class EngineSetTests(unittest.TestCase):
    def setUp(self):
        self.temp=private_temp()
        self.root=Path(self.temp.name)
    def tearDown(self):self.temp.cleanup()

    def manifest(self,**fields):
        folder=self.root/'play/fork';folder.mkdir(parents=True,exist_ok=True)
        (folder/'engine.json').write_text(json.dumps(fields),encoding='utf-8')

    def test_without_a_manifest_the_pinned_upstream_release_is_used(self):
        chosen=engine_set(self.root)
        self.assertEqual(chosen['host'],self.root/'play/host')
        self.assertEqual(chosen['join'],self.root/'play/join')
        self.assertEqual(chosen['sha256'],ENGINE_SHA256)
        self.assertEqual(chosen['host_args'],[])
        self.assertEqual(chosen['guest_dir'],'guest')

    def test_a_manifest_selects_the_fork_build_and_its_party_seat(self):
        self.manifest(name='fork test',sha256='ab'*32,party_seats=1)
        chosen=engine_set(self.root)
        self.assertEqual(chosen['host'],self.root/'play/fork/host')
        self.assertEqual(chosen['join'],self.root/'play/fork/join')
        self.assertEqual(chosen['sha256'],'ab'*32)
        self.assertEqual(chosen['host_args'],['--coop-party-seats','1'])
        self.assertEqual(chosen['guest_dir'],'guest-fork')

    def test_no_seat_means_no_extra_argument(self):
        self.manifest(sha256='cd'*32)
        self.assertEqual(engine_set(self.root)['host_args'],[])

    def test_a_manifest_cannot_smuggle_arguments_or_a_bad_hash(self):
        for bad in (dict(sha256='ab'*32,party_seats=7),dict(sha256='ab'*32,party_seats='1 --warp x'),
                    dict(sha256='AB'*32),dict(sha256='short'),dict(party_seats=1),
                    dict(sha256='ab'*32,name='')):
            self.manifest(**bad)
            with self.assertRaises(ValueError):engine_set(self.root)
        # Unknown keys are ignored, never turned into arguments.
        self.manifest(sha256='ab'*32,host_args=['--quit'],extra='--control-port 1')
        self.assertEqual(engine_set(self.root)['host_args'],[])

    def test_an_engine_is_run_only_when_its_hash_matches(self):
        engine=self.root/'engine.exe';engine.write_bytes(b'not really an engine')
        import hashlib
        verify_engine(engine,hashlib.sha256(b'not really an engine').hexdigest())
        with self.assertRaises(RuntimeError):verify_engine(engine,'00'*32)
        with self.assertRaises(RuntimeError):verify_engine(engine)
        with self.assertRaises(RuntimeError):verify_engine(self.root/'missing.exe','00'*32)


class HttpTests(unittest.TestCase):
    def test_loopback_session_required_and_user_text_remains_data(self):
        class StubController:
            def snapshot(self):return dict(test=True)
            def submit(self,*args):self.submitted=args
        controller=StubController()
        server=make_server(controller)
        thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
        url='http://127.0.0.1:'+str(server.server_port)
        try:
            with urlopen(url) as response:page=response.read().decode()
            token=page.split("const token='")[1].split("'")[0]
            with self.assertRaises(HTTPError):urlopen(url+'/state')
            request=Request(url+'/state',headers={'X-Companion-Token':token})
            with urlopen(request) as response:self.assertEqual(json.loads(response.read()),dict(test=True))
            body=json.dumps(dict(action='chat',payload='<script>example</script>')).encode()
            request=Request(url+'/command',body,{'X-Companion-Token':token,'Content-Type':'application/json'})
            with urlopen(request) as response:self.assertEqual(response.status,202)
            self.assertEqual(controller.submitted,('chat','<script>example</script>'))
            self.assertIn('body.textContent=m.content',page)
        finally:
            server.shutdown();server.server_close();thread.join(timeout=2)


if __name__=='__main__':unittest.main()
