"""Bot check: stealth infiltration, belt/skill gating, combat break, and 3-step skill chain (zero Player2 calls).

Verifies in a disposable hidden KotOR Free Mode session on the Wave 2 engine:
  1. Without a Stealth Field Generator belt worn, `stealth` ('on') is refused by the host in plain in-world words.
  2. With `g_i_belt010` worn on slot 10 and Stealth ranks granted, `coopstealth 1` cloaks the companion and `coopsheet` reports `"stealthed": true`.
  3. Entering combat (`coopduel start`) breaks stealth on the host and refreshes `coopsheet.stealthed` to `false`.
  4. In `tar_m02aa` (Taris South Apartments), a 3-step `stealth on -> use_skill security <locked_id> -> follow` chain cloaks in stealth, unlocks a locked apartment door/container, and resumes following with zero controller tick faults.
"""
from datetime import datetime, timezone
import json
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
from kotor_player2.controller import Controller  # noqa: E402
from kotor_player2.engine import GameBridge, available_port, discard_engine_copy, engine_set  # noqa: E402
from kotor_player2.profile import ProfileStore  # noqa: E402

GAME_ID = '12345678-1234-4234-8234-123456789abc'
STEALTH_BELT = 'g_i_belt010'
CHAIN_ORDER = 'Cloak up, pick that lock, and come back to me.'


class ScriptedStealthClient:
    lock_id = None

    def __init__(self, game_id):
        pass

    def decide(self, profile, message, context, memory=None, talk=False):
        if message == CHAIN_ORDER and ScriptedStealthClient.lock_id:
            return dict(
                reply='Slipping under cloak to pick that lock, then right back beside you.',
                intent=dict(kind='stealth', target_id=None, skill='on'),
                then=[
                    dict(kind='use_skill', target_id=ScriptedStealthClient.lock_id, skill='security'),
                    dict(kind='follow', target_id=None, skill=None),
                ],
                task=None, build=None, remember=[],
            )
        return dict(reply='Ready.', intent=dict(kind='keep', target_id=None, skill=None),
                    then=[], task=None, build=None, remember=[])

    def choose_gear(self, profile, gear_now, recent=(), asked=(), own=None):
        return dict(changes=[], why='')

    def choose_style(self, profile, own, gear=None):
        return dict(feats=True, powers=True, grenades=True, why='')


def main():
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8', errors='replace')
    stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    run = ROOT / 'local/player2-engine-runs' / f'{stamp}-stealth-bot'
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
                       'equipment': 'player', 'level_ups': 'player', 'heals': False, 'speaks_first': 'never'})
    profile.set_sheet(sheet('Dessa'))
    profile.mark_introduced()
    bridge = GameBridge(ROOT, profile, host_port=udp, visible=False,
                        host_runtime=run / 'host', guest_runtime=run / 'guest')
    controller = Controller(ROOT, profile, bridge=bridge, client_factory=ScriptedStealthClient)
    controller.chance = lambda: 0.99
    controller.last_life = float('inf')

    try:
        name = profile.snapshot()['name']
        bridge.launch_host()
        host = Soft(bridge.host)
        host.cmd('newgame 0 StealthHost')
        gameplay(host)
        controller._handle('mode', 'player2')
        controller._handle('connect', None)
        gameplay(host)

        def tick():
            try:
                controller.tick()
            except Exception as error:
                faults.append(repr(error)[:300])

        def seat():
            return next((c.get('guest') or {} for c in host.state().get('clients', []) if c.get('name') == name), {})

        def run_until(done, seconds):
            began = time.monotonic()
            while time.monotonic() - began < seconds:
                advance_dialogue(host)
                controller.last_observe = 0
                tick()
                if done():
                    return round(time.monotonic() - began, 1)
                time.sleep(0.16)
            return None

        run_until(lambda: controller.snapshot()['connected'] and seat().get('id'), 40)
        guest_id = seat()['id']
        leader_id = host.state('dumpstate').get('leader')
        host.cmd(f'grantall {guest_id} 25 50')
        host.cmd(f'grantall {leader_id} 25 50')
        run_until(lambda: bool((bridge.sheet() or {}).get('skills')), 15)
        bridge.own_sheet = bridge.sheet()

        # 1. Without a Stealth Field Generator belt worn, host refuses stealth and bridge reports plain words
        refused_msg = ''
        try:
            bridge.intent(dict(kind='stealth', target_id=None, skill='on'))
        except ValueError as error:
            refused_msg = str(error)
        check('stealth refused without stealth belt in plain in-world words',
              'no stealth field generator on your belt' in refused_msg,
              dict(refused=refused_msg, stealthed=(bridge.sheet() or {}).get('stealthed')))

        # 2. Give & equip Stealth Field Generator belt (slot 10), then cloak and verify coopsheet.stealthed == True!
        host.cmd('selectleader')
        host.cmd('additem ' + STEALTH_BELT)
        time.sleep(0.25)
        host.cmd(f'coopgive {name} {STEALTH_BELT}')
        run_until(lambda: any(str(i.get('tpl') or '').lower() == STEALTH_BELT for i in ((bridge.gear() or {}).get('bag') or [])), 12)
        bridge.wear(STEALTH_BELT, 10)
        cloaked_msg = bridge.intent(dict(kind='stealth', target_id=None, skill='on'))
        cloaked_sec = run_until(lambda: bool((bridge.sheet() or {}).get('stealthed')), 8)
        bridge.own_sheet = bridge.sheet()
        check('equipping stealth belt + Stealth skill cloaks companion and sets coopsheet.stealthed',
              cloaked_sec is not None and bool((bridge.own_sheet or {}).get('stealthed')),
              dict(seconds=cloaked_sec, msg=cloaked_msg, stealthed=(bridge.own_sheet or {}).get('stealthed')))

        # 3. Attacking / entering combat breaks stealth and refreshes own_sheet.stealthed to False!
        host.cmd(f'coopduel start {leader_id} {guest_id}')
        bridge.guest.cmd(f'coopuse {leader_id}')
        broke_sec = run_until(
            lambda: not bool((((controller.snapshot().get('context') or {}).get('own_sheet') or {}).get('stealthed'))),
            12)
        host.cmd('coopduel end')
        run_until(lambda: not bool((controller.snapshot().get('context') or {}).get('fighting')), 10)
        check('combat breaks stealth on host and refreshes own_sheet.stealthed to false',
              broke_sec is not None and not bool((bridge.sheet() or {}).get('stealthed')),
              dict(seconds=broke_sec, stealthed=(bridge.sheet() or {}).get('stealthed')))

        # 4. Warp to Taris South Apartments (tar_m02aa) and run 3-step stealth -> security -> follow chain!
        host.cmd('warp tar_m02aa')
        gameplay(host)
        run_until(lambda: (bridge.observe().get('module') or '').lower() == 'tar_m02aa' and seat().get('id'), 45)
        guest_id = seat()['id']
        leader_id = host.state('dumpstate').get('leader')
        host.cmd(f'grantall {guest_id} 25 50')
        host.cmd(f'grantall {leader_id} 25 50')
        run_until(lambda: bool((bridge.sheet() or {}).get('skills')), 10)
        bridge.own_sheet = bridge.sheet()
        worn_belt = next((s.get('item') for s in ((bridge.gear() or {}).get('slots') or []) if s.get('slot') == 10), None)
        if not worn_belt:
            host.cmd('selectleader')
            host.cmd('additem ' + STEALTH_BELT)
            time.sleep(0.25)
            host.cmd(f'coopgive {name} {STEALTH_BELT}')
            run_until(lambda: any(str(i.get('tpl') or '').lower() == STEALTH_BELT for i in ((bridge.gear() or {}).get('bag') or [])), 10)
            bridge.wear(STEALTH_BELT, 10)

        # Pick a Security-unlockable door or container in tar_m02aa (keyRequired == False on host dumpstate)
        pickable_ids = {x['id'] for x in host.state('dumpstate 120').get('nearby', [])
                        if x.get('type') in ('door', 'placeable') and x.get('locked') is True and not x.get('keyRequired')}
        lock_near = next((x for x in ((controller.snapshot().get('context') or {}).get('nearby') or [])
                          if x.get('id') in pickable_ids and x.get('locked') is True), None)
        if not lock_near:
            far_locks = [x for x in host.state('dumpstate 120').get('nearby', [])
                         if x.get('id') in pickable_ids and x.get('pos')]
            if far_locks:
                lx, ly, lz = far_locks[0]['pos']
                lp = (bridge.observe().get('leader') or {}).get('pos') or [lx, ly, lz]
                dx, dy = lp[0] - lx, lp[1] - ly
                norm = max(0.01, (dx * dx + dy * dy) ** 0.5)
                gx, gy = lx + 2.2 * dx / norm, ly + 2.2 * dy / norm
                host.cmd(f'selectobjectbyid {leader_id}')
                host.cmd(f'setposition {gx:.3f} {gy:.3f} {lz:.3f}')
                host.cmd(f'selectobjectbyid {guest_id}')
                host.cmd(f'setposition {gx:.3f} {gy:.3f} {lz:.3f}')
                host.cmd('selectleader')
                run_until(lambda tid=far_locks[0]['id']: any(
                    x.get('id') == tid and x.get('locked') is True
                    for x in ((controller.snapshot().get('context') or {}).get('nearby') or [])), 6)
                lock_near = next((x for x in ((controller.snapshot().get('context') or {}).get('nearby') or [])
                                  if x.get('id') == far_locks[0]['id']), None)

        run_until(lambda: not controller.pending and not ((controller.snapshot().get('context') or {}).get('fighting')), 10)
        bridge.own_sheet = bridge.sheet()
        ScriptedStealthClient.lock_id = lock_near['id'] if lock_near else None
        controller._handle('chat', CHAIN_ORDER)
        chain_sec = run_until(
            lambda: controller.step is None and not controller.plan
            and any('unlocked now' in e['text']
                    for e in controller._memory().select(kinds=('noted',), newest_first=False)),
            35)
        if (bridge.sheet() or {}).get('stealthed'):
            bridge.intent(dict(kind='stealth', target_id=None, skill='off'))
            run_until(lambda: not bool((bridge.sheet() or {}).get('stealthed')), 6)
        notes = [e['text'] for e in controller._memory().select(kinds=('noted',), newest_first=False)]
        check('3-step stealth -> security -> follow chain cloaks, unlocks locked target, and resumes following with zero faults',
              lock_near is not None and chain_sec is not None and not faults
              and any('unlocked now' in n for n in notes),
              dict(seconds=chain_sec, target=lock_near, last_action=controller.snapshot()['last_action'],
                   notes=notes[-5:], faults=faults[:3]))
    finally:
        controller.close_memory()
        bridge.close()
        for sub in ('host', 'guest'):
            if (run / sub).is_dir():
                try:
                    discard_engine_copy(run / sub)
                except Exception:
                    pass

    detail['faults'] = faults
    (run / 'report.json').write_text(json.dumps(detail, indent=2, ensure_ascii=False), encoding='utf-8')
    passed = sum(1 for c in checks if c['passed'])
    print(f"\nstealth_bot_check: {passed}/{len(checks)} passed -> {run / 'report.json'}")
    return 0 if passed == len(checks) else 1


if __name__ == '__main__':
    raise SystemExit(main())
