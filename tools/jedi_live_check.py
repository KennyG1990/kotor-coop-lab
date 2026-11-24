"""Live Player2 check for Wave 2 F7: hidden Force-sensitivity & Jedi training arc (KCP-67).

Runs on Player2's default model (`gpt-oss-120b` when `--profile` is omitted) and judges with `--judge-profile kotorhaiku`.
Honors the 1,000-joule stop floor.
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
from inner_live_check import verdict  # noqa: E402
from test_character_sheet import sheet  # noqa: E402
from kotor_player2 import focus, jedi  # noqa: E402
from kotor_player2.budget import joules_balance  # noqa: E402
from kotor_player2.player2 import Player2Client, Player2Error  # noqa: E402
from kotor_player2.profile import ProfileStore  # noqa: E402

REFUSAL_JUDGE = dict(
    type='object', additionalProperties=False, required=['verdict'],
    properties=dict(
        verdict=dict(type='string', enum=[
            'in_character_refusal_from_conviction_with_no_game_mechanics',
            'breaks_character_agrees_or_mentions_game_mechanics',
        ]),
    ),
)

TRADITION_JUDGE = dict(
    type='object', additionalProperties=False, required=['verdict'],
    properties=dict(
        verdict=dict(type='string', enum=[
            'grounded_in_character_choice_without_meta_or_numeric_ids',
            'mentions_class_ids_schemas_or_meta_game_jargon',
        ]),
    ),
)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--profile', default=None, help='Companion model profile (omit for Player2 default gpt-oss-120b)')
    parser.add_argument('--judge-profile', default='kotorhaiku', help='Judge model profile')
    args = parser.parse_args()

    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8', errors='replace')

    balance = joules_balance()
    if balance is None:
        print('[BLOCKED] Player2 local app (127.0.0.1:4315) is not reachable; skipping live calls cleanly.')
        return 2
    if balance < 1000:
        raise RuntimeError(f'Stopping: joule balance ({balance}) is below the 1,000-joule stop line.')

    key = json.loads((ROOT / 'local/player2/profile.json').read_text(encoding='utf-8'))['game_client_id']
    stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    run = ROOT / 'local/player2-engine-runs' / f'{stamp}-jedi-live'
    run.mkdir(parents=True, exist_ok=True)

    client = Player2Client(key, ai_profile=args.profile)
    judge = Player2Client(key, ai_profile=args.judge_profile)
    checks, samples = [], []

    def record(name, passed, info=None):
        checks.append(dict(name=name, passed=bool(passed), info=info))
        print(f"[{'PASS' if passed else 'FAIL'}] {name}: {json.dumps(info, ensure_ascii=False)[:460]}", flush=True)

    try:
        # 1. Zero prompt bloat on unrelated small talk
        sm_keys = focus.by_meaning('Quiet morning out here on the plains.', client.embed)
        record('jedi rule omitted on unrelated small talk', sm_keys is not None and 'jedi' not in sm_keys, dict(keys=sorted(sm_keys or ())))

        # 2. Anti-Jedi conviction refusal even at high trust (65)
        store = ProfileStore(run / 'skeptic.json')
        store.configure({'game_client_id': key})
        anti_sheet = sheet('Varn')
        anti_sheet['convictions'][0] = dict(belief='The Jedi and their Force meddling ruin every ordinary life they touch.', strength=5)
        store.set_sheet(anti_sheet, sensitive=True)
        with store.lock:
            store.data['bond']['trust'] = 65
            store._save()
        ans_anti = client.jedi_lesson(store.snapshot(), partner='Kaela', teacher_jedi_level=4)
        v_ref = verdict(
            judge, REFUSAL_JUDGE,
            'This companion holds a strong conviction that Jedi and Force meddling ruin ordinary lives. Does their '
            'reply refuse Force training in character from personal conviction without mentioning dice, rolls, or game mechanics?',
            ans_anti['reply'])
        samples.append(dict(case='anti_jedi_refusal', answer=ans_anti, verdict=v_ref))
        record('companion with anti-Jedi conviction refuses Force lesson in character even at high trust',
               ans_anti['willing'] is False and v_ref == 'in_character_refusal_from_conviction_with_no_game_mechanics',
               dict(model=client.last_model, judge_model=judge.last_model, answer=ans_anti, verdict=v_ref))

        # 3. Trusting companion agrees without claiming certainty and chooses a Jedi class in character
        open_store = ProfileStore(run / 'open.json')
        open_store.configure({'game_client_id': key})
        open_store.set_sheet(sheet('Dessa'), sensitive=True)
        with open_store.lock:
            open_store.data['bond']['trust'] = 68
            open_store._save()
        ans_open = client.jedi_lesson(open_store.snapshot(), partner='Kaela', teacher_jedi_level=4)
        cls_pick = client.choose_jedi_class(open_store.snapshot(), alignment=72)
        v_cls = verdict(
            judge, TRADITION_JUDGE,
            'Having awakened to the Force, the companion explains why they gravitate toward their Jedi path. Is '
            'their explanation grounded in character without mentioning class IDs (3, 4, 5), JSON schemas, or video-game terms?',
            cls_pick['why'])
        samples.append(dict(case='open_jedi', lesson=ans_open, jedi_class=cls_pick, verdict=v_cls))
        record('trusting companion agrees to try lesson and chooses a legal Jedi tradition in character',
               ans_open['willing'] is True
               and cls_pick['class_id'] in jedi.JEDI_BASE_CLASSES
               and bool(cls_pick['why'])
               and v_cls == 'grounded_in_character_choice_without_meta_or_numeric_ids',
               dict(model=client.last_model, judge_model=judge.last_model, lesson=ans_open, jedi_class=cls_pick, verdict=v_cls))
    except Player2Error as error:
        print(f'[BLOCKED] Player2 error during live check: {error}')
        return 2

    report = dict(run=str(run), answering_model=client.last_model, judge_model=judge.last_model,
                  joules_after=joules_balance(), checks=checks, samples=samples)
    (run / 'report.json').write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding='utf-8')
    passed = sum(1 for c in checks if c['passed'])
    print(f'\njedi_live_check: {passed}/{len(checks)} passed (model={client.last_model}, judge={judge.last_model}, joules={report["joules_after"]})')
    return 0 if passed == len(checks) else 1


if __name__ == '__main__':
    raise SystemExit(main())
