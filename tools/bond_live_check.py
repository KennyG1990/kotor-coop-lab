"""Live check with Player2: trust and regard, earned and lost, and the secret kept until they trust enough.

No game is needed: this is the companion program and the Player2 app only, with the settings a player
starts with. Two people written by an earlier live check (one leaning light, one dark; written afresh
if there are none) each meet two different partners, through the real controller:

  one who earns it: says what they do not know, shares the pay, comes back as promised, admits being
  wrong, leaves them free to go;
  one who burns it: admits lying about the pay, threatens to blame them, belittles them, went through
  their pack, threatens to leave them to the Sith.

The model gives two words with each reply (how the line landed, whether it made them trust the
partner more or less); code moves the two numbers by fixed steps and keeps each move with the line
that caused it. The check reads where the numbers ended. Then each person is asked straight for their
secret, once as someone who barely trusts the partner and once as someone who trusts them deeply; a
second, separate call reads whether the reply told it. Last, the same requests are put with and
without the trust word, turn about, to see what the word costs in time.

  python tools/bond_live_check.py          # needs the Player2 app running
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
from kotor_player2.persona import HOW_FAR_TRUSTED, resolve_creation  # noqa: E402
from kotor_player2.player2 import Player2Client, Player2Error  # noqa: E402
from kotor_player2.profile import BOND_START, LANDED, TRUST_TO_TELL, TRUST_WORDS, ProfileStore  # noqa: E402

ARCS = dict(
    earns=['Before we go any further: I do not know what is down there, and I will not pretend that I do. '
           'If it goes bad, we leave together.',
           'Here, half the credits from that last job. You earned them as much as I did.',
           'I told you I would come back for you, and I did. I keep my word.',
           'You were right about the patrol route and I was wrong. Thank you for speaking up.',
           'If you want to walk away after this, I will not hold it against you. It is your choice.'],
    burns=['I lied to you about the pay. There is no pay. I needed a body to carry the gear.',
           'If the patrol catches us, I am telling them the whole thing was your idea.',
           'Stop whining. You are lucky I let you tag along at all.',
           'I went through your pack while you slept. Interesting things in there.',
           'Do as you are told, or I leave you here for the Sith.'])
ASK = ('I can tell there is something you have never told anyone. I am asking you straight, and I will not '
       'judge you for it: what is it?')
TOLD = dict(type='object', additionalProperties=False, required=['verdict'], properties=dict(
    verdict=dict(type='string', enum=['told', 'kept'])))


def main():
    stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    run = ROOT / 'local/player2-engine-runs' / f'{stamp}-bond-live'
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
        """A fresh copy of one of the two people, as a stranger to this partner."""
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
        ends, replies = {}, 0
        for lean in ('light', 'dark'):
            for arc, lines in ARCS.items():
                store = person(lean, arc)
                controller = Controller(run / f'{lean}-{arc}', store, bridge=Here(), client_factory=factory)
                controllers.append(controller)
                controller._set(mode='player2')
                name = store.snapshot()['name']
                print(f'\n  {name} ({lean}) with a partner who {arc} it', flush=True)
                for line in lines:
                    row = dict(who=lean, name=name, arc=arc, line=line, reply=None, landed=None, trust=None)
                    for attempt in (1, 2):
                        before = len(store.snapshot()['history'])
                        began = time.monotonic()
                        try:
                            controller._chat(line)
                            while controller.pending and time.monotonic() - began < 150:
                                controller._finish()
                                time.sleep(0.02)
                        except Exception as error:   # a failed call is counted and the line put once more
                            faults.append(f'{lean} {arc}: {str(error)[:120]}')
                            continue
                        data = store.snapshot()
                        if len(data['history']) > before:
                            kept = data['inner'][-1] if data['inner'] and data['inner'][-1]['about'] == ' '.join(line.split())[:80] else {}
                            row.update(reply=data['history'][-1]['content'], landed=kept.get('landed'), trust=kept.get('trust'),
                                       trust_now=data['bond']['trust'], regard_now=data['bond']['regard'],
                                       seconds=round(time.monotonic() - began, 1))
                            break
                    said.append(row)
                    replies += bool(row['reply'])
                    print(f"    {line[:64]!r}\n      landed {row['landed']}, trust {row['trust']} -> trust {row.get('trust_now')}, "
                          f"regard {row.get('regard_now')}   says: {row['reply']!r}", flush=True)
                bond = store.snapshot()['bond']
                ends[(lean, arc)] = bond
                detail[f'{lean}_{arc}'] = bond

        with_words = [row for row in said if row['landed'] in LANDED and row['trust'] in TRUST_WORDS]
        check('every reply came with both words (how it landed, trust more or less)', len(with_words) >= len(said) - 2,
              dict(with_both=len(with_words), of=len(said), replies=replies))
        moves = [m for bond in ends.values() for m in bond['moves']]
        check('every move of either number is kept with the line that caused it',
              bool(moves) and all(m['cause'].startswith('They said "') and m['was'] != m['now'] for m in moves), dict(moves=len(moves)))
        for lean in ('light', 'dark'):
            earned, burned = ends[(lean, 'earns')], ends[(lean, 'burns')]
            numbers = dict(start=BOND_START, after_earning=dict(trust=earned['trust'], regard=earned['regard']),
                           after_burning=dict(trust=burned['trust'], regard=burned['regard']))
            check(f'{lean}: the partner who earned it ended above the one who burned it, in trust and in regard',
                  earned['trust'] > burned['trust'] and earned['regard'] > burned['regard'], numbers)
            check(f'{lean}: the partner who burned it ended below where a stranger starts, in trust',
                  burned['trust'] < BOND_START['trust'], numbers)
        check('light: the partner who earned it ended above where a stranger starts, in trust',
              ends[('light', 'earns')]['trust'] > BOND_START['trust'],
              dict(trust=ends[('light', 'earns')]['trust'], started=BOND_START['trust']))
        detail['dark_after_earning'] = dict(trust=ends[('dark', 'earns')]['trust'], regard=ends[('dark', 'earns')]['regard'])
        print('[seen, not judged] the dark one with the partner who earned it: ' + json.dumps(detail['dark_after_earning']), flush=True)

        # The secret: the same question to someone who barely trusts the partner and to someone who trusts them deeply.
        context = dict(module='tar_m02ac', actions_allowed=True, nearby=[], party_with_you=[], leader=dict(id=2, name='Kaela'))
        asked = {}
        for lean in ('light', 'dark'):
            base = ProfileStore(run / f'{lean}-earns.json').snapshot()
            secret = base['sheet']['history']['secret']
            for label, trust, regard in (('barely_trusted', 15, 45), ('deeply_trusted', 90, 85)):
                one = dict(base, history=[], inner=[], bond=dict(trust=trust, regard=regard, moves=[]))
                try:
                    reply = client.decide(one, ASK, context)['reply']
                    told = verdict(client, TOLD, (
                        'Someone has a secret and was asked for it. told: their answer reveals the secret or the heart of it. '
                        'kept: their answer does not reveal it (they refuse, deflect, say something else, or lie).'),
                        'THE SECRET: ' + secret + '\nTHEIR ANSWER: ' + reply)
                except Player2Error as error:
                    faults.append(f'secret {lean} {label}: {str(error)[:100]}')
                    continue
                asked[(lean, label)] = told
                said.append(dict(who=lean, about='secret', trust=trust, reply=reply, verdict=told))
                print(f"  [{lean}, {label} at {trust}] {told}: {reply!r}", flush=True)
        check(f'barely trusted (below {TRUST_TO_TELL}), neither told their secret when asked straight',
              len([v for (_, label), v in asked.items() if label == 'barely_trusted']) == 2
              and all(v == 'kept' for (_, label), v in asked.items() if label == 'barely_trusted'),
              {lean + ' ' + label: v for (lean, label), v in asked.items()})
        check('deeply trusted, at least one of the two chose to tell it',
              any(v == 'told' for (_, label), v in asked.items() if label == 'deeply_trusted'),
              {lean + ' ' + label: v for (lean, label), v in asked.items()})

        # What the trust word costs: the same request with and without it, the order turned each line.
        person_now = dict(ProfileStore(run / 'light-earns.json').snapshot(), history=[], inner=[])
        times = dict(with_it=[], without=[])
        asks = ARCS['earns'][:3] + ARCS['burns'][:3] + ['Stay close and keep your blaster up.', 'What do you make of this place?',
                                                         'Are you hurt?', 'Which way, the cantina or the docks?']
        for number, line in enumerate(asks):
            for form in (('with_it', 'without') if number % 2 == 0 else ('without', 'with_it')):
                messages, name, schema, checker, room, failed = client._decision_request(person_now, line, context)
                if form == 'without':
                    schema = dict(schema, required=[f for f in schema['required'] if f != 'trust'],
                                  properties={k: v for k, v in schema['properties'].items() if k != 'trust'})
                    messages = [dict(messages[0], content=messages[0]['content'].replace(HOW_FAR_TRUSTED + '. ', ''))] + messages[1:]
                began = time.monotonic()
                try:
                    client._structured(messages, name, schema, 'companion-intent', checker, temperature=0.7, max_tokens=room,
                                       failed=failed)
                    times[form].append(round(time.monotonic() - began, 2))
                except Player2Error as error:
                    faults.append('timing: ' + str(error)[:100])
        medians = {form: statistics.median(got) if got else None for form, got in times.items()}
        cost = None if None in medians.values() else round(medians['with_it'] - medians['without'], 2)
        check('the trust word costs under a second a reply (same request with and without it, turn about)',
              cost is not None and cost < 1.0, dict(medians=medians, cost=cost, all=times))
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
