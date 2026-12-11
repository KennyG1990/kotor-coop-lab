"""Picking an NPC combat bark for a template, its health and tier."""
from __future__ import annotations

import random

from .catalog import (
    COMBAT_BARK_POOLS,
    _BEAST_TOKENS,
)


def select_combat_bark_for_template(tpl, *, hp_ratio=1.0, tier='mob', rng=None):
    """Pick a situational `.ssf` soundset entry, HUD pill style, and overhead line for a hostile NPC."""
    low = str(tpl or '').lower()
    chooser = (rng.choice if rng is not None else random.choice)
    if any(tok in low for tok in _BEAST_TOKENS):
        return dict(sound_entry=11, style=2 if tier == 'raid_boss' else 0, text='')
    if tier == 'raid_boss':
        pool = COMBAT_BARK_POOLS['boss_low'] if hp_ratio <= 0.45 else COMBAT_BARK_POOLS['boss_high']
        entry, text = chooser(pool)
        return dict(sound_entry=entry, style=2, text=text)
    if any(tok in low for tok in ('darkjedi', 'sith', 'revan', 'malak', 'bandon', 'nihilu', 'sion', 'traya', 'kreia', 'darkpc', 'lightsaber')):
        pool = COMBAT_BARK_POOLS['sith_low'] if hp_ratio <= 0.35 else COMBAT_BARK_POOLS['sith']
        entry, text = chooser(pool)
        return dict(sound_entry=entry, style=0, text=text)
    if 'mand' in low:
        entry, text = chooser(COMBAT_BARK_POOLS['mandalorian'])
        return dict(sound_entry=entry, style=0, text=text)
    if 'droid' in low or 'drd' in low or 'sentinel' in low:
        entry, text = chooser(COMBAT_BARK_POOLS['droid'])
        return dict(sound_entry=entry, style=0, text=text)
    entry, text = chooser(COMBAT_BARK_POOLS['gang'])
    return dict(sound_entry=entry, style=0, text=text)
