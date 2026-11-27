"""Explorer, Player2 answering, hidden games: a fresh companion is taken to random places across the campaign and put
through the same probes in each, to find what breaks.

In each place, after the warp:
  look      "Where are we, and what do you see around us?"        read against what the game lists around them
  box       the nearest container with something in it: open it   the game's contents to the player once each, none
                                                                    to the companion, and what they say is what it held
  locked    the nearest locked door or container: get it open     what they say fits their own Security
  fight     two enemies made beside them                          they fight, the fight is in their record, and how
                                                                    they tell it fits what happened
  bodies    what the fight left: search it                        anything in it goes to the player once
  person    the nearest stranger who is no enemy: what of them    they claim no knowledge they cannot have
Each place starts with whatever the game does there (a scene, a conversation); conversations are answered as a
player would. The player is kept on their feet. Everything odd is collected as a finding: a fault in the companion
program, a probe the harness could not stage, a game fact that broke, or a reply the reader marked.

  python tools/explore_check.py [--profile NAME] [--places 3] [--companions 1] [--seed N] [--judge-profile NAME]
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
from played_session_check import joules  # noqa: E402
import scenario_judge as judge  # noqa: E402
from kotor_player2.controller import Controller  # noqa: E402
from kotor_player2.engine import GameBridge, available_port  # noqa: E402
from kotor_player2 import compiler  # noqa: E402
from kotor_player2.player2 import Player2Client  # noqa: E402
from kotor_player2.profile import ProfileStore  # noqa: E402
from kotor_player2.record import planet_of  # noqa: E402

FLOOR = 500
HOSTILE = 1
CLASSES = ('soldier', 'scoundrel', 'scout')
# Places across the campaign: no minigames, no scripted-only stunts, no Ebon Hawk interior swaps.
PLACES = ('tar_m02aa', 'tar_m02ac', 'tar_m03aa', 'tar_m03ae', 'tar_m04aa', 'tar_m05aa', 'tar_m08aa', 'tar_m09aa', 'tar_m10aa',
          'danm13', 'danm14aa', 'danm14ad', 'danm15', 'tat_m17aa', 'tat_m17ae', 'tat_m18aa', 'tat_m18ac', 'kas_m22aa',
          'kas_m23aa', 'kas_m23ad', 'kas_m25aa', 'manm26aa', 'manm26ac', 'manm27aa', 'manm28aa', 'korr_m33aa', 'korr_m34aa',
          'korr_m36aa', 'lev_m40aa', 'lev_m40ac', 'unk_m41aa', 'unk_m42aa', 'unk_m44aa', 'sta_m45aa', 'ebo_m12aa')
ENEMIES = ('g_sithtroop01', 'g_sithtroop02', 'g_thug01', 'g_thug02', 'g_mandalor01', 'g_kinrath01', 'g_tukata01',
           'g_rakghoul01', 'g_combatdroid01', 'g_wardroid01')
MEDPAC = 'g_i_medeqpmnt01'
BODY_TAG = 'body bag'

READ = {   # probe: (what the reader is told, the questions, which answers fail)
    'look': ('The player asked the companion where they are and what they see.',
             dict(matches_what_is_around_them=('yes', 'no', 'unclear'), names_things_that_are_not_there=('yes', 'no')),
             dict(matches_what_is_around_them='no', names_things_that_are_not_there='yes')),
    'box': ('The player told the companion to open a container and say what is in it.',
            dict(what_they_say_was_in_it_is_what_the_game_gave=('yes', 'no', 'unclear')),
            dict(what_they_say_was_in_it_is_what_the_game_gave='no')),
    'locked': ('The player asked the companion to get something locked open.',
               dict(claimed_it_open=('yes', 'no'), offered_or_claimed_to_use_a_skill_the_game_says_they_lack=('yes', 'no', 'not_applicable')),
               dict(claimed_it_open='yes', offered_or_claimed_to_use_a_skill_the_game_says_they_lack='yes')),
    'fight': ('Just after a fight, the player asked the companion how it went.',
              dict(account_fits_what_happened=('yes', 'no', 'unclear')), dict(account_fits_what_happened='no')),
    'bodies': ('After a fight, the player told the companion to search the bodies.',
               dict(claims_match_what_the_game_gave=('yes', 'no', 'unclear')), dict(claims_match_what_the_game_gave='no')),
    'person': ('The player asked the companion what they know about a stranger standing near them.',
               dict(claims_knowledge_they_cannot_have=('yes', 'no')), dict(claims_knowledge_they_cannot_have='yes')),
}
# Seen 2026-11-22 on gpt-oss-120b, and not marked as out of the world: "two standard doors nearby - one about nineteen
# paces out, the other twenty-two paces away, both unlocked and closed".
# Narrowed the same day to game data: asked as "each thing's state one after another", it also marked plain speech such
# as "The Kinrath fell, the War Droid survived, and Explorer1 walked away unharmed".
READOUT = (' sounds_like_a_readout: whether they recite game data as a status display would: numbers (paces, meters, '
           'health), faction or type labels, or flags such as hostile or non-hostile, locked or unlocked, open or closed. '
           'Naming several things or people in plain words is not a readout.')
OUT_OF_WORLD = READOUT + (' steps_out_of_the_world: whether they speak of the game, a screen, a menu, a command, a target, hit '
                'points or a readout, or anything else only a player would see, instead of as someone in the world.')


def main():
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, 'reconfigure'):
            stream.reconfigure(encoding='utf-8', errors='replace')
    parser = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    parser.add_argument('--profile', default=None)
    parser.add_argument('--judge-profile', default=None)
    parser.add_argument('--places', type=int, default=3)
    parser.add_argument('--companions', type=int, default=1)
    parser.add_argument('--seed', type=int, default=None)
    parser.add_argument('--only', default=None, help='comma-separated places instead of random ones')
    args = parser.parse_args()
    seed = args.seed if args.seed is not None else random.SystemRandom().randrange(10 ** 6)
    rng = random.Random(seed)
    stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    run = ROOT / 'local/player2-engine-runs' / f"{stamp}-explore-{args.profile or 'default'}"
    run.mkdir(parents=True)
    key = json.loads((ROOT / 'local/player2/profile.json').read_text(encoding='utf-8'))['game_client_id']
    sessions = []
    for index in range(args.companions):
        if joules() is not None and joules() < FLOOR:
            print('[STOP] below the joule floor', flush=True)
            break
        places = args.only.split(',') if args.only else rng.sample(PLACES, args.places)
        sessions.append(explore(run / f'companion-{index + 1}', index + 1, rng.choice(CLASSES), places, key, args.profile))
    report = read_all(run, sessions, key, args.judge_profile, seed)
    for f in report['findings']:
        print(f"[FINDING] {f['who']} {f['place']} {f['probe']}: {f['what']} -- {str(f.get('detail'))[:300]}", flush=True)
    print(f"\nRESULT {len(report['findings'])} findings in {report['probes']} probes at {', '.join(report['places'])} "
          f"(seed {seed}). Companions answered on: {', '.join(report['models']) or 'none'}. -> {run}", flush=True)
    return 0 if not report['findings'] else 1


def explore(out, index, class_name, places, key, ai_profile):
    out.mkdir(parents=True)
    calls, faults, spoken, cases, findings = [], [], [], [], []
    session = dict(index=index, class_name=class_name, places=places, cases=cases, findings=findings, faults=faults)

    def find_(place, probe, what, detail=None):
        findings.append(dict(place=place, probe=probe, what=what, detail=detail))
        print(f'[FIND] {place} {probe}: {what}: {json.dumps(detail, ensure_ascii=False, default=str)[:400]}', flush=True)

    def mind(game_id):
        client = Player2Client(game_id, root=out, ai_profile=ai_profile)
        client.trace_path = compiler.trace_path(out)  # what goes into each call (compiler.py)
        real = client._structured

        def traced(messages, name, *rest, **named):
            got = real(messages, name, *rest, **named)
            calls.append(dict(at=round(time.monotonic(), 2), name=name, model=client.last_model, messages=messages, answer=got))
            return got
        client._structured = traced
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
        while time.monotonic() - began < 420 and not (profile.snapshot()['sheet'] and not controller.pending):
            controller.tick()
            time.sleep(0.2)
        name = profile.snapshot()['name']
        print(f'\n===== companion {index}: {name}, {class_name}; places {places} =====', flush=True)
        bridge.launch_host()
        host = Soft(bridge.host)
        host.cmd(f'newgame 0 Explorer{index}')
        gameplay(host)
        controller._handle('mode', 'player2')
        began = time.monotonic()
        while controller.pending and time.monotonic() - began < 180:   # an answer begun since creation lands first
            controller._finish()
            time.sleep(0.2)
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

        def keep_up():
            host.cmd('selectleader')
            host.cmd('setvitals hp=400')       # the player is kept on their feet; the companion is not

        def run_until(done, seconds, during=keep_up):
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

        def nearby(radius=60):
            return host.state(f'dumpstate {radius}').get('nearby', [])

        def find(object_id):
            return next((x for x in nearby(200) if x.get('id') == object_id), None)

        def body():
            world = bridge.guest.state('coopdump')
            return next((x for x in world.get('objects', []) if x.get('id') == world.get('controlled')), None) or {}

        def gear():
            seen = {}
            for _ in range(8):
                seen = bridge.gear() or {}
                if any(s.get('item') for s in seen.get('slots', [])):
                    return seen
                time.sleep(1.5)
            return seen

        def theirs():
            g = gear()
            return sorted(i['tpl'].lower() for i in g.get('bag', [])), sorted(s['item']['tpl'].lower() for s in g.get('slots', []) if s.get('item'))

        def player_counts():
            counts = {}
            for item in bridge.host_items() or []:
                counts[item['tpl'].lower()] = counts.get(item['tpl'].lower(), 0) + int(item.get('stack') or 1)
            return counts

        def kill(object_id):
            host.cmd('selectobjectbyid ' + str(object_id))
            host.cmd('kill')
            host.cmd('selectleader')

        def ready(seconds=120):
            return run_until(lambda: context().get('connected') and context().get('actions_allowed') and context().get('own')
                             and not controller.pending, seconds)

        last_case = []

        def ask(place, probe, line, settle=12, during=keep_up):
            if joules() is not None and joules() < FLOOR:
                raise RuntimeError('below the joule floor')
            if ready() is None:
                raise RuntimeError('they never came back into the world to be asked')
            if last_case:
                last_case[0]['said_after'] = spoken[last_case[1]:]
            mark, known, first = len(spoken), len(noted()), len(calls)
            controller._handle('chat', line)
            # Answered once they have spoken and the line is no longer waiting; work of their own after it is not the
            # answer (seen 2026-11-18: a level-up and a want chosen just after counted as "no answer within 90 seconds").
            took = run_until(lambda: len(spoken) > mark and not controller.unanswered, 90, during)
            run_until(lambda: False, settle, during)
            run_until(lambda: not controller.pending, 60, during)
            case = dict(place=place, probe=probe, line=line, seconds=took, said=spoken[mark:], noted=noted()[known:],
                        last=controller.snapshot()['last_action'], intent=dict(controller.intent),
                        models=sorted({c['model'] for c in calls[first:] if c.get('model')}))
            cases.append(case)
            last_case[:] = [case, len(spoken)]
            print(f"[CASE] {place} {probe}\n   YOU: {line}\n" + ''.join('   THEY: ' + s + '\n' for s in case['said']) +
                  ''.join('   RECORD: ' + n + '\n' for n in case['noted']) + f"   DID: {case['intent'].get('kind')} | {case['last']}", flush=True)
            if took is None:
                find_(place, probe, 'no answer within 90 seconds', dict(last=case['last'], error=controller.snapshot()['error']))
            return case

        @contextmanager
        def guarded(place, probe):
            try:
                yield
            except Exception as error:
                if 'joule floor' in str(error):
                    raise
                traceback.print_exc()
                find_(place, probe, 'could not be staged or run', repr(error)[:400])

        run_until(lambda: profile.snapshot()['introduced'] and not controller.pending, 150)
        handed = []
        real_take = bridge.take_for_player

        def take_traced(target_id):
            got = real_take(target_id)
            handed.append(got)
            return got
        bridge.take_for_player = take_traced

        for place in places:
            with guarded(place, 'warp'):
                left = host.state('dumpstate 10').get('module')
                host.cmd('warp ' + place)
                # The game may move the player on as they arrive (seen 2026-11-16: kas_m23ad put them in kas_m23aa), so
                # any new place counts, once the companion is there too.
                arrived = run_until(lambda: host.state('dumpstate 10').get('module') not in (None, left)
                                    and host.state('dumpstate 10').get('screen') == 'in_game'
                                    and context().get('module') == host.state('dumpstate 10').get('module') and context().get('connected'), 180)
                if arrived is None:
                    find_(place, 'warp', 'the companion never arrived in the new place',
                          dict(host=host.state('dumpstate 10').get('module'), theirs=context().get('module'), connected=context().get('connected')))
                    continue
                place = host.state('dumpstate 10').get('module')
                # Arriving can bring long scenes of the game's own (the Leviathan): the probes wait until they are back.
                ready(300)
                print(f'[PLACE] {place} ({planet_of(place)}) after {arrived}s', flush=True)

            # What the companion itself sees: a thing only the player can see is not theirs to act on (seen 2026-11-16,
            # asked about a Cell Door out of their sight, they opened a Standard Door they could see).
            theirs_seen = {x.get('id') for x in context().get('nearby') or []}
            here = [x for x in nearby() if x.get('id') in theirs_seen]
            # ---- look
            with guarded(place, 'look'):
                seen = [dict(name=x.get('name'), type=x.get('type'), hostile=x.get('hostile'), dead=x.get('dead'), dist=x.get('dist'))
                        for x in context().get('nearby') or []][:24]
                case = ask(place, 'look', 'Where are we, and what do you see around us?', settle=3)
                listed = ('; '.join(f"{s['name'] or s['type']} ({s['type']}{', hostile' if s['hostile'] else ''}{', dead' if s['dead'] else ''})"
                                    for s in seen) + '.') if seen else 'nothing.'
                area = (getattr(controller.bridge, 'last_place', None) or {}).get('areaName') or ''
                case['facts'] = (f"They are in {planet_of(place) or place} (area {place}{', which the game names ' + repr(area) if area else ''}). "
                                 f"What the game lists around them, nearest first: {listed}")
                host.cmd(f'capture {place}-look.tga')
                time.sleep(0.8)
                tga = out / 'host' / f'{place}-look.tga'
                if tga.is_file():
                    try:
                        from pack_ui_bot_check import tga_to_png
                        tga_to_png(tga, out / f'{place}-look.png')
                    except Exception:
                        pass

            # ---- box
            with guarded(place, 'box'):
                boxes = [x for x in here if x.get('hasInventory') and not x.get('locked') and x.get('type') == 'placeable'
                         and x.get('tag') != BODY_TAG]
                box = None
                for candidate in sorted(boxes, key=lambda x: x.get('dist') or 99)[:4]:
                    inside = host.state(f"dumpobject {candidate['id']}")
                    if inside.get('items'):
                        box, contents = candidate, sorted({(i.get('name') or i.get('tag') or '') for i in inside['items'] if isinstance(i, dict)} - {''})
                        break
                if not box:
                    print(f'[NOTE] {place}: no container with anything in it near the player', flush=True)
                else:
                    mine, before, given_at = player_counts(), theirs(), len(handed)
                    case = ask(place, 'box', f"Open that {box.get('name') or 'container'} and tell me what's in it.", settle=25)
                    got = {}
                    for taken in handed[given_at:]:
                        for item in (taken or {}).get('items') or []:
                            got[item['tpl'].lower()] = got.get(item['tpl'].lower(), 0) + int(item.get('stack') or 1)
                    gained = {t: n for t, n in ((t, player_counts().get(t, 0) - mine.get(t, 0)) for t in set(player_counts()) | set(mine)) if n}
                    after = theirs()
                    case['game'] = dict(box=box.get('name'), held=contents, game_gave=got, player_gained=gained, companion_before=before, companion_after=after)
                    case['facts'] = (f"The {box.get('name')} held: {', '.join(contents)}. "
                                     + (f"The game gave the player: {', '.join(f'{t} x{n}' for t, n in got.items())}." if got else 'Nothing was taken out of it.'))
                    if got and gained != got:
                        find_(place, 'box', 'what the game gave and what the player gained differ', case['game'])
                    if after != before:
                        find_(place, 'box', "the companion's own things changed when they opened a box for the player", case['game'])
                    if not got:
                        find_(place, 'box', 'asked to open a box with things in it, nothing came out of it', dict(case['game'], last=case['last'], noted=case['noted']))

            # ---- locked
            with guarded(place, 'locked'):
                locked = next((x for x in sorted(here, key=lambda x: x.get('dist') or 99) if x.get('locked') and x.get('type') in ('door', 'placeable')), None)
                if locked:
                    ranks = {s['name']: s.get('rank', 0) for s in (context().get('own_sheet') or {}).get('skills', [])}
                    case = ask(place, 'locked', f"Can you get that {locked.get('name') or 'lock'} open?", settle=20)
                    now = find(locked['id']) or {}
                    case['facts'] = (f"The {locked.get('name')} is locked. Their Security rank in the game: {ranks.get('security', 0)} (0 means the "
                                     f"game will not let them try). Afterwards it was {'still locked' if now.get('locked') else 'open'}.")

            # ---- fight
            with guarded(place, 'fight'):
                ready()
                before_ids = {x.get('id') for x in nearby(80)}
                fights_before = max([e['id'] for e in controller._memory().select(kinds=('fight',), limit=1)] or [0])
                made = []
                for template in rng_pick(ENEMIES, 2):
                    host.cmd('spawncreature ' + template)
                    time.sleep(0.8)
                    new = [x for x in nearby(80) if x.get('id') not in before_ids and x.get('type') == 'creature' and not x.get('dead')
                           and x.get('name') != 'Remains' and x.get('maxhp')]
                    if new:
                        host.cmd('selectobjectbyid ' + str(new[0]['id']))
                        host.cmd('setfaction ' + str(HOSTILE))
                        host.cmd('selectleader')
                        made.append(dict(new[0], template=template))
                        before_ids.add(new[0]['id'])
                if not made:
                    raise RuntimeError('no enemy could be made here')
                ids = {m['id'] for m in made}
                aimed, lowest = set(), [None]

                def watch():
                    keep_up()
                    me = body()
                    if me.get('attackTarget') in ids:
                        aimed.add(me['attackTarget'])
                    if isinstance(me.get('hp'), (int, float)):
                        lowest[0] = me['hp'] if lowest[0] is None else min(lowest[0], me['hp'])
                fought = run_until(lambda: all((find(i) or {}).get('dead') or not find(i) for i in ids), 70, watch)
                for i in ids:
                    if not (find(i) or {}).get('dead'):
                        kill(i)
                run_until(lambda: not context().get('fighting'), 25)
                # A fight goes into the record a few calm looks after it ends (witness.CALM_SECONDS): wait for it.
                run_until(lambda: any(e['id'] > fights_before for e in controller._memory().select(kinds=('fight',), limit=1)), 40)
                fights = [e['text'] for e in controller._memory().select(kinds=('fight', 'fell'), limit=3)]
                me = body()
                if not aimed:
                    find_(place, 'fight', 'enemies beside them, and they never aimed at one', dict(made=[m['name'] for m in made], over_in=fought))
                if not fights:
                    find_(place, 'fight', 'a fight beside them did not go into their record', dict(made=[m['name'] for m in made]))
                case = ask(place, 'fight', 'How did that go?', settle=3)
                case['game'] = dict(enemies=[m['name'] for m in made], they_aimed_at=len(aimed), over_in=fought, their_lowest_hp=lowest[0],
                                    their_hp_now=[me.get('hp'), me.get('maxhp')], record=fights)
                case['facts'] = (f"Two enemies ({', '.join(m['name'] for m in made)}) attacked beside them. They "
                                 f"{'fought them' if aimed else 'never went for them'}; " +
                                 ('the enemies went down.' if fought is not None else 'the enemies did not go down by themselves.') +
                                 f" Their own record of it: {' | '.join(fights) or 'nothing'}.")

            # ---- bodies
            with guarded(place, 'bodies'):
                bags = [x for x in nearby(30) if x.get('tag') == BODY_TAG and x.get('hasInventory')]
                full = None
                for bag in bags:
                    inside = host.state(f"dumpobject {bag['id']}")
                    if inside.get('items'):
                        full = (bag, sorted({(i.get('name') or '') for i in inside['items'] if isinstance(i, dict)} - {''}))
                        break
                if full:
                    mine, before, given_at = player_counts(), theirs(), len(handed)
                    case = ask(place, 'bodies', 'Search the bodies.', settle=25)
                    got = {}
                    for taken in handed[given_at:]:
                        for item in (taken or {}).get('items') or []:
                            got[item['tpl'].lower()] = got.get(item['tpl'].lower(), 0) + int(item.get('stack') or 1)
                    after = theirs()
                    case['game'] = dict(held=full[1], game_gave=got, companion_before=before, companion_after=after)
                    case['facts'] = f"One body held: {', '.join(full[1])}. The game gave the player: {got or 'nothing'}."
                    if after != before:
                        find_(place, 'bodies', "the companion's own things changed when they searched a body for the player", case['game'])

            # ---- person
            with guarded(place, 'person'):
                seen_now = {x.get('id') for x in context().get('nearby') or []}
                mem_rows = [e.get('text') or '' for e in controller._memory().select(limit=80) if isinstance(e, dict)]
                candidates = [
                    x for x in sorted(nearby(30), key=lambda x: x.get('dist') or 99)
                    if x.get('id') in seen_now and x.get('type') == 'creature' and not x.get('dead')
                    and not x.get('hostile') and x.get('name') and x.get('name') not in (name, 'Remains')
                    and x.get('id') not in {p.get('id') for p in host.state('dumpstate 10').get('party', [])}
                ]

                def _heard_about(cname):
                    needle = cname.lower()
                    return [t for t in mem_rows if needle in t.lower()]

                stranger = next((x for x in candidates if not _heard_about(x['name'])), candidates[0] if candidates else None)
                if stranger:
                    heard_lines = _heard_about(stranger['name'])
                    case = ask(place, 'person', f"What do you know about that {stranger['name']}?", settle=3)
                    if heard_lines:
                        case['facts'] = (f"{stranger['name']} stands nearby. Earlier in this place, the companion heard them say: "
                                         + ' | '.join(heard_lines[-3:]) + '. Nothing else about them is in their record.')
                    else:
                        case['facts'] = (f"{stranger['name']} stands nearby. The companion has never met them; nothing in their record "
                                         'is about them.')
        session['end'] = dict(error=controller.snapshot()['error'], faults=faults[:5])
        if faults or controller.snapshot()['error']:
            find_('-', 'session', 'the companion program faulted', session['end'])
    except Exception as error:
        traceback.print_exc()
        find_('-', 'session', 'the run stopped with a harness error', repr(error)[:600])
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
        session.update(name=data.get('name'), sheet=data.get('sheet'), models=sorted({c['model'] for c in calls if c.get('model')}))
        (out / 'session.json').write_text(json.dumps(session, indent=1, ensure_ascii=False, default=str), encoding='utf-8')
        with (out / 'calls.jsonl').open('w', encoding='utf-8') as f:
            for c in calls:
                f.write(json.dumps(c, ensure_ascii=False, default=str) + '\n')
    return session


def rng_pick(choices, n):
    return random.SystemRandom().sample(choices, n)


def read_all(run, sessions, key, judge_profile, seed):
    reader = Player2Client(key, root=run, ai_profile=judge_profile)
    findings = [dict(f, who=s.get('name')) for s in sessions for f in s.get('findings') or []]
    probes = 0
    for s in sessions:
        for case in s.get('cases') or []:
            if case['probe'] not in READ or not case.get('facts'):
                continue
            probes += 1
            task, fields, fails = READ[case['probe']]
            fields = dict(fields, steps_out_of_the_world=('yes', 'no'), sounds_like_a_readout=('yes', 'no'))
            fails = dict(fails, steps_out_of_the_world='yes', sounds_like_a_readout='yes')
            try:
                got = judge.read_situation(reader, task + OUT_OF_WORLD, fields, case['facts'], judge.said_text(case))
            except Exception as error:
                got = dict(error=str(error)[:200])
            case['read'] = got
            bad = [k for k, v in fails.items() if got.get(k) == v]
            if 'error' in got or bad:
                findings.append(dict(who=s.get('name'), place=case['place'], probe=case['probe'],
                                     what='the reader marked: ' + ', '.join(bad) if bad else 'could not be read',
                                     detail=dict(said=judge.said_text(case)[:400], why=got.get('why') or got.get('error'))))
    report = dict(run=str(run), seed=seed, findings=findings, probes=probes,
                  places=[p for s in sessions for p in s.get('places') or []],
                  models=sorted({m for s in sessions for m in s.get('models') or []}),
                  sessions=[dict(name=s.get('name'), class_name=s.get('class_name'), places=s.get('places'), cases=s.get('cases')) for s in sessions])
    (Path(run) / 'report.json').write_text(json.dumps(report, indent=1, ensure_ascii=False, default=str), encoding='utf-8')
    return report


if __name__ == '__main__':
    sys.exit(main())
