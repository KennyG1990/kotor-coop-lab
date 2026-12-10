"""Wrist gadget rules: tech points, save DCs, power levels and prop checks."""
from __future__ import annotations

from .catalog import (
    GADGET_CATALOG,
    GADGET_ROW_BASE,
    GADGET_ROW_MAX,
)


def list_phase1_gadgets() -> list[dict]:
    """Return Phase 1 `GEAR-1` wrist gadgets available for forging."""
    return [{'gadget_id': gid, **dict(meta)} for gid, meta in GADGET_CATALOG.items() if int(meta.get('phase') or 1) == 1]


def gadget_tech_point_pool(level: int, int_mod: int, *, is_tech_specialist: bool = False) -> int:
    """SW5e-aligned Tech Point pool (`level + Int` Scout/Soldier/Scoundrel, `2*level + Int` Tech Specialist)."""
    lvl = max(1, int(level or 1))
    imod = int(int_mod or 0)
    rate = (2 * lvl) if is_tech_specialist else lvl
    return max(1, rate + imod)


def gadget_save_dc(level: int, int_mod: int) -> int:
    """COMBAT-2 gadget save DC conversion (`10 + level // 2 + Int modifier`)."""
    return 10 + (max(1, int(level or 1)) // 2) + int(int_mod or 0)


def gadget_tier_from_quality(quality: int, tier: str, catalyst_id: str | None = None) -> int:
    """Map synthesis quality tier + catalyst onto gadget overcharge tier `1..6`."""
    t = str(tier or '').strip()
    q = int(quality or 0)
    has_cat = bool(str(catalyst_id or '').strip())
    if has_cat and q >= 830:
        return 6
    if q >= 910:
        return 5
    if t == 'Masterwork' or q >= 850:
        return 4
    if t == 'Superior' or q >= 720:
        return 3
    if t == 'Fine' or q >= 550:
        return 2
    return 1


def gadget_power_level(base_level: int, quality: int, tier: str, catalyst_id: str | None = None) -> int:
    """Overcharge mapping: `min(9, base_level + quality_tier - 1)`."""
    gtier = gadget_tier_from_quality(quality, tier, catalyst_id=catalyst_id)
    return min(9, max(1, int(base_level or 1) + gtier - 1))


def gadget_point_cost(power_level: int) -> int:
    """SW5e tech power point cost: `power_level + 1`."""
    return max(1, int(power_level or 1)) + 1


def gadget_scale_summary(gadget_id: str, *, power_level: int, int_mod: int = 2) -> dict:
    """Return converted COMBAT-2 mechanical scaling parameters for a Phase 1 wrist gadget."""
    gkey = str(gadget_id or '').strip().lower()
    meta = GADGET_CATALOG.get(gkey)
    if meta is None:
        return {}
    plvl = max(1, min(9, int(power_level or meta['base_level'])))
    imod = max(0, int(int_mod or 0))
    base_lvl = int(meta['base_level'])
    extra = max(0, plvl - base_lvl)
    cost = gadget_point_cost(plvl)
    out = {
        'gadget_id': gkey,
        'label': meta['label'],
        'row': int(meta['row']),
        'power_level': plvl,
        'point_cost': cost,
        'action_slot': int(meta['action_slot']),
        'concentration': bool(meta['concentration']),
        'cooldown_sec': int(meta['cooldown_sec']),
        'tech_primer': str(meta['tech_primer']),
    }
    if gkey == 'jump_jet':
        out['dash_m'] = round(1.5 * max(1, imod) + 1.5 * extra, 2)
    elif gkey == 'wire_tow':
        out['damage_dice'] = f'{2 + extra}d10'
        out['damage_type'] = 'kinetic'
        out['pull_max_m'] = 7.5
    elif gkey == 'overload':
        out['damage_dice'] = f'{2 + extra}d6'
        out['damage_type'] = 'ion'
        out['radius_m'] = 4.5
        out['push_m'] = 3.0
        out['save_type'] = 'reflex'
    elif gkey == 'kolto_dispenser':
        out['zone_radius_m'] = 1.5
        out['duration_sec'] = 30
        out['heal_dice'] = f'{1 + extra}d6'
        out['max_heals'] = max(2, 1 + imod)
        out['non_droid_only'] = True
    elif gkey == 'target_lock':
        out['bonus_damage_dice'] = '1d6'
        out['duration_sec'] = 1800
    return out


def validate_activate_gadget_prop(prop: dict, *, allow_phase2: bool = False) -> tuple[bool, str]:
    """Validate an `activate_gadget` property row stays strictly inside `GADGET_CATALOG` bounds."""
    if not isinstance(prop, dict) or str(prop.get('kind') or '').strip().lower() != 'activate_gadget':
        return False, 'property kind is not activate_gadget'
    raw_row = prop.get('value')
    try:
        row = int(raw_row)
    except (TypeError, ValueError):
        return False, f"invalid activate_gadget row '{raw_row}'"
    if row < GADGET_ROW_BASE or row > GADGET_ROW_MAX:
        return False, f"activate_gadget row {row} is outside gadget registry range ({GADGET_ROW_BASE}..{GADGET_ROW_MAX})"
    match = next((g for g in GADGET_CATALOG.values() if int(g['row']) == row), None)
    if match is None:
        return False, f"unregistered activate_gadget row {row}"
    if int(match.get('phase') or 1) != 1 and not allow_phase2:
        return False, f"gadget row {row} ({match['name']}) is Phase 2 and inactive"
    return True, ''


def validate_gadget_props(props: list[dict], *, allow_phase2: bool = False) -> tuple[bool, str]:
    """Enforce single `activate_gadget` property and max-6 property limit."""
    if len(props or ()) > 6:
        return False, 'gadget properties exceed 6-property engine cap'
    act_count = 0
    for p in (props or ()):
        if isinstance(p, dict) and str(p.get('kind') or '').strip().lower() == 'activate_gadget':
            act_count += 1
            if act_count > 1:
                return False, 'second activate_gadget property refused on single wrist gadget'
            ok_r, err_r = validate_activate_gadget_prop(p, allow_phase2=allow_phase2)
            if not ok_r:
                return False, err_r
    return True, ''
