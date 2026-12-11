"""Forged item properties and synthesis session steps."""
from __future__ import annotations

from .catalog import (
    ALLOWLISTED_HARD_CC_RIDERS,
    ALLOWLISTED_SOFT_RIDERS,
    AUGMENT_ESSENCES,
    AXES,
    CHASSIS_FRAMES,
    CONDITION_MODIFIERS,
    CRAFT_FLAG_CORRUPTED,
    CRAFT_FLAG_MASTERWORK,
    CRAFT_FLAG_REQUIRES_ATTUNEMENT,
    GADGET_CATALOG,
    IMPRINTABLE_FEATS,
    RAID_CATALYSTS,
)
from .rules_attunement import item_requires_gear_attune
from .rules_crystals import (
    with_essence_props,
    check_essence_fit_cap,
    derive_crystal_grade,
)
from .rules_gadgets import (
    gadget_point_cost,
    gadget_power_level,
)
from .rules_implants import (
    _is_gear2_ion_side_effect,
    build_implant_properties,
)
from .rules_quality import (
    build_turn_condition,
    derive_quality_tier,
)


def validate_on_hit_rider(prop: dict) -> tuple[bool, str]:
    """Validate an `on_hit` rider against CRAFT-0/CRAFT-8 DC and proc-chance caps."""
    if not isinstance(prop, dict) or str(prop.get('kind') or '').strip().lower() != 'on_hit':
        return False, 'property kind is not on_hit'
    sub = str(prop.get('subtype') or '').strip().lower()
    raw_dc = int(prop.get('value') if prop.get('value') is not None else 14)
    raw_chance = int(prop.get('chance') if prop.get('chance') is not None else 25)
    if sub in ALLOWLISTED_HARD_CC_RIDERS:
        if raw_dc < 10 or raw_dc > 14:
            return False, f"on_hit hard-CC DC {raw_dc} must be 10..14"
        if raw_chance < 1 or raw_chance > 25:
            return False, f"on_hit hard-CC chance {raw_chance} must be 1..25"
        return True, ''
    if sub in ALLOWLISTED_SOFT_RIDERS:
        if raw_dc < 10 or raw_dc > 18:
            return False, f"on_hit soft rider DC {raw_dc} must be 10..18"
        if raw_chance < 1 or raw_chance > 50:
            return False, f"on_hit soft rider chance {raw_chance} must be 1..50"
        return True, ''
    return False, f"unknown on_hit subtype '{sub}' refused"


def derive_forged_properties(
    *,
    frame_key: str,
    quality: int,
    stability: int,
    subcomponents: list[dict],
    catalyst_id: str | None = None,
    essence_id: str | None = None,
    feat_key: str | None = None,
    gear_attunement_enabled: bool = False,
    crystal_grade: str = '',
    implant_modules: int = 0,
    implant_level: int = 1,
    augment_modules: list | None = None,
    wearer_level: int = 12,
    k2_available: bool = True,
    gadget_id: str | None = None,
) -> tuple[list[dict], int, str]:
    """Translate synthesis Quality, Stability, 3 Sub-Components, Essence, Catalyst & Feat into bounded reone properties."""
    frame = CHASSIS_FRAMES[frame_key]
    tier = derive_quality_tier(quality, stability)
    if tier == 'Degraded':
        return [], 0, tier

    if frame_key == 'implant':
        mods = list(augment_modules) if augment_modules else [{'id': 'skill_chip', 'skill': 'treat_injury'}]
        ok_imp, _err_imp, imp_props, imp_extra_flags = build_implant_properties(
            mods,
            level=wearer_level,
            implant_level=implant_level,
            k2_available=k2_available,
        )
        if not ok_imp:
            return [], 0, 'Invalid'
        mod_cnt = len(mods)
        flags = imp_extra_flags
        if tier in ('Masterwork', 'Corrupted'):
            flags |= CRAFT_FLAG_MASTERWORK
        if tier == 'Corrupted':
            flags |= CRAFT_FLAG_CORRUPTED
            ion_head = [p for p in imp_props if _is_gear2_ion_side_effect(p)]
            non_ion = [p for p in imp_props if not _is_gear2_ion_side_effect(p)]
            room_corrupt = max(0, 6 - len(ion_head) - 2)
            imp_props = ion_head + non_ion[:room_corrupt] + [
                {'kind': 'damage_vulnerability', 'subtype': 'energy', 'value': 50},
                {'kind': 'decreased_save', 'subtype': 'all', 'value': 2},
            ]
        if item_requires_gear_attune(
            gear_attunement_enabled=gear_attunement_enabled,
            tier=tier,
            quality=quality,
            props=imp_props,
            frame_key='implant',
            catalyst_id=catalyst_id,
            crystal_grade=crystal_grade,
            implant_modules=mod_cnt,
        ):
            flags |= CRAFT_FLAG_REQUIRES_ATTUNEMENT
        return imp_props[:6], flags, tier

    # Average 4 axes across the 3 sub-components
    avg_axes = {}
    for axis in AXES:
        vals = [int((sc.get('stats') or {}).get(axis, 500)) for sc in (subcomponents or ())]
        avg_axes[axis] = int(round(sum(vals) / len(vals))) if vals else 500

    corrupted = (tier == 'Corrupted')
    masterwork = (tier in ('Masterwork', 'Corrupted'))
    cat = RAID_CATALYSTS.get(catalyst_id or '')
    ess = AUGMENT_ESSENCES.get(essence_id or '')

    props: list[dict] = []
    # 1. Primary stat scaled gently so Masterwork + Catalyst lands cleanly ~1.30x-1.50x Tier-5 vendor
    atk_bonus = 1
    dmg_val: int | str = 2
    ac_bonus = 1
    dr_amt = 0
    if quality >= 910 or (cat and quality >= 830):
        atk_bonus = 4
        dmg_val = '1d8' if avg_axes['conductivity'] >= 650 else '1d6'
        ac_bonus = 4
        dr_amt = 10 if avg_axes['density'] >= 780 else 5
    elif quality >= 850:
        atk_bonus = 3
        dmg_val = '1d6'
        ac_bonus = 3
        dr_amt = 5
    elif quality >= 720:
        atk_bonus = 3
        dmg_val = '1d6'
        ac_bonus = 2
        dr_amt = 5 if avg_axes['density'] >= 650 else 0
    elif quality >= 550:
        atk_bonus = 2
        dmg_val = '1d4'
        ac_bonus = 2
    else:
        atk_bonus = 1
        dmg_val = 2
        ac_bonus = 1

    if corrupted:
        # Deliberate over-tune risk-reward: +1 offense tier bump capped inside reone limits
        atk_bonus = min(5, atk_bonus + 1)
        if avg_axes['conductivity'] >= 720 and dmg_val == '1d8':
            dmg_val = '2d4'

    # Axis identity bonus element (or crystal essence override on sabers)
    elem = 'energy'
    if avg_axes['conductivity'] >= 780 and avg_axes['resonance'] >= 740:
        elem = 'fire'
    elif avg_axes['conductivity'] >= 760:
        elem = 'ion'
    if ess and ess.get('element') and frame_key in ('lightsaber', 'shortsaber'):
        elem = str(ess['element'])

    saber_grade = ''
    saber_dc = 0
    if frame_key in ('lightsaber', 'shortsaber'):
        saber_grade, saber_dc = derive_crystal_grade(quality, tier, catalyst_id=catalyst_id)

    if frame_key in ('lightsaber', 'shortsaber', 'vibroblade'):
        props.append({'kind': 'attack_bonus', 'value': atk_bonus})
        props.append({'kind': 'damage_bonus', 'subtype': elem, 'value': dmg_val})
        if quality >= 760 and avg_axes['resonance'] >= 720 and not corrupted:
            props.append({'kind': 'blaster_deflect' if frame_key != 'vibroblade' else 'save_bonus',
                          'subtype': 'reflex', 'value': 2})
        elif quality >= 720 and not corrupted:
            props.append({'kind': 'skill_bonus', 'subtype': 'awareness' if frame_key == 'vibroblade' else 'persuade', 'value': 3})
    elif frame_key in ('armor', 'robe'):
        props.append({'kind': 'ac_bonus', 'value': ac_bonus})
        if frame_key == 'armor' and dr_amt > 0:
            props.append({'kind': 'damage_reduction', 'subtype': '1', 'value': dr_amt})
        elif frame_key == 'robe':
            fr_val = 18 if quality >= 850 else 14
            props.append({'kind': 'force_resistance', 'value': fr_val})
            if quality >= 750:
                props.append({'kind': 'regen_fp', 'value': 2 if quality >= 900 else 1})
        if quality >= 720 and avg_axes['stability'] >= 650:
            props.append({'kind': 'save_bonus', 'subtype': 'all', 'value': 2 if quality >= 860 else 1})
    elif frame_key == 'gadget':
        gkey = str(gadget_id or 'overload').strip().lower()
        gmeta = GADGET_CATALOG.get(gkey)
        if gmeta is None or int(gmeta.get('phase') or 1) != 1:
            return [], 0, 'Invalid'
        gp_lvl = gadget_power_level(int(gmeta['base_level']), quality, tier, catalyst_id=catalyst_id)
        props.append({
            'kind': 'activate_gadget',
            'subtype': gkey,
            'value': int(gmeta['row']),
            'power_level': gp_lvl,
            'cost': gadget_point_cost(gp_lvl),
        })
        props.append({'kind': 'save_bonus', 'subtype': 'reflex', 'value': 2 if quality >= 850 else 1})
        if quality >= 650:
            props.append({'kind': 'skill_bonus', 'subtype': 'computer_use', 'value': 3 if quality >= 850 else 2})
        if quality >= 760 and not corrupted:
            props.append({'kind': 'ac_bonus', 'value': 2 if quality >= 900 else 1})
    else:  # blaster / pistol
        props.append({'kind': 'attack_bonus', 'value': atk_bonus})
        props.append({'kind': 'damage_bonus', 'subtype': 'ion' if avg_axes['conductivity'] >= 750 else 'energy', 'value': dmg_val})
        if quality >= 760 and avg_axes['resonance'] >= 680:
            props.append({'kind': 'ability_bonus', 'subtype': 'dex', 'value': 2 if quality >= 880 else 1})

    # 2. Optional Augment Essence slot (`CRAFT-4` + `CRAFT-8` composite & crystal essences)
    if ess and frame_key in ess['families']:
        ok_ess, _, to_add = check_essence_fit_cap(
            props,
            essence_id,
            frame_key=frame_key,
            grade_dc=saber_dc,
            max_props=5,
        )
        if ok_ess and to_add:
            props[:] = with_essence_props(props, to_add)

    # 3. Optional BonusFeat Imprint unlocked at Q >= 850 (or Q >= 780 with Raid Catalyst)
    if feat_key and feat_key in IMPRINTABLE_FEATS and frame_key in IMPRINTABLE_FEATS[feat_key]['families']:
        if (quality >= 850 or (cat and quality >= 780)) and len(props) < (4 if corrupted else 6):
            props.append({'kind': 'bonus_feat', 'subtype': feat_key})

    # 4. Corrupted Over-Tuning (`stability < 0`): add 1 Tier-S edge + 2 real drawbacks (total <= 6)
    if corrupted:
        # Leave room for 2 mandatory real drawbacks so every build pays true survivability cost
        props = props[:3]
        if frame_key in ('armor', 'robe', 'gadget'):
            sub_ab = 'int' if frame_key == 'gadget' else ('str' if frame_key == 'armor' else 'wis')
            props.append({'kind': 'ability_bonus', 'subtype': sub_ab, 'value': 3})
            props.append({'kind': 'damage_vulnerability', 'subtype': 'energy', 'value': 50})
            props.append({'kind': 'decreased_save', 'subtype': 'all', 'value': 2})
        else:
            if not any(p.get('kind') == 'massive_criticals' for p in props) and len(props) <= 3:
                props.append({'kind': 'massive_criticals', 'value': '1d10'})
            props.append({'kind': 'decreased_ac', 'value': 3})
            props.append({'kind': 'damage_vulnerability', 'subtype': 'energy', 'value': 50})

    flags = 0
    if masterwork:
        flags |= CRAFT_FLAG_MASTERWORK
    if corrupted:
        flags |= CRAFT_FLAG_CORRUPTED
    if item_requires_gear_attune(
        gear_attunement_enabled=gear_attunement_enabled,
        tier=tier,
        quality=quality,
        props=props,
        frame_key=frame_key,
        catalyst_id=catalyst_id,
        crystal_grade=(crystal_grade or saber_grade),
        implant_modules=implant_modules,
    ):
        flags |= CRAFT_FLAG_REQUIRES_ATTUNEMENT
    return props[:6], flags, tier


def _step_session_action(session: dict, action: str) -> tuple[bool, str]:
    """Advance one turn of the Workbench Synthesis mini-game (`ModMenuScreen` & CLI parity)."""
    if session.get('finished'):
        return False, 'Synthesis session already completed.'

    act = str(action or '').strip().lower()
    skills = session.get('skills') or {}
    cond = str(session.get('condition') or 'STABLE')
    cmod = CONDITION_MODIFIERS.get(cond, CONDITION_MODIFIERS['STABLE'])

    if act == 'finalize' and int(session['progress']) >= 100:
        session['finished'] = True
        session['outcome'] = 'ready'
        return True, 'Synthesis parameters locked — ready to forge!'

    if act == 'stabilize':
        left = int(session.get('stabilize_left', 0))
        if left <= 0:
            return False, 'No Flux Stabilize charges remaining (max 2 per craft).'
        med_skill = max(0, int(skills.get('treat_injury', 2)))
        stab_gain = min(38, 22 + med_skill)
        session['stabilize_left'] = left - 1
        session['stability'] = min(100, int(session['stability']) + stab_gain)
        session['progress'] = min(100, int(session['progress']) + 12)
        session['quality'] = max(1, int(session['quality']) - 6)
        msg = f'Stabilized matrix (+{stab_gain} Stability, +12% Progress, -6 Q).'
    elif act == 'weld':
        rep_skill = max(0, int(skills.get('repair', 3)))
        dp = int(round((28 + min(12, rep_skill)) * cmod['prog']))
        dq = int(round((12 + min(12, rep_skill)) * cmod['qual']))
        ds = int(round(11 * cmod['stab']))
        session['progress'] = min(100, int(session['progress']) + dp)
        session['quality'] = min(1000, int(session['quality']) + dq)
        session['stability'] = int(session['stability']) - ds
        msg = f'Steady Weld (+{dp}% Prog, +{dq} Q, -{ds} Stab).'
    elif act == 'tune':
        comp_skill = max(0, int(skills.get('computer_use', 3)))
        dp = int(round(18 * cmod['prog']))
        dq = int(round((34 + min(26, comp_skill * 2)) * cmod['qual']))
        ds = int(round(16 * cmod['stab']))
        session['progress'] = min(100, int(session['progress']) + dp)
        session['quality'] = min(1000, int(session['quality']) + dq)
        session['stability'] = int(session['stability']) - ds
        msg = f'Resonance Tune (+{dp}% Prog, +{dq} Q, -{ds} Stab).'
    elif act == 'overcharge':
        demo_skill = max(0, int(skills.get('demolitions', 2)))
        dp = int(round(20 * cmod['prog']))
        dq = int(round((58 + min(30, demo_skill * 2)) * cmod['qual']))
        ds = int(round(28 * cmod['stab']))
        session['progress'] = min(100, int(session['progress']) + dp)
        session['quality'] = min(1000, int(session['quality']) + dq)
        session['stability'] = int(session['stability']) - ds
        msg = f'Overcharge Surge (+{dp}% Prog, +{dq} Q, -{ds} Stab).'
    elif act in ('finish', 'finalize'):
        aware_skill = max(0, int(skills.get('awareness', 2)))
        dp = int(round((22 + min(8, aware_skill)) * cmod['prog']))
        dq = int(round(15 * cmod['qual']))
        ds = int(round(9 * cmod['stab']))
        session['progress'] = min(100, int(session['progress']) + dp)
        session['quality'] = min(1000, int(session['quality']) + dq)
        session['stability'] = int(session['stability']) - ds
        msg = f'Precision Finish (+{dp}% Prog, +{dq} Q, -{ds} Stab).'
    else:
        return False, f"Unknown synthesis action '{action}'."

    if int(session['stability']) < 0 and not session.get('corrupt_bonus_applied'):
        session['corrupt_bonus_applied'] = True
        session['quality'] = min(1000, int(session['quality']) + 85)
        msg += ' [CORRUPTED OVERTUNE THRESHOLD: +85 Q]'

    session['turn'] = int(session.get('turn', 1)) + 1
    session['last_log'] = msg

    if int(session['stability']) <= -35:
        session['finished'] = True
        session['outcome'] = 'blowout'
        return True, f'{msg} BLOW-OUT! Resonance collapsed (Raid Catalyst preserved cleanly).'
    if int(session['progress']) >= 100:
        session['finished'] = True
        session['outcome'] = 'ready'
        return True, f'{msg} 100% Progress reached — forging!'
    if int(session['turn']) > int(session.get('max_turns', 8)):
        session['finished'] = True
        session['outcome'] = 'timeout'
        return True, f'{msg} Synthesis timed out before 100% — degraded assembly (Catalyst preserved).'

    session['condition'] = build_turn_condition(int(session['seed']), int(session['turn']))
    return True, msg
