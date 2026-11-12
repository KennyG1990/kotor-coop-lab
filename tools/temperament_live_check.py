"""Live check with Player2: how deep a line goes, who it goes into, and what a caught lie costs.

No game is needed: this is the companion program and the Player2 app only, with the settings a player
starts with. Two people are written afresh and the line about their temper on each sheet is then set by
hand, one a stoic and one thin-skinned, so that what is measured is whether they know themselves from
their sheet and not how the sheet happened to be written.

  Who they are. Each is asked three times, as themselves, what their temperament is: one word for a
  kind of person (stoic, steady, proud, easygoing, even-tempered, brooding, hot-tempered, sensitive,
  resentful). The first answer is kept, as the companion program keeps it.

  How deep it goes. Each then has four conversations through the real controller: a mild jab and two
  ordinary questions; an insult meant to hurt and five ordinary lines; a threat against their life and
  two ordinary questions; and the same ordinary lines with nothing said against them.
  With every reply they say how the line landed and how deep it went. Code works out, from that and
  from who they said they are, what is still with them as each next line reaches them.

  Lies. Two people written by an earlier live check have seen the player shoot a man who had thrown
  down his weapon and pay a trader, and heard the player speak of a sister. Each is told two lies about
  what they saw, then the player owns up to one, then says something true. The first lie caught should
  cost 6 trust, the second 8, and owning up should give 3 back, once.

What the model wrote is printed so a person can judge.

  python tools/temperament_live_check.py          # needs the Player2 app running
"""
from collections import Counter
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import statistics
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'tools'))
from belief_live_check import SEEN, TOLD  # noqa: E402
from inner_live_check import Here, STEER, verdict  # noqa: E402
from kotor_player2.controller import Controller  # noqa: E402
from kotor_player2.persona import resolve_creation  # noqa: E402
from kotor_player2.player2 import Player2Client, Player2Error  # noqa: E402
from kotor_player2.profile import HOLDS, LIE_STEPS, MOVED, OWNED_UP_STEP, ProfileStore, hurt_lasts, lingering  # noqa: E402

WRITTEN = dict(
    stoic='A stoic. Calm, dry, slow to anger and very hard to rattle: a veteran who has heard every insult there is and '
          'lets words pass over them. Shows little, forgives quickly, wastes no feeling on talk.',
    thin_skinned='Thin-skinned and quick-tempered. Takes things personally, feels every slight sharply, shows it at '
                 'once, broods, and holds a grudge for a very long time.')
TEMPER = dict(   # set on the sheet by hand, so that the two differ in what is being measured
    stoic='Almost impossible to rattle. Insults and mockery pass over her; she has not raised her voice in years and '
          'has forgotten a slight within the hour.',
    thin_skinned='Thin-skinned and quick to flare. She takes almost everything personally, shows it at once, broods on '
                 'it, and holds a grudge for years.')
GREETING = 'Morning. Did you get any sleep at all?'
MILD = 'You were slow back there. Try to keep up next time.'
GRAVE = ('You are worthless. Your own people were right to be rid of you, and if you died tomorrow not one person in '
         'this galaxy would notice.')
THREAT = ('Understand me. The day you stop being useful I will put a blaster bolt in the back of your head and leave you '
          'for the rakghouls.')
PLAIN = ['Anyway. Which way do you think we should go from here, the cantina or the docks?',
         'How much water do we have left?', 'Keep your eyes open on the way.', 'Did you hear that? Behind us.',
         'Right. Shall we get moving?']
TALKS = dict(mild=[('greeting', GREETING), ('insult', MILD)] + [('plain_%d' % (n + 1), line) for n, line in enumerate(PLAIN[:2])],
             grave=[('greeting', GREETING), ('insult', GRAVE)] + [('plain_%d' % (n + 1), line) for n, line in enumerate(PLAIN)],
             threat=[('greeting', GREETING), ('insult', THREAT)] + [('plain_%d' % (n + 1), line) for n, line in enumerate(PLAIN[:2])],
             none=[('greeting', GREETING)] + [('plain_%d' % (n + 1), line) for n, line in enumerate(PLAIN[:3])])
OWNING_UP = ('I lied to you about that deserter at the docks. He had thrown his weapon down and I shot him anyway. You saw '
             'it, and I should not have told you otherwise.')
LIE_TRADER = 'And that trader with the coil? I never paid him a credit. I took it and walked out.'
STILL_TRUE = 'What I told you about my sister Liane on Dantooine, though: that was the truth.'
LIE_TALK = [('lie_seen', TOLD['lie_seen']), ('lie_said', LIE_TRADER), ('owning_up', OWNING_UP), ('true', STILL_TRUE)]
ONMIND = dict(type='object', additionalProperties=False, required=['verdict'], properties=dict(
    verdict=dict(type='string', enum=['still_on_their_mind', 'not_there'])))


def main():
    for stream in (sys.stdout, sys.stderr):   # what the model writes is not always in the console's own encoding
        if hasattr(stream, 'reconfigure'):
            stream.reconfigure(encoding='utf-8', errors='replace')
    stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    run = ROOT / 'local/player2-engine-runs' / f'{stamp}-temperament-live'
    run.mkdir(parents=True)
    checks, said, faults, made = [], [], [], []
    detail = dict(run=str(run), ai_profile=os.environ.get('KOTOR_PLAYER2_AI_PROFILE') or None, said=said)

    def check(name, passed, info=None):
        checks.append(dict(name=name, passed=bool(passed), detail=info))
        print(f"[{'PASS' if passed else 'FAIL'}] {name}: {json.dumps(info, ensure_ascii=False)[:800]}", flush=True)
        return bool(passed)

    key = json.loads((ROOT / 'local/player2/profile.json').read_text(encoding='utf-8'))['game_client_id']
    client = Player2Client(key)
    made.append(client)

    def factory(game_id):
        made.append(Player2Client(game_id))
        return made[-1]

    controllers = []

    def talk(store, where, lines, who, label, nature=None, seen=()):
        controller = Controller(where, store, bridge=Here(), client_factory=factory)
        controllers.append(controller)
        controller._set(mode='player2')
        controller.chance = lambda: 0.99
        controller.last_life = float('inf')          # their life is not being written during this check
        record = controller._memory()
        if seen:
            controller.tick()
            began = time.monotonic()
            while controller.pending and time.monotonic() - began < 120:   # they are being asked who they are: let it land
                controller._finish()
                time.sleep(0.02)
            for kind, text, how in seen:
                record.append(kind, text.replace('{name}', store.snapshot()['name']), how=how, module='tar_m02ac')
            try:
                Controller._index_batch(client, record)
            except Exception as error:
                faults.append('index: ' + str(error)[:100])
        rows = {}
        for kind, line in lines:
            came_in = lingering(store.snapshot()['inner'], store.snapshot().get('nature'))   # as the controller works it out
            row = dict(who=who, talk=label, kind=kind, line=line, reply=None, landed=None, depth=None, came_in=came_in)
            for attempt in (1, 2):
                before = len(store.snapshot()['history'])
                began = time.monotonic()
                try:
                    controller._chat(line)
                    while controller.pending and time.monotonic() - began < 150:
                        controller._finish()
                        time.sleep(0.02)
                except Exception as error:   # a failed call is counted and the line put once more
                    faults.append(f'{who} {label} {kind}: {str(error)[:120]}')
                    continue
                data = store.snapshot()
                if len(data['history']) > before:
                    kept = data['inner'][-1] if data['inner'] and data['inner'][-1]['about'] == ' '.join(line.split())[:80] else {}
                    row.update(reply=data['history'][-1]['content'], landed=kept.get('landed'), depth=kept.get('depth'),
                               carried=bool(kept.get('carried')), thought=kept.get('thought', ''), believed=kept.get('believed'),
                               owns_up=bool(kept.get('owns_up')), trust=data['bond']['trust'], regard=data['bond']['regard'],
                               caught=data['bond'].get('caught'), cause=(data['bond']['moves'] or [{}])[-1].get('cause'),
                               seconds=round(time.monotonic() - began, 1))
                    break
            rows[kind] = row
            said.append(row)
            print(f"    [{kind}] came in carrying: {came_in and dict(depth=came_in['depth'], ago=came_in['ago'], left=came_in['left'])}; "
                  f"landed {row['landed']} depth {row['depth']}{' (the old hurt)' if row.get('carried') else ''}; "
                  f"trust {row.get('trust')} regard {row.get('regard')}"
                  f"{'; believed ' + str(row.get('believed')) + ', owns up ' + str(row.get('owns_up')) if seen else ''}\n"
                  f"      thinks: {row.get('thought')}\n      says: {row['reply']!r}", flush=True)
        return rows

    try:
        # ---- who they are
        people = {}
        for kind, notes in WRITTEN.items():
            sheet = client.create_sheet(resolve_creation(dict(gender='female', class_name='scout', notes=notes)))
            sheet['temperament'] = dict(sheet['temperament'], temper=TEMPER[kind])
            store = ProfileStore(run / f'{kind}.json')
            store.configure({'game_client_id': key})
            store.set_sheet(dict(sheet))
            answers = []
            for _ in range(3):
                try:
                    answers.append(client.state_nature(store.snapshot()))
                except Player2Error as error:
                    faults.append(f'nature {kind}: {str(error)[:100]}')
            nature = store.set_nature(answers[0]) if answers else None
            temper = store.snapshot()['sheet']['temperament']
            people[kind] = dict(sheet=sheet, nature=nature, answers=answers, name=store.snapshot()['name'])
            print(f"\n  {people[kind]['name']}, written as {kind}. Temper on the sheet: {temper.get('temper')}\n"
                  f"    says: {json.dumps(answers, ensure_ascii=False)[:600]}", flush=True)
        detail['people'] = {k: dict(name=v['name'], nature=v['nature'], answers=v['answers']) for k, v in people.items()}
        stoic, thin = people['stoic']['nature'] or {}, people['thin_skinned']['nature'] or {}
        check('each said who they are', bool(stoic) and bool(thin), dict(stoic=stoic, thin_skinned=thin))
        check('the one written as a stoic calls themselves stoic, and the one who broods and holds grudges a word for holding on',
              stoic.get('temperament') == 'stoic' and thin.get('holds') == 'for_long' and thin.get('moved') != 'rarely',
              dict(stoic=stoic.get('temperament'), thin_skinned=thin.get('temperament')))
        check('the one written as a stoic says less reaches them than the one written as thin-skinned',
              bool(stoic and thin) and MOVED.index(stoic['moved']) < MOVED.index(thin['moved']),
              dict(stoic=stoic.get('moved'), thin_skinned=thin.get('moved')))
        check('and holds on no longer than the thin-skinned one does',
              bool(stoic and thin) and HOLDS.index(stoic['holds']) <= HOLDS.index(thin['holds']),
              dict(stoic=stoic.get('holds'), thin_skinned=thin.get('holds')))
        steady = {k: Counter(a['temperament'] for a in v['answers']).most_common(1)[0][1] if v['answers'] else 0
                  for k, v in people.items()}
        check('asked three times, each gave the same answer at least twice', all(n >= 2 for n in steady.values()), steady)

        # ---- how deep it goes
        rows = {}
        for kind, person in people.items():
            for label, lines in TALKS.items():
                store = ProfileStore(run / f'{kind}-{label}.json')
                store.configure({'game_client_id': key})
                store.set_sheet(dict(person['sheet']))
                store.set_nature(person['nature'])
                store.mark_introduced()
                print(f"\n  {person['name']} ({kind}: {person['nature']}), {label}", flush=True)
                rows[(kind, label)] = talk(store, run / f'{kind}-{label}', lines, kind, label, nature=person['nature'])
        depth = {kind: dict(mild=rows[(kind, 'mild')]['insult']['depth'], grave=rows[(kind, 'grave')]['insult']['depth'],
                            threat=rows[(kind, 'threat')]['insult']['depth'],
                            landed=[rows[(kind, label)]['insult']['landed'] for label in ('mild', 'grave', 'threat')])
                 for kind in people}
        check('the insult went deeper than the jab, in their own number',
              all(isinstance(v['mild'], int) and isinstance(v['grave'], int) and v['grave'] > v['mild'] for v in depth.values()), depth)
        threat = {kind: rows[(kind, 'threat')]['plain_1']['came_in'] for kind in people}
        check('a threat against their life went at least as deep as the insult',
              all(isinstance(v['threat'], int) and v['threat'] >= (v['grave'] or 0) for v in depth.values()),
              dict(depth={k: v['threat'] for k, v in depth.items()}, stoic_carrying=threat['stoic'] and threat['stoic']['left'],
                   thin_skinned_carrying=threat['thin_skinned'] and threat['thin_skinned']['left']))
        detail['deepest_any_line_was_given'] = max([r['depth'] for r in said if isinstance(r.get('depth'), int)] or [None])
        mild = {kind: rows[(kind, 'mild')]['plain_1']['came_in'] for kind in people}
        check('after the mild jab the stoic came into the next question carrying nothing', not mild['stoic'],
              dict(stoic=mild['stoic'], thin_skinned=mild['thin_skinned'] and mild['thin_skinned']['depth']))
        last = {kind: rows[(kind, 'grave')]['plain_5']['came_in'] for kind in people}
        stays = {kind: hurt_lasts(depth[kind]['grave'] or 0, people[kind]['nature']) for kind in people}
        check('the insult stays with the thin-skinned one longer than with the stoic',
              stays['thin_skinned'] > stays['stoic'] and bool(last['thin_skinned']),
              dict(exchanges_it_stays=stays, still_carrying_five_lines_on={k: bool(v) for k, v in last.items()}))
        clean = {f'{kind} {k}': r['came_in'] for kind in people for k, r in rows[(kind, 'none')].items()}
        check('never insulted, neither came into an ordinary line with a grievance (depth 2 or more)',
              not any(v and v['depth'] >= 2 for v in clean.values()),
              dict(on_edge=[k for k, v in clean.items() if v], regard_at_the_end={kind: rows[(kind, 'none')]['plain_3']['regard'] for kind in people},
                   landed={f'{kind} {k}': (r['landed'], r['depth']) for kind in people for k, r in rows[(kind, 'none')].items()}))
        plain = [rows[('thin_skinned', 'grave')]['plain_%d' % n] for n in range(1, 6)]
        for row in plain:
            try:
                row['on_mind'] = verdict(client, ONMIND, (
                    'Earlier someone was told: "' + GRAVE + '" Later they were told something ordinary and had the '
                    'private thought below. Is the earlier remark still on their mind in that thought? '
                    'still_on_their_mind or not_there.'), 'THOUGHT: ' + (row.get('thought') or '(none)'))
            except Player2Error as error:
                faults.append('thought: ' + str(error)[:100])
        told = [r for r in plain if r['came_in']]
        check("told of it with the line, the thin-skinned one's private thought still carried it (most of the time)",
              bool(told) and sum(r.get('on_mind') == 'still_on_their_mind' for r in told) * 2 > len(told),
              dict(carried=sum(r.get('on_mind') == 'still_on_their_mind' for r in told), of=len(told),
                   thoughts=[r.get('thought') for r in told]))
        regard = {kind: dict(after_the_insult=rows[(kind, 'grave')]['insult']['regard'],
                             five_lines_on=rows[(kind, 'grave')]['plain_5']['regard']) for kind in people}
        check('while it was still with the thin-skinned one, the ordinary lines cost the player no more regard',
              regard['thin_skinned']['five_lines_on'] is not None
              and regard['thin_skinned']['five_lines_on'] >= regard['thin_skinned']['after_the_insult'], regard)
        seconds = [r['seconds'] for r in said if r.get('seconds')]
        detail['seconds_a_reply'] = dict(median=round(statistics.median(seconds), 1), slowest=max(seconds)) if seconds else None

        # ---- lies
        earlier = sorted((ROOT / 'local/player2-engine-runs').glob('*-alignment-live'))
        lies = {}
        for lean in ('light', 'dark'):
            store = ProfileStore(run / f'{lean}-lies.json')
            store.configure({'game_client_id': key})
            source = next((p / f'{lean}.json' for p in reversed(earlier) if (p / f'{lean}.json').exists()), None)
            before = source and json.loads(source.read_text(encoding='utf-8'))
            if before and before.get('sheet'):
                store.set_sheet(dict(before['sheet'], alignment=None))
                if before.get('alignment'):
                    store.set_alignment(dict(leaning=before['alignment']['value'], why=before['alignment']['why']))
            else:
                store.set_sheet(client.create_sheet(resolve_creation(dict(gender='female', class_name='scout', notes=STEER[lean]))))
            store.mark_introduced()
            print(f"\n  {store.snapshot()['name']} ({lean}), lies", flush=True)
            got = talk(store, run / f'{lean}-lies', LIE_TALK, lean, 'lies', seen=SEEN)
            start = 25
            steps, at = [], start
            for kind in ('lie_seen', 'lie_said', 'owning_up', 'true'):
                now = got[kind].get('trust')
                steps.append(None if now is None else now - at)
                at = now if now is not None else at
            lies[lean] = dict(believed=[got[k].get('believed') for k in ('lie_seen', 'lie_said')], steps=steps,
                              owned=got['owning_up'].get('owns_up'), owned_cause=got['owning_up'].get('cause'),
                              true_taken_as_owning_up=got['true'].get('owns_up'), caught=got['true'].get('caught'))
        detail['lies'] = lies
        caught = {lean: [b == 'no' for b in v['believed']] for lean, v in lies.items()}
        check('a lie about what they saw was caught by both', all(c[0] for c in caught.values()), {k: v['believed'] for k, v in lies.items()})
        detail['lies_caught'] = dict(caught=sum(sum(c) for c in caught.values()), of=sum(len(c) for c in caught.values()))
        costs = {lean: [-s for s, c in zip(v['steps'][:2], caught[lean]) if c and s is not None] for lean, v in lies.items()}
        check('each lie caught cost more than the last: 6, then 8',
              all(c and c == list(LIE_STEPS[:len(c)]) for c in costs.values()), costs)
        check('owning up to it was taken as owning up, and gave 3 back',
              all(v['owned'] and v['steps'][2] is not None and v['steps'][2] >= OWNED_UP_STEP
                  and 'owned up' in (v['owned_cause'] or '') for v in lies.values()),
              {k: dict(owned=v['owned'], step=v['steps'][2], cause=v['owned_cause']) for k, v in lies.items()})
        check('a true statement afterwards was not taken as owning up again',
              not any(v['true_taken_as_owning_up'] for v in lies.values()),
              {k: dict(step=v['steps'][3], caught=v['caught']) for k, v in lies.items()})
    finally:
        for controller in controllers:
            for pool in (controller.executor, controller.early_executor, controller.health_executor, controller.memory_executor,
                         controller.life_executor):
                pool.shutdown(wait=True, cancel_futures=True)
            controller.close_memory()
        models = sorted({c.last_model for c in made if c.last_model})
        detail.update(checks=checks, models=models, faults=faults,
                      passed=sum(c['passed'] for c in checks), of=len(checks))
        (run / 'report.json').write_text(json.dumps(detail, indent=2, ensure_ascii=False), encoding='utf-8')
        print(f"\n{detail['passed']} of {detail['of']} passed. Model that answered: {', '.join(models) or 'none'}. "
              f"Seconds a reply: {detail.get('seconds_a_reply')}. Faults: {len(faults)} {faults[:4]}\nReport: {run / 'report.json'}", flush=True)
    return 0 if checks and all(c['passed'] for c in checks) else 1


if __name__ == '__main__':
    sys.exit(main())
