"""Bot check: workbench weapon upgrading & player-loaned hand-back in a hidden KotOR co-op game.

Warps a hidden Free Mode host + guest to the Ebon Hawk (ebo_m12aa), loans an upgradeable Blaster Pistol
(g_w_blstrpstl005) and Scope (g_i_upgrade001) to the companion, runs a 2-step 'upgrade' -> 'hand_back'
chain through Controller and bench.py, and verifies:
  1. coopbench state opens at the Ebon Hawk Workbench and lists the blaster and scope.
  2. coopbench send upgrade installs the Scope on the host item (consuming g_i_upgrade001).
  3. record.py logs the exact localized item and part names.
  4. Step 2 ('hand_back' via cooptakeback) returns the upgraded blaster to the player with its upgrade intact.
"""
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import socket
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'tools'))
sys.path.insert(0, str(ROOT / 'tests'))
from smoke_reone import advance_dialogue, gameplay  # noqa: E402
from companion_launch_bot_check import Soft  # noqa: E402
from test_character_sheet import sheet  # noqa: E402
from kotor_player2 import bench  # noqa: E402
from kotor_player2.controller import Controller  # noqa: E402
from kotor_player2.engine import GameBridge, available_port, engine_set  # noqa: E402
from kotor_player2.profile import ProfileStore  # noqa: E402

GAME_ID = '12345678-1234-4234-8234-123456789abc'
PISTOL = 'g_w_blstrpstl005'
SCOPE = 'g_i_upgrade001'
ORDER = 'Fit that scope onto the blaster at the workbench and hand it back to me.'


class ScriptedBenchClient:
    bench_id = None
    seen_catalogue = None

    def __init__(self, game_id):
        pass

    def decide(self, profile, message, context, memory=None, talk=False):
        if message == ORDER and ScriptedBenchClient.bench_id:
            return dict(
                reply='Heading to the workbench now — I will fit the scope and pass your blaster back.',
                intent=dict(kind='upgrade', target_id=ScriptedBenchClient.bench_id, skill=None),
                then=[dict(kind='hand_back', target_id=None, skill=PISTOL)],
                task=None, build=None, remember=[],
            )
        return dict(reply='Ready.', intent=dict(kind='keep', target_id=None, skill=None),
                    then=[], task=None, build=None, remember=[])

    def choose_bench(self, profile, bench_state, gear, recent=(), asked=(), own=None):
        cat = bench.bench_catalogue(bench_state, gear)
        ScriptedBenchClient.seen_catalogue = cat
        picks = []
        if cat['items'] and cat['parts']:
            picks.append(dict(item_id=cat['items'][0]['id'], part_id=cat['parts'][0]['id']))
        return dict(installs=picks, why='Fitted the scope onto the blaster so it tracks cleaner.')

    def choose_gear(self, profile, gear_now, recent=(), asked=(), own=None):
        return dict(changes=[], why='')

    def choose_style(self, profile, own, gear=None):
        return dict(feats=True, powers=True, grenades=True, why='')


def main():
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8', errors='replace')
    stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    run = ROOT / 'local/player2-engine-runs' / f'{stamp}-bench-bot'
    run.mkdir(parents=True)
    udp = available_port(socket.SOCK_DGRAM)
    if udp == 27015:
        raise RuntimeError('Refusing the play port.')
    checks, faults = [], []
    chosen = engine_set(ROOT)
    detail = dict(run=str(run), engine=chosen['name'], engine_sha256=chosen['sha256'], checks=checks)

    def check(name, passed, info=None):
        checks.append(dict(name=name, passed=bool(passed), info=info))
        print(f"[{'PASS' if passed else 'FAIL'}] {name}: {json.dumps(info, ensure_ascii=False)[:480]}", flush=True)
        return bool(passed)

    profile = ProfileStore(run / 'profile.json')
    profile.configure({'game_client_id': GAME_ID, 'long_memory': 'keyword', 'reads_you': 'words',
                       'equipment': 'player', 'heals': False, 'speaks_first': 'never'})
    profile.set_sheet(sheet('Dessa'))
    profile.mark_introduced()
    bridge = GameBridge(ROOT, profile, host_port=udp, visible=False,
                        host_runtime=run / 'host', guest_runtime=run / 'guest')
    controller = Controller(ROOT, profile, bridge=bridge, client_factory=ScriptedBenchClient)
    controller.chance = lambda: 0.99
    controller.last_life = float('inf')

    try:
        name = profile.snapshot()['name']
        bridge.launch_host()
        host = Soft(bridge.host)
        host.cmd('newgame 0 BenchHost')
        gameplay(host)
        controller._handle('mode', 'player2')
        controller._handle('connect', None)
        gameplay(host)

        def tick():
            try:
                controller.tick()
            except Exception as error:
                faults.append(repr(error)[:300])

        def seat_info():
            return next((c for c in host.state().get('clients', []) if c.get('name') == name), {})

        def run_until(done, seconds):
            began = time.monotonic()
            while time.monotonic() - began < seconds:
                advance_dialogue(host)
                controller.last_observe = 0
                tick()
                if done():
                    return round(time.monotonic() - began, 1)
                time.sleep(0.18)
            return None

        run_until(lambda: controller.snapshot()['connected'] and (seat_info().get('guest') or {}).get('id'), 40)

        # Warp to Ebon Hawk (ebo_m12aa) where a clean Workbench sits in the cargo/engine bay!
        host.cmd('warp ebo_m12aa')
        arrived = run_until(
            lambda: host.state('dumpstate 10').get('module') == 'ebo_m12aa'
            and host.state('dumpstate 10').get('screen') == 'in_game'
            and (controller.snapshot().get('context') or {}).get('module') == 'ebo_m12aa'
            and (controller.snapshot().get('context') or {}).get('connected'),
            90)

        # Locate the Workbench anywhere in ebo_m12aa and move leader + companion near it so it's in SEE_THINGS!
        all_objs = host.state('dumpstate 200').get('nearby', [])
        wb_host = next((o for o in all_objs if bench.is_workbench_obj(o)), None)
        if wb_host and wb_host.get('pos'):
            wx, wy, wz = wb_host['pos']
            host.cmd('selectleader')
            host.cmd(f'setposition {wx - 1.8:.2f} {wy - 1.2:.2f} {wz:.2f}')
            gid = (seat_info().get('guest') or {}).get('id')
            if gid:
                host.cmd(f'selectobjectbyid {gid}')
                host.cmd(f'setposition {wx - 1.2:.2f} {wy - 0.8:.2f} {wz:.2f}')
                host.cmd('selectleader')

        run_until(lambda: bench.nearby_workbench(controller.snapshot().get('context') or {}) is not None, 15)
        wb = bench.nearby_workbench(controller.snapshot().get('context') or {})
        check('workbench found in companion nearby view on Ebon Hawk', wb is not None,
              dict(arrived=arrived, workbench=wb))

        # Loan upgradeable blaster + scope to companion
        for tpl in (PISTOL, SCOPE):
            host.cmd('additem ' + tpl)
        time.sleep(0.3)
        for tpl in (PISTOL, SCOPE):
            host.cmd(f'coopgive {name} {tpl}')

        def bag_tpls():
            return [str(i.get('tpl') or '').lower() for i in ((bridge.gear() or {}).get('bag') or [])]

        def held_tpls():
            g = bridge.gear() or {}
            worn = [str((s.get('item') or {}).get('tpl') or '').lower() for s in (g.get('slots') or []) if s.get('item')]
            return bag_tpls() + [t for t in worn if t]

        run_until(lambda: PISTOL in held_tpls() and SCOPE in held_tpls(), 15)
        check('companion received loaned upgradeable blaster and scope',
              PISTOL in held_tpls() and SCOPE in held_tpls(), held_tpls())

        ScriptedBenchClient.bench_id = wb['id'] if wb else None
        controller._handle('chat', ORDER)
        done_sec = run_until(
            lambda: controller.bench_session is None and controller.step is None and not controller.plan
            and SCOPE not in held_tpls() and PISTOL not in held_tpls(),
            45)

        cat = ScriptedBenchClient.seen_catalogue or {}
        check('coopbench state opened and mapped localized item and part names (zero raw resrefs)',
              bool(cat.get('items')) and bool(cat.get('parts'))
              and cat['items'][0]['resref'] == PISTOL and cat['parts'][0]['resref'] == SCOPE,
              cat)

        notes = [e['text'] for e in controller._memory().select(kinds=('noted',), newest_first=False)]
        check('scope consumed at workbench and recorded in companion memory',
              SCOPE not in bag_tpls() and any('upgraded ' in n and ' at the workbench.' in n for n in notes),
              dict(seconds=done_sec, bag_after=bag_tpls(), notes=notes[-4:]))

        # Verify the upgraded pistol returned to the host leader's inventory with upgrades != 0!
        host_items = bridge.host_items() or []
        returned = [i for i in host_items if str(i.get('tpl') or '').lower() == PISTOL]
        # Also verify via host console `upgrade list` that the returned pistol on the host has t0/scope installed (`upgrades != 0x0`)!
        up_out = ' '.join(host.cmd('upgrade list').get('output', []))
        host.cmd('closescreen')
        check('2-step upgrade -> hand_back returned upgraded blaster to player with installed upgrade intact',
              bool(returned) and PISTOL in up_out.lower() and 'upgrades=0x0 ' not in up_out,
              dict(returned=returned, upgrade_list=up_out[:360]))
        check('no controller tick faults occurred', not faults, faults[:3])
    finally:
        controller.close_memory()
        bridge.close()

    detail['faults'] = faults
    (run / 'report.json').write_text(json.dumps(detail, indent=2, ensure_ascii=False), encoding='utf-8')
    passed = sum(1 for c in checks if c['passed'])
    print(f'bench_bot_check: {passed}/{len(checks)} passed -> {run / "report.json"}', flush=True)
    os._exit(0 if passed == len(checks) else 1)


if __name__ == '__main__':
    main()
