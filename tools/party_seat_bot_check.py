"""Bot check for the engine fork's party seat (--coop-party-seats).

Two real engine clients on this PC (headless host and guest) in disposable runtime copies,
on a free UDP port (never 27015). Needs an engine built from the fork: the pinned upstream
release has no such option.

  python tools/party_seat_bot_check.py --engine-dir <folder with the fork's engine> --seats 1
  python tools/party_seat_bot_check.py --engine-dir <folder> --seats 0    # control: unchanged behaviour
"""
import argparse
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import re
import socket
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'tools'))
from smoke_reone import Peer, advance_dialogue, allocate_port, gameplay, wait_for  # noqa: E402
from kotor_player2.engine import copy_runtime  # noqa: E402

NAME = 'SeatCompanion'
COMPANION = 'end_trask'  # a creature template present in the opening module


def gui(peer, *tags):
    """{tag: {visible, text}} for controls of the screen the peer is showing."""
    reply = peer.cmd('guidump ' + ' '.join(tags))
    result = {}
    for line in reply.get('output', []):
        match = re.match(r'(\S+) at=\S+ size=\S+ visible=(\d) text="(.*)"$', line)
        if match:
            result[match.group(1)] = dict(visible=match.group(2) == '1', text=match.group(3))
        elif line.endswith(' missing'):
            result[line.split()[0]] = None
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--engine-dir', required=True)
    parser.add_argument('--seats', type=int, choices=(0, 1), default=1)
    args = parser.parse_args()
    stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    run = ROOT / 'local/player2-engine-runs' / f'{stamp}-partyseat-{args.seats}'
    game = ROOT / 'test-install'
    copy_runtime(args.engine_dir, run / 'host')
    copy_runtime(args.engine_dir, run / 'guest')
    if args.seats:
        # Every engine option is also a reone.cfg key; the engine reads it from its working folder.
        (run / 'host/reone.cfg').write_text(f'coop-party-seats={args.seats}\n', encoding='ascii')
    udp = allocate_port(socket.SOCK_DGRAM)
    if udp == 27015:
        raise RuntimeError('Refusing the play port.')
    checks, peers = [], []
    detail = dict(seats=args.seats, run=str(run),
                  engine_sha256=hashlib.file_digest((run / 'host/engine.exe').open('rb'), 'sha256').hexdigest())

    def check(name, passed, info=None):
        checks.append(dict(name=name, passed=bool(passed), detail=info))
        print(f"[{'PASS' if passed else 'FAIL'}] {name}: {json.dumps(info)[:260]}", flush=True)
        return bool(passed)

    transcript = (run / 'transcript.jsonl').open('w', encoding='utf-8')
    try:
        host = Peer('HostPlayer', run / 'host', game, allocate_port(socket.SOCK_STREAM), udp, transcript, 'free')
        peers.append(host)
        host.cmd('newgame 0')
        gameplay(host)
        status = host.state()
        check('host runs with the requested seat count', status.get('options', {}).get('partySeats') == args.seats,
              status.get('options', {}).get('partySeats'))
        alone = gui(host, 'LBL_CHAR1', 'LBL_CHAR2', 'LBL_CHAR3')
        check('alone: only the leader portrait shows', alone['LBL_CHAR1']['visible'] and not alone['LBL_CHAR2']['visible']
              and not alone['LBL_CHAR3']['visible'], alone)

        guest = Peer(NAME, run / 'guest', game, allocate_port(socket.SOCK_STREAM), udp, transcript, 'free')
        peers.append(guest)
        guest.cmd(f'coopjoin 127.0.0.1:{udp}')
        wait_for(guest.state, lambda s: s.get('state') == 'joined')
        guest.cmd('coopnewguest 0 ' + NAME)
        wait_for(guest.state, lambda s: s.get('state') == 'joined' and s.get('loaded'), timeout=90,
                 pump=lambda: advance_dialogue(host))
        guest_id = wait_for(lambda: guest.state('coopdump'), lambda s: s.get('controlled', 0) > 0, timeout=40)['controlled']
        gameplay(host)

        def seats():
            return host.state().get('partySeats', {})

        def party_ids():
            return [p['id'] for p in host.state('dumpstate').get('party', [])]

        def guest_now():
            # The host builds the guest's character anew after each scene or menu, with a new id.
            for client in host.state().get('clients', []):
                if client.get('guest', {}).get('id'):
                    return client['guest']['id']
            return 0

        leader_id = party_ids()[0]
        now = wait_for(seats, lambda s: bool(s), timeout=20)
        guest_id = wait_for(guest_now, lambda g: g > 0, timeout=20)
        hud = gui(host, 'LBL_CHAR2', 'LBL_BACK2', 'PB_VIT2', 'LBL_CHAR3')
        check('guest stays outside the party table', guest_id not in party_ids(), dict(party=party_ids(), guest=guest_id))

        if args.seats == 0:
            check('control: no seat is taken', now.get('taken') == 0 and now.get('present') == [], now)
            check('control: the guest gets no party portrait', not hud['LBL_CHAR2']['visible'], hud)
            host.cmd('openmenu partyselect')
            count = wait_for(lambda: gui(host, 'LBL_COUNT'), lambda g: g.get('LBL_COUNT'), timeout=15)
            check('control: the selection screen offers two places', count['LBL_COUNT']['text'].strip().endswith('2'), count)
            host.cmd('closescreen')
        else:
            check('the guest takes the seat', now.get('taken') == 1 and now.get('present') == [guest_id], now)
            check('portrait 2 is the seated guest', now['portraits'][0] == dict(id=leader_id, seat=False)
                  and now['portraits'][1] == dict(id=guest_id, seat=True) and now['portraits'][2]['id'] == 0, now.get('portraits'))
            check('HUD shows portrait, frame and health bar in slot 2', hud['LBL_CHAR2']['visible']
                  and hud['LBL_BACK2']['visible'] and hud['PB_VIT2']['visible'] and not hud['LBL_CHAR3']['visible'], hud)

            host.cmd('capture party-seat.tga')  # the host's rendered view, for a person to look at
            host.cmd('openmenu partyselect')
            count = wait_for(lambda: gui(host, 'LBL_COUNT'), lambda g: g.get('LBL_COUNT'), timeout=15)
            check('selection screen offers one place while the seat is taken',
                  count['LBL_COUNT']['text'].strip().endswith('1'), count)
            host.cmd('closescreen')
            gameplay(host)

            # One story companion joins: it takes portrait 2, the guest moves to portrait 3.
            reply = host.cmd(f'spawncompanion {COMPANION} 1')
            check('a companion joins the party', reply.get('ok') and len(party_ids()) == 2, reply.get('output'))
            companion = party_ids()[1]
            guest_id = wait_for(guest_now, lambda g: g > 0, timeout=20)
            now = seats()
            hud = gui(host, 'LBL_CHAR2', 'LBL_CHAR3', 'PB_VIT3')
            check('companion holds portrait 2, guest moves to portrait 3', now['portraits'][1] == dict(id=companion, seat=False)
                  and now['portraits'][2] == dict(id=guest_id, seat=True), now.get('portraits'))
            check('HUD shows all three portraits', hud['LBL_CHAR2']['visible'] and hud['LBL_CHAR3']['visible']
                  and hud['PB_VIT3']['visible'], hud)

            # A second companion fills the party: the story wins, the guest has no portrait but keeps its seat.
            reply = host.cmd(f'spawncompanion {COMPANION} 2')
            check('a second companion joins the party', reply.get('ok') and len(party_ids()) == 3, reply.get('output'))
            guest_id = wait_for(guest_now, lambda g: g > 0, timeout=20)
            now = seats()
            check('full party: all portraits are party members, the seat is still held',
                  all(not p['seat'] and p['id'] for p in now['portraits']) and now.get('taken') == 1
                  and guest_id not in [p['id'] for p in now['portraits']], now)
            host.cmd('openmenu partyselect')
            count = wait_for(lambda: gui(host, 'LBL_COUNT'), lambda g: g.get('LBL_COUNT'), timeout=15)
            check('selection screen never shows a negative count', count['LBL_COUNT']['text'].strip().endswith('0'), count)
            host.cmd('closescreen')

        gameplay(host)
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
