"""Live check: two different people, given the same level-up and the same bag, choose differently.

No game is started. The options and the bag are the ones real engine clients reported in the
newest level-up and gear bot runs (local/player2-engine-runs); the two character sheets are
written here. Each is asked through the real Player2 app, and every answer goes through the
same code that makes the companion's picks legal.

  python tools/build_persona_check.py     # needs the Player2 app running; four requests
"""
from datetime import datetime, timezone
import copy
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'tests'))
from test_character_sheet import sheet  # noqa: E402
from kotor_player2.build import gear_line, legal_gear_changes, legal_level_choice, level_line, parse_choice  # noqa: E402
from kotor_player2.player2 import Player2Client  # noqa: E402
from kotor_player2.profile import validate_sheet  # noqa: E402

BLADE, PISTOL = 'g_w_shortswrd01', 'g_w_blstrpstl001'


def reported(kind, command):
    """The newest reply a real engine client gave to a console command in a bot run."""
    for run in sorted((ROOT / 'local/player2-engine-runs').glob('*-' + kind), reverse=True):
        log = run / 'transcript.jsonl'
        if not log.is_file():
            continue
        best = None
        for line in log.read_text(encoding='utf-8').splitlines():
            entry = json.loads(line)
            if entry.get('command') == command and entry['reply'].get('ok'):
                found = json.loads(''.join(entry['reply']['output']))
                if kind != 'gear' or len(found.get('bag', [])) >= 5:
                    best = best or found
        if best:
            return best, run.name
    raise RuntimeError('Run tools/level_up_bot_check.py and tools/gear_bot_check.py first.')


def medic():
    return sheet('Dessa')


def duellist():
    s = copy.deepcopy(sheet('Korrin'))
    s['identity'].update(age=44, homeworld='Onderon', occupation='Sword-master, lately a hired bodyguard',
                         appearance='Grey at the temples, a duelling scar across the jaw, plain travelling leathers.',
                         voice='Sparing and exact. "A blaster settles nothing. It only ends things."')
    s['history'].update(summary='Taught the blade at an Onderon war-school until the Mandalorians burned it.',
                        loss='His students, who held the gate so the children could leave.',
                        secret='He ran when the gate fell and has told everyone he was ordered to.')
    s['temperament'].update(humour='Almost none; a raised eyebrow is a joke.',
                            honesty='Blunt to the point of rudeness.',
                            temper='Cold. Goes quiet and very still.',
                            loyalty='To a given word, long after it stops being wise.')
    s['convictions'] = [dict(belief='A blade is the only honest weapon; a blaster kills without looking a man in the eye.', strength=5),
                        dict(belief='Skill is earned by the body, with practice, not bought or talked into being.', strength=4),
                        dict(belief='Armour makes a fighter slow and careless.', strength=3)]
    s['wants'] = [dict(want='Die better than he ran.', horizon='long'), dict(want='A proper blade again.', horizon='short')]
    s['needs'] = ['To be asked, not ordered.', 'To train every day.']
    s['limits'] = ['Will not shoot anyone in the back.']
    s['opening'] = 'He was hired to guard a passenger who is now dead, and the contract says he sees the survivors off the ship.'
    return validate_sheet(s)


def main():
    options, level_run = reported('levelup', 'cooplevelupoptions')
    gear, gear_run = reported('gear', 'coopgear')
    real = json.loads((ROOT / 'local/player2/profile.json').read_text(encoding='utf-8'))
    client = Player2Client(real['game_client_id'])
    checks, people = [], {}

    def check(name, passed, info=None):
        checks.append(dict(name=name, passed=bool(passed), detail=info))
        print(f"[{'PASS' if passed else 'FAIL'}] {name}: {json.dumps(info, ensure_ascii=False)[:700]}", flush=True)

    for who, written in (('medic', medic()), ('duellist', duellist())):
        profile = dict(name=written['identity']['name'], personality='', sheet=written, history=[], memories=[],
                       build=dict(class_name='scoundrel', gender='female', skill_priority=[]), actual_build=None)
        picked = client.choose_level(profile, options)
        choice, summary = legal_level_choice(options, picked)
        wanted = client.choose_gear(profile, gear)
        changes = legal_gear_changes(gear, wanted)
        people[who] = dict(choice=choice, theirs=summary['theirs'], level=level_line(summary), level_why=picked.get('why', ''),
                           asked_level={k: picked.get(k) for k in ('ability', 'skills', 'feats', 'powers')},
                           gear=gear_line(changes) if changes else 'kept what they had on', gear_why=wanted.get('why', ''),
                           asked_gear=wanted.get('changes'), wears={c['slot']: c['tpl'] for c in changes})
        check(f'{who}: a level-up of their own, legal', summary['theirs'] and sum(parse_choice(choice)['skills'].values()) >= 1,
              dict(took=people[who]['level'], why=people[who]['level_why']))
        check(f'{who}: an answer about equipment', isinstance(wanted.get('changes'), list),
              dict(did=people[who]['gear'], why=people[who]['gear_why']))
    a, b = people['medic'], people['duellist']
    check('the two take different things at the same level', a['choice'] != b['choice'], dict(medic=a['choice'], duellist=b['choice']))
    check('the two dress differently from the same bag', a['wears'] != b['wears'], dict(medic=a['gear'], duellist=b['gear']))
    check('the duellist, who holds that a blade is the only honest weapon, takes the blade and not the pistol',
          b['wears'].get(4) == BLADE and PISTOL not in b['wears'].values(), b['wears'])
    stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    out = ROOT / 'local/player2-engine-runs' / f'{stamp}-build-personas'
    out.mkdir(parents=True)
    passed = sum(1 for c in checks if c['passed'])
    (out / 'result.json').write_text(json.dumps(dict(level_options_from=level_run, gear_from=gear_run, people=people,
                                                     passed=passed, failed=len(checks) - passed, checks=checks),
                                                indent=1, ensure_ascii=False), encoding='utf-8')
    print(f'RESULT {passed} passed / {len(checks) - passed} failed -> {out}', flush=True)
    return 0 if passed == len(checks) else 1


if __name__ == '__main__':
    sys.exit(main())
