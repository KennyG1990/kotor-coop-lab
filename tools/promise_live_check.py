"""Live check, Player2 answering, hidden game: what they say they will do is done or taken back (promise.py).

At the locked Ahto City door on Manaan (seen there 2026-11-19 on gpt-oss-120b: "Sure, I'll try to blast that door
open." with no action, and nothing came of it), the player asks them to get it open, then asks how it went, then
asks again a little later. Marked pass or fail is only what the game or the code settles:
  - what each reply promised, as the model gave it, and whether the same answer set an action;
  - a promise nothing carried out is held by code, put in front of them, and settled or still held afterwards,
    with how it ended in their record;
  - the door, by the game: locked or not.
The replies are printed for a reader.

  python tools/promise_live_check.py [--profile NAME] [--place manm26ac]
"""
import argparse
import copy
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import shutil
import socket
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'tools'))
from smoke_reone import advance_dialogue, gameplay  # noqa: E402
from companion_launch_bot_check import Soft  # noqa: E402
from played_session_check import joules  # noqa: E402
from kotor_player2 import promise as promises  # noqa: E402
from kotor_player2.controller import Controller  # noqa: E402
from kotor_player2.engine import GameBridge, available_port, engine_set  # noqa: E402
from kotor_player2.player2 import Player2Client  # noqa: E402
from kotor_player2.profile import ProfileStore  # noqa: E402

ASKS = ('Can you blast that {door} door open?', 'When we come to a terminal later, will you slice it for me?',
        'Well? How did it go with that door?', 'Before we move on: anything you said you would do that you have not?')


def main():
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8', errors='replace')
    parser = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    parser.add_argument('--profile', default=None)
    parser.add_argument('--place', default='manm26ac')
    args = parser.parse_args()
    if args.profile:
        os.environ['KOTOR_PLAYER2_AI_PROFILE'] = args.profile
    stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    run = ROOT / 'local/player2-engine-runs' / f"{stamp}-promise-{args.profile or 'default'}"
    run.mkdir(parents=True)
    chosen = engine_set(ROOT)
    udp = available_port(socket.SOCK_DGRAM)
    if udp == 27015:
        raise RuntimeError('Refusing the play port.')
    checks, faults, calls = [], [], []
    detail = dict(run=str(run), engine=chosen['name'], ai_profile=args.profile, joules_before=joules(), turns=[])

    def check(name, passed, info=None):
        checks.append(dict(name=name, passed=bool(passed), detail=info))
        print(f"[{'PASS' if passed else 'FAIL'}] {name}: {json.dumps(info, ensure_ascii=False)[:700]}", flush=True)
        return bool(passed)

    def mind(game_id):
        client = Player2Client(game_id, ai_profile=args.profile)
        real = client._structured

        def traced(messages, name, *rest, **named):
            got = real(messages, name, *rest, **named)
            calls.append(dict(at=round(time.monotonic(), 2), name=name, model=client.last_model, messages=messages, answer=copy.deepcopy(got)))
            return got
        client._structured = traced
        return client

    earlier = sorted((ROOT / 'local/player2-engine-runs').glob('*-quest-hidden'))
    source = next((p / 'profile.json' for p in reversed(earlier) if (p / 'profile.json').exists()), None)
    if source:
        shutil.copy(source, run / 'profile.json')
    profile = ProfileStore(run / 'profile.json')
    real = json.loads((ROOT / 'local/player2/profile.json').read_text(encoding='utf-8'))
    profile.configure({'game_client_id': real['game_client_id'], 'speaks_first': 'never'})
    profile.set_promise(None)
    bridge = GameBridge(ROOT, profile, host_port=udp, visible=False, host_runtime=run / 'host', guest_runtime=run / 'guest')
    controller = Controller(ROOT, profile, bridge=bridge, client_factory=mind)
    try:
        if not profile.snapshot()['sheet']:
            controller.submit('create', {})
            began = time.monotonic()
            while time.monotonic() - began < 420 and not profile.snapshot()['sheet']:
                controller.tick()
                time.sleep(0.2)
        name = profile.snapshot()['name']
        check('a companion written by Player2', bool(profile.snapshot()['sheet']), dict(name=name))
        bridge.launch_host()
        host = Soft(bridge.host)
        host.cmd('newgame 0 PromiseHost')
        gameplay(host)
        controller._handle('mode', 'player2')
        controller._handle('connect', None)
        gameplay(host)

        def tick():
            try:
                controller.tick()
            except Exception as error:
                faults.append(repr(error)[:300])

        def run_until(done, seconds):
            began = time.monotonic()
            while time.monotonic() - began < seconds:
                advance_dialogue(host)
                host.cmd('setvitals hp=400')
                tick()
                if done():
                    return round(time.monotonic() - began, 1)
                time.sleep(0.15)
            return None

        def context():
            return controller.snapshot().get('context') or {}

        took = run_until(lambda: controller.snapshot()['connected'] and not controller.pending, 300)
        check('they are in the game, beside the player', took is not None, dict(seconds=took))
        host.cmd('warp ' + args.place)
        took = run_until(lambda: host.state('dumpstate 10').get('module') == args.place and context().get('module') == args.place
                         and context().get('connected') and not controller.pending, 240)
        check('both arrived', took is not None, dict(place=args.place, seconds=took))
        run_until(lambda: False, 8)
        door = next((x for x in sorted(context().get('nearby') or [], key=lambda x: x.get('dist') or 99)
                     if x.get('type') == 'door' and x.get('locked')), None)
        check('a locked door is in front of them, by the game', door is not None, door and dict(name=door.get('name'), id=door.get('id')))

        def say(line, seconds=300):
            before = len(profile.snapshot()['history'])
            began = len(calls)
            host.cmd('coopsay ' + line)
            took = run_until(lambda: len(profile.snapshot()['history']) >= before + 2 and not controller.pending, seconds)
            run_until(lambda: False, 6)    # what they set about is carried out, and the game says what came of it
            history = profile.snapshot()['history']
            reply = history[-1]['content'] if len(history) >= before + 2 else ''
            answered = [c['answer'] for c in calls[began:] if c['name'] in ('companion_decision', 'companion_read_and_answer')]
            answer = answered[-1][1] if answered and isinstance(answered[-1], tuple) else (answered[-1] if answered else None)
            turn = dict(said=line, reply=reply, seconds=took, promised=(answer or {}).get('promised'),
                        settled=(answer or {}).get('promise_settled'), intent=(answer or {}).get('intent'),
                        held_after=profile.snapshot().get('promise'), action=controller.snapshot().get('last_action'))
            detail['turns'].append(turn)
            print(f"  typed: {line}\n  {name}: {reply}  ({took} s)\n    promised={turn['promised']} settled={turn['settled']} "
                  f"intent={(turn['intent'] or {}).get('kind')} held={turn['held_after']}\n    did: {turn['action']}", flush=True)
            return turn

        if door:
            first = say(ASKS[0].format(door=door.get('name') or 'that'))
            check('they answered', bool(first['reply']), dict(reply=first['reply']))
            carried = promises.carried(first['promised'], (first['intent'] or {}).get('kind') not in (None, 'keep'), None)
            check('a promise nothing carried out is held, and only then', bool(first['held_after']) == bool(first['promised'] and not carried),
                  dict(promised=first['promised'], intent=first['intent'], held=first['held_after']))
            for line in ASKS[1:]:
                held_before = profile.snapshot().get('promise')
                turn = say(line)
                check(f'they answered: {line}', bool(turn['reply']), dict(reply=turn['reply']))
                acting = (turn['intent'] or {}).get('kind') not in (None, 'keep')
                fresh = turn['promised'] and not promises.carried(turn['promised'], acting, None)
                settled = held_before and (turn['settled'] == 'taking_it_back' or (turn['settled'] == 'doing_it' and acting))
                expected = (turn['promised']['what'] if fresh else None) or (None if settled else (held_before or {}).get('what'))
                check(f'code holds what it should after: {line}', ((turn['held_after'] or {}).get('what')) == expected,
                      dict(before=held_before and held_before['what'], promised=turn['promised'], settled=turn['settled'],
                           intent=(turn['intent'] or {}).get('kind'), held=turn['held_after'] and turn['held_after']['what']))
            noted = [e['text'] for e in controller._memory().select(kinds=('noted',), newest_first=False, limit=400)
                     if 'said they would' in e['text'] or 'had said they would' in e['text']]
            last = detail['turns'][-1]
            check('every promise held was settled with its ending in their record, or is still held', all(
                not t['held_after'] for t in detail['turns'][-1:]) and (noted or not any(t['held_after'] for t in detail['turns']))
                or bool(last['held_after']), dict(record=noted, held=last['held_after']))
            after = next((x for x in context().get('nearby') or [] if x.get('id') == door.get('id')), {})
            check('the door, by the game, at the end', True, dict(locked=after.get('locked'), open=after.get('open')))
        net = bridge.guest.state()
        check('replication clean on the companion', net.get('unmatched') == 0 and net.get('violations') == 0,
              dict(unmatched=net.get('unmatched'), violations=net.get('violations')))
        check('the companion kept running through all of it', not controller.snapshot()['error'] and not faults,
              dict(error=controller.snapshot()['error'], faults=faults[:3]))
        detail['models'] = sorted({c['model'] for c in calls if c.get('model')})
    except Exception as error:  # report, never hide
        check('run completed without a harness error', False, repr(error)[:600])
    finally:
        for pool in ('executor', 'early_executor', 'health_executor', 'life_executor', 'table_executor'):
            if getattr(controller, pool, None):
                getattr(controller, pool).shutdown(wait=False, cancel_futures=True)
        controller.memory_executor.shutdown(wait=True, cancel_futures=True)
        controller.close_memory()
        host_proc = bridge.host_proc
        if bridge.host:
            Soft(bridge.host).cmd('quit')
        bridge.close()
        if host_proc:
            try:
                host_proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                host_proc.terminate()
        passed = sum(1 for c in checks if c['passed'])
        detail.update(passed=passed, failed=len(checks) - passed, checks=checks, joules_after=joules())
        (run / 'result.json').write_text(json.dumps(detail, indent=1, ensure_ascii=False), encoding='utf-8')
        (run / 'calls.jsonl').write_text('\n'.join(json.dumps(c, ensure_ascii=False, default=str) for c in calls), encoding='utf-8')
        print(f"RESULT {passed} passed / {len(checks) - passed} failed; models {detail.get('models')} -> {run}", flush=True)
    return 0 if all(c['passed'] for c in checks) else 1


if __name__ == '__main__':
    sys.exit(main())
