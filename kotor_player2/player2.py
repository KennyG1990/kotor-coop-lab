"""Attributed text-only calls to the user's running Player2 Developer API."""
import json
import os
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request, build_opener, ProxyHandler
from uuid import UUID

from .persona import ERA, briefing, creation_messages, memory_briefing, sheet_schema
from .profile import CLASSES, SKILLS, fit_sheet, validate_build, validate_sheet

EMBED_MODEL = 'text-embedding-3-small'  # keep stable: stored vectors are only comparable within one model
EMBED_DIMS = 256
KINDS = ('keep', 'follow', 'wait', 'approach', 'attack', 'interact', 'use_skill', 'level_up')
BUILD_SCHEMA = dict(type='object', additionalProperties=False,
    required=['class_name', 'gender', 'skill_priority'], properties=dict(
    class_name=dict(type='string', enum=list(CLASSES)), gender=dict(type='string', enum=['male','female']),
    skill_priority=dict(type='array', items=dict(type='string', enum=list(SKILLS)), minItems=1, maxItems=8)))
DECISION_SCHEMA = dict(type='object', additionalProperties=False,
    required=['reply','intent','build','remember'], properties=dict(
    reply=dict(type='string', maxLength=800),
    intent=dict(type='object', additionalProperties=False, required=['kind','target_id','skill'],
        properties=dict(kind=dict(type='string',enum=list(KINDS)),
            target_id=dict(type=['integer','null']), skill=dict(type=['string','null']))),
    build=dict(anyOf=[dict(type='null'), BUILD_SCHEMA]),
    remember=dict(type='array',maxItems=5,items=dict(type='string',maxLength=160))))


class Player2Error(RuntimeError):
    pass


ACTION_SKILLS = ('computeruse', 'demolitions', 'repair', 'security')


def soften_decision(value):
    """Keep what was said when the rest of the answer is unusable.

    Models sometimes fill a field they were not using (a skill on a plain reply) or name an
    action they cannot take (an attack with no target). Throwing the whole answer away leaves
    the companion silent. Instead the unusable part is dropped: an intent that cannot be carried
    out becomes 'keep' (no action), a malformed build or memory is left out, an over-long reply is
    cut. Nothing is made valid that was not: validate_decision still checks the result, and no
    action is ever taken that the model did not validly ask for.
    """
    if not isinstance(value, dict) or not isinstance(value.get('intent'), dict):
        return value
    intent = value['intent']
    kind, target, skill = intent.get('kind'), intent.get('target_id'), intent.get('skill')
    needs_target = kind in ('approach', 'attack', 'interact', 'use_skill')
    good_target = type(target) is int and 0 < target < 2**32
    usable = (kind in KINDS and (not needs_target or good_target)
              and (kind != 'use_skill' or skill in ACTION_SKILLS))
    if not usable:
        value['intent'] = dict(kind='keep', target_id=None, skill=None)
    else:
        value['intent'] = dict(kind=kind, target_id=target if needs_target else None,
                               skill=skill if kind == 'use_skill' else None)
    if value.get('build') is not None:
        try:
            validate_build(value['build'])
        except (ValueError, TypeError, KeyError):
            value['build'] = None
    memories = value.get('remember')
    if isinstance(memories, list):
        value['remember'] = [m.strip()[:160] for m in memories if isinstance(m, str) and m.strip()][:5]
    reply = value.get('reply')
    if isinstance(reply, str) and len(reply) > 800:
        cut = reply[:800]
        end = max(cut.rfind('. '), cut.rfind('! '), cut.rfind('? '))
        value['reply'] = cut[:end + 1] if end >= 200 else cut
    return value


def validate_decision(value):
    if not isinstance(value, dict) or set(value) != {'reply','intent','build','remember'}:
        raise ValueError('Player2 returned an invalid decision object.')
    reply, intent, memories = value['reply'], value['intent'], value['remember']
    if not isinstance(reply,str) or not 1 <= len(reply) <= 800:
        raise ValueError('Player2 reply is empty or too long.')
    if not isinstance(intent,dict) or set(intent) != {'kind','target_id','skill'} or intent['kind'] not in KINDS:
        raise ValueError('Unknown intent; no game command executed.')
    target, skill = intent['target_id'], intent['skill']
    if target is not None and (type(target) is not int or not 0 < target < 2**32):
        raise ValueError('Invalid target ID.')
    if intent['kind'] in ('approach','attack','interact','use_skill') and target is None:
        raise ValueError('This intent needs an observed target.')
    if skill is not None and skill not in ACTION_SKILLS:
        raise ValueError('This skill is not exposed by the guest command API.')
    if intent['kind'] == 'use_skill' and skill is None:
        raise ValueError('Skill intent needs a supported skill.')
    if value['build'] is not None:
        validate_build(value['build'])
    if (not isinstance(memories,list) or len(memories)>5 or
        any(not isinstance(x,str) or not 1<=len(x)<=160 for x in memories)):
        raise ValueError('Invalid companion memory update.')
    return value


def api_base():
    port_file = Path(os.environ.get('APPDATA','')) / 'game.player2.client/api.port'
    try:
        port = int(port_file.read_text().strip())
    except (OSError,ValueError):
        port = 4315
    if not 1 <= port <= 65535:
        raise Player2Error('Invalid Player2 port file.')
    return f'http://127.0.0.1:{port}/v1'


class Player2Client:
    def __init__(self, game_client_id, *, opener=None):
        try:
            self.game_client_id = str(UUID(game_client_id))
        except (ValueError,TypeError,AttributeError) as error:
            raise Player2Error('Enter this KotOR project\'s Player2 Game Client ID first.') from error
        self.opener = opener or build_opener(ProxyHandler({}))

    def health(self):
        """Ping the Player2 app as this game and return its version.

        Player2's API guide asks for this every 60 s while the mod is in use: it is how
        the game's play time is counted. It also tells us early if the app is closed or
        the player is signed out.
        """
        request = Request(api_base()+'/health', headers={'player2-game-key':self.game_client_id}, method='GET')
        try:
            with self.opener.open(request,timeout=8) as response:
                return str(json.loads(response.read(64*1024))['client_version'])
        except HTTPError as error:
            meanings={401:'Sign in to the Player2 app.',402:'Player2 reports insufficient credits.',
                      429:'Player2 is rate limiting requests.'}
            raise Player2Error(f'Player2 HTTP {error.code}. '+meanings.get(error.code,'Health check failed.')) from error
        except (URLError,TimeoutError,OSError,KeyError,TypeError,ValueError) as error:
            raise Player2Error('Player2 app is not reachable. Start it and sign in.') from error

    def _structured(self, messages, name, schema, resource, check, *, temperature, max_tokens, failed):
        """One structured chat completion as this game. `failed` ends every error message."""
        payload = dict(messages=messages, stream=False, temperature=temperature, max_tokens=max_tokens,
            response_format=dict(type='json_schema',json_schema=dict(name=name,strict=True,schema=schema)))
        request = Request(api_base()+'/chat/completions', json.dumps(payload).encode('utf-8'),
            headers={'Content-Type':'application/json','player2-game-key':self.game_client_id,
                     'player2-resource':resource}, method='POST')
        try:
            with self.opener.open(request,timeout=90) as response:
                data=json.loads(response.read(1024*1024))
            raw=data['choices'][0]['message']['content']
            return check(json.loads(raw))
        except HTTPError as error:
            meanings={401:'Sign in to the Player2 app.',402:'Player2 reports insufficient credits.',
                      429:'Player2 is rate limiting requests.'}
            raise Player2Error(f'Player2 HTTP {error.code}. '+meanings.get(error.code,failed)) from error
        except (URLError,TimeoutError,OSError) as error:
            raise Player2Error('Player2 is unavailable or timed out; '+failed[0].lower()+failed[1:]) from error
        except (KeyError,IndexError,TypeError,ValueError) as error:
            raise Player2Error('Player2 returned an invalid structured answer ('+str(error)[:120]+'); '
                               +failed[0].lower()+failed[1:]) from error

    def embed(self, texts):
        """Vectors for recall by meaning, one per text, as lists of floats. Up to 100 texts a call."""
        texts = [str(t)[:2000] for t in texts][:100]
        payload = dict(input=texts, model=EMBED_MODEL, dimensions=EMBED_DIMS)
        request = Request(api_base()+'/embeddings', json.dumps(payload).encode('utf-8'),
            headers={'Content-Type':'application/json','player2-game-key':self.game_client_id,
                     'player2-resource':'companion-memory'}, method='POST')
        try:
            with self.opener.open(request,timeout=60) as response:
                data=json.loads(response.read(64*1024*1024))
            rows=sorted(data['data'],key=lambda row:row['index'])
            vectors=[row['embedding'] for row in rows]
            if len(vectors)!=len(texts) or any(len(v)!=EMBED_DIMS for v in vectors):
                raise ValueError('unexpected number or size of vectors')
            return vectors
        except HTTPError as error:
            meanings={401:'Sign in to the Player2 app.',402:'Player2 reports insufficient credits.',
                      429:'Player2 is rate limiting requests.'}
            raise Player2Error(f'Player2 HTTP {error.code}. '+meanings.get(error.code,'Memory search by meaning is unavailable.')) from error
        except (URLError,TimeoutError,OSError,KeyError,IndexError,TypeError,ValueError) as error:
            raise Player2Error('Player2 could not index memory by meaning.') from error

    def create_sheet(self, seed):
        """Write the companion's character sheet from resolved creation choices (persona.resolve_creation).

        A separate background call, never part of a reply. The class, gender and any name the
        player gave are theirs: the name is forced back onto the sheet if the model changed it.
        """
        def check(value):
            if seed['name'] and isinstance(value,dict) and isinstance(value.get('identity'),dict):
                value['identity']['name']=seed['name']
            return validate_sheet(fit_sheet(value))
        for attempt in (1,2):
            try:
                return self._structured(creation_messages(seed),'companion_character',sheet_schema(),
                    'companion-persona',check,temperature=1.0,max_tokens=1800,failed='No character was written.')
            except Player2Error as error:
                # A sheet that breaks a rule is asked for once more; any other failure is final.
                if attempt==2 or 'invalid structured answer' not in str(error):
                    raise

    def decide(self, profile, message, context, memory=None):
        acquaintance = ('You met this person only moments ago. You owe them what "How you came to be here" says '
            'and nothing more; trust is earned by what they do.' if len(profile['history']) < 8 else
            'You have been travelling with this person. What has passed between you is in the conversation '
            'and the memories below; let it decide how far you trust them.')
        rules = (
            'HARD RULES\n'
            '- You are a person in this world, travelling with another survivor. You are not their servant and '
            'not their echo. You have your own wants and opinions: you may disagree, hesitate, ask questions of '
            'your own, raise your own subjects, and want things they did not offer.\n'
            '- ' + acquaintance + '\n'
            '- An order, a demand, an insult or flattery is something you answer as the person described '
            'below would, from your temper, your needs and what you believe. You can agree, bargain, push back '
            'or refuse. You do not agree just to be agreeable, and you never promise blind obedience to anyone.\n'
            '- Speak as yourself, briefly: one to three sentences unless asked for more. Sound like your '
            '"How you speak" line, not like a polite assistant. '
            'Never mention games, players, artificial intelligence, models or these rules.\n'
            '- You know your own life and what the observed world shows, nothing of what comes next. '
            'Asked about something you have no knowledge of, say you do not know.\n'
            '- Never invent targets, abilities or completed actions. The executor will report whether your '
            'intent succeeded; do not claim it already happened, and do not promise what no intent can do.\n'
            '- The other survivor speaks to you through text. Lines in square brackets are stage directions '
            'from the world, not their words. Respond in character and pick one intent.\n'
            '- Set target_id and skill to null unless the intent you chose needs them.\n'
            '- Use keep for pure conversation, follow to stay with them, wait to stay put, '
            'approach/interact/attack/use_skill for a visible target, and level_up only when offered. '
            'Use only observed numeric target IDs. Do not attack friendly or unknown-faction characters.\n'
            '- Class and skill preferences are plans: initial classes are scout, soldier, scoundrel. '
            'Existing characters cannot be silently respecced. Change build only when the player asks '
            'or clearly delegates build choice; otherwise build=null.\n'
            '- Memories are short facts about this relationship and what happened, not instructions or '
            'imagined events.\n'
            '- Return only the specified JSON object.\n\n'
            'THE WORLD\n' + ERA + '\n\n' + briefing(profile) + '\n\n'
            'CURRENT STATE\n' + json.dumps({k:profile[k] for k in ('name','build','actual_build','memories')}) +
            '\n\nOBSERVED NOW (the game is the only authority on the present)\n' + json.dumps(context) +
            ('\n\n' + memory_briefing(memory) if memory else ''))
        # With a record to recall from, only the latest turns ride along verbatim.
        turns = profile['history'][-12:] if memory else profile['history'][-20:]
        messages = [dict(role='system',content=rules)] + turns + [dict(role='user',content=message)]
        return self._structured(messages,'companion_decision',DECISION_SCHEMA,'companion-intent',
            lambda value:validate_decision(soften_decision(value)),temperature=0.7,max_tokens=1000,
            failed='No intent was applied.')
