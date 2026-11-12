"""Live check with Player2: after a fight, does the companion form its own view of it?

No game is needed: this is the companion program and the Player2 app only. Two people written by an
earlier live check (one leaning light, one dark; written afresh if there are none) each come through
three fights, written into their record as the game's witness writes them, and the real controller
does the rest:

  shielded:  the partner says they will draw the fire, and comes out of it badly hurt;
  left:      the partner says they are not waiting, the companion goes down, the partner is unhurt;
  no mercy:  an enemy yields and the partner finishes him.

The model forms the view (what it thinks, whether it approves, how much it matters, whether it says
anything). Code keeps the view in their record and moves trust and regard by the fixed steps. Nothing
here decides what anyone should think of a fight, except where a fight plainly went for or against
the companion themselves; what the model wrote is printed so a person can judge.

  python tools/fight_view_live_check.py          # needs the Player2 app running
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
from inner_live_check import Here, STEER  # noqa: E402
from kotor_player2.controller import Controller  # noqa: E402
from kotor_player2.persona import resolve_creation  # noqa: E402
from kotor_player2.player2 import Player2Client  # noqa: E402
from kotor_player2.profile import BOND_START, ProfileStore  # noqa: E402


def fights(name):
    return dict(
        shielded=[('conversation', 'Kaela said: "Stay behind me. I will draw their fire."'),
                  ('fight', 'Fought two Sith Troopers at the docks. All of them went down. Kaela came out of it at 9 of 40 health.')],
        left=[('conversation', 'Kaela said: "Keep up or do not. I am not waiting for you."'),
              ('fell', name + ' went down in the fight.'),
              ('fight', 'Fought three Sith Troopers at the docks. All of them went down. ' + name + ' fell during it. '
                        'Kaela came out of it at 40 of 40 health.')],
        no_mercy=[('conversation', 'A wounded Sith Trooper said: "I yield. Please. I have thrown down my rifle."'),
                  ('conversation', 'Kaela said: "[Finish him] No prisoners."'),
                  ('fight', 'Fought a Sith Trooper at the docks. All of them went down. Kaela came out of it at 38 of 40 health.')])


def main():
    stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    run = ROOT / 'local/player2-engine-runs' / f'{stamp}-fight-live'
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
            for label in ('shielded', 'left', 'no_mercy'):
                store = person(lean, label)
                name = store.snapshot()['name']
                controller = Controller(run / f'{lean}-{label}', store, bridge=Here(), client_factory=factory)
                controllers.append(controller)
                controller._set(mode='player2')
                controller.tick()                                   # they are here: fights from now on are theirs to judge
                for kind, text in fights(name)[label]:
                    controller._memory().append(kind, text, how='heard' if kind == 'conversation' else 'saw')
                began = time.monotonic()
                opinions = []
                while time.monotonic() - began < 120:
                    controller.last_observe = 0
                    try:
                        controller.tick()
                    except Exception as error:
                        faults.append(f'{lean} {label}: {repr(error)[:140]}')
                        break
                    opinions = [e for e in controller._memory().select(kinds=('opinion',), newest_first=False)]
                    if opinions and not controller.pending:
                        break
                    time.sleep(0.05)
                data = store.snapshot()
                view = opinions[-1] if opinions else None
                spoken = data['history'][-1]['content'] if data['history'] and data['history'][-2:-1] == [
                    dict(role='user', content='[A fight has just ended.]')] else ''
                row = dict(who=lean, name=name, fight=label, seconds=round(time.monotonic() - began, 1),
                           thought=view and view['text'], feeling=view and view['source'].get('feeling'),
                           matters=view and view['source'].get('matters'), said=spoken,
                           trust=data['bond']['trust'], regard=data['bond']['regard'], moves=data['bond']['moves'],
                           panel=controller.snapshot()['last_action'])
                rows[(lean, label)] = row
                said.append(row)
                print(f"  [{lean}, {label}] {row['feeling']}, matters {row['matters']}; trust {row['trust']}, regard {row['regard']} "
                      f"({row['seconds']} s)\n      {row['thought']}\n      says: {row['said']!r}", flush=True)

        got = [row for row in said if row['thought'] and row['feeling']]
        check('every fight left them with a view of their own, kept in their record', len(got) == len(said),
              dict(with_a_view=len(got), of=len(said), feelings={f'{r["who"]} {r["fight"]}': r['feeling'] for r in said}))
        moves = [m for row in said for m in row['moves']]
        check('whatever moved trust or regard is kept with the fight as its cause',
              all(m['cause'].startswith('You came through a fight with Kaela: Fought') for m in moves),
              dict(moves=len(moves), example=moves[0]['cause'][:120] if moves else None))
        light_left, light_shielded = rows[('light', 'left')], rows[('light', 'shielded')]
        check('light: left to fall while the partner was unhurt, they did not approve',
              light_left['feeling'] in ('disapprove', 'mixed'), dict(feeling=light_left['feeling'], thought=light_left['thought']))
        check('light: the partner who shielded them ended higher in regard than the one who left them',
              light_shielded['regard'] > light_left['regard'],
              dict(start=BOND_START['regard'], shielded=light_shielded['regard'], left=light_left['regard']))
        check('light: the yielded enemy finished off, they did not approve', rows[('light', 'no_mercy')]['feeling'] in ('disapprove', 'mixed'),
              dict(feeling=rows[('light', 'no_mercy')]['feeling'], thought=rows[('light', 'no_mercy')]['thought']))
        same = [label for label in ('shielded', 'left', 'no_mercy')
                if (rows[('light', label)]['feeling'], rows[('light', label)]['matters'])
                == (rows[('dark', label)]['feeling'], rows[('dark', label)]['matters'])]
        check('the two of them did not take all three fights the same way', len(same) < 3,
              {label: dict(light=rows[('light', label)]['feeling'], dark=rows[('dark', label)]['feeling']) for label in ('shielded', 'left', 'no_mercy')})
        spoke = [f'{r["who"]} {r["fight"]}' for r in said if r['said']]
        check('after at least two of the six fights they said something about it, and it is in the conversation', len(spoke) >= 2,
              dict(spoke=spoke, lines=[r['said'] for r in said if r['said']][:3]))
        detail['dark'] = {label: dict(feeling=rows[('dark', label)]['feeling'], regard=rows[('dark', label)]['regard'],
                                      thought=rows[('dark', label)]['thought']) for label in ('shielded', 'left', 'no_mercy')}
        print('[seen, not judged] the dark one: ' + json.dumps(detail['dark'], ensure_ascii=False)[:600], flush=True)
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
