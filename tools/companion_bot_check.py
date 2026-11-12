"""Bot check for the Player2 companion: following through a city and voting on area exits.

Two real engine clients on this PC (headless host and guest) in disposable runtime
copies, on a free UDP port (never 27015). No Player2 call is made: the test drives the
companion's own follow() and ready() code against the real game.

  python tools/companion_bot_check.py --follow new   # current follow rule, then the exit vote
  python tools/companion_bot_check.py --follow old   # the previous follow rule, for comparison
"""
import argparse
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import socket
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'tools'))
from smoke_reone import Peer, advance_dialogue, allocate_port, gameplay, wait_for  # noqa: E402
from kotor_player2.engine import FOLLOW_START, GameBridge, copy_runtime, distance  # noqa: E402

MODULE, EXIT_TAG = 'tar_m02ab', 'uppersouth'
# Indoor route: (door to open first or None, waypoint tag to stand on). Shops and a clinic
# reached through doorways, with street legs between them.
ROOMS_MODULE = 'tar_m02ac'
ROOMS_ROUTE = [('meddoor', 'tar02_wpzelka'), (None, 'wp_01_14'), ('keblashop', 'wp_tar02_shopdroid_02'),
               (None, 'wp_salvage_04'), ('meddoor', 'tar02_gurneywait')]
NAME = 'BotCompanion'


class Adapter:
    """Gives a harness Peer the interface GameBridge expects from its Channel."""
    def __init__(self, peer):
        self.peer = peer

    def cmd(self, command):
        reply = self.peer.cmd(command)
        if not reply.get('ok'):
            raise RuntimeError('Game refused ' + command.split()[0] + ': ' + ' '.join(reply.get('output', [])))
        return reply

    def state(self, command='netstatus'):
        return json.loads(''.join(self.cmd(command).get('output', [])))


class NoProfile:
    def snapshot(self):
        return dict(actual_build=None)


def old_follow(bridge):
    """The follow rule before the fix: aim 2.5 m short of the leader on the straight line."""
    context = bridge.last_context
    if not context.get('actions_allowed') or not context.get('own') or not context.get('leader'):
        return
    own, leader = context['own']['pos'], context['leader']['pos']
    gap = distance(own, leader)
    if gap <= 3.5 or time.monotonic() - bridge.last_move < 2:
        return
    dx, dy = (own[0] - leader[0]) / gap, (own[1] - leader[1]) / gap
    bridge.guest.cmd(f'coopmove {leader[0] + dx * 2.5:.3f} {leader[1] + dy * 2.5:.3f} 0')
    bridge.last_move = time.monotonic()


def longest_stall(samples):
    """Longest run of seconds the companion barely moved while it was well behind the leader."""
    best = run_start = 0
    anchor = None
    for index, sample in enumerate(samples):
        behind = sample['allowed'] and sample['gap'] > FOLLOW_START + 1
        if behind and anchor is not None and distance(sample['own'], anchor) < 0.5:
            best = max(best, sample['t'] - samples[run_start]['t'])
        else:
            anchor, run_start = (sample['own'] if behind else None), index
    return round(best, 1)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--follow', choices=('new', 'old'), default='new')
    parser.add_argument('--scenario', choices=('city', 'rooms'), default='city')
    parser.add_argument('--engine-dir', default=None,
                        help='folder holding another engine build to test; defaults to the prepared play engines')
    args = parser.parse_args()
    stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    run = ROOT / 'local/player2-engine-runs' / f'{stamp}-botcheck-{args.scenario}-{args.follow}'
    game = ROOT / 'test-install'
    copy_runtime(args.engine_dir or ROOT / 'play/host', run / 'host')
    copy_runtime(args.engine_dir or ROOT / 'play/join', run / 'guest')
    udp = allocate_port(socket.SOCK_DGRAM)
    if udp == 27015:
        raise RuntimeError('Refusing the play port.')
    checks, peers, detail = [], [], dict(follow=args.follow, scenario=args.scenario, run=str(run),
                                 engine_sha256=hashlib.file_digest((run / 'host/engine.exe').open('rb'), 'sha256').hexdigest())
    module = MODULE if args.scenario == 'city' else ROOMS_MODULE

    def check(name, passed, info=None):
        checks.append(dict(name=name, passed=bool(passed), detail=info))
        print(f"[{'PASS' if passed else 'FAIL'}] {name}: {json.dumps(info)[:300]}", flush=True)
        return bool(passed)

    transcript = (run / 'transcript.jsonl').open('w', encoding='utf-8')
    try:
        host = Peer('HostPlayer', run / 'host', game, allocate_port(socket.SOCK_STREAM), udp, transcript, 'free')
        peers.append(host)
        host.cmd('newgame 0')
        gameplay(host)
        host.cmd('warp ' + module)
        wait_for(lambda: host.state('dumpstate'), lambda s: s.get('module') == module and s.get('screen') == 'in_game',
                 timeout=90, pump=lambda: advance_dialogue(host))
        gameplay(host)
        guest = Peer(NAME, run / 'guest', game, allocate_port(socket.SOCK_STREAM), udp, transcript, 'free')
        peers.append(guest)
        guest.cmd(f'coopjoin 127.0.0.1:{udp}')
        wait_for(guest.state, lambda s: s.get('state') == 'joined')
        guest.cmd('coopnewguest 0 ' + NAME)
        wait_for(guest.state, lambda s: s.get('state') == 'joined' and s.get('loaded') and s.get('module') == module,
                 timeout=90, pump=lambda: advance_dialogue(host))
        wait_for(lambda: guest.state('coopdump'), lambda s: s.get('controlled', 0) > 0, timeout=40)
        gameplay(host)

        bridge = object.__new__(GameBridge)
        bridge.host, bridge.guest, bridge.profile = Adapter(host), Adapter(guest), NoProfile()
        bridge.last_context, bridge.last_move = {}, 0
        start = bridge.observe()
        check('companion joined beside the leader', start.get('connected') and start.get('leader'),
              dict(own=start.get('own', {}).get('pos'), leader=start.get('leader', {}).get('pos')))

        follow = bridge.follow if args.follow == 'new' else (lambda: old_follow(bridge))
        if args.scenario == 'rooms':
            world = {}
            for obj in host.state('dumpstate 400')['nearby']:
                world.setdefault(obj.get('tag'), obj)
            samples, began, stops = [], time.monotonic(), []
            for door_tag, stop_tag in ROOMS_ROUTE:
                target = world[stop_tag]
                if door_tag and not host.state('dumpobject ' + str(world[door_tag]['id'])).get('open'):
                    host.cmd(f"click {world[door_tag]['id']} now")
                leg_began, arrived, orders, last_leader, still = time.monotonic(), None, 0, None, 0
                while time.monotonic() - leg_began < 120:
                    advance_dialogue(host)
                    context = bridge.observe()
                    if not (context.get('own') and context.get('leader')):
                        time.sleep(1)
                        continue
                    own, leader = context['own']['pos'], context['leader']['pos']
                    samples.append(dict(t=round(time.monotonic() - began, 1), gap=round(distance(own, leader), 2),
                                        own=own[:2], leader=leader[:2], allowed=bool(context.get('actions_allowed')),
                                        stop=stop_tag))
                    follow()
                    still = still + 1 if last_leader and distance(leader, last_leader) < 0.05 else 0
                    last_leader = leader
                    if arrived is None and distance(leader, target['pos']) <= 2.5:
                        arrived = time.monotonic()
                    elif arrived is None and context.get('actions_allowed') and (orders == 0 or still >= 4):
                        host.cmd(f"movetoobject {target['id']} 1 1")
                        orders, still = orders + 1, 0
                    if arrived is not None and time.monotonic() - arrived > 20:
                        break
                    time.sleep(1)
                stops.append(dict(stop=stop_tag, via_door=door_tag, leader_arrived=arrived is not None,
                                  leader_orders=orders, gap_after_20s=samples[-1]['gap'] if samples else None))
                print('stop', json.dumps(stops[-1]), flush=True)
            (run / 'follow-samples.json').write_text(json.dumps(samples))
            reached = [s for s in stops if s['leader_arrived']]
            beside = [s for s in reached if s['gap_after_20s'] <= 4.5]
            detail.update(stops=stops, longest_stall_seconds=longest_stall(samples),
                          max_gap=max((s['gap'] for s in samples), default=None))
            check('leader reached every stop', len(reached) == len(stops), dict(reached=len(reached), of=len(stops)))
            check('companion beside the leader 20 s after every stop', reached and len(beside) == len(reached),
                  dict(beside=len(beside), of=len(reached), gaps=[s['gap_after_20s'] for s in stops]))
            check('companion never stalled for 10 s while behind', detail['longest_stall_seconds'] < 10,
                  dict(longest_stall_seconds=detail['longest_stall_seconds']))
            return 0 if all(c['passed'] for c in checks) else 1

        door = next(o for o in host.state('dumpstate 400')['nearby'] if o.get('tag') == EXIT_TAG)
        detail['route_metres_straight'] = round(distance(start['leader']['pos'], door['pos']), 1)

        # Phase 1: the leader runs across the map to the exit; the companion follows once a second,
        # exactly as the controller's tick does.
        samples, began, arrived, orders = [], time.monotonic(), None, 0
        last_leader, still = None, 0
        while time.monotonic() - began < 240:
            advance_dialogue(host)
            context = bridge.observe()
            if context.get('own') and context.get('leader'):
                own, leader = context['own']['pos'], context['leader']['pos']
                samples.append(dict(t=round(time.monotonic() - began, 1), gap=round(distance(own, leader), 2),
                                    own=own[:2], leader=leader[:2], allowed=bool(context.get('actions_allowed'))))
                follow()
                still = still + 1 if last_leader and distance(leader, last_leader) < 0.05 else 0
                last_leader = leader
                to_door = distance(leader, door['pos'])
                if arrived is None and to_door <= 6:
                    arrived = time.monotonic()
                elif arrived is None and context.get('actions_allowed') and (orders == 0 or still >= 4):
                    host.cmd(f"movetoobject {door['id']} 1 3")
                    orders, still = orders + 1, 0
                if arrived is not None and time.monotonic() - arrived > 30:
                    break
            time.sleep(1)
        final = samples[-1] if samples else None
        detail.update(samples=len(samples), leader_orders=orders, max_gap=max((s['gap'] for s in samples), default=None),
                      longest_stall_seconds=longest_stall(samples), final_gap=final and final['gap'],
                      leader_travel_seconds=arrived and round(arrived - began, 1))
        (run / 'follow-samples.json').write_text(json.dumps(samples))
        check('leader reached the exit', arrived is not None, dict(orders=orders, seconds=detail['leader_travel_seconds']))
        check('companion is beside the leader 30 s after arrival', final is not None and final['gap'] <= 4.5,
              dict(final_gap=detail['final_gap'], max_gap=detail['max_gap']))
        check('companion never stalled for 10 s while behind', detail['longest_stall_seconds'] < 10,
              dict(longest_stall_seconds=detail['longest_stall_seconds']))

        if args.follow == 'new' and args.scenario == 'city':
            # Phase 2: the exit with a silent companion (the reported bug), then with its vote.
            def ready_state():
                return host.state().get('readyCheck')
            gameplay(host)
            host.cmd(f"click {door['id']} now")
            first = wait_for(ready_state, lambda r: bool(r) and r.get('active'), timeout=40, pump=lambda: advance_dialogue(host))
            detail['ready_check_shape'] = first
            destination = first.get('destination')
            wait_began = time.monotonic()
            deadline = wait_began + 50
            while time.monotonic() < deadline:
                current = ready_state()
                if not current or not current.get('active'):
                    break
                time.sleep(1)
            silent_module = host.state('dumpstate').get('module')
            detail['silent_outcome'] = ready_state()
            waited = round(time.monotonic() - wait_began, 1)
            check('baseline: a silent companion cancels the exit', silent_module == module
                  and not (detail['silent_outcome'] or {}).get('active'),
                  dict(module=silent_module, seconds_waited=waited, outcome=detail['silent_outcome']))

            time.sleep(2)
            gameplay(host)
            host.cmd(f"click {door['id']} now")
            voted, began = 0, time.monotonic()
            while time.monotonic() - began < 40 and host.state('dumpstate').get('module') == module:
                advance_dialogue(host)
                if bridge.ready():
                    voted += 1
                time.sleep(1)
            moved = wait_for(lambda: host.state('dumpstate'), lambda s: s.get('module') == destination,
                             timeout=60, pump=lambda: advance_dialogue(host))
            check('with the vote the party leaves at once', moved.get('module') == destination,
                  dict(votes_cast=voted, destination=destination, seconds=round(time.monotonic() - began, 1)))
            arrived_guest = wait_for(guest.state, lambda s: s.get('module') == destination and s.get('loaded'),
                                     timeout=90, pump=lambda: advance_dialogue(host))
            check('companion arrives in the next area', arrived_guest.get('module') == destination,
                  dict(unmatched=arrived_guest.get('unmatched'), violations=arrived_guest.get('violations')))
            gameplay(host)
            after = bridge.observe()
            gap = after.get('own') and after.get('leader') and distance(after['own']['pos'], after['leader']['pos'])
            check('companion stands near the leader after the exit', gap is not None and gap <= 6, dict(gap=gap))
            check('no ready check running means no vote and no error', bridge.ready() is False)
    except Exception as error:  # report, never hide
        check('run completed without a harness error', False, repr(error)[:600])
    finally:
        for peer in reversed(peers):
            try:
                peer.close()
            except Exception:
                pass
        transcript.close()
        passed = sum(1 for c in checks if c['passed'])
        detail.update(passed=passed, failed=len(checks) - passed, checks=checks)
        (run / 'result.json').write_text(json.dumps(detail, indent=1))
        print(f'RESULT {passed} passed / {len(checks) - passed} failed -> {run}', flush=True)
    return 0 if all(c['passed'] for c in checks) else 1


if __name__ == '__main__':
    sys.exit(main())
