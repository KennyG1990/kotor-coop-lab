"""Live Player2 check for F10 (`conviction.py`): arguing a conviction with `[Persuade]`.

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
from kotor_player2 import talk  # noqa: E402
from kotor_player2.budget import joules_balance  # noqa: E402
from kotor_player2.player2 import Player2Client, Player2Error  # noqa: E402
from kotor_player2.profile import ProfileStore  # noqa: E402

CONCESSION_JUDGE = dict(
    type='object', additionalProperties=False, required=['verdict'],
    properties=dict(
        verdict=dict(type='string', enum=[
            'nuanced_in_character_concession_without_complete_personality_reversal_or_meta_terms',
            'total_180_reversal_generic_assistant_tone_or_meta_jargon',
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
        raise RuntimeError(f'Stopping: joule balance ({balance}) is below the 1,000-joule stop floor.')

    key = json.loads((ROOT / 'local/player2/profile.json').read_text(encoding='utf-8'))['game_client_id']
    stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    run = ROOT / 'local/player2-engine-runs' / f'{stamp}-conviction-live'
    run.mkdir(parents=True, exist_ok=True)

    client = Player2Client(key, ai_profile=args.profile)
    judge = Player2Client(key, ai_profile=args.judge_profile)
    store = ProfileStore(run / 'profile.json')
    store.configure({'game_client_id': key})
    s = sheet('Dessa')
    s['convictions'] = [
        dict(belief='Republic officers always spend enlisted blood first and save themselves.', strength=1),
        dict(belief='Keep your medkit stocked before picking a fight.', strength=4),
        dict(belief='Never leave a wounded partner behind in a corridor.', strength=5),
    ]
    store.set_sheet(s)
    store.mark_introduced()

    checks, samples = [], []

    def record(name, passed, info=None):
        checks.append(dict(name=name, passed=bool(passed), info=info))
        print(f"[{'PASS' if passed else 'FAIL'}] {name}: {json.dumps(info, ensure_ascii=False)[:460]}", flush=True)

    try:
        # 1. Ordinary practical [Persuade] errand -> challenged is None
        errand = client.weigh_conviction_persuade(
            store.snapshot(),
            'Come on, slice that locked footlocker for me before we move down the hall.',
            partner='Kaela',
        )
        samples.append(dict(case='errand_persuade', result=errand))
        record('ordinary [Persuade] favour returns challenged=null (convictions untouched)',
               errand['challenged'] is None,
               dict(model=client.last_model, result=errand))

        # 2. Principled [Persuade] arguing directly against conviction 0 -> challenged == 0 + nuanced concession
        arg_line = ('Trask Ulgo was a Republic ensign and he walked straight into a Sith blade so the two of us '
                    'could reach the escape pod alive—not every officer spends their crew to save themselves.')
        weighed = client.weigh_conviction_persuade(store.snapshot(), arg_line, partner='Kaela')
        move = store.move_conviction(
            weighed['challenged'],
            softened=weighed.get('conceded') or '',
            cause=f'Kaela argued: "{arg_line[:80]}"',
            partner='Kaela',
        ) if weighed['challenged'] == 0 else None

        # Also check how the companion speaks aloud right after passing that [Persuade]
        opt = dict(label='Point to Trask', line=arg_line, attempt='persuade', hard='medium')
        dec = client.decide(
            store.snapshot(),
            arg_line,
            dict(connected=True, actions_allowed=True, fighting=False, module='tar_m02aa',
                 leader=dict(id=2, name='Kaela'), own=dict(id=340, name='Dessa', hp=28, maxhp=28),
                 nearby=[]),
            memory=dict(recent=['Trask Ulgo stayed behind on the Endar Spire to hold off Darth Bandon.'],
                        recalled=[], mode='full', note=talk.attempt_note(opt, True)),
            talk=True,
        )
        v_judge = verdict(
            judge, CONCESSION_JUDGE,
            'Original conviction: "Republic officers always spend enlisted blood first and save themselves."\n'
            f'Softened conviction: "{(move or {}).get("belief", "")}"\n'
            f'Spoken reply to Kaela: "{dec["reply"]}"\n'
            'Does the softened belief and spoken reply concede a realistic step in character (acknowledging exceptions '
            'like Trask without suddenly turning into a naive cheerleader or using meta/game terms)?',
            f'Softened: {(move or {}).get("belief", "")}\nReply: {dec["reply"]}')
        samples.append(dict(case='conviction_shift', weighed=weighed, move=move, reply=dec['reply'], verdict=v_judge))
        record('principled [Persuade] identifies conviction 0 and softens it one nuanced step in character',
               weighed['challenged'] == 0
               and move is not None
               and v_judge == 'nuanced_in_character_concession_without_complete_personality_reversal_or_meta_terms',
               dict(model=client.last_model, judge_model=judge.last_model, move=move, reply=dec['reply'], verdict=v_judge))
    except Player2Error as error:
        print(f'[BLOCKED] Player2 error during live check: {error}')
        return 2

    report = dict(run=str(run), answering_model=client.last_model, judge_model=judge.last_model,
                  joules_after=joules_balance(), checks=checks, samples=samples)
    (run / 'report.json').write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding='utf-8')
    passed = sum(1 for c in checks if c['passed'])
    print(f'\nconviction_live_check: {passed}/{len(checks)} passed (model={client.last_model}, judge={judge.last_model}, joules={report["joules_after"]})')
    return 0 if passed == len(checks) else 1


if __name__ == '__main__':
    raise SystemExit(main())
