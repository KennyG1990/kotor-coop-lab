"""Bot check for self-directed level-ups (engine fork: cooplevelupoptions, cooplevelupchoose).

Two real engine clients on this PC (headless host and guest) in disposable runtime copies, on a
free UDP port (never 27015). The guest plays its own character, as the Player2 companion does.
The host gives experience; the guest reads what it may take, and its choices go through the same
code the companion uses (kotor_player2.build) and are judged by the host.

  python tools/level_up_bot_check.py --engine-dir <folder with the fork's engine>
"""
import argparse
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import re
import socket
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'tools'))
from smoke_reone import Peer, advance_dialogue, allocate_port, gameplay, wait_for  # noqa: E402
from kotor_player2.build import format_choice, legal_level_choice, level_line, level_request, parse_choice  # noqa: E402
from kotor_player2.engine import copy_runtime  # noqa: E402

NAME = 'BuildCompanion'


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--engine-dir', required=True)
    args = parser.parse_args()
    stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    run = ROOT / 'local/player2-engine-runs' / f'{stamp}-levelup'
    game = ROOT / 'test-install'
    copy_runtime(args.engine_dir, run / 'host')
    copy_runtime(args.engine_dir, run / 'guest')
    udp = allocate_port(socket.SOCK_DGRAM)
    if udp == 27015:
        raise RuntimeError('Refusing the play port.')
    checks, peers = [], []
    detail = dict(run=str(run), levels=[],
                  engine_sha256=hashlib.file_digest((run / 'host/engine.exe').open('rb'), 'sha256').hexdigest())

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
        guest.cmd(f'coopjoin 127.0.0.1:{udp}')
        wait_for(guest.state, lambda s: s.get('state') == 'joined')
        guest.cmd('coopnewguest 0 ' + NAME)
        wait_for(guest.state, lambda s: s.get('state') == 'joined' and s.get('loaded'), timeout=90,
                 pump=lambda: advance_dialogue(host))
        wait_for(lambda: guest.state('coopdump'), lambda s: s.get('controlled', 0) > 0, timeout=40)
        gameplay(host)

        def sheet():
            return guest.state().get('sheet', {})

        def host_level():
            for client in host.state().get('clients', []):
                if client.get('guest', {}).get('name') == NAME:
                    return client['guest'].get('level')
            return None

        def options():
            reply = guest.cmd('cooplevelupoptions')
            if not reply.get('ok'):
                return None, ' '.join(reply.get('output', []))
            return json.loads(''.join(reply['output'])), ''

        def ask(choice):
            """(accepted, reason) from the host for a choice the guest sends."""
            reply = guest.cmd('cooplevelupchoose ' + choice)
            match = re.search(r'seq=(\d+)', ' '.join(reply.get('output', [])))
            if not reply.get('ok') or not match:
                return False, 'not sent: ' + ' '.join(reply.get('output', []))
            deadline = time.monotonic() + 10
            while time.monotonic() < deadline:
                answer = guest.state('coopresult ' + match.group(1))
                if not answer.get('pending'):
                    return bool(answer.get('accepted')), answer.get('reason', '')
                time.sleep(0.1)
            return False, 'no answer'

        wait_for(sheet, lambda s: s.get('valid'), timeout=30)
        start = sheet()
        none, why = options()
        check('no options while no level is waiting', none is None and 'no level-up allowed' in why, why)
        reply = guest.cmd('cooplevelupchoose c0|a-1|s|f|p')
        check('no choice is sent while no level is waiting', not reply.get('ok'), reply.get('output'))

        # Level 5 needs 10,000 XP: four levels wait, one of them (the fourth) with an ability point.
        host.cmd('givexp 10000')
        wait_for(sheet, lambda s: s.get('levelUp'), timeout=20)
        check('the host\'s experience reaches the guest and a level waits', sheet().get('xp', 0) >= 10000, sheet())

        def take(label, picker, expect_theirs):
            """One level: read the options, let picker(options) say what is wanted, send the legal choice."""
            before = sheet()
            opts, why = options()
            if not check(f'{label}: the options are reported', bool(opts) and opts['level'] == before['level'] + 1
                         and opts['skills']['points'] >= 1 and len(opts['skills']['list']) == 8
                         and len(opts['feats']['candidates']) >= opts['feats']['choices'], why or dict(
                             level=opts['level'], cls=opts['className'], points=opts['skills']['points'],
                             feats=[opts['feats']['choices'], len(opts['feats']['candidates'])],
                             powers=[opts['powers']['choices'], len(opts['powers']['candidates'])],
                             ability=opts['ability']['due'], recommended=opts['recommended'])):
                return None, None
            picked = picker(opts)
            choice, summary = legal_level_choice(opts, picked)
            accepted, reason = ask(choice)
            check(f'{label}: the host accepts the choice', accepted, dict(choice=choice, reason=reason, line=level_line(summary)))
            after = wait_for(sheet, lambda s: s.get('level', 0) > before['level'], timeout=15)
            check(f'{label}: the level is taken on both sides', after['level'] == opts['level'] and host_level() == opts['level'],
                  dict(guest=after['level'], host=host_level()))
            check(f'{label}: the choice was {"their own" if expect_theirs else "the game\'s"}',
                  summary['theirs'] == expect_theirs and (choice != opts['recommended']) == expect_theirs
                  or parse_choice(choice) == parse_choice(opts['recommended']) and not expect_theirs,
                  dict(choice=choice, recommended=opts['recommended']))
            detail['levels'].append(dict(label=label, choice=choice, recommended=opts['recommended'], line=level_line(summary),
                                         request_chars=len(level_request(opts))))
            return opts, parse_choice(choice)

        # ---- Level 2: the host refuses what the rules do not allow, then accepts a choice that is not Recommended.
        opts, _ = options()
        level_before = sheet()['level']
        rec = parse_choice(opts['recommended'])
        too_many = format_choice(opts['class'], -1, {s['id']: 4 for s in opts['skills']['list']}, rec['feats'], rec['powers'])
        check('refused: more skill ranks than there are points', ask(too_many)[0] is False, ask(too_many))
        stranger = format_choice(opts['class'], -1, rec['skills'], [9999] * max(1, opts['feats']['choices']), rec['powers'])
        check('refused: a feat that is not a candidate', ask(stranger)[0] is False, ask(stranger))
        early = format_choice(opts['class'], 0, rec['skills'], rec['feats'], rec['powers'])
        check('refused: an ability point on a level that has none', not opts['ability']['due'] and ask(early)[0] is False, ask(early))
        other_class = format_choice(opts['class'] + 1, -1, rec['skills'], rec['feats'], rec['powers'])
        check('refused: a class the character does not have', ask(other_class)[0] is False, ask(other_class))
        time.sleep(1.0)
        check('nothing changed after the refusals', sheet()['level'] == level_before and sheet().get('levelUp'), sheet())

        def own_way(o):
            """A character that wants what the game would not pick for it."""
            recommended = parse_choice(o['recommended'])
            feats = [c['id'] for c in o['feats']['candidates'] if c['id'] not in recommended['feats']]
            skills = sorted((s for s in o['skills']['list'] if s['id'] not in recommended['skills']),
                            key=lambda s: (s['cost'], -s['id']))
            return dict(ability=None, skills=[dict(id=s['id'], ranks=2) for s in skills[:2]],
                        feats=feats[-o['feats']['choices']:] if o['feats']['choices'] else [], powers=[],
                        why='I would rather be useful with my hands than quick with a blade.')

        opts2, chose2 = take('level 2', own_way, True)

        # ---- Level 3: no picks at all (Player2 unavailable): the game's Recommended set.
        opts3, chose3 = take('level 3', lambda o: None, False)
        if opts2 and opts3 and chose2:
            ranks = {s['id']: s['rank'] for s in opts3['skills']['list']}
            was = {s['id']: s['rank'] for s in opts2['skills']['list']}
            check('level 2\'s skill ranks are on the character', all(ranks[k] == was[k] + v for k, v in chose2['skills'].items()),
                  dict(chose=chose2['skills'], before=was, after=ranks))
            still = [c['id'] for c in opts3['feats']['candidates']]
            check('level 2\'s feat is held (no longer offered)', all(f not in still for f in chose2['feats']),
                  dict(chose=chose2['feats']))

        # ---- Level 4: an ability point, spent their own way.
        def with_ability(o):
            recommended = parse_choice(o['recommended'])
            return dict(ability=5 if recommended['ability'] != 5 else 4, skills=[], feats=[], powers=[], why='I listen better than I fight.')

        opts4, chose4 = take('level 4', with_ability, True)
        check('level 4 offers an ability point', bool(opts4) and opts4['ability']['due'], opts4 and opts4['ability'])

        # ---- Level 5: a careless answer (too many ranks, unknown ids, an ability point that is not due) is made legal.
        def careless(o):
            first = o['skills']['list'][0]['id']
            return dict(ability=3, skills=[dict(id=first, ranks=10), dict(id=77, ranks=2), dict(id='x', ranks=1)],
                        feats=[9999, -4, 'power attack'], powers=[12345], why='')

        opts5, chose5 = take('level 5', careless, True)
        if opts4 and opts5 and chose4:
            scores = {a['id']: a['score'] for a in opts5['ability']['scores']}
            was = {a['id']: a['score'] for a in opts4['ability']['scores']}
            check('level 4\'s ability point is on the character', scores[chose4['ability']] == was[chose4['ability']] + 1,
                  dict(ability=chose4['ability'], before=was, after=scores))
        if chose5:
            check('level 5: the careless answer was made legal', chose5['ability'] == -1 and 9999 not in chose5['feats'], chose5)

        end = sheet()
        check('four levels taken; no level waits', end['level'] == start['level'] + 4 and not end.get('levelUp'),
              dict(start=start['level'], end=end['level'], levelUp=end.get('levelUp')))
        none, why = options()
        check('no options once the levels are taken', none is None, why)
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
