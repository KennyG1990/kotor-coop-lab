"""Adversarial D20 Combat Balance & Economy Simulator for KotOR MMO Deep Crafting (`CRAFT-0`..`CRAFT-4`).

Tests Vanilla Tier 1..5 gear vs crafted Standard / Fine / Superior / Masterwork / Masterwork+Catalyst /
Corrupted Over-Tuned / Worn (<20) across 6 adversarial archetypes using exact `reone` D20 attack, crit,
DR/soak, resistance, blaster deflection, Force Resistance, On-Hit CC, and HP survivability rules.

Explicitly audits for:
  - Weak tiers (`Standard` < 0.85x T3, `Masterwork` < 1.12x T5, `Catalyst` < 1.25x T5)
  - Overpowered weapons/procs (`DPS > 1.55x T5`, `Boss Stun/CC uptime > 15%`)
  - Overpowered tanks (`Boss hit chance < 20%` or `DR mitigation > 60%`)
  - Toothless Corrupted drawbacks (`Survivability penalty < 20% EHP loss`)
  - Economic infinite-credit / RE / vendor arbitrage loops (`0.25x..5.0x` multiplier sweep)
"""
from __future__ import annotations

from dataclasses import dataclass, field
import math
from pathlib import Path
import random
import sys

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from kotor_player2 import mmo_crafting as craft_mod  # noqa: E402
from kotor_player2 import mmo_economy as econ_mod  # noqa: E402
from kotor_player2 import mmo_vendors as vendors_mod  # noqa: E402


@dataclass
class CombatLoadout:
    name: str
    weapon_dice: tuple[int, int] = (2, 8)
    attacks_per_round: int = 3
    offhand_penalty_mh: int = -2
    offhand_penalty_oh: int = -2
    crit_threat_base: int = 2  # 19-20
    crit_mult: int = 2
    base_ab: int = 19         # Lv15 Guardian BAB 15 + STR +4
    base_ac: int = 24         # 10 + Def + Armor Base + Dex
    max_hp: int = 210
    fort_save: int = 13
    ref_save: int = 11
    will_save: int = 11
    props: list[dict] = field(default_factory=list)
    attenuated: bool = False


def _is_negative_prop(prop: dict) -> bool:
    return prop.get('kind') in (
        'damage_vulnerability', 'decreased_ac', 'decreased_save',
        'decreased_ability', 'decreased_skill', 'attack_penalty',
    )


def _roll_damage_spec(rng: random.Random, val) -> float:
    if isinstance(val, (int, float)):
        return float(val)
    s = str(val or '0').lower().strip()
    if 'd' in s:
        n_s, d_s = s.split('d', 1)
        n, d = int(n_s), int(d_s)
        return float(sum(rng.randint(1, d) for _ in range(n)))
    return float(int(s or 0))


def simulate_combat_build(
    loadout: CombatLoadout,
    *,
    rounds: int = 4000,
    seed: int = 101,
    boss_ac: int = 28,
    boss_ab: int = 24,
    boss_dmg_range: tuple[int, int] = (24, 38),
    boss_dmg_type: str = 'energy',
    boss_dr: int = 5,
    boss_fort: int = 14,
    boss_will: int = 13,
    boss_caster_level: int = 16,
    boss_spell_dc: int = 24,
) -> dict:
    rng = random.Random(seed)
    active_props = [
        p for p in loadout.props
        if not loadout.attenuated or _is_negative_prop(p)
    ]

    atk_bonus = 0
    ac_delta = 0
    dr_flat = 0
    vuln_energy = 0.0
    save_delta = 0
    force_res = 0
    regen_fp = 0
    keen = False
    has_toughness = False
    has_dueling = False
    has_twf = False
    massive_crit_vals: list = []
    bonus_dmg_specs: list = []
    on_hits: list[dict] = []
    ability_bonuses: dict[str, int] = {}

    for p in active_props:
        k = p.get('kind')
        sub = str(p.get('subtype') or '').lower()
        v = p.get('value')
        if k in ('attack_bonus', 'enhancement'):
            atk_bonus = max(atk_bonus, int(v or 0))
        elif k == 'ac_bonus':
            ac_delta += int(v or 0)
        elif k == 'decreased_ac':
            ac_delta -= int(v or 0)
        elif k == 'damage_reduction':
            dr_flat = max(dr_flat, int(v or 0))
        elif k == 'damage_vulnerability' and sub in ('energy', 'blaster', 'universal'):
            vuln_energy += float(int(v or 0)) / 100.0
        elif k == 'save_bonus' and sub in ('all', 'will', 'fortitude', 'reflex'):
            save_delta += int(v or 0)
        elif k == 'decreased_save' and sub in ('all', 'will', 'fortitude', 'reflex'):
            save_delta -= int(v or 0)
        elif k == 'force_resistance':
            force_res = max(force_res, int(v or 0))
        elif k == 'regen_fp':
            regen_fp += int(v or 0)
        elif k == 'keen':
            keen = True
        elif k == 'massive_criticals':
            massive_crit_vals.append(v)
        elif k == 'damage_bonus':
            bonus_dmg_specs.append(v)
        elif k == 'on_hit':
            on_hits.append(p)
        elif k == 'ability_bonus':
            ability_bonuses[sub] = ability_bonuses.get(sub, 0) + int(v or 0)
        elif k == 'bonus_feat':
            if sub == 'toughness':
                has_toughness = True
            elif sub == 'dueling':
                has_dueling = True
            elif sub in ('double_weapon_fighting', 'two_weapon_fighting'):
                has_twf = True

    str_mod = ability_bonuses.get('str', 0) // 2
    dex_mod = ability_bonuses.get('dex', 0) // 2
    con_mod = ability_bonuses.get('con', 0) // 2
    hp_pool = loadout.max_hp + con_mod * 15 + (15 if has_toughness else 0)
    eff_ac = loadout.base_ac + ac_delta + dex_mod + (1 if has_dueling else 0)
    eff_ab = loadout.base_ab + atk_bonus + max(str_mod, dex_mod) + (1 if has_dueling else 0)
    mh_pen = 0 if (has_twf or loadout.attacks_per_round <= 3) else loadout.offhand_penalty_mh
    threat = loadout.crit_threat_base * (2 if keen else 1)

    total_dmg_dealt = 0.0
    total_boss_dmg_taken = 0.0
    boss_hits = 0
    boss_swings = 0
    boss_stunned_rounds = 0
    boss_stun_remaining = 0
    spell_casts = 0
    spell_resists = 0

    for _ in range(rounds):
        # Player swings
        if boss_stun_remaining > 0:
            boss_stunned_rounds += 1
            boss_stun_remaining -= 1
        for sw in range(loadout.attacks_per_round):
            pen = mh_pen if sw < loadout.attacks_per_round - 1 else (0 if loadout.attacks_per_round <= 3 else (0 if has_twf else loadout.offhand_penalty_oh))
            d20 = rng.randint(1, 20)
            hit = (d20 == 20) or (d20 != 1 and (d20 + eff_ab + pen) >= boss_ac)
            if not hit:
                continue
            crit = False
            if d20 >= (21 - threat):
                conf = rng.randint(1, 20)
                if (conf == 20) or ((conf + eff_ab + pen) >= boss_ac):
                    crit = True
            phys = sum(rng.randint(1, loadout.weapon_dice[1]) for _ in range(loadout.weapon_dice[0])) + str_mod + 4
            if crit:
                phys *= loadout.crit_mult
                for mc in massive_crit_vals:
                    phys += _roll_damage_spec(rng, mc)
            # Energy bonuses do not get crit-multiplied in KotOR D20
            ebonus = sum(_roll_damage_spec(rng, bs) for bs in bonus_dmg_specs)
            dealt = max(0.0, float(phys) - boss_dr) + ebonus
            total_dmg_dealt += dealt

            for oh in on_hits:
                sub_oh = str(oh.get('subtype') or '').lower()
                dc = int(oh.get('value') or 16)
                # Engine cap: 25% proc chance 1-2r for hard CC
                chance = 0.50 if sub_oh == 'slow' else 0.25
                if rng.random() < chance:
                    save_need = boss_fort if sub_oh == 'paralyze' else boss_will
                    sroll = rng.randint(1, 20)
                    if sroll == 1 or (sroll != 20 and (sroll + save_need) < dc):
                        if sub_oh in ('stun', 'paralyze', 'fear', 'confusion'):
                            boss_stun_remaining = max(boss_stun_remaining, 2)

        # Boss swings (2 attacks/round)
        for _ in range(2):
            boss_swings += 1
            bd20 = rng.randint(1, 20)
            bhit = (bd20 == 20) or (bd20 != 1 and (bd20 + boss_ab) >= eff_ac)
            if bhit:
                boss_hits += 1
                raw = float(rng.randint(boss_dmg_range[0], boss_dmg_range[1]))
                raw *= (1.0 + vuln_energy)
                mit = max(1.0, raw - dr_flat)
                total_boss_dmg_taken += mit

        # Every 3rd round boss casts a Force Power at boss_spell_dc
        if boss_swings % 6 == 0:
            spell_casts += 1
            resisted = False
            if force_res > 0:
                sr_roll = rng.randint(1, 20) + boss_caster_level
                if sr_roll < force_res:
                    resisted = True
                    spell_resists += 1
            if not resisted:
                wroll = rng.randint(1, 20)
                saved = (wroll == 20) or (wroll != 1 and (wroll + loadout.will_save + save_delta) >= boss_spell_dc)
                sdmg = 36.0 * (0.5 if saved else 1.0) * (1.0 + vuln_energy * 0.5)
                total_boss_dmg_taken += sdmg

    dps = total_dmg_dealt / rounds
    dtps = total_boss_dmg_taken / rounds
    ehp_rounds_to_die = hp_pool / max(0.1, dtps)
    boss_hit_pct = boss_hits / max(1, boss_swings)
    mitigation_pct = 1.0 - (dtps / ((sum(boss_dmg_range) / 2.0) * 1.0 + 6.0))
    return {
        'name': loadout.name,
        'eff_ab': eff_ab,
        'eff_ac': eff_ac,
        'hp_pool': hp_pool,
        'dps': round(dps, 2),
        'dtps': round(dtps, 2),
        'ehp_ttd_rounds': round(ehp_rounds_to_die, 2),
        'boss_hit_pct': round(boss_hit_pct, 3),
        'stun_uptime_pct': round(boss_stunned_rounds / rounds, 3),
        'spell_resist_pct': round(spell_resists / max(1, spell_casts), 3),
        'regen_fp_per_min': regen_fp * 20,
    }


def _dummy_subs(q: int) -> list[dict]:
    return [
        {'sub_id': 's1', 'kind': 'emitter_matrix', 'stats': {'conductivity': q, 'density': q, 'resonance': q, 'stability': q}},
        {'sub_id': 's2', 'kind': 'focusing_chamber', 'stats': {'conductivity': q, 'density': q, 'resonance': q, 'stability': q}},
        {'sub_id': 's3', 'kind': 'power_core', 'stats': {'conductivity': q, 'density': q, 'resonance': q, 'stability': q}},
    ]


def run_balance_audit() -> dict:
    # 1. Weapon Progression Curve vs Vanilla T1 / T3 / T5
    t1_vbro = simulate_combat_build(CombatLoadout('Vanilla T1 Vibroblade', weapon_dice=(1, 10), base_ab=17, props=[]))
    t3_saber = simulate_combat_build(CombatLoadout('Vanilla T3 Echani/Crystal', weapon_dice=(2, 8), props=[{'kind': 'attack_bonus', 'value': 2}, {'kind': 'damage_bonus', 'subtype': 'energy', 'value': 2}]))
    t5_master = simulate_combat_build(CombatLoadout('Vanilla T5 Master Saber+Upari', weapon_dice=(2, 8), props=[{'kind': 'attack_bonus', 'value': 3}, {'kind': 'damage_bonus', 'subtype': 'energy', 'value': '1d6'}]))

    std_p, _, _ = craft_mod.derive_forged_properties(frame_key='lightsaber', quality=480, stability=40, subcomponents=_dummy_subs(480))
    fine_p, _, _ = craft_mod.derive_forged_properties(frame_key='lightsaber', quality=640, stability=35, subcomponents=_dummy_subs(640))
    sup_p, _, _ = craft_mod.derive_forged_properties(frame_key='lightsaber', quality=780, stability=30, subcomponents=_dummy_subs(780))
    mw_p, _, _ = craft_mod.derive_forged_properties(frame_key='lightsaber', quality=880, stability=25, subcomponents=_dummy_subs(880), essence_id='keen_edge', feat_key='dueling')
    cat_p, _, _ = craft_mod.derive_forged_properties(frame_key='lightsaber', quality=940, stability=20, subcomponents=_dummy_subs(900), catalyst_id='star_forge_alloy', essence_id='ion_capacitor', feat_key='dueling')
    corr_p, _, _ = craft_mod.derive_forged_properties(frame_key='lightsaber', quality=950, stability=-12, subcomponents=_dummy_subs(890), catalyst_id='star_forge_alloy', essence_id='keen_edge')
    stun_p, _, _ = craft_mod.derive_forged_properties(frame_key='lightsaber', quality=920, stability=15, subcomponents=_dummy_subs(880), essence_id='slow_resonator')
    stun_p_manual = list(stun_p[:3]) + [{'kind': 'on_hit', 'subtype': 'stun', 'value': 14}]

    c_std = simulate_combat_build(CombatLoadout('Crafted Standard (Q480)', props=std_p))
    c_fine = simulate_combat_build(CombatLoadout('Crafted Fine (Q640)', props=fine_p))
    c_sup = simulate_combat_build(CombatLoadout('Crafted Superior (Q780)', props=sup_p))
    c_mw = simulate_combat_build(CombatLoadout('Crafted Masterwork+Keen (Q880)', props=mw_p))
    c_cat = simulate_combat_build(CombatLoadout('Crafted MW+Catalyst+Ion (Q940)', props=cat_p))
    c_corr = simulate_combat_build(CombatLoadout('Crafted Corrupted Over-Tune (Q950)', props=corr_p))
    c_stun = simulate_combat_build(CombatLoadout('Adversarial On-Hit Stun DC14 (C++ Cap)', props=stun_p_manual))
    c_worn = simulate_combat_build(CombatLoadout('Corrupted Worn (<20 Dur)', props=corr_p, attenuated=True))

    # 2. Beskar Tank Survivability vs Vanilla T5 Matrix/Battle Plate
    t5_tank = simulate_combat_build(CombatLoadout('Vanilla T5 Tank Armor', base_ac=27, props=[{'kind': 'ac_bonus', 'value': 2}]))
    mw_arm_p, _, _ = craft_mod.derive_forged_properties(frame_key='armor', quality=920, stability=25, subcomponents=_dummy_subs(880), catalyst_id='star_forge_alloy', essence_id='beskar_weave', feat_key='toughness')
    c_tank = simulate_combat_build(CombatLoadout('Crafted MW Beskar Tank (DR10+Toughness)', base_ac=27, props=mw_arm_p))

    # 3. Corrupted Blaster Glass Cannon
    t5_blaster = simulate_combat_build(CombatLoadout('Vanilla T5 Disruptor', weapon_dice=(1, 10), crit_threat_base=2, base_ab=19, props=[{'kind': 'attack_bonus', 'value': 3}, {'kind': 'damage_bonus', 'subtype': 'energy', 'value': '1d6'}]))
    corr_bls_p, _, _ = craft_mod.derive_forged_properties(frame_key='blaster', quality=930, stability=-14, subcomponents=_dummy_subs(870), catalyst_id='malachor_conduit', essence_id='keen_edge')
    c_corr_blaster = simulate_combat_build(CombatLoadout('Crafted Corrupted Blaster', weapon_dice=(1, 10), crit_threat_base=2, base_ab=19, props=corr_bls_p))

    # 4. Consular Force Robe (Force Resistance + Regen)
    robe_p, _, _ = craft_mod.derive_forged_properties(frame_key='robe', quality=930, stability=30, subcomponents=_dummy_subs(900), catalyst_id='nihilus_void_essence', essence_id='force_conduit', feat_key='iron_will')
    c_robe = simulate_combat_build(CombatLoadout('Crafted MW Consular Robe (FR18)', base_ac=23, props=robe_p))

    # 5. Economic Arbitrage Check across all multipliers 0.25..5.0
    econ_issues = []
    for mult in (0.25, 0.5, 1.0, 2.0, 5.0):
        for resref in ('g_w_lghtsbr01', 'g_a_class6001', 'g_w_blstrrfl001', 'g_w_vbroswrd01'):
            scrap = craft_mod.re_scrap_credit_cap(resref, price_multiplier=mult)
            live_buy = econ_mod.live_buy_price(resref, price_multiplier=mult)
            if live_buy > 0 and scrap >= live_buy:
                econ_issues.append(f'RE scrap {scrap} >= live_buy {live_buy} for {resref}@{mult}x')
        for skey, sspec in craft_mod.SUBCOMPONENT_RECIPES.items():
            bid = vendors_mod.max_npc_bid('g_i_parts01', price_multiplier=mult, crafted_material_value=sspec['craft_cost'])
            if bid >= sspec['craft_cost']:
                econ_issues.append(f'Subcomp {skey} npc_bid {bid} >= cost {sspec["craft_cost"]}@{mult}x')
        for fkey, fspec in craft_mod.CHASSIS_FRAMES.items():
            rr = fspec['k1_resref']
            bid = vendors_mod.max_npc_bid(rr, price_multiplier=mult, crafted_material_value=fspec['base_cost'])
            if bid >= fspec['base_cost']:
                econ_issues.append(f'Frame {fkey}({rr}) npc_bid {bid} >= base_cost {fspec["base_cost"]}@{mult}x')
        for rkey, rspec in craft_mod.CONSUMABLE_RECIPES.items():
            max_q = int(rspec['base_qty']) + 1
            for gid_tag, rr_key in (('k1', 'k1_resref'), ('k2', 'k2_resref')):
                rr = rspec[rr_key]
                bid = vendors_mod.max_npc_bid(rr, game_id=gid_tag, price_multiplier=mult)
                max_payout = max_q * bid
                if max_payout >= int(rspec['craft_cost']):
                    econ_issues.append(
                        f'Consumable {rkey}({gid_tag}:{rr}) max {max_q}x{bid}={max_payout} >= cost {rspec["craft_cost"]}@{mult}x'
                    )
        deed_cost = craft_mod.harvester_deed_cost_for(mult)
        if deed_cost < craft_mod.HARVESTER_DEED_BASE_COST:
            econ_issues.append(f'Harvester deed_cost {deed_cost} < base@{mult}x')
        max_cycle_units = int(craft_mod.HARVESTER_FUEL_CYCLES) * 2
        for fam, fmeta in craft_mod.MATERIAL_FAMILIES.items():
            raw_cap = int(fmeta['sell_cap'])
            scaled_unit_sell = max(raw_cap, int(round(raw_cap * max(1.0, float(mult)))))
            max_cell_dump = max_cycle_units * scaled_unit_sell
            for tech_flag in (False, True):
                fuel_cost = craft_mod.harvester_fuel_cost_for(mult, use_techparts=tech_flag)
                if max_cell_dump >= fuel_cost:
                    econ_issues.append(
                        f'Harvester {fam} (tech={tech_flag}) max dump {max_cycle_units}x{scaled_unit_sell}={max_cell_dump} >= fuel {fuel_cost}@{mult}x'
                    )

    # Balance Envelopes & Honest Critique Flags
    t5_dps = t5_master['dps']
    findings = []

    def check_envelope(label: str, val: float, lo: float | None, hi: float | None, desc: str):
        if lo is not None and val < lo:
            findings.append(f'[WEAK] {label}: {val} < min {lo} ({desc})')
        elif hi is not None and val > hi:
            findings.append(f'[OP] {label}: {val} > max {hi} ({desc})')

    check_envelope('Standard vs T3', c_std['dps'] / t3_saber['dps'], 0.85, 1.15, 'Standard should match ~T3 vendor')
    check_envelope('Fine vs T5', c_fine['dps'] / t5_dps, 0.85, 1.12, 'Fine bridges T3->T5')
    check_envelope('Superior vs T5', c_sup['dps'] / t5_dps, 0.95, 1.18, 'Superior competes near T5')
    check_envelope('Masterwork vs T5', c_mw['dps'] / t5_dps, 1.12, 1.38, 'Masterwork beats T5 without breaking boss D20')
    check_envelope('MW+Catalyst vs T5', c_cat['dps'] / t5_dps, 1.25, 1.50, 'Raid-Catalyst BiS target ~1.30x-1.50x T5')
    check_envelope('Corrupted Offense vs T5', c_corr['dps'] / t5_dps, 1.28, 1.60, 'Corrupted Over-Tune cap <= 1.60x T5')
    corr_ehp_ratio = c_corr['ehp_ttd_rounds'] / t5_master['ehp_ttd_rounds']
    check_envelope('Corrupted Survivability Ratio', corr_ehp_ratio, 0.45, 0.80, 'Corrupted MUST pay >=20% EHP penalty (ratio <=0.80)')
    corr_bls_ehp_ratio = c_corr_blaster['ehp_ttd_rounds'] / t5_blaster['ehp_ttd_rounds']
    check_envelope('Corrupted Blaster EHP Ratio', corr_bls_ehp_ratio, 0.45, 0.80, 'Ranged Corrupted MUST also pay >=20% EHP penalty')
    check_envelope('Stun Uptime vs Boss', c_stun['stun_uptime_pct'], 0.0, 0.15, 'On-Hit CC must stay <= 15% uptime vs bosses')
    if c_tank['boss_hit_pct'] < 0.20:
        findings.append(f"[OP] Beskar Tank Boss Hit %: {c_tank['boss_hit_pct']} < min 0.2 (Raid Boss must retain >=20% hit rate vs BiS Tank)")
    elif c_tank['boss_hit_pct'] > 0.80:
        findings.append(f"[WEAK] Beskar Tank Boss Hit %: {c_tank['boss_hit_pct']} > max 0.8 (BiS Tank armor AC must reduce Raid Boss hit rate <= 80%)")
    tank_dtps_ratio = c_tank['dtps'] / t5_tank['dtps']
    check_envelope('Tank DTPS Mitigation Ratio', 1.0 - tank_dtps_ratio, 0.10, 0.60, 'Tank DR+AC must not cut >60% damage vs T5')
    check_envelope('Consular Force Resist %', c_robe['spell_resist_pct'], 0.05, 0.45, 'FR18 provides partial spell defense without immunity')
    if econ_issues:
        findings.extend(f'[OP-ECON] {e}' for e in econ_issues)

    return {
        'archetypes': {
            't1_vibroblade': t1_vbro,
            't3_saber': t3_saber,
            't5_master_saber': t5_master,
            'crafted_standard': c_std,
            'crafted_fine': c_fine,
            'crafted_superior': c_sup,
            'crafted_masterwork_keen': c_mw,
            'crafted_mw_catalyst_ion': c_cat,
            'crafted_corrupted_overtune': c_corr,
            'crafted_worn_attenuated': c_worn,
            'adversarial_stun_dc18': c_stun,
            't5_tank': t5_tank,
            'crafted_mw_beskar_tank': c_tank,
            't5_blaster': t5_blaster,
            'crafted_corrupted_blaster': c_corr_blaster,
            'crafted_mw_consular_robe': c_robe,
        },
        'ratios': {
            'std_vs_t3_dps': round(c_std['dps'] / t3_saber['dps'], 3),
            'fine_vs_t5_dps': round(c_fine['dps'] / t5_dps, 3),
            'sup_vs_t5_dps': round(c_sup['dps'] / t5_dps, 3),
            'mw_vs_t5_dps': round(c_mw['dps'] / t5_dps, 3),
            'mw_cat_vs_t5_dps': round(c_cat['dps'] / t5_dps, 3),
            'corrupted_vs_t5_dps': round(c_corr['dps'] / t5_dps, 3),
            'corrupted_ehp_ratio': round(corr_ehp_ratio, 3),
            'corrupted_blaster_ehp_ratio': round(corr_bls_ehp_ratio, 3),
            'tank_boss_hit_pct': c_tank['boss_hit_pct'],
            'tank_mitigation_vs_t5': round(1.0 - tank_dtps_ratio, 3),
            'worn_vs_corrupted_dps': round(c_worn['dps'] / c_corr['dps'], 3),
        },
        'econ_issues': econ_issues,
        'findings': findings,
        'all_envelopes_passed': len(findings) == 0,
    }


if __name__ == '__main__':
    import json
    res = run_balance_audit()
    print(json.dumps(res['ratios'], indent=2))
    print('FINDINGS:', res['findings'])
    raise SystemExit(0 if res['all_envelopes_passed'] else 1)
