"""Live run, with Player2 and a hidden game: one companion levels itself from 1 to 20, and every choice is kept
with the reason they gave, to be read and judged.

Runs the same code Play-KotOR-Companion runs (GameBridge, the controller's tick), hidden, on a free UDP port and in
disposable copies. The test character starts at level 1; the host is given the experience of level 20, so nineteen
levels wait, one behind the other. Each is theirs to take: what the game offered, what they picked, what the host
made of it, and why they say they picked it are written down. Only what code can fairly judge is marked pass or
fail; whether the choices are good ones is for a reader.

Before any of it they are handed a blaster pistol and a short sword, and settle for themselves which to hold. At
the end the game's own tables say whether what they learned goes with what is in their hand, and a fight is staged
to see what they use.

  python tools/level_run_live_check.py [--profile NAME] [--levels 20] [--engine-dir <folder with host/ and join/>]
"""
import argparse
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
sys.path.insert(0, str(ROOT / 'tests'))
from smoke_reone import advance_dialogue, gameplay  # noqa: E402
from companion_launch_bot_check import Soft  # noqa: E402
from fight_bot_check import ENEMIES, HOSTILE  # noqa: E402
from loot_bot_check import use_build  # noqa: E402
from played_session_check import joules  # noqa: E402
from test_character_sheet import sheet as persona  # noqa: E402
from kotor_player2 import arms  # noqa: E402
from kotor_player2.build import legal_level_choice, level_line, worn  # noqa: E402
from kotor_player2.controller import Controller  # noqa: E402
from kotor_player2.engine import GameBridge, available_port, engine_set  # noqa: E402
from kotor_player2.player2 import Player2Client  # noqa: E402
from kotor_player2.profile import ProfileStore  # noqa: E402

XP_FOR = lambda level: level * (level - 1) // 2 * 1000  # noqa: E731  the game's own table: 190,000 for level 20
FLOOR = 500    # joules: the run stops and says so below this
PISTOL, SWORD = 'g_w_blstrpstl001', 'g_w_shortswrd01'


def main():
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8', errors='replace')
    parser = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    parser.add_argument('--profile', default=None, help='a Player2 AI config profile (default: the app\'s own model)')
    parser.add_argument('--levels', type=int, default=20)
    parser.add_argument('--engine-dir', default=None)
    parser.add_argument('--hand', default=f'{PISTOL},{SWORD}', help='templates handed to them before the levels, comma-separated (a pair of the same makes two)')
    args = parser.parse_args()
    stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    run = ROOT / 'local/player2-engine-runs' / f'{stamp}-level-run'
    run.mkdir(parents=True)
    chosen = use_build(args.engine_dir) if args.engine_dir else engine_set(ROOT)
    udp = available_port(socket.SOCK_DGRAM)
    if udp == 27015:
        raise RuntimeError('Refusing the play port.')
    key = json.loads((ROOT / 'local/player2/profile.json').read_text(encoding='utf-8'))['game_client_id']
    checks, faults, taken, made = [], [], [], []
    before = joules()
    detail = dict(run=str(run), engine=chosen['name'], engine_sha256=chosen['sha256'], profile=args.profile)

    def check(name, passed, info=None):
        checks.append(dict(name=name, passed=bool(passed), detail=info))
        print(f"[{'PASS' if passed else 'FAIL'}] {name}: {json.dumps(info, ensure_ascii=False)[:600]}", flush=True)
        return bool(passed)

    def mind(game_id):
        client = Player2Client(game_id, ai_profile=args.profile)
        made.append(client)
        return client

    profile = ProfileStore(run / 'profile.json')
    profile.configure({'game_client_id': key, 'speaks_first': 'never', 'thoughts': False})
    profile.set_sheet(persona())
    profile.mark_introduced()
    bridge = GameBridge(ROOT, profile, host_port=udp, visible=False, host_runtime=run / 'host', guest_runtime=run / 'guest')
    controller = Controller(ROOT, profile, bridge=bridge, client_factory=mind)
    take = controller._take_level

    def watched(options, picked, note):
        """Every level as it is taken: what was offered, what they picked, what the host would allow of it."""
        choice, summary = legal_level_choice(options, picked)
        notes = options.get('notes') or {}
        names = {c['id']: c.get('name') for c in options['feats']['candidates']}
        asked_feats = [f for f in (picked or {}).get('feats') or [] if type(f) is int] if isinstance(picked, dict) else []
        taken.append(dict(level=options.get('level'), offered=options, picked=picked, sent=choice, line=level_line(summary),
                          theirs=summary.get('theirs'), trimmed=summary.get('trimmed'), why=(picked or {}).get('why') if isinstance(picked, dict) else None, note=note,
                          feats=[dict(name=name, what=next((notes[i] for i, n in names.items() if n == name and notes.get(i)), '')) for name in summary['feats']],
                          asked_barred=[names.get(f) for f in asked_feats if f in set(options.get('wasted') or ())]))
        print(f"[LEVEL {options.get('level')}] {level_line(summary)} | theirs={summary.get('theirs')} | why: {(picked or {}).get('why') if isinstance(picked, dict) else None}", flush=True)
        return take(options, picked, note)

    controller._take_level = watched
    send = bridge.take_level

    def sending(choice):
        accepted, reason = send(choice)
        if not accepted:
            print(f'[SENT] {choice} -> refused: {reason}', flush=True)
        return accepted, reason

    bridge.take_level = sending
    try:
        name = profile.snapshot()['name']
        bridge.launch_host()
        host = Soft(bridge.host)
        host.cmd('newgame 0 LevelHost')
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
                time.sleep(0.15)
            return None

        def own():
            return (controller.snapshot().get('context') or {}).get('own_sheet') or {}

        run_until(lambda: controller.snapshot()['connected'] and own().get('level'), 60)

        def context():
            return controller.snapshot().get('context') or {}

        def in_hands():
            return {slot: item for slot, item in worn(bridge.gear() or {}).items() if slot in (4, 5)}

        # A pistol and a blade, both theirs: which they hold is for them to settle.
        gameplay(host)
        handing = [t.strip().lower() for t in args.hand.split(',') if t.strip()]
        for tpl in handing:
            host.cmd('additem ' + tpl)
        def count(tpl):
            return sum(1 for i in bridge.host_items() or [] if i['tpl'].lower() == tpl)
        need = {tpl: handing.count(tpl) for tpl in handing}
        run_until(lambda: all(count(tpl) >= n for tpl, n in need.items()), 30)
        controller._set(host_items=bridge.host_items())
        for tpl in handing:
            run_until(lambda: context().get('connected') and context().get('actions_allowed') and context().get('own'), 90)
            before_count = count(tpl)
            if not before_count:
                print(f'[NOTE] {tpl}: none left in the player's pack to hand over (the game stacked them, and the stack went with the first)', flush=True)
                continue
            controller._hand(tpl)
            run_until(lambda: count(tpl) < before_count, 20)   # gone from the player's pack before the next
        run_until(lambda: bool(in_hands()) and not controller.pending, 120)
        detail['armed'] = {str(slot): item['name'] for slot, item in in_hands().items()}
        detail['handed'] = handing
        detail['bag_after_handing'] = [(i.get('name'), i.get('stack')) for i in (bridge.gear() or {}).get('bag', [])]
        print('[BAG] ' + json.dumps(detail['bag_after_handing']), flush=True)
        check('handed ' + ', '.join(handing) + ', they took something in hand themselves', bool(in_hands()),
              dict(hands=detail['armed'], last=controller.snapshot()['last_action']))
        first = own()
        check('they start at level 1', first.get('level') == 1, dict(level=first.get('level'), classes=first.get('classes')))
        host.cmd('selectleader')
        host.cmd(f'givexp {XP_FOR(args.levels)}')
        began = time.monotonic()
        stalled = time.monotonic()
        seen = 1
        while (own().get('level') or 1) < args.levels and time.monotonic() - began < 60 * 40:
            if joules() is not None and joules() < FLOOR:
                check('enough joules to go on', False, 'stopped: below the floor')
                break
            run_until(lambda: (own().get('level') or 1) > seen, 20)
            if (own().get('level') or 1) > seen:
                seen, stalled = own()['level'], time.monotonic()
            elif time.monotonic() - stalled > 240:
                check('they went on levelling', False, dict(stuck_at=seen, last=controller.snapshot()['last_action'], error=controller.snapshot()['error'], faults=faults[-2:]))
                break
        last = own()
        check(f'they reached level {args.levels} by their own choices', last.get('level') == args.levels,
              dict(level=last.get('level'), classes=last.get('classes'), minutes=round((time.monotonic() - began) / 60, 1)))
        check('every level was taken with picks of their own, not the game\'s', taken and all(t['theirs'] for t in taken),
              [t['level'] for t in taken if not t['theirs']])
        check('they gave a reason at every level', taken and all((t['why'] or '').strip() for t in taken), [t['level'] for t in taken if not (t['why'] or '').strip()])
        refused = [t for t in taken if 'refused' in (t['note'] or '')]
        check('the host refused none of their picks', not refused, [(t['level'], t['note']) for t in refused])

        # What the game's own tables make of the build: does what they learned go with what is in their hand?
        facts = bridge.fight_facts() or {}
        gear = bridge.gear() or {}
        t = arms.tables(facts)
        held, carried = arms.weapons(gear, t)
        hold_ranged = {bool(kind.get('ranged')) for _, kind in held}
        bases = {kind['base'] for _, kind in held}
        mine = {f.get('id'): f.get('name') for f in last.get('feats') or []}
        for_weapons = {name: [k['label'] for k in t['kind'].values() if k.get('weapon') and feat_id in (k.get('focus'), k.get('spec'))]
                       for feat_id, name in mine.items()}
        for_weapons = {name: kinds for name, kinds in for_weapons.items() if kinds}
        off = [name for feat_id, name in mine.items()
               if any(k.get('weapon') and feat_id in (k.get('focus'), k.get('spec')) for k in t['kind'].values())
               and not any(feat_id in (t['kind'][b].get('focus'), t['kind'][b].get('spec')) for b in bases)]
        attacks = {name: (t['feat'].get(feat_id) or {}).get('use') for feat_id, name in mine.items() if (t['feat'].get(feat_id) or {}).get('use')}
        with_hand = sorted(name for name, use in attacks.items() if (use == 'ranged') in hold_ranged)
        detail['build'] = dict(hands=[f"{item['name']} ({arms.how(kind)})" for item, kind in held], carried=[item['name'] for item, _ in carried],
                               weapon_feats=for_weapons, weapon_feats_for_what_they_do_not_hold=off, attacks=attacks, attacks_that_go_with_their_hands=with_hand,
                               barred_asked=[(x['level'], x['asked_barred']) for x in taken if x.get('asked_barred')])
        print('[BUILD] ' + json.dumps(detail['build'], ensure_ascii=False), flush=True)
        check('the game\'s tables were to be had', bool(t['kind']) and bool(t['feat']), dict(kinds=len(t['kind']), feats=len(t['feat'])))
        check('they hold a weapon', bool(held), detail['build']['hands'])
        check('no weapon feat they have is for a weapon they do not hold', not off, off)
        learned = list(dict.fromkeys(f['name'] for x in taken for f in x.get('feats') or []))   # a level tried twice is one level
        use_now = {name: arms.use_of(feat_id, t) for feat_id, name in mine.items()}
        attacks = {name: use for name, use in use_now.items() if use}
        with_hand = sorted(name for name, use in attacks.items() if (use == 'ranged') in hold_ranged)
        stray = [name for name in learned if attacks.get(name) and (attacks[name] == 'ranged') not in hold_ranged]
        check('no attack they learned on the way is for a kind of weapon they do not hold', not stray, stray)
        firsts = [name for name in learned if attacks.get(name) and (attacks[name] == 'ranged') in hold_ranged
                  and not any(mine.get(b) for b in (t['feat'].get(next(i for i, n in mine.items() if n == name)) or {}).get('after') or [])]
        detail['build'].update(attacks=attacks, attacks_that_go_with_their_hands=with_hand, new_attack_lines_learned=firsts, attacks_for_other_weapons_learned=stray)
        improved = [name for name in learned if attacks.get(name) and (attacks[name] == 'ranged') in hold_ranged]
        check('the attacks that go with what they hold were improved at least once', bool(improved), dict(improved=improved, learned=learned))

        # A fight at the end: what the game queues for them.
        def enemy():
            before_ids = {x.get('id') for x in host.state('dumpstate 80').get('nearby', [])}
            for template in ENEMIES:
                host.cmd('spawncreature ' + template)
                time.sleep(0.8)
                new = [x for x in host.state('dumpstate 80').get('nearby', []) if x.get('id') not in before_ids and x.get('type') == 'creature' and x.get('maxhp')]
                if new:
                    host.cmd('selectobjectbyid ' + str(new[0]['id']))
                    host.cmd('setfaction ' + str(HOSTILE))
                    return new[0]['id']
            return None

        run_until(lambda: context().get('connected') and context().get('actions_allowed'), 90)
        foes = [e for e in (enemy() for _ in range(3)) if e]
        seen, fight_began = [], time.monotonic()
        while time.monotonic() - fight_began < 35:
            advance_dialogue(host)
            host.cmd('selectleader')
            host.cmd('setvitals hp=400')
            for foe in foes:
                host.cmd(f'setvitals hp=400 @{foe}')
            tick()
            for action in bridge.own_actions((context().get('own') or {}).get('id') or 0):
                if action not in seen:
                    seen.append(action)
            time.sleep(0.15)
        for foe in foes:
            host.cmd('selectobjectbyid ' + str(foe))
            host.cmd('kill')
        host.cmd('selectleader')
        run_until(lambda: not context().get('fighting'), 30)
        run_until(lambda: False, 4)
        used = arms.tables(facts) and [mine.get(feat) for _, feat, _, _ in seen if feat is not None and mine.get(feat)]
        record = [e['text'] for e in controller._memory().select(kinds=('noted',), limit=40) if e['text'].startswith('In that fight')][::-1]
        detail['fight'] = dict(queued=[list(a) for a in seen][:10], feats_used=sorted(set(used or [])), record=record[-1:])
        print('[FIGHT] ' + json.dumps(detail['fight'], ensure_ascii=False), flush=True)
        check('in a fight they used a trained attack that goes with what they hold', any(name in with_hand for name in used or []),
              dict(used=sorted(set(used or [])), go_with_hands=with_hand))
        detail['final'] = dict(level=last.get('level'), classes=last.get('classes'), abilities=last.get('abilities'),
                               skills=[(s.get('name'), s.get('rank')) for s in last.get('skills', [])],
                               feats=[f.get('name') for f in last.get('feats', [])], powers=[p.get('name') for p in last.get('powers', [])],
                               hp=last.get('maxHp'), force=last.get('maxForce'))
        print('[FINAL] ' + json.dumps(detail['final'], ensure_ascii=False), flush=True)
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
        after = joules()
        passed = sum(1 for c in checks if c['passed'])
        detail.update(passed=passed, failed=len(checks) - passed, checks=checks, taken=taken, faults=faults[:10],
                      model=next((c.last_model for c in made if getattr(c, 'last_model', None)), None), joules=dict(before=before, after=after))
        (run / 'report.json').write_text(json.dumps(detail, indent=1, ensure_ascii=False), encoding='utf-8')
        print(f"RESULT {passed} passed / {len(checks) - passed} failed on {detail['model']}. Joules {before} -> {after}. -> {run / 'report.json'}", flush=True)
    return 0 if checks and all(c['passed'] for c in checks) else 1


if __name__ == '__main__':
    sys.exit(main())
