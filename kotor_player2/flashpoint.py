"""Multi-Stage Co-Op Flashpoint Encounter Engine (`fp_enclave`).

Drives the 3-stage instanced dungeon encounter:
  Stage 1 (`Perimeter Minefield`): Click Rakatan Slicing Console (`mmo_slicing_console`) to detonate
    Volatile Perimeter Mine (`mmo_volatile_mine`) onto Sith guards (+250 XP, +150 cr).
  Stage 2 (`Defense Matrix Override`): Click Rakatan Defense Matrix (`mmo_turret_console`) to flip
    hostile Assault Droids to `Friendly1` (faction 2) against the Sith Overseer (+400 XP, +250 cr).
  Stage 3 (`Sanctum Boss: Archon Vaelor`): Spawns custom 3D model `Archon Vaelor` (`n_rakatboss`,
    fallback `g_darkjedi005`) with 80% DR Force Ward shattered via 2-player Force Combo.
  Stage 4 (`Flashpoint Cleared`): Awards Raid Unique (`g_w_lghtsbr06` + `g_w_sbrcrstl18`), persists
    to authoritative server vault (`sync_vault_snapshots`), and opens an Extraction Shuttle Terminal.
"""
from __future__ import annotations

import math
import time


class FlashpointEncounterManager:
    """Orchestrates the 3-stage Enclave Siege Flashpoint on a dedicated `flashpoint` shard."""

    STAGE_TITLES = {
        1: 'Stage 1/3: Perimeter Minefield',
        2: 'Stage 2/3: Defense Matrix',
        3: 'Stage 3/3: Archon Vaelor',
        4: 'Flashpoint Cleared!',
    }
    STAGE_DETAILS = {
        1: 'Slice Console or defeat Sith guards',
        2: 'Override Droid IFF & defeat Overseer',
        3: 'Use 2P Force Combo to break Ward!',
        4: 'Loot vaulted - use Extraction Shuttle',
    }

    def __init__(self, daemon):
        self.daemon = daemon
        self.stage = 0
        self.mine_console_id = None
        self.mine_prop_id = None
        self.turret_console_id = None
        self.extraction_shuttle_id = None
        self.stage1_guards = []
        self.stage2_droids = []
        self.stage2_overseer_id = None
        self.boss_id = None
        self.droids_flipped = False
        self.clears = 0
        self.term_positions = {}

    def _base(self):
        return self.daemon.districts.get('hub_plaza') or (0.0, 0.0, 0.0)

    def _remove_prop(self, obj_id):
        if not obj_id:
            return
        try:
            self.daemon._sandbox_op('remove_object', int(obj_id))
        except Exception:
            pass

    def _spawn_term(self, appearance: int, tag: str, role: str, pos, name: str):
        safe = self.daemon._safe_point(pos, clearance=0.75)
        self.term_positions[role] = safe
        try:
            res = self.daemon._sandbox_op(
                'spawn_placeable',
                int(appearance),
                tag,
                role,
                f'{float(safe[0]):.2f}',
                f'{float(safe[1]):.2f}',
                f'{float(safe[2]):.2f}',
                '0.0',
                name,
            )
            return int(res.get('id') or 0) or None
        except Exception:
            return None

    def current_objective(self) -> tuple[str, str]:
        title = self.STAGE_TITLES.get(self.stage, 'Flashpoint: Enclave Siege')
        detail = self.STAGE_DETAILS.get(self.stage, '')
        return title, detail

    def start(self):
        self.stage = 1
        self._start_stage1()
        return self.stage

    def _start_stage1(self):
        base = self._base()
        self.stage = 1
        self.stage1_guards = []
        self.mine_console_id = self._spawn_term(
            23, 'mmo_slicing_console', 'fp_slice',
            (base[0] + 2.6, base[1] + 1.8, base[2]),
            'Rakatan Slicing Console',
        )
        self.mine_prop_id = self._spawn_term(
            147, 'mmo_volatile_mine', 'fp_mine',
            (base[0] + 5.2, base[1] + 0.0, base[2]),
            'Volatile Perimeter Mine',
        )
        for idx in range(2):
            off_y = -1.3 if idx == 0 else 1.3
            pos = self.daemon._safe_point((base[0] + 5.8, base[1] + off_y, base[2]), clearance=0.75)
            res = self.daemon._spawn_hostile_creature(
                ('n_sithsoldier01', 'g_sithtroop01', 'g_darkjedi01'),
                pos,
                tier='mob',
            )
            if res:
                self.stage1_guards.append(int(res[0]))
        self.daemon._say('[FLASHPOINT 1/3] Perimeter Minefield armed - slice the Rakatan Console or defeat the Sith guards!')

    def _detonate_stage1_mines(self, actor_name: str):
        if self.stage != 1:
            return
        for oid in (self.mine_prop_id, *self.stage1_guards):
            if oid:
                try:
                    self.daemon._sandbox_op('vfx', 4004, int(oid))
                except Exception:
                    pass
        for gid in list(self.stage1_guards):
            try:
                self.daemon._sandbox_op('kill', int(gid))
            except Exception:
                pass
        self._remove_prop(self.mine_prop_id)
        self._remove_prop(self.mine_console_id)
        self.mine_prop_id = None
        self.mine_console_id = None
        self.daemon._say(f'[FLASHPOINT] {actor_name} overloaded the Perimeter Mines - Sith guards vaporized (+250 XP, +150 cr)!')
        self._reward_all_shard_players(250, 150)
        self._start_stage2()

    def _start_stage2(self):
        base = self._base()
        self.stage = 2
        self.droids_flipped = False
        self.stage2_droids = []
        self.stage2_overseer_id = None
        self.turret_console_id = self._spawn_term(
            122, 'mmo_turret_console', 'fp_turret',
            (base[0] + 3.2, base[1] - 2.0, base[2]),
            'Rakatan Defense Matrix',
        )
        for idx in range(2):
            off_y = -1.6 if idx == 0 else 1.6
            pos = self.daemon._safe_point((base[0] + 6.0, base[1] + off_y, base[2]), clearance=0.75)
            res = self.daemon._spawn_hostile_creature(
                ('g_assaultdroid01', 'g_combatdroid01', 'n_sithsoldier01'),
                pos,
                tier='mob',
            )
            if res:
                self.stage2_droids.append(int(res[0]))
        ov_pos = self.daemon._safe_point((base[0] + 7.4, base[1] + 0.0, base[2]), clearance=0.85)
        ov_res = self.daemon._spawn_hostile_creature(
            ('g_darkjedi02', 'g_darkjedi01', 'g_darkjedi005'),
            ov_pos,
            tier='champion',
        )
        if ov_res:
            self.stage2_overseer_id = int(ov_res[0])
        self.daemon._say('[FLASHPOINT 2/3] Defense Matrix active - override Droid IFF at the console & defeat the Sith Security Overseer!')

    def _override_stage2_droids(self, actor_name: str):
        if self.stage != 2:
            return
        self.droids_flipped = True
        flipped = 0
        for did in list(self.stage2_droids):
            try:
                self.daemon._sandbox_op('set_faction', int(did), 2)  # Faction::Friendly1
                self.daemon._sandbox_op('vfx', 1011, int(did))
                flipped += 1
            except Exception:
                pass
        if self.stage2_overseer_id:
            self.daemon._send_npc_bark(
                self.stage2_overseer_id,
                'g_darkjedi02',
                tier='champion',
                custom_text='The droids turned! Destroy them!',
                sound_entry=11,
                style=0,
                duration=4.0,
            )
            self.daemon._apply_npc_damage(self.stage2_overseer_id, 180)
        self._remove_prop(self.turret_console_id)
        self.turret_console_id = None
        self.daemon._say(f'[FLASHPOINT] {actor_name} overrode Defense Matrix IFF ({flipped} Assault Droids now allied)!')

    def _start_stage3(self):
        base = self._base()
        self.stage = 3
        boss_pos = self.daemon._safe_point((base[0] + 6.4, base[1] + 0.0, base[2]), clearance=0.95)
        res = self.daemon._spawn_hostile_creature(
            ('n_rakatboss', 'g_darkjedi005', 'g_darkjedi01'),
            boss_pos,
            boss_buff=True,
            tier='raid_boss',
            player_count=max(1, len(self.daemon._active_guest_names)),
        )
        if res:
            cid, tpl, mhp = res
            self.boss_id = int(cid)
            try:
                self.daemon._sandbox_op('vfx', 1011, self.boss_id)
            except Exception:
                pass
            maxhp = max(600, int(mhp))
            self.daemon.boss = dict(
                name='Archon Vaelor',
                tpl=tpl,
                add_tpl='g_assaultdroid01',
                xp=1000,
                credits=750,
                anchor=boss_pos,
                id=self.boss_id,
                phase=3,
                total_phases=4,
                maxhp=maxhp,
                base_maxhp=maxhp,
                scaled_players=max(1, len(self.daemon._active_guest_names)),
                dead_until=1e12,
                ward_active=True,
                ward_triggered=True,
                ward_hp_floor=maxhp,
                ward_last_hp=maxhp,
                ward_guards=set(),
                ward_vulnerable_until=0.0,
                flashpoint_managed=True,
            )
            self.daemon._send_npc_bark(
                self.boss_id,
                tpl,
                tier='raid_boss',
                custom_text='My Rakatan Force Ward is absolute - strike together or fall!',
                sound_entry=11,
                style=2,
                duration=4.5,
            )
            self.daemon._say(
                f'[FLASHPOINT BOSS] Archon Vaelor ({tpl}) emerged with a Force Ward (80% DR) - shatter it with a 2-Player Force Combo!'
            )

    def _finish_operation(
        self,
        clients,
        *,
        xp: int,
        credits: int,
        loot_items: tuple,
        announcement: str,
        is_raid: bool = False,
    ):
        if self.stage >= 4:
            return
        self.stage = 4
        self.clears += 1
        base = self._base()
        if self.daemon.boss:
            self.daemon.boss['id'] = None
            self.daemon.boss['ward_active'] = False
            self.daemon.boss['dead_until'] = 1e12
        self.daemon.boss_kills += 1
        for c in (clients or ()):
            g = c.get('guest') or {}
            gname = g.get('name') or c.get('name')
            cid = c.get('id')
            tref = str(int(cid)) if cid is not None else gname
            self.daemon._grant_xp_and_credits(c, xp, credits)
            for item_tpl in loot_items:
                self.daemon._give_item_to_guest(tref, item_tpl)
            prec = self.daemon._ensure_player(gname, mark_dirty=True)
            prec['flashpoint_clears'] = int(prec.get('flashpoint_clears') or 0) + 1
            if is_raid:
                prec['raid_clears'] = int(prec.get('raid_clears') or 0) + 1
            uniques = list(prec.get('uniques_earned') or [])
            for item_tpl in loot_items:
                if item_tpl not in uniques:
                    uniques.append(item_tpl)
            prec['uniques_earned'] = uniques
        try:
            self.daemon.sync_vault_snapshots()
        except Exception:
            self.daemon._save_players()
        self.extraction_shuttle_id = self._spawn_term(
            103, 'mmo_shuttle_term', 'shuttle_term',
            (base[0] + 2.2, base[1] + 0.0, base[2]),
            'Extraction Shuttle Terminal',
        )
        self.daemon._say(announcement)

    def _finish_flashpoint(self, clients):
        self._finish_operation(
            clients,
            xp=1000,
            credits=750,
            loot_items=('g_w_lghtsbr06', 'g_w_sbrcrstl18'),
            announcement='[FLASHPOINT CLEARED!] Archon Vaelor defeated! Raid Unique Vaulted (+1000 XP, +750 cr, Mantle of the Force) - use the Extraction Shuttle!',
            is_raid=False,
        )

    def _reward_all_shard_players(self, xp: int, credits: int):
        try:
            net = self.daemon.host.state('netstatus')
            clients = (net or {}).get('clients') or ()
        except Exception:
            clients = ()
        for c in clients:
            self.daemon._grant_xp_and_credits(c, xp, credits)
        if clients:
            self.daemon.sync_vault_snapshots()

    def handle_interact(self, client_entry, cid: int, pname: str, role: str, target_id: int) -> bool:
        if role in ('fp_slice', 'fp_mine') and self.stage == 1:
            spec = {
                'button': 'Perimeter Mine',
                'title': 'PERIMETER MINE MATRIX',
                'text': 'Sith Perimeter Guards hold the breach beside unstable Rakatan ordnance.\n\nDetonate remotely?',
                'rows': [
                    '1. Slice & Detonate Perimeter Mines (250 XP)',
                    '2. Cancel',
                ],
                'back': 'Close',
            }
            self.daemon.send_remote_menu(
                cid,
                spec,
                [
                    lambda: self._detonate_stage1_mines(pname),
                    lambda: None,
                ],
            )
            return True

        if role == 'fp_turret' and self.stage == 2:
            spec = {
                'button': 'Defense Matrix',
                'title': 'DEFENSE MATRIX IFF',
                'text': 'Rakatan Assault Droids run legacy friend-or-foe keys.\n\nRewrite IFF to Allied?',
                'rows': [
                    '1. Override Droid IFF -> Allied Squad',
                    '2. Cancel',
                ],
                'back': 'Close',
            }
            self.daemon.send_remote_menu(
                cid,
                spec,
                [
                    lambda: self._override_stage2_droids(pname),
                    lambda: None,
                ],
            )
            return True
        return False

    def tick(self, by_id: dict, clients: list, now: float):
        if self.stage == 1:
            alive = [
                gid for gid in self.stage1_guards
                if gid in by_id and not (by_id[gid] or {}).get('dead')
            ]
            if self.stage1_guards and not alive:
                self._remove_prop(self.mine_prop_id)
                self._remove_prop(self.mine_console_id)
                self.mine_prop_id = None
                self.mine_console_id = None
                self._reward_all_shard_players(250, 150)
                self._start_stage2()
        elif self.stage == 2:
            ov = by_id.get(self.stage2_overseer_id) if self.stage2_overseer_id else None
            if self.stage2_overseer_id and (ov is None or ov.get('dead')):
                self._remove_prop(self.turret_console_id)
                self.turret_console_id = None
                self._reward_all_shard_players(400, 250)
                self._start_stage3()
        elif self.stage == 3:
            bid = self.boss_id or (self.daemon.boss or {}).get('id')
            bobj = by_id.get(bid) if bid else None
            if bid is not None and (bobj is None or bobj.get('dead')):
                self._finish_flashpoint(clients)
            elif bobj is not None and self.daemon.boss:
                hp = int(bobj.get('hp') or 0)
                mhp = max(self.daemon.boss['maxhp'], int(bobj.get('maxhp') or 1))
                self.daemon.boss['maxhp'] = mhp
                if self.daemon.boss.get('ward_active'):
                    prev_hp = int(self.daemon.boss.get('ward_last_hp') or self.daemon.boss.get('ward_hp_floor') or hp)
                    if hp < prev_hp:
                        allowed = max(1, int(round((prev_hp - hp) * 0.20)))
                        mitigated = max(1, prev_hp - allowed)
                        if mitigated > hp:
                            self.daemon._clamp_boss_ward_hp(bid, mitigated)
                            hp = mitigated
                    self.daemon.boss['ward_last_hp'] = hp


class LeviathanRaidEncounterManager(FlashpointEncounterManager):
    """Orchestrates the 3-stage Interdictor Leviathan Raid (`raid_leviathan` -> `lev_m40ac`)."""

    STAGE_TITLES = {
        1: 'Raid 1/3: Detention Hangar',
        2: 'Raid 2/3: Saul Karath Bridge',
        3: 'Raid 3/3: Darth Malak',
        4: 'Leviathan Raid Cleared!',
    }
    STAGE_DETAILS = {
        1: 'Slice Hangar Console or clear Sith Guards',
        2: 'Flip War Droid IFF & defeat Saul Karath',
        3: 'Break Malak Ward: Combo or Grenade!',
        4: 'Leviathan loot vaulted - use Shuttle',
    }

    def _start_stage1(self):
        base = self._base()
        self.stage = 1
        self.stage1_guards = []
        self.mine_console_id = self._spawn_term(
            23, 'mmo_lev_console', 'fp_lev_slice',
            (base[0] + 2.6, base[1] + 1.8, base[2]),
            'Detention Security Console',
        )
        self.mine_prop_id = self._spawn_term(
            147, 'mmo_lev_charge', 'fp_lev_charge',
            (base[0] + 5.2, base[1] + 0.0, base[2]),
            'Volatile Hangar Charge',
        )
        for idx in range(3):
            off_y = (-1.6, 0.0, 1.6)[idx]
            pos = self.daemon._safe_point((base[0] + 5.8, base[1] + off_y, base[2]), clearance=0.75)
            res = self.daemon._spawn_hostile_creature(
                ('lev40_sithtroopa', 'g_sithcomm02', 'n_sithsoldier01'),
                pos,
                tier='mob',
            )
            if res:
                self.stage1_guards.append(int(res[0]))
        self.daemon._say('[LEVIATHAN RAID 1/3] Detention Hangar locked down — slice the Security Console or defeat the Sith Marines!')

    def _detonate_stage1_mines(self, actor_name: str):
        if self.stage != 1:
            return
        for oid in (self.mine_prop_id, *self.stage1_guards):
            if oid:
                try:
                    self.daemon._sandbox_op('vfx', 4004, int(oid))
                except Exception:
                    pass
        for gid in list(self.stage1_guards):
            try:
                self.daemon._sandbox_op('kill', int(gid))
            except Exception:
                pass
        self._remove_prop(self.mine_prop_id)
        self._remove_prop(self.mine_console_id)
        self.mine_prop_id = None
        self.mine_console_id = None
        self.daemon._say(f'[LEVIATHAN] {actor_name} overloaded the Hangar Charge — Sith Detention squad eliminated (+350 XP, +200 cr)!')
        self._reward_all_shard_players(350, 200)
        self._start_stage2()

    def _start_stage2(self):
        base = self._base()
        self.stage = 2
        self.droids_flipped = False
        self.stage2_droids = []
        self.stage2_overseer_id = None
        self.turret_console_id = self._spawn_term(
            58, 'mmo_lev_turret', 'fp_lev_turret',
            (base[0] + 3.2, base[1] - 2.0, base[2]),
            'Bridge Turret Matrix',
        )
        for idx in range(2):
            off_y = -1.8 if idx == 0 else 1.8
            pos = self.daemon._safe_point((base[0] + 6.0, base[1] + off_y, base[2]), clearance=0.75)
            res = self.daemon._spawn_hostile_creature(
                ('lev40_wardroid', 'g_assaultdroid01'),
                pos,
                tier='mob',
            )
            if res:
                self.stage2_droids.append(int(res[0]))
        ov_pos = self.daemon._safe_point((base[0] + 7.6, base[1] + 0.0, base[2]), clearance=0.85)
        ov_res = self.daemon._spawn_hostile_creature(
            ('lev40_saulkarath', 'lev40_saulbridge', 'g_sithcomm02'),
            ov_pos,
            tier='champion',
        )
        if ov_res:
            sid, stpl, _ = ov_res
            self.stage2_overseer_id = int(sid)
            self.daemon._tune_npc_combat_ai(sid, stpl, tier='champion', hp_override=2200)
        self.daemon._say('[LEVIATHAN RAID 2/3] Admiral Saul Karath holds the Bridge — flip the War Droid IFF & bring down Karath!')

    def _override_stage2_droids(self, actor_name: str):
        if self.stage != 2:
            return
        self.droids_flipped = True
        flipped = 0
        for did in list(self.stage2_droids):
            try:
                self.daemon._sandbox_op('set_faction', int(did), 2)
                self.daemon._sandbox_op('vfx', 1011, int(did))
                flipped += 1
            except Exception:
                pass
        if self.stage2_overseer_id:
            self.daemon._send_npc_bark(
                self.stage2_overseer_id,
                'lev40_saulkarath',
                tier='champion',
                custom_text='The War Droids turned! Seal the bridge bulkheads!',
                sound_entry=11,
                style=0,
                duration=4.0,
            )
            self.daemon._apply_npc_damage(self.stage2_overseer_id, 500)
        self._remove_prop(self.turret_console_id)
        self.turret_console_id = None
        self.daemon._say(f'[LEVIATHAN] {actor_name} flipped Bridge Turret IFF ({flipped} War Droids allied, -500 HP shield drop on Saul)!')

    def _start_stage3(self):
        base = self._base()
        self.stage = 3
        pcount = max(2, len(self.daemon._active_guest_names))
        boss_pos = self.daemon._safe_point((base[0] + 6.8, base[1] + 0.0, base[2]), clearance=0.95)
        res = self.daemon._spawn_hostile_creature(
            ('lev40_darthmalak', 'g_darkjedi005'),
            boss_pos,
            boss_buff=True,
            tier='raid_boss',
            player_count=pcount,
        )
        if res:
            cid, tpl, mhp = res
            self.boss_id = int(cid)
            target_hp = max(4200, 4200 + 800 * max(0, pcount - 2), int(mhp))
            tuned = self.daemon._tune_npc_combat_ai(
                self.boss_id, tpl, tier='raid_boss', hp_override=target_hp, player_count=pcount,
            )
            maxhp = max(target_hp, int(tuned or target_hp))
            try:
                self.daemon._sandbox_op('vfx', 1011, self.boss_id)
            except Exception:
                pass
            self.daemon.boss = dict(
                name='Darth Malak',
                tpl=tpl,
                add_tpl='lev40_sithtroopa',
                xp=1800,
                credits=1200,
                anchor=boss_pos,
                id=self.boss_id,
                phase=3,
                total_phases=4,
                maxhp=maxhp,
                base_maxhp=maxhp,
                scaled_players=pcount,
                dead_until=1e12,
                ward_active=True,
                ward_triggered=True,
                ward_hp_floor=maxhp,
                ward_last_hp=maxhp,
                ward_guards=set(),
                ward_vulnerable_until=0.0,
                flashpoint_managed=True,
            )
            self.daemon._send_npc_bark(
                self.boss_id,
                tpl,
                tier='raid_boss',
                custom_text='You stand aboard the Leviathan. Witness the true power of the Dark Side!',
                sound_entry=25,
                style=2,
                duration=4.5,
            )
            self.daemon._say(
                f'[LEVIATHAN RAID BOSS] Darth Malak ({maxhp} HP) engages with a Force Ward (80% DR) — shatter it with a 2P Combo or Ion/Thermal Grenade!'
            )

    def _finish_flashpoint(self, clients):
        self._finish_operation(
            clients,
            xp=1800,
            credits=1200,
            loot_items=('g_a_class9003', 'g_w_dsrptpstl002'),
            announcement='[LEVIATHAN RAID CLEARED!] Darth Malak repelled (+1800 XP, +1200 cr, Heavy Exoskeleton & Ripper vaulted) — board the Extraction Shuttle!',
            is_raid=True,
        )

    def handle_interact(self, client_entry, cid: int, pname: str, role: str, target_id: int) -> bool:
        if role in ('fp_lev_slice', 'fp_lev_charge') and self.stage == 1:
            spec = {
                'button': 'Detention Lock',
                'title': 'DETENTION HANGAR LOCKDOWN',
                'text': 'Sith Marines guard the Leviathan docking clamp beside unstable hangar ordnance.\n\nTrigger overload?',
                'rows': [
                    '1. Overload Conduit & Detonate Charge (350 XP)',
                    '2. Cancel',
                ],
                'back': 'Close',
            }
            self.daemon.send_remote_menu(
                cid,
                spec,
                [
                    lambda: self._detonate_stage1_mines(pname),
                    lambda: None,
                ],
            )
            return True
        if role == 'fp_lev_turret' and self.stage == 2:
            spec = {
                'button': 'Bridge Turret',
                'title': 'LEVIATHAN BRIDGE MATRIX',
                'text': "Leviathan War Droids patrol Admiral Saul Karath's command deck.\n\nRewrite IFF keys to Allied?",
                'rows': [
                    '1. Flip War Droid IFF & Drop Saul Bridge Shield',
                    '2. Cancel',
                ],
                'back': 'Close',
            }
            self.daemon.send_remote_menu(
                cid,
                spec,
                [
                    lambda: self._override_stage2_droids(pname),
                    lambda: None,
                ],
            )
            return True
        return False

    def tick(self, by_id: dict, clients: list, now: float):
        if self.stage == 1:
            alive = [
                gid for gid in self.stage1_guards
                if gid in by_id and not (by_id[gid] or {}).get('dead')
            ]
            if self.stage1_guards and not alive:
                self._remove_prop(self.mine_prop_id)
                self._remove_prop(self.mine_console_id)
                self.mine_prop_id = None
                self.mine_console_id = None
                self._reward_all_shard_players(350, 200)
                self._start_stage2()
        elif self.stage == 2:
            ov = by_id.get(self.stage2_overseer_id) if self.stage2_overseer_id else None
            if self.stage2_overseer_id and (ov is None or ov.get('dead')):
                self._remove_prop(self.turret_console_id)
                self.turret_console_id = None
                self._reward_all_shard_players(600, 400)
                self._start_stage3()
        else:
            super().tick(by_id, clients, now)


class StarForgeRaidEncounterManager(FlashpointEncounterManager):
    """Endgame Level-20 Raid (`raid_star_forge` -> `sta_m45ad`) with Captive Jedi Stasis Tank drain/sever."""

    STAGE_TITLES = {
        1: 'Star Forge 1/3: Foundry Breach',
        2: 'Star Forge 2/3: Dark Masters',
        3: 'Star Forge 3/3: Darth Malak (Lv20)',
        4: 'Star Forge Destroyed!',
    }
    STAGE_DETAILS = {
        1: 'Overload Foundry or defeat Lv20 Droids',
        2: 'Use Force Suppressor & slay Dark Masters',
        3: 'Sever Stasis Tanks & shatter Malak Ward!',
        4: 'Endgame loot vaulted - use Shuttle',
    }

    def __init__(self, daemon):
        super().__init__(daemon)
        self.stasis_tanks: list[int] = []
        self.next_drain_at: float = 0.0

    def _start_stage1(self):
        base = self._base()
        self.stage = 1
        self.stage1_guards = []
        self.mine_console_id = self._spawn_term(
            23, 'mmo_sf_foundry', 'fp_sf_foundry',
            (base[0] + 2.8, base[1] + 1.8, base[2]),
            'Foundry Overload Conduit',
        )
        for idx in range(3):
            off_y = (-2.0, 0.0, 2.0)[idx]
            pos = self.daemon._safe_point((base[0] + 6.0, base[1] + off_y, base[2]), clearance=0.80)
            res = self.daemon._spawn_hostile_creature(
                ('k_sta_assault4', 'g_assaultdroid02', 'g_assaultdroid01'),
                pos,
                tier='champion',
            )
            if res:
                did, dtpl, _ = res
                self.daemon._tune_npc_combat_ai(did, dtpl, tier='champion', hp_override=2600)
                self.stage1_guards.append(int(did))
        self.daemon._say('[STAR FORGE RAID 1/3] Lv 20 Assault Droids guard the Foundry — trigger the Overload Conduit or destroy all 3!')

    def _overload_foundry(self, actor_name: str):
        if self.stage != 1:
            return
        for did in list(self.stage1_guards):
            try:
                self.daemon._sandbox_op('vfx', 4004, int(did))
            except Exception:
                pass
            self.daemon._apply_npc_damage(did, 1400)
        self._remove_prop(self.mine_console_id)
        self.mine_console_id = None
        self.daemon._say(f'[STAR FORGE] {actor_name} overloaded the Foundry Conduit (1400 plasma arc across all Lv 20 Droids)!')

    def _start_stage2(self):
        base = self._base()
        self.stage = 2
        self.stage2_droids = []
        self.stage2_overseer_id = None
        self.turret_console_id = self._spawn_term(
            58, 'mmo_sf_suppressor', 'fp_sf_suppressor',
            (base[0] + 3.0, base[1] - 2.0, base[2]),
            'Rakatan Force Suppressor',
        )
        for idx in range(2):
            off_y = -1.8 if idx == 0 else 1.8
            pos = self.daemon._safe_point((base[0] + 6.5, base[1] + off_y, base[2]), clearance=0.85)
            res = self.daemon._spawn_hostile_creature(
                ('n_sithappren001', 'g_darkjedi02', 'g_darkjedi005'),
                pos,
                tier='champion',
            )
            if res:
                mid, mtpl, _ = res
                self.daemon._tune_npc_combat_ai(mid, mtpl, tier='champion', hp_override=4200)
                self.stage2_droids.append(int(mid))
        self.daemon._say('[STAR FORGE RAID 2/3] Lv 20 Dark Jedi Masters bar the Viewing Deck — activate the Force Suppressor & defeat them!')

    def _trigger_suppressor(self, actor_name: str):
        if self.stage != 2:
            return
        for mid in list(self.stage2_droids):
            try:
                self.daemon._sandbox_op('vfx', 1011, int(mid))
            except Exception:
                pass
            self.daemon._apply_npc_damage(mid, 1500)
        self._remove_prop(self.turret_console_id)
        self.turret_console_id = None
        self.daemon._say(f'[STAR FORGE] {actor_name} fired the Rakatan Force Suppressor (-1500 HP & Ward disruption on Dark Masters)!')

    def _start_stage3(self):
        base = self._base()
        self.stage = 3
        self.stasis_tanks = []
        self.next_drain_at = 0.0
        pcount = max(1, len(self.daemon._active_guest_names))
        target_hp = 12000 + 4000 * min(4, max(0, pcount - 1))
        boss_pos = self.daemon._safe_point((base[0] + 7.2, base[1] + 0.0, base[2]), clearance=0.95)
        res = self.daemon._spawn_hostile_creature(
            ('sta_45darthmalak', 'lev40_darthmalak', 'g_darkjedi005'),
            boss_pos,
            boss_buff=True,
            tier='raid_boss',
            player_count=pcount,
        )
        for idx in range(2):
            off_y = -3.4 if idx == 0 else 3.4
            tid = self._spawn_term(
                91, 'mmo_sf_stasis', 'fp_sf_stasis',
                (base[0] + 5.6, base[1] + off_y, base[2]),
                f'Captive Jedi Stasis Tank {idx + 1}',
            )
            if tid:
                self.stasis_tanks.append(int(tid))
        if res:
            cid, tpl, _ = res
            self.boss_id = int(cid)
            tuned = self.daemon._tune_npc_combat_ai(
                self.boss_id, tpl, tier='raid_boss', hp_override=target_hp, player_count=pcount,
            )
            maxhp = max(target_hp, int(tuned or target_hp))
            try:
                self.daemon._sandbox_op('vfx', 1011, self.boss_id)
            except Exception:
                pass
            self.daemon.boss = dict(
                name='Darth Malak (Lv 20)',
                tpl=tpl,
                add_tpl='k_sta_assault4',
                xp=3500,
                credits=2500,
                anchor=boss_pos,
                id=self.boss_id,
                phase=3,
                total_phases=4,
                maxhp=maxhp,
                base_maxhp=maxhp,
                scaled_players=pcount,
                dead_until=1e12,
                ward_active=True,
                ward_triggered=True,
                ward_hp_floor=maxhp,
                ward_last_hp=maxhp,
                ward_guards=set(),
                ward_vulnerable_until=0.0,
                flashpoint_managed=True,
            )
            self.daemon._send_npc_bark(
                self.boss_id,
                tpl,
                tier='raid_boss',
                custom_text='The Star Forge feeds my power — destroy me if you can!',
                sound_entry=25,
                style=2,
                duration=4.5,
            )
            self.daemon._say(
                f'[STAR FORGE ENDGAME] Darth Malak ({maxhp} HP, Lv 20) rises with {len(self.stasis_tanks)} Captive Jedi Stasis Tanks — sever the Tanks & shatter his Ward!'
            )

    def _sever_stasis_tank(self, actor_name: str, client_entry, target_id: int, *, dark_drain: bool = False):
        if self.stage != 3 or not self.stasis_tanks:
            return False
        tid = int(target_id) if int(target_id) in self.stasis_tanks else self.stasis_tanks[0]
        if tid in self.stasis_tanks:
            self.stasis_tanks.remove(tid)
        self._remove_prop(tid)
        if client_entry is not None:
            self.daemon._grant_xp_and_credits(client_entry, 500, 0)
            if dark_drain:
                prec = self.daemon._ensure_player(actor_name, mark_dirty=True)
                prec['alignment'] = max(0, int(prec.get('alignment', 50)) - 10)
            else:
                prec = self.daemon._ensure_player(actor_name, mark_dirty=True)
                prec['alignment'] = min(100, int(prec.get('alignment', 50)) + 5)
        if self.boss_id:
            try:
                self.daemon._sandbox_op('vfx', 4004, int(self.boss_id))
            except Exception:
                pass
            if self.daemon.boss and self.daemon.boss.get('ward_active'):
                self.daemon.boss['ward_active'] = False
                self.daemon.boss['ward_vulnerable_until'] = time.monotonic() + 10.0
                self.daemon.wards_shattered += 1
            self.daemon._apply_npc_damage(self.boss_id, 2500)
            self.daemon._send_npc_bark(
                self.boss_id,
                (self.daemon.boss or {}).get('tpl') or 'sta_45darthmalak',
                tier='raid_boss',
                custom_text='My captive Force reservoirs — severed!',
                sound_entry=25,
                style=2,
                duration=4.0,
            )
        verb = 'drained Dark power from' if dark_drain else 'freed a Captive Jedi from'
        self.daemon._say(
            f'[STASIS CONDUIT SEVERED!] {actor_name} {verb} Stasis Tank #{tid}: -2500 backlash dmg to Malak & Force Ward SHATTERED ({len(self.stasis_tanks)} tanks left)!'
        )
        return True

    def _finish_flashpoint(self, clients):
        for tid in list(self.stasis_tanks):
            self._remove_prop(tid)
        self.stasis_tanks.clear()
        self._finish_operation(
            clients,
            xp=3500,
            credits=2500,
            loot_items=('g_a_mstrrobe07', 'g_w_sbrcrstl19', 'g_w_rptnblstr03'),
            announcement='[STAR FORGE DESTROYED!] Darth Malak defeated (+3500 XP, +2500 cr, Star Forge Master Robe, Heart of the Guardian & Baragwin Repeater vaulted)!',
            is_raid=True,
        )

    def handle_interact(self, client_entry, cid: int, pname: str, role: str, target_id: int) -> bool:
        if role == 'fp_sf_foundry' and self.stage == 1:
            spec = {
                'button': 'Foundry Conduit',
                'title': 'STAR FORGE FOUNDRY',
                'text': 'Ancient Rakatan plasma surges beneath Lv 20 Assault Droids.\n\nOverload the Foundry Conduit?',
                'rows': [
                    '1. Overload Foundry Conduit (1400 AoE Dmg)',
                    '2. Cancel',
                ],
                'back': 'Close',
            }
            self.daemon.send_remote_menu(
                cid,
                spec,
                [
                    lambda: self._overload_foundry(pname),
                    lambda: None,
                ],
            )
            return True
        if role == 'fp_sf_suppressor' and self.stage == 2:
            spec = {
                'button': 'Force Suppressor',
                'title': 'RAKATAN FORCE SUPPRESSOR',
                'text': 'Star Forge Dark Masters draw strength from the Viewing Deck spire.\n\nTrigger suppression field?',
                'rows': [
                    '1. Fire Force Suppressor (-1500 HP Dark Masters)',
                    '2. Cancel',
                ],
                'back': 'Close',
            }
            self.daemon.send_remote_menu(
                cid,
                spec,
                [
                    lambda: self._trigger_suppressor(pname),
                    lambda: None,
                ],
            )
            return True
        if role == 'fp_sf_stasis' and self.stage == 3 and self.stasis_tanks:
            spec = {
                'button': 'Stasis Conduit',
                'title': 'CAPTIVE JEDI STASIS TANK',
                'text': 'Darth Malak feeds his Force Ward and vitality from captive Jedi inside this tank.\n\nAct before he drains it:',
                'rows': [
                    '1. Sever Stasis Conduit (-2500 Malak + Break Ward)',
                    '2. Drain Stasis Force (Dark Side, -2500 Malak)',
                ],
                'back': 'Close',
            }
            self.daemon.send_remote_menu(
                cid,
                spec,
                [
                    lambda: self._sever_stasis_tank(pname, client_entry, target_id, dark_drain=False),
                    lambda: self._sever_stasis_tank(pname, client_entry, target_id, dark_drain=True),
                ],
            )
            return True
        return False

    def tick(self, by_id: dict, clients: list, now: float):
        if self.stage == 1:
            alive = [
                did for did in self.stage1_guards
                if did in by_id and not (by_id[did] or {}).get('dead')
            ]
            if self.stage1_guards and not alive:
                self._remove_prop(self.mine_console_id)
                self.mine_console_id = None
                self._reward_all_shard_players(1000, 750)
                self._start_stage2()
        elif self.stage == 2:
            alive = [
                mid for mid in self.stage2_droids
                if mid in by_id and not (by_id[mid] or {}).get('dead')
            ]
            if self.stage2_droids and not alive:
                self._remove_prop(self.turret_console_id)
                self.turret_console_id = None
                self._reward_all_shard_players(1500, 1000)
                self._start_stage3()
        elif self.stage == 3:
            bid = self.boss_id or (self.daemon.boss or {}).get('id')
            bobj = by_id.get(bid) if bid else None
            if bid is not None and bobj is not None and not bobj.get('dead') and self.daemon.boss:
                hp = int(bobj.get('hp') or 0)
                mhp = max(self.daemon.boss['maxhp'], int(bobj.get('maxhp') or 1))
                if self.stasis_tanks and hp <= int(mhp * 0.55) and now >= self.next_drain_at:
                    tid = self.stasis_tanks.pop(0)
                    self._remove_prop(tid)
                    healed_hp = min(mhp, hp + 3500)
                    self.next_drain_at = now + 20.0
                    try:
                        self.daemon._sandbox_op('sethp', int(bid), int(healed_hp))
                    except Exception:
                        pass
                    bobj['hp'] = healed_hp
                    self.daemon.boss['ward_active'] = True
                    self.daemon.boss['ward_hp_floor'] = healed_hp
                    self.daemon.boss['ward_last_hp'] = healed_hp
                    self.daemon._send_npc_bark(
                        int(bid),
                        (self.daemon.boss or {}).get('tpl') or 'sta_45darthmalak',
                        tier='raid_boss',
                        custom_text='The Star Forge feeds my power — you cannot win!',
                        sound_entry=25,
                        style=2,
                        duration=4.5,
                    )
                    self.daemon._say(
                        f'[STAR FORGE DRAIN!] Darth Malak drained Stasis Tank #{tid} (+3500 HP -> {healed_hp}) and re-raised his Force Ward!'
                    )
                    return
            super().tick(by_id, clients, now)


def create_encounter_manager(daemon):
    zid = str(getattr(getattr(daemon, 'zone', None), 'zone_id', '') or '').strip().lower()
    if zid == 'raid_leviathan':
        return LeviathanRaidEncounterManager(daemon)
    if zid == 'raid_star_forge':
        return StarForgeRaidEncounterManager(daemon)
    return FlashpointEncounterManager(daemon)
