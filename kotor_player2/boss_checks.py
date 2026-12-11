"""GEARCHECK-1 (#270): boss checks keyed on crafted stats.

Ken's decisions (2026-12-11), recorded in docs/specs/gearcheck-1-boss-gear-checks-keyed-on-crafted-stats.md:

1. A failed check kills. It is always telegraphed about 3 s ahead.
2. Only crafted gear passes. The engine's `aoe_resolve check:<kind>` counts a crafted ward (one of the two
   active crafted kinds) or a non-item source such as a Force power; a retail, vendor or dropped item never passes.
3. Players learn what a fight needs from the world's voice, never a command.
4. Each tier's wards drop from the tier below.
5. The Player2 companion follows the same rules: it is a guest, so a check reads it like any player.

A check is one `aoe_resolve` over the fight area with `check:<immunity>` (plus `damage` when protected players
should feel it). This module reads the answer and kills the unprotected through the `kill` op.

Stasis, Precision, Void, Element and Resolve checks come with their wards in later slices.
"""
from __future__ import annotations

from dataclasses import dataclass

TELEGRAPH_MS = 3000  # decision 1: about three seconds of warning


@dataclass(frozen=True)
class CheckKind:
    key: str        # the check's name in boss tables
    immunity: str   # the engine's gearCheckImmunities word
    ward: str       # the crafting essence that answers it
    ward_name: str  # how players hear the ward named
    threat: str     # how the world names the threat, in plain words


CHECK_KINDS: dict[str, CheckKind] = {
    'mind': CheckKind('mind', 'mind', 'mind_ward', 'a mind ward', 'a will that breaks minds'),
    'toxin': CheckKind('toxin', 'poison', 'antitoxin_filter', 'an antitoxin filter', 'venom'),
    'terror': CheckKind('terror', 'fear', 'steadfast_core', 'a steadfast core', 'terror'),
}

# Which checks each boss runs (the ladder is data, not code). The krayt is tier III.
BOSS_CHECKS: dict[str, dict] = {
    'krayt': dict(tier=3, checks=('terror', 'toxin')),
}

# Decision 4: a ward drops from the bosses one tier below the first boss that checks it. World bosses at level 30
# and up are tier II, below the krayt (tier III), so they drop its wards. GEARCHECK-2 (#271) reshapes this ladder
# into 10-level bands once Ken picks.
WARD_DROP_MIN_BOSS_LEVEL: dict[str, int] = {
    'antitoxin_filter': 30,
    'steadfast_core': 30,
}
WARD_DROP_CHANCE = 0.35


def check_kind(key: str) -> CheckKind:
    kind = CHECK_KINDS.get(str(key or '').strip().lower())
    if kind is None:
        raise KeyError(f'unknown boss check {key!r}')
    return kind


def check_effect(key: str, *, damage_protected: bool = False) -> str:
    """The `aoe_resolve` effect for a check: `check:<immunity>`, with `damage+` when protected players take a hit."""
    word = check_kind(key).immunity
    return f'damage+check:{word}' if damage_protected else f'check:{word}'


def wards_dropped_by(boss_level: int) -> tuple[str, ...]:
    """The ward essences a world boss of this level can drop (decision 4)."""
    return tuple(w for w, lvl in WARD_DROP_MIN_BOSS_LEVEL.items() if int(boss_level or 0) >= lvl)


def settle(sandbox_op, key: str, res: dict | None, gid_by_name: dict) -> dict:
    """After a check's `aoe_resolve`: kill every unprotected player (decision 1) and report who was what.

    `sandbox_op` is the daemon's op call (raises RuntimeError on refusal); `gid_by_name` maps player names to guest
    object ids. `uncrafted` names players whose only immunity came from an uncrafted item (decision 2).
    """
    res = res or {}
    protected = [str(n) for n in (res.get('protected') or ())]
    unprotected = [str(n) for n in (res.get('unprotected') or ())]
    uncrafted = [str(n) for n in (res.get('uncrafted') or ())]
    killed = []
    for name in unprotected:
        gid = gid_by_name.get(name)
        if not gid:
            continue
        try:
            out = sandbox_op('kill', int(gid)) or {}
        except RuntimeError:
            continue
        if out.get('dead', True):
            killed.append(name)
    return dict(kind=check_kind(key).key, protected=protected, unprotected=unprotected, uncrafted=uncrafted,
                killed=killed)


def names(items) -> str:
    """'Ann', 'Ann and Bo', 'Ann, Bo and Cy'."""
    items = [str(x) for x in items]
    if len(items) <= 1:
        return ''.join(items)
    return ', '.join(items[:-1]) + ' and ' + items[-1]


def outcome_admin_line(boss: str, label: str, result: dict) -> str:
    """The raw admin line for a resolved check, with who passed and who did not."""
    line = (f"[CHECK] {boss} {label} ({result['kind']}): protected {result['protected'] or '-'}; "
            f"killed {result['killed'] or '-'}")
    if result.get('uncrafted'):
        line += f"; uncrafted immunity only {result['uncrafted']}"
    return line
