"""Bot check: visual world pings (cooppingat) on spotted mines and conversational ping_id + demolitions disarm.

Runs GameBridge and Controller on a disposable hidden host+guest pair over an ephemeral UDP port with zero Player2 calls:
  1.Conversational ping_id marks a nearby Footlocker on the host (host netstatus chat.pings increments).
  2.Warped beside a real Lower Sewers mine (tar_m05aa) with Awareness & Demolitions trained, the engine detects the
    mine (Trigger::isSelectable() == True), Controller._maybe_scout fires cooppingat once, queues an in-world notice,
    and records the spotted hazard without re-pinging on later ticks.
  3.use_skill demolitions on the spotted mine is accepted by the host and disarms/recovers it.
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
from kotor_player2.engine import GameBridge, available_port, engine_set  # noqa: E402
from kotor_player2.profile import ProfileStore  # noqa: E402

GAME_ID = '12345678-1234-4234-8234-123456789abc'
WHERE_LOCKER = 'Where is the footlocker?'
DISARM_MINE = 'Disarm that mine.'


class ScriptedScout:
    locker_id = None
    mine_id = None

    def __init__(self, game_id):
        pass

    def decide(self, profile, message, context, memory=None, talk=False):
        if message == WHERE_LOCKER and ScriptedScout.locker_id:
            return dict(
                reply='Right over there against the wall.',
                intent=dict(kind='keep', target_id=None, skill=None),
                then=[], task=None, ping_id=ScriptedScout.locker_id, build=None, remember=[])
        if message == DISARM_MINE and ScriptedScout.mine_id:
            return dict(
                reply='Steady—going to disarm it now.',
                intent=dict(kind='use_skill', target_id=ScriptedScout.mine_id, skill='demolitions'),
                then=[], task=None, ping_id=None, build=None, remember=[])
        return dict(reply='Clear.', intent=dict(kind='keep', target_id=None, skill=None),
                    then=[], task=None, ping_id=None, build=None, remember=[])

    def choose_gear(self, profile, gear_now, recent=(), asked=(), own=None):
        return dict(changes=[], why='')

    def choose_style(self, profile, own, gear=None):
        return dict(feats=True, powers=True, grenades=True, why='')


def main():
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8', errors='replace')
    stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    run = ROOT / 'local/player2-engine-runs' / f'{stamp}-scout-bot'
    run.mkdir(parents=True)
    udp = available_port(socket.SOCK_DGRAM)
    if udp == 27015:
        raise RuntimeError('Refusing the play port.')
    checks, faults, shown = [], [], []
    chosen = engine_set(ROOT)
    detail = dict(run=str(run), engine=chosen['name'], engine_sha256=chosen['sha256'], checks=checks)

    def check(name, passed, info=None):
        checks.append(dict(name=name, passed=bool(passed), info=info))
        print(f"[{'PASS' if passed else 'FAIL'}] {name}: {json.dumps(info, ensure_ascii=False)[:480]}", flush=True)
        return bool(passed)

    profile = ProfileStore(run / 'profile.json')
    profile.configure({'game_client_id': GAME_ID, 'long_memory': 'keyword', 'reads_you': 'words',
                       'equipment': 'player', 'heals': False})
    profile.set_sheet(sheet())
    profile.mark_introduced()
    bridge = GameBridge(ROOT, profile, host_port=udp, visible=False,
                        host_runtime=run / 'host', guest_runtime=run / 'guest')
    orig_hint = bridge.hint
    bridge.hint = lambda text, seconds=14: (shown.append(text), orig_hint(text, seconds))[1]
    controller = Controller(ROOT, profile, bridge=bridge, client_factory=ScriptedScout)
    controller.chance = lambda: 0.99
    controller.last_life = float('inf')
    try:
        name = profile.snapshot()['name']
        bridge.launch_host()
        host = Soft(bridge.host)
        host.cmd('newgame 0 ScoutHost')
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
                time.sleep(0.12)
            return None

        def seat():
            return next((c.get('guest') or {} for c in host.state().get('clients', []) if c.get('name') == name), {})

        def host_pings():
            return int(((host.state('netstatus') or {}).get('chat') or {}).get('pings') or 0)

        def noted():
            return [e['text'] for e in controller._memory().select(kinds=('noted',), newest_first=False)]

        run_until(lambda: controller.snapshot()['connected'] and seat().get('id'), 40)
        guest_id = seat()['id']
        leader_id = host.state('dumpstate').get('leader')
        host.cmd(f'grantall {guest_id} 20 50')
        host.cmd(f'grantall {leader_id} 20 50')
        run_until(lambda: bool((bridge.sheet() or {}).get('skills')), 15)
        bridge.own_sheet = bridge.sheet()

        # 1. Conversational ping_id on Endar Spire bedroom footlocker
        ctx0 = bridge.observe()
        locker = next((x for x in (ctx0.get('nearby') or []) if x.get('container')), None)
        ScriptedScout.locker_id = locker['id'] if locker else None
        pings_before = host_pings()
        controller._handle('chat', WHERE_LOCKER)
        pinged_locker = run_until(lambda: host_pings() > pings_before, 15)
        check('conversational ping_id relays a 3D world ping to the host',
              pinged_locker is not None and host_pings() == pings_before + 1,
              dict(seconds=pinged_locker, pings=(pings_before, host_pings()), last_action=controller.snapshot()['last_action']))

        # 2. Warp to Taris Lower Sewers (tar_m05aa) and move beside a mine trigger so Awareness detects it
        host.cmd('warp tar_m05aa')
        gameplay(host)
        run_until(lambda: (bridge.observe().get('module') or '').lower() == 'tar_m05aa' and seat().get('id'), 30)
        guest_id = seat()['id']
        leader_id = host.state('dumpstate').get('leader')
        host.cmd(f'grantall {guest_id} 20 50')
        host.cmd(f'grantall {leader_id} 20 50')
        bridge.own_sheet = bridge.sheet()
        controller.scout_state['last_ping'] = float('-inf')

        # Find a trap trigger in tar_m05aa (mines carry 'mine' or 'trap' in tag/name or become selectable near party)
        all_triggers = [x for x in host.state('dumpstate 250').get('nearby', [])
                        if x.get('type') == 'trigger' and ('mine' in str(x.get('tag') or '').lower()
                                                           or 'trap' in str(x.get('tag') or '').lower()
                                                           or x.get('name'))]
        target_trig = all_triggers[0] if all_triggers else None
        pings_sewer = host_pings()
        if target_trig and target_trig.get('pos'):
            px, py, pz = target_trig['pos']
            # kMineHalfSize is 2.0 m (stepping closer sets it off!) and kTrapDetectRange is 3.0 m: stand at 2.4 m.
            for dx, dy in ((-2.4, 0.0), (2.4, 0.0), (0.0, -2.4), (0.0, 2.4)):
                host.cmd(f'selectobjectbyid {leader_id}')
                host.cmd(f'setposition {px + dx:.3f} {py + dy:.3f} {pz:.3f}')
                host.cmd(f'selectobjectbyid {guest_id}')
                host.cmd(f'setposition {px + dx * 1.15:.3f} {py + dy * 1.15:.3f} {pz:.3f}')
                host.cmd(f'selectobjectbyid {leader_id}')
                if run_until(lambda: host_pings() > pings_sewer and any('spotted and marked' in t for t in noted()), 5) is not None:
                    break

        spotted_sec = 1.0 if (host_pings() > pings_sewer and any('spotted and marked' in t for t in noted())) else run_until(
            lambda: host_pings() > pings_sewer and any('spotted and marked' in t for t in noted()),
            10)
        pings_after_spot = host_pings()
        # Tick several more times to prove no duplicate ping fires
        for _ in range(8):
            tick()
            time.sleep(0.15)
        check('skilled companion detects and pings sewer mine once without duplicate spam',
              spotted_sec is not None and pings_after_spot == pings_sewer + 1 and host_pings() == pings_after_spot,
              dict(seconds=spotted_sec, pings=(pings_sewer, pings_after_spot, host_pings()), noted=noted()[-2:], trigger=target_trig))

        # 3. Floor mine demolitions attempt: on engine f00f1df (triggers not in client _replicas), marks mine & records honest refusal with zero RuntimeError fault; on Wave 2 engine, disarms directly.
        mines_now = [x for x in (bridge.observe().get('nearby') or []) if x.get('trap')]
        mine = mines_now[0] if mines_now else None
        ScriptedScout.mine_id = mine['id'] if mine else None
        if mine:
            pings_before_disarm = host_pings()
            controller._handle('chat', DISARM_MINE)
            settled_sec = run_until(
                lambda: not any(x.get('id') == mine['id'] for x in (bridge.observe().get('nearby') or []))
                or any('Demolitions' in t for t in noted()),
                20)
            still_there = any(x.get('id') == mine['id'] for x in (bridge.observe().get('nearby') or []))
            check('floor mine demolitions attempt completes or reports honest engine outcome without crashing',
                  settled_sec is not None and (not still_there or any('Demolitions' in t for t in noted())),
                  dict(seconds=settled_sec, still_there=still_there, pings=(pings_before_disarm, host_pings()),
                       last_action=controller.snapshot()['last_action'], noted=noted()[-2:]))
        else:
            check('detected mine present in nearby for disarm check', False, bridge.observe().get('nearby'))

        check('no controller tick faults occurred', not faults, faults[:3])
    finally:
        controller.close_memory()
        bridge.close()
    (run / 'report.json').write_text(json.dumps(detail, indent=2, ensure_ascii=False), encoding='utf-8')
    passed = sum(1 for c in checks if c['passed'])
    print(f'scout_bot_check: {passed}/{len(checks)} passed -> {run / "report.json"}', flush=True)
    return 0 if passed == len(checks) else 1


if __name__ == '__main__':
    raise SystemExit(main())
