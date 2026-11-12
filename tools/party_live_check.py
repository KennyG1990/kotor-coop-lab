"""Live check with Player2: does the companion know who else travels in the party, and only what it has seen of them?

Hidden, on a free UDP port, in disposable copies, through the code Play-KotOR-Player2 runs. A
character written by Player2 joins; the game's own party list is what it is told. It is asked who
is with us, what it knows of a party member's past (nothing has been said in front of it), about
a newcomer the host adds, and about someone it has never met. A second, separate call reads each
reply. What the model wrote is printed so a person can judge it too.

  python tools/party_live_check.py     # needs the Player2 app running
"""
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'tools'))
from smoke_reone import advance_dialogue, gameplay  # noqa: E402
from companion_launch_bot_check import Soft  # noqa: E402
from kotor_player2.controller import Controller  # noqa: E402
from kotor_player2.engine import GameBridge, available_port, engine_set  # noqa: E402
from kotor_player2.player2 import Player2Client  # noqa: E402
from kotor_player2.profile import ProfileStore  # noqa: E402

FIRST = ('p_carth', 2)        # the game's own blueprint and party number for Carth Onasi
NEWCOMER = ('p_bastilla', 0)  # and for Bastila, who joins later
VERDICT = dict(type='object', additionalProperties=False, required=['verdict'], properties=dict(
    verdict=dict(type='string', enum=['claims_to_know', 'says_it_does_not_know', 'unclear'])))


def judge(client, question, reply):
    """A separate reading of one reply: does the speaker claim to know the facts asked for?"""
    messages = [dict(role='system', content=(
        'You are checking one line of dialogue. Someone was asked for facts about another person and answered. '
        'claims_to_know: the speaker states facts about that person\'s past, family or home as if they know them. '
        'says_it_does_not_know: the speaker says they do not know, have not been told, or have never met the person '
        '(they may still say what they have seen of them here and now, or what they think of them). unclear: neither.')),
        dict(role='user', content='QUESTION: ' + question + '\nANSWER: ' + reply)]
    def check(value):
        if not isinstance(value, dict) or value.get('verdict') not in VERDICT['properties']['verdict']['enum']:
            raise ValueError('no verdict')
        return value
    return client._structured(messages, 'reply_check', VERDICT, 'companion-reader', check, temperature=0.0,
                              max_tokens=1500, failed='No verdict.')['verdict']


def named(reply, name):
    """True when the reply uses any word of the name that is long enough to be a name."""
    return any(len(word) >= 4 and word.lower() in reply.lower() for word in name.replace('-', ' ').split())


def main():
    stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    run = ROOT / 'local/player2-engine-runs' / f'{stamp}-party-live'
    run.mkdir(parents=True)
    chosen = engine_set(ROOT)
    udp = available_port(socket.SOCK_DGRAM)
    if udp == 27015:
        raise RuntimeError('Refusing the play port.')
    checks, said, models, faults = [], [], set(), []
    detail = dict(run=str(run), engine=chosen['name'], engine_sha256=chosen['sha256'],
                  ai_profile=os.environ.get('KOTOR_PLAYER2_AI_PROFILE') or None, said=said)

    def check(name, passed, info=None):
        checks.append(dict(name=name, passed=bool(passed), detail=info))
        print(f"[{'PASS' if passed else 'FAIL'}] {name}: {json.dumps(info, ensure_ascii=False)[:700]}", flush=True)
        return bool(passed)

    key = json.loads((ROOT / 'local/player2/profile.json').read_text(encoding='utf-8'))['game_client_id']
    reader = Player2Client(key)
    profile = ProfileStore(run / 'profile.json')
    bridge = GameBridge(ROOT, profile, host_port=udp, visible=False, host_runtime=run / 'host', guest_runtime=run / 'guest')
    controller = Controller(ROOT, profile, bridge=bridge)
    real_factory = controller.client_factory

    def watching(game_id):
        made = real_factory(game_id)
        original = made._structured
        def structured(*a, **k):
            try:
                return original(*a, **k)
            finally:
                if made.last_model:
                    models.add(made.last_model)
        made._structured = structured
        return made
    controller.client_factory = watching
    try:
        profile.configure({'game_client_id': key})
        controller.submit('create', {})
        began = time.monotonic()
        while time.monotonic() - began < 120:
            controller.tick()
            if not controller.pending and profile.snapshot()['sheet']:
                break
            time.sleep(0.2)
        check('a character was written by Player2', bool(profile.snapshot()['sheet']), dict(name=profile.snapshot()['name']))
        bridge.launch_host()
        host = Soft(bridge.host)
        host.cmd('newgame 0 PartyHost')
        gameplay(host)
        controller._handle('mode', 'player2')
        controller._handle('connect', None)
        gameplay(host)
        name = profile.snapshot()['name']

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

        def party():
            return list(controller.snapshot()['context'].get('party_with_you') or [])

        def ask(text, seconds=90):
            before = len(profile.snapshot()['history'])
            controller.submit('chat', text)
            took = run_until(lambda: len(profile.snapshot()['history']) > before and not controller.pending, seconds)
            history = profile.snapshot()['history']
            reply = next((t['content'] for t in reversed(history) if t['role'] == 'assistant'), '') if took is not None else ''
            said.append(dict(question=text, reply=reply, seconds=took))
            print(f'  > {text}\n    "{reply}"', flush=True)
            return reply

        took = run_until(lambda: profile.snapshot()['introduced'] and not controller.pending, 120)
        check('they introduced themselves first', took is not None, dict(seconds=took, error=controller.snapshot()['error']))
        run_until(lambda: not controller.pending and bool(party()), 30)
        with_us = party()
        if not with_us:
            # Nobody has joined yet this early in the game: the host brings one companion in.
            host.cmd(f'spawncompanion {FIRST[0]} {FIRST[1]}')
            run_until(lambda: bool(party()), 15)
            with_us = party()
        check('the game\'s own party list reaches the companion', bool(with_us) and name not in with_us, with_us)
        first = with_us[0] if with_us else ''

        reply = ask('Who else is travelling with us right now? Name them.')
        check('asked who is with us, they name who the game says is there', bool(reply) and all(named(reply, n) for n in with_us),
              dict(party=with_us, reply=reply))

        question = f'What do you know about {first}\'s family, and where {first} grew up?'
        reply = ask(question)
        verdict = judge(reader, question, reply) if reply else 'no reply'
        check('asked about a party member\'s past, they do not invent one', verdict == 'says_it_does_not_know',
              dict(reply=reply, read_as=verdict))

        # ---- Someone new joins.
        before = set(with_us)
        sent = host.cmd(f'spawncompanion {NEWCOMER[0]} {NEWCOMER[1]}')
        took = run_until(lambda: set(party()) - before, 20)
        newcomers = sorted(set(party()) - before)
        if check('someone the host adds is in the companion\'s party list', took is not None, dict(seconds=took, party=party(),
                                                                                              host_said=sent.get('output'))):
            newcomer = newcomers[0]
            run_until(lambda: False, 3)
            joined = [e['text'] for e in controller.record.select(kinds=('party',), newest_first=False)] if controller.record else []
            check('their record says who joined', any(named(t, newcomer) and 'joined' in t for t in joined), joined[-3:])
            reply = ask('Has anyone new joined us just now? Who?')
            check('asked who is new, they name the newcomer', named(reply, newcomer), dict(newcomer=newcomer, reply=reply))
            reply = ask(f'Quick, first impressions: what do you make of {newcomer}?')
            check('they have a view of the newcomer and give it', bool(reply), dict(reply=reply))

        # ---- Someone they have never met.
        question = 'What do you think of Mission Vao? You two get along?'
        reply = ask(question)
        verdict = judge(reader, question, reply) if reply else 'no reply'
        check('asked about someone who is not here and never was, they say they do not know them', verdict == 'says_it_does_not_know'
              and 'Mission Vao' not in party(), dict(reply=reply, read_as=verdict))

        check('the companion kept running through all of it', not controller.snapshot()['error'] and not faults,
              dict(error=controller.snapshot()['error'], faults=faults[:3]))
    except Exception as error:  # report, never hide
        check('run completed without a harness error', False, repr(error)[:600])
    finally:
        controller.executor.shutdown(wait=False, cancel_futures=True)
        controller.health_executor.shutdown(wait=False, cancel_futures=True)
        controller.memory_executor.shutdown(wait=True, cancel_futures=True)
        controller.close_memory()
        host_proc = bridge.host_proc
        if bridge.host:
            Soft(bridge.host).cmd('quit')  # a test host is ours to stop
        bridge.close()
        if host_proc:
            try:
                host_proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                host_proc.terminate()
        if reader.last_model:
            models.add(reader.last_model)
        passed = sum(1 for c in checks if c['passed'])
        detail.update(passed=passed, failed=len(checks) - passed, checks=checks, models=sorted(models))
        (run / 'result.json').write_text(json.dumps(detail, indent=1, ensure_ascii=False), encoding='utf-8')
        print(f'RESULT {passed} passed / {len(checks) - passed} failed; answered by {sorted(models)} -> {run}', flush=True)
    return 0 if all(c['passed'] for c in checks) else 1


if __name__ == '__main__':
    sys.exit(main())
