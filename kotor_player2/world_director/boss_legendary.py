"""RAID-3 (#205) Phase 2: world bosses act on the shared legendary cadence.

A world boss (`catalog.BOSS_BY_ZONE`) gets its own `RaidTelegraphEngine` and a `flashpoint.LegendaryCadence` over
`flashpoint.WORLD_BOSS_LEGENDARY[zone]`, or `DEFAULT_WORLD_BOSS_LEGENDARY` for zones without a table: one 3-point pool
every 9 s, min(3, engaged players) evenly spaced chances, and no cost-2+ action over a live cost-2+ telegraph.

- **When:** only while its fight is on (below full health, a living player within ENGAGE_RADIUS_M). When the fight
  breaks off the pool and cursor reset; a new boss life starts fresh.
- **Who it aims at:** the engaged players in turn. A circle lands on the target, a cone faces it, a ring circles the
  boss.
- **How hard:** SW5e's damage dice are replaced by a level-scaled amount, (3 + cost) x the zone's level (a cost-1
  action at level 38 is 152), resolved by the engine's `aoe_resolve` like every raid telegraph.
- **Not here:** the Dune Sea krayt (`mmo_krayt.manages_zone`), whose hunt runs its own kit (EVENT-2), and bosses a
  flashpoint manages.
- **Lethal gear checks win:** no cost-2+ action starts while a GEARCHECK-1 check telegraph is live.
- **Legendary Resistance:** each fight starts with `flashpoint.LEGENDARY_RESIST_PER_ATTEMPT` charges, refilled when a
  fight starts after the last one broke off (a wipe, or everyone walked away).
"""
from __future__ import annotations

import math

from .. import flashpoint as fp_mod
from .. import mmo_krayt as krayt_mod

ENGAGE_RADIUS_M = 20.0
DEFAULT_LEVEL = 20
FIRST_ACTION_DELAY_SEC = 4.0


def action_amount(level: int, cost: int) -> int:
    return max(20, int(round(max(1, int(level or DEFAULT_LEVEL)) * (3 + int(cost)))))


def actions_for_zone(zone_id: str) -> tuple:
    return fp_mod.WORLD_BOSS_LEGENDARY.get(str(zone_id or ''), fp_mod.DEFAULT_WORLD_BOSS_LEGENDARY)


def _engaged_players(clients, by_id, bpos) -> list[tuple[str, tuple]]:
    out = []
    for c in clients or ():
        g = c.get('guest') or {}
        obj = by_id.get(g.get('id')) or {}
        if obj.get('dead') or int(g.get('hp') or 0) <= 0:
            continue
        pos = obj.get('position') or g.get('position')
        if not (isinstance(pos, (list, tuple)) and len(pos) >= 3):
            continue
        if math.dist((float(pos[0]), float(pos[1])), (float(bpos[0]), float(bpos[1]))) <= ENGAGE_RADIUS_M:
            out.append((str(g.get('name') or c.get('name') or ''), tuple(float(v) for v in pos[:3])))
    return out


class WorldBossLegendary:
    """The legendary actions of one zone's world boss. The combat loop calls `tick` while the boss lives and `reset`
    when it dies."""

    def __init__(self, daemon):
        self.daemon = daemon
        self.telegraphs = fp_mod.RaidTelegraphEngine(daemon)
        zone_id = getattr(getattr(daemon, 'zone', None), 'zone_id', '')
        self.cadence = fp_mod.LegendaryCadence(actions_for_zone(zone_id), telegraphs=self.telegraphs,
                                               initial_delay=FIRST_ACTION_DELAY_SEC)
        self._boss_id = None
        self._engaged = False
        self._level = None
        self._seq = 0

    def reset(self) -> None:
        self.telegraphs.clear_all()
        self.cadence.reset(initial_delay=FIRST_ACTION_DELAY_SEC)
        self._boss_id = None
        self._engaged = False
        self._level = None
        self._seq = 0

    def applies(self, boss: dict) -> bool:
        return bool(boss) and not boss.get('flashpoint_managed') and not krayt_mod.manages_zone(self.daemon)

    def _boss_level(self) -> int:
        if self._level is None:
            lvl = None
            fn = getattr(self.daemon, '_effective_zone_target_level', None)
            if callable(fn):
                try:
                    lvl = fn()
                except Exception:
                    lvl = None
            self._level = int(lvl) if lvl else DEFAULT_LEVEL
        return self._level

    def tick(self, boss: dict, bobj: dict, clients: list, by_id: dict, now: float, *,
             check_telegraphs=None):
        """One pass while the world boss lives. Returns the LegendaryAction started this pass, or None."""
        if not self.applies(boss):
            return None
        if boss.get('id') != self._boss_id:
            self.reset()
            self._boss_id = boss.get('id')
        self.telegraphs.tick(now, clients)
        bpos = bobj.get('position') or boss.get('anchor')
        if not bpos:
            return None
        hp = int(bobj.get('hp') or 0)
        mhp = max(int(boss.get('maxhp') or 0), int(bobj.get('maxhp') or 1))
        engaged = _engaged_players(clients, by_id, bpos) if hp < mhp else []
        if not engaged:
            if self._engaged:
                self.cadence.reset(initial_delay=FIRST_ACTION_DELAY_SEC)   # the fight broke off
            self._engaged = False
            return None
        if not self._engaged and boss.get('id') is not None:
            fp_mod.grant_legendary_resistance(self.daemon, boss['id'])   # a new attempt
        self._engaged = True
        heavy_live = self.telegraphs.has_heavy_telegraph(now) or bool(getattr(check_telegraphs, 'active', None))
        act = self.cadence.tick(now, len(engaged), heavy_live=heavy_live)
        if act is None:
            return None
        target_name, target_pos = engaged[self._seq % len(engaged)]
        self._seq += 1
        amount = action_amount(self._boss_level(), act.cost)
        facing = 0.0
        if act.shape == 'cone':
            facing = math.degrees(math.atan2(target_pos[1] - float(bpos[1]), target_pos[0] - float(bpos[0])))
        center = target_pos if act.shape == 'circle' else tuple(float(v) for v in bpos[:3])
        self.telegraphs.spawn(
            self.telegraphs.next_id(act.key or 'wb_act'), act.shape, center, act.radius, facing_deg=facing,
            arc_deg=act.arc_deg, dur_ms=act.dur_ms, color_kind=act.color_kind, inner_radius=act.inner_radius,
            effect_kind=act.effect_kind, amount=amount, label=act.name, now=now, cost=act.cost, push_m=act.push_m, shocked_sec=act.shocked_sec,
        )
        name = str(boss.get('name') or 'The world boss')
        where = {'circle': f'under {target_name}', 'cone': f'toward {target_name}'}.get(act.shape, 'around it')
        # Plain words to players, the [LEGENDARY] cost line to admins (#268).
        fp_mod.fp_callout(self.daemon, f'{name} readies {act.name} {where}. Get clear of the marked ground.',
                          self.cadence.format_log(name, act))
        return act
