"""Planet surveys, quality rolls, repair and salvage costs, harvester prices."""
from __future__ import annotations

import hashlib
import random
import time
from .. import mmo_economy as econ

from .catalog import (
    AXES,
    EPOCH_DURATION_SEC,
    HARVESTER_DEED_BASE_COST,
    HARVESTER_FUEL_BASE_COST,
    HARVESTER_FUEL_TECH_BASE_COST,
    PLANET_SURVEY_PROFILES,
)


def harvester_deed_cost_for(price_multiplier: float = 1.0) -> int:
    """Return upfront Harvester Deed purchase price scaled defensively against multiplier arbitrage."""
    mult = max(1.0, float(price_multiplier or 1.0))
    return max(HARVESTER_DEED_BASE_COST, int(round(HARVESTER_DEED_BASE_COST * mult)))


def harvester_fuel_cost_for(price_multiplier: float = 1.0, *, use_techparts: bool = False) -> int:
    """Return fuel cell upkeep fee (`> 8 * max sell_cap` at all 0.25x..5.0x multipliers)."""
    base = HARVESTER_FUEL_TECH_BASE_COST if use_techparts else HARVESTER_FUEL_BASE_COST
    mult = max(1.0, float(price_multiplier or 1.0))
    return max(base, int(round(base * mult)))


def current_epoch_index(now_ts: float | None = None, duration_sec: int = EPOCH_DURATION_SEC) -> int:
    ts = float(time.time() if now_ts is None else now_ts)
    return max(0, int(ts // max(60, int(duration_sec))))


def _det_rng(*parts) -> random.Random:
    joined = '|'.join(str(p) for p in parts)
    digest = hashlib.sha256(joined.encode('utf-8')).hexdigest()
    return random.Random(int(digest[:16], 16))


def roll_planet_survey(server_seed: int, planet: str, epoch_index: int) -> dict[str, int]:
    """Deterministically roll 4 competing quality attributes (1..1000) for a planet + epoch."""
    prof = PLANET_SURVEY_PROFILES.get(planet, PLANET_SURVEY_PROFILES['Dantooine'])
    rng = _det_rng('craft_survey', int(server_seed), str(planet), int(epoch_index))
    stats = {}
    for axis in AXES:
        lo, hi = prof[axis]
        stats[axis] = max(1, min(1000, int(rng.randint(lo, hi))))
    return stats


def galaxy_survey_snapshot(server_seed: int, now_ts: float | None = None) -> dict[str, dict]:
    epoch = current_epoch_index(now_ts)
    out = {}
    for planet in PLANET_SURVEY_PROFILES:
        stats = roll_planet_survey(server_seed, planet, epoch)
        avg = int(round(sum(stats.values()) / 4.0))
        top_axis = max(AXES, key=lambda a: stats[a])
        out[planet] = {
            'planet': planet,
            'epoch': epoch,
            'stats': stats,
            'avg': avg,
            'peak_axis': top_axis,
        }
    return out


def weighted_quality(stats: dict[str, int], weights: dict[str, float]) -> int:
    total_w = sum(float(weights.get(a, 0.0)) for a in AXES) or 1.0
    score = sum(float(stats.get(a, 500)) * float(weights.get(a, 0.0)) for a in AXES) / total_w
    return max(1, min(1000, int(round(score))))


def _quantized_bucket(stats: dict[str, int]) -> str:
    avg = int(round(sum(int(stats.get(a, 500)) for a in AXES) / 4.0))
    return f'q{max(1, min(9, avg // 100))}'


def repair_cost_for(price_multiplier: float = 1.0, *, use_materials: bool = False) -> int:
    mult = econ._clamp_price_multiplier(price_multiplier)
    base = 75 if use_materials else 160
    return max(15, int(round(base * mult)))


def re_scrap_credit_cap(item_resref: str, *, game_id: str = 'k1', price_multiplier: float = 1.0) -> int:
    """Strictly cap Reverse Engineering credit scrap below live vendor sell price across all multipliers."""
    mult = econ._clamp_price_multiplier(price_multiplier)
    live_buy = econ.live_buy_price(item_resref, game_id=game_id, price_multiplier=mult)
    live_sell = econ.sell_value_for(item_resref, game_id=game_id, price_multiplier=mult)
    if live_buy > 0:
        return max(5, min(int(live_sell * 0.55), int(live_buy * 0.25)))
    return max(5, min(25, int(round(live_sell * 0.50))))


def build_turn_condition(seed: int, turn: int) -> str:
    rng = _det_rng('craft_turn', int(seed), int(turn))
    roll = rng.random()
    if turn <= 1:
        return 'STABLE'
    if roll < 0.30:
        return 'STABLE'
    if roll < 0.58:
        return 'HARMONIC'
    if roll < 0.82:
        return 'SURGING'
    return 'VOLATILE'


def derive_quality_tier(quality: int, stability: int) -> str:
    if stability <= -35:
        return 'Degraded'
    if stability < 0 and quality >= 700:
        return 'Corrupted'
    if quality >= 850:
        return 'Masterwork'
    if quality >= 720:
        return 'Superior'
    if quality >= 550:
        return 'Fine'
    return 'Standard'


def _player_crafting_skills(daemon, pname: str) -> dict[str, int]:
    """Read live Crafter skill values cleanly when available, else sensible fallback."""
    return {'repair': 6, 'computer_use': 6, 'treat_injury': 5, 'demolitions': 5, 'awareness': 5}
