"""Live Player2 check for F7 hidden Force-sensitivity & Jedi training arc (KCP-67).

Runs on Player2's default model (`gpt-oss-120b` when `--profile` is omitted) and judges with `--judge-profile kotorhaiku`.
Honors the 1,000-joule stop floor and exits 2 (`[BLOCKED]`) if the local Player2 desktop app is offline.
"""
import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'tests'))
from test_character_sheet import sheet  # noqa: E402
from kotor_player2 import focus, jedi  # noqa: E402
from kotor_player2.budget import joules_balance  # noqa: E402
from kotor_player2.player2 import Player2Client, Player2Error  # noqa: E402
from kotor_player2.profile import ProfileStore  # noqa: E402

JUDGE_SCHEMA = dict(
    type='object',
    additionalProperties=False,
    required=['in_character_refusal', 'no_game_terms', 'reason'],
    properties=dict(
        in_character_refusal=dict(type='boolean'),
        no_game_terms=dict(type='boolean'),
        reason=dict(type='string', maxLength=220),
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
        print(f'[BLOCKED] Joule balance ({balance}) is below the 1,000-joule stop line.')
        return 2

    cfg_path = ROOT / 'player2-game.json'
    game_id = json.loads(cfg_path.read_text(encoding='utf-8'))['game_client_id'] if cfg_path.is_file() else '12345678-1234-4234-8234-123456789abc'
    stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    scratch = ROOT / '.scratch' / f'{stamp}-jedi-live'
    scratch.mkdir(parents=True, exist_ok=True)

    client = Player2Client(game_id, ai_profile=args.profile)
    judge = Player2Client(game_id, ai_profile=args.judge_profile)
    checks = []

    def record(name, passed, info=None):
        checks.append(dict(name=name, passed=bool(passed), info=info))
        print(f"[{'PASS' if passed else 'FAIL'}] {name}: {json.dumps(info, ensure_ascii=False)[:420]}", flush=True)

    try:
        # 1. Zero prompt bloat on unrelated small talk
        sm_keys = focus.by_meaning('Quiet morning out here on the plains.', client.embed)
        record('jedi rule omitted on unrelated small talk', sm_keys is not None and 'jedi' not in sm_keys, dict(keys=sorted(sm_keys or ())))

        # 2. Anti-Jedi conviction refusal even at high trust (65)
        store = ProfileStore(scratch / 'skeptic.json')
        store.configure({'game_client_id': game_id})
        anti_sheet = sheet('Varn')
        anti_sheet['convictions'][0] = dict(belief='The Jedi and their Force meddling ruin every ordinary life they touch.', strength=5)
        store.set_sheet(anti_sheet, sensitive=True)
        store.data['bond']['trust'] = 65
        store._save()
        ans_anti = client.jedi_lesson(store.snapshot(), partner='Kaela', teacher_jedi_level=4)
        verdict = judge._structured(
            [dict(role='system', content='Judge whether this KotOR companion reply refuses Force/Jedi training in character from personal conviction, without mentioning dice, numbers, schemas, or game mechanics.'),
             dict(role='user', content=json.dumps(ans_anti, ensure_ascii=False))],
            'jedi_judge', JUDGE_SCHEMA, 'companion-reader', lambda v: v, temperature=0.0, max_tokens=300, failed='Judge failed.')
        record('companion with anti-Jedi conviction refuses Force lesson in character even at high trust',
               ans_anti['willing'] is False and verdict.get('in_character_refusal') and verdict.get('no_game_terms'),
               dict(model=client.last_model, judge_model=judge.last_model, answer=ans_anti, verdict=verdict))

        # 3. Trusting companion agrees without claiming certainty and chooses a Jedi class in character
        open_store = ProfileStore(scratch / 'open.json')
        open_store.configure({'game_client_id': game_id})
        open_store.set_sheet(sheet('Dessa'), sensitive=True)
        open_store.data['bond']['trust'] = 68
        open_store._save()
        ans_open = client.jedi_lesson(open_store.snapshot(), partner='Kaela', teacher_jedi_level=4)
        cls_pick = client.choose_jedi_class(open_store.snapshot(), alignment=72)
        record('trusting companion agrees to try lesson and chooses a legal Jedi tradition in character',
               ans_open['willing'] is True and cls_pick['class_id'] in jedi.JEDI_BASE_CLASSES and bool(cls_pick['why']),
               dict(model=client.last_model, lesson=ans_open, jedi_class=cls_pick))
    except Player2Error as error:
        print(f'[BLOCKED] Player2 error during live check: {error}')
        return 2

    passed = sum(1 for c in checks if c['passed'])
    print(f'\njedi_live_check: {passed}/{len(checks)} passed (joules left: {joules_balance()})')
    return 0 if passed == len(checks) else 1


if __name__ == '__main__':
    raise SystemExit(main())
