"""World bosses, relic rifts and Revan echoes."""
from __future__ import annotations

import math
import time
from .. import factions as factions_mod
from .. import mmo_krayt as krayt_mod
from .. import world_news as news_mod

from .catalog import RELIC_CRYSTAL_LOOT


class WorldEventsMixin:
    """World bosses, relic rifts and Revan echoes."""

    def _spawn_world_boss(self, player_count=1):
        if not self.boss:
            return
        # EVENT-2: in the Dune Sea the krayt hunt replaces the 600 s world-boss respawn.
        if krayt_mod.manages_zone(self):
            return
        eff_level = self._effective_zone_target_level()
        sc_players = max(1, int(player_count))
        if eff_level is not None and eff_level >= 45:
            sc_players = max(4, sc_players)
        res = self._spawn_hostile_creature(
            self.boss['tpl'], self.boss['anchor'], boss_buff=True, tier='raid_boss', player_count=sc_players, target_level=eff_level,
        )
        if res:
            cid, _tpl, mhp = res
            self.boss['id'] = cid
            self.boss['maxhp'] = max(mhp, 2000)
            extra_mult = min(2.5, 1.0 + 0.25 * max(0, sc_players - 2))
            self.boss['base_maxhp'] = max(1, int(round(self.boss['maxhp'] / extra_mult)))
            self.boss['scaled_players'] = sc_players
            self.boss['phase'] = self.boss['total_phases']
            self.boss['dead_until'] = 0.0
            self.boss['ward_active'] = False
            self.boss['ward_triggered'] = False
            self.boss['ward_hp_floor'] = 0
            self.boss['ward_guards'] = set()
            self.boss['ward_vulnerable_until'] = 0.0
            self.boss['news_key'] = f"boss:{self.zone.zone_id}:{int(time.time())}:{getattr(self, 'boss_kills', 0)}"
            self._boss_news('awake', f"{self.boss['name']} is roaming the {news_mod.place_of(self.zone.zone_id)}",
                            admin_line=f"[WORLD BOSS] {self.boss['name']} spawned in {self.zone.zone_id}")

    def _boss_news(self, phase: str, what: str, *, admin_line: str = '') -> None:
        """A world boss is news (GUIDE-4): its footfalls shake the ground near it and locals talk of it."""
        boss = self.boss or {}
        if not hasattr(self, 'world_event') or not boss.get('news_key'):
            if admin_line and hasattr(self, '_log_admin'):
                self._log_admin(admin_line)
            return
        boss['news_phase'], boss['news_what'] = phase, what
        self.world_event('boss', phase=phase, what=what, key=boss['news_key'], name=boss.get('name') or '',
                         pos=boss.get('last_pos') or boss.get('anchor'), admin_line=admin_line)
        self._boss_news_at = time.monotonic()
        if phase in ('fallen', 'gone'):
            boss['news_key'] = ''

    def _refresh_boss_news(self, bobj: dict) -> None:
        """Keep a living boss's news fresh, and where it now stands, about once a minute."""
        boss = self.boss or {}
        if bobj.get('x') is not None and bobj.get('y') is not None:
            boss['last_pos'] = [float(bobj['x']), float(bobj['y']), float(bobj.get('z') or 0.0)]
        if boss.get('news_key') and time.monotonic() - float(getattr(self, '_boss_news_at', 0.0)) >= 60.0:
            self._boss_news(boss.get('news_phase') or 'awake', boss.get('news_what') or f"{boss.get('name')} is roaming")

    def _spawn_relic_rift(self, now, *, anchor=None):
        if self._zone_is_safe() or self.zone.kind in ('hq', 'sanctuary', 'cantina'):
            return None
        if anchor is None:
            hub = self.districts.get('hub_plaza') or (0.0, 0.0, 0.0)
            banchor = (self.boss or {}).get('anchor') or (hub[0] + 28.0, hub[1] + 18.0, hub[2])
            mid = ((hub[0] + banchor[0]) * 0.5, (hub[1] + banchor[1]) * 0.5, banchor[2])
            anchor = mid
        safe_pos = self._safe_point(anchor, clearance=0.95)
        guards = {}
        for idx, gtpl in enumerate(('g_assaultdroid01', 'g_sithtroop01')):
            gpos = self._safe_point((safe_pos[0] + (1.8 if idx == 0 else -1.8), safe_pos[1] + 1.5, safe_pos[2]), clearance=0.75)
            res = self._spawn_hostile_creature(gtpl, gpos, tier='mob')
            if res:
                gid, _tpl, gmhp = res
                guards[gid] = gmhp
        holo = self._spawn_placeable_terminal(
            self.PLC_RAKATAN_HOLO, 'mmo_rift_holo', 'rift_holo', safe_pos, 'Ancient Rakatan Holocron'
        )
        self.relic_rift = dict(
            active=True,
            pos=safe_pos,
            holo_id=(holo or {}).get('id'),
            carrier=None,
            carrier_id=None,
            guards=guards,
            capture_at=0.0,
            cooldown_until=0.0,
        )
        self._say(
            f"[HOLOCRON RIFT] An Ancient Holocron Rift erupted at ({safe_pos[0]:.0f}, {safe_pos[1]:.0f})! "
            f"Clear Relic Sentinels, claim the Holocron and hold it for {self.config.rift_hold_sec}s (+50% payout)!"
        )
        return self.relic_rift

    def _handle_rift_command(self, speaker, guest, arg, now):
        if self._zone_is_safe() or self.zone.kind in ('hq', 'sanctuary', 'cantina'):
            self._say(f"{speaker}: Holocron Rifts only form in contested wilderness zones, not {self.zone.label}.")
            return
        gpos = (guest.get('guest') or {}).get('position') or self.districts.get('hub_plaza') or (0.0, 0.0, 0.0)
        if self.relic_rift and self.relic_rift.get('active'):
            rpos = self.relic_rift['pos']
            rdist, rdir = self._compass_bearing(gpos, rpos)
            carrier = self.relic_rift.get('carrier')
            guards_left = len(self.relic_rift.get('guards') or {})
            if carrier:
                eta = max(0, int(round(float(self.relic_rift.get('capture_at') or 0.0) - now)))
                self._say(f"[HOLOCRON RIFT] Carrier: {carrier} | {eta}s to capture | {rdist:.0f}m {rdir}.")
            else:
                self._say(f"[HOLOCRON RIFT] Unclaimed ({guards_left} Sentinels defending) — {rdist:.0f}m {rdir} — claim it up close!")
            return
        cd_until = float((self.relic_rift or {}).get('cooldown_until') or 0.0)
        if cd_until > now:
            self._say(f"{speaker}: next Holocron Rift stabilizes in {int(math.ceil(cd_until - now))}s.")
            return
        self._spawn_relic_rift(now)

    def _handle_claim_command(self, speaker, guest, now):
        if not self.relic_rift or not self.relic_rift.get('active'):
            self._say(f"{speaker}: no active Holocron Rift here.")
            return
        g = guest.get('guest') or {}
        if int(g.get('hp') or 0) <= 0 or speaker in self._downed_players:
            self._say(f"{speaker}: downed players cannot claim the Holocron Relic!")
            return
        gpos = g.get('position') or [0.0, 0.0, 0.0]
        rpos = self.relic_rift['pos']
        if math.dist(gpos[:2], rpos[:2]) > 10.0:
            self._say(f"{speaker}: move within 10m of the Holocron Rift to claim it.")
            return
        cur_carrier = self.relic_rift.get('carrier')
        if cur_carrier == speaker:
            eta = max(0, int(round(float(self.relic_rift.get('capture_at') or 0.0) - now)))
            self._say(f"{speaker}: already holding the Holocron ({eta}s remaining)!")
            return
        if cur_carrier:
            self._say(f"{speaker}: {cur_carrier} holds the Holocron — defeat them in PvP to force a drop!")
            return
        cid = guest.get('id')
        tref = str(int(cid)) if cid is not None else speaker
        self.relic_rift['carrier'] = speaker
        self.relic_rift['carrier_id'] = g.get('id')
        self.relic_rift['capture_at'] = now + float(self.config.rift_hold_sec)
        try:
            self._sandbox_op('pvp', 'ffa', tref, 1)
            self._sandbox_op('vfx', 1011, tref)
        except RuntimeError:
            pass
        self._say(
            f"[HOLOCRON CLAIMED!] {speaker} seized the Relic ({self.config.rift_hold_sec}s hold timer started — flagged FFA PvP)!"
        )

    def _tick_relic_rift(self, now, clients, by_id):
        rift = self.relic_rift
        if not rift or not rift.get('active'):
            return
        guards = rift.get('guards') or {}
        for gid in list(guards.keys()):
            gobj = by_id.get(gid)
            if gobj is None or gobj.get('dead'):
                guards.pop(gid, None)
        carrier = rift.get('carrier')
        if not carrier:
            return
        c_entry = self._find_guest_by_name(clients, carrier)
        c_guest = (c_entry or {}).get('guest') or {}
        cgid = c_guest.get('id')
        cobj = by_id.get(cgid) if cgid else None
        is_dead = (c_entry is None) or int(c_guest.get('hp') or 0) <= 0 or (cobj and cobj.get('dead')) or (carrier in self._downed_players)
        if is_dead:
            drop_pos = self._safe_point(c_guest.get('position') or rift['pos'], clearance=0.85)
            rift['pos'] = drop_pos
            rift['carrier'] = None
            rift['carrier_id'] = None
            rift['capture_at'] = 0.0
            if c_entry:
                tref = str(int(c_entry['id'])) if c_entry.get('id') is not None else carrier
                try:
                    self._sandbox_op('pvp', 'ffa', tref, 0)
                except RuntimeError:
                    pass
            self._say(f"[HOLOCRON DROPPED!] {carrier} fell — the Holocron is loose at ({drop_pos[0]:.0f}, {drop_pos[1]:.0f})!")
            return
        if now >= float(rift.get('capture_at') or 0.0):
            # +50% Rift capture reward shared with nearby party members + crystal
            rift['active'] = False
            rift['carrier'] = None
            rift['carrier_id'] = None
            rift['cooldown_until'] = now + 90.0
            if rift.get('holo_id'):
                try:
                    self._sandbox_op('remove_object', int(rift['holo_id']))
                except RuntimeError:
                    pass
                rift['holo_id'] = None
            self.rifts_captured += 1
            tref = str(int(c_entry['id'])) if c_entry.get('id') is not None else carrier
            try:
                self._sandbox_op('pvp', 'ffa', tref, 0)
            except RuntimeError:
                pass
            c_party = self._party_of(carrier)
            recipients = [c_entry]
            if c_party:
                cpos = c_guest.get('position') or rift['pos']
                for mname in c_party.get('members', ()):
                    if mname == carrier:
                        continue
                    mentry = self._find_guest_by_name(clients, mname)
                    if mentry:
                        mpos = (mentry.get('guest') or {}).get('position') or cpos
                        if math.dist(mpos[:2], cpos[:2]) <= 45.0:
                            recipients.append(mentry)
            loot_tpl, loot_label = RELIC_CRYSTAL_LOOT
            echo_unlocked = []
            for rec_c in recipients:
                rname = (rec_c.get('guest') or {}).get('name') or rec_c.get('name')
                rtref = str(int(rec_c['id'])) if rec_c.get('id') is not None else rname
                self._grant_xp_and_credits(rec_c, 900, 600)
                self._give_item_to_guest(rtref, loot_tpl)
                prec = self._ensure_player(rname, mark_dirty=True)
                for fid in (prec.get('affiliations') or ()):
                    factions_mod.award_reputation(prec, fid, 75)
                if self.grant_revan_echo(rname, 'rift'):
                    echo_unlocked.append(rname)
            self._save_players()
            extra = f" [REVAN ECHO: rift unlocked for {', '.join(echo_unlocked)}!]" if echo_unlocked else ''
            self._say(
                f"[HOLOCRON CAPTURED!] {carrier} anchored the Relic (+900 XP, +600cr, +75 rep, {loot_label})!{extra}"
            )

    def grant_revan_echo(self, player_name: str, echo_key: str) -> bool:
        key = str(echo_key or '').strip().lower()
        if not key:
            return False
        prec = self._ensure_player(player_name, mark_dirty=True)
        echoes = list(prec.get('revan_echoes') or ())
        if key in echoes:
            return False
        echoes.append(key)
        prec['revan_echoes'] = sorted(set(echoes))
        self._dirty_players.add(str(player_name))
        self._save_players()
        return True
