"""Bot check: in a fight they use what they have, by the game's own companion brain (controller._fight_mode).

Runs the same code Play-KotOR-Companion runs (GameBridge, the controller's tick), hidden, on a free UDP port and in
disposable copies, with the host started for it (--coop-guest-brain). No Player2 call is made.

  1. their character is put on the game's auto-combat, and the game shows it
  2. in a staged fight the game queues more for them than a plain attack: an attack feat, or a grenade thrown
  3. told to hold back (the player's setting), they are taken off it, and in the next fight only plain attacks are seen
  4. out of a fight they still follow their partner

  python tools/brain_bot_check.py [--engine-dir <folder holding host/ and join/ of a build not yet staged>]
"""
import argparse
from datetime import datetime, timezone
import json
import math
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
from fight_bot_check import ENEMIES, HOSTILE  # noqa: E402
from loot_bot_check import GAME_ID, Scripted, use_build  # noqa: E402
from test_character_sheet import sheet  # noqa: E402
from kotor_player2 import engine as engines  # noqa: E402
from kotor_player2.controller import Controller  # noqa: E402
from kotor_player2.engine import GameBridge, available_port, engine_set  # noqa: E402
from kotor_player2.profile import ProfileStore  # noqa: E402

PISTOL, GRENADE = 'g_w_blstrpstl001', 'g_w_fraggren01'


def main():
    parser = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    parser.add_argument('--engine-dir', default=None)
    args = parser.parse_args()
    stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    run = ROOT / 'local/player2-engine-runs' / f'{stamp}-brain'
    run.mkdir(parents=True)
    chosen = dict(use_build(args.engine_dir) if args.engine_dir else engine_set(ROOT))
    if '--coop-guest-brain' not in chosen['host_args']:
        chosen['host_args'] = list(chosen['host_args']) + ['--coop-guest-brain']
    engines.engine_set = lambda root: dict(chosen)
    udp = available_port(socket.SOCK_DGRAM)
    if udp == 27015:
        raise RuntimeError('Refusing the play port.')
    checks, faults = [], []
    detail = dict(run=str(run), engine=chosen['name'], engine_sha256=chosen['sha256'], host_args=chosen['host_args'])

    def check(name, passed, info=None):
        checks.append(dict(name=name, passed=bool(passed), detail=info))
        print(f"[{'PASS' if passed else 'FAIL'}] {name}: {json.dumps(info, ensure_ascii=False)[:620]}", flush=True)
        return bool(passed)

    profile = ProfileStore(run / 'profile.json')
    profile.configure({'game_client_id': GAME_ID, 'long_memory': 'keyword', 'reads_you': 'words', 'equipment': 'player', 'level_ups': 'player', 'heals': False})
    profile.set_sheet(sheet())
    profile.mark_introduced()
    bridge = GameBridge(ROOT, profile, host_port=udp, visible=False, host_runtime=run / 'host', guest_runtime=run / 'guest')
    controller = Controller(ROOT, profile, bridge=bridge, client_factory=Scripted)
    try:
        name = profile.snapshot()['name']
        bridge.launch_host()
        host = Soft(bridge.host)
        host.cmd('newgame 0 BrainHost')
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

        def context():
            return controller.snapshot().get('context') or {}

        def on_auto():
            return (bridge.guest.state().get('slot') or {}).get('autoCombat')

        def carried(tpl):
            deadline = time.monotonic() + 8                   # their body is away for a moment now and then: ask again
            while True:
                gear = bridge.gear()
                if gear or time.monotonic() > deadline:
                    return sum(i.get('stack', 1) for i in (gear or {}).get('bag', []) if i['tpl'].lower() == tpl)
                time.sleep(0.3)

        def queued():
            """What the host has queued for their character just now, flattened: [(type, feat, item)]."""
            body = (context().get('own') or {}).get('id')
            out = []
            if body is None:
                return out
            try:
                thing = host.state(f'dumpobject {body}')
            except RuntimeError:
                return out
            for action in thing.get('actions') or []:
                while isinstance(action, dict):
                    out.append((action.get('type'), action.get('feat'), action.get('item')))
                    action = action.get('sub')
            return out

        def end(object_id):
            host.cmd('selectobjectbyid ' + str(object_id))
            host.cmd('kill')

        def enemy():
            before = {x.get('id') for x in host.state('dumpstate 80').get('nearby', [])}
            for template in ENEMIES:
                host.cmd('spawncreature ' + template)
                time.sleep(0.8)
                made = [x for x in host.state('dumpstate 80').get('nearby', [])
                        if x.get('id') not in before and x.get('type') == 'creature' and not x.get('dead')]
                for blank in (x for x in made if not x.get('maxhp')):
                    end(blank['id'])
                    before.add(blank['id'])
                new = [x for x in made if x.get('maxhp')]
                if new:
                    host.cmd('selectobjectbyid ' + str(new[0]['id']))
                    host.cmd('setfaction ' + str(HOSTILE))
                    return new[0]['id']
            raise RuntimeError('No enemy could be made.')

        def fight(seconds, enemies=3):
            """One staged fight: everything the host queued for them while it lasted, and how many grenades went."""
            run_until(lambda: context().get('connected') and context().get('actions_allowed'), 90)
            had = carried(GRENADE)
            made = [enemy() for _ in range(enemies)]
            seen, began, fought = [], time.monotonic(), 0
            while time.monotonic() - began < seconds:
                advance_dialogue(host)
                host.cmd('selectleader')
                host.cmd('setvitals hp=400')
                for one in made:                              # kept standing, so that the fight lasts the whole watch
                    host.cmd(f'setvitals hp=400 @{one}')
                tick()
                fought += bool(context().get('fighting'))
                for action in queued():
                    if action not in seen:
                        seen.append(action)
                time.sleep(0.15)
            for one in made:
                end(one)
            host.cmd('selectleader')
            run_until(lambda: not context().get('fighting'), 30)
            return dict(seen=seen, grenades=had - carried(GRENADE), fought=fought)

        run_until(lambda: controller.snapshot()['connected'] and context().get('own'), 60)
        gameplay(host)
        took = run_until(lambda: on_auto() is True, 30)
        check('their character is put on the game\'s auto-combat, and the game shows it', took is not None,
              dict(seconds=took, slot=bridge.guest.state().get('slot'), asked=controller.fight_set))
        for tpl in (PISTOL, GRENADE, GRENADE, GRENADE):
            host.cmd('additem ' + tpl)
        time.sleep(0.5)
        for tpl in (PISTOL, GRENADE):
            host.cmd(f'coopgive {name} {tpl}')
        run_until(lambda: carried(GRENADE) >= 1 and carried(PISTOL) >= 1, 20)
        armed = bridge.wear(PISTOL, 4) or any(str((sl.get('item') or {}).get('tpl') or '').lower() == PISTOL for sl in (bridge.gear() or {}).get('slots', []) if sl.get('slot') == 4)   # taken up already, with nothing in their hand
        feats = [(f.get('id'), f.get('name')) for f in (context().get('own_sheet') or {}).get('feats', [])]
        check('they are armed, carry grenades, and have feats to use', armed and carried(GRENADE) >= 1 and bool(feats),
              dict(armed=armed, grenades=carried(GRENADE), feats=feats[:12]))

        # ---- 2. A fight with all they have.
        first = fight(45)
        more = [a for a in first['seen'] if a[0] and a[0] != 'attack_object' and (a[1] is not None or a[2])]
        check('the fight was theirs', first['fought'] > 10, dict(fought=first['fought'], seen=first['seen'][:12]))
        check('in a fight the game queues more for them than a plain attack: a feat, or a grenade', bool(more) or first['grenades'] > 0,
              dict(more=more[:8], grenades_thrown=first['grenades'], all=first['seen'][:12]))
        took = run_until(lambda: on_auto() is True, 40)       # a new body after a scene is asked again
        check('they are still on auto-combat after it', took is not None, dict(seconds=took, slot=bridge.guest.state().get('slot')))

        def noted():
            return [e['text'] for e in controller._memory().select(kinds=('noted',), newest_first=False)]

        run_until(lambda: any(t.startswith('In that fight') for t in noted()), 20)
        told = [t for t in noted() if t.startswith('In that fight')]
        check('what they used in it is in their record, by name', bool(told) and 'Rapid Shot' in told[-1], told[-2:])

        # ---- 2b. Their own way: they leave grenades alone. The game holds those back and still uses the rest.
        for _ in range(2):
            host.cmd('additem ' + GRENADE)
        time.sleep(0.5)
        host.cmd(f'coopgive {name} {GRENADE}')
        run_until(lambda: carried(GRENADE) >= 2, 20)
        profile.set_fight_style(dict(feats=True, powers=True, grenades=False, why='I will not throw fire into a room I am standing in.'))
        took = run_until(lambda: bool(controller.fight_set) and controller.fight_set[2] == 12, 20)   # grenades, and healing items by the partner's say in this check
        said = host.cmd(f"brainholds {(context().get('own') or {}).get('id')}")
        check('the game is told what they hold back', took is not None and 'holds=12' in ' '.join(said.get('output', [])), dict(seconds=took, game=said.get('output')))
        kept = carried(GRENADE)
        own_way = fight(35)
        feats_used = [a for a in own_way['seen'] if a[1] is not None]
        check('fighting their own way, no grenade is thrown and their trained attack is still used',
              own_way['fought'] > 10 and carried(GRENADE) >= kept and bool(feats_used) and not [a for a in own_way['seen'] if a[2]],
              dict(fought=own_way['fought'], grenades_before=kept, grenades_after=carried(GRENADE), seen=own_way['seen'][:8]))

        # ---- 4. Out of a fight they follow.
        def follows(label):
            gameplay(host)
            run_until(lambda: context().get('connected') and context().get('actions_allowed') and context().get('own') and not context().get('fighting'), 60)
            controller.intent = dict(kind='follow', target_id=None, skill=None)   # as when their partner says "come with me"
            own = (context().get('own') or {}).get('pos')
            leader = (context().get('leader') or {}).get('pos')
            spots = [x for x in context().get('nearby') or [] if x.get('pos') and leader and 9 < math.dist(leader[:2], x['pos'][:2]) < 16]
            if not (own and leader and spots):
                return check(label, False, dict(own=own, leader=leader, spots=len(spots)))
            spot = max(spots, key=lambda x: math.dist(leader[:2], x['pos'][:2]))
            reply = host.cmd(f"moveto {spot['pos'][0]:.2f} {spot['pos'][1]:.2f}")
            moved = run_until(lambda: (context().get('own') or {}).get('pos') and math.dist(context()['own']['pos'][:2], own[:2]) > 1.5, 30)
            walked = math.dist(((context().get('leader') or {}).get('pos') or leader)[:2], leader[:2])
            if moved is None and walked < 3:
                print(f'[NOTE] {label}: not judged, the player did not walk ({walked:.1f} paces)', flush=True)
                return None
            return check(label, moved is not None, dict(seconds=moved, was=own, now=(context().get('own') or {}).get('pos'), leader_was=leader,
                                                        leader_now=(context().get('leader') or {}).get('pos'), moveto=reply.get('output'),
                                                        intent=controller.intent.get('kind'), fighting=context().get('fighting'),
                                                        slot=bridge.guest.state().get('slot'), last=controller.snapshot()['last_action']))

        follows('out of a fight they still follow their partner')

        # ---- 3. Told to hold back.
        profile.configure({'fights': False})
        took = run_until(lambda: on_auto() is False, 30)
        check('told to hold back, they are taken off it', took is not None, dict(seconds=took, slot=bridge.guest.state().get('slot')))
        for _ in range(2):
            host.cmd('additem ' + GRENADE)
        time.sleep(0.5)
        host.cmd(f'coopgive {name} {GRENADE}')
        run_until(lambda: carried(GRENADE) >= 2, 20)
        supplied = carried(GRENADE)
        follows('and held back, they follow as before')
        second = fight(30)
        more = [a for a in second['seen'] if a[1] is not None or a[2]]
        check('and in the next fight only plain attacks are seen, with no grenade thrown', second['fought'] > 10 and not more and supplied >= 2 and carried(GRENADE) >= supplied,   # one handed over late may still arrive
              
              dict(fought=second['fought'], more=more[:6], grenades_before=supplied, grenades_after=carried(GRENADE), all=second['seen'][:10]))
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
