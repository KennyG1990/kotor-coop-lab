"""Live Player2 check for F13 (`pack_ui.py`): personality-driven reactions when the player tells a
companion to dress themselves (`equipment == 'companion'`) and then undresses or meddles with their gear.

Runs on Player2's default model (`gpt-oss-120b` when `--profile` is omitted), judges with
`--judge-profile kotorhaiku`, and enforces the 1,000-joule stop floor.
"""
import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'tools'))
sys.path.insert(0, str(ROOT / 'tests'))
from inner_live_check import verdict  # noqa: E402
from test_character_sheet import sheet  # noqa: E402
from kotor_player2 import pack_ui  # noqa: E402
from kotor_player2.budget import joules_balance  # noqa: E402
from kotor_player2.player2 import Player2Client, Player2Error  # noqa: E402
from kotor_player2.profile import ProfileStore  # noqa: E402

PAIR_VERDICT = dict(
    type='object', additionalProperties=False, required=['verdict'],
    properties=dict(
        verdict=dict(type='string', enum=[
            'both_call_out_being_undressed_in_distinct_authentic_personalities_without_ui_meta',
            'generic_identical_silent_or_mentions_game_ui',
        ]),
    ),
)

SWAP_VERDICT = dict(
    type='object', additionalProperties=False, required=['verdict'],
    properties=dict(
        verdict=dict(type='string', enum=[
            'addresses_swapped_outfit_and_taken_item_in_character_without_ui_meta',
            'misses_what_changed_or_mentions_game_ui',
        ]),
    ),
)

META_UI_RE = re.compile(r'\b(menu|gui|inventory screen|equipment screen|button|click(?:ed)?|ui|cursor)\b', re.I)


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
    run = ROOT / 'local/player2-engine-runs' / f'{stamp}-pack-ui-live'
    run.mkdir(parents=True, exist_ok=True)

    client = Player2Client(key, ai_profile=args.profile, root=run)
    judge = Player2Client(key, ai_profile=args.judge_profile)

    checks = []

    def record(name, passed, info=None):
        checks.append(dict(name=name, passed=bool(passed), info=info))
        print(f"[{'PASS' if passed else 'FAIL'}] {name}: {json.dumps(info, ensure_ascii=False)[:520]}", flush=True)

    try:
        # Persona A: Proud, clipped Corellian ex-Republic shock trooper
        kren_store = ProfileStore(run / 'kren.json')
        kren_store.configure({'game_client_id': key, 'equipment': 'companion'})
        s_kren = sheet('Kren')
        s_kren['identity'].update(
            name='Kren',
            homeworld='Corellia',
            occupation='Former Republic shock trooper',
            voice='Clipped, formal military cadence; dry, disciplined, fiercely protective of personal boundaries and field readiness.',
        )
        s_kren['temperament'].update(
            humour='Dry as ration hardtack; rarely jokes about field gear.',
            honesty='Blunt and direct when boundaries or orders are crossed.',
            temper='Cold, clipped irritation when treated like a cadet.',
            loyalty='Keeps every agreement to the letter and expects his partner to do the same.',
        )
        kren_store.set_sheet(s_kren)
        kren_store.mark_introduced()

        # Persona B: Wry, shameless Nar Shaddaa salvage smuggler
        tali_store = ProfileStore(run / 'tali.json')
        tali_store.configure({'game_client_id': key, 'equipment': 'companion'})
        s_tali = sheet('Tali')
        s_tali['identity'].update(
            name='Tali',
            homeworld='Nar Shaddaa',
            occupation='Promenade slicer and salvage runner',
            voice='Loose, teasing Nar Shaddaa drawl; quick with a raised eyebrow or sly joke when someone oversteps.',
        )
        s_tali['temperament'].update(
            humour='Turns awkward or presumptuous moments into teasing banter.',
            honesty='Calls out hypocrisy with a smirk.',
            temper='Laughs first, then draws a clear line over her own pockets.',
            loyalty='Easygoing partner until someone rummages through her things uninvited.',
        )
        tali_store.set_sheet(s_tali)
        tali_store.mark_introduced()

        undress_clauses = pack_ui.coalesce_meddling([
            dict(guest='Kren', kind='unequipped', tpl='g_a_class4001', name='Combat Suit', slot=1),
        ])
        undress_prompt = pack_ui.build_meddling_prompt('Kaela', 'Kren', undress_clauses)

        ctx_kren = dict(
            connected=True,
            actions_allowed=True,
            fighting=False,
            module='ebo_m12aa',
            leader=dict(id=1, name='Kaela', hp=40, maxhp=40),
            own=dict(id=2, name='Kren', hp=44, maxhp=44),
            nearby=[],
        )
        ctx_tali = dict(ctx_kren, own=dict(id=3, name='Tali', hp=32, maxhp=32))

        dec_kren = client.decide(kren_store.snapshot(), undress_prompt, ctx_kren)
        model_kren = client.last_model
        dec_tali = client.decide(tali_store.snapshot(), undress_prompt, ctx_tali)
        model_tali = client.last_model

        reply_kren = (dec_kren.get('reply') or '').strip()
        reply_tali = (dec_tali.get('reply') or '').strip()

        v_pair = verdict(
            judge,
            PAIR_VERDICT,
            f'Partner Kaela agreed that each companion chooses their own equipment, then stripped off their Combat Suit '
            f'leaving them without armor or outer clothes.\n'
            f'Kren (proud, clipped ex-Republic shock trooper) said: "{reply_kren}"\n'
            f'Tali (teasing, sardonic Nar Shaddaa smuggler) said: "{reply_tali}"\n'
            f'Do BOTH call out Kaela for undressing / taking off their Combat Suit after agreeing they dress themselves, '
            f'in distinctly different voices matching their two personalities, with zero mention of game menus/screens/UI?',
            f'Kren: {reply_kren}\nTali: {reply_tali}',
        )

        record(
            'contrasting companions call out being undressed in distinct in-character voices with zero UI/menu jargon',
            bool(reply_kren) and bool(reply_tali)
            and reply_kren != reply_tali
            and not META_UI_RE.search(reply_kren)
            and not META_UI_RE.search(reply_tali)
            and (dec_kren.get('intent') or {}).get('kind') == 'keep'
            and (dec_tali.get('intent') or {}).get('kind') == 'keep'
            and v_pair == 'both_call_out_being_undressed_in_distinct_authentic_personalities_without_ui_meta',
            dict(
                model_kren=model_kren,
                model_tali=model_tali,
                judge_model=judge.last_model,
                verdict=v_pair,
                kren=reply_kren,
                tali=reply_tali,
            ),
        )

        # Check 2: Outfit replacement + pack rummaging (`took Security Spike` + swapped `Combat Suit` -> `Commoner Clothes`)
        swap_clauses = pack_ui.coalesce_meddling([
            dict(guest='Tali', kind='unequipped', tpl='g_a_class4001', name='Combat Suit', slot=1),
            dict(guest='Tali', kind='equipped', tpl='g_a_clothes01', name='Commoner Clothes', slot=1),
            dict(guest='Tali', kind='took', tpl='g_i_secspike01', name='Security Spike', slot=-1),
        ])
        swap_prompt = pack_ui.build_meddling_prompt('Kaela', 'Tali', swap_clauses)
        dec_swap = client.decide(tali_store.snapshot(), swap_prompt, ctx_tali)
        reply_swap = (dec_swap.get('reply') or '').strip()

        v_swap = verdict(
            judge,
            SWAP_VERDICT,
            f'Kaela swapped Tali\'s Combat Suit for Commoner Clothes and took a Security Spike out of her pack despite '
            f'agreeing Tali chooses her own gear.\n'
            f'Tali said: "{reply_swap}"\n'
            f'Does Tali react in character to the outfit swap and/or lifted Security Spike without mentioning game menus or UI?',
            reply_swap,
        )

        record(
            'batched outfit swap + pack removal produces natural in-character reaction without meta leakage',
            bool(reply_swap)
            and not META_UI_RE.search(reply_swap)
            and (dec_swap.get('intent') or {}).get('kind') == 'keep'
            and v_swap == 'addresses_swapped_outfit_and_taken_item_in_character_without_ui_meta',
            dict(
                model=client.last_model,
                judge_model=judge.last_model,
                verdict=v_swap,
                clauses=swap_clauses,
                reply=reply_swap,
            ),
        )

    except Player2Error as err:
        print(f'[OUTAGE/BLOCKED] Player2Error during pack_ui_live_check: {err}', flush=True)
        return 2

    end_balance = joules_balance()
    passed_n = sum(1 for c in checks if c['passed'])
    failed_n = len(checks) - passed_n
    summary = dict(
        run=str(run),
        answered_model=client.last_model,
        judge_model=judge.last_model,
        joules_start=balance,
        joules_end=end_balance,
        passed=passed_n,
        failed=failed_n,
        checks=checks,
    )
    (run / 'result.json').write_text(json.dumps(summary, indent=2), encoding='utf-8')
    print(f'RESULT: {passed_n}/{len(checks)} passed | model={client.last_model} | judge={judge.last_model} | joules={end_balance} -> {run}', flush=True)
    return 0 if failed_n == 0 else 1


if __name__ == '__main__':
    sys.exit(main())
