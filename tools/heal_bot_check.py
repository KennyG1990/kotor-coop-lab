"""Bot check: the companion sees to wounds (heal.py).

Runs the same code Play-KotOR-Companion runs (GameBridge, the controller's tick), hidden, on a free UDP port and in
disposable copies. No Player2 call is made: seeing to a wound is a reflex, and what is under test is the game.

  1. the game says what using each thing they carry does (heals, attacks)
  2. their partner badly hurt: they use a medpac on them; the partner's health rises, one medpac is gone, it is in
     their record, and their partner owes them for it
  3. badly hurt themselves: they use one on themselves
  4. with nobody badly hurt nothing is used, and a grenade is never used for it

  python tools/heal_bot_check.py [--engine-dir <folder holding host/ and join/ of a build not yet staged>]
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
from smoke_reone import gameplay  # noqa: E402
from companion_launch_bot_check import Soft  # noqa: E402
from loot_bot_check import GAME_ID, Scripted, use_build  # noqa: E402
from test_character_sheet import sheet  # noqa: E402
from kotor_player2 import heal  # noqa: E402
from kotor_player2.controller import Controller  # noqa: E402
from kotor_player2.engine import GameBridge, available_port, engine_set  # noqa: E402
from kotor_player2.profile import ProfileStore, debt  # noqa: E402

MEDPAC, GRENADE = 'g_i_medeqpmnt01', 'g_w_fraggren01'


def main():
    parser = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    parser.add_argument('--engine-dir', default=None)
    args = parser.parse_args()
    stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    run = ROOT / 'local/player2-engine-runs' / f'{stamp}-heal'
    run.mkdir(parents=True)
    chosen = use_build(args.engine_dir) if args.engine_dir else engine_set(ROOT)
    udp = available_port(socket.SOCK_DGRAM)
    if udp == 27015:
        raise RuntimeError('Refusing the play port.')
    checks, faults = [], []
    detail = dict(run=str(run), engine=chosen['name'], engine_sha256=chosen['sha256'])

    def check(name, passed, info=None):
        checks.append(dict(name=name, passed=bool(passed), detail=info))
        print(f"[{'PASS' if passed else 'FAIL'}] {name}: {json.dumps(info, ensure_ascii=False)[:520]}", flush=True)
        return bool(passed)

    profile = ProfileStore(run / 'profile.json')
    profile.configure({'game_client_id': GAME_ID, 'long_memory': 'keyword', 'reads_you': 'words', 'equipment': 'player'})
    profile.set_sheet(sheet())
    profile.mark_introduced()
    bridge = GameBridge(ROOT, profile, host_port=udp, visible=False, host_runtime=run / 'host', guest_runtime=run / 'guest')
    controller = Controller(ROOT, profile, bridge=bridge, client_factory=Scripted)
    try:
        name = profile.snapshot()['name']
        bridge.launch_host()
        host = Soft(bridge.host)
        host.cmd('newgame 0 HealHost')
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
                tick()
                if done():
                    return round(time.monotonic() - began, 1)
                time.sleep(0.1)
            return None

        def seen(who):
            return heal.state_of((controller.snapshot().get('context') or {}).get(who))

        def carried(tpl):
            return sum(i.get('stack', 1) for i in (bridge.gear() or {}).get('bag', []) if i['tpl'].lower() == tpl)

        def noted():
            return [e['text'] for e in controller._memory().select(kinds=('noted',), newest_first=False)]

        run_until(lambda: controller.snapshot()['connected'] and seen('own') and seen('leader'), 60)
        gameplay(host)
        for tpl in (MEDPAC, MEDPAC, MEDPAC, GRENADE):
            host.cmd('additem ' + tpl)
        time.sleep(0.5)
        gave = [host.cmd(f'coopgive {name} {tpl}').get('output') for tpl in (MEDPAC, MEDPAC, MEDPAC, GRENADE)]
        run_until(lambda: carried(MEDPAC) >= 3 and carried(GRENADE) >= 1, 20)
        uses = {i['tpl'].lower(): i.get('use') for i in (bridge.gear() or {}).get('bag', [])}
        check('the game says what using each thing they carry does', uses.get(MEDPAC) == 'heal' and uses.get(GRENADE) == 'attack', dict(uses=uses, gave=gave))
        run_until(lambda: len(heal.healing(controller.snapshot().get('gear'))) > 0, 20)

        # ---- 4 (first part). Nobody is hurt.
        run_until(lambda: False, 6)
        check('with nobody badly hurt nothing is used', carried(MEDPAC) == 3 and not noted(), dict(medpacs=carried(MEDPAC), noted=noted()))

        def wounded(who, hp, target=''):
            """Hold one of them badly hurt until something that heals has been used (health comes back by itself
            here, faster than a small test character can be seen to), then let go and see what it took."""
            had = carried(MEDPAC)
            began = time.monotonic()
            while time.monotonic() - began < 30 and carried(MEDPAC) == had:
                host.cmd(f'setvitals hp={hp}{target}')
                tick()
                time.sleep(0.2)
            took = round(time.monotonic() - began, 1)
            run_until(lambda: False, heal.BRAIN_WAIT + heal.AGAIN + 2)      # time for a second one to be spent, if it were going to be
            return dict(seconds=took, used=had - carried(MEDPAC), now=seen(who), last=controller.snapshot()['last_action'], faults=faults[:2])

        # ---- 2. Their partner is badly hurt.
        result = wounded('leader', 2)
        check('their partner badly hurt, one medpac is used on them and it heals', result['used'] == 1 and (result['now'] or (0, 0))[1] > 2, result)
        record = next((text for text in noted() if ' used ' in text and ' on ' in text and 'themselves' not in text), None)
        check('it is in their record, with how their partner stood', bool(record) and 'who was badly hurt' in record, record)
        owed = debt(profile.snapshot()['bond'])
        check('and their partner owes them for it', any('when they were at 2 of' in cause for cause in owed['by_partner']), owed['by_partner'][-2:])

        # ---- 3. They are badly hurt themselves.
        body = (controller.snapshot().get('context') or {}).get('own', {}).get('id')
        result = wounded('own', 1, f' @{body}')
        check('badly hurt themselves, one is used on them', result['used'] == 1 and (result['now'] or (0, 0))[1] > 1, result)
        check('and that is in their record too', any('on themselves, at 1 of' in text for text in noted()), noted()[-2:])

        # ---- 4. Nothing more, and never the grenade.
        left = carried(MEDPAC)
        run_until(lambda: False, heal.AGAIN + 4)
        run_until(lambda: (controller.snapshot().get('context') or {}).get('own') and bridge.gear(), 60)   # their body back, if a scene took it
        check('healed, nothing more is used', carried(MEDPAC) == left, dict(medpacs=carried(MEDPAC), own=seen('own'), partner=seen('leader')))
        check('a grenade is never used for it', carried(GRENADE) == 1, carried(GRENADE))
        net = bridge.guest.state()
        check('replication clean on the companion', net.get('unmatched') == 0 and net.get('violations') == 0,
              dict(unmatched=net.get('unmatched'), violations=net.get('violations')))
        check('the companion program ran through all of it without a fault', not controller.snapshot()['error'] and not faults,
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
            Soft(bridge.host).cmd('quit')
        bridge.close()
        if host_proc:
            try:
                host_proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                host_proc.terminate()
        passed = sum(1 for c in checks if c['passed'])
        detail.update(passed=passed, failed=len(checks) - passed, checks=checks)
        (run / 'result.json').write_text(json.dumps(detail, indent=1, ensure_ascii=False), encoding='utf-8')
        print(f'RESULT {passed} passed / {len(checks) - passed} failed -> {run}', flush=True)
    return 0 if all(c['passed'] for c in checks) else 1


if __name__ == '__main__':
    sys.exit(main())
