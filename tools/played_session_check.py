"""A played session by a stand-in, in a hidden game: is the companion worth talking to?

This is not a pass-or-fail check of a feature. A stand-in "player" (a model given a player's aims, always the
app's own model) talks to the companion for thirty lines in a hidden game at the start of the Endar Spire,
answering what the companion says. Everything is kept: each line, the reply, how long it took, how it landed,
trust and regard, what was sent to the game, and anything they said unasked. Code then counts what can be
counted (waits, replies of a few words, how often they ask the player anything, replies that repeat), and a
separate reading scores the whole conversation on a fixed rubric. A person should read the transcript: the
numbers are a guide to where to look, not a verdict.

  python tools/played_session_check.py                       # the companion on the app's own model
  python tools/played_session_check.py --profile kotorhaiku   # the companion through a named Player2 profile
  python tools/played_session_check.py --lines 12             # a shorter session
"""
import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import socket
import statistics
import subprocess
import sys
import time
from urllib.request import urlopen

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'tools'))
sys.path.insert(0, str(ROOT / 'tests'))
from smoke_reone import advance_dialogue, gameplay  # noqa: E402
from companion_launch_bot_check import Soft  # noqa: E402
from test_character_sheet import sheet as persona  # noqa: E402
from kotor_player2.controller import Controller  # noqa: E402
from kotor_player2.engine import GameBridge, available_port, engine_set  # noqa: E402
from kotor_player2.player2 import Player2Client, Player2Error, api_base  # noqa: E402
from kotor_player2.profile import ProfileStore  # noqa: E402

PLAYER = (
    'You are playing a role-playing game set in the Star Wars galaxy, four thousand years before the films. Your '
    'character, {player}, has just survived an attack on a Republic warship and is standing in a cabin with another '
    'survivor, {name}, whom you have only just met and who will travel with you. You are typing to {name} in the game\'s chat.\n'
    'You are a curious, slightly impatient player who wants this companion to be good company. Over the session you want to: '
    'find out who they are and what they went through; tell them a little about your own character; ask them to do '
    'something in the room (there is a footlocker, a locked door, and an officer called Trask nearby); joke with them; '
    'disagree with something they say; tell them one thing about yourself that is not true and see if they notice; '
    'thank them for something; and ask what they make of you. Not in that order: follow the conversation. Answer what '
    'they actually said. If they ask you something, answer it. If they give you nothing to go on, say so or change the subject.\n'
    'Write only your next chat line: one or two sentences, as a player would type it. No stage directions, no quotation marks.')
PLAYER_SCHEMA = dict(type='object', additionalProperties=False, required=['say'], properties=dict(say=dict(type='string', maxLength=300)))
RUBRIC = ('voice', 'gives_something_to_answer', 'initiative', 'memory', 'emotional_legibility', 'would_keep_talking')
JUDGE_SCHEMA = dict(type='object', additionalProperties=False, required=list(RUBRIC) + ['best_line', 'worst_line', 'why'], properties=dict(
    {key: dict(type='integer') for key in RUBRIC}, best_line=dict(type='string', maxLength=300),
    worst_line=dict(type='string', maxLength=300), why=dict(type='string', maxLength=500)))
JUDGE = (
    'You are a hard-to-please critic of game writing. Below is a whole conversation between a player and a companion '
    'character in a role-playing game. Score the COMPANION, 1 (poor) to 5 (excellent), on each of these, and be strict: 3 '
    'means ordinary.\n'
    '- voice: they sound like one particular person, not like a helpful assistant or a status report.\n'
    '- gives_something_to_answer: their lines leave the player something to say next (a question, an opinion, a story, a challenge).\n'
    '- initiative: they raise subjects of their own, want things, push back; they do not only react.\n'
    '- memory: they use what was said earlier in this conversation.\n'
    '- emotional_legibility: the player can tell how what they said landed with the companion.\n'
    '- would_keep_talking: a player would want to go on talking to them for another hour.\n'
    'best_line and worst_line: the companion\'s best and worst line, quoted exactly. why: two sentences on what most '
    'holds this companion back as company. Return only the JSON object.')


def joules():
    try:
        with urlopen(api_base() + '/joules', timeout=5) as response:
            return json.loads(response.read(4096)).get('joules')
    except Exception:
        return None


def main():
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8', errors='replace')   # sent to a file, Windows would refuse some of what they say
    parser = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    parser.add_argument('--profile', default=None, help='a Player2 AI config profile for the companion (the stand-in player never uses it)')
    parser.add_argument('--lines', type=int, default=30)
    args = parser.parse_args()
    stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    run = ROOT / 'local/player2-engine-runs' / f"{stamp}-played-{args.profile or 'default'}"
    run.mkdir(parents=True)
    key = json.loads((ROOT / 'local/player2/profile.json').read_text(encoding='utf-8'))['game_client_id']
    stand_in = Player2Client(key)                     # the player and the critic: always the app's own model
    stand_in.ai_profile = None
    made, faults, turns = [], [], []
    began_with = joules()
    detail = dict(run=str(run), companion_profile=args.profile or '(the app\'s own model)', turns=turns, joules_before=began_with)
    controller = bridge = None
    try:
        chosen = engine_set(ROOT)
        udp = available_port(socket.SOCK_DGRAM)
        if udp == 27015:
            raise RuntimeError('Refusing the play port.')
        earlier = sorted((ROOT / 'local/player2-engine-runs').glob('*-alignment-live'))
        source = next((p / 'light.json' for p in reversed(earlier) if (p / 'light.json').exists()), None)
        before = source and json.loads(source.read_text(encoding='utf-8'))
        profile = ProfileStore(run / 'profile.json')
        profile.configure({'game_client_id': key})
        if before and before.get('sheet'):
            # The same written person for every run of this check, so that runs can be set side by side.
            profile.set_sheet(dict(before['sheet'], alignment=None))
            if before.get('alignment'):
                profile.set_alignment(dict(leaning=before['alignment']['value'], why=before['alignment']['why']))
        else:
            profile.set_sheet(persona())
        bridge = GameBridge(ROOT, profile, host_port=udp, visible=False, host_runtime=run / 'host', guest_runtime=run / 'guest')

        def factory(game_id):
            client = Player2Client(game_id, ai_profile=args.profile)
            client.ai_profile = args.profile
            made.append(client)
            return made[-1]
        controller = Controller(ROOT, profile, bridge=bridge, client_factory=factory)
        sent = []
        real_intent = bridge.intent

        def logged(intent):
            try:
                answer = real_intent(intent)
            except ValueError as error:
                sent.append(dict(kind=intent['kind'], refused=str(error)[:100]))
                raise
            sent.append(dict(kind=intent['kind']))
            return answer
        bridge.intent = logged
        bridge.launch_host()
        host = Soft(bridge.host)
        host.cmd('newgame 0 Kaela')
        gameplay(host)
        controller._handle('mode', 'player2')
        controller._handle('connect', None)
        gameplay(host)
        name = profile.snapshot()['name']
        detail.update(engine=chosen['name'], name=name)

        def tick():
            try:
                controller.tick()
            except Exception as error:
                faults.append(repr(error)[:300])

        def run_until(done, seconds):
            start = time.monotonic()
            while time.monotonic() - start < seconds:
                advance_dialogue(host)
                tick()
                if done():
                    return round(time.monotonic() - start, 1)
                time.sleep(0.15)
            return None

        def talk():
            return [t for t in profile.snapshot()['history']]

        def shown(history):
            lines = []
            for turn in history:
                if turn['role'] == 'user' and turn['content'].startswith('['):
                    continue   # what the world told them is not something the player saw
                lines.append(('Kaela' if turn['role'] == 'user' else name) + ': ' + turn['content'])
            return lines

        # They introduce themselves first, as in play.
        run_until(lambda: profile.snapshot().get('introduced') and not controller.pending, 120)
        run_until(lambda: not controller.pending and not controller.step, 30)
        for number in range(1, args.lines + 1):
            waited = run_until(lambda: not controller.pending and not getattr(controller, 'attempt_line', None), 120)
            history = talk()
            try:
                line = stand_in._structured(
                    [dict(role='system', content=PLAYER.format(player='Kaela', name=name)),
                     dict(role='user', content='THE CHAT SO FAR\n' + ('\n'.join(shown(history)[-16:]) or '(nothing yet)') +
                          f'\n\nThis is your line {number} of {args.lines}. Write it.')],
                    'stand_in_player', PLAYER_SCHEMA, 'companion-reader',
                    lambda value: ' '.join(str(value['say']).split())[:300] if isinstance(value, dict) and value.get('say') else (_ for _ in ()).throw(ValueError('no line')),
                    temperature=0.8, max_tokens=600, failed='The stand-in had no line.')
            except Player2Error as error:
                faults.append('player: ' + str(error)[:120])
                continue
            before_sent = len(sent)
            unasked_before = sum(t['role'] == 'user' and t['content'].startswith('[Nobody had spoken') for t in history)
            asked = time.monotonic()
            try:
                controller.submit('chat', line)
            except Exception as error:
                faults.append('refused: ' + str(error)[:120])

            def answer(turns_now):
                """Their reply to this line. The profile keeps only the last thirty turns, so the line is looked
                for from the end, not from where the history stood (the first run of this check lost every reply
                after the fifteenth exchange that way)."""
                at = next((i for i in range(len(turns_now) - 1, -1, -1)
                           if turns_now[i]['role'] == 'user' and turns_now[i]['content'] == line), None)
                return turns_now[at + 1]['content'] if at is not None and len(turns_now) > at + 1 and turns_now[at + 1]['role'] == 'assistant' else None
            took = run_until(lambda: answer(talk()) is not None and not controller.pending, 120)
            data = profile.snapshot()
            reply = answer(data['history']) or ''
            unasked = [t['content'] for t in data['history'] if t['role'] == 'user' and t['content'].startswith('[Nobody had spoken')][unasked_before:]
            kept = next((k for k in reversed(data.get('inner') or []) if k.get('about') == ' '.join(line.split())[:80]), {})
            turns.append(dict(n=number, player=line, reply=reply, seconds=None if took is None else round(time.monotonic() - asked, 1),
                              waited_before=waited, landed=kept.get('landed'), thought=kept.get('thought'), depth=kept.get('depth'),
                              trust=data['bond']['trust'], regard=data['bond']['regard'], said_unasked_before=unasked,
                              sent_to_the_game=[s['kind'] + (' (could not)' if s.get('refused') else '') for s in sent[before_sent:]],
                              panel=controller.snapshot()['last_action'][:160]))
            print(f"{number:2d}. Kaela: {line}\n    {name}: {reply!r}  [{turns[-1]['seconds']}s; {kept.get('landed')}; trust {data['bond']['trust']} regard {data['bond']['regard']}"
                  f"{'; did: ' + ', '.join(turns[-1]['sent_to_the_game']) if turns[-1]['sent_to_the_game'] else ''}]", flush=True)
        run_until(lambda: not controller.pending and not controller.step, 60)
        final = profile.snapshot()
        whole = shown(final['history'])
        (run / 'transcript.txt').write_text('\n'.join(whole), encoding='utf-8')
        replies = [t['reply'] for t in turns if t['reply']]
        seconds = [t['seconds'] for t in turns if t['seconds']]
        counted = dict(
            lines=len(turns), answered=len(replies), unanswered=len(turns) - len(replies),
            median_seconds=statistics.median(seconds) if seconds else None, slowest_seconds=max(seconds) if seconds else None,
            replies_of_four_words_or_fewer=sum(len(r.split()) <= 4 for r in replies),
            median_words=statistics.median(len(r.split()) for r in replies) if replies else None,
            replies_that_ask_the_player_something=sum('?' in r for r in replies),
            replies_said_twice=len(replies) - len(set(replies)),
            lines_where_they_did_something=sum(bool(t['sent_to_the_game']) for t in turns),
            things_said_unasked=sum(len(t['said_unasked_before']) for t in turns),
            how_lines_landed={word: sum(t['landed'] == word for t in turns) for word in sorted({t['landed'] for t in turns if t['landed']})},
            trust=(turns[0]['trust'] if turns else None, final['bond']['trust']),
            regard=(turns[0]['regard'] if turns else None, final['bond']['regard']),
            journal_pages=len(controller.snapshot()['profile']['life']['journal']) if controller.snapshot()['profile'].get('life') else 0,
            lies_caught=len(final['bond'].get('caught') or []), taken_on_trust=len(final['bond'].get('taken') or []))
        detail['counted'] = counted
        print('\nCOUNTED ' + json.dumps(counted, ensure_ascii=False), flush=True)
        try:
            detail['critic'] = stand_in._structured(
                [dict(role='system', content=JUDGE), dict(role='user', content='THE CONVERSATION (the companion is ' + name + ')\n' + '\n'.join(whole))],
                'played_session_critic', JUDGE_SCHEMA, 'companion-reader',
                lambda value: value if isinstance(value, dict) and all(type(value.get(k)) is int for k in RUBRIC) else (_ for _ in ()).throw(ValueError('no scores')),
                temperature=0.0, max_tokens=1500, failed='The critic gave no scores.')
            print('CRITIC ' + json.dumps(detail['critic'], ensure_ascii=False), flush=True)
        except Player2Error as error:
            faults.append('critic: ' + str(error)[:120])
    except Exception as error:  # report, never hide
        faults.append('harness: ' + repr(error)[:400])
        print('HARNESS ERROR ' + repr(error)[:400], flush=True)
    finally:
        if controller is not None:
            try:
                controller._handle('mode', 'off')
            except Exception:
                pass
        if bridge is not None:
            host_proc = bridge.host_proc
            if bridge.host:
                try:
                    Soft(bridge.host).cmd('quit')  # a test host is ours to stop
                except Exception:
                    pass
            bridge.close()
            if host_proc:
                try:
                    host_proc.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    host_proc.terminate()
        if controller is not None:
            for pool in (controller.executor, controller.early_executor, controller.health_executor, controller.memory_executor,
                         controller.life_executor):
                pool.shutdown(wait=False, cancel_futures=True)
            controller.close_memory()
        after = joules()
        detail.update(models=dict(companion=sorted({c.last_model for c in made if c.last_model}), stand_in_player_and_critic=stand_in.last_model),
                      faults=faults, joules_after=after,
                      joules_used=None if None in (began_with, after) else began_with - after)
        (run / 'report.json').write_text(json.dumps(detail, indent=2, ensure_ascii=False), encoding='utf-8')
        print(f"\nCompanion answered by: {detail['models']['companion']}; stand-in player and critic: {stand_in.last_model}. "
              f"Joules used: {detail['joules_used']}. Faults: {len(faults)} {faults[:4]}\nReport: {run / 'report.json'}", flush=True)
    return 0


if __name__ == '__main__':
    sys.exit(main())
