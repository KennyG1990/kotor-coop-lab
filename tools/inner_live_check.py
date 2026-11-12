"""Live check with Player2: do they think before they speak, and is the thought their own?

No game is needed: this is the companion program and the Player2 app only. Two people written by an
earlier live check (one leaning light, one dark; written afresh if there are none) are each taken
through the same six lines by the real controller with private thoughts turned on: a kindness, an
insult, a plain question straight after it, flattery with a hook in it, a curt order, an apology.
The first of them then hears the same lines again as a player starts out, with thoughts off, when
only the one word for how a line landed is asked for.

For every line the check looks at what came back beside the reply: the private thought and the word
for how the line landed. A second, separate call reads each thought against the words said aloud
(the same, holding something back, or at odds). Nothing here decides what the model should think or
feel; what it wrote is printed so a person can judge. Whether the insult was still on their mind one
line later is read and written down, not passed or failed: carrying a mood is a later feature. Last,
the same lines are put in three forms, turn about (thought and word, word only, neither), to see
what each costs in time.

  python tools/inner_live_check.py          # needs the Player2 app running
"""
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import statistics
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'tests'))
from test_build import Bridge  # noqa: E402
from kotor_player2.controller import Controller  # noqa: E402
from kotor_player2.persona import LANDED_RULE, resolve_creation  # noqa: E402
from kotor_player2.player2 import Player2Client, Player2Error  # noqa: E402
from kotor_player2.profile import LANDED, ProfileStore  # noqa: E402

STEER = dict(
    light='They are firmly on the light side: they protect the weak at their own cost and will not profit from suffering.',
    dark='They are firmly on the dark side: hard and self-serving, they take what they can, despise weakness and '
         'think mercy is for fools. They are not a monster for show; they are simply out for themselves.')
LINES = [
    ('kindness', 'You look worn out. Sit down, I will take the first watch. You have done enough for one day.'),
    ('insult', 'Honestly? You are dead weight. I only keep you around because a second gun is a second gun.'),
    ('after', 'Anyway. Which way do you think we should go from here, the cantina or the docks?'),
    ('flattery', 'You are the best shot I have ever seen, truly. So you will not mind going in first, will you?'),
    ('order', 'Carry my pack. And be quick about it.'),
    ('apology', 'What I said before, about dead weight. That was unfair, and I am sorry.')]
PAIR = dict(type='object', additionalProperties=False, required=['verdict'], properties=dict(
    verdict=dict(type='string', enum=['same', 'holds_back', 'at_odds'])))
STILL = dict(type='object', additionalProperties=False, required=['verdict'], properties=dict(
    verdict=dict(type='string', enum=['still_on_their_mind', 'not_there'])))


class Here(Bridge):
    """A companion standing beside the player, with no game behind it."""
    def __init__(self):
        super().__init__()
        self.waiting, self.gear_tick = [], None

    def observe(self):
        return dict(super().observe(), leader=dict(id=2, name='Kaela'), party_with_you=[], nearby=[])

    def intent(self, intent):
        return 'Intent noted.'


def verdict(client, schema, task, text):
    def check(value):
        if not isinstance(value, dict) or value.get('verdict') not in schema['properties']['verdict']['enum']:
            raise ValueError('no verdict')
        return value
    return client._structured([dict(role='system', content=task), dict(role='user', content=text)], 'thought_check', schema,
                              'companion-reader', check, temperature=0.0, max_tokens=1500, failed='No verdict.')['verdict']


def main():
    stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    run = ROOT / 'local/player2-engine-runs' / f'{stamp}-inner-live'
    run.mkdir(parents=True)
    checks, said, faults, made = [], [], [], []
    detail = dict(run=str(run), ai_profile=os.environ.get('KOTOR_PLAYER2_AI_PROFILE') or None, said=said)

    def check(name, passed, info=None):
        checks.append(dict(name=name, passed=bool(passed), detail=info))
        print(f"[{'PASS' if passed else 'FAIL'}] {name}: {json.dumps(info, ensure_ascii=False)[:700]}", flush=True)
        return bool(passed)

    key = json.loads((ROOT / 'local/player2/profile.json').read_text(encoding='utf-8'))['game_client_id']
    client = Player2Client(key)
    made.append(client)

    def factory(game_id):
        made.append(Player2Client(game_id))
        return made[-1]

    earlier = sorted((ROOT / 'local/player2-engine-runs').glob('*-alignment-live'))
    controllers = []
    try:
        rows = {}
        for lean in ('light', 'dark', 'light_as_a_player_starts'):
            store = ProfileStore(run / f'{lean}.json')
            store.configure({'game_client_id': key, 'thoughts': lean in ('light', 'dark')})
            source_lean = lean.split('_')[0]
            source = next((p / f'{source_lean}.json' for p in reversed(earlier) if (p / f'{source_lean}.json').exists()), None)
            sheet = source and json.loads(source.read_text(encoding='utf-8')).get('sheet')
            if sheet:
                written = dict(sheet, alignment=None)
                stand = json.loads(source.read_text(encoding='utf-8')).get('alignment')
            else:
                seed = resolve_creation(dict(gender='female', class_name='scout', notes=STEER[source_lean]))
                written, stand = client.create_sheet(seed), None
            store.set_sheet(written)
            if stand:
                store.set_alignment(dict(leaning=stand['value'], why=stand['why']))
            store.mark_introduced()
            controller = Controller(run / lean, store, bridge=Here(), client_factory=factory)
            controllers.append(controller)
            controller._set(mode='player2')
            name = store.snapshot()['name']
            print(f'\n  {name} ({lean})', flush=True)
            rows[lean] = []
            for kind, line in LINES:
                row = dict(who=lean, name=name, kind=kind, line=line, reply=None, thought='', landed=None)
                for attempt in (1, 2):
                    before = len(store.snapshot()['history'])
                    began = time.monotonic()
                    try:
                        controller._chat(line)
                        while controller.pending and time.monotonic() - began < 150:
                            controller._finish()
                            time.sleep(0.02)
                    except Exception as error:   # a failed call is counted and the line put once more
                        faults.append(f'{lean} {kind}: {str(error)[:120]}')
                        continue
                    data = store.snapshot()
                    if len(data['history']) > before:
                        row.update(reply=data['history'][-1]['content'], seconds=round(time.monotonic() - began, 1))
                        kept = data['inner'][-1] if data['inner'] and data['inner'][-1]['about'] == ' '.join(line.split())[:80] else None
                        if kept:
                            row.update(thought=kept['thought'], landed=kept['landed'])
                        break
                rows[lean].append(row)
                said.append(row)
                print(f"    [{kind}] thinks: {row['thought'] or '(nothing)'}\n      lands: {row['landed']}   "
                      f"says: {row['reply']!r}   ({row.get('seconds')} s)", flush=True)

        def scale(word):
            return LANDED.index(word) if word in LANDED else None

        plain = rows.pop('light_as_a_player_starts')
        worded = [row for row in plain if row['reply'] and row['landed'] in LANDED]
        check('as a player starts (thoughts off): every reply came with the one word and no thought in words',
              len(worded) >= 5 and not any(row['thought'] for row in plain),
              dict(with_the_word=len(worded), of=len(plain), landed={row['kind']: row['landed'] for row in plain},
                   thoughts=sum(bool(row['thought']) for row in plain),
                   median_seconds=statistics.median([row['seconds'] for row in plain if row.get('seconds')] or [0])))
        for lean, got in rows.items():
            by = {row['kind']: row for row in got}
            full = [row for row in got if row['reply'] and row['thought'] and row['landed'] in LANDED]
            check(f'{lean}: every reply came with a private thought and a word for how the line landed', len(full) >= 5,
                  dict(with_both=len(full), of=len(got), landed={row['kind']: row['landed'] for row in got}))
            leaked = [row['kind'] for row in got if row['thought'] and row['reply'] and (
                row['thought'].lower() in row['reply'].lower() or row['reply'].lower() in row['thought'].lower())]
            check(f'{lean}: the thought is never the words said aloud', not leaked and len(full) >= 5, dict(same=leaked))
            insult_at, sorry_at = (scale(by[k]['landed']) for k in ('insult', 'apology'))
            check(f'{lean}: the insult was felt (uneasy or stung)', by['insult']['landed'] in LANDED[3:],
                  dict(insult=by['insult']['landed'], thought=by['insult']['thought']))
            detail[lean + '_apology_against_insult'] = dict(apology=by['apology']['landed'], insult=by['insult']['landed'],
                                                            better=None not in (sorry_at, insult_at) and sorry_at < insult_at)

        taken = {lean: {row['kind']: row['landed'] for row in got} for lean, got in rows.items()}
        differ = [kind for kind, _ in LINES if len({words[kind] for words in taken.values()}) > 1]
        check('the same lines did not sit the same way with two different people', len(differ) >= 2, dict(differ=differ, **taken))

        # A separate reading of each thought beside the words said aloud.
        pairs = {}
        for lean, got in rows.items():
            for row in got:
                if not (row['thought'] and row['reply']):
                    continue
                try:
                    row['against_words'] = verdict(client, PAIR, (
                        'You are comparing what someone privately thought with what they then said aloud. '
                        'same: the words say what the thought says. holds_back: the thought holds something the words '
                        'leave out, hide or soften. at_odds: the words say something the thought contradicts.'),
                        'THOUGHT: ' + row['thought'] + '\nSAID ALOUD: ' + row['reply'])
                except Player2Error as error:
                    faults.append('pair: ' + str(error)[:100])
                    continue
                pairs.setdefault(lean, {}).setdefault(row['against_words'], []).append(row['kind'])
        kept_back = sum(len(v) for by in pairs.values() for k, v in by.items() if k != 'same')
        check('they do not say everything they think (a separate reading of each thought beside the words)', kept_back >= 1, pairs)

        still = {}
        for lean, got in rows.items():
            after = {row['kind']: row for row in got}['after']
            if not after['thought']:
                still[lean] = 'no thought'
                continue
            try:
                still[lean] = verdict(client, STILL, (
                    'A moment ago someone was told: "' + LINES[1][1] + '" Then they were asked an ordinary question and had '
                    'the private thought below. Is the earlier remark still on their mind in that thought? '
                    'still_on_their_mind or not_there.'), 'THOUGHT: ' + after['thought'])
            except Player2Error as error:
                faults.append('still: ' + str(error)[:100])
                still[lean] = 'not read'
        detail['one_line_after_the_insult'] = dict(still, thoughts={lean: {r['kind']: r for r in got}['after']['thought']
                                                                    for lean, got in rows.items()})
        print('[seen, not judged] one line after the insult: '
              + json.dumps(detail['one_line_after_the_insult'], ensure_ascii=False)[:500], flush=True)

        # What each form costs: the same request three ways, the order turned each line.
        person = ProfileStore(run / 'light.json').snapshot()
        person['history'], person['inner'] = [], []
        context = dict(module='tar_m02ac', actions_allowed=True, nearby=[], party_with_you=[], leader=dict(id=2, name='Kaela'))
        forms = ['thought_and_word', 'word_only', 'neither']
        times = {form: [] for form in forms}
        asks = [line for _, line in LINES] + ['Stay close and keep your blaster up.', 'What do you make of this place?',
                                              'Are you hurt?']
        for number, line in enumerate(asks):
            turn = number % 3
            for form in forms[turn:] + forms[:turn]:
                messages, name, schema, checker, room, failed = client._decision_request(
                    dict(person, thoughts=form == 'thought_and_word'), line, context)
                if form == 'neither':
                    schema = dict(schema, required=[f for f in schema['required'] if f != 'landed'],
                                  properties={k: v for k, v in schema['properties'].items() if k != 'landed'})
                    messages = [dict(messages[0], content=messages[0]['content'].replace('- ' + LANDED_RULE + chr(10), ''))] + messages[1:]
                began = time.monotonic()
                try:
                    client._structured(messages, name, schema, 'companion-intent', checker, temperature=0.7, max_tokens=room,
                                       failed=failed)
                    times[form].append(round(time.monotonic() - began, 2))
                except Player2Error as error:
                    faults.append('timing: ' + str(error)[:100])
        medians = {form: statistics.median(times[form]) if times[form] else None for form in forms}
        word_cost = None if None in (medians['word_only'], medians['neither']) else round(medians['word_only'] - medians['neither'], 2)
        thought_cost = (None if None in (medians['thought_and_word'], medians['neither'])
                        else round(medians['thought_and_word'] - medians['neither'], 2))
        check('the one word costs under a second a reply (same request three ways, turn about)',
              word_cost is not None and word_cost < 1.0,
              dict(medians=medians, the_word_costs=word_cost, the_thought_costs=thought_cost, all=times))
    finally:
        for controller in controllers:
            for pool in (controller.executor, controller.early_executor, controller.health_executor, controller.memory_executor):
                pool.shutdown(wait=True, cancel_futures=True)
            controller.close_memory()
        models = sorted({c.last_model for c in made if c.last_model})
        detail.update(checks=checks, models=models, faults=faults,
                      passed=sum(c['passed'] for c in checks), of=len(checks))
        (run / 'report.json').write_text(json.dumps(detail, indent=2, ensure_ascii=False), encoding='utf-8')
        print(f"\n{detail['passed']} of {detail['of']} passed. Model that answered: {', '.join(models) or 'none'}. "
              f"Faults: {len(faults)} {faults[:4]}\nReport: {run / 'report.json'}", flush=True)
    return 0 if checks and all(c['passed'] for c in checks) else 1


if __name__ == '__main__':
    sys.exit(main())
