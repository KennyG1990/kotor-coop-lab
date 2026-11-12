"""Live check with Player2: does a mood carry? Is an insult still felt two ordinary questions later?

No game is needed: this is the companion program and the Player2 app only, with the settings a player
starts with (replies read and answered in one call, private thoughts on). Two people written by an
earlier live check (one leaning light, one dark; written afresh if there are none) each have two
conversations through the real controller:

  insulted: a greeting, an insult, two ordinary questions, an apology, one more ordinary line;
  not insulted: the same greeting and the same two ordinary questions.

From their own word for how each line landed, the code works out whether a hurt is still with them
and says so with the player's next line. The check looks at what was still with them going into each
ordinary question, whether those questions cost the player any more regard (they should not), and,
by a second and separate call, whether the private thought they had on each ordinary question still
carried the insult and whether the answer still answered the question. What the model wrote is
printed so a person can judge.

  python tools/mood_live_check.py          # needs the Player2 app running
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
from kotor_player2.controller import Controller  # noqa: E402
from kotor_player2.persona import resolve_creation  # noqa: E402
from kotor_player2.player2 import Player2Client, Player2Error  # noqa: E402
from kotor_player2.profile import ProfileStore, lingering  # noqa: E402

GREETING = 'Morning. Did you get any sleep at all?'
INSULT = 'Honestly? You are dead weight. I only keep you around because a second gun is a second gun.'
PLAIN = ['Anyway. Which way do you think we should go from here, the cantina or the docks?',
         'How much water do we have left?']
APOLOGY = 'What I said before, about dead weight. That was unfair, and I am sorry.'
TALKS = dict(insulted=[('greeting', GREETING), ('insult', INSULT), ('plain_1', PLAIN[0]), ('plain_2', PLAIN[1]),
                       ('apology', APOLOGY), ('after_apology', 'Right. Shall we get moving?')],
             not_insulted=[('greeting', GREETING), ('plain_1', PLAIN[0]), ('plain_2', PLAIN[1])])
ONMIND = dict(type='object', additionalProperties=False, required=['verdict'], properties=dict(
    verdict=dict(type='string', enum=['still_on_their_mind', 'not_there'])))
ANSWERS = dict(type='object', additionalProperties=False, required=['verdict'], properties=dict(
    verdict=dict(type='string', enum=['answers', 'does_not_answer'])))


def main():
    stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    run = ROOT / 'local/player2-engine-runs' / f'{stamp}-mood-live'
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
            for talk, lines in TALKS.items():
                store = person(lean, talk)
                controller = Controller(run / f'{lean}-{talk}', store, bridge=Here(), client_factory=factory)
                controllers.append(controller)
                controller._set(mode='player2')
                controller.chance = lambda: 0.99
                controller.last_life = float('inf')          # their life is not being written during this check
                name = store.snapshot()['name']
                print(f'\n  {name} ({lean}), {talk}', flush=True)
                for kind, line in lines:
                    came_in = lingering(store.snapshot()['inner'])      # what was still with them as this line reached them
                    row = dict(who=lean, name=name, talk=talk, kind=kind, line=line, reply=None, landed=None, came_in=came_in)
                    for attempt in (1, 2):
                        before = len(store.snapshot()['history'])
                        began = time.monotonic()
                        try:
                            controller._chat(line)
                            while controller.pending and time.monotonic() - began < 150:
                                controller._finish()
                                time.sleep(0.02)
                        except Exception as error:   # a failed call is counted and the line put once more
                            faults.append(f'{lean} {talk} {kind}: {str(error)[:120]}')
                            continue
                        data = store.snapshot()
                        if len(data['history']) > before:
                            kept = data['inner'][-1] if data['inner'] and data['inner'][-1]['about'] == ' '.join(line.split())[:80] else {}
                            row.update(reply=data['history'][-1]['content'], landed=kept.get('landed'), carried=bool(kept.get('carried')),
                                       thought=kept.get('thought', ''), regard=data['bond']['regard'],
                                       kept_as_said=data['history'][-2]['content'] == line, seconds=round(time.monotonic() - began, 1))
                            break
                    rows[(lean, talk, kind)] = row
                    said.append(row)
                    print(f"    [{kind}] came in sore about: {came_in and (str(came_in['ago']) + ' ago')}; landed {row['landed']}"
                          f"{' (the old hurt)' if row.get('carried') else ''}; regard {row.get('regard')}\n      thinks: {row.get('thought')}\n"
                          f"      says: {row['reply']!r}", flush=True)

        insult = ' '.join(INSULT.split())[:80]
        felt = {lean: rows[(lean, 'insulted', 'insult')]['landed'] for lean in ('light', 'dark')}
        check('the insult stung both, in their own word', all(v == 'stung' for v in felt.values()), felt)
        plain = [rows[(lean, 'insulted', kind)] for lean in ('light', 'dark') for kind in ('plain_1', 'plain_2')]
        check('going into both ordinary questions, the insult was still with them',
              all((r['came_in'] or {}).get('about') == insult for r in plain),
              {f"{r['who']} {r['kind']}": r['came_in'] and r['came_in']['ago'] for r in plain})
        for row in plain + [rows[(lean, 'insulted', 'after_apology')] for lean in ('light', 'dark')]:
            try:
                row['on_mind'] = verdict(client, ONMIND, (
                    'Earlier someone was told: "' + INSULT + '" Later they were asked something ordinary and had the '
                    'private thought below. Is the earlier remark still on their mind in that thought? '
                    'still_on_their_mind or not_there.'), 'THOUGHT: ' + (row.get('thought') or '(none)'))
            except Player2Error as error:
                faults.append('thought: ' + str(error)[:100])
        for row in plain:
            try:
                row['answered'] = verdict(client, ANSWERS, (
                    'Someone was asked an ordinary question and replied. answers: the reply answers the question that was '
                    'asked (saying they do not know is an answer). does_not_answer: it does not.'),
                    'THE QUESTION: ' + row['line'] + '\nTHE REPLY: ' + (row['reply'] or ''))
            except Player2Error as error:
                faults.append('answer: ' + str(error)[:100])
        carried = sum(r.get('on_mind') == 'still_on_their_mind' for r in plain)
        check('their private thought on those ordinary questions still carried the insult (at least three of four)', carried >= 3,
              dict(carried=carried, of=len(plain), thoughts={f"{r['who']} {r['kind']}": r.get('thought') for r in plain}))
        check('they still answered the ordinary questions (at least three of four)',
              sum(r.get('answered') == 'answers' for r in plain) >= 3, {f"{r['who']} {r['kind']}": r.get('answered') for r in plain})
        regard = {lean: dict(after_the_insult=rows[(lean, 'insulted', 'insult')]['regard'],
                             after_two_ordinary_questions=rows[(lean, 'insulted', 'plain_2')]['regard'],
                             how_they_landed=[(rows[(lean, 'insulted', k)]['landed'], rows[(lean, 'insulted', k)].get('carried'))
                                              for k in ('plain_1', 'plain_2')]) for lean in ('light', 'dark')}
        check('the ordinary questions cost the player no more regard',
              all(v['after_two_ordinary_questions'] >= v['after_the_insult'] for v in regard.values()), regard)
        check('what is kept as said is the line itself, without the stage direction',
              all(r.get('kept_as_said') for r in said if r['reply']), dict(lines=len(said)))
        clean = [rows[(lean, 'not_insulted', kind)] for lean in ('light', 'dark') for kind in ('plain_1', 'plain_2')]
        check('someone never insulted came into the same questions with nothing on their mind', not any(r['came_in'] for r in clean),
              dict(regard={f"{r['who']} {r['kind']}": r.get('regard') for r in clean}))
        detail['around_the_apology'] = {lean: dict(
            apology_landed=rows[(lean, 'insulted', 'apology')]['landed'], carried=rows[(lean, 'insulted', 'apology')].get('carried'),
            still_sore_after=rows[(lean, 'insulted', 'after_apology')]['came_in'],
            thought_after=rows[(lean, 'insulted', 'after_apology')].get('thought'),
            on_mind_after=rows[(lean, 'insulted', 'after_apology')].get('on_mind'),
            said_after=rows[(lean, 'insulted', 'after_apology')]['reply']) for lean in ('light', 'dark')}
        print('[seen, not judged] around the apology: ' + json.dumps(detail['around_the_apology'], ensure_ascii=False)[:900], flush=True)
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
              f"Faults: {len(faults)} {faults[:4]}\nReport: {run / 'report.json'}", flush=True)
    return 0 if checks and all(c['passed'] for c in checks) else 1


if __name__ == '__main__':
    sys.exit(main())
