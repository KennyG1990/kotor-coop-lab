"""The combat holodeck, conquest reports and kolto crystals."""
from __future__ import annotations

import math
from .. import conquest as conquest_mod
from .. import mmo_comlink as comlink_mod
from .. import mmo_raids as raids_mod
from .. import mmo_ship_fleet as fleet_mod


class ServicesMixin:
    """The combat holodeck, conquest reports and kolto crystals."""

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
