"""Guard check: a friend's seat is left alone.

The Player2 companion is a separate program that plays a seat from outside. When it is not
running, the seat belongs to a person, and nothing in the engine may play it for them. This
check runs the fork's engine with the party seat on and a guest that nothing drives, gives
that guest experience and equipment, and waits: no level may be taken, nothing may be put on,
and the guest's game may send no command of its own.

Two real engine clients on this PC (headless) in disposable runtime copies, on a free UDP port
(never 27015). Run it after every engine change, beside tools/smoke_reone.py in both modes.

  python tools/friend_seat_bot_check.py --engine-dir <folder with the fork's engine>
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
from kotor_player2.engine import copy_runtime  # noqa: E402

NAME = 'AFriend'
PISTOL, SUIT = 'g_w_blstrpstl001', 'g_a_class4001'
QUIET_SECONDS = 25   # longer than the companion's own twenty-second pacing


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--engine-dir', required=True)
    args = parser.parse_args()
    stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    run = ROOT / 'local/player2-engine-runs' / f'{stamp}-friendseat'
    game = ROOT / 'test-install'
    copy_runtime(args.engine_dir, run / 'host')
    copy_runtime(args.engine_dir, run / 'guest')
    (run / 'host/reone.cfg').write_text('coop-party-seats=1\n', encoding='ascii')
    udp = allocate_port(socket.SOCK_DGRAM)
    if udp == 27015:
        raise RuntimeError('Refusing the play port.')
    checks, peers = [], []
    detail = dict(run=str(run), engine_sha256=hashlib.file_digest((run / 'host/engine.exe').open('rb'), 'sha256').hexdigest())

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
        guest = Peer(NAME, run / 'guest', game, allocate_port(socket.SOCK_STREAM), udp, transcript, 'free')
        peers.append(guest)
        # What a person does: join, make a character. After this the check sends the guest nothing but questions.
        guest.cmd(f'coopjoin 127.0.0.1:{udp}')
        wait_for(guest.state, lambda s: s.get('state') == 'joined')
        guest.cmd('coopnewguest 0 ' + NAME)
        wait_for(guest.state, lambda s: s.get('state') == 'joined' and s.get('loaded'), timeout=90,
                 pump=lambda: advance_dialogue(host))
        wait_for(lambda: guest.state('coopdump'), lambda s: s.get('controlled', 0) > 0, timeout=40)
        gameplay(host)
        wait_for(guest.state, lambda s: s.get('sheet', {}).get('valid'), timeout=30)

        def sheet():
            return guest.state().get('sheet', {})

        def place():
            world = guest.state('coopdump')
            own = next((o for o in world.get('objects', []) if o.get('id') == world.get('controlled')), None)
            return [round(v, 1) for v in own['pos']] if own and own.get('pos') else None

        seats = wait_for(lambda: host.state().get('partySeats', {}), lambda s: s.get('taken') == 1, timeout=20)
        check('the friend holds the party seat, as the companion would', seats.get('taken') == 1, seats)
        before = sheet()
        stood = wait_for(place, lambda spot: spot is not None, timeout=20)  # their body appears a moment after the seat does
        sent_before = guest.state().get('lastResult')

        host.cmd('givexp 3000')
        wait_for(sheet, lambda s: s.get('levelUp'), timeout=20)
        for tpl in (PISTOL, SUIT):
            host.cmd('additem ' + tpl)
        for tpl in (PISTOL, SUIT):
            reply = host.cmd(f'coopgive {NAME} {tpl}')
            if not reply.get('ok'):
                check('the host hands over ' + tpl, False, reply.get('output'))
        bag = wait_for(lambda: guest.state().get('inventory', {}), lambda i: i.get('items', 0) >= 2, timeout=15)
        check('the friend has levels waiting and new things in the bag', sheet().get('levelUp') and bag.get('items', 0) >= 2,
              dict(xp=sheet().get('xp'), level_waiting=sheet().get('levelUp'), bag=bag.get('items')))

        began = time.monotonic()
        while time.monotonic() - began < QUIET_SECONDS:
            advance_dialogue(host)
            time.sleep(0.5)
        after = sheet()
        check('nobody took the friend\'s level for them', after.get('level') == before.get('level') and after.get('levelUp'),
              dict(level=after.get('level'), still_waiting=after.get('levelUp'), feats=[before.get('feats'), after.get('feats')]))
        check('nobody dressed the friend', after.get('equipment') == before.get('equipment'),
              dict(before=before.get('equipment'), after=after.get('equipment')))
        check('the friend stands where they stood', place() == stood, dict(before=stood, after=place()))
        check('the friend\'s game sent no command of its own', guest.state().get('lastResult') == sent_before,
              dict(before=sent_before, after=guest.state().get('lastResult')))

        # The choices are still theirs to make, their own way, whenever they like.
        reply = guest.cmd(f'coopequip {SUIT} 1')
        worn = wait_for(sheet, lambda s: s.get('equipment', {}).get('1', '').lower() == SUIT, timeout=10)
        check('the friend can still dress themselves', reply.get('ok') and worn.get('equipment', {}).get('1', '').lower() == SUIT,
              worn.get('equipment'))
        check('and their level still waits for them', sheet().get('levelUp') and sheet().get('level') == before.get('level'),
              dict(level=sheet().get('level'), waiting=sheet().get('levelUp')))
        net = guest.state()
        check('replication still clean on the guest', net.get('unmatched') == 0 and net.get('violations') == 0,
              dict(unmatched=net.get('unmatched'), violations=net.get('violations')))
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
