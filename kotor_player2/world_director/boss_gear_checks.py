"""GEARCHECK-1 (#270): lethal gear checks for world bosses.

Level 30+ world bosses are tier II. `WORLD_BOSS_CHECKS` names the checks each one runs; a boss not named runs none
(the bands below 30 wait for GEARCHECK-2, #271). A boss's checks start when its fight does (the boss below full
health with a living player near it), run on `flashpoint.BossGearCheck`'s schedule (warned 3 s ahead, then lethal to
everyone it leaves unprotected), and stop when the boss dies or the fight breaks off. The world names the threat once
per boss life, when the fight starts. When one of a boss's checks fires, the others wait at least 10 s
(`flashpoint.run_spaced_checks`). Off when the server's `boss_gear_checks` is off.
"""
from __future__ import annotations

import math

from .. import boss_checks as checks_mod
from .. import flashpoint as fp_mod

ENGAGE_RADIUS_M = 20.0


def _zakkeg_goring_charge() -> fp_mod.BossGearCheck:
    return fp_mod.BossGearCheck(
        'precision', 'the Elder Dxun Zakkeg', 'Goring Charge',
        warning=('The elder zakkeg lowers its horns for a goring charge. It will find the gap in any armour '
                 'without crit plating.'),
        threat='It hunts for the killing blow: only crit plating holds against its charge.',
        killed_phrase='The goring charge finds the gap in', radius=12.0, first_sec=20.0, every_sec=(40.0, 55.0),
        tag='zakkeg_goring',
    )


def _zakkeg_paralysing_bellow() -> fp_mod.BossGearCheck:
    return fp_mod.BossGearCheck(
        'stasis', 'the Elder Dxun Zakkeg', 'Paralysing Bellow',
        warning=('The elder zakkeg draws a great breath. Its bellow will lock anyone without a stasis dampener '
                 'where they stand.'),
        threat='Its bellow freezes its prey for the jaws: only a stasis dampener holds against it.',
        killed_phrase='The bellow freezes, and the jaws close on', radius=14.0, first_sec=40.0,
        every_sec=(45.0, 60.0), tag='zakkeg_bellow',
    )


def _storm_sovereign_tempest() -> fp_mod.BossGearCheck:
    return fp_mod.BossGearCheck(
        'lightning', 'the Shattered Storm Sovereign', 'Lightning Tempest',
        warning=('The Storm Sovereign gathers the storm into his hands. The lightning will burn through anyone '
                 'without an insulated weave.'),
        threat='He commands the storm: only an insulated weave holds against his lightning.',
        killed_phrase='The lightning tempest burns through', radius=14.0, first_sec=25.0, every_sec=(45.0, 60.0),
        tag='storm_tempest',
    )


def _storm_sovereign_firestorm() -> fp_mod.BossGearCheck:
    return fp_mod.BossGearCheck(
        'flame', 'the Shattered Storm Sovereign', 'Firestorm',
        warning=('The Storm Sovereign sets the sky alight. The firestorm will burn through anyone without a '
                 'heat-sink weave.'),
        threat='He sets the storm on fire: only a heat-sink weave holds against its flames.',
        killed_phrase='The firestorm burns through', radius=14.0, first_sec=45.0, every_sec=(45.0, 60.0),
        tag='storm_firestorm',
    )


# World boss name (world_director.catalog.BOSS_BY_ZONE) -> the checks it runs, and its row in boss_checks.BOSS_CHECKS.
# Tier II asks two checks of each boss, from the tier II wards (which drop from tier I): stasis, precision, lightning,
# flame.
# The spec's example, the Mandalorian Arena Champion, is listed for 402dxn, a safe HQ where no world boss spawns, so
# the Precision check went to the Elder Dxun Zakkeg on the same moon (401dxn, level 38).
WORLD_BOSS_CHECKS = {
    'Elder Dxun Zakkeg': dict(boss_key='zakkeg', checks=(_zakkeg_goring_charge, _zakkeg_paralysing_bellow)),
    'Shattered Storm Sovereign': dict(boss_key='storm_sovereign',
                                      checks=(_storm_sovereign_tempest, _storm_sovereign_firestorm)),
}


class WorldBossChecks:
    """The running checks of one zone's world boss. The daemon's combat loop calls `tick` while its boss lives and
    `reset` when it dies. Holds what `BossGearCheck.run` needs: `daemon`, `telegraphs`, `last_check`."""

    def __init__(self, daemon):
        self.daemon = daemon
        self.telegraphs = fp_mod.RaidTelegraphEngine(daemon)
        self.last_check = None
        self._last_clients: list = []
        self._boss_id = None
        self._checks: list = []
        self._engaged = False
        self._announced = False

    def reset(self) -> None:
        self.telegraphs.clear_all()
        for chk in self._checks:
            chk.reset()
        self._boss_id = None
        self._checks = []
        self._engaged = False
        self._announced = False

    def _player_near(self, clients, by_id, bpos) -> bool:
        for c in clients or ():
            g = c.get('guest') or {}
            obj = by_id.get(g.get('id')) or {}
            if obj.get('dead') or int(g.get('hp') or 0) <= 0:
                continue
            pos = obj.get('position') or g.get('position')
            if isinstance(pos, (list, tuple)) and len(pos) >= 3 and \
                    math.dist((float(pos[0]), float(pos[1])), (float(bpos[0]), float(bpos[1]))) <= ENGAGE_RADIUS_M:
                return True
        return False

    def tick(self, boss: dict, bobj: dict, clients: list, by_id: dict, now: float) -> bool:
        """One pass while the world boss lives. Returns True when a check started this pass."""
        if not checks_mod.enabled(self.daemon):
            return False
        spec = WORLD_BOSS_CHECKS.get(str(boss.get('name') or ''))
        if spec is None:
            return False
        if boss.get('id') != self._boss_id:
            self.reset()
            self._boss_id = boss.get('id')
            self._checks = [make() for make in spec['checks']]
        self.telegraphs.tick(now, clients)
        bpos = bobj.get('position') or boss.get('anchor')
        if not bpos:
            return False
        hp = int(bobj.get('hp') or 0)
        mhp = max(int(boss.get('maxhp') or 0), int(bobj.get('maxhp') or 1))
        engaged = hp < mhp and self._player_near(clients, by_id, bpos)
        if not engaged:
            if self._engaged:
                for chk in self._checks:
                    chk.reset()       # the fight broke off: the timers start again when it resumes
            self._engaged = False
            return False
        self._engaged = True
        if not self._announced:
            self._announced = True
            for chk in self._checks:
                chk.announce(self.daemon)
        return fp_mod.run_spaced_checks(self, self._checks, bpos, clients, now)
