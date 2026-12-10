"""Cybernetic implant rules: module caps, install DCs and properties."""
from __future__ import annotations

from .catalog import (
    AUGMENT_MODULES,
    CRAFT_FLAG_UNARMOURED_ONLY,
    IMPLANT_ABILITY_SAVE_MAP,
    IMPLANT_TIER_BASES,
    KOTOR_ABILITIES,
    KOTOR_SKILLS,
)
from .rules_attunement import gear_attune_slots


def _is_gear2_ion_side_effect(prop: dict) -> bool:
    """Return True iff `prop` is a non-socketed GEAR-2 implant ion side effect."""
    if not isinstance(prop, dict):
        return False
    kind = str(prop.get('kind') or '').strip().lower()
    sub = str(prop.get('subtype') or '').strip().lower()
    return (kind == 'save_edge' and sub == 'vs_ion') or (kind == 'damage_vulnerability' and sub == 'ion')


def list_available_augment_modules(*, k2_available: bool = True) -> list[dict]:
    """Return `GEAR-2` cybernetic augmentation presets permitted for the active game data."""
    out = []
    for mid, meta in AUGMENT_MODULES.items():
        if meta.get('k2_only') and not k2_available:
            continue
        out.append({'module_id': mid, **dict(meta)})
    return out


def implant_module_cap(level: int, implant_level: int = 1) -> int:
    """Return max cybernetic modules (`min(4, proficiency, implant_base_max)`)."""
    ilvl = int(implant_level or 1)
    base = IMPLANT_TIER_BASES.get(ilvl)
    if base is None:
        return 0
    prof = gear_attune_slots(level)
    return min(4, int(prof), int(base['max_modules']))


def implant_install_dc(quality: int, tier: str, catalyst_id: str | None = None) -> int:
    """Map CRAFT-8 quality tiers onto SW5e implant installation Treat Injury DCs (`10 / 14 / 18 / 22 / 26 / 30`)."""
    t = str(tier or '').strip()
    q = int(quality or 0)
    has_cat = bool(str(catalyst_id or '').strip())
    if has_cat and q >= 830:
        return 30
    if q >= 910:
        return 26
    if t == 'Masterwork' or q >= 850:
        return 22
    if t == 'Superior' or q >= 720:
        return 18
    if t == 'Fine' or q >= 550:
        return 14
    return 10


def build_implant_properties(
    modules: list[dict | str],
    *,
    level: int = 12,
    implant_level: int = 1,
    k2_available: bool = True,
) -> tuple[bool, str, list[dict], int]:
    """Build ordered `GEAR-2` ion side effects + augmentation modules respecting level, base & 6-prop caps."""
    ilvl = int(implant_level or 1)
    if ilvl not in IMPLANT_TIER_BASES:
        return False, f"Invalid implant_level '{implant_level}' (must be 1, 2, or 3).", [], 0
    if not isinstance(modules, (list, tuple)) or len(modules) < 1:
        return False, 'Cybernetic implant requires at least 1 augmentation module.', [], 0

    cap = implant_module_cap(level, ilvl)
    if len(modules) > 4:
        return False, f"Implant cannot exceed hard 4-module cybernetic limit (requested {len(modules)}).", [], 0
    if len(modules) > cap:
        return False, f"Level {ilvl} implant at hero Lv {level} supports max {cap} module(s) (requested {len(modules)}).", [], 0

    # Side effects are emitted FIRST and cannot be removed (`GEAR-2` / `CRAFT-6`)
    props: list[dict] = []
    if len(modules) >= 2:
        props.append({'kind': 'save_edge', 'subtype': 'vs_ion', 'value': 'dis'})
    if len(modules) >= 4:
        props.append({'kind': 'damage_vulnerability', 'subtype': 'ion', 'value': 50})

    extra_flags = 0
    seen_subdermal = False
    for raw_mod in modules:
        mod = {'id': raw_mod} if isinstance(raw_mod, str) else dict(raw_mod or {})
        mid = str(mod.get('id') or mod.get('module_id') or '').strip().lower()
        mspec = AUGMENT_MODULES.get(mid)
        if mspec is None:
            return False, f"Unknown cybernetic module '{mid}'.", [], 0
        if mspec.get('k2_only') and not k2_available:
            return False, f"{mspec['name']} requires KotOR II content (unavailable in KotOR I-only mode).", [], 0

        if mid == 'ability_enhancement_basic':
            b_ab = str(mod.get('bonus_ability') or 'str').strip().lower()
            p_ab = str(mod.get('penalty_ability') or 'cha').strip().lower()
            if b_ab not in KOTOR_ABILITIES or p_ab not in KOTOR_ABILITIES or b_ab == p_ab:
                return False, 'Ability Enhancement (Basic) requires two distinct valid KotOR abilities.', [], 0
            props.append({'kind': 'ability_bonus', 'subtype': b_ab, 'value': 1})
            props.append({'kind': 'decreased_ability', 'subtype': p_ab, 'value': 1})
        elif mid == 'ability_package':
            ab = str(mod.get('ability') or 'dex').strip().lower()
            if ab not in KOTOR_ABILITIES:
                return False, f"Unknown ability '{ab}' for Ability Package.", [], 0
            props.append({'kind': 'ability_bonus', 'subtype': ab, 'value': 1})
            props.append({'kind': 'save_edge', 'subtype': IMPLANT_ABILITY_SAVE_MAP[ab], 'value': 'adv'})
        elif mid == 'skills_package':
            sks = list(mod.get('skills') or ('computer_use', 'repair'))
            if len(sks) != 2:
                return False, 'Skills Enhancement Package requires exactly 2 distinct KotOR skills.', [], 0
            s1, s2 = str(sks[0]).strip().lower(), str(sks[1]).strip().lower()
            if s1 not in KOTOR_SKILLS or s2 not in KOTOR_SKILLS or s1 == s2:
                return False, 'Skills Enhancement Package requires two distinct valid KotOR skills.', [], 0
            props.append({'kind': 'skill_bonus', 'subtype': s1, 'value': 2})
            props.append({'kind': 'skill_bonus', 'subtype': s2, 'value': 2})
        elif mid in ('subdermal_armor_mk1', 'subdermal_armor_mk2'):
            if seen_subdermal:
                return False, 'Only one Integrated Subdermal Armor module may be installed per implant.', [], 0
            seen_subdermal = True
            extra_flags |= CRAFT_FLAG_UNARMOURED_ONLY
            props.append({'kind': 'ac_bonus', 'value': int(mspec['ac_bonus'])})
        elif mid == 'reflex_enhancer':
            props.append({'kind': 'bonus_feat', 'subtype': 'evasion'})
        elif mid == 'skill_chip':
            sk = str(mod.get('skill') or 'treat_injury').strip().lower()
            if sk not in KOTOR_SKILLS:
                return False, f"Unknown skill '{sk}' for Focused Neural Skill Chip.", [], 0
            props.append({'kind': 'skill_bonus', 'subtype': sk, 'value': 2})
        elif mid == 'combat_sensor':
            props.append({'kind': 'attack_bonus', 'value': 1})
        elif mid == 'adrenal_filter':
            sv = str(mod.get('save') or 'fortitude').strip().lower()
            if sv not in ('fortitude', 'reflex', 'will'):
                return False, f"Unknown save '{sv}' for Adrenal Stabilizer Filter.", [], 0
            props.append({'kind': 'save_bonus', 'subtype': sv, 'value': 1})

    if len(props) > 6:
        return False, f"Implant configuration requires {len(props)} properties, exceeding 6-property engine cap.", [], 0
    return True, '', props, extra_flags
