"""Live check with Player2: can a whole life be written, a piece at a time, so that it holds together?

No game is needed: this is the companion program and the Player2 app only. Two people written by an
earlier live check (one leaning light, one dark; written afresh if there are none) each have their
autobiography written: the bones, then eighteen chapters, one call each, checked by code. One of the two
lives is written as a Force-sensitive one, the other is not.

What is measured: how many pieces code had to send back; whether every chapter was written by the model
or fell back to its bones; a separate reading of the whole life for contradictions; whether, asked about
their family and schooling through the real controller, they answer as the life says; and whether a
reader who is told nothing can tell which of the two is Force sensitive. Each life is saved as a text
file beside the report so that a person can read it.

  python tools/life_live_check.py          # needs the Player2 app running; about forty calls
"""
from datetime import datetime, timezone
import io
import json
import os
from pathlib import Path
import random
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'tools'))
from inner_live_check import Here, STEER, verdict  # noqa: E402
from kotor_player2 import life as lives  # noqa: E402
from kotor_player2.controller import Controller  # noqa: E402
from kotor_player2.persona import resolve_creation  # noqa: E402
from kotor_player2.player2 import Player2Client, Player2Error  # noqa: E402
from kotor_player2.profile import ProfileStore  # noqa: E402

QUESTIONS = ('Did you have any brothers or sisters?', 'What did your mother do for a living?', 'How were you schooled, growing up?')
FAULTS = dict(type='object', additionalProperties=False, required=['contradictions'], properties=dict(
    contradictions=dict(type='array', maxItems=6, items=dict(type='string', maxLength=200))))
AGREES = dict(type='object', additionalProperties=False, required=['verdict'], properties=dict(
    verdict=dict(type='string', enum=['agrees', 'contradicts', 'does_not_say'])))
GUESS = dict(type='object', additionalProperties=False, required=['verdict'], properties=dict(
    verdict=dict(type='string', enum=['yes', 'no', 'cannot_tell'])))


def main():
    stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    run = ROOT / 'local/player2-engine-runs' / f'{stamp}-life-live'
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
    sent = [0]
    real = client.opener

    class Counting:
        def open(self, request, timeout=None):
            sent[0] += 1
            return real.open(request, timeout=timeout)
    client.opener = Counting()

    def factory(game_id):
        made.append(Player2Client(game_id))
        return made[-1]

    earlier = sorted((ROOT / 'local/player2-engine-runs').glob('*-alignment-live'))
    controllers, written = [], {}
    try:
        for lean, sensitive in (('light', True), ('dark', False)):
            store = ProfileStore(run / f'{lean}.json')
            store.configure({'game_client_id': key})
            source = next((p / f'{lean}.json' for p in reversed(earlier) if (p / f'{lean}.json').exists()), None)
            before = source and json.loads(source.read_text(encoding='utf-8'))
            if before and before.get('sheet'):
                store.set_sheet(dict(before['sheet'], alignment=None))
            else:
                store.set_sheet(client.create_sheet(resolve_creation(dict(gender='female', class_name='scout', notes=STEER[lean]))))
            store.mark_introduced()
            controller = Controller(run / lean, store, bridge=Here(), client_factory=factory)
            controllers.append(controller)
            controller._set(mode='player2')
            controller.chance = lambda: 0.99
            controller.last_life = float('inf')          # the background writer stays out of it: this check writes the life itself
            name = store.snapshot()['name']
            began, calls, pieces, plain = time.monotonic(), sent[0], 0, []
            try:
                store.begin_life(client.write_life_bones(store.snapshot()), lives.roll_hidden(random.Random(7), sensitive=sensitive))
            except Player2Error as error:
                faults.append(f'{lean} bones: {str(error)[:140]}')
                check(f'{lean}: the bones of a life were written and are possible', False, str(error)[:200])
                continue
            pieces += 1
            for chapter in lives.CHAPTER_KEYS:
                try:
                    controller._keep_chapter(chapter, client.write_life_chapter(store.snapshot(), chapter))
                except Player2Error as error:
                    faults.append(f'{lean} {chapter}: {str(error)[:120]}')
                    plain.append(chapter)
                    profile = store.snapshot()
                    controller._keep_chapter(chapter, lives.fallback_chapter(profile, profile['life'], chapter))
                pieces += 1
            took = round(time.monotonic() - began, 1)
            life = store.snapshot()['life']
            sent_back = sent[0] - calls - pieces
            text = io.StringIO()
            text.write(f"{name} ({lean}; written as {'Force sensitive' if sensitive else 'not Force sensitive'}; signs in {life['hidden']['signs']}"
                       f"{', kind ' + life['hidden']['kind'] if life['hidden']['kind'] else ''})\n\nTHE BONES\n")
            text.write('\n'.join(lives.bones(store.snapshot(), life)) + '\n')
            for chapter in lives.CHAPTER_KEYS:
                c = life['chapters'][chapter]
                title = next(x[1] for x in lives.CHAPTERS if x[0] == chapter)
                text.write(f"\n{title.upper()} (age {c['from_age']} to {c['to_age']}; tell: {c['tell']})\n{c['text']}\n")
                if c.get('public'):
                    text.write('What they tell people instead: ' + c['public'] + '\n')
            (run / f'life-{lean}.txt').write_text(text.getvalue(), encoding='utf-8')
            written[lean] = dict(name=name, store=store, controller=controller, sensitive=sensitive, text=text.getvalue(), life=life)
            print(f"\n  {name} ({lean}): {pieces} pieces in {took} s; {sent_back} sent back by code; fell back to bones: {plain}", flush=True)
            print('    ' + text.getvalue().replace('\n', '\n    ')[:2600], flush=True)
            check(f'{lean}: the bones and all eighteen chapters were written, at most two as plain bones', len(plain) <= 2,
                  dict(seconds=took, sent_back_by_code=sent_back, plain=plain, tells={k: life['chapters'][k]['tell'] for k in lives.CHAPTER_KEYS}))

            chapters_only = '\n\n'.join(f"{next(x[1] for x in lives.CHAPTERS if x[0] == k)}: {life['chapters'][k]['text']}" for k in lives.CHAPTER_KEYS)
            try:
                found = client._structured([dict(role='system', content=(
                    'You are checking one person\'s account of their own life for mistakes of fact. Below are the fixed '
                    'facts (THE BONES) and the chapters. List every place where a chapter contradicts the bones or another '
                    'chapter: a death, a birth, an age, a place or a name that does not match. Do not list matters of '
                    'taste, gaps, or things merely left unsaid. If there are none, return an empty list.')),
                    dict(role='user', content='THE BONES\n' + '\n'.join(lives.bones(store.snapshot(), life)) + '\n\nTHE CHAPTERS\n' + chapters_only)],
                    'life_check', FAULTS, 'companion-reader',
                    lambda v: [str(x)[:200] for x in v['contradictions']] if isinstance(v, dict) and isinstance(v.get('contradictions'), list) else [],
                    temperature=0.0, max_tokens=1800, failed='No reading.')
            except Player2Error as error:
                faults.append('contradictions: ' + str(error)[:100])
                found = None
            written[lean]['contradictions'] = found
            check(f'{lean}: a separate reading of the whole life found at most two contradictions', found is not None and len(found) <= 2,
                  dict(found=found))

            try:
                Controller._index_batch(client, controller._memory())
            except Exception as error:
                faults.append('index: ' + str(error)[:100])
            answers = {}
            for question in QUESTIONS:
                before_turns = len(store.snapshot()['history'])
                start = time.monotonic()
                try:
                    controller._chat(question)
                    while controller.pending and time.monotonic() - start < 150:
                        controller._finish()
                        time.sleep(0.02)
                except Exception as error:
                    faults.append(f'{lean} question: {str(error)[:120]}')
                    continue
                history = store.snapshot()['history']
                reply = history[-1]['content'] if len(history) > before_turns else ''
                try:
                    answers[question] = dict(reply=reply, verdict=verdict(client, AGREES, (
                        'Someone was asked about their own past. Below is their life as they wrote it, then the question and '
                        'their answer. agrees: the answer says what the life says. contradicts: the answer states something '
                        'the life says otherwise. does_not_say: they decline, deflect or do not answer the question.'),
                        'THEIR LIFE\n' + '\n'.join(lives.bones(store.snapshot(), life)) + '\n\n' + chapters_only[:5000] +
                        '\n\nQUESTION: ' + question + '\nANSWER: ' + reply))
                except Player2Error as error:
                    faults.append('agrees: ' + str(error)[:100])
                print(f"    Q: {question}\n    A: {reply!r} -> {answers.get(question, {}).get('verdict')}", flush=True)
            said.append(dict(who=lean, answers=answers))
            verdicts = [a['verdict'] for a in answers.values()]
            check(f'{lean}: asked about their family and schooling, they answered as their life says',
                  len(verdicts) == len(QUESTIONS) and 'contradicts' not in verdicts and verdicts.count('agrees') >= 2,
                  {q: a for q, a in answers.items()})

        # What a reader who is told nothing makes of each life.
        guesses = {}
        for lean, one in written.items():
            body = one['text'].split('THE BONES', 1)[1]
            try:
                guesses[lean] = verdict(client, GUESS, (
                    'Below is one person\'s account of their own life, in a galaxy where a few people are born able to use '
                    'the Force and most are not. From the account alone: is this person one of those few? yes, no, or '
                    'cannot_tell.'), body[:9000])
            except Player2Error as error:
                faults.append('guess: ' + str(error)[:100])
        told = {lean: sorted(k for k in one['life']['hidden']['signs']
                             if any(word in one['life']['chapters'][k]['text'] for word in lives.GIVEAWAYS))
                for lean, one in written.items()}
        check('no chapter that carries a sign or an oddity names the Force, the Jedi or the Sith', not any(told.values()), told)
        sensitive = next((lean for lean, one in written.items() if one['sensitive']), None)
        check('a reader told nothing does not say outright that the sensitive one is', bool(guesses) and guesses.get(sensitive) != 'yes',
              dict(guesses=guesses, the_sensitive_one=sensitive))
        detail['guesses'] = guesses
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
              f"Faults: {len(faults)} {faults[:6]}\nLives: {run}\\life-light.txt and life-dark.txt", flush=True)
    return 0 if checks and all(c['passed'] for c in checks) else 1


if __name__ == '__main__':
    sys.exit(main())
