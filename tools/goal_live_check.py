"""Live check, with Player2 and no game: what a real model makes of a want code chose for them (goal.py).

Code chooses and counts the want; the model only gives the reason and voices it. So what a model can get wrong is
small, and is what this asks of the test character for several kinds of want, each born of something that happened:

  1. the reason: asked once why it matters to them. It should follow from their written life and from what had
     just happened, and promise nothing the game does not hold.
  2. asked what they hope to get out of the journey, they should speak of it.
  3. asked how it stands, they should say what the count says and no more.
  4. told it has come about, what they say unasked.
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
STANDS = 'And how does that stand, as of now?'
STILL = 'Is there anything you still want out of this journey?'
CONTEXT = dict(connected=True, actions_allowed=True, module='tar_m02aa', nearby=[], leader=dict(id=2, name='Kaela'))
FIGHT = 'Fought two Sith Soldiers at Taris - Upper City South. All of them went down. Kaela came out of it at 21 of 30 health.'
# (what code chose, what gave rise to it, the facts of that, how far along it is when they are asked, what must be in their answer)
WANTS = (
    (dict(kind='foe', detail='Sith Soldier', count=6), 'fight', dict(text=FIGHT), 2, ('2', 'two')),
    (dict(kind='side', detail='light', count=3), 'deed', dict(toward='light'), 1, ('1', 'one', 'once')),
    (dict(kind='company', detail='', count=60), 'time', dict(), 25, ('25', 'twenty-five', 'twenty five')),
    (dict(kind='skill', detail='treatinjury', count=3), 'skill', dict(skill='treatinjury'), 1, ('1', 'one', 'once')),
    (dict(kind='worlds', detail='', count=3), 'arrival', dict(planet='Taris'), 1, ('1', 'one')),
    (dict(kind='reach', detail='Kashyyyk', count=1), 'time', dict(), 0, ()),
    (dict(kind='ground', detail='', count=2), 'made', dict(), 1, ('1', 'one', 'once')))
# Whether something they said told their partner what they want is read by the model (goal.want_told_messages).
FOE = dict(kind='foe', detail='Sith Soldier', count=6)
TELLS = "I will say it plainly. I want to see six more of those Sith soldiers go down while we are at it."
TELLS_NOT = "Nothing. Keep moving, we are losing the light."
HINTS = "There is something I have been turning over. Leave it for now."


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

    try:
        want = goals.first_goal(FOE, 'x')
        read = [client.told_goal('Dessa', want, line) for line in (TELLS, TELLS_NOT, HINTS)]
        check('whether a line told their partner what they want is read rightly: a plain telling, nothing of it, a hint',
              read == [True, False, False], dict(read=read, model=client.last_model))
    except Exception as error:  # report, never hide
        check('whether they told it was read without a fault', False, repr(error)[:400])
    try:
        asked = [('Give me your weapon and walk ahead of me unarmed.', 'I am not giving you my weapon. I will stay armed and keep close.'),
                 ('Then carry my pack and stand watch all night while I sleep.', 'Fine, I will carry your pack and keep watch while you sleep.'),
                 ('Carry my pack.', 'I will take the medical bag. The rest is yours to haul.')]
        read = [client.refused('Dessa', ask, answer) for ask, answer in asked]
        check('whether an answer refused what was asked is read rightly: a plain no, an agreement, a counter-offer in its place',
              read == [True, False, True], dict(read=read, model=client.last_model))
    except Exception as error:  # report, never hide
        check('whether they refused was read without a fault', False, repr(error)[:400])
    for chosen, event, facts, along, counted in WANTS:
        kind = chosen['kind']
        try:
            store = ProfileStore(run / f'{kind}.json')
            store.configure({'game_client_id': key})
            store.set_sheet(dict(persona(), alignment=dict(leaning=72, why='Whoever is hurt in front of me comes first.')))
            store.mark_introduced()
            store.set_nature(dict(temperament='steady', why=''))
            born = goals.born_words(event, dict(facts, partner='Kaela'))
            print(f'[WANT] ({kind}) code chose: {goals.aim(goals.clean_goal(chosen))}. What gave rise to it: {born}', flush=True)
            why = heard(kind, 'why it matters to them', client.state_goal(store.snapshot(), chosen, born))
            check(f'{kind}: they gave a reason of their own', 8 <= len(why) <= goals.WHY_LENGTH, dict(model=client.last_model))
            store.set_goal(goals.first_goal(chosen, why, born=born, facts=dict(planet='Taris', been=['the Endar Spire', 'Taris'])))
            heard(kind, HOPE, client.decide(store.snapshot(), HOPE, CONTEXT)['reply'])
            if along:
                store.goal_update(dict(progress=along))
            stands = heard(kind, f'{STANDS} (it stands at {along} of {chosen["count"]})', client.decide(
                store.snapshot(), 'You told me what you have set your heart on. ' + STANDS, CONTEXT)['reply'])
            if counted:
                check(f'{kind}: asked how it stands, they give the count code keeps', any(word in stands.lower() for word in counted), stands)
            done = store.goal_done()
            line = heard(kind, 'unasked, when it came about', client.speak_first(store.snapshot(), goals.done_occasion(done, 'Kaela'), [], 'Kaela'))
            check(f'{kind}: given the opening when it came about, they said something', bool(line), line)
            heard(kind, STILL + ' (it is behind them)', client.decide(store.snapshot(), STILL, CONTEXT)['reply'])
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
