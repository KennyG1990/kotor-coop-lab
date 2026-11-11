"""Connect a real local guest to the exact prepared host executable and port.

Both processes run on this PC with disposable working directories. This is not
an internet reachability test and never configures a router or firewall.
The engine places automatic saves beside its executable. Existing play saves
are refused, and this test's newly generated saves are archived on cleanup.
"""
import argparse
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import shutil
import socket
import sys
import time
import uuid

from smoke_reone import Peer, allocate_port, advance_dialogue, distance, gameplay, object_by_id, stationary, wait_for

ROOT = Path(__file__).resolve().parents[1]
NAME = 'SimulatedFriend'
PORT = 27015


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--address', required=True, help='this PC\'s LAN IPv4 address')
    args = parser.parse_args()
    socket.inet_pton(socket.AF_INET, args.address)
    host_saves = ROOT / 'play/host/saves'
    saves_root_existed = host_saves.exists()
    if host_saves.is_symlink() or host_saves.is_junction():
        raise RuntimeError('A linked play save directory is not supported')
    if host_saves.exists() and any(host_saves.iterdir()):
        raise RuntimeError('Existing play saves found; refusing a disposable new-game simulation in that runtime')
    # Refuse a port already held by an existing user session; never terminate it.
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as reservation:
        reservation.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        reservation.bind(('0.0.0.0', PORT))
    stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ') + '-' + uuid.uuid4().hex[:6]
    run_dir = ROOT / 'local' / 'connection-simulations' / stamp
    run_dir.mkdir(parents=True)
    executables = {role: ROOT / 'play' / role / 'engine.exe' for role in ('host', 'join')}
    review = json.loads((ROOT / 'local/package-review.json').read_text(encoding='utf-8'))
    package = next(p for p in review if p['project'] == 'McChaffeeFAF/kotor-coop')
    expected = next(m['sha256'] for m in package['members'] if m['path'].endswith('/engine.exe'))
    for exe in executables.values():
        with exe.open('rb') as source:
            if hashlib.file_digest(source, 'sha256').hexdigest() != expected:
                raise RuntimeError(f'Prepared executable hash differs from the verified release: {exe}')
    dirs = {}
    for role in ('host', 'join'):
        dirs[role] = run_dir / role
        dirs[role].mkdir()
        # Physical runtime support files; no links and no personal play saves.
        for source in executables[role].parent.iterdir():
            if source.is_file() and source.suffix.lower() in ('.dll', '.erf'):
                if source.is_symlink():
                    raise RuntimeError(f'Linked runtime support file refused: {source}')
                shutil.copy2(source, dirs[role] / source.name)
    (ROOT / 'local/connection-simulation-current.json').write_text(json.dumps(dict(run=str(run_dir)), indent=2))
    results, peers = [], []
    transcript = (run_dir / 'transcript.jsonl').open('w', encoding='utf-8')
    host = guest = None
    requires_reapproval = None

    def check(name, condition, detail=None):
        result = dict(name=name, passed=bool(condition), detail=detail)
        results.append(result)
        print(f"[{'PASS' if condition else 'FAIL'}] {name}: {json.dumps(detail)}", flush=True)
        if not condition:
            raise AssertionError(name)

    def snapshot(peer, label):
        for suffix, command in (('state', 'dumpstate 200'), ('net', 'netstatus'), ('objects', 'coopdump')):
            (run_dir / f'{label}-{suffix}.json').write_text(json.dumps(peer.state(command), indent=2))

    def matching_client():
        clients = host.state().get('clients', [])
        return next((c for c in clients if c.get('name') == NAME), None)

    def accept_if_pending():
        client = matching_client()
        if client and client.get('approval') == 'pending':
            host.cmd(f"coopapprove {client['id']} 1")
            return True
        return False

    def controlled_character():
        dump = guest.state('coopdump')
        controlled = dump.get('controlled', 0)
        return next((o for o in dump.get('objects', []) if o.get('id') == controlled), None)

    def close_owned(peer):
        peer.close()
        check(peer.role + ' exited cleanly', peer.proc.returncode == 0, peer.proc.returncode)
        peers.remove(peer)

    try:
        hp, gp = allocate_port(socket.SOCK_STREAM), allocate_port(socket.SOCK_STREAM)
        while gp == hp:
            gp = allocate_port(socket.SOCK_STREAM)
        host = Peer('HostPlayer', dirs['host'], ROOT / 'test-install', hp, PORT, transcript, 'free',
                    executable=executables['host'], ask_to_join=1)
        peers.append(host)
        check('exact prepared host executable on UDP 27015', True, str(executables['host']))
        check('host starts a disposable new game', host.cmd('newgame 0').get('ok'))
        gameplay(host)
        host.cmd('click end_locker01 now')
        wait_for(lambda: host.state('dumpstate'), lambda s: s.get('screen') == 'container',
                 timeout=30, pump=lambda: advance_dialogue(host))
        host.cmd('takeall')
        host.cmd('closescreen')
        host.cmd('equipauto @player')
        wait_for(lambda: host.state('dumpstate'),
                 lambda s: any(p.get('tag') == 'player' and p.get('equipped') for p in s.get('party', [])),
                 timeout=20, pump=lambda: advance_dialogue(host))
        gameplay(host)
        check('host completes the opening locker/equipment setup', True)
        snapshot(host, 'host-before-join')

        guest = Peer(NAME, dirs['join'], ROOT / 'test-install', gp, PORT, transcript, 'free',
                     executable=executables['join'])
        peers.append(guest)
        check('separate real guest process starts', guest.proc.pid != host.proc.pid)
        check('guest sends LAN-address join', guest.cmd(f'coopjoin {args.address}:{PORT}').get('ok'),
              f'{args.address}:{PORT}')
        wait_for(guest.state, lambda s: s.get('state') == 'joined')
        check('guest creates a separate character', guest.cmd(f'coopnewguest 0 {NAME}').get('ok'))
        pending = wait_for(matching_client, lambda c: c is not None and c.get('approval') == 'pending')
        check('host receives an actual pending join request', pending['name'] == NAME,
              dict(id=pending['id'], name=pending['name'], approval=pending['approval'], address=pending.get('address')))
        check('pending guest has no controlled avatar before approval', guest.state('coopdump').get('controlled', 0) == 0)
        snapshot(host, 'pending-approval')
        check('bot accepts through the host approval command', host.cmd(f"coopapprove {pending['id']} 1").get('ok'))
        gameplay(host)
        avatar = wait_for(controlled_character, lambda o: o is not None,
                          pump=lambda: advance_dialogue(host))
        hn, gn = host.state(), guest.state()
        check('host sees both players', hn.get('players') == 2, hn.get('players'))
        check('guest receives the host module', gn.get('module') == hn.get('module') and gn.get('loaded'), gn.get('module'))
        check('guest joins in Free Mode', gn.get('mode') == hn.get('mode') == 'free')
        check('replica binding is clean', gn.get('unmatched') == 0 and gn.get('violations') == 0,
              dict(replicas=gn.get('replicas'), unmatched=gn.get('unmatched'), violations=gn.get('violations')))
        controlled = avatar['id']
        host_avatar = object_by_id(host, controlled)
        host_party = [p['id'] for p in host.state('dumpstate')['party']]
        check('guest is their own character outside the host party',
              host_avatar is not None and host_avatar.get('name') == NAME and controlled not in host_party,
              dict(name=host_avatar.get('name') if host_avatar else None, guest_id=controlled, party_ids=host_party))
        initial = avatar['pos']
        check('guest sends a movement command', guest.cmd(f'coopmove {initial[0] + 2:.3f} {initial[1]:.3f} 0').get('ok'))
        moved = wait_for(lambda: object_by_id(guest, controlled),
                         lambda o: o is not None and distance(o['pos'], initial) > 0.5,
                         timeout=30, pump=lambda: advance_dialogue(host))
        check('simulated player actually moves', distance(moved['pos'], initial) > 0.5,
              dict(before=initial, after=moved['pos']))
        settled = stationary(guest, controlled)
        host_avatar = object_by_id(host, controlled)
        check('host observes the same guest movement', host_avatar is not None and distance(host_avatar['pos'], settled['pos']) < 0.5,
              dict(host=host_avatar.get('pos') if host_avatar else None, guest=settled['pos']))
        check('guest replica agrees with authority', distance(settled['localPos'], settled['pos']) < 0.5)

        marker = 'SIM_JOIN_' + stamp
        check('guest sends local test chat', guest.cmd('coopsay ' + marker).get('ok'))
        chat = wait_for(lambda: host.cmd('coopchat 20'), lambda r: marker in '\n'.join(r.get('output', [])))
        check('host receives guest chat', marker in '\n'.join(chat.get('output', [])))
        host.cmd('coopsay HOST_ACK_' + stamp)
        wait_for(lambda: guest.cmd('coopchat 20'), lambda r: ('HOST_ACK_' + stamp) in '\n'.join(r.get('output', [])))
        check('guest receives host chat', True)
        check('host rendered capture saved', host.cmd('capture simulated-host.tga').get('ok'))
        check('guest rendered capture saved', guest.cmd('capture simulated-guest.tga').get('ok'))
        snapshot(host, 'connected-host')
        snapshot(guest, 'connected-guest')
        guest_file = dirs['join'] / ('coop_guest_' + NAME + '.bin')
        check('guest character is saved privately', guest_file.is_file() and guest_file.stat().st_size > 0)

        close_owned(guest)
        wait_for(host.state, lambda s: s.get('players') == 1)
        check('host detects guest disconnect', True)
        for filename in ('engine.log', 'process-output.log', 'launch.json'):
            source = dirs['join'] / filename
            if source.exists():
                shutil.copy2(source, dirs['join'] / ('first-session-' + filename))
        guest = Peer(NAME, dirs['join'], ROOT / 'test-install', allocate_port(socket.SOCK_STREAM), PORT,
                     transcript, 'free', executable=executables['join'])
        peers.append(guest)
        check('new guest process requests rejoin', guest.cmd(f'coopjoin {args.address}:{PORT}').get('ok'))
        wait_for(guest.state, lambda s: s.get('state') == 'joined' and s.get('guest', {}).get('sent'))
        # A new process may need host approval again. Record that distinction;
        # do not silently call it automatic trusted recovery if it was re-approved.
        requires_reapproval = False
        def pump_rejoin():
            nonlocal requires_reapproval
            if accept_if_pending():
                requires_reapproval = True
            advance_dialogue(host)
        restored = wait_for(controlled_character, lambda o: o is not None, timeout=50, pump=pump_rejoin)
        gn = guest.state()
        host_avatar = object_by_id(host, restored['id'])
        check('guest reconnects without character recreation',
              gn.get('guest', {}).get('name') == NAME and host_avatar is not None and host_avatar.get('name') == NAME,
              dict(name=gn.get('guest', {}).get('name'), new_approval_needed=requires_reapproval))
        check('host again sees both players', host.state().get('players') == 2)
        check('rejoined replication remains clean', gn.get('unmatched') == 0 and gn.get('violations') == 0)
        snapshot(host, 'rejoined-host')
        snapshot(guest, 'rejoined-guest')
        guest.cmd('capture rejoined-guest.tga')
    except Exception as error:
        results.append(dict(name='exception', passed=False, detail=str(error)))
        print('SIMULATION FAILED: ' + str(error), flush=True)
        for peer in peers:
            try:
                snapshot(peer, 'failure-' + peer.role)
                peer.cmd('capture failure-view.tga')
            except Exception:
                pass
    finally:
        for peer in list(reversed(peers)):
            try:
                close_owned(peer)
            except Exception as error:
                results.append(dict(name='cleanup', passed=False, detail=str(error)))
        transcript.close()
        save_capture = dict(preexisting_save_entries=0, archived=False)
        try:
            if any(peer.proc is not None and peer.proc.poll() is None for peer in peers):
                raise RuntimeError('A test process is still running; leaving its save files in place')
            if host_saves.exists() and any(host_saves.iterdir()):
                expected_names = {'000001 - AUTOSAVE', '999999 - AREACHECKPOINT'}
                entries = list(host_saves.iterdir())
                if any(p.name not in expected_names for p in entries):
                    raise RuntimeError('Unexpected save entries were left in place for review')
                source = host_saves.resolve()
                destination = (run_dir / 'captured-host-saves').resolve()
                if not source.is_relative_to(ROOT.resolve()) or not destination.is_relative_to(run_dir.resolve()):
                    raise RuntimeError('Save capture path escaped the workspace')
                if any(p.is_symlink() or p.is_junction() for p in source.rglob('*')):
                    raise RuntimeError('Linked save entries were left in place')
                if destination.exists():
                    raise RuntimeError('Save capture destination already exists')
                source.rename(destination)
                if saves_root_existed:
                    host_saves.mkdir()
                save_capture.update(archived=True, destination=str(destination), folders=[p.name for p in entries])
        except Exception as error:
            results.append(dict(name='save cleanup', passed=False, detail=str(error)))
        summary = dict(
            passed=sum(r['passed'] for r in results), failed=sum(not r['passed'] for r in results), results=results,
            executable_sha256=expected, prepared_host=str(executables['host']), port=PORT,
            connect_address=args.address, mode='free', topology='Two real clients on one PC via its LAN IPv4 address',
            internet_test=False, firewall_changed=False, router_changed=False, original_install_changed=False,
            disposable_runtime=str(run_dir), reconnect_required_approval=requires_reapproval,
            campaign_verified=False, save_capture=save_capture)
        (run_dir / 'result.json').write_text(json.dumps(summary, indent=2))
        print(f"RESULT: {summary['passed']} passed, {summary['failed']} failed; {run_dir}", flush=True)
    return 0 if summary['failed'] == 0 else 1


if __name__ == '__main__':
    sys.exit(main())
