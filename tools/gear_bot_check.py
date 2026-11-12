"""Bot check for self-directed equipment (engine fork: coopgear, coopgive, coopbag).

Two real engine clients on this PC (headless host and guest) in disposable runtime copies, on a
free UDP port (never 27015). The host hands the guest items from its own inventory; the guest
reads what it carries and where each thing may go, and changes what it wears through the same
code the companion uses (kotor_player2.build). The host judges every change.

  python tools/gear_bot_check.py --engine-dir <folder with the fork's engine>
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
from kotor_player2.build import (gear_line, gear_request, gear_stamp, legal_gear_changes, plain_gear_changes,  # noqa: E402
                                 wearable, worn)
from kotor_player2.engine import copy_runtime  # noqa: E402

NAME = 'GearCompanion'
PISTOL, BLADE, SUIT, HEAVY, MEDPAC = 'g_w_blstrpstl001', 'g_w_shortswrd01', 'g_a_class4001', 'g_a_class8001', 'g_i_medeqpmnt01'


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--engine-dir', required=True)
    args = parser.parse_args()
    stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    run = ROOT / 'local/player2-engine-runs' / f'{stamp}-gear'
    game = ROOT / 'test-install'
    copy_runtime(args.engine_dir, run / 'host')
    copy_runtime(args.engine_dir, run / 'guest')
    udp = allocate_port(socket.SOCK_DGRAM)
    if udp == 27015:
        raise RuntimeError('Refusing the play port.')
    checks, peers = [], []
    detail = dict(run=str(run), engine_sha256=hashlib.file_digest((run / 'host/engine.exe').open('rb'), 'sha256').hexdigest())

    def check(name, passed, info=None):
        checks.append(dict(name=name, passed=bool(passed), detail=info))
        print(f"[{'PASS' if passed else 'FAIL'}] {name}: {json.dumps(info)[:320]}", flush=True)
        return bool(passed)

    transcript = (run / 'transcript.jsonl').open('w', encoding='utf-8')
    try:
        host = Peer('HostPlayer', run / 'host', game, allocate_port(socket.SOCK_STREAM), udp, transcript, 'free')
        peers.append(host)
        host.cmd('newgame 0')
        gameplay(host)
        guest = Peer(NAME, run / 'guest', game, allocate_port(socket.SOCK_STREAM), udp, transcript, 'free')
        peers.append(guest)
        guest.cmd(f'coopjoin 127.0.0.1:{udp}')
        wait_for(guest.state, lambda s: s.get('state') == 'joined')
        guest.cmd('coopnewguest 0 ' + NAME)
        wait_for(guest.state, lambda s: s.get('state') == 'joined' and s.get('loaded'), timeout=90,
                 pump=lambda: advance_dialogue(host))
        wait_for(lambda: guest.state('coopdump'), lambda s: s.get('controlled', 0) > 0, timeout=40)
        gameplay(host)
        wait_for(guest.state, lambda s: s.get('sheet', {}).get('valid'), timeout=30)

        def gear():
            # Their body is away for a moment during a change of area; ask again.
            deadline = time.monotonic() + 20
            while True:
                reply = guest.cmd('coopgear')
                if reply.get('ok'):
                    return json.loads(''.join(reply['output']))
                if time.monotonic() > deadline:
                    raise RuntimeError('coopgear: ' + ' '.join(reply.get('output', [])))
                time.sleep(0.2)

        def sheet_slot(slot):
            return guest.state().get('sheet', {}).get('equipment', {}).get(str(slot), '')

        def host_view():
            """What the host's own world says the guest's character has on: {slot: template}."""
            guest_id = next((c['guest']['id'] for c in host.state().get('clients', []) if c.get('guest', {}).get('id')), 0)
            state = host.state('dumpstate 200')
            for obj in state.get('nearby', []) + state.get('party', []):
                if obj.get('id') == guest_id:
                    return {int(k): v for k, v in obj.get('equipped', {}).items()}
            return None

        def wear(tpl, slot, expect=True):
            """The companion's own way of changing a slot: send it, then believe only the host's word."""
            reply = guest.cmd(f"coopequip {tpl or 'none'} {slot}")
            if not reply.get('ok'):
                return False
            deadline = time.monotonic() + (5 if expect else 2)
            while time.monotonic() < deadline:
                if sheet_slot(slot).lower() == (tpl or '').lower():
                    return True
                time.sleep(0.15)
            return False

        start = gear()
        check('the guest reads what it has on', worn(start).get(1, {}).get('name') and len(start['slots']) == 9,
              dict(on={s: i['name'] for s, i in worn(start).items()}, carrying=[i['name'] for i in start['bag']]))
        bag_before = host.state('coopbag')
        for tpl in (PISTOL, BLADE, SUIT, HEAVY, MEDPAC):
            host.cmd('additem ' + tpl)
        bag = wait_for(lambda: host.state('coopbag'), lambda b: len(b) >= len(bag_before) + 5, timeout=10)
        names = {i['tpl']: i['name'] for i in bag}
        check('the host sees what it could hand over, by name', all(names.get(t) for t in (PISTOL, BLADE, SUIT, HEAVY, MEDPAC)),
              {t: names.get(t) for t in (PISTOL, BLADE, SUIT, HEAVY, MEDPAC)})

        reply = guest.cmd(f'coopgive {NAME} {PISTOL}')
        check('a guest cannot give', not reply.get('ok'), reply.get('output'))
        reply = host.cmd('coopgive Nobody ' + PISTOL)
        check('refused: giving to nobody', not reply.get('ok') and 'no such player' in ' '.join(reply.get('output', [])), reply.get('output'))
        reply = host.cmd(f'coopgive {NAME} g_w_nothing01')
        check('refused: giving what the host does not have', not reply.get('ok') and 'no such item' in ' '.join(reply.get('output', [])),
              reply.get('output'))

        for tpl in (PISTOL, BLADE, SUIT, HEAVY, MEDPAC):
            reply = host.cmd(f'coopgive {NAME} {tpl}')
            if not reply.get('ok'):
                check('the host hands over ' + tpl, False, reply.get('output'))
        now = wait_for(gear, lambda g: len(g['bag']) >= len(start['bag']) + 5, timeout=15)
        carried = {i['tpl']: i for i in now['bag']}
        check('everything handed over is in the guest\'s bag', all(t in carried for t in (PISTOL, BLADE, SUIT, HEAVY, MEDPAC)),
              [i['name'] for i in now['bag']])
        left = {i['tpl'] for i in host.state('coopbag')}
        check('and no longer in the host\'s', not left & {PISTOL, BLADE, SUIT, HEAVY, MEDPAC}, sorted(left)[:12])
        check('weapons fit the hands, armour the body', 4 in carried[PISTOL]['slots'] and 4 in carried[BLADE]['slots'] and 1 not in carried[PISTOL]['slots']
              and carried[SUIT]['slots'] == [1], {t: carried[t]['slots'] for t in (PISTOL, BLADE, SUIT)})
        check('armour they are not trained for fits nowhere, with the reason', carried[HEAVY]['slots'] == []
              and 'training' in carried[HEAVY].get('cannot', ''), dict(slots=carried[HEAVY]['slots'], cannot=carried[HEAVY].get('cannot')))
        check('a medpac is carried but is not equipment', carried[MEDPAC]['slots'] == [] and 'cannot' not in carried[MEDPAC],
              carried[MEDPAC]['slots'])
        check('items come with a name and a description', all(carried[t]['name'] and carried[t]['description'] for t in (PISTOL, SUIT)),
              dict(name=carried[PISTOL]['name'], description=carried[PISTOL]['description'][:90]))
        detail['request'] = gear_request(now)

        # ---- The host refuses what the rules do not allow.
        before = host_view()
        check('refused: a pistol on the head', not wear(PISTOL, 0, expect=False) and sheet_slot(0) == '',
              guest.state().get('lastResult'))
        check('refused: armour they are not trained for', not wear(HEAVY, 1, expect=False) and sheet_slot(1).lower() != HEAVY,
              guest.state().get('lastResult'))
        check('nothing changed after the refusals', host_view() == before, host_view())

        # ---- Their own picks, through the companion's code: the blade in hand, the combat suit on.
        items = wearable(now)
        number = {i['tpl']: n for n, i in enumerate(items, 1)}
        picked = dict(changes=[dict(slot=4, item=number[BLADE]), dict(slot=1, item=number[SUIT]),
                               dict(slot=0, item=number[PISTOL]), dict(slot=1, item=99)], why='A blade is honest.')
        changes = legal_gear_changes(now, picked)
        check('their picks are cut down to what the game allows', [(c['slot'], c['tpl']) for c in changes] == [(1, SUIT), (4, BLADE)],
              changes)
        done = [c for c in changes if wear(c['tpl'], c['slot'])]
        check('the host accepts both changes', len(done) == 2, gear_line(done) if done else None)
        seen = wait_for(host_view, lambda v: v and v.get(4, '').lower() == BLADE and v.get(1, '').lower() == SUIT, timeout=10)
        check('the host\'s world shows the blade in hand and the suit on', True, seen)
        after = wait_for(gear, lambda g: worn(g).get(4, {}).get('tpl', '').lower() == BLADE, timeout=10)
        check('the guest reads the same back, with the old clothes in the bag', worn(after)[1]['tpl'].lower() == SUIT
              and any(i['tpl'].lower() == worn(start)[1]['tpl'].lower() for i in after['bag']),
              dict(on={s: i['name'] for s, i in worn(after).items()}, carrying=[i['name'] for i in after['bag']]))
        check('the arrangement reads as changed', gear_stamp(after) != gear_stamp(now))
        check('with a weapon in hand, nothing more is filled without a mind to ask', plain_gear_changes(after) == [], plain_gear_changes(after))

        # ---- Taking off and swapping.
        check('they can put the blade away', wear(None, 4) and 4 not in wait_for(host_view, lambda v: v is not None and 4 not in v, timeout=10))
        empty = wait_for(gear, lambda g: 4 not in worn(g), timeout=10)
        check('without a mind to ask, an empty hand is filled', [c['slot'] for c in plain_gear_changes(empty)] == [4], plain_gear_changes(empty))
        check('they can take the pistol instead', wear(PISTOL, 4) and wait_for(host_view, lambda v: v and v.get(4, '').lower() == PISTOL, timeout=10))

        # ---- What they wear outlives a change of area (the host builds their character anew there).
        host.cmd('warp end_m01ab')
        began = time.monotonic()
        while time.monotonic() - began < 90:
            advance_dialogue(host)
            state = host.state('dumpstate')
            if state.get('module') == 'end_m01ab' and state.get('screen') == 'in_game' and guest.state().get('loaded'):
                break
            time.sleep(0.3)
        kept = wait_for(host_view, lambda v: v and v.get(4, '').lower() == PISTOL and v.get(1, '').lower() == SUIT, timeout=40)
        there = wait_for(gear, lambda g: worn(g).get(4, {}).get('tpl', '').lower() == PISTOL, timeout=20)
        check('in the next area they still wear what they chose', worn(there)[1]['tpl'].lower() == SUIT, dict(host=kept, guest={s: i['name'] for s, i in worn(there).items()}))
        check('and still carry the rest', {BLADE, HEAVY, MEDPAC} <= {i['tpl'].lower() for i in there['bag']}, [i['name'] for i in there['bag']])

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
