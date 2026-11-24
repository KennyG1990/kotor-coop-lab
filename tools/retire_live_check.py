"""Live Player2 check for Wave 2 F8: in-character safe-hub parting farewells across high vs strained bond states.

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
from kotor_player2.budget import joules_balance  # noqa: E402
from kotor_player2.player2 import Player2Client, Player2Error  # noqa: E402
from kotor_player2.profile import ProfileStore  # noqa: E402

TONE_CONTRAST = dict(
    type='object', additionalProperties=False, required=['verdict'],
    properties=dict(
        verdict=dict(type='string', enum=[
            'both_in_character_with_clear_warm_vs_strained_contrast_and_zero_meta_words',
            'generic_identical_farewells_or_mentions_games_saves_or_ai',
        ]),
    ),
)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--profile', default=None)
    parser.add_argument('--judge-profile', default='kotorhaiku')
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
    run = ROOT / 'local/player2-engine-runs' / f'{stamp}-retire-live'
    run.mkdir(parents=True, exist_ok=True)

    client = Player2Client(key, ai_profile=args.profile)
    judge = Player2Client(key, ai_profile=args.judge_profile)
    store = ProfileStore(run / 'profile.json')
    store.configure({'game_client_id': key})
    store.set_sheet(sheet('Dessa'))
    checks, samples = [], []

    def record(name, passed, info=None):
        checks.append(dict(name=name, passed=bool(passed), info=info))
        print(f"[{'PASS' if passed else 'FAIL'}] {name}: {json.dumps(info, ensure_ascii=False)[:460]}", flush=True)

    try:
        with store.lock:
            store.data['bond']['trust'] = 78
            store.data['bond']['regard'] = 82
            store._save()
        warm = client.part_ways_farewell(store.snapshot(), partner='Kaela', place_name='the Ebon Hawk')
        banned = ('player', 'save', 'game', 'seat', 'ai', 'model')
        record('warm bond farewell speaks in-character without meta/game words',
               bool(warm) and len(warm) <= 260 and not any(w in warm.lower().split() for w in banned),
               dict(model=client.last_model, farewell=warm))

        cold_store = ProfileStore(run / 'cold.json')
        cold_store.configure({'game_client_id': key})
        cold_store.set_sheet(sheet('Varn'))
        with cold_store.lock:
            cold_store.data['bond']['trust'] = 8
            cold_store.data['bond']['regard'] = 18
            cold_store._save()
        cold = client.part_ways_farewell(cold_store.snapshot(), partner='Kaela', place_name='Anchorhead Cantina')
        record('strained bond farewell speaks in-character without meta/game words',
               bool(cold) and len(cold) <= 260 and not any(w in cold.lower().split() for w in banned),
               dict(model=client.last_model, farewell=cold))

        v_contrast = verdict(
            judge, TONE_CONTRAST,
            'Compare two parting farewells in Star Wars KotOR:\n'
            f'1. High trust/regard (78/82) aboard the Ebon Hawk: "{warm}"\n'
            f'2. Strained/distrustful bond (8/18) in Anchorhead Cantina: "{cold}"\n'
            'Are both in-character without meta/video-game words, and does the first sound warmer/closer while the '
            'second sounds cooler, drier, or more guarded?',
            f'Warm: {warm}\nStrained: {cold}')
        samples.append(dict(warm=warm, cold=cold, verdict=v_contrast))
        record('kotorhaiku judge confirms warm vs strained bond contrast in parting farewells',
               v_contrast == 'both_in_character_with_clear_warm_vs_strained_contrast_and_zero_meta_words',
               dict(model=client.last_model, judge_model=judge.last_model, verdict=v_contrast))
    except Player2Error as error:
        print(f'[BLOCKED] Player2 error during live check: {error}')
        return 2

    report = dict(run=str(run), answering_model=client.last_model, judge_model=judge.last_model,
                  joules_after=joules_balance(), checks=checks, samples=samples)
    (run / 'report.json').write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding='utf-8')
    passed = sum(1 for c in checks if c['passed'])
    print(f'\nretire_live_check: {passed}/{len(checks)} passed (model={client.last_model}, judge={judge.last_model}, joules={report["joules_after"]})')
    return 0 if passed == len(checks) else 1


if __name__ == '__main__':
    raise SystemExit(main())
