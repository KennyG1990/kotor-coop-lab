"""Live check of the companion's build: its own level-up and equipment choices, then the player's.

Runs the same code Play-KotOR-Player2 runs (GameBridge, the controller's tick) with the selected
engine set, hidden, on a free UDP port and in disposable copies, against the real Player2 app:
a random person is written, joins, levels up as themselves, is handed three items and decides
what to wear; then the switches are set to "I decide" and the player makes the picks.

  python tools/build_live_check.py            # needs the Player2 app running
  python tools/build_live_check.py --offline  # no Player2: the game's picks, empty hands filled
"""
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
from smoke_reone import advance_dialogue, gameplay  # noqa: E402
from companion_launch_bot_check import Soft  # noqa: E402
from kotor_player2.build import gear_stamp, parse_choice, worn  # noqa: E402
from kotor_player2.controller import Controller  # noqa: E402
from kotor_player2.engine import GameBridge, available_port, engine_set  # noqa: E402
from kotor_player2.profile import ProfileStore  # noqa: E402

PISTOL, BLADE, SUIT = 'g_w_blstrpstl001', 'g_w_shortswrd01', 'g_a_class4001'


def main():
    live = '--offline' not in sys.argv[1:]
    stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    run = ROOT / 'local/player2-engine-runs' / f"{stamp}-build-{'live' if live else 'offline'}"
    run.mkdir(parents=True)
    chosen = engine_set(ROOT)
    udp = available_port(socket.SOCK_DGRAM)
    if udp == 27015:
        raise RuntimeError('Refusing the play port.')
    checks = []
    detail = dict(run=str(run), live=live, engine=chosen['name'], engine_sha256=chosen['sha256'])

    def check(name, passed, info=None):
        checks.append(dict(name=name, passed=bool(passed), detail=info))
        print(f"[{'PASS' if passed else 'FAIL'}] {name}: {json.dumps(info, ensure_ascii=False)[:520]}", flush=True)
        return bool(passed)

    profile = ProfileStore(run / 'profile.json')
    bridge = GameBridge(ROOT, profile, host_port=udp, visible=False, host_runtime=run / 'host', guest_runtime=run / 'guest')
    controller = Controller(ROOT, profile, bridge=bridge)
    calls = []
    if live:
        # Count what is asked of Player2 without changing it.
        real_factory = controller.client_factory

        def counting(game_id):
            client = real_factory(game_id)
            for kind in ('choose_level', 'choose_gear'):
                original = getattr(client, kind)
                setattr(client, kind, lambda *a, _o=original, _k=kind, **k: (calls.append(_k), _o(*a, **k))[1])
            return client
        controller.client_factory = counting
    faults = []
    try:
        if live:
            real = json.loads((ROOT / 'local/player2/profile.json').read_text(encoding='utf-8'))
            profile.configure({'game_client_id': real['game_client_id']})
            controller.submit('create', {})
            began = time.monotonic()
            while time.monotonic() - began < 120:
                controller.tick()
                if not controller.pending and profile.snapshot()['sheet']:
                    break
                time.sleep(0.2)
            written = profile.snapshot()
            check('a random character was written by Player2', bool(written['sheet']) and not controller.snapshot()['error'],
                  dict(name=written['name'], build=written['build'],
                       occupation=(written['sheet'] or {}).get('identity', {}).get('occupation'),
                       believes=[c['belief'] for c in (written['sheet'] or {}).get('convictions', [])],
                       error=controller.snapshot()['error']))
        bridge.launch_host()
        host = Soft(bridge.host)
        host.cmd('newgame 0 BuildHost')
        gameplay(host)
        check('companion connects through the launcher code', bridge.join().startswith('Companion connected'))
        name = profile.snapshot()['name']
        gameplay(host)

        def tick():
            try:  # as the companion's own loop does: a fault is reported, the loop goes on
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

        def said_since(mark):
            lines = [l for l in host.cmd('coopchat 30').get('output', []) if l.startswith(name + ':')]
            return lines[mark:], len(lines)

        def level():
            return bridge.guest.state().get('sheet', {}).get('level', 0)

        def host_wears():
            guest_id = next((c['guest']['id'] for c in host.state().get('clients', []) if c.get('guest', {}).get('id')), 0)
            state = host.state('dumpstate 200')
            for obj in state.get('nearby', []) + state.get('party', []):
                if obj.get('id') == guest_id:
                    return {int(k): v for k, v in obj.get('equipped', {}).items()}
            return {}

        controller._handle('mode', 'player2' if live else 'scripted')
        if live:
            took = run_until(lambda: profile.snapshot()['introduced'] and not controller.pending, 120)
            check('they introduced themselves first', took is not None, dict(seconds=took, error=controller.snapshot()['error']))
        run_until(lambda: False, 4)
        _, mark = said_since(0)

        # ---- 1. Their own level-up.
        host.cmd('givexp 1000')
        took = run_until(lambda: level() == 2 and not controller.pending, 150)
        action = controller.snapshot()['last_action']
        run_until(lambda: False, 3)
        spoken, mark = said_since(mark)
        check('they took their new level', took is not None and action.startswith('Level 2:'),
              dict(seconds=took, panel=action, error=controller.snapshot()['error']))
        entries = [e['text'] for e in controller.record.select(kinds=('level',), newest_first=False)] if controller.record else []
        if live:
            check('Player2 was asked once, and the picks were their own', calls.count('choose_level') == 1
                  and 'recommended picks' not in action, dict(calls=calls, panel=action))
            check('they said why, in the game chat', bool(spoken), spoken)
            check('the choice and the reason are in their record', any('chose at a new level' in t and 'Their reason' in t for t in entries),
                  entries)
        else:
            check('without Player2 these are the game\'s picks, and that is said', 'recommended picks' in action and not spoken, action)
            check('the choice is in their record', any('chose at a new level' in t for t in entries), entries)

        # ---- 2. Handed three things, they decide what to wear.
        for tpl in (PISTOL, BLADE, SUIT):
            host.cmd('additem ' + tpl)
        run_until(lambda: len(controller.snapshot().get('host_items') or []) >= 3, 15)
        offered = {i['tpl']: i['name'] for i in controller.snapshot().get('host_items') or []}
        check('the panel lists what the player could hand over', all(t in offered for t in (PISTOL, BLADE, SUIT)),
              {t: offered.get(t) for t in (PISTOL, BLADE, SUIT)})
        for tpl in (PISTOL, BLADE, SUIT):
            controller._handle('give', tpl)
        controller.last_gear_try = float('-inf')

        def decided():
            gear = controller.snapshot().get('gear')
            return (gear and not controller.pending and {PISTOL, BLADE, SUIT} <= {i['tpl'] for i in gear['bag']} | {
                i['tpl'] for i in worn(gear).values()} and controller.gear_considered == gear_stamp(gear))
        took = run_until(decided, 150)
        action = controller.snapshot()['last_action']
        run_until(lambda: False, 3)
        spoken, mark = said_since(mark)
        gear = controller.snapshot().get('gear') or dict(slots=[], bag=[])
        wearing = {s: i['name'] for s, i in worn(gear).items()}
        check('they made up their mind about what they were handed', took is not None,
              dict(seconds=took, panel=action, wearing=wearing, carrying=[i['name'] for i in gear['bag']]))
        seen = host_wears()
        check('the host\'s world shows what they chose to wear', {s: i['tpl'].lower() for s, i in worn(gear).items()} ==
              {s: t.lower() for s, t in seen.items()}, seen)
        if live:
            check('Player2 was asked about equipment', calls.count('choose_gear') >= 1, calls)
            check('what they said about it', True, spoken)
        else:
            check('without Player2 only the empty hand was filled', wearing.get(4) and wearing.get(1) == 'Clothing', wearing)

        # ---- 3. The player decides instead.
        controller._handle('configure', {'level_ups': 'player', 'equipment': 'player'})
        asked_before = list(calls)
        host.cmd('givexp 2000')
        took = run_until(lambda: (controller.snapshot().get('level_options') or {}).get('level') == 3, 40)
        opts = controller.snapshot().get('level_options') or {}
        check('with "I decide", the level waits and the panel has the choices', took is not None and level() == 2,
              dict(seconds=took, level=level(), panel=controller.snapshot()['last_action'][:120]))
        if opts:
            rec = parse_choice(opts['recommended'])
            skill = next(s for s in opts['skills']['list'] if s['id'] not in rec['skills'] and s['cost'] == 1)
            feat = [c['id'] for c in opts['feats']['candidates'] if c['id'] not in rec['feats']][:opts['feats']['choices']]
            controller.submit('level', dict(ability=None, skills=[dict(id=skill['id'], ranks=2)], feats=feat, powers=[]))
            took = run_until(lambda: level() == 3, 20)
            action = controller.snapshot()['last_action']
            check('the player\'s picks are taken', took is not None and 'You chose these for them' in action
                  and controller.snapshot().get('level_options') is None, dict(panel=action))
        gear = controller.snapshot().get('gear') or dict(slots=[], bag=[])
        target = next((t for t in (PISTOL, BLADE) if worn(gear).get(4, {}).get('tpl', '').lower() != t), PISTOL)
        controller.submit('equip', dict(slot=4, tpl=target))
        took = run_until(lambda: host_wears().get(4, '').lower() == target, 20)
        check('the player dresses them from the panel', took is not None, dict(main_hand=host_wears().get(4), panel=controller.snapshot()['last_action']))
        run_until(lambda: False, 25)   # long enough for them to reconsider, if they wrongly would
        # The host's word to the companion is the test; the host's own world is read too, once any scene
        # that takes the companion's body away for a moment is over.
        told = bridge.guest.state().get('sheet', {}).get('equipment', {}).get('4', '')
        took = run_until(lambda: host_wears().get(4, '').lower() == target, 30)
        check('while the player decides, Player2 is not asked and nothing is changed back', calls == asked_before
              and told.lower() == target and took is not None,
              dict(calls=calls, told=told, host_world=host_wears(), seconds_until_seen=took,
                   clients=[(c.get('name'), c.get('guest', {}).get('id')) for c in host.state().get('clients', [])]))

        net = bridge.guest.state()
        check('replication clean on the companion', net.get('unmatched') == 0 and net.get('violations') == 0,
              dict(unmatched=net.get('unmatched'), violations=net.get('violations')))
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
            Soft(bridge.host).cmd('quit')  # play leaves the visible host running; a test host is ours to stop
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
