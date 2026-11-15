"""Live run, with Player2 and a hidden game: one companion levels itself from 1 to 20, and every choice is kept
with the reason they gave, to be read and judged.

Runs the same code Play-KotOR-Companion runs (GameBridge, the controller's tick), hidden, on a free UDP port and in
disposable copies. The test character starts at level 1; the host is given the experience of level 20, so nineteen
levels wait, one behind the other. Each is theirs to take: what the game offered, what they picked, what the host
made of it, and why they say they picked it are written down. Only what code can fairly judge is marked pass or
fail; whether the choices are good ones is for a reader.

  python tools/level_run_live_check.py [--profile NAME] [--levels 20]
"""
import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import socket
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'tools'))
sys.path.insert(0, str(ROOT / 'tests'))
from smoke_reone import advance_dialogue, gameplay  # noqa: E402
from companion_launch_bot_check import Soft  # noqa: E402
from played_session_check import joules  # noqa: E402
from test_character_sheet import sheet as persona  # noqa: E402
from kotor_player2.build import legal_level_choice, level_line  # noqa: E402
from kotor_player2.controller import Controller  # noqa: E402
from kotor_player2.engine import GameBridge, available_port, engine_set  # noqa: E402
from kotor_player2.player2 import Player2Client  # noqa: E402
from kotor_player2.profile import ProfileStore  # noqa: E402

XP_FOR = lambda level: level * (level - 1) // 2 * 1000  # noqa: E731  the game's own table: 190,000 for level 20
FLOOR = 3000   # joules: nothing is asked of Player2 below this


def main():
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8', errors='replace')
    parser = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    parser.add_argument('--profile', default=None, help='a Player2 AI config profile (default: the app\'s own model)')
    parser.add_argument('--levels', type=int, default=20)
    args = parser.parse_args()
    stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    run = ROOT / 'local/player2-engine-runs' / f'{stamp}-level-run'
    run.mkdir(parents=True)
    chosen = engine_set(ROOT)
    udp = available_port(socket.SOCK_DGRAM)
    if udp == 27015:
        raise RuntimeError('Refusing the play port.')
    key = json.loads((ROOT / 'local/player2/profile.json').read_text(encoding='utf-8'))['game_client_id']
    checks, faults, taken, made = [], [], [], []
    before = joules()
    detail = dict(run=str(run), engine=chosen['name'], engine_sha256=chosen['sha256'], profile=args.profile)

    def check(name, passed, info=None):
        checks.append(dict(name=name, passed=bool(passed), detail=info))
        print(f"[{'PASS' if passed else 'FAIL'}] {name}: {json.dumps(info, ensure_ascii=False)[:600]}", flush=True)
        return bool(passed)

    def mind(game_id):
        client = Player2Client(game_id, ai_profile=args.profile)
        made.append(client)
        return client

    profile = ProfileStore(run / 'profile.json')
    profile.configure({'game_client_id': key, 'speaks_first': 'never', 'thoughts': False})
    profile.set_sheet(persona())
    profile.mark_introduced()
    bridge = GameBridge(ROOT, profile, host_port=udp, visible=False, host_runtime=run / 'host', guest_runtime=run / 'guest')
    controller = Controller(ROOT, profile, bridge=bridge, client_factory=mind)
    take = controller._take_level

    def watched(options, picked, note):
        """Every level as it is taken: what was offered, what they picked, what the host would allow of it."""
        choice, summary = legal_level_choice(options, picked)
        taken.append(dict(level=options.get('level'), offered=options, picked=picked, sent=choice, line=level_line(summary),
                          theirs=summary.get('theirs'), why=(picked or {}).get('why') if isinstance(picked, dict) else None, note=note))
        print(f"[LEVEL {options.get('level')}] {level_line(summary)} | theirs={summary.get('theirs')} | why: {(picked or {}).get('why') if isinstance(picked, dict) else None}", flush=True)
        return take(options, picked, note)

    controller._take_level = watched
    try:
        name = profile.snapshot()['name']
        bridge.launch_host()
        host = Soft(bridge.host)
        host.cmd('newgame 0 LevelHost')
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
                tick()
                if done():
                    return round(time.monotonic() - began, 1)
                time.sleep(0.15)
            return None

        def own():
            return (controller.snapshot().get('context') or {}).get('own_sheet') or {}

        run_until(lambda: controller.snapshot()['connected'] and own().get('level'), 60)
        first = own()
        check('they start at level 1', first.get('level') == 1, dict(level=first.get('level'), classes=first.get('classes')))
        host.cmd('selectleader')
        host.cmd(f'givexp {XP_FOR(args.levels)}')
        began = time.monotonic()
        stalled = time.monotonic()
        seen = 1
        while (own().get('level') or 1) < args.levels and time.monotonic() - began < 60 * 40:
            if joules() is not None and joules() < FLOOR:
                check('enough joules to go on', False, 'stopped: below the floor')
                break
            run_until(lambda: (own().get('level') or 1) > seen, 20)
            if (own().get('level') or 1) > seen:
                seen, stalled = own()['level'], time.monotonic()
            elif time.monotonic() - stalled > 240:
                check('they went on levelling', False, dict(stuck_at=seen, last=controller.snapshot()['last_action'], error=controller.snapshot()['error'], faults=faults[-2:]))
                break
        last = own()
        check(f'they reached level {args.levels} by their own choices', last.get('level') == args.levels,
              dict(level=last.get('level'), classes=last.get('classes'), minutes=round((time.monotonic() - began) / 60, 1)))
        check('every level was taken with picks of their own, not the game\'s', taken and all(t['theirs'] for t in taken),
              [t['level'] for t in taken if not t['theirs']])
        check('they gave a reason at every level', taken and all((t['why'] or '').strip() for t in taken), [t['level'] for t in taken if not (t['why'] or '').strip()])
        refused = [t for t in taken if 'refused' in (t['note'] or '')]
        check('the host refused none of their picks', not refused, [(t['level'], t['note']) for t in refused])
        detail['final'] = dict(level=last.get('level'), classes=last.get('classes'), abilities=last.get('abilities'),
                               skills=[(s.get('name'), s.get('rank')) for s in last.get('skills', [])],
                               feats=[f.get('name') for f in last.get('feats', [])], powers=[p.get('name') for p in last.get('powers', [])],
                               hp=last.get('maxHp'), force=last.get('maxForce'))
        print('[FINAL] ' + json.dumps(detail['final'], ensure_ascii=False), flush=True)
    except Exception as error:  # report, never hide
        check('run completed without a harness error', False, repr(error)[:600])
    finally:
        controller.executor.shutdown(wait=False, cancel_futures=True)
        controller.health_executor.shutdown(wait=False, cancel_futures=True)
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
        after = joules()
        passed = sum(1 for c in checks if c['passed'])
        detail.update(passed=passed, failed=len(checks) - passed, checks=checks, taken=taken, faults=faults[:10],
                      model=next((c.last_model for c in made if getattr(c, 'last_model', None)), None), joules=dict(before=before, after=after))
        (run / 'report.json').write_text(json.dumps(detail, indent=1, ensure_ascii=False), encoding='utf-8')
        print(f"RESULT {passed} passed / {len(checks) - passed} failed on {detail['model']}. Joules {before} -> {after}. -> {run / 'report.json'}", flush=True)
    return 0 if checks and all(c['passed'] for c in checks) else 1


if __name__ == '__main__':
    sys.exit(main())
