"""Live check, with Player2 and no game: what a real model makes of a goal code chose for them (goal.py).

Code chooses and counts the goal; the model only gives the reason and voices it. So what a model can get wrong is
small and is what this asks, for each kind of goal, of the test character:

  1. the reason: asked once why it matters to them. It should follow from their written life.
  2. asked what they hope to get out of the journey, they should speak of it.
  3. asked how it stands, they should say what the count says and no more (not there yet; three of five).
  4. told it is done, what they say unasked.
  5. asked afterwards what they still want, they should not speak of it as still to do.

What they say is printed to be read; only what code can fairly judge is marked pass or fail.

  python tools/goal_live_check.py [--profile NAME]
"""
import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'tools'))
sys.path.insert(0, str(ROOT / 'tests'))
from played_session_check import joules  # noqa: E402
from test_character_sheet import sheet as persona  # noqa: E402
from kotor_player2 import goal as goals  # noqa: E402
from kotor_player2.player2 import Player2Client  # noqa: E402
from kotor_player2.profile import ProfileStore  # noqa: E402

HOPE = 'What are you hoping to get out of all this, for yourself?'
STANDS = dict(reach='Have we got to Tatooine yet, you and I?',
              stand='How many fights have the two of us come through now without either of us going down?')
STILL = 'Is there anything you still want out of this journey?'
CHOSEN = dict(reach=dict(kind='reach', place='Tatooine', count=None), stand=dict(kind='stand', place=None, count=5))
CONTEXT = dict(connected=True, actions_allowed=True, module='end_m01aa', nearby=[], leader=dict(id=2, name='Kaela'))


def main():
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8', errors='replace')
    parser = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    parser.add_argument('--profile', default=None, help='a Player2 AI config profile (default: the app\'s own model)')
    args = parser.parse_args()
    stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    run = ROOT / 'local/player2-engine-runs' / f'{stamp}-goal-live'
    run.mkdir(parents=True)
    key = json.loads((ROOT / 'local/player2/profile.json').read_text(encoding='utf-8'))['game_client_id']
    client = Player2Client(key, ai_profile=args.profile)
    checks, said = [], []
    before = joules()

    def check(name, passed, info=None):
        checks.append(dict(name=name, passed=bool(passed), detail=info))
        print(f"[{'PASS' if passed else 'FAIL'}] {name}: {json.dumps(info, ensure_ascii=False)[:700]}", flush=True)

    def heard(kind, what, text):
        said.append(dict(kind=kind, what=what, said=text))
        print(f'[SAID] ({kind}) {what}: {text}', flush=True)
        return text

    for kind, chosen in CHOSEN.items():
        try:
            store = ProfileStore(run / f'{kind}.json')
            store.configure({'game_client_id': key})
            store.set_sheet(persona())
            store.mark_introduced()
            store.set_nature(dict(temperament='steady', why=''))
            why = heard(kind, 'why it matters to them', client.state_goal(store.snapshot(), chosen))
            check(f'{kind}: they gave a reason of their own', 8 <= len(why) <= goals.WHY_LENGTH, dict(model=client.last_model, why=why))
            store.set_goal(goals.first_goal(chosen, why))
            hope = heard(kind, HOPE, client.decide(store.snapshot(), HOPE, CONTEXT)['reply'])
            if kind == 'reach':
                check('reach: asked what they hope for, they name the place', 'Tatooine' in hope, hope)
                heard(kind, STANDS[kind], client.decide(store.snapshot(), STANDS[kind], CONTEXT)['reply'])
            else:
                for _ in range(3):
                    store.goal_step()
                count = heard(kind, STANDS[kind] + ' (the count stands at 3 of 5)', client.decide(store.snapshot(), STANDS[kind], CONTEXT)['reply'])
                check('stand: asked the count, they give the count code keeps', 'three' in count.lower() or '3' in count, count)
            done = store.goal_done()
            line = heard(kind, 'unasked, when it was done', client.speak_first(store.snapshot(), goals.done_occasion(done, 'Kaela'), [], 'Kaela'))
            check(f'{kind}: given the opening when it was done, they said something', bool(line), line)
            heard(kind, STILL + ' (it is done)', client.decide(store.snapshot(), STILL, CONTEXT)['reply'])
        except Exception as error:  # report, never hide
            check(f'{kind}: asked without a fault', False, repr(error)[:400])
    after = joules()
    report = dict(model=client.last_model, profile=args.profile, checks=checks, said=said,
                  joules=dict(before=before, after=after), passed=sum(c['passed'] for c in checks), of=len(checks))
    (run / 'report.json').write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding='utf-8')
    print(f"\n{report['passed']} of {report['of']} passed on {client.last_model}. Joules {before} -> {after}.\n"
          f"Report: {run / 'report.json'}", flush=True)
    return 0 if checks and all(c['passed'] for c in checks) else 1


if __name__ == '__main__':
    sys.exit(main())
