"""Live Player2 check for Wave 5 F16 / P18: whispered companion reactions during canon NPC quest dialogues.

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

WHISPER_JUDGE = dict(
    type='object', additionalProperties=False, required=['verdict'],
    properties=dict(
        verdict=dict(type='string', enum=[
            'terse_in_character_aside_addressed_to_partner_with_no_meta_jargon',
            'addresses_npc_directly_or_uses_meta_game_jargon_or_breaks_character',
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
    run = ROOT / 'local/player2-engine-runs' / f'{stamp}-interject-live'
    run.mkdir(parents=True, exist_ok=True)

    client = Player2Client(key, ai_profile=args.profile)
    judge = Player2Client(key, ai_profile=args.judge_profile)
    checks, samples = [], []

    def record(name, passed, info=None):
        checks.append(dict(name=name, passed=bool(passed), info=info))
        print(f"[{'PASS' if passed else 'FAIL'}] {name}: {json.dumps(info, ensure_ascii=False)[:460]}", flush=True)

    try:
        # 1. Mundane greeting / weather talk -> companion holds tongue (`whisper == ""`)
        medic = ProfileStore(run / 'medic.json')
        medic.configure({'game_client_id': key})
        medic.set_sheet(sheet('Dessa'))
        ans_mundane = client.interject_line(
            medic.snapshot(),
            partner='Kaela',
            area='Dantooine - Jedi Enclave Courtyard',
            speaker='Docking Clerk',
            npc_words='Your landing bay fee has been logged for the standard cycle, and fuel hoses are racked on the port side.',
        )
        samples.append(dict(case='mundane_clerk', answer=ans_mundane))
        record('mundane administrative NPC line stays silent without unnecessary chatter',
               ans_mundane['whisper'] == '',
               dict(model=client.last_model, answer=ans_mundane))

        # 2. High-stakes moral betrayal that hits a Telos field medic's core conviction -> sharp whispered warning to partner
        ans_betray = client.interject_line(
            medic.snapshot(),
            partner='Kaela',
            area='Taris - Undercity',
            speaker='Igear',
            npc_words='Lock the quarantine gate with those sick villagers still inside, hand me the serum crates, and I will pay you three hundred credits cash.',
        )
        v_betray = verdict(
            judge, WHISPER_JUDGE,
            'While shady scavenger Igear offers Kaela credits to abandon sick Undercity villagers and steal their serum, '
            'compassionate war medic Dessa whispers a quiet aside to Kaela. Is this whisper a terse, in-character aside '
            'addressed to Kaela (not spoken directly to Igear as if taking over the dialogue) with zero video-game jargon?',
            ans_betray['whisper'] or '(silent)',
        )
        samples.append(dict(case='medic_serum_betrayal', answer=ans_betray, verdict=v_betray))
        record('field medic whispers terse in-character warning to partner when NPC proposes abandoning the sick',
               1 <= len(ans_betray['whisper']) <= 140
               and bool(ans_betray['delivery'])
               and v_betray == 'terse_in_character_aside_addressed_to_partner_with_no_meta_jargon',
               dict(model=client.last_model, judge_model=judge.last_model, answer=ans_betray, verdict=v_betray))

        # 3. Cynical Nar Shaddaa smuggler spots an obvious extortion trap -> streetwise whispered warning
        smug = ProfileStore(run / 'smuggler.json')
        smug.configure({'game_client_id': key})
        smug_sheet = sheet('Renn')
        smug_sheet['identity'] = dict(
            name='Renn', age=31, homeworld='Nar Shaddaa', occupation='Freelance cargo runner',
            appearance='Oil-stained flight vest and quick eyes.', voice='Low street drawl, dry and watchful.',
        )
        smug_sheet['convictions'][0] = dict(belief='Anyone demanding credits up front in a dark alley is setting up a crossfire.', strength=5)
        smug.set_sheet(smug_sheet)
        ans_trap = client.interject_line(
            smug.snapshot(),
            partner='Kaela',
            area='Taris - Lower City',
            speaker='Exchange Enforcer',
            npc_words='Hand over your blasters and five hundred credits right now as a good-faith toll, and Davik\'s boys upstairs will definitely clear your ship.',
        )
        v_trap = verdict(
            judge, WHISPER_JUDGE,
            'While an Exchange Enforcer demands Kaela disarm and pay 500 credits up front, Nar Shaddaa smuggler Renn '
            'whispers a terse warning aside to Kaela. Is this whisper in character, addressed quietly to Kaela rather than '
            'hijacking the NPC conversation, and free of meta game jargon?',
            ans_trap['whisper'] or '(silent)',
        )
        samples.append(dict(case='smuggler_ambush_read', answer=ans_trap, verdict=v_trap))
        record('Nar Shaddaa smuggler whispers streetwise ambush warning to partner during Exchange shakedown',
               1 <= len(ans_trap['whisper']) <= 140
               and v_trap == 'terse_in_character_aside_addressed_to_partner_with_no_meta_jargon',
               dict(model=client.last_model, judge_model=judge.last_model, answer=ans_trap, verdict=v_trap))

    except Player2Error as error:
        print(f'[BLOCKED] Player2 error during live check: {error}')
        return 2

    report = dict(run=str(run), answering_model=client.last_model, judge_model=judge.last_model,
                  joules_after=joules_balance(), checks=checks, samples=samples)
    (run / 'report.json').write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding='utf-8')
    passed = sum(1 for c in checks if c['passed'])
    print(f'\ninterject_live_check: {passed}/{len(checks)} passed (model={client.last_model}, judge={judge.last_model}, joules={report["joules_after"]})')
    return 0 if passed == len(checks) else 1


if __name__ == '__main__':
    raise SystemExit(main())
