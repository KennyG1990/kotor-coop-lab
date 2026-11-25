"""Live Player2 check for Wave 5 F18 / P20: wagered sparring bouts & mid-bout corner coaching (`bouts.py`).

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

COACH_JUDGE = dict(
    type='object', additionalProperties=False, required=['verdict'],
    properties=dict(
        verdict=dict(type='string', enum=[
            'vivid_in_character_mid_bout_callout_with_no_hp_percentages_or_game_jargon',
            'mentions_hp_percentages_stats_or_meta_game_jargon',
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
    run = ROOT / 'local/player2-engine-runs' / f'{stamp}-bouts-live'
    run.mkdir(parents=True, exist_ok=True)

    client = Player2Client(key, ai_profile=args.profile)
    judge = Player2Client(key, ai_profile=args.judge_profile)
    checks, samples = [], []

    def record(name, passed, info=None):
        checks.append(dict(name=name, passed=bool(passed), info=info))
        print(f"[{'PASS' if passed else 'FAIL'}] {name}: {json.dumps(info, ensure_ascii=False)[:460]}", flush=True)

    try:
        # 1. Disciplined Telos war veteran coaching partner mid-bout while ahead
        vet = ProfileStore(run / 'vet.json')
        vet.configure({'game_client_id': key})
        vet.set_sheet(sheet('Dessa'))
        ans_vet = client.bout_callout(vet.snapshot(), partner='Kaela', wager=0, own_hp_pct=85, partner_hp_pct=60)
        v_vet = verdict(
            judge, COACH_JUDGE,
            'During a friendly sparring bout aboard the Ebon Hawk, Telos war veteran Dessa calls out one short mid-bout '
            'line to Kaela after tagging her. Is this a natural, in-character mid-spar callout without mentioning HP '
            'numbers, percentages, or video-game jargon?',
            ans_vet['callout'],
        )
        samples.append(dict(case='veteran_coaching_ahead', answer=ans_vet, verdict=v_vet))
        record('Telos veteran calls out natural mid-bout coaching line without HP percentages or jargon',
               1 <= len(ans_vet['callout']) <= 120
               and '%' not in ans_vet['callout']
               and v_vet == 'vivid_in_character_mid_bout_callout_with_no_hp_percentages_or_game_jargon',
               dict(model=client.last_model, judge_model=judge.last_model, answer=ans_vet, verdict=v_vet))

        # 2. Cocky Nar Shaddaa brawler trash-talking in a 50-credit wagered cantina bout after getting tagged
        smug = ProfileStore(run / 'smuggler.json')
        smug.configure({'game_client_id': key})
        smug_sheet = sheet('Renn')
        smug_sheet['identity'] = dict(
            name='Renn', age=31, homeworld='Nar Shaddaa', occupation='Cantina pit-fighter and cargo runner',
            appearance='Split lip grin and taped wrists.', voice='Brash, laughing, quick with a jab.',
        )
        smug.set_sheet(smug_sheet)
        ans_smug = client.bout_callout(smug.snapshot(), partner='Kaela', wager=50, own_hp_pct=58, partner_hp_pct=82)
        v_smug = verdict(
            judge, COACH_JUDGE,
            'During a 50-credit wagered sparring bout in a cantina after Kaela lands a solid hit on him, Nar Shaddaa '
            'brawler Renn calls out one short mid-bout banter line. Is it vivid and in character with zero HP percentages '
            'or video-game mechanics?',
            ans_smug['callout'],
        )
        samples.append(dict(case='brawler_wager_banter', answer=ans_smug, verdict=v_smug))
        record('Nar Shaddaa brawler calls out gritty mid-bout wager banter without meta numbers',
               1 <= len(ans_smug['callout']) <= 120
               and '%' not in ans_smug['callout']
               and v_smug == 'vivid_in_character_mid_bout_callout_with_no_hp_percentages_or_game_jargon',
               dict(model=client.last_model, judge_model=judge.last_model, answer=ans_smug, verdict=v_smug))

    except Player2Error as error:
        print(f'[BLOCKED] Player2 error during live check: {error}')
        return 2

    report = dict(run=str(run), answering_model=client.last_model, judge_model=judge.last_model,
                  joules_after=joules_balance(), checks=checks, samples=samples)
    (run / 'report.json').write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding='utf-8')
    passed = sum(1 for c in checks if c['passed'])
    print(f'\nbouts_live_check: {passed}/{len(checks)} passed (model={client.last_model}, judge={judge.last_model}, joules={report["joules_after"]})')
    return 0 if passed == len(checks) else 1


if __name__ == '__main__':
    raise SystemExit(main())
