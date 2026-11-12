"""Live check with Player2: given an opening, do they speak first, as themselves?

No game is needed: this is the companion program and the Player2 app only. Two people written by an
earlier live check (one leaning light, one dark; written afresh if there are none) are each given
three openings, written into their record as the game's witness writes them, and the real controller
does the rest (the roll is fixed so that every opening is taken up):

  arrival:    they come to the Undercity with the player;
  overheard:  a Republic officer warns the player that the Sith are searching, and the player lies;
  silence:    nothing has been said between them for some minutes.

The model decides what they say and whether they say anything. Code says it in the game chat and
keeps it as said. A second, separate call reads each line: does it give the player something to
answer (a question, an opinion, a memory, a want, a jab), or does it mainly give instructions, a
warning or an offer of help? What the model wrote is printed so a person can judge.

  python tools/speak_first_live_check.py          # needs the Player2 app running
"""
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'tools'))
from inner_live_check import Here, STEER, verdict  # noqa: E402
from kotor_player2.controller import OPENING_COOLDOWN, SILENCE_SECONDS, Controller  # noqa: E402
from kotor_player2.persona import resolve_creation  # noqa: E402
from kotor_player2.player2 import Player2Client, Player2Error  # noqa: E402
from kotor_player2.profile import ProfileStore  # noqa: E402

BEFORE = [('arrival', 'Arrived at the Upper City on Taris.', 'saw'),
          ('fight', 'Fought two Sith Troopers at the Upper City on Taris. All of them went down. Kaela came out of it at 22 of 40 health.', 'saw')]
OPENINGS = dict(
    arrival=[('arrival', 'Arrived at the Undercity on Taris.', 'saw')],
    overheard=[('conversation', 'A Republic officer said: "The Sith are searching every apartment for survivors of the Endar Spire."', 'heard'),
               ('conversation', 'Kaela said: "[Lie] We are only refugees. We saw nothing."', 'heard')],
    silence=[])
VOICE = dict(type='object', additionalProperties=False, required=['verdict'], properties=dict(
    verdict=dict(type='string', enum=['starts_talk', 'gives_instructions'])))


def main():
    stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    run = ROOT / 'local/player2-engine-runs' / f'{stamp}-speakfirst-live'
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
            for label, entries in OPENINGS.items():
                store = person(lean, label)
                controller = Controller(run / f'{lean}-{label}', store, bridge=Here(), client_factory=factory)
                controllers.append(controller)
                controller._set(mode='player2')
                controller.chance = lambda: 0.0                       # every opening is taken up
                record = controller._memory()
                for kind, text, how in BEFORE:
                    record.append(kind, text, how=how, module='tar_m02ac')
                controller.tick()                                     # they are here: what follows is theirs to remark on
                quiet = SILENCE_SECONDS if label == 'silence' else OPENING_COOLDOWN
                controller.last_spoken = time.monotonic() - quiet - 1
                controller.last_silence = float('-inf') if label == 'silence' else time.monotonic()
                for kind, text, how in entries:
                    record.append(kind, text, how=how, module='tar_m02ac')
                began = time.monotonic()
                outcome = ''
                while time.monotonic() - began < 90:
                    controller.last_observe = 0
                    if label == 'overheard':
                        controller.heard_latest = (controller.heard_latest[0], float('-inf'))   # the talk is over
                    try:
                        controller.tick()
                    except Exception as error:
                        faults.append(f'{lean} {label}: {repr(error)[:140]}')
                        break
                    outcome = controller.snapshot()['last_action']
                    if not controller.pending and (outcome.startswith('They spoke first') or 'let it pass' in outcome
                                                   or 'did not say it' in outcome):
                        break
                    time.sleep(0.05)
                history = store.snapshot()['history']
                line = history[-1]['content'] if len(history) >= 2 and history[-2]['content'].startswith('[Nobody had spoken') else ''
                kept = [e['text'] for e in record.select(kinds=('said_self',))]
                row = dict(who=lean, name=store.snapshot()['name'], opening=label, line=line, outcome=outcome,
                           stage=history[-2]['content'] if line else '', kept='"' + line + '"' in kept if line else None,
                           seconds=round(time.monotonic() - began, 1))
                rows[(lean, label)] = row
                said.append(row)
                print(f"  [{lean}, {label}] ({row['seconds']} s) {outcome}\n      says: {line!r}", flush=True)

        answered = [row for row in said if row['outcome'].startswith('They spoke first') or 'let it pass' in row['outcome']]
        check('given an opening, they answered it every time (with a line or with silence)', len(answered) == len(said),
              {f'{r["who"]} {r["opening"]}': r['outcome'] for r in said})
        spoke = [row for row in said if row['line']]
        check('they spoke on at least four of the six openings', len(spoke) >= 4, dict(spoke=len(spoke), of=len(said)))
        check('what they said is short, kept as said, and marked as something they began',
              bool(spoke) and all(len(r['line']) <= 300 and r['kept'] and r['stage'].startswith('[Nobody had spoken to you. You spoke first')
                                  for r in spoke), [dict(who=r['who'], opening=r['opening'], chars=len(r['line']), kept=r['kept']) for r in spoke])
        voices = {}
        for row in spoke:
            try:
                row['voice'] = verdict(client, VOICE, (
                    'You are reading one line someone said, unasked, to the person they travel with. starts_talk: it '
                    'gives the other person something to answer: a question, an opinion of what just happened, a memory, '
                    'something they want, a jab. gives_instructions: it mainly tells the other person what to do, warns '
                    'them to be careful, or offers help.'),
                    'THE LINE: ' + row['line'])
            except Player2Error as error:
                faults.append('voice: ' + str(error)[:100])
                continue
            voices[f'{row["who"]} {row["opening"]}'] = row['voice']
        own = sum(v == 'starts_talk' for v in voices.values())
        check('at least half of what they said gives the player something to answer, and is not instructions',
              bool(voices) and own * 2 >= len(voices), dict(starts_talk=own, of=len(voices), **voices))
        alike = [label for label in OPENINGS if rows[('light', label)]['line'] and rows[('light', label)]['line'] == rows[('dark', label)]['line']]
        check('the two of them did not say the same thing', not alike and len(spoke) >= 2,
              {label: dict(light=rows[('light', label)]['line'][:90], dark=rows[('dark', label)]['line'][:90]) for label in OPENINGS})
        detail['on_the_lie_they_overheard'] = {lean: rows[(lean, 'overheard')]['line'] for lean in ('light', 'dark')}
        print('[seen, not judged] after overhearing the lie: ' + json.dumps(detail['on_the_lie_they_overheard'], ensure_ascii=False)[:500],
              flush=True)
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
