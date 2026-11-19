"""Live check, Player2 answering, hidden game: a choice nobody prompted is given what bears on it (night-run queue
item 4). Early on the player asks them to learn something; the game then takes them through a few places; then a
level waits. The level's own request is read: whether the early request is among what it is given (found by
relevance, not by being among the newest eight notes), and whether the newest-eight way alone would have carried
it. What they chose and why is printed for a reader.

  python tools/situation_live_check.py [--profile NAME]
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
from kotor_player2.controller import Controller  # noqa: E402
from kotor_player2.engine import GameBridge, available_port, engine_set  # noqa: E402
from kotor_player2.player2 import Player2Client  # noqa: E402
from kotor_player2.profile import ProfileStore  # noqa: E402

REQUEST = 'Learn to treat injuries properly. I cannot keep patching us both up on my own.'
MARK = 'treat injuries properly'
PLACES = ('tar_m02aa', 'tar_m03aa', 'tar_m02ac')


def main():
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8', errors='replace')
    parser = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    parser.add_argument('--profile', default=None)
    args = parser.parse_args()
    if args.profile:
        os.environ['KOTOR_PLAYER2_AI_PROFILE'] = args.profile
    stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    run = ROOT / 'local/player2-engine-runs' / f"{stamp}-situation-{args.profile or 'default'}"
    run.mkdir(parents=True)
    chosen = engine_set(ROOT)
    udp = available_port(socket.SOCK_DGRAM)
    if udp == 27015:
        raise RuntimeError('Refusing the play port.')
    checks, faults, calls = [], [], []
    detail = dict(run=str(run), engine=chosen['name'], ai_profile=args.profile, joules_before=joules())

    def check(name, passed, info=None):
        checks.append(dict(name=name, passed=bool(passed), detail=info))
        print(f"[{'PASS' if passed else 'FAIL'}] {name}: {json.dumps(info, ensure_ascii=False)[:900]}", flush=True)
        return bool(passed)

    def mind(game_id):
        client = Player2Client(game_id, ai_profile=args.profile)
        real = client._structured

        def traced(messages, name, *rest, **named):
            got = real(messages, name, *rest, **named)
            calls.append(dict(at=round(time.monotonic(), 2), name=name, model=client.last_model, messages=messages,
                              answer=copy.deepcopy(got)))
            return got
        client._structured = traced
        return client

    earlier = sorted((ROOT / 'local/player2-engine-runs').glob('*-quest-hidden'))
    source = next((p / 'profile.json' for p in reversed(earlier) if (p / 'profile.json').exists()), None)
    if source:
        shutil.copy(source, run / 'profile.json')
    profile = ProfileStore(run / 'profile.json')
    real = json.loads((ROOT / 'local/player2/profile.json').read_text(encoding='utf-8'))
    profile.configure({'game_client_id': real['game_client_id'], 'speaks_first': 'never', 'level_ups': 'companion'})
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
        host.cmd('newgame 0 SituationHost')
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
        before = len(profile.snapshot()['history'])
        host.cmd('coopsay ' + REQUEST)
        took = run_until(lambda: len(profile.snapshot()['history']) >= before + 2 and not controller.pending, 300)
        reply = profile.snapshot()['history'][-1]['content'] if took is not None else ''
        print(f'  typed: {REQUEST}\n  {name}: {reply}', flush=True)
        check('they answered the request', bool(reply), dict(reply=reply, seconds=took))
        for place in PLACES:
            host.cmd('warp ' + place)
            took = run_until(lambda: host.state('dumpstate 10').get('module') == place and context().get('module') == place
                             and context().get('connected') and not controller.pending, 240)
            check(f'both arrived at {place}', took is not None, dict(seconds=took))
            run_until(lambda: False, 5)
        notes = profile.snapshot()['memories']
        detail['newest_eight'] = notes[-8:]
        old_way = any(MARK in n.lower() or 'treat injur' in n.lower() for n in notes[-8:])
        print(f'  newest eight notes would have carried it: {old_way}', flush=True)
        level_before = (context().get('own_sheet') or {}).get('level')
        mark = len(calls)
        host.cmd('givexp 1000')
        took = run_until(lambda: any(c['name'] == 'companion_level' for c in calls[mark:]) and not controller.pending, 300)
        asked_call = next((c for c in calls[mark:] if c['name'] == 'companion_level'), None)
        check('a level waited and they were asked about it', asked_call is not None, dict(seconds=took, level_before=level_before))
        if asked_call:
            system = asked_call['messages'][0]['content']
            noted = system.split('WHAT THEY HAVE ASKED OF YOU OR YOU HAVE NOTED', 1)[-1]
            detail['level_noted'] = noted
            check('the early request is in what the level is given', MARK in noted.lower() or 'treat injur' in noted.lower(),
                  dict(noted=noted[:800], newest_eight_had_it=old_way))
            answer = asked_call['answer'] or {}
            print(f"  {name} chose: skills {answer.get('skills')} feats {answer.get('feats')}\n  why: {answer.get('why')}", flush=True)
            detail['choice'] = answer
            run_until(lambda: (context().get('own_sheet') or {}).get('level') not in (None, level_before), 120)
            check('the level was taken, by the game', (context().get('own_sheet') or {}).get('level') not in (None, level_before),
                  dict(level=(context().get('own_sheet') or {}).get('level'), action=controller.snapshot().get('last_action')))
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
