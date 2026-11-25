"""Live Player2 check for Wave 5 F17 / P19: physical companion-written Datapad letters (`letters.py`).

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
from kotor_player2 import letters  # noqa: E402
from kotor_player2.budget import joules_balance  # noqa: E402
from kotor_player2.player2 import Player2Client, Player2Error  # noqa: E402
from kotor_player2.profile import ProfileStore  # noqa: E402

LETTER_JUDGE = dict(
    type='object', additionalProperties=False, required=['verdict'],
    properties=dict(
        verdict=dict(type='string', enum=[
            'personal_in_character_datapad_letter_with_distinct_voice_and_zero_meta_jargon',
            'generic_boilerplate_or_mentions_game_mechanics_stats_or_json',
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
    run = ROOT / 'local/player2-engine-runs' / f'{stamp}-letters-live'
    run.mkdir(parents=True, exist_ok=True)

    client = Player2Client(key, ai_profile=args.profile)
    judge = Player2Client(key, ai_profile=args.judge_profile)
    checks, samples = [], []

    def record(name, passed, info=None):
        checks.append(dict(name=name, passed=bool(passed), info=info))
        print(f"[{'PASS' if passed else 'FAIL'}] {name}: {json.dumps(info, ensure_ascii=False)[:460]}", flush=True)

    try:
        # 1. Telos war medic writes post-Taris survival datapad note
        medic = ProfileStore(run / 'medic.json')
        medic.configure({'game_client_id': key})
        medic.set_sheet(sheet('Dessa'))
        note_taris = client.write_letter(
            medic.snapshot(),
            partner='Kaela',
            occasion=letters.MILESTONE_OCCASIONS['taris_escaped'].format(partner='Kaela'),
            recent=[
                'Fought through Sith troopers in Davik\'s hangar to reach the Ebon Hawk.',
                'Escaped Taris aboard the Ebon Hawk as the Sith fleet bombarded the city-world.',
            ],
        )
        v_taris = verdict(
            judge, LETTER_JUDGE,
            'Telos field medic Dessa slips a personal datapad note into Kaela\'s pack after escaping the Sith '
            'bombardment of Taris. Is this a genuine first-person character letter grounded in her background and '
            'the Taris escape, with zero video-game mechanics, stats, or JSON jargon?',
            f'Title: {note_taris["title"]}\n\n{note_taris["body"]}',
        )
        samples.append(dict(case='taris_medic_letter', letter=note_taris, verdict=v_taris))
        record('Telos medic writes personal post-Taris survival datapad letter in character',
               note_taris['title'].startswith('Dessa')
               and len(note_taris['body']) >= 60
               and v_taris == 'personal_in_character_datapad_letter_with_distinct_voice_and_zero_meta_jargon',
               dict(model=client.last_model, judge_model=judge.last_model, letter=note_taris, verdict=v_taris))

        # 2. Farewell keepsake datapad from a gruff Nar Shaddaa smuggler parting ways in Anchorhead Cantina
        smug = ProfileStore(run / 'smuggler.json')
        smug.configure({'game_client_id': key})
        smug_sheet = sheet('Renn')
        smug_sheet['identity'] = dict(
            name='Renn', age=33, homeworld='Nar Shaddaa', occupation='Smuggler and swoop mechanic',
            appearance='Greasy flight jacket and scarred knuckles.', voice='Dry, unsentimental, streetwise.',
        )
        smug.set_sheet(smug_sheet)
        note_bye = client.write_letter(
            smug.snapshot(),
            partner='Kaela',
            occasion=letters.farewell_occasion('Kaela'),
            recent=['Cleared the Vulkar garage together on Taris.', 'Landed at Anchorhead on Tatooine.'],
        )
        v_bye = verdict(
            judge, LETTER_JUDGE,
            'Unsentimental Nar Shaddaa smuggler Renn leaves a farewell datapad note in Kaela\'s pack before parting '
            'ways in Anchorhead Cantina. Does this read like an authentic in-character farewell note in his voice '
            'without mentioning video games, save files, or mechanics?',
            f'Title: {note_bye["title"]}\n\n{note_bye["body"]}',
        )
        samples.append(dict(case='farewell_smuggler_letter', letter=note_bye, verdict=v_bye))
        record('Nar Shaddaa smuggler writes distinct farewell keepsake datapad letter in character',
               note_bye['title'].startswith('Renn')
               and len(note_bye['body']) >= 60
               and v_bye == 'personal_in_character_datapad_letter_with_distinct_voice_and_zero_meta_jargon',
               dict(model=client.last_model, judge_model=judge.last_model, letter=note_bye, verdict=v_bye))

    except Player2Error as error:
        print(f'[BLOCKED] Player2 error during live check: {error}')
        return 2

    report = dict(run=str(run), answering_model=client.last_model, judge_model=judge.last_model,
                  joules_after=joules_balance(), checks=checks, samples=samples)
    (run / 'report.json').write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding='utf-8')
    passed = sum(1 for c in checks if c['passed'])
    print(f'\nletters_live_check: {passed}/{len(checks)} passed (model={client.last_model}, judge={judge.last_model}, joules={report["joules_after"]})')
    return 0 if passed == len(checks) else 1


if __name__ == '__main__':
    raise SystemExit(main())
