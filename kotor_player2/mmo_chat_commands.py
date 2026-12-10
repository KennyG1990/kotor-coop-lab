"""MMO Chat Commands, Parties, PvP, Trade, Guilds, and World Click Interactions (`V080-3`)."""
import math
import time

from . import (
    conquest as conquest_mod,
    dynamic_quests as dq_mod,
    factions as factions_mod,
    mmo_bounties as bounties_mod,
    mmo_comlink as comlink_mod,
    mmo_crafting as craft_mod,
    mmo_economy as econ_mod,
    mmo_events as events_mod,
    mmo_mercenaries as merc_mod,
    mmo_raids as raids_mod,
    mmo_ship_fleet as fleet_mod,
    mmo_vendors as vendors_mod,
    sandbox as sandbox_mod,
    story_director as story_mod,
)
from .mmo_director import (
    CHEST_LOOT_TABLE,
    K2_CHEST_LOOT_TABLE,
    is_unique_item,
)


class ChatAndInteractionsMixin:
    """Chat commands (`!party`, `!guild`, `!trade`, `!pvp`, etc.), terminal clicks, and Kolto/chests."""

    @staticmethod
    def _alignment_band(val: int) -> str:
        aval = int(val)
        if aval >= 65:
            return 'Light'
        if aval <= 35:
            return 'Dark'
        return 'Neutral'

    @staticmethod
    def _diegetic_redirect_hint(vlow: str) -> str:
        if vlow in ('!travel', '!zones', '!flashpoint', '!raid', '!board'):
            return "Use your Starship / Ebon Hawk Docking Terminal at any Spaceport for off-world travel, or use Local Transit / exits on-planet."
        if vlow in ('!conquest', '!warmap', '!councils'):
            return "Inspect Warfronts & Faction Councils at a Control Beacon, Ebon Hawk Ramp, or Comlink."
        if vlow in ('!shop', '!buy', '!sell', '!bank', '!vendor', '!vendors', '!bazaar', '!trade'):
            return "Trade at physical Quartermasters, Hub Bazaars, Galactic Vault terminals, or by clicking another player."
        if vlow in ('!craft', '!re', '!repair', '!survey', '!harvester', '!harvesters'):
            return "Use a Master Crafting Workbench in hubs or click Resource Veins in the wilderness."
        if vlow in ('!join', '!jedi', '!sith', '!factions', '!rep', '!perks', '!leave', '!quest', '!hidden', '!prestige'):
            return "Speak with physical Faction HQ Leaders/Officers or open an Operations Board."
        if vlow in ('!unstuck', '!rest', '!align', '!pvp', '!peace', '!party', '!group', '!ops', '!rally', '!taunt', '!status', '!where', '!radar', '!hire', '!dismiss', '!merc', '!mercs', '!squad', '!lieutenant', '!lt', '!bounty', '!title', '!titles', '!event', '!krayt', '!holodeck', '!practice'):
            return "Use world terminals (Kolto Station, Operations Board, Combat Holodeck), click players/mercs directly, or press ESC -> Mod Menu."
        return "Player !commands are disabled. Interact physically with Ebon Hawk, terminals, NPCs, or other players."

    def _handle_holodeck_command(self, speaker: str, guest_entry: dict, arg: str, clients, now: float):
        hmgr = getattr(self, 'holodeck_mgr', None)
        if hmgr is None:
            return
        cid = guest_entry.get('id')
        parts = str(arg or '').strip().lower().split()
        sub = parts[0] if parts else ''
        if sub in ('stop', 'reset', 'end'):
            if hmgr.has_active_session():
                hmgr.stop_session(self, reason='Reset', now=now)
            else:
                self._say_to_player(speaker, guest_entry, f"{speaker}: no active Holodeck practice bout.")
            return
        if sub == 'parse':
            if cid is not None:
                comlink_mod.open_holodeck_parse_menu(self, int(cid), speaker, guest_entry)
            return
        if sub == 'join':
            _, msg = hmgr.join_active(self, speaker, guest_entry, now=now)
            self._say_to_player(speaker, guest_entry, msg)
            return
        if sub in raids_mod.HOLODECK_PRESET_BY_ID:
            _, msg = hmgr.start_bout(self, speaker, guest_entry, sub, clients=clients, now=now)
            self._say_to_player(speaker, guest_entry, msg)
            return
        if cid is not None:
            comlink_mod.open_holodeck_menu(self, int(cid), speaker, guest_entry, page=0)

    def _is_admin_player(self, speaker: str) -> bool:
        who = str(speaker or '').strip().lower()
        if not who:
            return False
        admins = {
            str(a or '').strip().lower()
            for a in (getattr(getattr(self, 'config', None), 'admin_players', None) or ())
            if str(a or '').strip()
        }
        return who in admins

    @staticmethod
    def _pvp_order_for_faction_id(fid: str) -> str:
        low = str(fid or '').strip().lower()
        if low == 'jedi_order':
            return 'jedi'
        if low == 'sith_academy':
            return 'sith'
        if low in factions_mod.FACTION_BY_ID:
            return low
        return 'none'

    @classmethod
    def _pvp_order_of(cls, prec: dict) -> str:
        fid = conquest_mod.player_primary_faction(prec or {})
        return cls._pvp_order_for_faction_id(fid)

    def _is_beacon_contestant(self, gname: str, now: float | None = None) -> bool:
        ts = time.monotonic() if now is None else float(now)
        until = float((getattr(self, '_beacon_contestant_until', None) or {}).get(gname, 0.0))
        return ts < until

    def _set_beacon_contestant(self, pname: str, guest_entry: dict | None, on: bool, duration: float = 300.0) -> None:
        if not pname:
            return
        now = time.monotonic()
        store = getattr(self, '_beacon_contestant_until', None)
        if not isinstance(store, dict):
            store = {}
            self._beacon_contestant_until = store
        if on:
            store[pname] = now + max(1.0, float(duration))
        else:
            store.pop(pname, None)
        cid = guest_entry.get('id') if isinstance(guest_entry, dict) else None
        tref = str(int(cid)) if cid is not None else pname
        try:
            self._sandbox_op('pvp', 'contest', tref, 1 if on else 0)
            if hasattr(self, '_synced_contestant'):
                self._synced_contestant[pname] = bool(on)
        except RuntimeError:
            pass

    def _is_pvp_pair_hostile(
        self,
        prec_a: dict,
        prec_b: dict,
        *,
        same_party: bool = False,
        in_sanctuary: bool = False,
        server_pvp_enabled=None,
        contestant_a: bool = False,
        contestant_b: bool = False,
    ):
        if same_party or in_sanctuary:
            return (False, 'safe')
        fid_a = conquest_mod.player_primary_faction(prec_a or {})
        fid_b = conquest_mod.player_primary_faction(prec_b or {})
        oa = self._pvp_order_for_faction_id(fid_a)
        ob = self._pvp_order_for_faction_id(fid_b)
        if fid_a and fid_b and fid_a != fid_b:
            if factions_mod.are_factions_rival(fid_a, fid_b):
                reason = 'order_war' if {fid_a, fid_b} == {'jedi_order', 'sith_academy'} else 'faction_war'
                return (True, reason)
            if contestant_a or contestant_b or bool((prec_a or {}).get('beacon_contestant')) or bool((prec_b or {}).get('beacon_contestant')):
                return (True, 'beacon_war')
        align_a = int((prec_a or {}).get('alignment', 50))
        align_b = int((prec_b or {}).get('alignment', 50))
        opt_a = bool((prec_a or {}).get('pvp_align', False))
        opt_b = bool((prec_b or {}).get('pvp_align', False))
        a_light = (oa == 'jedi') or (opt_a and align_a >= 65)
        a_dark = (oa == 'sith') or (opt_a and align_a <= 35)
        b_light = (ob == 'jedi') or (opt_b and align_b >= 65)
        b_dark = (ob == 'sith') or (opt_b and align_b <= 35)
        if (a_light and b_dark) or (a_dark and b_light):
            return (True, 'order_war' if (oa != 'none' and ob != 'none') else 'force_war')
        if server_pvp_enabled is None:
            server_pvp = bool(getattr(getattr(self, 'config', None), 'pvp_enabled', False))
        else:
            server_pvp = bool(server_pvp_enabled)
        if server_pvp:
            return (True, 'open_world_pvp')
        if bool((prec_a or {}).get('pvp_ffa', False)) and bool((prec_b or {}).get('pvp_ffa', False)):
            return (True, 'ffa')
        return (False, 'pve')

    def _party_of(self, gname):
        for p in self.parties.values():
            if gname in p.get('members', ()):
                return p
        return None

    def _zone_is_safe(self) -> bool:
        return bool(
            self.zone.is_safe_zone
            and not self._zone_has_default_hostiles
            and self.zone.kind not in ('flashpoint', 'raid')
        )

    def _is_in_sanctuary(self, gname, gpos, now) -> bool:
        if self.zone.kind in ('flashpoint', 'raid'):
            return False
        if now < float(self._medbay_grace_until.get(gname, 0.0)):
            return True
        if self._zone_is_safe():
            return True
        if str(getattr(self.zone, 'zone_id', '') or '').lower() == '501ond':
            hub_pt = (getattr(self, 'districts', None) or {}).get('hub_plaza')
            if isinstance(hub_pt, (list, tuple)) and len(hub_pt) >= 2 and isinstance(gpos, (list, tuple)) and len(gpos) >= 2:
                if math.hypot(float(gpos[0]) - float(hub_pt[0]), float(gpos[1]) - float(hub_pt[1])) <= 14.0:
                    return True
        return False

    def _sync_guest_party_and_pvp(self, clients, now, *, force=False, force_names=()):
        force_set = set(force_names or ())
        for c in clients or ():
            g = c.get('guest') or {}
            gid = g.get('id')
            cid = c.get('id')
            gname = g.get('name') or c.get('name')
            if not gid or not gname:
                continue
            tref = str(int(cid)) if cid is not None else gname
            prec = self._ensure_player(gname)
            do_force = force or (gname in force_set)

            align = max(0, min(100, int(prec.get('alignment', 50))))
            raw_live_align = g.get('alignment')
            if (
                gname in self._synced_align
                and not do_force
                and align == self._synced_align[gname]
                and isinstance(raw_live_align, (int, float))
                and not isinstance(raw_live_align, bool)
            ):
                live_align = max(0, min(100, int(raw_live_align)))
                if live_align != self._synced_align[gname]:
                    prec['alignment'] = live_align
                    align = live_align
                    self._synced_align[gname] = live_align
                    self._dirty_players.add(gname)
                    self._save_players(names=[gname])
            if do_force or self._synced_align.get(gname) != align:
                try:
                    self._sandbox_op('set_alignment', tref, align)
                    self._synced_align[gname] = align
                except RuntimeError:
                    pass

            party = self._party_of(gname)
            pid = int(party['id']) if party else 0
            if hasattr(self, 'ops_mgr'):
                pid = self.ops_mgr.effective_cpp_party_id(self, gname, pid)
            if do_force or self._synced_party.get(gname) != pid:
                try:
                    if pid > 0:
                        self._sandbox_op('party', 'set', pid, tref)
                    else:
                        self._sandbox_op('party', 'clear', tref)
                    self._synced_party[gname] = pid
                except RuntimeError:
                    pass

            if sandbox_mod.is_ship_zone(self.zone.zone_id):
                phase_id = int(self._ship_instance_for(gname)['phase_id'])
                if do_force or self._synced_phase.get(gname) != phase_id:
                    try:
                        self._sandbox_op('phase', 'set', tref, phase_id)
                        self._synced_phase[gname] = phase_id
                    except RuntimeError:
                        pass

            gpos = g.get('position') or self.districts.get('hub_plaza') or [0.0, 0.0, 0.0]
            sanc = self._is_in_sanctuary(gname, gpos, now)
            if do_force or self._synced_sanctuary.get(gname) != sanc:
                try:
                    self._sandbox_op('pvp', 'sanctuary', tref, 1 if sanc else 0)
                    self._synced_sanctuary[gname] = sanc
                except RuntimeError:
                    pass

            server_pvp = bool(getattr(getattr(self, 'config', None), 'pvp_enabled', False))
            ffa = bool(prec.get('pvp_ffa', False)) or server_pvp
            if do_force or self._synced_ffa.get(gname) != ffa:
                try:
                    self._sandbox_op('pvp', 'ffa', tref, 1 if ffa else 0)
                    self._synced_ffa[gname] = ffa
                except RuntimeError:
                    pass

            pvp_order = self._pvp_order_of(prec)
            if do_force or self._synced_order.get(gname) != pvp_order:
                try:
                    self._sandbox_op('pvp', 'order', tref, pvp_order)
                    self._synced_order[gname] = pvp_order
                except RuntimeError:
                    pass

            align_pvp = bool(prec.get('pvp_align', False))
            if do_force or self._synced_align_pvp.get(gname) != align_pvp:
                try:
                    self._sandbox_op('pvp', 'align', tref, 1 if align_pvp else 0)
                    self._synced_align_pvp[gname] = align_pvp
                except RuntimeError:
                    pass

            grace_sent = getattr(self, '_zone_entry_grace_sent', None)
            if isinstance(grace_sent, set) and gname not in grace_sent and not self._zone_is_safe():
                grace_sent.add(gname)
                try:
                    self._sandbox_op('pvp', 'grace', tref, 15)
                except RuntimeError:
                    pass

            contest_on = self._is_beacon_contestant(gname, now)
            synced_cont = getattr(self, '_synced_contestant', None)
            if isinstance(synced_cont, dict) and (do_force or synced_cont.get(gname) != contest_on):
                try:
                    self._sandbox_op('pvp', 'contest', tref, 1 if contest_on else 0)
                    synced_cont[gname] = contest_on
                except RuntimeError:
                    pass

    def _leave_party_by_name(self, gname, *, clients=None, silent=False, evicting=False):
        party = self._party_of(gname)
        if not party:
            if not evicting:
                prec = self.players.get(gname)
                if isinstance(prec, dict) and (prec.get('party_id') or prec.get('party_leader')):
                    prec['party_id'] = 0
                    prec['party_leader'] = ''
                    self._dirty_players.add(gname)
                    self._save_players()
            return None
        pid = party['id']
        members = party['members']
        if gname in members:
            members.remove(gname)
        tref = gname
        if clients is not None:
            ge = self._find_guest_by_name(clients, gname)
            if ge and ge.get('id') is not None:
                tref = str(int(ge['id']))
        try:
            self._sandbox_op('party', 'clear', tref)
        except RuntimeError:
            pass
        self._synced_party[gname] = 0
        if not members:
            self.parties.pop(pid, None)
        elif (not evicting) and party['leader'] == gname:
            party['leader'] = members[0]
        if not evicting:
            prec = self._ensure_player(gname, mark_dirty=True)
            prec['party_id'] = 0
            prec['party_leader'] = ''
            for mname in members:
                mp = self.players.get(mname)
                if isinstance(mp, dict):
                    mp['party_leader'] = party['leader']
                    self._dirty_players.add(mname)
            self._save_players()
        if not silent:
            if members:
                self._say(f"[PARTY] {gname} left Party #{pid} (Leader: {party['leader']}).")
            else:
                self._say(f"[PARTY] Party #{pid} disbanded.")
        return pid

    def _handle_trade_command(self, speaker, guest_entry, arg, clients):
        parts = str(arg or '').strip().split()
        sub = parts[0].lower() if parts else 'status'
        online_by_name = {}
        for c in (clients or ()):
            if isinstance(c, dict):
                cn = ((c.get('guest') or {}).get('name') or c.get('name') or '').strip()
                if cn:
                    online_by_name[cn.lower()] = c
        online_by_name.setdefault(speaker.lower(), guest_entry)

        if sub in ('status', 'info'):
            sess = self.trade_mgr.get_session(speaker)
            if sess is None:
                self._say(f"{speaker}: no active trade. Usage: '!trade <player>', '!trade credits <n>', '!trade add <item> [qty]', '!trade confirm', '!trade cancel'.")
            else:
                p1, p2 = sess['players']
                o1, o2 = sess['offers'][p1.lower()], sess['offers'][p2.lower()]
                c1 = sum(o1['items'].values()) + len(o1.get('forged') or {}) + sum((o1.get('schematics') or {}).values())
                c2 = sum(o2['items'].values()) + len(o2.get('forged') or {}) + sum((o2.get('schematics') or {}).values())
                self._say(
                    f"[TRADE] {p1} ({o1['credits']}cr, {c1} items, ok={o1['confirmed']}) "
                    f"<-> {p2} ({o2['credits']}cr, {c2} items, ok={o2['confirmed']})"
                )
            return
        if sub in ('cancel', 'reject', 'abort'):
            partner = self.trade_mgr.clear_player(speaker)
            if partner:
                self._say(f"[TRADE] {speaker} cancelled trade with {partner}.")
            else:
                self._say(f"{speaker}: no active trade to cancel.")
            return
        if sub == 'confirm':
            _, msg = self.trade_mgr.confirm(self, speaker, online_by_name)
            self._say(msg)
            return
        if sub in ('credits', 'cr', 'gold') and len(parts) >= 2:
            try:
                amt = int(parts[1])
            except ValueError:
                self._say(f"{speaker}: invalid credit amount '{parts[1]}'.")
                return
            _, msg = self.trade_mgr.set_credits(self, guest_entry, speaker, amt)
            self._say(msg)
            return
        if sub == 'add' and len(parts) >= 2:
            qty = 1
            item_q = parts[1]
            if len(parts) >= 3 and parts[-1].isdigit():
                qty = int(parts[-1])
                item_q = ' '.join(parts[1:-1])
            elif len(parts) > 2:
                item_q = ' '.join(parts[1:])
            _, msg = self.trade_mgr.add_item(self, guest_entry, speaker, item_q, qty)
            self._say(msg)
            return

        # Otherwise treat `arg` as target player name to initiate a trade session.
        target = self._find_guest_by_name(clients, str(arg or '').strip())
        if target is None:
            self._say(f"{speaker}: player '{arg}' is not online in this zone for trade.")
            return
        pname = ((target.get('guest') or {}).get('name') or target.get('name') or '').strip()
        _, msg = self.trade_mgr.open_trade(speaker, pname)
        self._say(msg)

    def _handle_guild_command(self, speaker, guest_entry, arg, clients):
        parts = str(arg or '').strip().split()
        sub = parts[0].lower() if parts else 'info'
        if sub in ('info', 'status', 'roster'):
            self._say_to_player(speaker, guest_entry, self.guild_mgr.info(speaker))
            return
        if sub == 'create' and len(parts) >= 3:
            ok, msg = self.guild_mgr.create(speaker, parts[1], ' '.join(parts[2:]))
            if ok:
                prec = self._ensure_player(speaker, mark_dirty=True)
                g = self.guild_mgr.guild_of(speaker)
                prec['guild_tag'] = (g or {}).get('tag', '')
                self._dirty_players.add(speaker)
                self._save_players()
            self._say(msg)
            return
        if sub == 'invite' and len(parts) >= 2:
            target = self._find_guest_by_name(clients, ' '.join(parts[1:]))
            tname = ((target.get('guest') or {}).get('name') or target.get('name') or ' '.join(parts[1:])) if target else ' '.join(parts[1:])
            _, msg = self.guild_mgr.invite(speaker, tname)
            self._say(msg)
            return
        if sub in ('accept', 'join'):
            ok, msg = self.guild_mgr.accept(speaker)
            if ok:
                prec = self._ensure_player(speaker, mark_dirty=True)
                g = self.guild_mgr.guild_of(speaker)
                prec['guild_tag'] = (g or {}).get('tag', '')
                self._dirty_players.add(speaker)
                self._save_players()
            self._say(msg)
            return
        if sub == 'leave':
            ok, msg = self.guild_mgr.leave(speaker)
            if ok:
                prec = self._ensure_player(speaker, mark_dirty=True)
                prec['guild_tag'] = ''
                self._dirty_players.add(speaker)
                self._save_players()
                self._enforce_ship_access_on_membership_change(speaker, self._find_guest_by_name(clients, speaker), clients)
            self._say(msg)
            return
        if sub == 'kick' and len(parts) >= 2:
            raw_target = ' '.join(parts[1:]).strip()
            target = self._find_guest_by_name(clients, raw_target)
            tname = ((target.get('guest') or {}).get('name') or target.get('name') or '').strip() if target else raw_target
            if target is None:
                canon = next((k for k in list(self.players.keys()) if str(k).lower() == raw_target.lower()), '')
                if canon:
                    tname = canon
            ok, msg = self.guild_mgr.kick(speaker, tname)
            if ok:
                kprec = self._ensure_player(tname, refresh_from_disk=True, mark_dirty=True)
                kprec['guild_tag'] = ''
                self._dirty_players.add(tname)
                self._save_players()
                self._enforce_ship_access_on_membership_change(tname, target, clients)
            self._say(msg)
            return
        self._say(f"{speaker}: usage '!guild <create <TAG> <Name> | invite <p> | accept | leave | kick <p> | roster>' or '!g <msg>'.")

    def _record_guest_damage(self, gname, gid, g, obj, by_id, clients, now):
        cur_hp = int(obj.get('hp') if isinstance(obj, dict) and obj.get('hp') is not None else (g.get('hp') or 0))
        prev_hp = self._prev_guest_hp.get(gname)
        self._prev_guest_hp[gname] = cur_hp
        if prev_hp is None or cur_hp >= prev_hp:
            return
        dmg = int(prev_hp - cur_hp)
        vpos = g.get('position') or (obj.get('pos') if isinstance(obj, dict) else None) or [0.0, 0.0, 0.0]
        attacker = ''
        if self.boss and self.boss.get('id'):
            bid = int(self.boss['id'])
            bobj = by_id.get(bid) or {}
            if not bobj.get('dead'):
                bpos = bobj.get('pos') or self.boss.get('anchor') or vpos
                if int(bobj.get('attackTarget') or bobj.get('target') or 0) == int(gid) or math.dist(vpos[:2], bpos[:2]) <= 24.0:
                    attacker = str(self.boss.get('name') or 'World Boss')
        if not attacker:
            best_d = 22.01
            for oid, cobj in by_id.items():
                if not isinstance(cobj, dict) or cobj.get('type') != 'creature' or cobj.get('dead'):
                    continue
                if oid == gid or not (cobj.get('hostile') or cobj.get('faction') == 1):
                    continue
                if int(cobj.get('attackTarget') or cobj.get('target') or 0) == int(gid):
                    attacker = str(cobj.get('name') or 'Hostile Enemy')
                    break
                cpos = cobj.get('pos')
                if isinstance(cpos, (list, tuple)) and len(cpos) >= 2:
                    d = math.dist(vpos[:2], cpos[:2])
                    if d < best_d:
                        best_d = d
                        attacker = str(cobj.get('name') or 'Hostile Enemy')
        if not attacker and self.boss and self.boss.get('name'):
            attacker = str(self.boss['name'])
        self._last_combat_hit[gname] = dict(
            attacker=attacker or 'Hostile Attack',
            dmg=dmg,
            at=now,
            zone=self.zone.label,
        )

    def _handle_party_command(self, speaker, guest_entry, arg, clients):
        parts = str(arg or '').strip().split()
        sub = parts[0].lower() if parts else 'status'
        rest = ' '.join(parts[1:]).strip()
        cid = guest_entry.get('id')
        tref = str(int(cid)) if cid is not None else speaker

        if sub in ('status', 'info'):
            party = self._party_of(speaker)
            if not party:
                self._say(f"{speaker}: Solo — use '!party create', '!party invite <player>', or '!party accept'.")
            else:
                self._say(f"[PARTY #{party['id']}] Leader: {party['leader']} | Members ({len(party['members'])}/4): {', '.join(party['members'])}")
            return party

        if sub == 'create':
            cur = self._party_of(speaker)
            if cur:
                self._say(f"{speaker}: already in Party #{cur['id']} ({', '.join(cur['members'])}).")
                return cur
            pid = self._next_party_id
            self._next_party_id += 1
            party = dict(id=pid, leader=speaker, members=[speaker])
            self.parties[pid] = party
            self.party_invites.pop(speaker, None)
            prec = self._ensure_player(speaker, mark_dirty=True)
            prec['party_id'] = pid
            prec['party_leader'] = speaker
            self._save_players()
            try:
                self._sandbox_op('party', 'set', pid, tref)
                self._synced_party[speaker] = pid
            except RuntimeError:
                pass
            if sandbox_mod.is_ship_zone(self.zone.zone_id):
                self._sync_guest_party_and_pvp(clients, time.monotonic(), force_names=(speaker,))
            self._say(f"[PARTY] {speaker} formed Party #{pid}!")
            return party

        if sub == 'invite':
            if not rest:
                self._say(f"{speaker}: usage '!party invite <player>'.")
                return None
            party = self._party_of(speaker)
            if party and party['leader'] != speaker:
                self._say(f"{speaker}: only Party #{party['id']} leader ({party['leader']}) can invite.")
                return None
            if party and len(party['members']) >= 4:
                self._say(f"{speaker}: Party #{party['id']} is already full (4/4).")
                return None
            target_c = self._find_guest_by_name(clients, rest)
            if target_c is None and len(rest.strip()) >= 3:
                q = rest.strip().lower()
                pref_matches = [
                    c for c in clients
                    if str((c.get('guest') or {}).get('name') or c.get('name') or '').lower().startswith(q)
                ]
                if len(pref_matches) == 1:
                    target_c = pref_matches[0]
            if not target_c:
                self._say(f"{speaker}: no connected player matching '{rest}'.")
                return None
            tname = (target_c.get('guest') or {}).get('name') or target_c.get('name')
            if tname == speaker:
                self._say(f"{speaker}: you cannot invite yourself.")
                return None
            if self._party_of(tname):
                self._say(f"{speaker}: {tname} is already in a custom party.")
                return None
            if not party:
                pid = self._next_party_id
                self._next_party_id += 1
                party = dict(id=pid, leader=speaker, members=[speaker])
                self.parties[pid] = party
                prec = self._ensure_player(speaker, mark_dirty=True)
                prec['party_id'] = pid
                prec['party_leader'] = speaker
                self._save_players()
                try:
                    self._sandbox_op('party', 'set', pid, tref)
                    self._synced_party[speaker] = pid
                except RuntimeError:
                    pass
            self.party_invites[tname] = party['id']
            self._say(f"[PARTY] {speaker} invited {tname} to Party #{party['id']} (type '!party accept').")
            return party

        if sub in ('accept', 'join'):
            if self._party_of(speaker):
                self._say(f"{speaker}: leave your current party first ('!party leave').")
                return None
            pid = self.party_invites.get(speaker)
            if rest and pid is None:
                for p in self.parties.values():
                    if p['leader'].lower() == rest.lower():
                        break
            if pid is None or pid not in self.parties:
                self._say(f"{speaker}: no pending party invite.")
                return None
            party = self.parties[pid]
            if rest and party['leader'].lower() != rest.lower() and not party['leader'].lower().startswith(rest.lower()):
                self._say(f"{speaker}: your pending invite is from {party['leader']} (Party #{pid}), not '{rest}'.")
                return None
            if len(party['members']) >= 4:
                self.party_invites.pop(speaker, None)
                self._say(f"{speaker}: Party #{pid} is now full (4/4).")
                return None
            self.party_invites.pop(speaker, None)
            prev_dest = None
            if sandbox_mod.is_ship_zone(self.zone.zone_id):
                prev_dest = self._ship_instance_for(party['leader'])['ship_planet']
            party['members'].append(speaker)
            prec = self._ensure_player(speaker, mark_dirty=True)
            prec['party_id'] = pid
            prec['party_leader'] = party['leader']
            if prev_dest:
                prec['ship_planet'] = prev_dest
            self._save_players()
            try:
                self._sandbox_op('party', 'set', pid, tref)
                self._sandbox_op('pvp', 'peace', tref)
                self._synced_party[speaker] = pid
            except RuntimeError:
                pass
            if sandbox_mod.is_ship_zone(self.zone.zone_id):
                self._sync_guest_party_and_pvp(clients, time.monotonic(), force_names=tuple(party['members']))
            if hasattr(self, 'merc_mgr') and self.merc_mgr is not None:
                self.merc_mgr.enforce_party_cap(self, party['members'], reason=f'{speaker} joined party')
            self._say(f"[PARTY] {speaker} joined Party #{pid} ({', '.join(party['members'])})!")
            return party

        if sub == 'leave':
            prev_party = self._party_of(speaker)
            prev_members = list(prev_party['members']) if prev_party else []
            prev_dest = (
                self._ship_instance_for(prev_party['leader'])['ship_planet']
                if (prev_party and sandbox_mod.is_ship_zone(self.zone.zone_id))
                else ''
            )
            pid = self._leave_party_by_name(speaker, clients=clients, silent=False)
            if pid is None:
                self._say(f"{speaker}: you are not in a custom party.")
            else:
                if prev_dest:
                    prec = self._ensure_player(speaker, mark_dirty=True)
                    prec['ship_planet'] = prev_dest
                    self._save_players()
                self._enforce_ship_access_on_membership_change(speaker, guest_entry, clients)
                if sandbox_mod.is_ship_zone(self.zone.zone_id):
                    self._sync_guest_party_and_pvp(clients, time.monotonic(), force_names=tuple(prev_members or [speaker]))
            return pid

        if sub == 'kick':
            party = self._party_of(speaker)
            if not party:
                self._say(f"{speaker}: you are not in a custom party.")
                return None
            if party['leader'] != speaker:
                self._say(f"{speaker}: only leader {party['leader']} can kick members.")
                return None
            if not rest or rest.lower() == speaker.lower():
                self._say(f"{speaker}: specify another party member to kick.")
                return None
            target_member = next((m for m in party['members'] if m.lower() == rest.lower()), None)
            if not target_member:
                self._say(f"{speaker}: '{rest}' is not in Party #{party['id']}.")
                return None
            prev_members = list(party['members'])
            prev_dest = (
                self._ship_instance_for(party['leader'])['ship_planet']
                if sandbox_mod.is_ship_zone(self.zone.zone_id)
                else ''
            )
            self._leave_party_by_name(target_member, clients=clients, silent=True)
            if prev_dest:
                mp = self._ensure_player(target_member, mark_dirty=True)
                mp['ship_planet'] = prev_dest
                self._save_players()
            t_guest = self._find_guest_by_name(clients, target_member)
            self._enforce_ship_access_on_membership_change(target_member, t_guest, clients)
            if sandbox_mod.is_ship_zone(self.zone.zone_id):
                self._sync_guest_party_and_pvp(clients, time.monotonic(), force_names=tuple(prev_members))
            self._say(f"[PARTY] {speaker} removed {target_member} from Party #{party['id']}.")
            return party

        self._say(f"{speaker}: use '!party [status|create|invite <p>|accept|leave|kick <p>]'.")
        return None

    def _handle_rally_command(self, speaker, guest_entry, arg, clients, by_id, now):
        party = self._party_of(speaker)
        if not party or len(party['members']) < 2:
            self._say(f"{speaker}: !rally requires a custom party with at least 2 members.")
            return []
        g = guest_entry.get('guest') or {}
        if int(g.get('hp') or 0) <= 0 or speaker in self._downed_players:
            self._say(f"{speaker}: cannot !rally while incapacitated.")
            return []
        cd_left = float(self._rally_cd.get(speaker, 0.0)) - now
        if cd_left > 0.0:
            self._say(f"{speaker}: !rally ready in {int(math.ceil(cd_left))}s.")
            return []
        spos = g.get('position') or self.districts.get('hub_plaza') or [0.0, 0.0, 0.0]
        target_filter = arg.strip().lower()
        healed = []
        for mname in party['members']:
            if target_filter and mname.lower() != target_filter and mname.lower() != speaker.lower():
                continue
            mc = self._find_guest_by_name(clients, mname)
            if not mc:
                continue
            if getattr(self.zone, 'kind', '') == 'raid' and self._raid_attunement_block(self.zone.zone_id, mname, mc, [mname]):
                continue
            mg = mc.get('guest') or {}
            mgid = mg.get('id')
            mcid = mc.get('id')
            if not mgid or mname in self._downed_players:
                continue
            mobj = by_id.get(mgid)
            cur_hp = int(mobj.get('hp') if isinstance(mobj, dict) and mobj.get('hp') is not None else (mg.get('hp') or 0))
            max_hp = int(mobj.get('maxhp') if isinstance(mobj, dict) and mobj.get('maxhp') is not None else (mg.get('maxHp') or mg.get('maxhp') or max(80, cur_hp)))
            if cur_hp <= 0:
                continue
            mpos = mg.get('position') or (mobj.get('pos') if isinstance(mobj, dict) else None) or spos
            if math.dist(spos[:2], mpos[:2]) > 22.0:
                continue
            boost = max(18, int(round(max(1, max_hp) * 0.45)))
            new_hp = min(max_hp, cur_hp + boost)
            mtref = str(int(mcid)) if mcid is not None else mname
            try:
                self._sandbox_op(
                    'move', mtref,
                    f'{float(mpos[0]):.2f}', f'{float(mpos[1]):.2f}', f'{float(mpos[2]):.2f}', int(new_hp),
                )
                try:
                    self.host.cmd(f'vfx 1011 {int(mgid)} - 2.0')
                except RuntimeError:
                    pass
                healed.append(f"{mname}({cur_hp}->{new_hp})")
            except RuntimeError:
                pass
        if healed:
            self._rally_cd[speaker] = now + 20.0
            self._say(f"[PARTY RALLY] {speaker} rallied Party #{party['id']}: {', '.join(healed)}!")
        else:
            self._say(f"{speaker}: no living party mates within 22m to !rally.")
        return healed

    def _handle_align_command(self, speaker, guest_entry, arg):
        prec = self._ensure_player(speaker)
        cid = guest_entry.get('id')
        tref = str(int(cid)) if cid is not None else speaker
        raw = str(arg or '').strip().lower()
        if not raw:
            val = int(prec.get('alignment', 50))
            band = self._alignment_band(val)
            self._say(f"[ALIGNMENT] {speaker}: {band} ({val}/100) — Sworn Jedi vs Sith fight open-world PvP; unaffiliated players only join alignment PvP with '!pvp align'.")
            return val
        if raw in ('light', 'l', 'jedi'):
            val = 85
        elif raw in ('dark', 'd', 'sith'):
            val = 15
        elif raw in ('neutral', 'n', 'gray', 'grey'):
            val = 50
        else:
            try:
                val = max(0, min(100, int(raw)))
            except ValueError:
                self._say(f"{speaker}: use '!align [light|dark|neutral|0..100]'.")
                return None
        prec['alignment'] = val
        self._dirty_players.add(speaker)
        if hasattr(self, 'bounty_mgr') and self.bounty_mgr is not None:
            self.bounty_mgr.evaluate_title_unlocks(prec)
        try:
            self._sandbox_op('set_alignment', tref, val)
            self._synced_align[speaker] = val
        except RuntimeError:
            pass
        self._save_players()
        band = self._alignment_band(val)
        order_now = self._pvp_order_of(prec)
        if order_now != 'none':
            status_note = f'Sworn Order PvP ({order_now.title()}) active'
        elif prec.get('pvp_align'):
            status_note = 'Alignment PvP ON outside sanctuary'
        else:
            status_note = "PvE safe until '!pvp align on' (or joining Jedi/Sith)"
        self._say(f"[ALIGNMENT] {speaker} attuned to {band} ({val}/100) — {status_note}.")
        return val

    def _handle_pvp_command(self, speaker, guest_entry, arg, now):
        prec = self._ensure_player(speaker)
        cid = guest_entry.get('id')
        tref = str(int(cid)) if cid is not None else speaker
        raw = ' '.join(str(arg or '').strip().lower().split())
        if raw in ('align', 'alignment', 'align on', 'align 1', 'align enable', 'align off', 'align 0', 'align disable'):
            if raw.endswith((' on', ' 1', ' enable')):
                new_flag = True
            elif raw.endswith((' off', ' 0', ' disable')):
                new_flag = False
            else:
                new_flag = not bool(prec.get('pvp_align', False))
            prec['pvp_align'] = new_flag
            self._dirty_players.add(speaker)
            try:
                self._sandbox_op('pvp', 'align', tref, 1 if new_flag else 0)
                self._synced_align_pvp[speaker] = new_flag
            except RuntimeError:
                pass
            self._save_players()
            state_txt = 'opted INTO' if new_flag else 'opted OUT of'
            self._say(f"[PVP] {speaker} {state_txt} alignment PvP (Light>=65 vs Dark<=35 & rival Orders outside sanctuary).")
            return new_flag
        server_pvp = bool(getattr(getattr(self, 'config', None), 'pvp_enabled', False))
        if raw in ('on', '1', 'ffa', 'enable'):
            prec['pvp_ffa'] = True
            self._dirty_players.add(speaker)
            try:
                self._sandbox_op('pvp', 'ffa', tref, 1)
                self._synced_ffa[speaker] = True
            except RuntimeError:
                pass
            self._save_players()
            self._say(f"[PVP] {speaker} enabled mutual FFA PvP flag outside sanctuary.")
            return True
        if raw in ('off', '0', 'disable'):
            prec['pvp_ffa'] = False
            self._dirty_players.add(speaker)
            eff_ffa = server_pvp
            try:
                self._sandbox_op('pvp', 'ffa', tref, 1 if eff_ffa else 0)
                self._synced_ffa[speaker] = eff_ffa
            except RuntimeError:
                pass
            self._save_players()
            if server_pvp:
                self._say(f"[PVP] {speaker} cleared personal FFA flag, but Open-World Server PvP (--pvp) remains ON outside Sanctuaries.")
            else:
                self._say(f"[PVP] {speaker} disabled FFA PvP flag (Sworn Jedi vs Sith still fight; unaffiliated PvE stays safe unless '!pvp align on').")
            return eff_ffa
        gpos = (guest_entry.get('guest') or {}).get('position') or [0.0, 0.0, 0.0]
        sanc = self._is_in_sanctuary(speaker, gpos, now)
        band = self._alignment_band(int(prec.get('alignment', 50)))
        order_now = self._pvp_order_of(prec)
        align_pvp = bool(prec.get('pvp_align', False))
        self._say(
            f"[PVP STATUS] {speaker}: {'Sanctuary' if sanc else 'Field'} | ServerPvP={'OPEN' if server_pvp else 'OPT-IN'} | Order={order_now} | Align {band}({int(prec.get('alignment', 50))}) "
            f"| AlignPvP={'ON' if align_pvp else 'OFF'} | FFA={'ON' if prec.get('pvp_ffa') else 'OFF'} "
            f"| K/D={int(prec.get('pvp_kills') or 0)}/{int(prec.get('pvp_deaths') or 0)} "
            f"| Bounty={int(prec.get('bounty_credits') or 0)}cr"
        )
        return bool(server_pvp or prec.get('pvp_ffa') or align_pvp or order_now != 'none')

    def _handle_peace_command(self, speaker, guest_entry, now):
        gpos = (guest_entry.get('guest') or {}).get('position') or [0.0, 0.0, 0.0]
        if not self._is_in_sanctuary(speaker, gpos, now):
            self._say(f"{speaker}: !peace can only be invoked inside a Sanctuary / hub_plaza.")
            return False
        cid = guest_entry.get('id')
        tref = str(int(cid)) if cid is not None else speaker
        try:
            self._sandbox_op('pvp', 'peace', tref)
        except RuntimeError:
            pass
        self._say(f"[PEACE] {speaker} stood down from active PvP hostility.")
        return True

    def _process_chat_and_clicks(self, net, by_id=None, *, chat_lines=None, chat_events=None):
        by_id = by_id or {}
        clients = net.get('clients') or []
        clients_by_cid = {}
        for c in clients:
            if not isinstance(c, dict):
                continue
            try:
                if c.get('id') is not None:
                    clients_by_cid[int(c['id'])] = c
            except (TypeError, ValueError):
                pass

        for leg in net.get('legends') or ():
            if not isinstance(leg, dict):
                continue
            tag = str(leg.get('tag') or '')
            reqs = int(leg.get('talkRequests') or 0)
            if tag in self.hub_legends and reqs > self.hub_legends[tag]['talkRequests']:
                self.hub_legends[tag]['talkRequests'] = reqs
                guest = self._nearest_guest(clients, self.hub_legends[tag]['pos'])
                if not guest:
                    continue
                self._talk_to_hq_npc(guest, self.hub_legends[tag])

        parsed_entries = []
        if chat_events is not None:
            ev_list = list(chat_events)
            sig_list = [
                (
                    int(ev.get('sender') or 0),
                    str(ev.get('name') or ''),
                    str(ev.get('text') or ''),
                    round(float(ev.get('time') or 0.0), 3),
                )
                for ev in ev_list
                if isinstance(ev, dict)
            ]
            prev_ev = getattr(self, 'seen_chat_events_window', [])
            overlap_ev = 0
            for k in range(min(len(prev_ev), len(sig_list)), 0, -1):
                if list(prev_ev[-k:]) == list(sig_list[:k]):
                    overlap_ev = k
                    break
            new_ev = sig_list[overlap_ev:]
            self.seen_chat_events_window = sig_list
            if chat_lines is not None:
                self.seen_chat_window = list(chat_lines)
            for sender_id, _ev_name, ev_text, _ev_time in new_ev:
                if sender_id <= 0 or sender_id == 0xFFFFFFFE:
                    continue
                guest = clients_by_cid.get(sender_id)
                if not guest:
                    continue
                speaker = str((guest.get('guest') or {}).get('name') or guest.get('name') or '').strip()
                msg = ev_text.strip()
                if not speaker or ':' in speaker or not msg:
                    continue
                parsed_entries.append((speaker, guest, msg))
        else:
            if chat_lines is None:
                try:
                    chat_lines = self.host.cmd('coopchat 100').get('output', [])
                except RuntimeError:
                    chat_lines = []
            else:
                chat_lines = list(chat_lines)
            prev = self.seen_chat_window
            overlap = 0
            for k in range(min(len(prev), len(chat_lines)), 0, -1):
                if list(prev[-k:]) == list(chat_lines[:k]):
                    overlap = k
                    break
            new_lines = list(chat_lines[overlap:])
            self.seen_chat_window = list(chat_lines)

            # Reject any spoofed colon prefixes in registered names and attribute longest valid client name first.
            valid_named_clients = []
            for c in clients:
                if not isinstance(c, dict):
                    continue
                cname = str((c.get('guest') or {}).get('name') or c.get('name') or '').strip()
                if not cname or ':' in cname or cname in ('Server', 'Combat'):
                    continue
                valid_named_clients.append((cname, c))
            valid_named_clients.sort(key=lambda pair: len(pair[0]), reverse=True)

            for line in new_lines:
                if isinstance(line, dict):
                    try:
                        sender_id = int(line.get('sender') or 0)
                    except (TypeError, ValueError):
                        continue
                    if sender_id <= 0 or sender_id == 0xFFFFFFFE:
                        continue
                    guest = clients_by_cid.get(sender_id)
                    if not guest:
                        continue
                    speaker = str((guest.get('guest') or {}).get('name') or guest.get('name') or '').strip()
                    msg = str(line.get('text') or '').strip()
                    if not speaker or ':' in speaker or not msg:
                        continue
                    parsed_entries.append((speaker, guest, msg))
                    continue
                if not isinstance(line, str) or ':' not in line:
                    continue
                matched_pair = None
                body = ''
                low_line = line.lower()
                for cname, cobj in valid_named_clients:
                    prefix = f'{cname.lower()}:'
                    if low_line.startswith(prefix):
                        matched_pair = (cname, cobj)
                        body = line[len(cname) + 1:]
                        break
                if matched_pair is None:
                    continue
                speaker, guest = matched_pair
                msg = body.strip()
                if not msg:
                    continue
                parsed_entries.append((speaker, guest, msg))

        now = time.monotonic()
        for speaker, guest, msg in parsed_entries:
            mlow = msg.lower()
            if mlow.startswith('/w '):
                msg = '!w ' + msg[3:]
            elif mlow.startswith('/whisper '):
                msg = '!w ' + msg[9:]
            elif mlow.startswith('/tell '):
                msg = '!w ' + msg[6:]
            elif mlow == '/r' or mlow.startswith('/r '):
                msg = '!r' + msg[2:]
            if not msg.startswith('!'):
                low_msg = msg.lower()
                pool_npcs = list(self.hub_legends.values())
                if isinstance(self.quest_broker, dict):
                    pool_npcs.insert(0, self.quest_broker)
                addressed_npc = next(
                    (
                        nrec for nrec in pool_npcs
                        if str(nrec.get('name') or '').lower() in low_msg
                        or str(nrec.get('role') or '').lower() in ('leader', 'officer', 'secret', 'quartermaster', 'arbiter')
                        and f" {str(nrec.get('role') or '').lower()}" in f" {low_msg}"
                    ),
                    None,
                )
                is_dialogue_intent = (
                    dq_mod.looks_like_quest_inquiry(msg)
                    or addressed_npc is not None
                    or any(tok in low_msg for tok in (
                        'join ', 'induction', 'trial', 'mandalorian', 'jedi', 'sith', 'lore',
                        'chronicle', 'turn in', 'turnin', 'recovered', 'hello', 'greetings',
                        'who are you', 'tell me',
                    ))
                )
                if is_dialogue_intent and pool_npcs:
                    gpos = (guest.get('guest') or {}).get('position') or self.districts.get('hub_plaza') or (0.0, 0.0, 0.0)
                    cand = addressed_npc
                    best_d = 18.5
                    if cand is None:
                        for nrec in pool_npcs:
                            npos = nrec.get('pos')
                            d = math.dist(gpos[:2], npos[:2]) if (isinstance(npos, (list, tuple)) and len(npos) >= 2 and isinstance(gpos, (list, tuple)) and len(gpos) >= 2) else 5.0
                            if d <= best_d:
                                best_d = d
                                cand = nrec
                    if cand is not None:
                        self._dispatch_grounded_npc_dialogue(guest, cand, msg)
                continue
            self._active_guest_names.add(speaker)
            verb, _, arg_rest = msg.partition(' ')
            vlow = verb.lower()
            arg = arg_rest.strip()

            if vlow == '!_menu':
                tokens = arg.split()
                if not tokens:
                    continue
                tok0 = tokens[0].lower()
                cid_num = guest.get('id')
                menu_key = None
                if cid_num is not None and int(cid_num) in self._pending_menus:
                    menu_key = int(cid_num)
                elif speaker in self._pending_menus:
                    menu_key = speaker
                if menu_key is None:
                    continue
                actions = self._pending_menus.get(menu_key)
                if actions is None:
                    continue
                is_bound = hasattr(actions, 'player_name') and hasattr(actions, 'created_at')
                if is_bound:
                    if actions.player_name and actions.player_name.lower() != speaker.lower():
                        # Bound to another player (e.g. stale reused cid) -> drop mismatching cid entry
                        if isinstance(menu_key, int):
                            removed = self._pending_menus.pop(menu_key, None)
                            if removed is not None:
                                self._invoke_menu_dismiss(removed)
                        continue
                    if actions.cid is not None and cid_num is not None and int(cid_num) != int(actions.cid):
                        continue
                    if actions.ttl > 0.0 and (now - actions.created_at) > actions.ttl:
                        self._pending_menus.pop(menu_key, None)
                        self._invoke_menu_dismiss(actions)
                        self._say_private(speaker, guest, '[MENU] Menu expired — interact again.')
                        continue
                    if len(tokens) >= 2 and tokens[1] != actions.nonce:
                        continue
                    if tok0 in ('close', 'cancel', 'abort', '-1'):
                        self._pending_menus.pop(menu_key, None)
                        self._invoke_menu_dismiss(actions)
                        continue
                    if actions.origin_pos is not None and actions.max_dist and actions.max_dist > 0.0:
                        gpos = (guest.get('guest') or {}).get('position')
                        if isinstance(gpos, (list, tuple)) and len(gpos) >= 2:
                            dist = math.dist(gpos[:2], actions.origin_pos[:2])
                            if dist > actions.max_dist:
                                self._pending_menus.pop(menu_key, None)
                                self._invoke_menu_dismiss(actions)
                                self._say_private(speaker, guest, '[MENU] Moved too far away — menu closed.')
                                continue
                elif tok0 in ('close', 'cancel', 'abort', '-1'):
                    self._pending_menus.pop(menu_key, None)
                    continue

                try:
                    pick_idx = int(tokens[0])
                except ValueError:
                    continue
                self._pending_menus.pop(menu_key, None)
                if 0 <= pick_idx < len(actions):
                    fn = actions[pick_idx]
                    if callable(fn):
                        fn()
                continue

            if vlow in ('!settime', '!spawn') and not self._is_admin_player(speaker):
                self._say_to_player(speaker, guest, f"{speaker}: {vlow} is restricted to Server Admins / RCON.")
                continue

            if (
                vlow not in ('!_startzone', '!_menu', '!g', '!gchat', '!w', '!tell', '!whisper', '!r', '!o', '!opschat')
                and not self._is_admin_player(speaker)
                and not bool(getattr(getattr(self, 'config', None), 'allow_player_chat_commands', False))
            ):
                self._say_to_player(speaker, guest, f"[WORLD] {speaker}: {self._diegetic_redirect_hint(vlow)}")
                continue

            if vlow == '!_startzone':
                if arg.lower() == 'choose':
                    prec = self._ensure_player(speaker)
                    if not prec.get('origin_chosen'):
                        cid_num = guest.get('id')
                        if cid_num is not None:
                            self._open_starting_world_menu(int(cid_num), speaker, guest, page=0)
                elif arg:
                    self._apply_starting_world(speaker, guest, arg, allow_already_chosen=False)
                continue
            elif vlow == '!origin':
                prec = self._ensure_player(speaker)
                if prec.get('origin_chosen'):
                    self._say(
                        f"[ORIGIN] {speaker}: starting world already locked ({prec.get('starting_zone') or self.zone.zone_id}) — fly the Ebon Hawk to travel!"
                    )
                elif not arg:
                    cid_num = guest.get('id')
                    if cid_num is not None:
                        self._open_starting_world_menu(int(cid_num), speaker, guest, page=0)
                else:
                    self._apply_starting_world(speaker, guest, arg, allow_already_chosen=False)
                continue
            elif vlow == '!flashpoint':
                if sandbox_mod.is_ship_zone(self.zone.zone_id):
                    sinfo = self._ship_instance_for(speaker, refresh_owner=True)
                    if not sinfo['is_captain']:
                        self._say_to_player(
                            speaker,
                            guest,
                            f"[STARSHIP] Only Party Leader {sinfo['owner']} can launch Flashpoints from {sinfo['owner']}'s {sinfo['hull_name']}.",
                        )
                        continue
                    self._chart_ebon_hawk_course(speaker, 'fp_enclave', clients)
                    self._disembark_ebon_hawk_crew(speaker, guest, 'fp_enclave', clients)
                else:
                    self._say(f"[STARSHIP REQUIRED] {speaker}: board your Starship ('!board' at any Spaceport) and chart Flashpoint from the Galaxy Map.")
                continue
            elif vlow == '!raid':
                if self.flashpoint is None:
                    self._say_to_player(
                        speaker, guest,
                        f"{speaker}: '!raid reset' / '!raid status' can only be used inside a Flashpoint or Raid instance.",
                    )
                    continue
                sub = str(arg or '').strip().lower()
                if sub == 'reset':
                    rres = self.flashpoint.reset_encounter(reason='manual', actor=speaker)
                    if not rres.get('ok'):
                        wait_s = int(max(1, round(float(rres.get('retry_in_sec') or 1))))
                        self._say_to_player(
                            speaker, guest,
                            f"{speaker}: raid reset on cooldown ({wait_s}s remaining).",
                        )
                else:
                    title, detail = self.flashpoint.current_objective()
                    self._say_to_player(
                        speaker, guest,
                        f"[RAID STATUS] Stage {self.flashpoint.stage} | Clears {self.flashpoint.clears} | Wipe Resets {getattr(self.flashpoint, 'wipe_resets', 0)} | {title} — {detail}",
                    )
                continue
            elif vlow == '!ship':
                s_parts = arg.strip().split()
                s_sub = s_parts[0].lower() if s_parts else 'list'
                s_rest = ' '.join(s_parts[1:]).strip() if len(s_parts) > 1 else ''
                if s_sub in ('menu', 'hangar'):
                    cid_s = guest.get('id')
                    if cid_s is not None:
                        comlink_mod.open_ship_hangar_menu(self, int(cid_s), speaker, guest)
                elif s_sub in ('fleet', 'ops', 'info'):
                    if s_rest.lower() in ('menu', 'ui'):
                        cid_s = guest.get('id')
                        if cid_s is not None:
                            comlink_mod.open_ship_fleet_menu(self, int(cid_s), speaker, guest)
                    else:
                        self._say_to_player(speaker, guest, fleet_mod.format_fleet_summary(self, speaker))
                elif s_sub in ('list', 'hulls', 'status'):
                    unlocked = set(self._player_unlocked_ships(self._ensure_player(speaker, refresh_from_disk=True)))
                    active_key = self._active_ship_hull_for(speaker).key
                    rows = []
                    for h in self._available_ship_hulls():
                        if h.key in unlocked:
                            tag = '[ACTIVE]' if h.key == active_key else '[OWNED]'
                        else:
                            cost_val, _disc = self._effective_hull_unlock_cost(speaker, h)
                            tag = f'[{cost_val} cr]'
                        rows.append(f"{h.short_name} ({h.key}) {tag}")
                    self._say_to_player(
                        speaker,
                        guest,
                        "[STARSHIP HANGAR] " + " | ".join(rows) + " :: Use '!ship unlock <hull>', '!ship select <hull>', '!ship stage <hull> <planet>', '!ship shuttle [hull]', '!ship crew ...', '!ship upgrade ...', '!ship mission ...'.",
                    )
                elif s_sub == 'unlock' and s_rest:
                    _ok, msg = self._unlock_ship_hull(speaker, guest, s_rest)
                    self._say_to_player(speaker, guest, msg)
                elif s_sub in ('select', 'switch', 'active') and s_rest:
                    _ok, msg = self._select_ship_hull(speaker, guest, s_rest)
                    self._say_to_player(speaker, guest, msg)
                elif s_sub == 'stage':
                    st_toks = s_parts[1:]
                    if len(st_toks) >= 2:
                        _ok, msg = fleet_mod.stage_ship(self, guest, speaker, st_toks[0], ' '.join(st_toks[1:]))
                    elif len(st_toks) == 1:
                        _ok, msg = fleet_mod.stage_ship(self, guest, speaker, '', st_toks[0])
                    else:
                        msg = f"[STAGE] {speaker}: usage '!ship stage <hull> <planet>' (or '!ship stage <planet>')."
                    self._say_to_player(speaker, guest, msg)
                elif s_sub == 'shuttle':
                    _ok, msg = fleet_mod.shuttle_to_ship(self, guest, speaker, s_rest, clients=clients)
                    self._say_to_player(speaker, guest, msg)
                elif s_sub == 'crew':
                    c_toks = s_parts[1:]
                    c_sub = c_toks[0].lower() if c_toks else 'status'
                    c_arg = ' '.join(c_toks[1:]).strip() if len(c_toks) > 1 else ''
                    if c_sub == 'hire' and c_arg:
                        _ok, msg = fleet_mod.hire_or_promote_crew(self, guest, speaker, c_arg)
                    elif c_sub == 'fire' and c_arg:
                        _ok, msg = fleet_mod.fire_crew(self, speaker, c_arg)
                    elif c_sub == 'escrow' and c_arg:
                        _ok, msg = fleet_mod.deposit_fuel_escrow(self, guest, speaker, c_arg)
                    elif c_sub in ('menu', 'ui'):
                        cid_s = guest.get('id')
                        if cid_s is not None:
                            comlink_mod.open_ship_crew_menu(self, int(cid_s), speaker, guest)
                        continue
                    else:
                        msg = fleet_mod.format_fleet_summary(self, speaker)
                    self._say_to_player(speaker, guest, msg)
                elif s_sub == 'mission':
                    m_toks = s_parts[1:]
                    m_sub = m_toks[0].lower() if m_toks else 'claim'
                    m_arg = ' '.join(m_toks[1:]).strip() if len(m_toks) > 1 else 'ore'
                    if m_sub == 'start':
                        _ok, msg = fleet_mod.start_salvage_mission(self, guest, speaker, m_arg)
                    else:
                        _ok, msg = fleet_mod.claim_salvage_missions(self, speaker)
                    self._say_to_player(speaker, guest, msg)
                elif s_sub in ('upgrade', 'bay'):
                    u_toks = s_parts[1:]
                    if not u_toks or u_toks[0].lower() in ('list', 'status'):
                        msg = fleet_mod.format_fleet_summary(self, speaker)
                    elif len(u_toks) >= 2 and sandbox_mod.resolve_ship_hull(u_toks[0]) is not None:
                        _ok, msg = fleet_mod.upgrade_deck_bay(self, guest, speaker, u_toks[0], ' '.join(u_toks[1:]))
                    else:
                        _ok, msg = fleet_mod.upgrade_deck_bay(self, guest, speaker, '', ' '.join(u_toks))
                    self._say_to_player(speaker, guest, msg)
                elif s_sub == 'invite' and s_rest:
                    _ok, msg = self._invite_to_ship(speaker, guest, s_rest, clients)
                    self._say_to_player(speaker, guest, msg)
                elif s_sub in ('kick', 'uninvite', 'revoke') and s_rest:
                    _ok, msg = self._kick_from_ship(speaker, guest, s_rest, clients)
                    self._say_to_player(speaker, guest, msg)
                elif s_sub == 'board':
                    self._board_ship(speaker, guest, s_rest, clients=clients)
                else:
                    self._say_to_player(
                        speaker,
                        guest,
                        "[STARSHIP] Usage: '!ship list|fleet|unlock|select|stage|shuttle|crew|mission|upgrade|invite|kick|board|menu'.",
                    )
                continue
            elif vlow == '!board' and not arg:
                self._board_ship(speaker, guest, '', clients=clients)
                continue
            elif vlow in ('!jobs', '!board', '!case', '!verdict'):
                prec = self._ensure_player(speaker)
                lvl = self._effective_level(guest)
                if vlow == '!verdict':
                    active_m = [q for q in (prec.get('active_dynamic_quests') or []) if not q.get('completed') and q.get('archetype') == 'murder_investigation']
                    if not active_m:
                        self._say(f"{speaker}: no active Murder Investigation. Use '!jobs murder' or talk to the Planetary Arbiter.")
                        continue
                    q = active_m[0]
                    parts_v = arg.lower().split()
                    if not parts_v:
                        sus_list = ' | '.join(f"{i + 1}: {s['name']}" for i, s in enumerate(q.get('suspects') or ()))
                        self._say(f"[CASE] {q['title']} | Body={bool(q.get('corpse_examined'))} Clue={bool(q.get('evidence_examined'))} | Verdict: !verdict <1|2|bribe> ({sus_list})")
                    elif parts_v[0] == 'bribe':
                        idx_v = (int(parts_v[1]) - 1) if len(parts_v) > 1 and parts_v[1].isdigit() else int(q.get('culprit_index', 0))
                        self._resolve_murder_verdict(speaker, guest, q, idx_v, mode='bribe')
                    elif parts_v[0] in ('1', '2'):
                        self._resolve_murder_verdict(speaker, guest, q, int(parts_v[0]) - 1, mode='accuse')
                    else:
                        self._say(f"{speaker}: usage !verdict 1 | !verdict 2 | !verdict bribe")
                    continue
                if vlow == '!case':
                    active_dq = [q for q in (prec.get('active_dynamic_quests') or []) if not q.get('completed')]
                    if not active_dq:
                        self._say(f"{speaker}: no active dynamic contracts or murder cases. Use '!jobs' or click the Arbiter.")
                    else:
                        q0 = active_dq[0]
                        extra = f" | Body={bool(q0.get('corpse_examined'))} Clue={bool(q0.get('evidence_examined'))}" if q0.get('archetype') == 'murder_investigation' else ''
                        self._say(f"[CASE] {speaker}: '{q0['title']}'{extra} -> {q0.get('briefing') or q0.get('objective') or ''}")
                    continue
                if not self.board_offers and not sandbox_mod.is_ship_zone(self.zone.zone_id):
                    cmgr = getattr(self, 'conquest_mgr', None)
                    t_snap = cmgr.get_territory(self.zone.zone_id) if cmgr is not None else None
                    self.board_offers = story_mod.StoryDirector.compose_offers_for_player(
                        prec,
                        self.zone,
                        player_name=speaker,
                        player_level=lvl,
                        planet_hunting_zone=sandbox_mod.PLANET_HUNTING_ZONE.get(self.zone.planet),
                        rng=self.rng,
                        zone_owner=str((t_snap or {}).get('owner') or ''),
                    )
                sub_parts = arg.lower().split()
                sub = sub_parts[0] if sub_parts else ''
                if sub in ('murder', 'mystery', 'arbitrate'):
                    mq = dq_mod.generate_on_spot_quest(
                        self.ai_router,
                        self.zone,
                        'murder_investigation',
                        speaker,
                        lvl,
                        rng=self.rng,
                        planet_hunting_zone=sandbox_mod.PLANET_HUNTING_ZONE.get(self.zone.planet),
                    )
                    self._accept_dynamic_quest(speaker, guest, mq)
                elif sub == 'accept':
                    idx_s = (int(sub_parts[1]) - 1) if len(sub_parts) > 1 and sub_parts[1].isdigit() else 0
                    if 0 <= idx_s < len(self.board_offers):
                        self._accept_dynamic_quest(speaker, guest, self.board_offers[idx_s])
                    else:
                        self._say(f"{speaker}: pick contract #1..#{max(1, len(self.board_offers))} from '!jobs'.")
                elif sub == 'refresh':
                    cmgr = getattr(self, 'conquest_mgr', None)
                    t_snap = cmgr.get_territory(self.zone.zone_id) if cmgr is not None else None
                    self.board_offers = story_mod.StoryDirector.compose_offers_for_player(
                        prec,
                        self.zone,
                        player_name=speaker,
                        player_level=lvl,
                        planet_hunting_zone=sandbox_mod.PLANET_HUNTING_ZONE.get(self.zone.planet),
                        rng=self.rng,
                        zone_owner=str((t_snap or {}).get('owner') or ''),
                    )
                    summary = ' | '.join(f"{i + 1}) {o['title']}" for i, o in enumerate(self.board_offers[:3]))
                    self._say(f"[JOB BOARD] {self.zone.planet}: {summary} (or '!jobs accept 1' / '!jobs murder')")
                else:
                    summary = ' | '.join(f"{i + 1}) {o['title']} [{o.get('target_zone', '')}]" for i, o in enumerate(self.board_offers[:3]))
                    self._say(f"[JOB BOARD] {summary or 'No contracts here.'} | Accept: '!jobs accept <1..3>' or '!jobs murder'")
                continue
            elif vlow == '!help':
                self._say(
                    'Commands: !menu | !shop | !buy | !sell | !bank | !trade | !vendor | !craft | !attune | !ops | !o | '
                    '!guild | !g | /w <p> | !r | !recap | !status | !jobs | !story | !turnin | !party | !hire | !dismiss | !merc | !bounty | !title | !event | !krayt | !rift | !travel <z> | !boss'
                )
            elif vlow == '!guild':
                self._handle_guild_command(speaker, guest, arg, clients)
            elif vlow in ('!g', '!gchat'):
                ok, msg = self.guild_mgr.guild_chat(self, speaker, guest, arg, clients)
                if not ok:
                    self._say_private(speaker, guest, msg)
            elif vlow in ('!w', '!tell', '!whisper'):
                w_target, _, w_body = arg.partition(' ')
                ok, msg = self.whisper_mgr.whisper(self, speaker, guest, w_target, w_body, clients)
                if not ok:
                    self._say_private(speaker, guest, msg)
            elif vlow == '!r':
                ok, msg = self.whisper_mgr.reply(self, speaker, guest, arg, clients)
                if not ok:
                    self._say_private(speaker, guest, msg)
            elif vlow == '!recap':
                prec = self._ensure_player(speaker, refresh_from_disk=True)
                rec = str(prec.get('last_death_recap') or '').strip()
                self._say_private(
                    speaker,
                    guest,
                    f"[DEATH RECAP] {speaker}: {rec}" if rec else f"{speaker}: no recent defeat recorded.",
                )
            elif vlow in ('!menu', '!comlink'):
                cid = guest.get('id')
                if cid is None:
                    self._say(f'{speaker}: Comlink UI requires an active game client connection.')
                else:
                    comlink_mod.open_main_comlink(self, int(cid), speaker, guest)
            elif vlow == '!shop':
                alow = arg.strip().lower()
                if alow == 'menu':
                    cid = guest.get('id')
                    if cid is not None:
                        comlink_mod.open_shop_menu(self, int(cid), speaker, guest)
                elif not alow:
                    self._say(econ_mod.format_shop_summary(self))
                elif alow.isdigit() and 1 <= int(alow) <= 5:
                    self._say(econ_mod.format_shop_summary(self, int(alow)))
                else:
                    self._say(f"{speaker}: usage '!shop [1..5 | menu]' or '!buy <code> [qty]'.")
            elif vlow == '!buy':
                parts = arg.split()
                if not parts:
                    self._say(f"{speaker}: usage '!buy <code_or_name> [qty=1]'. Type '!shop' for tiers.")
                else:
                    qty = 1
                    item_q = arg.strip()
                    if len(parts) >= 2 and parts[-1].isdigit():
                        qty = int(parts[-1])
                        item_q = ' '.join(parts[:-1])
                    _, msg = econ_mod.buy_item(self, guest, speaker, item_q, qty)
                    self._say(msg)
            elif vlow == '!sell':
                parts = arg.split()
                if not parts:
                    self._say(f"{speaker}: usage '!sell <item_or_#> [qty=1]'.")
                else:
                    qty = 1
                    item_q = arg.strip()
                    if len(parts) >= 2 and parts[-1].isdigit():
                        qty = int(parts[-1])
                        item_q = ' '.join(parts[:-1])
                    _, msg = econ_mod.sell_item(self, guest, speaker, item_q, qty)
                    self._say(msg)
            elif vlow == '!bank':
                parts = arg.split()
                sub = parts[0].lower() if parts else ''
                if not sub or sub == 'status':
                    self._say(econ_mod.bank_summary(self, guest, speaker))
                elif sub == 'menu':
                    cid = guest.get('id')
                    if cid is not None:
                        comlink_mod.open_bank_menu(self, int(cid), speaker, guest)
                elif sub in ('deposit', 'dep', 'store') and len(parts) >= 2:
                    qty = 1
                    target_tok = parts[1]
                    if len(parts) >= 3 and parts[-1].isdigit():
                        qty = int(parts[-1])
                        target_tok = ' '.join(parts[1:-1])
                    _, msg = econ_mod.bank_deposit(self, guest, speaker, target_tok, qty)
                    self._say(msg)
                elif sub in ('withdraw', 'get', 'take') and len(parts) >= 2:
                    qty = 1
                    target_tok = parts[1]
                    if len(parts) >= 3 and parts[-1].isdigit():
                        qty = int(parts[-1])
                        target_tok = ' '.join(parts[1:-1])
                    _, msg = econ_mod.bank_withdraw(self, guest, speaker, target_tok, qty)
                    self._say(msg)
                else:
                    self._say(f"{speaker}: usage '!bank [deposit <amt|item> [qty] | withdraw <amt|item|#> [qty] | menu]'.")
            elif vlow == '!trade':
                self._handle_trade_command(speaker, guest, arg, clients)
            elif vlow in ('!vendor', '!vendors'):
                vendors_mod.handle_vendor_command(self, speaker, guest, arg, clients)
            elif vlow == '!bazaar':
                vendors_mod.handle_bazaar_command(self, speaker, guest, arg, clients)
            elif vlow == '!survey':
                craft_mod.handle_survey_command(self, speaker, guest, arg)
            elif vlow == '!craft':
                craft_mod.handle_craft_command(self, speaker, guest, arg, clients)
            elif vlow in ('!harvester', '!harvesters'):
                craft_mod.handle_harvester_command(self, speaker, guest, arg)
            elif vlow == '!re':
                craft_mod.handle_re_command(self, speaker, guest, arg)
            elif vlow == '!repair':
                craft_mod.handle_repair_command(self, speaker, guest, arg)
            elif vlow == '!respec':
                _, msg = econ_mod.respec_player(self, guest, speaker, confirm=(arg.strip().lower() == 'confirm'))
                self._say(msg)
            elif vlow == '!taunt':
                comlink_mod.taunt_nearest_hostile(self, guest, speaker)
            elif vlow in ('!holodeck', '!practice'):
                self._handle_holodeck_command(speaker, guest, arg, clients, now)
            elif vlow == '!status':
                prec = self._ensure_player(speaker)
                lvl = self._effective_level(guest)
                bcur, btot = self._boss_human_phase()
                if self.boss and self.boss['id']:
                    boss_state = f"{self.boss['name']} P{bcur}/{btot}"
                elif self._zone_is_safe() or self.zone.kind in ('hq', 'sanctuary', 'cantina'):
                    boss_state = 'Sanctuary'
                else:
                    boss_state = 'Respawning'
                aff_str = ','.join(prec.get('affiliations') or ()) or 'freelancer'
                party = self._party_of(speaker)
                p_str = f"Party#{party['id']}({len(party['members'])})" if party else 'Solo'
                aval = int(prec.get('alignment', 50))
                aband = self._alignment_band(aval)
                self._say(
                    f"{speaker} ({prec.get('class_key') or 'soldier'}@{prec.get('district') or 'hub_plaza'}): "
                    f"Lv {lvl}, {prec['rank']}, {p_str}, Align {aval}({aband}), PvP {int(prec.get('pvp_kills') or 0)}/{int(prec.get('pvp_deaths') or 0)}, "
                    f"Bounty {int(prec.get('bounty_credits') or 0)}cr, Groups [{aff_str}], Quests {prec['quests_completed']} | {boss_state}"
                )
            elif vlow in ('!party', '!group'):
                self._handle_party_command(speaker, guest, arg, clients)
            elif vlow == '!ops':
                self._handle_ops_command(speaker, guest, arg, clients)
            elif vlow in ('!o', '!opschat'):
                ok_oc, msg_oc = self.ops_mgr.ops_chat(self, speaker, guest, arg, clients)
                if not ok_oc:
                    self._say_private(speaker, guest, msg_oc)
            elif vlow == '!attune':
                ap = arg.strip().split()
                if ap and ap[0].lower() in ('use', 'bind') and len(ap) >= 2:
                    _, msg_a = raids_mod.use_transponder_key(self, speaker, ap[1])
                else:
                    msg_a = raids_mod.format_attunement_status(self, speaker, arg)
                self._say_to_player(speaker, guest, msg_a)
            elif vlow == '!rally':
                self._handle_rally_command(speaker, guest, arg, clients, by_id, now)
            elif vlow == '!rift':
                self._handle_rift_command(speaker, guest, arg, now)
            elif vlow == '!claim':
                self._handle_claim_command(speaker, guest, now)
            elif vlow == '!align':
                self._handle_align_command(speaker, guest, arg)
            elif vlow == '!pvp':
                self._handle_pvp_command(speaker, guest, arg, now)
            elif vlow == '!peace':
                self._handle_peace_command(speaker, guest, now)
            elif vlow == '!zones':
                flt = arg.lower()
                matches = [
                    z for z in sandbox_mod.SANDBOX_ZONES
                    if not flt or flt in z.zone_id or flt in z.planet.lower() or flt in z.label.lower() or flt in z.kind.lower()
                ]
                if not matches:
                    self._say(f"{speaker}: no zones matching '{arg}'.")
                else:
                    bits = [f"{z.zone_id}({'HQ' if z.kind == 'hq' else z.planet})" for z in matches[:11]]
                    tail = f" (+{len(matches) - 11} more)" if len(matches) > 11 else ''
                    self._say(f"[ZONES] {' | '.join(bits)}{tail}")
            elif vlow in ('!where', '!radar'):
                gpos = (guest.get('guest') or {}).get('position') or self.districts.get('hub_plaza') or (0.0, 0.0, 0.0)
                prec = self._ensure_player(speaker)
                near_parts = []
                # Nearest live camp
                live_camps = [c for c in self.camps if c.get('mobs')]
                if live_camps:
                    nc = min(live_camps, key=lambda c: math.dist(gpos[:2], c['anchor'][:2]))
                    cdist, cdir = self._compass_bearing(gpos, nc['anchor'])
                    near_parts.append(f"Camp {nc['name']} {cdist:.0f}m {cdir}")
                live_pats = [p for p in self.patrols if p.get('mob_id') is not None and p.get('waypoints')]
                if live_pats:
                    np = min(live_pats, key=lambda p: math.dist(gpos[:2], p['waypoints'][p['wp_idx'] % len(p['waypoints'])][:2]))
                    ppos = np['waypoints'][np['wp_idx'] % len(np['waypoints'])]
                    pdist, pdir = self._compass_bearing(gpos, ppos)
                    near_parts.append(f"Patrol {pdist:.0f}m {pdir}")
                stocked_chests = [r for r in self.container_timers.values() if r.get('has_loot') and r.get('pos')]
                if stocked_chests:
                    nr = min(stocked_chests, key=lambda r: math.dist(gpos[:2], r['pos'][:2]))
                    rdist, rdir = self._compass_bearing(gpos, nr['pos'])
                    near_parts.append(f"Chest {rdist:.0f}m {rdir}")
                if self.hub_legends:
                    nleg = min(self.hub_legends.values(), key=lambda l: math.dist(gpos[:2], (l.get('pos') or gpos)[:2]))
                    ldist, ldir = self._compass_bearing(gpos, nleg.get('pos') or gpos)
                    near_parts.append(f"{nleg['name']} {ldist:.0f}m {ldir}")
                self._say(f"[RADAR] {self.zone.zone_id} ({prec.get('district') or 'hub_plaza'}): {' | '.join(near_parts) or 'area clear'}")
            elif vlow == '!boss':
                if not self.boss:
                    self._say(f"[BOSS] {self.zone.label} is a Sanctuary / HQ (no World Boss here).")
                elif self.boss.get('id') is None:
                    eta = max(0, int(round(float(self.boss.get('dead_until') or 0.0) - now)))
                    self._say(f"[BOSS] {self.boss['name']} is defeated — respawns in {eta}s.")
                else:
                    gpos = (guest.get('guest') or {}).get('position') or (0.0, 0.0, 0.0)
                    bdist, bdir = self._compass_bearing(gpos, self.boss['anchor'])
                    bcur, btot = self._boss_human_phase()
                    bid = int(self.boss['id'])
                    bhp = self.boss['maxhp']
                    bmhp = self.boss['maxhp']
                    try:
                        st = self._sandbox_op('npc_status', bid)
                        if int(st.get('maxhp') or 0) > 0:
                            bhp = int(st.get('hp') or bhp)
                            bmhp = int(st.get('maxhp') or bmhp)
                    except RuntimeError:
                        pass
                    pct = int(round((bhp * 100.0) / max(1, bmhp)))
                    self._say(f"[BOSS] {self.boss['name']} P{bcur}/{btot} | {bhp}/{bmhp} HP ({pct}%) | {bdist:.0f}m {bdir}")
            elif vlow == '!unstuck':
                cd_left = float(self._unstuck_cd.get(speaker, 0.0)) - now
                g = guest.get('guest') or {}
                if int(g.get('hp') or 0) <= 0 or speaker in self._downed_players:
                    self._say(f"{speaker}: wait for Medbay evacuation before using !unstuck.")
                elif cd_left > 0.0:
                    self._say(f"{speaker}: !unstuck ready in {int(math.ceil(cd_left))}s.")
                else:
                    prec = self._ensure_player(speaker)
                    dname = (prec.get('district') or 'hub_plaza') if arg.lower() == 'local' else 'hub_plaza'
                    dpt = self.districts.get(dname) or self.districts.get('hub_plaza') or (0.0, 0.0, 0.0)
                    cid = guest.get('id')
                    tref = str(int(cid)) if cid is not None else speaker
                    dpt = self._safe_point(dpt, clearance=0.75)
                    self._move_guest(tref, dpt)
                    prec['district'] = dname
                    self._dirty_players.add(speaker)
                    self._save_players()
                    self._unstuck_cd[speaker] = now + 15.0
                    self._say(f"[UNSTUCK] {speaker} returned cleanly to {dname}.")
            elif vlow in ('!time', '!settime'):
                if vlow == '!settime' and arg:
                    aliases = {'dawn': 6.0, 'day': 12.5, 'noon': 12.5, 'dusk': 18.25, 'sunset': 18.25, 'night': 0.5, 'midnight': 0.0}
                    try:
                        target_hr = aliases[arg.lower()] if arg.lower() in aliases else float(arg)
                        hr = self.broadcast_world_clock(target_hr, enabled=True)
                        self._say(f"[WORLD TIME] Solar clock set to {int(hr):02d}:{int((hr % 1) * 60):02d} ({self.world_phase_name(hr)}).")
                    except ValueError:
                        self._say(f"{speaker}: usage !settime <0..24 | dawn|day|dusk|night>")
                else:
                    hr = self.current_world_hour(now)
                    self._say(f"[WORLD TIME] {int(hr):02d}:{int((hr % 1) * 60):02d} ({self.world_phase_name(hr)}, cycle={int(self.config.day_night_cycle_sec)}s).")
            elif vlow == '!abandon':
                prec = self._ensure_player(speaker)
                cleared = []
                if prec.get('active_quest') is not None:
                    prec['active_quest'] = None
                    cleared.append('bounty')
                if prec.get('active_faction_quest') is not None:
                    prec['active_faction_quest'] = None
                    cleared.append('faction quest')
                if speaker in self.trials:
                    cleared.append('trial')
                if speaker in self.hidden_spawns:
                    cleared.append('hidden quest')
                dq_list = list(prec.get('active_dynamic_quests') or [])
                incomplete_dq = [q for q in dq_list if not q.get('completed')]
                if incomplete_dq:
                    for qd in incomplete_dq:
                        self._despawn_dynamic_quest_props(str(qd.get('qid') or qd.get('id') or ''))
                    prec['active_dynamic_quests'] = [q for q in dq_list if q.get('completed')]
                    cleared.append('dynamic contracts')
                self._despawn_personal_champion(speaker)
                if cleared:
                    self._dirty_players.add(speaker)
                    self._save_players()
                    self._say(f"[ABANDON] {speaker} abandoned {', '.join(cleared)}.")
                else:
                    self._say(f"{speaker}: you have no active quest or trial to abandon.")
            elif vlow == '!rest':
                hub_pt = self.districts.get('hub_plaza') or (0.0, 0.0, 0.0)
                gpos = (guest.get('guest') or {}).get('position') or hub_pt
                cd_left = float(self._rest_cd.get(speaker, 0.0)) - now
                near_hostile = False
                for camp in self.camps:
                    if camp.get('mobs') and math.dist(gpos[:2], camp['anchor'][:2]) <= 18.0:
                        near_hostile = True
                        break
                if self.boss and self.boss.get('id') and math.dist(gpos[:2], self.boss['anchor'][:2]) <= 22.0:
                    near_hostile = True
                if not self._zone_is_safe():
                    self._say(f"{speaker}: !rest is only available inside a City Hub / Safe Zone (not in hostile open-world zones).")
                elif near_hostile:
                    self._say(f"{speaker}: cannot !rest while enemies threaten nearby!")
                elif cd_left > 0.0:
                    self._say(f"{speaker}: !rest ready in {int(math.ceil(cd_left))}s.")
                else:
                    cid = guest.get('id')
                    tref = str(int(cid)) if cid is not None else speaker
                    try:
                        self._sandbox_op(
                            'move', tref,
                            f'{float(gpos[0]):.2f}', f'{float(gpos[1]):.2f}', f'{float(gpos[2]):.2f}', 9999,
                        )
                        self._give_item_to_guest(tref, 'g_i_medeqpmnt01')
                        self._rest_cd[speaker] = now + 30.0
                        self._say(f"[REST] {speaker} recovered full vitality at hub_plaza and packed a spare Medpac.")
                    except RuntimeError:
                        self._say(f"{speaker}: unable to rest right now.")
            elif vlow == '!factions':
                parts = [
                    f"{f.faction_id}({factions_mod.hq_zone_for_mode(f.faction_id, self.config.galaxy_mode)})"
                    for f in factions_mod.FACTIONS
                ]
                self._say(f"[FACTIONS] {' | '.join(parts)}")
            elif vlow == '!echoes':
                prec = self._ensure_player(speaker, refresh_from_disk=True)
                held = list(prec.get('revan_echoes') or ())
                all_keys = ('star_forge', 'ravager', 'malachor', 'rift')
                marks = [f"{k}:{'OK' if k in held else '--'}" for k in all_keys]
                self._say(f"[REVAN ECHOES] {speaker} ({len(held)}/4): {' | '.join(marks)}")
            elif vlow == '!join':
                self._join_faction(guest, arg)
            elif vlow == '!leave':
                self._leave_faction(guest, arg)
            elif vlow == '!rep':
                prec = self._ensure_player(speaker)
                affs = list(prec.get('affiliations') or ())
                rep_map = prec.get('reputation') or {}
                if not affs and not rep_map:
                    self._say(f"{speaker}: no faction standings yet. Use '!factions' and visit an HQ recruiter for lore induction.")
                else:
                    bits = []
                    for fid in sorted(set(affs) | set(rep_map.keys())):
                        sp = factions_mod.FACTION_BY_ID.get(fid)
                        val = int(rep_map.get(fid, 0))
                        _, rtitle = factions_mod.rank_for_reputation(sp, val) if sp else (0, 'Member')
                        mark = '*' if fid in affs else ''
                        conflicts = factions_mod.active_rival_conflicts(prec, fid)
                        c_tag = '!RIVAL' if conflicts else ''
                        bits.append(f"{mark}{sp.short_label if sp else fid}: {rtitle} ({val}{c_tag})")
                    self._say(f"[REP] {speaker}: {' | '.join(bits)}")
            elif vlow == '!perks':
                prec = self._ensure_player(speaker)
                bonuses = factions_mod.passive_bonuses_for_player(prec)
                unlocked = prec.get('unlocked_perks') or []
                self._say(f"[PERKS] {speaker}: {len(unlocked)} unlocked ({', '.join(unlocked) or 'none'}) | XP x{bonuses['xp_mult']}, Credits x{bonuses['credit_mult']}, Drop +{int(bonuses['drop_bonus'] * 100)}%")
            elif vlow == '!quest':
                self._assign_or_turn_in_faction_quest(guest, arg)
            elif vlow == '!hidden':
                self._handle_hidden_quest(guest, arg)
            elif vlow == '!talk':
                lt = self.merc_mgr.lieutenant_for_owner(speaker) if (hasattr(self, 'merc_mgr') and self.merc_mgr is not None) else None
                if not arg:
                    npc_names = ', '.join(f"{r['name']}({r['role']})" for r in self.hub_legends.values())
                    lt_hint = f", {lt['name']}(lieutenant)" if lt is not None else ''
                    self._say(f"{speaker}: NPCs here: {npc_names or 'none'}{lt_hint}. Use '!talk <role_or_name> [message]'.")
                else:
                    who_q, _, speech_q = arg.partition(' ')
                    wlow = who_q.lower()
                    lt_handled = False
                    if lt is not None:
                        lt_name_low = str(lt.get('name') or '').strip().lower()
                        alow = arg.strip().lower()
                        if lt_name_low and (alow == lt_name_low or alow.startswith(lt_name_low + ' ')):
                            self.merc_mgr.talk_to_lieutenant(self, guest, speaker, arg[len(lt_name_low):].strip(), now=now)
                            lt_handled = True
                        elif wlow in ('lieutenant', 'lt') or (wlow and wlow in lt_name_low.split()):
                            self.merc_mgr.talk_to_lieutenant(self, guest, speaker, speech_q.strip(), now=now)
                            lt_handled = True
                    elif wlow in ('lieutenant', 'lt') and hasattr(self, 'merc_mgr') and self.merc_mgr is not None:
                        self.merc_mgr.talk_to_lieutenant(self, guest, speaker, speech_q.strip(), now=now)
                        lt_handled = True
                    if not lt_handled:
                        npc_pool = list(self.hub_legends.values())
                        if isinstance(self.quest_broker, dict):
                            npc_pool.append(self.quest_broker)
                        match = next(
                            (
                                rec for rec in npc_pool
                                if wlow == str(rec.get('role') or '').lower()
                                or wlow in ('arbiter', 'broker') and rec.get('role') == 'quest_broker'
                                or wlow in str(rec.get('name') or '').lower()
                                or wlow == str(rec.get('tag') or '').lower()
                            ),
                            None,
                        )
                        if match is None:
                            self._say(f"{speaker}: no command NPC matching '{who_q}' here.")
                        else:
                            self._talk_to_hq_npc(guest, match, speech=speech_q.strip())
            elif vlow == '!prestige':
                self._promote_prestige_class(speaker, guest, arg)
            elif vlow == '!class':
                req_cls = arg.lower()
                if req_cls not in self.STARTER_KITS:
                    self._say(f"{speaker}: choose !class soldier, scout, or scoundrel.")
                else:
                    n_new = self._grant_starter_kit(guest, req_cls, announce=False)
                    self._say(f"[CLASS] {speaker} locked {req_cls.title()} loadout ({n_new} new kit items delivered).")
            elif vlow == '!spawn':
                req_d = arg.lower()
                if req_d not in self.districts:
                    self._say(f"{speaker}: districts here are {', '.join(self.districts.keys())}.")
                else:
                    cid = guest.get('id')
                    tref = str(int(cid)) if cid is not None else speaker
                    prec = self._ensure_player(speaker)
                    prec['district'] = req_d
                    self._dirty_players.add(speaker)
                    self._move_guest(tref, self.districts[req_d])
                    self._save_players()
                    self._say(f"[SPAWN] {speaker} deployed to district {req_d}.")
            elif vlow == '!loot':
                self._claim_nearby_chest(guest, time.monotonic())
            elif vlow == '!travel':
                if sandbox_mod.is_ship_zone(self.zone.zone_id):
                    sinfo = self._ship_instance_for(speaker, refresh_owner=True)
                    if not sinfo['is_captain']:
                        self._say_to_player(
                            speaker,
                            guest,
                            f"[STARSHIP] Only Party Leader {sinfo['owner']} can pilot {sinfo['owner']}'s {sinfo['hull_name']} (or '!party leave' to fly solo).",
                        )
                        continue
                    spec_dest = sandbox_mod.resolve_zone(arg)
                    dest_id = spec_dest.zone_id if spec_dest is not None else str(arg or '').strip().lower()
                    if self._chart_ebon_hawk_course(speaker, dest_id, clients):
                        self._disembark_ebon_hawk_crew(speaker, guest, dest_id, clients)
                else:
                    self._travel_to_zone(speaker, arg, guest_entry=guest)
            elif vlow == '!bounty':
                alow_b = arg.strip().lower()
                if alow_b in ('daily', 'local', 'camp'):
                    self._assign_or_turn_in_bounty(guest)
                elif alow_b == 'menu':
                    cid_b = guest.get('id')
                    if cid_b is not None:
                        comlink_mod.open_bounties_and_titles_menu(self, int(cid_b), speaker, guest)
                elif alow_b.startswith('claim') and hasattr(self, 'bounty_mgr') and self.bounty_mgr is not None:
                    _, msg_b = self.bounty_mgr.claim_completed(self, guest, speaker, alow_b[5:].strip())
                    self._say(msg_b)
                elif hasattr(self, 'bounty_mgr') and self.bounty_mgr is not None:
                    for ln in self.bounty_mgr.format_weekly_lines(self, speaker):
                        self._say(ln)
                else:
                    self._assign_or_turn_in_bounty(guest)
            elif vlow in ('!title', '!titles'):
                if hasattr(self, 'bounty_mgr') and self.bounty_mgr is not None:
                    tp = arg.strip().split()
                    if tp and tp[0].lower() in ('set', 'equip') and len(tp) >= 2:
                        _, msg_t = self.bounty_mgr.set_active_title(self, speaker, ' '.join(tp[1:]), guest_entry=guest)
                        self._say(msg_t)
                    elif tp and tp[0].lower() in ('clear', 'none', 'off'):
                        _, msg_t = self.bounty_mgr.set_active_title(self, speaker, 'clear', guest_entry=guest)
                        self._say(msg_t)
                    elif tp and tp[0].lower() == 'menu' and guest.get('id') is not None:
                        comlink_mod.open_titles_menu(self, int(guest['id']), speaker, guest, page=0)
                    else:
                        self._say(self.bounty_mgr.format_title_summary(self, speaker))
            elif vlow == '!hire':
                if hasattr(self, 'merc_mgr') and self.merc_mgr is not None:
                    _, msg_h, _ = self.merc_mgr.hire_merc(self, guest, speaker, arg or 'tank')
                    self._say(msg_h)
            elif vlow == '!dismiss':
                if hasattr(self, 'merc_mgr') and self.merc_mgr is not None:
                    _, msg_d = self.merc_mgr.dismiss_for_owner(self, speaker, arg or 'all')
                    self._say(msg_d)
            elif vlow in ('!merc', '!mercs', '!squad'):
                if hasattr(self, 'merc_mgr') and self.merc_mgr is not None:
                    if arg.strip().lower() == 'menu' and guest.get('id') is not None:
                        comlink_mod.open_mercenary_menu(self, int(guest['id']), speaker, guest, page=0)
                    else:
                        self._say(self.merc_mgr.format_roster(self, speaker))
            elif vlow in ('!lieutenant', '!lt'):
                if hasattr(self, 'merc_mgr') and self.merc_mgr is not None:
                    lp = arg.strip().split(None, 1)
                    lsub = lp[0].lower() if lp else 'status'
                    larg = lp[1].strip() if len(lp) > 1 else ''
                    if lsub in ('summon', 'call', 'spawn'):
                        _, msg_lt, _ = self.merc_mgr.summon_lieutenant(self, guest, speaker, larg, now=now)
                        self._say_to_player(speaker, guest, msg_lt)
                    elif lsub in ('dismiss', 'unsummon', 'retire'):
                        _, msg_lt = self.merc_mgr.dismiss_lieutenant(self, speaker)
                        self._say_to_player(speaker, guest, msg_lt)
                    elif lsub in ('personality', 'persona', 'bio'):
                        _, msg_lt = self.merc_mgr.customize_lieutenant(self, speaker, personality=larg)
                        self._say_to_player(speaker, guest, msg_lt)
                    elif lsub in ('rename', 'name'):
                        _, msg_lt = self.merc_mgr.customize_lieutenant(self, speaker, name=larg)
                        self._say_to_player(speaker, guest, msg_lt)
                    elif lsub == 'talk':
                        self.merc_mgr.talk_to_lieutenant(self, guest, speaker, larg, now=now)
                    elif lsub == 'menu' and guest.get('id') is not None:
                        comlink_mod.open_lieutenant_menu(self, int(guest['id']), speaker, guest)
                    else:
                        self._say_to_player(speaker, guest, self.merc_mgr.format_lieutenant_status(self, speaker))
            elif vlow == '!event':
                if hasattr(self, 'event_mgr') and self.event_mgr is not None:
                    self._say(self.event_mgr.status_summary(self, now))
            elif vlow == '!krayt':
                if getattr(self, 'krayt_mgr', None) is not None:
                    self._say_to_player(speaker, guest, self.krayt_mgr.status_summary(self, now))
            elif vlow == '!jedi':
                self._join_faction(guest, 'jedi_order')
            elif vlow == '!sith':
                self._join_faction(guest, 'sith_academy')
            elif vlow in ('!tech', '!spec', '!commando', '!hunter', '!gunslinger'):
                self._say(
                    f"{speaker}: {vlow} chat commands are retired — use quickbar Ion/Sonic/Thermal Grenades in combat "
                    "and Row 2 on any Operations Board for Level 8+ Class Promotion."
                )
            elif vlow in ('!story', '!chronicle'):
                prec = self._ensure_player(speaker, refresh_from_disk=True)
                self._say(story_mod.format_story_chronicle(prec))
            elif vlow == '!turnin':
                prec = self._ensure_player(speaker)
                gpos = (guest.get('guest') or {}).get('position') or self.districts.get('hub_plaza') or (0.0, 0.0, 0.0)
                npc_pool = list(self.hub_legends.values())
                if isinstance(self.quest_broker, dict):
                    npc_pool.append(self.quest_broker)
                near_patron = any(
                    math.dist(gpos[:2], (nr.get('pos') or gpos)[:2]) <= 16.0
                    for nr in npc_pool
                )
                if not near_patron:
                    self._say(f"{speaker}: approach your Quest Broker or Faction Leader NPC first before turning in.")
                    continue
                active_ti = next(
                    (
                        q for q in (prec.get('active_dynamic_quests') or ())
                        if isinstance(q, dict) and not q.get('completed')
                        and ((dq_mod.current_stage(q) or {}).get('kind') == 'return_turnin')
                    ),
                    None,
                )
                if active_ti is None:
                    any_act = next((q for q in (prec.get('active_dynamic_quests') or ()) if isinstance(q, dict) and not q.get('completed')), None)
                    if any_act is not None:
                        self._handle_dynamic_quest_turnin(speaker, guest, any_act)
                    else:
                        self._say(f"{speaker}: no active dynamic contract waiting for turn-in.")
                else:
                    self._handle_dynamic_quest_turnin(speaker, guest, active_ti)
            elif vlow in ('!conquest', '!warmap'):
                self._handle_conquest_command(speaker, guest, arg)
            elif vlow == '!councils':
                cid = int((guest or {}).get('id') or 0)
                comlink_mod.open_influence_book_menu(self, cid, speaker, guest, page=0)
            elif vlow == '!ask':
                pool_npcs = list(self.hub_legends.values())
                if isinstance(self.quest_broker, dict):
                    pool_npcs.insert(0, self.quest_broker)
                npc_target = pool_npcs[0] if pool_npcs else dict(name='Sector Envoy', role='envoy', faction_id='', title='Information Broker')
                self._dispatch_grounded_npc_dialogue(guest, npc_target, arg or 'What news in this sector?')
            else:
                self._say(f"{speaker}: unknown command '{verb}'. Type !help.")

    def _handle_conquest_command(self, speaker: str, guest_entry: dict, arg: str):
        """Inspect War Map status, open War Map UI, or push a nearby Control Beacon."""
        cmgr = getattr(self, 'conquest_mgr', None)
        if cmgr is None:
            self._say_to_player(speaker, guest_entry, f'{speaker}: Conquest system offline.')
            return
        cid = int((guest_entry or {}).get('id') or 0)
        sub = str(arg or '').strip()
        sub_low = sub.lower()
        if sub_low in ('ui', 'map', 'menu'):
            comlink_mod.open_conquest_map_menu(self, cid, speaker, guest_entry, page=0)
            return
        if sub_low in ('push', 'attack', 'defend', 'claim', 'capture'):
            gmode = getattr(getattr(self, 'config', None), 'galaxy_mode', 'k1') or 'k1'
            ok_zone, _ = conquest_mod.is_contestable_zone(self.zone.zone_id, gmode)
            beacon = getattr(self, 'zone_conquest_beacon', None)
            if ok_zone and isinstance(beacon, dict) and beacon.get('pos') and guest_entry:
                gpos = (guest_entry.get('guest') or {}).get('position')
                if isinstance(gpos, (list, tuple)) and len(gpos) >= 2:
                    dist = math.hypot(float(gpos[0]) - float(beacon['pos'][0]), float(gpos[1]) - float(beacon['pos'][1]))
                    if dist > conquest_mod.BEACON_CLICK_RANGE_M:
                        self._say_to_player(
                            speaker,
                            guest_entry,
                            f"{speaker}: move closer to the Control Beacon ({dist:.1f}m > {int(conquest_mod.BEACON_CLICK_RANGE_M)}m).",
                        )
                        return
            conquest_mod.apply_daemon_beacon_push(self, cid, speaker, guest_entry)
            return
        target_z = sub_low if sub_low else self.zone.zone_id
        for line in cmgr.format_conquest_status(target_z):
            self._say_to_player(speaker, guest_entry, line)
        if not sub_low:
            for line in cmgr.format_conquest_status(''):
                self._say_to_player(speaker, guest_entry, line)

    def _buy_kolto_crystal(self, speaker: str, guest_entry: dict):
        prec = self._ensure_player(speaker)
        cid = guest_entry.get('id')
        tref = str(int(cid)) if cid is not None else speaker
        raw_credits = (guest_entry.get('guest') or {}).get('credits')
        try:
            inv_res = self._sandbox_op('inventory', tref)
            if isinstance(inv_res, dict) and inv_res.get('credits') is not None:
                raw_credits = inv_res.get('credits')
        except RuntimeError:
            pass
        if raw_credits is not None:
            avail = int(raw_credits)
        else:
            avail = int(prec.get('server_credits') or 0)
        crate_cost, disc_note = fleet_mod.medpac_requisition_cost(self, speaker, 200)
        if avail < crate_cost:
            self._say(f'{speaker}: Kolto Supply Crate costs {crate_cost} cr (you have {avail} cr).')
            return False
        try:
            res = self._sandbox_op('grant', tref, 0, -crate_cost, '-')
        except RuntimeError as err:
            self._say(f'{speaker}: Kolto Supply requisition failed ({err}).')
            return False
        new_cr = int(res['credits']) if isinstance(res, dict) and 'credits' in res else max(0, avail - crate_cost)
        prec['server_credits'] = new_cr
        self._dirty_players.add(speaker)
        self._save_players()
        crystal_tpl = 'u_l_crys_01' if getattr(self.zone, 'game_id', 'k1') == 'k2' else 'g_w_sbrcrstl01'
        crystal_name = 'Focusing Crystal' if crystal_tpl == 'u_l_crys_01' else 'Adegan Crystal'
        self._give_item_to_guest(tref, 'g_i_medeqpmnt02')
        self._give_item_to_guest(tref, crystal_tpl)
        note_str = f' [{disc_note}]' if disc_note else ''
        self._say(f'[SUPPLY] {speaker} requisitioned Advanced Medpac & {crystal_name} (-{crate_cost} cr{note_str}, {new_cr} cr left)!')
        return True

    def _same_dq_party(self, owner_name: str, actor_name: str) -> bool:
        o_clean = str(owner_name or '').strip()
        a_clean = str(actor_name or '').strip()
        if not o_clean or not a_clean:
            return False
        if o_clean.lower() == a_clean.lower():
            return True
        oparty = self._party_of(o_clean)
        cparty = self._party_of(a_clean)
        return bool(oparty is not None and cparty is not None and oparty['id'] == cparty['id'])

    def _resolve_dq_click_target(self, pname: str, guest, qid: str, clients):
        prec_self = self._ensure_player(pname, mark_dirty=False)
        q_self = next(
            (x for x in (prec_self.get('active_dynamic_quests') or [])
             if str(x.get('qid') or x.get('id') or '') == qid and not x.get('completed')),
            None,
        )
        sp = self.dq_spawns.get(qid)
        if q_self is not None and (not isinstance(sp, dict) or not sp.get('owner') or sp.get('owner') == pname):
            return pname, guest, q_self
        if isinstance(sp, dict) and sp.get('owner'):
            owner_name = str(sp.get('owner') or '').strip()
            same_party = self._same_dq_party(owner_name, pname)
            if same_party:
                oprec = self._ensure_player(owner_name, mark_dirty=True)
                oq = next(
                    (x for x in (oprec.get('active_dynamic_quests') or [])
                     if str(x.get('qid') or x.get('id') or '') == qid and not x.get('completed')),
                    None,
                )
                if oq is not None:
                    owner_guest = guest if owner_name == pname else (self._find_guest_by_name(clients, owner_name) or guest)
                    return owner_name, owner_guest, oq
            if q_self is None:
                self._say_to_player(
                    pname,
                    guest,
                    f"[CONTRACT] Contract belongs to another spacer (belongs to {owner_name}).",
                )
                return None, None, None
        return pname, guest, q_self

    def _poll_interactions(self, clients, by_id, now, *, polled_events=None):
        if polled_events is None:
            try:
                res = self._sandbox_op('interact_poll')
            except RuntimeError:
                return
            events = (res or {}).get('events') or ()
        else:
            events = polled_events or ()
        for ev in events:
            if not isinstance(ev, dict):
                continue
            cid = ev.get('clientId')
            pname = str(ev.get('player') or '').strip()
            role = str(ev.get('role') or '').strip()
            target_id = int(ev.get('targetId') or 0)
            if not pname or cid is None:
                continue
            guest = self._find_guest_by_name(clients, pname)
            if guest is None:
                continue
            self.interactions_handled += 1

            if self.flashpoint is not None and role.startswith('fp_'):
                if self.flashpoint.handle_interact(guest, int(cid), pname, role, target_id):
                    continue

            if role in ('ebon_board', 'local_transit', 'shuttle_term'):
                if role == 'shuttle_term':
                    if self.zone.kind in ('flashpoint', 'raid'):
                        sinfo = self._ship_instance_for(pname, refresh_owner=True)
                        hull_name = sinfo.get('hull_name') or 'Ebon Hawk'
                        hull_short = sinfo.get('hull_short') or 'Ebon Hawk'
                        row_lbl = (
                            f"1. Board {sinfo['owner'][:18]}'s {hull_short}"[:62]
                            if (sinfo['mode'] == 'party' and not sinfo['is_captain'])
                            else f'1. Board Your {hull_short} (Extract)'[:62]
                        )
                        hdr_lbl = 'RAID EXTRACTION' if self.zone.kind == 'raid' else 'FLASHPOINT EXTRACTION'
                        spec = {
                            'button': hull_short[:24],
                            'title': hdr_lbl,
                            'text': f'Active Operation: {self.zone.label}\n\nBoard the {hull_name} to extract from the operation:',
                            'rows': [
                                row_lbl,
                            ],
                            'back': 'Close',
                        }
                        callbacks = [
                            lambda g=guest, p=pname, cl=clients: self._board_ship(p, g, '', clients=cl),
                        ]
                        self.send_remote_menu(int(cid), spec, callbacks)
                        continue
                    role = 'ebon_board' if self.zone.zone_id in sandbox_mod.PLANET_SPACEPORT.values() else 'local_transit'

                local_zones = sandbox_mod.same_planet_zones(self.zone.zone_id)
                if role == 'ebon_board':
                    sinfo = self._ship_instance_for(pname, refresh_owner=True)
                    hull_name = sinfo.get('hull_name') or 'Ebon Hawk'
                    hull_short = sinfo.get('hull_short') or 'Ebon Hawk'
                    if sinfo['mode'] == 'party' and not sinfo['is_captain']:
                        row_board = f"1. Board {sinfo['owner'][:16]}'s {hull_short}"[:62]
                        board_desc = (
                            f"Docked Sector: {self.zone.label}\n"
                            f"Active Hull: {hull_name}\n\n"
                            f"Walk onto Party Leader {sinfo['owner']}'s {hull_name} to travel together:"
                        )
                    elif sinfo['mode'] == 'party':
                        row_board = f'1. Board Your {hull_short} (Party)'[:62]
                        board_desc = (
                            f"Docked Sector: {self.zone.label}\n"
                            f"Active Hull: {hull_name}\n\n"
                            f"Board your {hull_name}. Party members walking aboard travel with you:"
                        )
                    else:
                        row_board = f'1. Board Your {hull_short} (Solo)'[:62]
                        board_desc = (
                            f"Docked Sector: {self.zone.label}\n"
                            f"Active Hull: {hull_name}\n\n"
                            f"Board your own private {hull_name} instance (or switch hulls in Hangar):"
                        )
                    rows = [row_board]
                    callbacks = [
                        lambda g=guest, p=pname, cl=clients: self._board_ship(p, g, '', clients=cl),
                    ]
                    for idx_z, sz in enumerate(local_zones[:3], 2):
                        rows.append(f'{idx_z}. Travel: {sz.label}'[:62])
                        callbacks.append(lambda g=guest, p=pname, z=sz.zone_id: self._travel_to_zone(p, z, guest_entry=g))
                    hangar_idx = len(rows) + 1
                    rows.append(f'{hangar_idx}. Starship Hangar & Hulls (>Ship)'[:62])
                    callbacks.append(lambda c=int(cid), p=pname, g=guest: comlink_mod.open_ship_hangar_menu(self, c, p, g))
                    hull_key = sinfo.get('hull_key') or 'ship_ebon_hawk'
                    spec = {
                        'button': 'Starship Bay',
                        'title': 'EBON HAWK DOCKING BAY' if hull_key == 'ship_ebon_hawk' else 'STARSHIP DOCKING BAY',
                        'text': board_desc,
                        'rows': rows,
                        'back': 'Close',
                    }
                    self.send_remote_menu(int(cid), spec, callbacks)
                else:
                    if not local_zones:
                        sp_hint = sandbox_mod.PLANET_SPACEPORT.get(self.zone.planet, 'manm26aa')
                        rows = [f'1. Return to Spaceport ({sp_hint})'[:62]]
                        callbacks = [lambda g=guest, p=pname, z=sp_hint: self._travel_to_zone(p, z, guest_entry=g)]
                    else:
                        rows = []
                        callbacks = []
                        for idx_z, sz in enumerate(local_zones[:5], 1):
                            rows.append(f'{idx_z}. Travel: {sz.label}'[:62])
                            callbacks.append(lambda g=guest, p=pname, z=sz.zone_id: self._travel_to_zone(p, z, guest_entry=g))
                    spec = {
                        'button': 'Local Transit',
                        'title': 'LOCAL PLANETARY TRANSIT',
                        'text': f'Current Sector: {self.zone.label}\n\nTravel locally on {self.zone.planet} (return to Spaceport for the Ebon Hawk):',
                        'rows': rows,
                        'back': 'Close',
                    }
                    self.send_remote_menu(int(cid), spec, callbacks)
            elif role == 'galaxy_map':
                self._open_galaxy_map_menu(int(cid), pname, guest, clients, page=1)
            elif role == 'ebon_ramp':
                sinfo = self._ship_instance_for(pname, refresh_owner=True)
                hull_name = sinfo.get('hull_name') or 'Ebon Hawk'
                hull_short = sinfo.get('hull_short') or 'Ebon Hawk'
                dest_id = sinfo['ship_planet']
                dest_spec = sandbox_mod.ZONE_BY_ID.get(dest_id)
                dest_lbl = (dest_spec.label if dest_spec else dest_id)[:40]
                if sinfo['mode'] == 'party' and sinfo['is_captain']:
                    aboard_n = sum(
                        1 for oc in clients
                        if self._ship_instance_for((oc.get('guest') or {}).get('name') or oc.get('name') or '')['phase_id'] == sinfo['phase_id']
                    )
                    row1 = f'1. Disembark Crew ({max(1, aboard_n)}): {dest_lbl}'[:62]
                    ramp_txt = (
                        f"Your {hull_name} — Plotted Course: {dest_lbl}\n\n"
                        f"Launch down the ramp to travel together with your Strike Party ({max(1, aboard_n)} aboard), or re-chart the Galaxy Map:"
                    )
                    row2 = '2. Open Cockpit Galaxy Map'
                elif sinfo['mode'] == 'party':
                    row1 = f'1. Step Off Ramp Alone: {dest_lbl}'[:62]
                    ramp_txt = (
                        f"{sinfo['owner']}'s {hull_name} — Plotted Course: {dest_lbl}\n\n"
                        f"Party Leader {sinfo['owner']} flies the ship cleanly for everyone aboard, or you may step off alone:"
                    )
                    row2 = "2. View Captain's Nav Console"
                elif sinfo['mode'] in ('visitor', 'guild', 'guest'):
                    row1 = f'1. Disembark From Ship: {dest_lbl}'[:62]
                    ramp_txt = (
                        f"{sinfo['owner']}'s {hull_name} ({sinfo['mode'].title()}) — Plotted Course: {dest_lbl}\n\n"
                        f"Walk down the boarding ramp to disembark back to port:"
                    )
                    row2 = "2. View Captain's Nav Console"
                else:
                    row1 = f'1. Disembark Solo: {dest_lbl}'[:62]
                    ramp_txt = (
                        f"Your {hull_name} (Solo) — Plotted Course: {dest_lbl}\n\n"
                        f"Walk down the ramp to land solo at this destination, or re-chart the Galaxy Map:"
                    )
                    row2 = '2. Open Cockpit Galaxy Map'
                is_ebon_zone = self.zone.zone_id == sandbox_mod.EBON_HAWK_ZONE_ID
                row5_lbl = '5. Shuttle to Staged Flagship' if is_ebon_zone else '5. Shuttle to Ebon Hawk'
                row5_arg = '' if is_ebon_zone else 'ebon'
                spec = {
                    'button': 'Boarding Ramp',
                    'title': f"{hull_short.upper()} BOARDING RAMP"[:40],
                    'text': ramp_txt,
                    'rows': [
                        row1,
                        row2,
                        '3. Galactic War Map (>Conquest)',
                        '4. Starship Hangar & Hulls (>Ship)',
                        row5_lbl,
                    ],
                    'back': 'Close',
                }
                self.send_remote_menu(
                    int(cid),
                    spec,
                    [
                        lambda g=guest, p=pname, cl=clients: self._disembark_ebon_hawk_crew(
                            p, g, self._ship_instance_for(p, refresh_owner=True)['ship_planet'], cl
                        ),
                        lambda c=int(cid), p=pname, g=guest, cl=clients: self._open_galaxy_map_menu(c, p, g, cl, page=1),
                        lambda c=int(cid), p=pname, g=guest: comlink_mod.open_conquest_map_menu(self, c, p, g, page=0),
                        lambda c=int(cid), p=pname, g=guest: comlink_mod.open_ship_hangar_menu(self, c, p, g),
                        lambda p=pname, g=guest, sa=row5_arg, cl=clients: self._say_to_player(
                            p, g, fleet_mod.shuttle_to_ship(self, g, p, sa, clients=cl)[1]
                        ),
                    ],
                )
            elif role == 'kolto_tank':
                gpos = (guest.get('guest') or {}).get('position') or self.districts.get('hub_plaza') or [0.0, 0.0, 0.0]
                tref = str(int(cid))
                try:
                    self._sandbox_op('move', tref, f'{float(gpos[0]):.2f}', f'{float(gpos[1]):.2f}', f'{float(gpos[2]):.2f}', 9999)
                except RuntimeError:
                    pass
                spec = {
                    'button': 'Kolto Station',
                    'title': 'KOLTO BACTA STATION',
                    'text': 'Your wounds are bathed in medicinal Kolto (+100% HP restored).\n\nSelect a medical or alignment service:',
                    'rows': [
                        '1. Requisition Medpac & Crystal (200 cr)',
                        '2. Pledge Light Side (Safe Until !pvp align)',
                        '3. Embrace Dark Side (Safe Until !pvp align)',
                        '4. Stand Neutral (Defensive Only)',
                    ],
                    'back': 'Close',
                }
                self.send_remote_menu(
                    int(cid),
                    spec,
                    [
                        lambda p=pname, g=guest: self._buy_kolto_crystal(p, g),
                        lambda p=pname, g=guest: self._handle_align_command(p, g, 'light'),
                        lambda p=pname, g=guest: self._handle_align_command(p, g, 'dark'),
                        lambda p=pname, g=guest: self._handle_align_command(p, g, 'neutral'),
                    ],
                )
            elif role == 'ops_board':
                comlink_mod.open_main_comlink(self, int(cid), pname, guest)
            elif role == 'ship_vault':
                comlink_mod.open_bank_menu(self, int(cid), pname, guest)
            elif role == 'module_transition':
                target_mod = str(ev.get('tag') or '').strip().lower()
                if target_mod == sandbox_mod.EBON_HAWK_ZONE_ID or sandbox_mod.is_ship_zone(target_mod):
                    self._board_ship(pname, guest, '', clients=clients)
                elif target_mod in sandbox_mod.ZONE_BY_ID:
                    self._travel_to_zone(pname, target_mod, guest_entry=guest)
                else:
                    cd_key = (pname.lower(), target_mod)
                    if (now - float(self._sealed_transit_cd.get(cd_key, 0.0))) >= 10.0:
                        self._sealed_transit_cd[cd_key] = now
                        self._say(
                            f"[TRANSIT] {pname}: Sector '{target_mod}' is sealed — use the Rapid Transit Terminal or Ebon Hawk."
                        )
            elif role == 'quest_broker':
                self._open_job_board_menu(int(cid), pname, guest)
            elif role.startswith('hqnpc_'):
                key_prefix = role[len('hqnpc_'):]
                tid_ev = int(ev.get('targetId') or 0)
                lrec = self.hub_legends.get(key_prefix) or next(
                    (
                        rec for k, rec in self.hub_legends.items()
                        if k[:24] == key_prefix or (tid_ev > 0 and int(rec.get('id') or 0) == tid_ev)
                    ),
                    None,
                )
                if lrec is not None:
                    self._talk_to_hq_npc(guest, lrec)
            elif role.startswith('vc_'):
                vendors_mod.open_consignment_vendor_menu(self, int(cid), pname, guest, vendor_id=f'hub_{role[3:]}')
            elif role.startswith('pv_'):
                vendors_mod.open_player_vendor_menu(self, int(cid), pname, guest, vendor_id=role[3:])
            elif role.startswith('craft_node_'):
                craft_mod.handle_node_harvest(self, int(cid), pname, guest, role)
            elif role.startswith('craft_harv_'):
                craft_mod.open_harvester_menu(self, int(cid), pname, guest, role[len('craft_harv_'):])
            elif role == 'craft_bench':
                craft_mod.open_workbench_menu(self, int(cid), pname, guest)
            elif role.startswith('dq_corpse_'):
                qid = role[len('dq_corpse_'):]
                q_owner, q_guest, q = self._resolve_dq_click_target(pname, guest, qid, clients)
                if q is not None:
                    was_done = bool(q.get('corpse_examined'))
                    q['corpse_examined'] = True
                    note = q.get('corpse_note') or q.get('forensics_body') or 'Precision vibroblade wound noted.'
                    clues = list(q.get('clues_found') or [])
                    if note and note not in clues:
                        clues.append(note)
                    q['clues_found'] = clues
                    if not was_done and isinstance(q.get('stages'), list):
                        dq_mod.advance_stage(q)
                    self._dirty_players.add(q_owner)
                    self._sync_player_dynamic_journals(q_owner, guest_entry=q_guest, notify=True)
                    self._save_players()
                    self._say(f"[FORENSICS] {pname} examined {q.get('victim_name') or q.get('victim') or 'the victim'}: {note}")
            elif role.startswith('dq_clue_'):
                qid = role[len('dq_clue_'):]
                q_owner, q_guest, q = self._resolve_dq_click_target(pname, guest, qid, clients)
                if q is not None:
                    was_done = bool(q.get('evidence_examined'))
                    q['evidence_examined'] = True
                    note = q.get('evidence_note') or q.get('forensics_clue') or 'Encrypted dock log matched.'
                    clues = list(q.get('clues_found') or [])
                    if note and note not in clues:
                        clues.append(note)
                    q['clues_found'] = clues
                    if not was_done and isinstance(q.get('stages'), list):
                        dq_mod.advance_stage(q)
                    self._dirty_players.add(q_owner)
                    self._sync_player_dynamic_journals(q_owner, guest_entry=q_guest, notify=True)
                    self._save_players()
                    self._say(f"[EVIDENCE] {pname} decrypted datalog: {note}")
            elif role.startswith('dq_suspect_'):
                rest = role[len('dq_suspect_'):]
                qid, _, s_str = rest.rpartition('_')
                q_owner, q_guest, q = self._resolve_dq_click_target(pname, guest, qid, clients)
                if q is not None and s_str.isdigit():
                    self._open_murder_suspect_menu(int(cid), q_owner, q_guest, q, int(s_str))
            elif role.startswith('dq_thief_'):
                qid = role[len('dq_thief_'):]
                q_owner, q_guest, q = self._resolve_dq_click_target(pname, guest, qid, clients)
                if q is not None:
                    self._open_thief_confront_menu(int(cid), q_owner, q_guest, q, target_id)
            elif role.startswith('dq_drop_'):
                qid = role[len('dq_drop_'):]
                q_owner, q_guest, q = self._resolve_dq_click_target(pname, guest, qid, clients)
                if q is not None:
                    st = dq_mod.current_stage(q) or {}
                    meta = st.get('meta') or {}
                    if st.get('kind') != 'loot_pickup' or meta.get('drop_claimed'):
                        self._say(f"{pname}: container already emptied.")
                        continue
                    drop_tpl = str(meta.get('drop_tpl') or q.get('required_item_tpl') or '').strip().lower()
                    drop_lbl = str(meta.get('drop_label') or q.get('required_item_label') or drop_tpl)
                    tref_o = str(int((q_guest or {}).get('id'))) if (isinstance(q_guest, dict) and q_guest.get('id') is not None) else q_owner
                    if drop_tpl and not is_unique_item(drop_tpl):
                        if not self._give_item_to_guest(tref_o, drop_tpl):
                            self._say(f"{q_owner}: inventory full — could not pick up {drop_lbl}.")
                            continue
                    meta['drop_claimed'] = True
                    try:
                        self._sandbox_op('remove_object', int(target_id))
                    except RuntimeError:
                        pass
                    self._say(f"[LOOTED] {q_owner} picked up {drop_lbl} ({drop_tpl}) into inventory.")
                    self._advance_dynamic_quest_stage(q_owner, q_guest, q, detail=f"Picked up {drop_lbl}.")
            elif role.startswith('dq_prop_'):
                qid = role[len('dq_prop_'):]
                q_owner, q_guest, q = self._resolve_dq_click_target(pname, guest, qid, clients)
                if q is not None:
                    st = dq_mod.current_stage(q) or {}
                    if st.get('kind') == 'deliver_item':
                        self._handle_dynamic_quest_turnin(q_owner, q_guest, q)
                    else:
                        self._advance_dynamic_quest_stage(q_owner, q_guest, q, detail=f"Examined {st.get('label') or 'objective'}.")
            elif role.startswith('dq_nexus_'):
                qid = role[len('dq_nexus_'):]
                q_owner, q_guest, q = self._resolve_dq_click_target(pname, guest, qid, clients)
                if q is not None:
                    self._open_nexus_choice_menu(int(cid), q_owner, q_guest, q)
            elif role.startswith('dq_vip_') or role.startswith('dq_hostage_'):
                qid = role.split('_', 2)[-1]
                q_owner, q_guest, q = self._resolve_dq_click_target(pname, guest, qid, clients)
                if q is not None:
                    self._dispatch_quest_beat_voice(
                        q_owner, q_guest, q,
                        str(q.get('target_name') or 'Contact'),
                        'vip_or_hostage',
                        'escort_rally',
                        npc_id=target_id,
                    )
                    self._advance_dynamic_quest_stage(q_owner, q_guest, q, detail=f"Rallied {q.get('target_name') or 'contact'}.")
            elif role.startswith('dq_extract_'):
                qid = role[len('dq_extract_'):]
                q_owner, q_guest, q = self._resolve_dq_click_target(pname, guest, qid, clients)
                if q is not None:
                    self._say(f"[EXTRACTION] {q_owner} secured safe extraction at the shuttle beacon!")
                    self._advance_dynamic_quest_stage(q_owner, q_guest, q, detail='Reached extraction beacon.')
            elif role.startswith('dq_courier_') or role.startswith('dq_patron_'):
                qid = role.split('_', 2)[-1]
                q_owner, q_guest, q = self._resolve_dq_click_target(pname, guest, qid, clients)
                if q is not None:
                    self._handle_dynamic_quest_turnin(q_owner, q_guest, q)
            elif role.startswith('dq_disp_'):
                rest = role[len('dq_disp_'):]
                qid, _, d_str = rest.rpartition('_')
                q_owner, q_guest, q = self._resolve_dq_click_target(pname, guest, qid, clients)
                if q is not None:
                    inter = list(q.get('interviewed') or ())
                    d_idx = int(d_str) if d_str.isdigit() else 0
                    if d_idx not in inter:
                        inter.append(d_idx)
                        q['interviewed'] = inter
                        disps = q.get('disputants') or ('Delegate A', 'Delegate B')
                        d_name = disps[d_idx] if d_idx < len(disps) else f'Delegate #{d_idx + 1}'
                        self._dispatch_quest_beat_voice(
                            q_owner, q_guest, q,
                            d_name,
                            'faction_delegate',
                            'disputant_plea',
                            npc_id=target_id,
                            extra=dict(side_index=d_idx, disputants=list(disps)),
                        )
                        self._advance_dynamic_quest_stage(q_owner, q_guest, q, detail=f"Heard statement from {d_name}.")
            elif role.startswith('dq_salvage_'):
                qid = role[len('dq_salvage_'):]
                sp_dq = self.dq_spawns.get(qid)
                q_owner, q_guest, q = self._resolve_dq_click_target(pname, guest, qid, clients)
                if q is not None:
                    if isinstance(sp_dq, dict) and 'salvage_id' in sp_dq:
                        if not sp_dq.get('salvage_id') or (target_id and int(sp_dq.get('salvage_id') or 0) != int(target_id)):
                            self._say_to_player(pname, guest, f"{pname}: salvage node already searched.")
                            continue
                        sp_dq['salvage_id'] = 0
                    self._advance_dynamic_quest_stage(q_owner, q_guest, q, detail='Inspected salvage container.')
            elif role.startswith('dq_node_'):
                rest = role[len('dq_node_'):]
                qid, _, _nidx = rest.rpartition('_')
                sp_dq = self.dq_spawns.get(qid)
                q_owner, q_guest, q = self._resolve_dq_click_target(pname, guest, qid, clients)
                if q is not None:
                    if isinstance(sp_dq, dict) and isinstance(sp_dq.get('node_ids'), list) and target_id > 0:
                        if int(target_id) not in sp_dq['node_ids']:
                            self._say_to_player(pname, guest, f"{pname}: relay node already disabled.")
                            continue
                        sp_dq['node_ids'].remove(int(target_id))
                    try:
                        self._sandbox_op('remove_object', int(target_id))
                    except RuntimeError:
                        pass
                    if isinstance(q.get('stages'), list):
                        changed, done_all = self._advance_dynamic_quest_stage(q_owner, q_guest, q, detail='Disabled hostile security relay.')
                        if not changed and not done_all:
                            st_c = dq_mod.current_stage(q) or {}
                            self._say(f"[SABOTAGE] {pname} disabled hostile relay ({st_c.get('progress', 0)}/{st_c.get('target_count', 2)}).")
                    else:
                        q['progress'] = int(q.get('progress') or 0) + 1
                        tgt = max(1, int(q.get('target_count') or 2))
                        if q['progress'] >= tgt:
                            self._complete_dynamic_quest(q_owner, q_guest, q, resolution='standard')
                        else:
                            self._dirty_players.add(q_owner)
                            self._sync_player_dynamic_journals(q_owner, guest_entry=q_guest, notify=True)
                            self._save_players()
                            self._say(f"[SABOTAGE] {pname} disabled hostile relay ({q['progress']}/{tgt}).")
            elif role == 'conquest_beacon':
                comlink_mod.open_conquest_beacon_menu(self, int(cid), pname, guest)
            elif role == 'holodeck_term':
                comlink_mod.open_holodeck_menu(self, int(cid), pname, guest, page=0)
            elif role == 'field_quartermaster':
                comlink_mod.open_field_quartermaster_menu(self, int(cid), pname, guest)
            elif role == 'rift_holo':
                self._handle_claim_command(pname, guest, now)
            elif role.startswith('event_chest_') and hasattr(self, 'event_mgr') and self.event_mgr is not None:
                self.event_mgr.handle_chest_interact(self, guest, pname, role[len('event_chest_'):], now)
            elif role.startswith('merc_') and hasattr(self, 'merc_mgr') and self.merc_mgr is not None:
                self.merc_mgr.handle_interact(self, int(cid), pname, role, target_id)
            elif role == 'player' and target_id > 0:
                target_c = next(
                    (c for c in clients if int((c.get('guest') or {}).get('id') or 0) == target_id),
                    None,
                )
                if target_c is not None:
                    tname = (target_c.get('guest') or {}).get('name') or target_c.get('name') or 'Traveller'
                    spec = {
                        'button': 'Player Social',
                        'title': f'TRAVELLER: {tname[:24]}',
                        'text': f'Interact with fellow spacer {tname}.\nInvite to custom Strike Party or challenge to PvP.',
                        'rows': [
                            f'1. Invite {tname[:20]} to Party',
                            '2. Toggle PvP FFA Flag',
                            '3. Accept Pending Party Invite',
                            '4. Toggle Alignment PvP (!pvp align)',
                        ],
                        'back': 'Close',
                    }
                    self.send_remote_menu(
                        int(cid),
                        spec,
                        [
                            lambda p=pname, g=guest, tn=tname, cl=clients: self._handle_party_command(p, g, f'invite {tn}', cl),
                            lambda p=pname, g=guest, n=now: self._handle_pvp_command(p, g, 'off' if self._ensure_player(p).get('pvp_ffa') else 'on', n),
                            lambda p=pname, g=guest, cl=clients: self._handle_party_command(p, g, 'accept', cl),
                            lambda p=pname, g=guest, n=now: self._handle_pvp_command(p, g, 'align', n),
                        ],
                    )

    def _claim_nearby_chest(self, guest_entry, now):
        g = guest_entry.get('guest') or {}
        gname = g.get('name') or guest_entry.get('name') or 'Traveller'
        cid = guest_entry.get('id')
        tref = str(int(cid)) if cid is not None else gname
        gpos = g.get('position') or [0.0, 0.0, 0.0]
        ready = []
        for ch_id, rec in self.container_timers.items():
            if not rec.get('has_loot'):
                continue
            cpos = rec.get('pos') or gpos
            d = math.dist(gpos[:2], cpos[:2]) if len(cpos) >= 2 else 0.0
            if d <= 18.0:
                ready.append((d, ch_id, rec))
        if not ready:
            self._say(f"{gname}, no stocked supply chest within 18m (wait for chest respawn).")
            return False
        ready.sort(key=lambda item: item[0])
        _, _chid, rec = ready[0]
        loot_table = K2_CHEST_LOOT_TABLE if (self.zone.game_id == 'k2' or self.config.galaxy_mode == 'k2') else CHEST_LOOT_TABLE
        tpl, label = self.rng.choice(loot_table)
        if is_unique_item(tpl):
            return False
        if self._give_item_to_guest(tref, tpl):
            rec['has_loot'] = False
            rec['next_refill_at'] = now + float(self.config.chest_respawn_sec)
            self._say(f"[CHEST] {gname} looted {label} ({tpl}) from {rec['tag']}.")
            return True
        return False
