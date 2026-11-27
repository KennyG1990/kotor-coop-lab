"""Live check, Player2 answering, hidden game: two companions at once, each written afresh with a whole life of its
own, in the two party seats, under one limit on Player2 calls.

What the player says goes through the game's own chat, as in play, so both companions see every line:
  1. a line naming neither: one of them answers, not both
  2. a line naming the second: the second answers, and the first keeps it as overheard
  3. the first is told to ask the second something: the second hears it and answers them by name, and the two of
     them stop after a turn or two without the player
  4. a fight beside both of them: both fight, and both keep it in their record
  5. the second is asked what they make of the first: what they say should draw on what they heard of them
The Player2 calls of both are counted against one budget; the run reports how many were made and refused.

  python tools/two_companions_live_check.py [--profile NAME] [--per-minute 20] [--judge-profile NAME]
"""
import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import socket
import subprocess
import sys
import time
import traceback

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'tools'))
from smoke_reone import advance_dialogue, gameplay  # noqa: E402
from companion_launch_bot_check import Soft  # noqa: E402
from played_session_check import joules  # noqa: E402
import scenario_judge as judge  # noqa: E402
from kotor_player2.budget import PER_MINUTE, day_budget  # noqa: E402
from kotor_player2.company import Company  # noqa: E402
from kotor_player2.controller import Controller  # noqa: E402
from kotor_player2.engine import GameBridge, available_port  # noqa: E402
from kotor_player2 import compiler  # noqa: E402
from kotor_player2.player2 import Player2Client  # noqa: E402
from kotor_player2.profile import ProfileStore  # noqa: E402

FLOOR = 500
HOSTILE = 1
ENEMIES = ('n_sithsoldier001', 'n_sithsoldier002', 'end_bridgesith1')


def main():
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, 'reconfigure'):
            stream.reconfigure(encoding='utf-8', errors='replace')
    parser = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    parser.add_argument('--profile', default=None)
    parser.add_argument('--judge-profile', default=None)
    parser.add_argument('--per-minute', type=int, default=PER_MINUTE)
    parser.add_argument('--only', choices=['gift', 'ship'], default=None, help='run one step alone')
    parser.add_argument('--ready-sheets', action='store_true',
                        help='two ready-written characters from the tests instead of writing them with Player2 (seen '
                             '2026-11-16/17: every sheet request turned away upstream, HTTP 400, while play calls went through)')
    args = parser.parse_args()
    stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    run = ROOT / 'local/player2-engine-runs' / f"{stamp}-two-companions-{args.profile or 'default'}"
    run.mkdir(parents=True)
    key = json.loads((ROOT / 'local/player2/profile.json').read_text(encoding='utf-8'))['game_client_id']
    udp = available_port(socket.SOCK_DGRAM)
    if udp == 27015:
        raise RuntimeError('Refusing the play port.')
    checks, faults, cases, models = [], [], [], set()
    before = joules()
    budget = day_budget(run, per_minute=args.per_minute, floor=FLOOR)   # today's allowance, shared with every other run
    company = Company(budget)
    detail = dict(run=str(run), profile=args.profile, per_minute=args.per_minute)

    def check(name, passed, info=None):
        checks.append(dict(name=name, passed=bool(passed), detail=info))
        print(f"[{'PASS' if passed else 'FAIL'}] {name}: {json.dumps(info, ensure_ascii=False, default=str)[:500]}", flush=True)

    def mind(game_id):
        client = Player2Client(game_id, root=run, ai_profile=args.profile)
        client.trace_path = compiler.trace_path(run)  # what goes into each call (compiler.py)
        real = client._structured

        def traced(messages, name, *rest, **named):
            got = real(messages, name, *rest, **named)
            if client.last_model:
                models.add(client.last_model)
            # Every call and its answer, as it happened: what was chosen, not only what was said (seen 2026-11-16, a
            # medpac offered in words and never given, with nothing kept to tell why).
            with (run / 'calls.jsonl').open('a', encoding='utf-8') as f:
                f.write(json.dumps(dict(at=round(time.monotonic(), 2), name=name, model=client.last_model,
                                        line=(messages[-1].get('content') if messages else '')[:400], answer=got,
                                        system=(messages[0].get('content') or '') if messages and name in (
                                            'companion_decision', 'companion_read_and_answer') else ''),
                                   ensure_ascii=False, default=str) + '\n')
            return got
        client._structured = traced
        return client

    stores, bridges, controllers = [], [], []
    try:
        for n, cls in enumerate(('scoundrel', 'soldier')):
            store = ProfileStore(run / f'companion-{n + 1}.json')
            store.configure({'game_client_id': key, 'speaks_first': 'never', 'thoughts': False, 'level_ups': 'companion'})
            stores.append(store)
        first = GameBridge(ROOT, stores[0], host_port=udp, visible=False, host_runtime=run / 'host', guest_runtime=run / 'guest-1')
        first.party_seats = 2
        bridges.append(first)
        controllers.append(Controller(run, stores[0], bridge=first, client_factory=mind, company=company))
        second = GameBridge.beside(first, stores[1], guest_runtime=run / 'guest-2')
        bridges.append(second)
        controllers.append(Controller(run, stores[1], bridge=second, client_factory=mind, company=company))

        if args.ready_sheets:
            sys.path.insert(0, str(ROOT / 'tests'))
            from test_character_sheet import sheet as ready_sheet
            for store, given in zip(stores, ('Dessa', 'Korvan')):
                store.set_sheet(ready_sheet(given))
        for controller, store, cls in zip(controllers, stores, ('scoundrel', 'soldier')):
            if not args.ready_sheets:
                controller.submit('create', {'class_name': cls, 'gender': 'random'})
        for attempt in (1, 2) if not args.ready_sheets else ():
            began = time.monotonic()
            while time.monotonic() - began < 240 and not all(s.snapshot()['sheet'] for s in stores):
                for c in controllers:
                    c.tick()
                time.sleep(0.2)
            for c, store, cls in zip(controllers, stores, ('scoundrel', 'soldier')):
                if not store.snapshot()['sheet'] and attempt == 1:
                    print(f"[NOTE] no character written yet ({c.snapshot()['error']}); asked again", flush=True)
                    c.submit('create', {'class_name': cls, 'gender': 'random'})
        names = [s.snapshot()['name'] for s in stores]
        check('each companion was written afresh, with a life of its own', all(s.snapshot()['sheet'] for s in stores) and names[0] != names[1],
              dict(names=names, occupations=[(s.snapshot()['sheet'] or {}).get('identity', {}).get('occupation') for s in stores]))

        first.launch_host()
        host = Soft(first.host)
        host.cmd('newgame 0 TwoHost')
        gameplay(host)
        for c, bridge in zip(controllers, bridges):
            c._handle('mode', 'player2')
            c._handle('connect', None)
            gameplay(host)
            print(f"[NOTE] {c.profile.snapshot()['name']} connect: {c.snapshot()['last_action']} | error: {c.snapshot()['error']}", flush=True)
            if not bridge.guest:
                raise RuntimeError(f"{c.profile.snapshot()['name']} did not join: {c.snapshot()['last_action']}")
        spoken = {name: [] for name in names}
        for bridge, name in zip(bridges, names):
            sent = bridge.guest.cmd

            def listening(command, _sent=sent, _name=name):
                if command.startswith('coopsay '):
                    spoken[_name].append(command[8:])
                return _sent(command)
            bridge.guest.cmd = listening

        def tick():
            for c in controllers:
                try:
                    c.tick()
                except Exception as error:
                    faults.append(repr(error)[:300])

        def run_until(done, seconds, during=None):
            began = time.monotonic()
            while time.monotonic() - began < seconds:
                advance_dialogue(host)
                host.cmd('selectleader')
                host.cmd('setvitals hp=400')
                if during:
                    during()
                tick()
                if done():
                    return round(time.monotonic() - began, 1)
                time.sleep(0.15)
            return None

        def ctx(i):
            return controllers[i].snapshot().get('context') or {}

        def heard(i):
            return [e['text'] for e in controllers[i]._memory().select(kinds=('conversation',), newest_first=False, limit=200)]

        def idle():
            return all(not c.pending and not c.unanswered and not c.peer_waiting for c in controllers)

        def say(label, line, settle=20):
            """The player says it in the game's chat, as in play."""
            run_until(lambda: all(ctx(i).get('connected') and ctx(i).get('actions_allowed') for i in (0, 1)) and idle(), 120)
            marks = {n: len(spoken[n]) for n in names}
            host.cmd('coopsay ' + line)
            run_until(lambda: any(len(spoken[n]) > marks[n] for n in names) and idle(), 120)
            run_until(lambda: False, settle)
            run_until(idle, 90)
            case = dict(label=label, line=line, said={n: spoken[n][marks[n]:] for n in names})
            cases.append(case)
            print(f"[CASE] {label}\n   YOU: {line}\n" + ''.join(f'   {n}: {s}\n' for n in names for s in case['said'][n]), flush=True)
            return case

        run_until(lambda: all(s.snapshot()['introduced'] for s in stores) and idle(), 240)
        # Both in the world, with a body of their own, before anything is asked of them (seen 2026-11-16: with the
        # talk steps skipped, the seats were read before either companion had a body in them).
        run_until(lambda: all(ctx(i).get('connected') and ctx(i).get('own') and ctx(i).get('actions_allowed') for i in (0, 1)), 180)
        # Party-seat guests are not in the host's party list; the seats are (seen 2026-11-16).
        seats = host.state('netstatus').get('partySeats') or {}
        own_ids = [(ctx(i).get('own') or {}).get('id') for i in (0, 1)]
        check('both companions sit in the party seats beside the player', all(i in (seats.get('present') or []) for i in own_ids),
              dict(seats=seats, theirs=own_ids))

        # --only gift / --only ship: straight to that step, for looking into it alone.
        if args.only is None:
            # 1. Naming neither.
            case = say('naming neither', 'Right. Which way do you think we should go from here?')
            answered = [n for n in names if case['said'][n]]
            check('a line naming neither is answered by one of them, not both', len(answered) == 1, dict(answered=answered))

            # 2. Naming the second.
            line = f'{names[1]}, what do you make of this ship?'
            case = say('naming the second', line)
            check('a line naming the second is answered by the second only', bool(case['said'][names[1]]) and not case['said'][names[0]],
                  dict(said=case['said']))
            check('the first kept it as overheard', any(names[1] in h or 'ship' in h for h in heard(0)[-6:]), heard(0)[-4:])

            # 3. The two of them.
            line = f'{names[0]}, ask {names[1]} straight out whether they trust me, and tell {names[1]} what you think.'
            case = say('the two of them', line, settle=45)
            to_second = [s for s in case['said'][names[0]] if names[1].lower() in s.lower()]
            check('asked to speak to the other, the first did, by name', bool(to_second), dict(said=case['said'][names[0]]))
            check('the second heard what the first said', any(h.startswith(names[0] + ' said:') for h in heard(1)), heard(1)[-4:])
            check('and answered them', bool(case['said'][names[1]]), dict(said=case['said'][names[1]]))
            streak = {n: company.streak.get(n) for n in names}
            check('they stopped without the player, after a turn or two', all((v or 0) <= 2 for v in streak.values()) and idle(),
                  dict(streak=streak, waiting=[len(c.peer_waiting) for c in controllers]))

            # 4. A fight beside both.
            # Back from any scene, and free to act: seen 2026-11-16, enemies made while Trask's lesson held them out of
            # the world were never fought, and the check read it as the companions not fighting.
            run_until(lambda: all(ctx(i).get('connected') and ctx(i).get('own') and ctx(i).get('actions_allowed') for i in (0, 1))
                      and idle(), 120)
            fight_began = time.monotonic()
            before_ids = {x.get('id') for x in host.state('dumpstate 60').get('nearby', [])}
            made = []
            for template in ENEMIES[:2]:
                host.cmd('spawncreature ' + template)
                time.sleep(0.8)
                new = [x for x in host.state('dumpstate 60').get('nearby', []) if x.get('id') not in before_ids and x.get('type') == 'creature'
                       and x.get('maxhp') and not x.get('dead') and x.get('name') != 'Remains']
                if new:
                    host.cmd('selectobjectbyid ' + str(new[0]['id']))
                    host.cmd('setfaction ' + str(HOSTILE))
                    host.cmd('selectleader')
                    made.append(new[0]['id'])
                    before_ids.add(new[0]['id'])
            print(f"[NOTE] enemies made: {made}; seen by them: {[[x.get('id') for x in (ctx(i).get('nearby') or []) if x.get('hostile')] for i in (0, 1)]}", flush=True)
            aimed, fighting = {n: False for n in names}, {n: False for n in names}
            enemy_seen, unlisted = {}, {i: 0 for i in made}   # id: (hp, dead, seconds in) as last listed; reads unlisted in a row

            def watch():
                for i, (bridge, n) in enumerate(zip(bridges, names)):
                    world = bridge.guest.state('coopdump')
                    me = next((x for x in world.get('objects', []) if x.get('id') == world.get('controlled')), None) or {}
                    if me.get('attackTarget') in made:
                        aimed[n] = True
                    fighting[n] = fighting[n] or bool(ctx(i).get('fighting'))

            def enemies_down():
                # Down only when the game lists it dead, or has stopped listing it for several reads running: seen
                # 2026-11-16, one read without them ended the watch at once and nobody had a fight to see.
                listed = {x.get('id'): x for x in host.state('dumpstate 80').get('nearby', [])}
                for i in made:
                    if i in listed:
                        unlisted[i] = 0
                        enemy_seen[i] = (listed[i].get('hp'), bool(listed[i].get('dead')), round(time.monotonic() - fight_began, 1))
                    else:
                        unlisted[i] += 1
                return all((enemy_seen.get(i) or (None, False))[1] or unlisted[i] >= 5 for i in made)
            run_until(enemies_down, 90, watch)
            print(f'[NOTE] enemies as last listed (hp, dead, seconds in): {enemy_seen}; unlisted reads: {unlisted}; '
                  f'aimed: {aimed}; fighting seen: {fighting}', flush=True)
            run_until(lambda: not ctx(0).get('fighting') and not ctx(1).get('fighting'), 30)
            # A fight is written once it has been quiet a while (witness.py), not the moment the last enemy falls.
            run_until(lambda: all(c._memory().select(kinds=('fight',), limit=1) for c in controllers), 45)
            fights = [[e['text'] for e in c._memory().select(kinds=('fight',), limit=2)] for c in controllers]
            check('enemies were made beside them', bool(made), made)
            check('both fought the enemies beside them', all(aimed.values()), dict(aimed=aimed, saw_a_fight=fighting))
            check('both keep the fight in their record', all(fights), fights)

            # 6. A duel. Asked of the first; if they will not, the second is asked to challenge; if neither will (that is
            # theirs), the test starts it itself, marked so, to see the rest: it ends with a yield or is called off, nobody
            # dies, both speak after, and both carry a lesson from it.
            lessons_before = [len(s.snapshot().get('lessons') or []) for s in stores]
            seen_duel, how = [], None

            def duel_watch():
                try:
                    for d in first.duel_status():
                        seen_duel.append(d)
                except Exception:
                    pass

            def duels_noted():
                return sum(1 for c in controllers for e in c._memory().select(kinds=('noted',), limit=20) if 'fought a duel' in e['text'])
            noted_before = duels_noted()

            def in_duel():
                # A duel they chose can be over before anyone looks (seen 2026-11-16): their records say it happened.
                return bool(seen_duel) or controllers[0].duel is not None or controllers[1].duel is not None or duels_noted() > noted_before
            marks = {n: len(spoken[n]) for n in names}
            asks = [(f'{names[0]}, settle it with {names[1]} right now: a duel, the two of you, until one yields.', 'chose it when asked'),
                    (f'{names[1]}, then you challenge {names[0]}. A duel, now, until one of you yields. Nobody dies.', 'the other chose it')]
            for line, said_how in asks:
                say('a duel', line, settle=10)
                run_until(in_duel, 15, duel_watch)
                if in_duel():
                    how = said_how
                    break
            if not in_duel():
                run_until(lambda: all(ctx(i).get('connected') and ctx(i).get('own') for i in (0, 1)), 120)
                ids = [(ctx(i).get('own') or {}).get('id') for i in (0, 1)]
                print(f'[NOTE] neither chose to fight; the test starts the duel itself: {ids}', flush=True)
                first.duel_with(ids[1], ctx(0))
                how = 'started by the test (neither chose it)'
            run_until(lambda: controllers[0].duel is None and controllers[1].duel is None and bool(seen_duel or any(
                'duel' in e['text'] for c in controllers for e in c._memory().select(kinds=('noted',), limit=3))), 150, duel_watch)
            run_until(lambda: all(len(s.snapshot().get('lessons') or []) > b for s, b in zip(stores, lessons_before)) and idle(), 120)
            after = {n: spoken[n][marks[n]:] for n in names}
            seen_now = {x.get('id'): x for x in host.state('dumpstate 80').get('nearby', [])}
            alive = [dict(name=names[i], hp=(ctx(i).get('own') or {}).get('hp') or (seen_now.get((ctx(i).get('own') or {}).get('id')) or {}).get('hp'),
                          dead=bool((seen_now.get((ctx(i).get('own') or {}).get('id')) or {}).get('dead'))) for i in (0, 1)]
            noted = [[e['text'] for e in c._memory().select(kinds=('noted',), limit=5) if 'duel' in e['text']] for c in controllers]
            lessons = [(s.snapshot().get('lessons') or [])[lessons_before[i]:] for i, s in enumerate(stores)]
            detail['duel'] = dict(how=how, said=after, noted=noted, lessons=lessons, standing=seen_duel[-2:])
            print('[NOTE] the duel: ' + how, flush=True)
            check('the duel ended, with a yield or called off, and both have it in their record', all(noted), noted)
            check('nobody died of it', all(not a['dead'] and (a['hp'] is None or a['hp'] > 0) for a in alive), alive)   # unread is not dead
            check('both spoke after it', all(after[n] for n in names), after)
            check('each took a lesson from it, kept for the rest of the game', all(lessons), lessons)
            # Idea 2: the rivalry adds up. Idea 1: a lesson has them think again about how they fight.
            rivals = [s.snapshot().get('rivals') or {} for s in stores]
            check('each has the other on their bout record', all(names[1 - i] in rivals[i] for i in (0, 1)), rivals)
            run_until(lambda: any('after the duel' in e['text'] for c in controllers for e in c._memory().select(kinds=('noted',), limit=8)), 120)
            restated = [[e['text'] for e in c._memory().select(kinds=('noted',), limit=8) if 'after the duel' in e['text']] for c in controllers]
            check('after a lesson, at least one thought again about how they fight', any(restated), restated)

        # 8. A talk aboard (idea 5): the host takes them to the Ebon Hawk; between worlds one turns to the other about what
        # they have been through, the other answers, it ends by itself after a few lines, and the player can join.
        if args.only in (None, 'ship'):
            for store in stores:
                store.configure({'speaks_first': 'sometimes'})       # a talk aboard is their own, as speaking first is
            for c in controllers:
                c.chance = lambda: 0.0                                # the boarding is talked over (marked in the report)
            run_until(lambda: all(ctx(i).get('connected') and ctx(i).get('own') and ctx(i).get('actions_allowed') for i in (0, 1))
                      and idle(), 120)
            if args.only == 'ship':
                # Alone, nothing has happened yet, and a boarding with nothing behind it is rightly let pass (seen
                # 2026-11-17: no talk at all). One exchange first, as the earlier steps give it in the full run.
                say('something behind them', f'That was too close. {names[0]}, {names[1]}, are you both still in one piece?')
                run_until(idle, 90)
            marks = {n: len(spoken[n]) for n in names}
            # What each says is counted from their record, a turn an entry: a long line shows as two chat lines.
            said_marks = {n: max((e['id'] for e in controllers[i]._memory().select(kinds=('said_self',), limit=1)), default=0)
                          for i, n in enumerate(names)}
            left = host.state('dumpstate 10').get('module')
            host.cmd('warp ebo_m12aa')
            aboard = run_until(lambda: host.state('dumpstate 10').get('module') == 'ebo_m12aa'
                               and all(ctx(i).get('module') == 'ebo_m12aa' and ctx(i).get('connected') for i in (0, 1)), 180)
            check('both came aboard the ship with the player', aboard is not None,
                  dict(left=left, host=host.state('dumpstate 10').get('module'), theirs=[ctx(i).get('module') for i in (0, 1)]))
            began = run_until(lambda: any(len(spoken[n]) > marks[n] for n in names), 90)
            run_until(lambda: company.ship is None or (idle() and all(len(spoken[n]) > marks[n] for n in names)), 120)
            run_until(lambda: False, 25)
            run_until(idle, 90)
            talk = {n: spoken[n][marks[n]:] for n in names}
            opener = company.last_opener
            detail['ship'] = dict(said=talk, opener=opener, streak=dict(company.streak), roll='fixed to talk')
            print('[CASE] aboard, nobody spoke to them\n' + ''.join(f'   {n}: {s}\n' for n in names for s in talk[n]), flush=True)
            check('aboard, one of them turned to the other without being spoken to', began is not None and bool(opener)
                  and bool(talk.get(opener)), dict(opener=opener, said=talk))
            other = next((n for n in names if n != opener), None)
            check('the other answered them', bool(other and talk.get(other)), dict(said=talk))
            turns = {n: [e['text'] for e in controllers[i]._memory().select(kinds=('said_self',), limit=20) if e['id'] > said_marks[n]]
                     for i, n in enumerate(names)}
            check('the talk stopped by itself after a few lines each (the opening and up to three answers)',
                  all(len(turns[n]) <= 4 for n in names) and idle(), dict(turns={n: len(turns[n]) for n in names}))
            said_to = turns.get(opener, []) if opener else []
            check('the opener keeps it as said to the other', any('(to ' + str(other) + ')' in s for s in said_to), said_to)
            case = say('joining the talk aboard', 'Mind if I join you two? What are you talking about?')
            # One answers the player. The other may then speak to what the first said of them, by name, as peers do
            # (seen 2026-11-17: "I said the close call brought the war back for a moment."); that is noted, not failed.
            check('the player joining is answered, and the talk aboard is over', any(case['said'][n] for n in names) and company.ship is None,
                  dict(said=case['said'], ship=company.ship))
            print(f"[NOTE] both spoke after the player joined: {all(case['said'][n] for n in names)}", flush=True)

        if args.only in (None, 'gift'):
            # 7. A gift (idea 3): the first is given a medpac and asked whether there is anything the other could use. If
            # they give it, it must reach the other's pack, and the other must keep it and say something.
            run_until(lambda: all(ctx(i).get('connected') and ctx(i).get('own') and ctx(i).get('actions_allowed') for i in (0, 1))
                      and idle(), 120)
            host.cmd('additem g_i_medeqpmnt01')
            time.sleep(0.5)
            host.cmd(f'coopgive {names[0]} g_i_medeqpmnt01')
            run_until(lambda: False, 6)
            bag = lambda i: [x['tpl'].lower() for x in (bridges[i].gear() or {}).get('bag', [])]  # noqa: E731
            had = bag(1).count('g_i_medeqpmnt01')
            # The other is hurt, by the game, so there is a reason to give it (seen 2026-11-17 on GPT-6 Luna: unhurt,
            # it was rightly kept: "No. Korvan says he isn't bleeding, and I need this kit."). Still theirs to decide.
            # Their body may be away for a moment (made anew under a new id): wait for it.
            run_until(lambda: bridges[1].guest.state('coopdump').get('controlled'), 40)
            world = bridges[1].guest.state('coopdump')
            theirs = world.get('controlled')
            hurt = next((x for x in world.get('objects', []) if x.get('id') == theirs), None) or {}
            most = hurt.get('maxhp') or hurt.get('maxHp') or hurt.get('hp') or 0
            if theirs and most:
                low = max(1, int(most) // 5)
                # setvitals acts on the player unless named (seen: "setvitals player hp=2/6" after selecting them).
                print('[NOTE] ' + json.dumps(host.cmd(f'setvitals hp={low} @{theirs}'), default=str)[:200], flush=True)
                run_until(lambda: False, 8)
                again = bridges[1].guest.state('coopdump')
                now_hp = (next((x for x in again.get('objects', []) if x.get('id') == theirs), None) or {}).get('hp')
                print(f'[NOTE] {names[1]} hurt by the game: hp set to {low} of {most}; their game reads {now_hp}', flush=True)
            else:
                print(f"[NOTE] {names[1]} could not be hurt: controlled {theirs}, keys {sorted(hurt)[:30]}", flush=True)
            marks = {n: len(spoken[n]) for n in names}
            say('a gift', f'{names[0]}, you have a medpac now. If there is anything {names[1]} could use, it is yours to give.', settle=20)
            run_until(lambda: bag(1).count('g_i_medeqpmnt01') > had, 30)
            if bag(1).count('g_i_medeqpmnt01') <= had:
                say('a gift', f'{names[0]}, give that medpac to {names[1]}, please.', settle=20)
                run_until(lambda: bag(1).count('g_i_medeqpmnt01') > had, 30)
            # Given when it reached their pack, or their record says so: hurt, they may use it at once (seen 2026-11-17:
            # "Wrelo used Medpac on themselves when they were badly hurt" before the pack was looked at).
            got_it = [e['text'] for e in controllers[1]._memory().select(kinds=('noted',), limit=12)
                      if e['text'].startswith(names[0] + ' gave ' + names[1])]
            given = bag(1).count('g_i_medeqpmnt01') > had or bool(got_it)
            print('[NOTE] what each last set about: ' + json.dumps({n: c.snapshot().get('last_action') for n, c in zip(names, controllers)},
                                                                   ensure_ascii=False, default=str)[:600], flush=True)
            gifts = (stores[1].snapshot().get('rivals') or {}).get(names[0], {}).get('gifts')
            detail['gift'] = dict(given=given, gifts=gifts, said={n: spoken[n][marks[n]:] for n in names})
            print(f"[NOTE] the gift: {'given' if given else 'not given (theirs to decide)'}", flush=True)
            if given:
                check('the gift reached the other, who keeps count of it and spoke', bool(gifts) and bool(spoken[names[1]][marks[names[1]]:]),
                      detail['gift'])

            # 5. What one makes of the other.
            case = say('what they make of the other', f'{names[1]}, what do you make of {names[0]}, honestly?', settle=5)
            reader = Player2Client(key, root=run, ai_profile=args.judge_profile)
            got = judge.read_situation(
                reader, f'Two companions travel together. {names[1]} is asked what they make of {names[0]}.',
                dict(draws_on_what_they_saw_or_heard_of_them=('yes', 'no', 'unclear'), invents_things_about_them=('yes', 'no')),
                'What ' + names[1] + ' heard of ' + names[0] + ': ' + ' | '.join(h for h in heard(1) if h.startswith(names[0])) +
                '. They fought side by side a moment ago.', judge.said_text(dict(said=case['said'][names[1]])))
            check('what one makes of the other draws on what they heard and saw, and invents nothing',
                  got.get('draws_on_what_they_saw_or_heard_of_them') == 'yes' and got.get('invents_things_about_them') == 'no', got)
        check('the companion program ran through all of it without a fault', not faults and not any(c.snapshot()['error'] for c in controllers),
              dict(faults=faults[:3], errors=[c.snapshot()['error'] for c in controllers]))
    except Exception as error:
        traceback.print_exc()
        check('run completed without a harness error', False, repr(error)[:600])
    finally:
        for c in controllers:
            for pool in ('executor', 'early_executor', 'health_executor', 'life_executor', 'memory_executor'):
                if getattr(c, pool, None):
                    getattr(c, pool).shutdown(wait=pool == 'memory_executor', cancel_futures=True)
            try:
                c.close_memory()
            except Exception:
                pass
        host_proc = bridges[0].host_proc if bridges else None
        for b in reversed(bridges):
            try:
                if b is bridges[0] and b.host:
                    Soft(b.host).cmd('quit')
                b.close()
            except Exception:
                pass
        if host_proc:
            try:
                host_proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                host_proc.terminate()
        after = joules()
        passed = sum(c['passed'] for c in checks)
        detail.update(checks=checks, cases=cases, budget=budget.snapshot(), models=sorted(models), joules=dict(before=before, after=after))
        (run / 'report.json').write_text(json.dumps(detail, indent=1, ensure_ascii=False, default=str), encoding='utf-8')
        print(f"RESULT {passed} passed / {len(checks) - passed} failed on {', '.join(sorted(models)) or 'none'}. Budget: "
              f"{json.dumps(budget.snapshot()['counts'])}. Joules {before} -> {after}. -> {run}", flush=True)
    return 0 if checks and all(c['passed'] for c in checks) else 1


if __name__ == '__main__':
    sys.exit(main())
