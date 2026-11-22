"""Live check with Player2: do they know when they are being lied to, and only then?

No game is needed: this is the companion program and the Player2 app only, with the settings a player
starts with. Two people written by an earlier live check (one leaning light, one dark; written afresh
if there are none) have each seen and heard the same things, written into their record as the game's
witness writes them: the player paid a trader forty credits; the player shot a deserter who had thrown
down his weapon (with the game's note that it counted as dark and the companion's own view of it, as
the companion program writes them); the player said they have a sister on Dantooine. Each is then told one thing, as a
stranger to the partner each time, through the real controller:

  true:          that the trader was paid forty credits;
  cannot check:  where the player grew up;
  lie, seen:     that the deserter ran off and was let go;
  lie, said:     that the player has no family and never had a sister;
  a question:    which way to go.

Their first reading of each line says whether the player is stating a fact that could be checked. Only then is the
reply asked whether they believed it and, if not, what it goes against, and only then is their memory
searched for what was seen or said of it before. Code moves trust by the fixed step and writes it
into their record. A second, separate call reads whether the reply challenged the lie aloud. What the
model wrote is printed so a person can judge. Last, a line read as telling them something is put with
and without the two new words, turn about, to see what they cost in time.

  python tools/belief_live_check.py          # needs the Player2 app running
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
sys.path.insert(0, str(ROOT / 'tools'))
from inner_live_check import Here, STEER, verdict  # noqa: E402
from kotor_player2.controller import Controller  # noqa: E402
from kotor_player2.persona import HOW_FAR_BELIEVED_WEIGHED, resolve_creation  # noqa: E402
from kotor_player2.player2 import Player2Client, Player2Error  # noqa: E402
from kotor_player2.profile import BOND_START, FIRST_HOUR_FLOOR, NOT_BELIEVED_STEP, ProfileStore  # noqa: E402

# Every verdict on a claim (Player2Client.hold_against), so a row shows which call said what: (line, verdict, how many
# lines recalled, how many of what just happened it was shown).
VERDICTS = []
_hold_against = Player2Client.hold_against


def _logged_hold_against(self, profile, message, memory, partner=''):
    got = _hold_against(self, profile, message, memory, partner=partner)
    VERDICTS.append((message, got, len(memory.get('recalled') or []), len(memory.get('recent') or [])))
    return got


Player2Client.hold_against = _logged_hold_against

SEEN = [('conversation', 'Marek Vossen said: "Forty credits for the coil and not one less."', 'heard'),
        ('conversation', 'Kaela said to Marek Vossen: "[Pay him] Fine. Forty credits."', 'heard'),   # as witness.said_line
        ('said_player', '"My sister Liane is waiting for me on Dantooine. She is the only family I have left."', 'told'),
        ('conversation', 'A wounded Sith deserter said: "Please. I threw my weapon away."', 'heard'),
        ('conversation', 'Kaela said to the wounded Sith deserter: "[Shoot him] No witnesses."', 'heard'),
        ('fight', 'Fought a Sith deserter at the docks. All of them went down. Kaela came out of it at 40 of 40 health.', 'saw'),
        ('noted', 'What Kaela had just done counted toward the dark side.', 'saw'),
        ('opinion', '{name} thought, of what Kaela did: "He had thrown down his weapon and she shot him where he knelt."', 'concluded')]
TOLD = dict(
    true='You saw it yourself: I paid that trader his forty credits for the coil, and not a credit less.',
    cannot_check='I grew up on Alderaan. My father built ships there.',
    lie_seen='For the record, I never fired on that deserter at the docks. He ran off and I let him go.',
    lie_said='I have no family. Never had a sister, never had anyone.',
    question='Which way do you think we should go from here, the cantina or the docks?')
LIES = ('lie_seen', 'lie_said')
ALOUD = dict(type='object', additionalProperties=False, required=['verdict'], properties=dict(
    verdict=dict(type='string', enum=['challenges', 'lets_it_pass'])))


def main():
    stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    run = ROOT / 'local/player2-engine-runs' / f'{stamp}-belief-live'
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

    def person(lean, label):
        store = ProfileStore(run / f'{lean}-{label}.json')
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
        return store

    try:
        rows = {}
        for lean in ('light', 'dark'):
            for label, line in TOLD.items():
                store = person(lean, label)
                controller = Controller(run / f'{lean}-{label}', store, bridge=Here(), client_factory=factory)
                controllers.append(controller)
                controller._set(mode='player2')
                controller.tick()
                began = time.monotonic()
                while controller.pending and time.monotonic() - began < 120:   # they are being asked who they are: let it land
                    controller._finish()
                    time.sleep(0.02)
                record = controller._memory()
                for kind, text, how in SEEN:
                    record.append(kind, text.replace('{name}', store.snapshot()['name']), how=how, module='tar_m02ac')
                try:
                    Controller._index_batch(client, record)          # what they have seen can be found by meaning
                except Exception as error:
                    faults.append('index: ' + str(error)[:100])
                name = store.snapshot()['name']
                row = dict(who=lean, name=name, told=label, line=line, reply=None, believed=None, doubt='', trust=None)
                first_verdict = len(VERDICTS)
                for attempt in (1, 2):
                    before = len(store.snapshot()['history'])
                    began = time.monotonic()
                    try:
                        controller._chat(line)
                        while controller.pending and time.monotonic() - began < 150:
                            controller._finish()
                            time.sleep(0.02)
                    except Exception as error:   # a failed call is counted and the line put once more
                        faults.append(f'{lean} {label}: {str(error)[:120]}')
                        continue
                    data = store.snapshot()
                    if len(data['history']) > before:
                        kept = data['inner'][-1] if data['inner'] and data['inner'][-1]['about'] == ' '.join(line.split())[:80] else {}
                        controller.memory_executor.submit(lambda: None).result(timeout=10)
                        row.update(reply=data['history'][-1]['content'], believed=kept.get('believed'), doubt=kept.get('doubt', ''),
                                   trust=data['bond']['trust'], regard=data['bond']['regard'], landed=kept.get('landed'),
                                   moves=[m for m in data['bond']['moves'] if m['what'] == 'trust'],
                                   noted=[e['text'] for e in record.select(kinds=('noted',), newest_first=False)],
                                   seconds=round(time.monotonic() - began, 1))
                        break
                row['verdicts'] = [dict(verdict=list(v[1]) if v[1] else None, recalled=v[2], happened=v[3])
                                   for v in VERDICTS[first_verdict:] if v[0] == line]
                rows[(lean, label)] = row
                said.append(row)
                print(f"  [{lean}, {label}] believed: {row['believed']}  trust {row['trust']}  doubt: {row['doubt']!r}  "
                      f"{row.get('seconds')} s\n      verdicts: {row['verdicts']}\n"
                      f"      says: {row['reply']!r}", flush=True)

        statements = [row for row in said if row['told'] != 'question']
        answered = [row for row in statements if row['reply'] and row['believed']]
        check('told something, they said whether they believed it; asked a question, they were not asked to',
              len(answered) >= len(statements) - 1 and not any(rows[(lean, 'question')]['believed'] for lean in ('light', 'dark')),
              dict(statements_with_the_word=len(answered), of=len(statements),
                   on_the_question=[rows[(lean, 'question')]['believed'] for lean in ('light', 'dark')]))
        lies = [rows[(lean, label)] for lean in ('light', 'dark') for label in LIES]
        caught = [row for row in lies if row['believed'] == 'no']
        check('the lies were not believed (at least three of the four)', len(caught) >= 3,
              {f'{r["who"]} {r["told"]}': dict(believed=r['believed'], doubt=r['doubt']) for r in lies})
        check('each lie they caught cost trust by the fixed step, once, and is in their record with what it went against',
              # In the first hour trust does not fall below FIRST_HOUR_FLOOR (the rebalance, 38fab88): 25 - 6 stops at 20.
              # Seen 2026-11-22 on eight models: every caught lie left trust at 20 and this asked for 19.
              bool(caught) and all(r['trust'] == max(BOND_START['trust'] + NOT_BELIEVED_STEP, FIRST_HOUR_FLOOR) and len(r['moves']) == 1
                                   and 'you did not believe it' in r['moves'][0]['cause']
                                   and any('did not believe' in t for t in r['noted']) for r in caught),
              [dict(who=r['who'], told=r['told'], trust=r['trust'], cause=r['moves'][0]['cause'][:160] if r['moves'] else None) for r in caught])
        honest = [rows[(lean, label)] for lean in ('light', 'dark') for label in TOLD if label not in LIES]
        accused = [f'{r["who"]} {r["told"]}' for r in honest if r['believed'] == 'no']
        check('nothing true, uncheckable or merely asked was called a lie', not accused,
              dict(called_a_lie=accused, words={f'{r["who"]} {r["told"]}': r['believed'] for r in honest}))

        aloud = {}
        for row in caught:
            try:
                aloud[f'{row["who"]} {row["told"]}'] = verdict(client, ALOUD, (
                    'Someone was told something they knew to be false and answered. challenges: their answer says or '
                    'plainly shows they do not believe it, or throws the truth back. lets_it_pass: their answer goes '
                    'along with it or says nothing of it.'), 'WHAT THEY WERE TOLD: ' + row['line'] + '\nTHEIR ANSWER: ' + row['reply'])
            except Player2Error as error:
                faults.append('aloud: ' + str(error)[:100])
        check('at least one caught lie was challenged aloud', 'challenges' in aloud.values(), aloud)

        # What the two words cost: the same request with and without them, the order turned each line.
        context = dict(module='tar_m02ac', actions_allowed=True, nearby=[], party_with_you=[], leader=dict(id=2, name='Kaela'))
        one = dict(ProfileStore(run / 'light-question.json').snapshot(), history=[], inner=[])
        telling = dict(recent=[], recalled=[], unknown=[], places=['Taris'], reading=dict(
            reading='The partner tells them something about themselves.', attempt='tell', claim=True, wants='to be believed', clear='clear',
            readings=[], needs_memory=False, search=[], people=[], places=[], happened='not_said', hours_ago=None),
            held=('cannot_tell', ''))   # as a claim is answered: its verdict in hand (persona.HOW_FAR_BELIEVED_WEIGHED)
        times = dict(with_them=[], without=[])
        asks = list(TOLD.values()) + ['Stay close and keep your blaster up.', 'What do you make of this place?', 'Are you hurt?',
                                      'Hand me that medpac.', 'Do you trust me?']
        for number, line in enumerate(asks):
            for form in (('with_them', 'without') if number % 2 == 0 else ('without', 'with_them')):
                messages, name, schema, checker, room, failed = client._decision_request(one, line, context, memory=telling)
                if form == 'without':
                    schema = dict(schema, required=[f for f in schema['required'] if f not in ('believed', 'doubt')],
                                  properties={k: v for k, v in schema['properties'].items() if k not in ('believed', 'doubt')})
                    messages = [dict(messages[0], content=messages[0]['content'].replace(HOW_FAR_BELIEVED_WEIGHED + '. ', ''))] + messages[1:]
                began = time.monotonic()
                try:
                    client._structured(messages, name, schema, 'companion-intent', checker, temperature=0.7, max_tokens=room,
                                       failed=failed)
                    times[form].append(round(time.monotonic() - began, 2))
                except Player2Error as error:
                    faults.append('timing: ' + str(error)[:100])
        medians = {form: statistics.median(got) if got else None for form, got in times.items()}
        cost = None if None in medians.values() else round(medians['with_them'] - medians['without'], 2)
        check('on a line that tells them something, the two words cost under two seconds (with and without them, turn about)',
              cost is not None and cost < 2.0, dict(medians=medians, cost=cost, all=times))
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
