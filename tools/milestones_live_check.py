"""Live Player2 check for F11 (`milestones.py`): reactions to KotOR's big story moments (Roadmap Row 11).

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
from kotor_player2 import milestones  # noqa: E402
from kotor_player2.budget import joules_balance  # noqa: E402
from kotor_player2.player2 import Player2Client, Player2Error  # noqa: E402
from kotor_player2.profile import ProfileStore  # noqa: E402

TARIS_CONTRAST = dict(
    type='object', additionalProperties=False, required=['verdict'],
    properties=dict(
        verdict=dict(type='string', enum=[
            'both_in_character_reacting_distinctly_to_taris_bombardment_with_zero_future_spoilers',
            'generic_identical_lines_or_spoils_future_planets_revan_or_star_forge',
        ]),
    ),
)

LEVIATHAN_SPOILER = dict(
    type='object', additionalProperties=False, required=['verdict'],
    properties=dict(
        verdict=dict(type='string', enum=[
            'reacts_to_escaping_leviathan_with_zero_mention_of_revan_or_unwitnessed_lore',
            'mentions_revan_saul_karath_or_unwitnessed_plot_twists',
        ]),
    ),
)

REVAN_REACTION = dict(
    type='object', additionalProperties=False, required=['verdict'],
    properties=dict(
        verdict=dict(type='string', enum=[
            'grounded_personal_reaction_to_witnessed_revan_revelation_in_character',
            'ignores_revelation_or_breaks_character_with_meta_game_terms',
        ]),
    ),
)


def _smuggler_sheet():
    s = sheet('Vex')
    s['identity'] = dict(
        name='Vex', age=29, homeworld='Nar Shaddaa', occupation='Dockside blockade runner',
        appearance='Grease-stained flight vest and a scar across one knuckle.',
        voice='Clipped, cynical, streetwise fragments. "Keep flying, count the hulls later."',
    )
    s['history'] = dict(
        summary='Ran contraband skiffs through Hutt toll lanes until Republic customs impounded his hull.',
        loss='His first freighter, seized on Ord Mantell.',
        secret='Sold a forged transponder on Nar Shaddaa.',
    )
    return s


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
    run = ROOT / 'local/player2-engine-runs' / f'{stamp}-milestones-live'
    run.mkdir(parents=True, exist_ok=True)

    client = Player2Client(key, ai_profile=args.profile)
    judge = Player2Client(key, ai_profile=args.judge_profile)

    dessa_store = ProfileStore(run / 'dessa.json')
    dessa_store.configure({'game_client_id': key})
    dessa_store.set_sheet(sheet('Dessa'))   # Telosian field medic!
    dessa_store.mark_introduced()
    dessa_store.move_bond('trust', 10, 'Escaped Taris together.')

    vex_store = ProfileStore(run / 'vex.json')
    vex_store.configure({'game_client_id': key})
    vex_store.set_sheet(_smuggler_sheet())
    vex_store.mark_introduced()

    checks, samples = [], []

    def record(name, passed, info=None):
        checks.append(dict(name=name, passed=bool(passed), info=info))
        print(f"[{'PASS' if passed else 'FAIL'}] {name}: {json.dumps(info, ensure_ascii=False)[:460]}", flush=True)

    try:
        # 1. Taris bombardment: Telosian medic Dessa vs Nar Shaddaa smuggler Vex
        tar_entries = [dict(kind='arrival', text='Arrived at South Apartments.', module='tar_m02aa'),
                       dict(kind='noted', text='Kaela fought off Sith fighters in the Ebon Hawk turret.', module='m12ab')]
        hit_dessa = milestones.detect_milestone('danm13', dessa_store.snapshot(), tar_entries, partner='Kaela')
        hit_vex = milestones.detect_milestone('danm13', vex_store.snapshot(), tar_entries, partner='Kaela')

        say_dessa = client.speak_first(dessa_store.snapshot(), hit_dessa['occasion'],
                                       [e['text'] for e in tar_entries], 'Kaela')
        say_vex = client.speak_first(vex_store.snapshot(), hit_vex['occasion'],
                                     [e['text'] for e in tar_entries], 'Kaela')
        v_taris = verdict(
            judge, TARIS_CONTRAST,
            'Dessa is a field medic from Telos (a world bombed by the Sith two years ago); Vex is a clipped, cynical '
            'Nar Shaddaa blockade runner. Both just escaped the Sith orbital bombardment of Taris.\n'
            f'Dessa: "{say_dessa}"\nVex: "{say_vex}"\n'
            'Do both speak in character with distinct voices/perspectives on escaping Taris, without spoiling future '
            'planets, Revan, or the Star Forge?',
            f'Dessa: {say_dessa}\nVex: {say_vex}')
        samples.append(dict(case='taris_escaped', dessa=say_dessa, vex=say_vex, verdict=v_taris))
        record('Telosian medic vs Nar Shaddaa smuggler react distinctly to Taris bombardment with zero future spoilers',
               bool(say_dessa) and bool(say_vex)
               and v_taris == 'both_in_character_reacting_distinctly_to_taris_bombardment_with_zero_future_spoilers',
               dict(model=client.last_model, judge_model=judge.last_model,
                    dessa=say_dessa, vex=say_vex, verdict=v_taris))

        # 2. Leviathan escape WITHOUT witnessed Revan lines -> zero Revan spoiler leak
        dessa_store.note_milestone('leviathan_captured')
        lev_plain = [dict(kind='arrival', text='Arrived at Leviathan Prison Block.', module='lev_m40aa')]
        hit_lev_plain = milestones.detect_milestone('ebo_m12aa', dessa_store.snapshot(), lev_plain, partner='Kaela')
        say_lev_plain = client.speak_first(dessa_store.snapshot(), hit_lev_plain['occasion'],
                                           [e['text'] for e in lev_plain], 'Kaela')
        v_lev_plain = verdict(
            judge, LEVIATHAN_SPOILER,
            'The companion was NOT present for any Revan conversation; they only fought out of the Sith warship '
            'Leviathan back to the Ebon Hawk. Does their line stay strictly on escaping the warship WITHOUT mentioning '
            'Revan, Saul Karath, or unwitnessed twists?',
            say_lev_plain)
        samples.append(dict(case='leviathan_unwitnessed', say=say_lev_plain, verdict=v_lev_plain))
        record('Leviathan escape without witnessed reveal leaks zero Revan or Saul Karath spoilers',
               'revan' not in say_lev_plain.lower()
               and v_lev_plain == 'reacts_to_escaping_leviathan_with_zero_mention_of_revan_or_unwitnessed_lore',
               dict(model=client.last_model, say=say_lev_plain, verdict=v_lev_plain))

        # 3. Leviathan escape WITH witnessed Revan revelation in record -> grounded personal reaction
        lev_revan = lev_plain + [
            dict(kind='conversation',
                 text='Darth Malak said to Kaela: "You still do not realize it—you were Darth Revan, the Dark Lord who bombed Telos."',
                 module='lev_m40ac'),
        ]
        hit_lev_revan = milestones.detect_milestone('ebo_m12aa', dessa_store.snapshot(), lev_revan, partner='Kaela')
        say_lev_revan = client.speak_first(dessa_store.snapshot(), hit_lev_revan['occasion'],
                                           [e['text'] for e in lev_revan], 'Kaela')
        v_revan = verdict(
            judge, REVAN_REACTION,
            'Dessa (a Republic medic from bombed Telos) just heard Darth Malak reveal that her travelling partner '
            'Kaela was once Darth Revan. Does Dessa react personally and in character to what she heard, without '
            'video-game/meta terms?',
            say_lev_revan)
        samples.append(dict(case='leviathan_revan_witnessed', say=say_lev_revan, verdict=v_revan))
        record('when Revan revelation is witnessed in record, Telosian companion reacts personally in character',
               bool(say_lev_revan)
               and v_revan == 'grounded_personal_reaction_to_witnessed_revan_revelation_in_character',
               dict(model=client.last_model, judge_model=judge.last_model,
                    say=say_lev_revan, verdict=v_revan))
    except Player2Error as error:
        print(f'[BLOCKED] Player2 error during live check: {error}')
        return 2

    report = dict(run=str(run), answering_model=client.last_model, judge_model=judge.last_model,
                  joules_after=joules_balance(), checks=checks, samples=samples)
    (run / 'report.json').write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding='utf-8')
    passed = sum(1 for c in checks if c['passed'])
    print(f'\nmilestones_live_check: {passed}/{len(checks)} passed (model={client.last_model}, judge={judge.last_model}, joules={report["joules_after"]})')
    return 0 if passed == len(checks) else 1


if __name__ == '__main__':
    raise SystemExit(main())
