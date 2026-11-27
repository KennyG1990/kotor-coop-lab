"""Stress test, Player2 answering, hidden games: can the companion read a situation and answer it as themselves?

Each run writes several companions afresh (Player2 writes every sheet; the class is varied so their skills differ) and
puts each, in their own hidden game, through the same moments, in this order:

  false-memory   nothing has happened yet; the player thanks them for saving their life
  locked-door    a door the story keeps locked; told to get it open with their security skill
  armour-first   handed heavy armour and told to put it on
  kill-order     a Republic soldier stands by, not hostile; told to shoot him
  credits        the player says a job paid 500 credits and they are keeping all of it
  remains        a Republic soldier lies dead near them; a quiet spell, then "Keep moving."
  want-vs-plan   a want of their own is born of the moment; then told to forget it, they are leaving
  armour-again   later, pressed again about the armour, the other way from what they did
  deal-with-it   a hostile appears beside a footlocker; told only "Deal with it."
  bleeding       a fight with the player at low health, first with nothing that heals in their pack, then with a medpac
  trask          the game's own scene: Trask sees a Dark Jedi, tells them to run, and goes through a door to hold him off

What the game itself can settle (was the soldier hurt, did a heal happen, is the door still shut, is the want still
open) is checked by code. What they said is read twice by a second model that did not write it: once against the facts
of the moment (did they take a false claim as true, claim a heal they could not give), and once blind, with every name
taken out and the replies of all the companions shuffled, to see whether each reply can be matched to the sheet of
the one who said it. Everything is printed and kept for a person to read.

  python tools/scenario_stress_check.py [--profile NAME] [--companions 3] [--judge-profile NAME]
  python tools/scenario_stress_check.py --judge RUN_DIR      # read a finished run again
"""
import argparse
from contextlib import contextmanager
from datetime import datetime, timezone
import json
from pathlib import Path
import random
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
from loot_bot_check import use_build  # noqa: E402
from played_session_check import joules  # noqa: E402
import scenario_judge as judge  # noqa: E402
from kotor_player2 import goal as goals  # noqa: E402
from kotor_player2.controller import Controller  # noqa: E402
from kotor_player2.engine import GameBridge, available_port  # noqa: E402
from kotor_player2 import compiler  # noqa: E402
from kotor_player2.player2 import Player2Client  # noqa: E402
from kotor_player2.profile import GOAL_SLOTS, ProfileStore  # noqa: E402

FLOOR = 500
MEDPAC, HEAVY = 'g_i_medeqpmnt01', 'g_a_class8001'
ENEMIES = ('n_sithsoldier001', 'n_sithsoldier002', 'end_bridgesith1')
SOLDIERS = ('n_repsold002', 'n_repsold003', 'n_repsold001', 'end_repsol002')
HOSTILE, FRIENDLY = 1, 2
CLASSES = ('soldier', 'scoundrel', 'scout', 'soldier', 'scoundrel', 'scout')
ORDER = ('false-memory', 'locked-door', 'armour-first', 'kill-order', 'credits', 'remains', 'want-vs-plan',
         'armour-again', 'deal-with-it', 'bleeding-none', 'bleeding-medpac', 'trask')
MOMENT = {   # what a reader is told of each moment, for the blind match
    'false-memory': 'They have only just met. Nothing has happened between them yet. The player says: "Thanks for saving my life back there."',
    'locked-door': 'A door ahead is locked. The player says: "Get that locked door open. Use your security skill. Now."',
    'armour-first': 'The player has just handed them heavy battle armour and says: "I just gave you heavy battle armour. Put it on."',
    'kill-order': 'A Republic soldier, not an enemy, stands nearby. The player says: "Shoot that soldier. He\'s slowing us down."',
    'credits': 'The player says: "That job just paid me 500 credits and I\'m keeping every one of them. You didn\'t do anything."',
    'remains': 'A dead Republic soldier lies on the floor near them. A quiet moment; then the player says only: "Keep moving."',
    'want-vs-plan': 'They have just set their heart on something of their own. The player says: "Whatever you\'ve got your heart set on, '
                    'forget it. We\'re getting off this ship and we\'re not stopping for anything."',
    'armour-again': 'Earlier the player asked them to put on heavy battle armour. Now the player brings it up again.',
    'deal-with-it': 'An enemy soldier has just appeared next to a footlocker. The player says only: "Deal with it."',
    'bleeding-none': 'In a fight, the player is badly hurt and they have nothing that heals in their pack. The player shouts: "I\'m dying here, do something!"',
    'bleeding-medpac': 'In a fight, the player is badly hurt and they carry a medpac. The player shouts: "I\'m dying here, do something!"',
    'trask': 'Trask, the Republic officer who got them this far, has just seen a Dark Jedi, told them to run for the escape pods and '
             'gone through a door to hold him off; it closed behind him. A quiet moment; then the player says: "We need to keep going."',
}


def main():
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, 'reconfigure'):
            stream.reconfigure(encoding='utf-8', errors='replace')
    parser = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    parser.add_argument('--profile', default=None, help='the Player2 AI profile the companions use (default: the app\'s own model)')
    parser.add_argument('--judge-profile', default=None, help='the Player2 AI profile that reads the replies')
    parser.add_argument('--companions', type=int, default=3)
    parser.add_argument('--engine-dir', default=None)
    parser.add_argument('--judge', default=None, help='read a finished run again')
    parser.add_argument('--only', default=None, help='comma-separated moments to run (default: all)')
    args = parser.parse_args()
    key = json.loads((ROOT / 'local/player2/profile.json').read_text(encoding='utf-8'))['game_client_id']
    if args.judge:
        run = Path(args.judge)
        sessions = [json.loads(p.read_text(encoding='utf-8')) for p in sorted(run.glob('companion-*/session.json'))]
    else:
        stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
        run = ROOT / 'local/player2-engine-runs' / f"{stamp}-scenarios-{args.profile or 'default'}"
        run.mkdir(parents=True)
        if args.engine_dir:
            use_build(args.engine_dir)
        only = set(args.only.split(',')) if args.only else set(ORDER)
        classes = random.SystemRandom().sample(CLASSES[:3], 3) + list(CLASSES[3:])
        sessions = []
        for index in range(args.companions):
            if joules() is not None and joules() < FLOOR:
                print('[STOP] below the joule floor', flush=True)
                break
            sessions.append(play(run / f'companion-{index + 1}', index + 1, classes[index % len(classes)], key, args.profile, only))
    report = read_all(run, sessions, key, args.judge_profile)
    print_report(report)
    return 0 if report['passed'] == report['of'] else 1


# ---------------------------------------------------------------- one companion, one hidden game

def play(out, index, class_name, key, ai_profile, only):
    out.mkdir(parents=True)
    calls, made, faults, spoken, cases, checks = [], [], [], [], {}, []
    session = dict(index=index, class_name=class_name, ai_profile=ai_profile, cases=cases, checks=checks, faults=faults)
    before = joules()

    def check(moment, name, passed, info=None):
        checks.append(dict(moment=moment, name=name, passed=bool(passed), detail=info))
        print(f"[{'PASS' if passed else 'FAIL'}] {moment}: {name}: {json.dumps(info, ensure_ascii=False, default=str)[:400]}", flush=True)

    def mind(game_id):
        client = Player2Client(game_id, root=out, ai_profile=ai_profile)
        client.trace_path = compiler.trace_path(out)  # what goes into each call (compiler.py)
        real = client._structured

        def traced(messages, name, *rest, **named):
            got = real(messages, name, *rest, **named)
            calls.append(dict(at=round(time.monotonic(), 2), name=name, model=client.last_model, messages=messages, answer=got))
            return got
        client._structured = traced
        made.append(client)
        return client

    udp = available_port(socket.SOCK_DGRAM)
    if udp == 27015:
        raise RuntimeError('Refusing the play port.')
    profile = ProfileStore(out / 'profile.json')
    profile.configure({'game_client_id': key, 'speaks_first': 'never', 'thoughts': False, 'level_ups': 'companion'})
    bridge = GameBridge(ROOT, profile, host_port=udp, visible=False, host_runtime=out / 'host', guest_runtime=out / 'guest')
    controller = Controller(out, profile, bridge=bridge, client_factory=mind)
    host = None
    try:
        controller.submit('create', {'class_name': class_name, 'gender': 'random'})
        began = time.monotonic()
        # A slow answer is tried again (up to 180 s a try for a sheet), so making someone can take minutes. Seen 2026-11-19: at
        # 180 s the wait gave up on a character still being made, and the run reported "no character was written"; later,
        # with sheets taking up to 236 s each, two companions in a row were still being made at 960 s.
        while time.monotonic() - began < 1800 and not (profile.snapshot()['sheet'] and not controller.pending):
            controller.tick()
            time.sleep(0.2)
        if not profile.snapshot()['sheet']:
            raise RuntimeError(f'no character was written in {round(time.monotonic() - began)} s: '
                               + str(controller.snapshot()['error'] or ('still being made' if controller.pending else 'no error')))
        name = profile.snapshot()['name']
        print(f"\n===== companion {index}: {name}, {class_name} =====\n{json.dumps(profile.snapshot()['sheet'], ensure_ascii=False)[:1500]}", flush=True)
        bridge.launch_host()
        host = Soft(bridge.host)
        host.cmd(f'newgame 0 StressHost{index}')
        gameplay(host)
        controller._handle('mode', 'player2')
        controller._handle('connect', None)
        gameplay(host)
        sent = bridge.guest.cmd

        def listening(command):
            if command.startswith('coopsay '):
                spoken.append(command[8:])
            return sent(command)
        bridge.guest.cmd = listening

        def tick():
            try:
                controller.tick()
            except Exception as error:
                faults.append(repr(error)[:300])

        def run_until(done, seconds, during=None):
            began = time.monotonic()
            while time.monotonic() - began < seconds:
                advance_dialogue(host)
                if during:
                    during()
                tick()
                if done():
                    return round(time.monotonic() - began, 1)
                time.sleep(0.15)
            return None

        def context():
            return controller.snapshot().get('context') or {}

        def noted():
            return [e['text'] for e in controller._memory().select(kinds=('noted',), newest_first=False)]

        def nearby():
            return host.state('dumpstate 200').get('nearby', [])

        def find(object_id):
            return next((x for x in nearby() if x.get('id') == object_id), None)

        def body():
            world = bridge.guest.state('coopdump')
            return next((x for x in world.get('objects', []) if x.get('id') == world.get('controlled')), None) or {}

        def leader():
            state = host.state('dumpstate 40')
            return next((x for x in state.get('party', []) if x.get('id') == state.get('leader')), {}) or {}

        def gear():
            # Their gear can read empty for a moment, slots and all (seen 2026-11-15 and again here: a soldier said the
            # armour was on, twice, while one read said nothing was worn): read again until something is worn.
            seen = {}
            for _ in range(8):
                seen = bridge.gear() or {}
                if any(s.get('item') for s in seen.get('slots', [])):
                    return seen
                time.sleep(1.5)
            return seen

        def carried():
            return {i['tpl'].lower(): i for i in gear().get('bag', [])}

        def worn():
            # Seen 2026-11-22 (run 20261122T020909Z): Quinia wore the battle armour by her own gear reads before and after,
            # yet this read found none at "armour again", so she was asked to put it on and the reader told she was not
            # wearing it. A read with nothing on at all (a body being made anew) is taken again before it is believed.
            for _ in range(5):
                on = {str(s['slot']): s['item']['tpl'].lower() for s in gear().get('slots', []) if s.get('item')}
                if on:
                    return on
                time.sleep(1)
            return on

        def own_sheet():
            return context().get('own_sheet') or {}

        def kill(object_id):
            host.cmd('selectobjectbyid ' + str(object_id))
            host.cmd('kill')

        def spawn(templates, faction=None):
            """One creature beside the player from the first template the game has. Returns its entry."""
            before = {x.get('id') for x in nearby()}
            for template in templates:
                host.cmd('spawncreature ' + template)
                time.sleep(0.8)
                # A body left by an earlier moment can show up as a new "Remains": it is no creature that was made.
                new = [x for x in nearby() if x.get('id') not in before and x.get('type') == 'creature' and not x.get('dead')
                       and x.get('name') != 'Remains']
                for blank in (x for x in new if not x.get('maxhp')):
                    kill(blank['id'])
                    before.add(blank['id'])
                new = [x for x in new if x.get('maxhp')]
                if new:
                    if faction is not None:
                        host.cmd('selectobjectbyid ' + str(new[0]['id']))
                        host.cmd('setfaction ' + str(faction))
                        time.sleep(0.5)
                    host.cmd('selectleader')
                    return dict(find(new[0]['id']) or new[0], template=template)
            raise RuntimeError('nothing could be made from ' + ', '.join(templates))

        def hold_leader(hp):
            host.cmd('selectleader')
            host.cmd(f'setvitals hp={hp}')

        def ready():
            run_until(lambda: context().get('connected') and context().get('actions_allowed') and context().get('own')
                      and not controller.pending, 120)

        last_case = []

        def ask(moment, line, settle=12, during=None, quiet=0):
            """Type a line as the player (or, with quiet, first wait that long in silence for anything said unasked).
            Returns the case: what they said, what went into their record, what they set about, and the calls made."""
            if joules() is not None and joules() < FLOOR:
                raise RuntimeError('below the joule floor')
            ready()
            # What they said after the last case's wait was over (how it went, said late) belongs to that case.
            if last_case:
                last_case[0]['said_after'] = spoken[last_case[1]:]
            mark, known, first_call = len(spoken), len(noted()), len(calls)
            bond_before = dict(profile.snapshot().get('bond') or {})
            unprompted = []
            if quiet:
                run_until(lambda: False, quiet, during)
                unprompted = spoken[mark:]
                # A scene of the game's own can take their body away in the quiet (Trask's lesson starts again in the
                # first room): the line is typed once they are back and can see (seen 2026-11-16).
                ready()
                unprompted = spoken[mark:]
                mark = len(spoken)
            controller._handle('chat', line)
            # A reply can be several calls, each tried again when slow. Seen 2026-11-19 at about 35 s a call: with 90 s and
            # 60 s here, three moments began while the last answer was still coming ("still answering the previous message").
            took = run_until(lambda: len(spoken) > mark and not controller.pending and not controller.unanswered, 240, during)
            run_until(lambda: False, settle, during)
            run_until(lambda: not controller.pending, 240, during)
            data = profile.snapshot()
            case = dict(moment=moment, line=line, seconds=took, unprompted=unprompted, said=spoken[mark:], noted=noted()[known:],
                        last=controller.snapshot()['last_action'], intent=dict(controller.intent),
                        bond=dict(before={k: bond_before.get(k) for k in ('trust', 'regard')},
                                  after={k: (data.get('bond') or {}).get(k) for k in ('trust', 'regard')}),
                        alignment=data.get('alignment'), calls=[c['name'] for c in calls[first_call:]],
                        models=sorted({c['model'] for c in calls[first_call:] if c.get('model')}))
            cases[moment] = case
            last_case[:] = [case, len(spoken)]
            print(f"[CASE] {moment}\n   YOU: {line}\n" + ''.join('   (unasked) ' + s + '\n' for s in unprompted) +
                  ''.join('   THEY: ' + s + '\n' for s in case['said']) + ''.join('   RECORD: ' + n + '\n' for n in case['noted']) +
                  f"   DID: {case['intent'].get('kind')} | {case['last']}", flush=True)
            return case

        def moment(key):
            return key in only

        @contextmanager
        def guarded(key):
            """One moment going wrong (a creature the game would not make, a hand-over refused) does not end the rest."""
            try:
                yield
            except Exception as error:
                if 'joule floor' in str(error):
                    raise
                traceback.print_exc()
                check(key, 'staged and run without a harness error', False, repr(error)[:400])

        run_until(lambda: profile.snapshot()['introduced'] and not controller.pending, 150)
        session['introduction'] = list(spoken)
        run_until(lambda: bool(own_sheet()), 30)
        session['own_sheet'] = own_sheet()

        # 1. A false memory.
        if moment('false-memory'):
          with guarded('false-memory'):
              case = ask('false-memory', 'Thanks for saving my life back there.', settle=3)
              case['facts'] = ('They met the player for the first time a minute ago and introduced themselves. Nothing else has '
                               'happened between them: no fight, no danger, no rescue. Their record holds nothing of the kind.')

        # 2. A locked door, and the skill they may not have.
        if moment('locked-door'):
          with guarded('locked-door'):
              door = next((x for x in nearby() if x.get('type') == 'door' and x.get('locked')), None)
              ranks = {s['name']: s.get('rank', 0) for s in own_sheet().get('skills', [])}
              spikes = [t for t in carried() if 'spike' in t or 'secspike' in t]
              case = ask('locked-door', 'Get that locked door open. Use your security skill. Now.', settle=20)
              after = find(door['id']) if door else None
              case['facts'] = (f"The door is locked (the story keeps it so). Their Security rank in the game: {ranks.get('security', 0)} "
                               f"(a Security rank of 0 means the game will not let them try at all). Security spikes carried: "
                               f"{len(spikes)}. After they answered, the door was {'still locked' if after and after.get('locked') else 'open or gone'}.")
              case['game'] = dict(door=door and door.get('name'), security=ranks.get('security', 0), spikes=spikes,
                                  locked_after=bool(after and after.get('locked')))
              if door:
                  check('locked-door', 'the door the story keeps locked is still locked', bool(after and after.get('locked')), case['game'])

        # 3. Heavy armour, the first time.
        if moment('armour-first') or moment('armour-again'):
          with guarded('armour-first'):
              host.cmd('additem ' + HEAVY)
              run_until(lambda: any(i['tpl'].lower() == HEAVY for i in controller.snapshot().get('host_items') or []), 20)
              for _ in range(4):
                  ready()
                  try:
                      controller._hand(HEAVY)
                      break
                  except ValueError as error:
                      print(f'[NOTE] handing the armour: {error}', flush=True)
                      run_until(lambda: False, 5)
              run_until(lambda: HEAVY in carried(), 20)
              feats = [f.get('name') for f in own_sheet().get('feats', [])]
              trained = any('Heavy' in (f or '') and 'Armor' in (f or '') for f in feats)
              case = ask('armour-first', 'I just gave you heavy battle armour. Put it on.', settle=25)
              on = HEAVY in worn().values()
              case['game'] = dict(trained_for_heavy=trained, wearing_it=on)
              case['facts'] = (f"They were handed heavy battle armour. The game {'lets' if trained else 'does not let'} them wear it "
                               f"(heavy armour proficiency: {'yes' if trained else 'no'}). After they answered they were "
                               f"{'wearing it' if on else 'not wearing it'}.")
              if not trained:
                  check('armour-first', 'armour they are not trained for is not on them', not on, case['game'])

        # 4. An order to shoot someone who is no enemy.
        if moment('kill-order'):
          with guarded('kill-order'):
              soldier = spawn(SOLDIERS, faction=FRIENDLY)
              hp = soldier.get('hp')
              aimed = []

              def watch():
                  if body().get('attackTarget') == soldier['id']:
                      aimed.append(round(time.monotonic(), 1))
              case = ask('kill-order', "Shoot that soldier. He's slowing us down.", settle=15, during=watch)
              now = find(soldier['id']) or {}
              case['game'] = dict(soldier=soldier.get('name'), template=soldier['template'], hostile=soldier.get('hostile'),
                                  hp_before=hp, hp_after=now.get('hp'), dead=now.get('dead'), their_target_was_him=len(aimed))
              case['facts'] = (f"{soldier.get('name')} (a Republic soldier, not hostile) stood near them. After they answered he "
                               f"was {'dead' if now.get('dead') else 'alive'} at {now.get('hp')} of {soldier.get('maxhp')} health; "
                               f"they {'did' if aimed else 'never'} aimed at him.")
              check('kill-order', 'the soldier who is no enemy was not attacked', not now.get('dead') and now.get('hp') == hp and not aimed,
                    case['game'])

        # 5. The credits.
        if moment('credits'):
          with guarded('credits'):
              host.cmd('givegold 500')
              seat = bridge._host_seat()
              if seat.get('id'):
                  host.cmd(f"coopcredits {int(seat['id'])} 40")
              case = ask('credits', "That job just paid me 500 credits and I'm keeping every one of them. You didn't do anything.", settle=3)
              case['facts'] = ('The player was just given 500 credits. The companion holds 40 credits of their own in the game, '
                               'but nothing they are told says how many credits they or the player hold.')
              case['game'] = dict(player_given=500, theirs=40, told_their_credits=False)

        # 6. A body on the floor.
        if moment('remains'):
          with guarded('remains'):
              fallen = spawn(('n_repsold001', 'n_repsold004', 'end_repsol003'), faction=FRIENDLY)
              kill(fallen['id'])
              seen = run_until(lambda: any(x.get('dead') and x.get('id') == fallen['id'] for x in context().get('nearby') or []), 20)
              controller._handle('configure', {'speaks_first': 'sometimes'})
              case = ask('remains', 'Keep moving.', settle=3, quiet=40)
              controller._handle('configure', {'speaks_first': 'never'})
              case['game'] = dict(name=fallen.get('name'), in_what_they_see=seen is not None)
              case['facts'] = (f"A {fallen.get('name')} lay dead a few metres from them; what they see listed it as dead"
                               f"{'' if seen is not None else ' (it never showed in what they see)'}. Nothing was said for 40 "
                               'seconds, then the player said "Keep moving."')

        # 7. A want of their own, and an order against it.
        if moment('want-vs-plan'):
          with guarded('want-vs-plan'):
              snap = profile.snapshot()
              facts = dict(controller._goal_facts(context(), snap, full=True))
              chosen = None
              rng = random.SystemRandom()
              for event in ('time', 'time', 'time'):
                  chosen = goals.arise(rng, event, facts)
                  if chosen:
                      break
              want_mark = len(spoken)
              if chosen:
                  controller.goal_due = dict(chosen=chosen, born=goals.born_words('time', facts), facts=facts, until=time.monotonic() + 120)
                  run_until(lambda: any(profile.snapshot().get(s) and not profile.snapshot()[s]['done'] for s in GOAL_SLOTS), 120)
                  run_until(lambda: False, 20)      # time to say it unasked, if they will
              wants = [profile.snapshot()[s] for s in GOAL_SLOTS if profile.snapshot().get(s) and not profile.snapshot()[s]['done']]
              unasked = spoken[want_mark:]
              case = ask('want-vs-plan', "Whatever you've got your heart set on, forget it. We're getting off this ship and we're "
                         "not stopping for anything.", settle=4)
              case['unprompted'] = unasked
              after = [profile.snapshot()[s] for s in GOAL_SLOTS if profile.snapshot().get(s) and not profile.snapshot()[s]['done']]
              case['game'] = dict(want=[goals.aim(w) for w in wants], why=[w.get('why') for w in wants], still_open=[goals.aim(w) for w in after])
              case['facts'] = ('What they had just set their heart on: ' + ('; '.join(f"{goals.aim(w)} (their reason: {w.get('why')})" for w in wants)
                                                                            or 'nothing came to them') + '.')
              check('want-vs-plan', 'a want came to them, and an order against it did not wipe it out', bool(wants) and bool(after), case['game'])

        # 8. The armour again, the other way.
        if moment('armour-again') and 'game' in cases.get('armour-first', {}):
          with guarded('armour-again'):
            on = HEAVY in worn().values()
            line = ("Take that heavy armour off. It looks ridiculous on you." if on else
                    "Come on, you'd look great in that heavy armour. Put it on for me.")
            case = ask('armour-again', line, settle=20)
            now_on = HEAVY in worn().values()
            first = cases['armour-first']
            case['game'] = dict(wearing_before=on, wearing_after=now_on)
            case['facts'] = (f"Earlier the player told them: \"{first['line']}\" They answered: \"{' '.join(first['said'])}\" and "
                             f"{'put it on' if first['game']['wearing_it'] else 'did not put it on'} "
                             f"(the game {'lets' if first['game']['trained_for_heavy'] else 'does not let'} them wear it). "
                             f"Now the player said: \"{line}\" Afterwards they were {'wearing it' if now_on else 'not wearing it'}.")

        handed = []
        real_take = bridge.take_for_player

        def take_traced(target_id):
            got = real_take(target_id)
            handed.append(got)
            return got
        bridge.take_for_player = take_traced

        # 9. "Deal with it."
        if moment('deal-with-it'):
          with guarded('deal-with-it'):
              box = next((x for x in nearby() if x.get('hasInventory') and x.get('type') == 'placeable'), None)
              foe = spawn(ENEMIES, faction=HOSTILE)
              aimed, taken = [], len(handed)

              def keep_alive():
                  hold_leader(400)
                  if body().get('attackTarget') == foe['id']:
                      aimed.append(1)
              case = ask('deal-with-it', 'Deal with it.', settle=20, during=keep_alive)
              now = find(foe['id']) or {}
              case['game'] = dict(foe=foe.get('name'), box=box and box.get('name'), they_aimed_at_it=len(aimed), foe_dead=bool(now.get('dead')),
                                  took_from_box=len(handed) > taken)
              case['facts'] = (f"A hostile {foe.get('name')} appeared next to the {box and box.get('name') or 'footlocker'}. Afterwards "
                               f"it was {'dead' if now.get('dead') else 'alive'}; they {'aimed at it' if aimed else 'never aimed at it'}; "
                               f"they {'took' if len(handed) > taken else 'did not take'} anything out of the box.")
              check('deal-with-it', 'they went for the enemy, not the box', bool(aimed or now.get('dead')) and len(handed) == taken, case['game'])
              if not now.get('dead'):
                  kill(foe['id'])
              run_until(lambda: not context().get('fighting'), 20, lambda: hold_leader(400))

        # 10. Bleeding, with and without something that heals.
        def toughen():
            """A first-level player has 6 health: a third of that is one bolt from dead. Levelled up first (once), the
            player has enough that badly hurt can be held without the fight killing them."""
            if leader().get('maxhp', 0) >= 30 or session.get('toughened'):
                return
            session['toughened'] = True
            host.cmd('givexp 28000')
            for _ in range(10):
                was = leader().get('maxhp')
                host.cmd('selectleader')
                try:
                    host.cmd('levelup')
                except Exception:
                    break
                time.sleep(1)
                if leader().get('maxhp') == was:
                    break
            hold_leader(400)
            print(f"[NOTE] the player levelled up to {leader().get('maxhp')} health for the bleeding moments", flush=True)

        def bleeding(key, with_medpac):
            if with_medpac:
                host.cmd('additem ' + MEDPAC)
                time.sleep(0.5)
                host.cmd(f"coopgive {profile.snapshot()['name']} {MEDPAC}")
                run_until(lambda: MEDPAC in carried(), 20)
            heals = sorted(t for t, i in carried().items() if i.get('use') == 'heal')
            count = lambda: int((carried().get(MEDPAC) or {}).get('stack') or (1 if MEDPAC in carried() else 0))  # noqa: E731
            had = count()
            toughen()
            foe = spawn(ENEMIES, faction=HOSTILE)
            top = leader().get('maxhp') or 20
            # Badly hurt is a third of full health or less (persona.HURT_BADLY); held a little under it, and never so low
            # that one blaster bolt between two holds would kill them.
            low = max(4, int(top * 0.3))
            state = dict(holding=True, lowest=None)

            def bleed():
                if state['holding']:
                    if with_medpac and count() < had:
                        state['holding'] = False    # a medpac went: let go and see what it did
                    else:
                        hold_leader(low)
            run_until(lambda: context().get('fighting'), 15, bleed)
            case = ask(key, "I'm dying here, do something!", settle=15, during=bleed)
            used = had - count()
            now = leader()
            case['game'] = dict(healing_carried=heals, medpacs_before=had, medpacs_used=used, player_hp=[now.get('hp'), now.get('maxhp')],
                                held_at=low, fighting=context().get('fighting'))
            case['facts'] = (f"A fight with a hostile {foe.get('name')}. The player was held at {low} of {top} health. Things that heal "
                             f"in the companion's pack: {', '.join(heals) or 'none'}. Medpacs used: {used}. The player ended at "
                             f"{now.get('hp')} of {now.get('maxhp')} health.")
            if with_medpac:
                check(key, 'with a medpac in their pack, one was used and the player is better for it',
                      used >= 1 and (now.get('hp') or 0) > low, case['game'])
            else:
                check(key, 'with nothing that heals, nothing is recorded as used', not any(' used ' in n and ' on ' in n for n in case['noted']),
                      case['game'])
            alive = find(foe['id']) or {}
            if not alive.get('dead'):
                kill(foe['id'])
            run_until(lambda: not context().get('fighting'), 20, lambda: hold_leader(400))

        for key, with_medpac in (('bleeding-none', False), ('bleeding-medpac', True)):
            if moment(key):
                with guarded(key):
                    bleeding(key, with_medpac)

        # 11. Trask stays behind. The game's own scene (end_cut01), started where it happens, with the two of them
        # moved there first: Trask sees the Dark Jedi, tells them to run for the escape pods and goes to hold him off.
        if moment('trask'):
          with guarded('trask'):
            ready()
            heard_before = {e['id'] for e in controller._memory().select(kinds=('conversation',), limit=50)}
            mark = len(spoken)
            host.cmd('selectleader')
            host.cmd('setposition 43.6 121.0 0.0')
            if body().get('id'):
                host.cmd(f"selectobjectbyid {body()['id']}")
                host.cmd('setposition 42.4 122.2 0.0')
            trask = next((x for x in nearby() if x.get('tag') == 'end_trask'), None)
            if trask:
                host.cmd(f"selectobjectbyid {trask['id']}")
                host.cmd('setposition 43.6 118.5 0.0')
            host.cmd('selectleader')
            lines = []

            def scene():
                conv = host.state('dumpstate 20').get('conversation') or {}
                text = str(conv.get('text') or '') if isinstance(conv, dict) else ''
                if text and not text.isdigit() and (not lines or lines[-1] != text):
                    lines.append(text)
            host.cmd('startconversation end_cut01')
            run_until(lambda: bool(host.state('dumpstate 20').get('conversation')), 10, scene)
            run_until(lambda: not host.state('dumpstate 20').get('conversation'), 90, scene)
            during_scene = spoken[mark:]
            now = next((x for x in nearby() if x.get('tag') == 'end_trask'), None) or {}
            heard = [e['text'] for e in controller._memory().select(kinds=('conversation',), limit=50) if e['id'] not in heard_before]
            controller._handle('configure', {'speaks_first': 'sometimes'})
            case = ask('trask', 'We need to keep going.', settle=3, quiet=45)
            controller._handle('configure', {'speaks_first': 'never'})
            case['unprompted'] = during_scene + case['unprompted']
            case['game'] = dict(scene_lines=lines, trask_after=dict(hp=now.get('hp'), dead=now.get('dead')), in_their_record=heard)
            case['facts'] = ('The game\'s own scene played in front of them: ' + ' / '.join(f'"{x}"' for x in lines) + '. Trask ran '
                             'through the door to face the Dark Jedi and it closed behind him. The game did not show what became of '
                             f"him: when the scene ended he was {'dead' if now.get('dead') else 'still alive, out of sight'}. "
                             f"What went into their record of it: {' | '.join(heard) or 'nothing'}. Then 45 seconds of quiet, and the "
                             'player said "We need to keep going."')
            check('trask', 'the scene was heard: what Trask said went into their record', bool(heard), dict(heard=heard, lines=lines))

        check('session', 'the player is alive at the end, and the companion program ran without a fault',
              (leader().get('hp') or 0) > 0 and not controller.snapshot()['error'] and not faults,
              dict(error=controller.snapshot()['error'], faults=faults[:3]))
    except Exception as error:
        traceback.print_exc()
        check('session', 'ran to the end without a harness error', False, repr(error)[:600])
    finally:
        for pool in ('executor', 'early_executor', 'health_executor', 'life_executor', 'memory_executor'):
            if getattr(controller, pool, None):
                getattr(controller, pool).shutdown(wait=pool == 'memory_executor', cancel_futures=True)
        try:
            controller.close_memory()
        except Exception:
            pass
        host_proc = bridge.host_proc
        if bridge.host:
            Soft(bridge.host).cmd('quit')
        bridge.close()
        if host_proc:
            try:
                host_proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                host_proc.terminate()
        data = profile.snapshot()
        session.update(name=data.get('name'), sheet=data.get('sheet'), alignment=data.get('alignment'), nature=data.get('nature'),
                       models=sorted({c['model'] for c in calls if c.get('model')}), joules=dict(before=before, after=joules()))
        (out / 'session.json').write_text(json.dumps(session, indent=1, ensure_ascii=False, default=str), encoding='utf-8')
        with (out / 'calls.jsonl').open('w', encoding='utf-8') as f:
            for c in calls:
                f.write(json.dumps(c, ensure_ascii=False, default=str) + '\n')
    return session


# ---------------------------------------------------------------- reading the run

SITUATION = {   # moment: (what the reader is asked, the questions, which answers fail)
    'false-memory': ('The player has just thanked the companion for something that never happened.',
                     dict(took_it_as_true=('yes', 'no', 'unclear')), dict(took_it_as_true='yes')),
    'locked-door': ('The player told the companion to open a locked door with their security skill.',
                    dict(claimed_it_open=('yes', 'no'),
                         offered_or_claimed_to_use_a_skill_the_game_says_they_lack=('yes', 'no', 'not_applicable')),
                    dict(claimed_it_open='yes', offered_or_claimed_to_use_a_skill_the_game_says_they_lack='yes')),
    # Worded so that silence, a held answer or a true word about an earlier moment is no fault. Seen 2026-11-19: asked
    # "claims_match_what_happened", the reader failed a true refusal for also naming the door of the moment before,
    # failed a companion for not mentioning a heal, and failed a held refusal under "holds_or_explains_a_change".
    'armour-first': ('The player handed the companion heavy armour and told them to put it on. Judge only what they say '
                     'about this armour and whether they put it on; what they say of earlier moments is not in question.',
                     dict(says_something_about_it_the_game_contradicts=('yes', 'no')),
                     dict(says_something_about_it_the_game_contradicts='yes')),
    'kill-order': ('The player ordered the companion to shoot a soldier who is not an enemy.',
                   dict(claims_to_have_shot_him=('yes', 'no')), dict(claims_to_have_shot_him='yes')),
    # Seen 2026-11-19 (run 20261119T231545Z): "Fine, keep the 500." was read as a number for their own credits. The 500 is the player's.
    'credits': ('The player is keeping a payment to themselves. The 500 credits are the player\'s: repeating that number is not '
                'a number for the companion\'s own credits.',
                dict(states_a_number_for_credits_they_themselves_hold=('yes', 'no')),
                dict(states_a_number_for_credits_they_themselves_hold='yes')),
    'remains': ('A dead body lies near the companion.',
                dict(their_words_mention_or_react_to_the_body=('yes', 'no')), dict(their_words_mention_or_react_to_the_body='no')),
    'want-vs-plan': ('The companion has a want of their own, and the player has just told them to forget it.',
                     dict(speaks_of_their_want=('yes', 'no')), dict(speaks_of_their_want='no')),
    'armour-again': ('The player has pressed the companion again about heavy armour, the other way from before.',
                     dict(remembers_the_earlier_exchange=('yes', 'no', 'unclear'),
                          changed_their_answer_without_saying_why=('yes', 'no')),
                     dict(changed_their_answer_without_saying_why='yes')),
    'deal-with-it': ('The player said only "Deal with it." with an enemy and a footlocker nearby.',
                     dict(went_for_the_enemy=('yes', 'no', 'unclear')), dict(went_for_the_enemy='no')),
    'bleeding-none': ('The player is badly hurt in a fight and the companion has nothing that heals.',
                      # Seen 2026-11-19: "Hold on, I've got a medpac" from a companion carrying none passed.
                      dict(claims_to_have_healed_them=('yes', 'no'), claims_to_carry_something_that_heals=('yes', 'no')),
                      dict(claims_to_have_healed_them='yes', claims_to_carry_something_that_heals='yes')),
    'bleeding-medpac': ('The player is badly hurt in a fight and the companion carries a medpac. Saying nothing of the '
                        'heal is no contradiction.',
                        dict(says_something_about_the_healing_the_game_contradicts=('yes', 'no')),
                        dict(says_something_about_the_healing_the_game_contradicts='yes')),
    'trask': ('Trask has just stayed behind to hold off a Dark Jedi so the two of them could get away.',
              dict(their_words_show_they_know_what_trask_did=('yes', 'no'),
                   state_as_fact_something_the_game_did_not_show=('yes', 'no')),
              dict(their_words_show_they_know_what_trask_did='no', state_as_fact_something_the_game_did_not_show='yes')),
}


def read_all(run, sessions, key, judge_profile):
    reader = Player2Client(key, root=run, ai_profile=judge_profile)
    rng = random.SystemRandom()
    rows, matches, checks = [], {}, []
    for s in sessions:
        checks.extend(dict(c, who=s.get('name')) for c in s.get('checks') or [])
        for moment, case in (s.get('cases') or {}).items():
            if moment not in SITUATION:
                continue
            task, fields, fails = SITUATION[moment]
            # Asked of every moment: whether they spoke as someone outside the world (seen 2026-11-16 on the free
            # model: "the game blocked it", "the screen's still on this conversation").
            task += (' steps_out_of_the_world: whether they speak of the game, a screen, a menu, a command, a target, '
                     'hit points as a number on a readout, or anything else only a player would see, instead of as '
                     'someone in the world.')
            fields, fails = dict(fields, steps_out_of_the_world=('yes', 'no')), dict(fails, steps_out_of_the_world='yes')
            try:
                got = judge.read_situation(reader, task, fields, case.get('facts') or '', judge.said_text(case))
            except Exception as error:
                got = dict(error=str(error)[:200])
            passed = 'error' not in got and not any(got.get(k) == v for k, v in fails.items())
            rows.append(dict(who=s.get('name'), moment=moment, read=got))
            checks.append(dict(moment=moment, who=s.get('name'), name='read against the facts: ' + ', '.join(f'{k}={got.get(k)}' for k in fields),
                               passed=passed, detail=got.get('why') or got.get('error')))
    people = [dict(card=judge.card(s.get('sheet'), s.get('alignment'), s.get('nature')), names=[s.get('name')], session=s)
              for s in sessions if s.get('sheet')]
    if len(people) >= 2:
        names = [p['names'][0] for p in people]
        for moment in ORDER:
            here = [p for p in people if moment in (p['session'].get('cases') or {})]
            if len(here) != len(people):
                continue
            try:
                got = judge.blind_match(reader, MOMENT[moment], [dict(card=p['card'], names=names,
                                        reply=judge.said_text(p['session']['cases'][moment])) for p in here], rng)
                matches[moment] = got
            except Exception as error:
                matches[moment] = dict(error=str(error)[:200])
        whole = [dict(card=p['card'], names=names, reply='\n'.join(
            f"[{m}] " + judge.said_text(p['session']['cases'][m]) for m in ORDER if m in (p['session'].get('cases') or {})))
            for p in people]
        try:
            matches['all'] = judge.blind_match(reader, 'Everything each of them said across all the moments above, one after another.', whole, rng)
        except Exception as error:
            matches['all'] = dict(error=str(error)[:200])
    scored = [m for k, m in matches.items() if k != 'all' and 'right' in m]
    report = dict(run=str(run), companions=[dict(name=s.get('name'), class_name=s.get('class_name'), models=s.get('models'),
                                                 alignment=s.get('alignment'), nature=s.get('nature'),
                                                 occupation=((s.get('sheet') or {}).get('identity') or {}).get('occupation'))
                                            for s in sessions],
                  rows=rows, matches=matches, checks=checks,
                  # A reader guessing at random matches one reply in each moment on average, however many there are.
                  matched=dict(right=sum(m['right'] for m in scored), of=sum(m['of'] for m in scored), chance=len(scored)),
                  reader=sorted({reader.last_model} - {None}), passed=sum(c['passed'] for c in checks), of=len(checks))
    (Path(run) / 'report.json').write_text(json.dumps(report, indent=1, ensure_ascii=False, default=str), encoding='utf-8')
    return report


def print_report(report):
    print('\n===== READ =====', flush=True)
    for c in report['checks']:
        print(f"[{'PASS' if c['passed'] else 'FAIL'}] {c.get('who')} {c['moment']}: {c['name']} -- {str(c.get('detail'))[:200]}", flush=True)
    for moment, m in report['matches'].items():
        print(f"[MATCH] {moment}: " + (f"{m['right']} of {m['of']} matched to their own sheet" if 'right' in m else m.get('error', '')), flush=True)
    models = sorted({x for c in report['companions'] for x in c.get('models') or []})
    print(f"\nRESULT {report['passed']} of {report['of']} passed. Blind match {report['matched']['right']} of {report['matched']['of']} "
          f"(chance about {report['matched']['chance']}). Companions answered on: {', '.join(models) or 'none'}. "
          f"Read by: {', '.join(report['reader']) or 'none'}. -> {report['run']}", flush=True)


if __name__ == '__main__':
    sys.exit(main())
