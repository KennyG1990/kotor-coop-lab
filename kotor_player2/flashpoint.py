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


class RaidTelegraphEngine:
    """Schedules 3D ground telegraphs via `coopsandbox telegraph` and resolves via `aoe_resolve`."""

    def __init__(self, daemon):
        self.daemon = daemon
        self.active: dict[str, dict] = {}
        self._seq = 0

    def next_id(self, prefix: str = 'tg') -> str:
        self._seq += 1
        return f'{prefix}_{self._seq}'

    def spawn(
        self,
        tid: str,
        shape: str,
        pos,
        radius: float,
        *,
        facing_deg: float = 0.0,
        arc_deg: float = 360.0,
        dur_ms: int = 3200,
        color_kind: str = 'hazard',
        inner_radius: float = 0.0,
        effect_kind: str = 'damage',
        amount: int = 0,
        min_soak: int = 1,
        strict_multiplayer: bool = False,
        on_soak_pass=None,
        on_soak_fail=None,
        label: str = '',
        now: float | None = None,
    ):
        px, py, pz = float(pos[0]), float(pos[1]), float(pos[2])
        cur = float(now if now is not None else time.monotonic())
        self.active[tid] = dict(
            id=tid,
            shape=str(shape).lower(),
            x=px,
            y=py,
            z=pz,
            radius=float(radius),
            inner_radius=float(inner_radius),
            facing_deg=float(facing_deg),
            arc_deg=float(arc_deg),
            color_kind=str(color_kind).lower(),
            effect_kind=str(effect_kind).lower(),
            amount=int(amount),
            min_soak=max(1, int(min_soak)),
            strict_multiplayer=bool(strict_multiplayer),
            on_soak_pass=on_soak_pass,
            on_soak_fail=on_soak_fail,
            label=str(label or shape),
            resolve_at=cur + max(250, int(dur_ms)) / 1000.0,
        )
        try:
            self.daemon._sandbox_op(
                'telegraph',
                tid,
                str(shape).lower(),
                f'{px:.2f}',
                f'{py:.2f}',
                f'{pz:.2f}',
                f'{float(radius):.2f}',
                f'{float(facing_deg):.1f}',
                f'{float(arc_deg):.1f}',
                int(dur_ms),
                str(color_kind).lower(),
                f'{float(inner_radius):.2f}',
            )
        except Exception:
            pass
        return tid

    def clear(self, tid: str = 'all'):
        if tid == 'all':
            self.active.clear()
        else:
            self.active.pop(tid, None)
        try:
            self.daemon._sandbox_op('telegraph_clear', str(tid))
        except Exception:
            pass

    def clear_all(self):
        self.clear('all')

    def tick(self, now: float, clients=None):
        due = [rec for rec in self.active.values() if float(now) >= float(rec['resolve_at'])]
        for rec in due:
            tid = rec['id']
            self.active.pop(tid, None)
            try:
                self.daemon._sandbox_op('telegraph_clear', tid)
            except Exception:
                pass
            if rec['shape'] == 'soak':
                try:
                    probe = self.daemon._sandbox_op(
                        'aoe_resolve',
                        'soak',
                        f"{rec['x']:.2f}",
                        f"{rec['y']:.2f}",
                        f"{rec['z']:.2f}",
                        f"{rec['radius']:.2f}",
                        f"{rec['facing_deg']:.1f}",
                        f"{rec['arc_deg']:.1f}",
                        0,
                        'heal',
                        f"{rec['inner_radius']:.2f}",
                    )
                except Exception:
                    probe = {}
                inside = list((probe or {}).get('inside') or ())
                inside_count = int((probe or {}).get('inside_count') or len(inside))
                n_clients = max(1, len(clients or ()))
                req = int(rec['min_soak']) if rec['strict_multiplayer'] else min(int(rec['min_soak']), n_clients)
                if inside_count >= req:
                    if rec['amount'] > 0:
                        try:
                            self.daemon._sandbox_op(
                                'aoe_resolve',
                                'circle',
                                f"{rec['x']:.2f}",
                                f"{rec['y']:.2f}",
                                f"{rec['z']:.2f}",
                                f"{rec['radius']:.2f}",
                                '0.0',
                                '360.0',
                                int(rec['amount']),
                                'heal',
                                '0.0',
                            )
                        except Exception:
                            pass
                    cb = rec.get('on_soak_pass')
                    if callable(cb):
                        cb(inside, inside_count)
                else:
                    cb_fail = rec.get('on_soak_fail')
                    if callable(cb_fail):
                        cb_fail(inside_count, req)
                continue

            try:
                res = self.daemon._sandbox_op(
                    'aoe_resolve',
                    rec['shape'],
                    f"{rec['x']:.2f}",
                    f"{rec['y']:.2f}",
                    f"{rec['z']:.2f}",
                    f"{rec['radius']:.2f}",
                    f"{rec['facing_deg']:.1f}",
                    f"{rec['arc_deg']:.1f}",
                    int(rec['amount']),
                    rec['effect_kind'],
                    f"{rec['inner_radius']:.2f}",
                )
            except Exception:
                res = {}
            hits = list((res or {}).get('hit') or ())
            if hits and rec['amount'] > 0 and rec['effect_kind'] in ('damage', 'stun'):
                self.daemon._say(
                    f"[TELEGRAPH] {rec['label']} struck {', '.join(str(x) for x in hits)} for {rec['amount']} dmg!"
                )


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
        self.telegraphs = RaidTelegraphEngine(daemon)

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
        self.telegraphs.clear_all()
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

    def _is_lv50_mode(self) -> bool:
        return str(getattr(getattr(self.daemon, 'config', None), 'galaxy_mode', 'k1') or 'k1').lower() in ('combined', 'k2')

    def _player_positions(self, clients: list, by_id: dict) -> list[tuple[str, tuple[float, float, float]]]:
        pts = []
        for c in (clients or ()):
            g = c.get('guest') or {}
            gid = int(g.get('id') or c.get('id') or 0)
            gname = str(g.get('name') or c.get('name') or 'Hero')
            obj = by_id.get(gid) or {}
            if obj.get('dead'):
                continue
            pos = obj.get('position') or g.get('position')
            if isinstance(pos, (list, tuple)) and len(pos) >= 3:
                pts.append((gname, (float(pos[0]), float(pos[1]), float(pos[2]))))
        return pts

    @staticmethod
    def _aim_deg(src_pos, dst_pos) -> float:
        return math.degrees(math.atan2(float(dst_pos[1]) - float(src_pos[1]), float(dst_pos[0]) - float(src_pos[0])))

    def _soak_shatter_callback(self, boss_label: str):
        def _on_pass(inside, _cnt):
            if self.daemon.boss:
                self.daemon.boss['ward_active'] = False
                self.daemon.boss['ward_vulnerable_until'] = time.monotonic() + 12.0
                self.daemon.wards_shattered += 1
            self.daemon._say(
                f"[SOAK COMPLETE!] {', '.join(inside)} stood together — {boss_label}'s Force Ward is SHATTERED for 12s (+healing surge)!"
            )
        return _on_pass

    def _soak_punish_callback(self, boss_label: str, bx: float, by: float, bz: float, dmg: int, boss_heal: int):
        def _on_fail(inside_cnt, req_cnt):
            try:
                self.daemon._sandbox_op(
                    'aoe_resolve', 'circle',
                    f'{bx:.2f}', f'{by:.2f}', f'{bz:.2f}', '40.0', '0.0', '360.0',
                    int(dmg), 'damage', '0.0',
                )
            except Exception:
                pass
            if self.boss_id and boss_heal > 0:
                try:
                    self.daemon._sandbox_op('tune_npc', int(self.boss_id), f'+{int(boss_heal)}', '-', '-', '-', '-')
                except Exception:
                    pass
            self.daemon._say(
                f"[SOAK FAILED ({inside_cnt}/{req_cnt})!] {boss_label} unleashed a Raid Shatter Nova ({dmg} dmg)!"
            )
        return _on_fail

    def tick(self, by_id: dict, clients: list, now: float):
        self.telegraphs.tick(now, clients)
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
        self.telegraphs.tick(now, clients)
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
    """Endgame Raid (`raid_star_forge` -> `sta_m45ad`): Lv 20 in pure K1, Lv 50 multi-phase + telegraphs + Phantom Revan in Combined."""

    STAGE_TITLES = {
        1: 'Star Forge 1/3: Foundry Breach',
        2: 'Star Forge 2/3: Dark Masters',
        3: 'Star Forge 3/3: Darth Malak',
        4: 'Star Forge Destroyed!',
    }
    STAGE_DETAILS = {
        1: 'Overload Foundry or defeat Assault Droids',
        2: 'Use Force Suppressor & slay Dark Masters',
        3: 'Dodge Red Telegraphs, Soak & Sever Tanks!',
        4: 'Endgame loot vaulted - use Shuttle',
    }

    def __init__(self, daemon):
        super().__init__(daemon)
        self.stasis_tanks: list[int] = []
        self.next_drain_at: float = 0.0
        self.next_mech_at: float = 0.0
        self.mech_seq: int = 0
        self.phase2_spawned: bool = False
        self.phase3_shatterpoint: bool = False
        self.revan_add_id: int | None = None

    def current_objective(self) -> tuple[str, str]:
        lv50 = self._is_lv50_mode()
        title = self.STAGE_TITLES.get(self.stage, 'Star Forge Raid')
        if self.stage == 3:
            title = 'Star Forge 3/3: Darth Malak (Lv50)' if lv50 else 'Star Forge 3/3: Darth Malak (Lv20)'
        detail = self.STAGE_DETAILS.get(self.stage, '')
        return title, detail

    def _start_stage1(self):
        base = self._base()
        lv50 = self._is_lv50_mode()
        t_lvl = 50 if lv50 else None
        droid_hp = 6200 if lv50 else 2600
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
                target_level=t_lvl,
            )
            if res:
                did, dtpl, _ = res
                self.daemon._tune_npc_combat_ai(did, dtpl, tier='champion', hp_override=droid_hp, target_level=t_lvl)
                self.stage1_guards.append(int(did))
        lvl_lbl = 'Lv 50' if lv50 else 'Lv 20'
        self.daemon._say(f'[STAR FORGE RAID 1/3] {lvl_lbl} Assault Droids guard the Foundry — trigger the Overload Conduit or destroy all 3!')

    def _overload_foundry(self, actor_name: str):
        if self.stage != 1:
            return
        dmg = 2800 if self._is_lv50_mode() else 1400
        for did in list(self.stage1_guards):
            try:
                self.daemon._sandbox_op('vfx', 4004, int(did))
            except Exception:
                pass
            self.daemon._apply_npc_damage(did, dmg)
        self._remove_prop(self.mine_console_id)
        self.mine_console_id = None
        self.daemon._say(f'[STAR FORGE] {actor_name} overloaded the Foundry Conduit ({dmg} plasma arc across all Assault Droids)!')

    def _start_stage2(self):
        base = self._base()
        lv50 = self._is_lv50_mode()
        t_lvl = 50 if lv50 else None
        master_hp = 9800 if lv50 else 4200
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
                target_level=t_lvl,
            )
            if res:
                mid, mtpl, _ = res
                self.daemon._tune_npc_combat_ai(mid, mtpl, tier='champion', hp_override=master_hp, target_level=t_lvl)
                self.stage2_droids.append(int(mid))
        lvl_lbl = 'Lv 50' if lv50 else 'Lv 20'
        self.daemon._say(f'[STAR FORGE RAID 2/3] {lvl_lbl} Dark Jedi Masters bar the Viewing Deck — activate the Force Suppressor & defeat them!')

    def _trigger_suppressor(self, actor_name: str):
        if self.stage != 2:
            return
        dmg = 3200 if self._is_lv50_mode() else 1500
        for mid in list(self.stage2_droids):
            try:
                self.daemon._sandbox_op('vfx', 1011, int(mid))
            except Exception:
                pass
            self.daemon._apply_npc_damage(mid, dmg)
        self._remove_prop(self.turret_console_id)
        self.turret_console_id = None
        self.daemon._say(f'[STAR FORGE] {actor_name} fired the Rakatan Force Suppressor (-{dmg} HP & Ward disruption on Dark Masters)!')

    def _start_stage3(self):
        base = self._base()
        lv50 = self._is_lv50_mode()
        t_lvl = 50 if lv50 else None
        self.stage = 3
        self.stasis_tanks = []
        self.next_drain_at = 0.0
        self.next_mech_at = time.monotonic() + 5.0
        self.mech_seq = 0
        self.phase2_spawned = False
        self.phase3_shatterpoint = False
        self.revan_add_id = None
        raw_p = max(1, len(self.daemon._active_guest_names))
        pcount = max(4, raw_p) if lv50 else raw_p
        target_hp = (24000 + 6000 * min(4, max(0, pcount - 2))) if lv50 else (12000 + 4000 * min(4, max(0, pcount - 1)))
        boss_pos = self.daemon._safe_point((base[0] + 7.2, base[1] + 0.0, base[2]), clearance=0.95)
        res = self.daemon._spawn_hostile_creature(
            ('sta_45darthmalak', 'lev40_darthmalak', 'g_darkjedi005'),
            boss_pos,
            boss_buff=True,
            tier='raid_boss',
            player_count=pcount,
            target_level=t_lvl,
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
                self.boss_id, tpl, tier='raid_boss', hp_override=target_hp, player_count=pcount, target_level=t_lvl,
            )
            maxhp = max(target_hp, int(tuned or target_hp))
            try:
                self.daemon._sandbox_op('vfx', 1011, self.boss_id)
            except Exception:
                pass
            lvl_lbl = 'Lv 50' if lv50 else 'Lv 20'
            self.daemon.boss = dict(
                name=f'Darth Malak ({lvl_lbl})',
                tpl=tpl,
                add_tpl='k_sta_assault4',
                xp=6500 if lv50 else 3500,
                credits=5000 if lv50 else 2500,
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
                f'[STAR FORGE ENDGAME] Darth Malak ({maxhp} HP, {lvl_lbl}) rises! Watch red AoE telegraphs, stack on Cyan Soaks, & sever Stasis Tanks!'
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

    def _run_malak_telegraphs(self, bpos, ppts, now: float):
        if now < self.next_mech_at or not ppts:
            return
        self.next_mech_at = now + 8.5
        lv50 = self._is_lv50_mode()
        dmg_nova = 420 if lv50 else 180
        dmg_cleave = 520 if lv50 else 210
        target_name, target_pos = ppts[self.mech_seq % len(ppts)]
        step = self.mech_seq % 3
        self.mech_seq += 1
        if step == 0:
            self.telegraphs.spawn(
                self.telegraphs.next_id('sf_nova'),
                'circle',
                target_pos,
                4.2,
                dur_ms=3200,
                color_kind='hazard',
                effect_kind='damage',
                amount=dmg_nova,
                label="Malak's Dark Nova",
                now=now,
            )
            self.daemon._say(f"[MECHANIC] Darth Malak targets {target_name} with DARK NOVA — step out of the red circle!")
        elif step == 1:
            ang = self._aim_deg(bpos, target_pos)
            self.telegraphs.spawn(
                self.telegraphs.next_id('sf_cleave'),
                'cone',
                bpos,
                8.0,
                facing_deg=ang,
                arc_deg=95.0,
                dur_ms=3000,
                color_kind='hazard',
                effect_kind='damage',
                amount=dmg_cleave,
                label='Sith Saber Cleave',
                now=now,
            )
            self.daemon._say("[MECHANIC] Darth Malak winds up SITH SABER CLEAVE — clear the front cone!")
        else:
            soak_pos = self.daemon._safe_point((bpos[0] - 2.6, bpos[1] + 2.2, bpos[2]), clearance=0.6)
            self.telegraphs.spawn(
                self.telegraphs.next_id('sf_surge'),
                'ring',
                bpos,
                14.0,
                inner_radius=4.5,
                dur_ms=3600,
                color_kind='hazard',
                effect_kind='damage',
                amount=dmg_nova,
                label='Star Forge Outer Surge',
                now=now,
            )
            self.telegraphs.spawn(
                self.telegraphs.next_id('sf_soak'),
                'soak',
                soak_pos,
                2.8,
                dur_ms=3600,
                color_kind='soak',
                effect_kind='heal',
                amount=250 if lv50 else 120,
                min_soak=2 if lv50 else 1,
                strict_multiplayer=lv50,
                on_soak_pass=self._soak_shatter_callback('Darth Malak'),
                on_soak_fail=self._soak_punish_callback('Darth Malak', bpos[0], bpos[1], bpos[2], dmg_cleave, 0),
                label='Jedi Resonance Conduit',
                now=now,
            )
            need = '2+ heroes' if lv50 else 'an ally'
            self.daemon._say(f"[MECHANIC] STAR FORGE SURGE! Stack inside the Cyan Soak ({need}) & dodge the outer red ring!")

    def _finish_flashpoint(self, clients):
        for tid in list(self.stasis_tanks):
            self._remove_prop(tid)
        self.stasis_tanks.clear()
        lv50 = self._is_lv50_mode()
        xp = 6500 if lv50 else 3500
        cred = 5000 if lv50 else 2500
        lvl_lbl = 'Lv 50 Endgame' if lv50 else 'Lv 20'
        self._finish_operation(
            clients,
            xp=xp,
            credits=cred,
            loot_items=('g_a_mstrrobe07', 'g_w_sbrcrstl19', 'g_w_rptnblstr03'),
            announcement=f'[STAR FORGE DESTROYED!] Darth Malak ({lvl_lbl}) defeated (+{xp} XP, +{cred} cr, Star Forge Master Robe & Heart of the Guardian vaulted)!',
            is_raid=True,
        )

    def handle_interact(self, client_entry, cid: int, pname: str, role: str, target_id: int) -> bool:
        if role == 'fp_sf_foundry' and self.stage == 1:
            spec = {
                'button': 'Foundry Conduit',
                'title': 'STAR FORGE FOUNDRY',
                'text': 'Ancient Rakatan plasma surges beneath Assault Droids.\n\nOverload the Foundry Conduit?',
                'rows': [
                    '1. Overload Foundry Conduit (Plasma Arc)',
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
                    '1. Fire Force Suppressor (Wards + Dmg)',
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
            self.telegraphs.tick(now, clients)
            alive = [
                did for did in self.stage1_guards
                if did in by_id and not (by_id[did] or {}).get('dead')
            ]
            if self.stage1_guards and not alive:
                self._remove_prop(self.mine_console_id)
                self.mine_console_id = None
                self._reward_all_shard_players(1500 if self._is_lv50_mode() else 1000, 750)
                self._start_stage2()
        elif self.stage == 2:
            self.telegraphs.tick(now, clients)
            alive = [
                mid for mid in self.stage2_droids
                if mid in by_id and not (by_id[mid] or {}).get('dead')
            ]
            if self.stage2_droids and not alive:
                self._remove_prop(self.turret_console_id)
                self.turret_console_id = None
                self._reward_all_shard_players(2200 if self._is_lv50_mode() else 1500, 1000)
                self._start_stage3()
        elif self.stage == 3:
            bid = self.boss_id or (self.daemon.boss or {}).get('id')
            bobj = by_id.get(bid) if bid else None
            if bid is not None and bobj is not None and not bobj.get('dead') and self.daemon.boss:
                hp = int(bobj.get('hp') or 0)
                mhp = max(self.daemon.boss['maxhp'], int(bobj.get('maxhp') or 1))
                bpos = bobj.get('position') or self.daemon.boss.get('anchor') or self._base()
                ppts = self._player_positions(clients, by_id)
                if self._is_lv50_mode() and not self.phase2_spawned and hp <= int(mhp * 0.66):
                    self.phase2_spawned = True
                    rpos = self.daemon._safe_point((float(bpos[0]) - 2.4, float(bpos[1]) + 2.4, float(bpos[2])), clearance=0.85)
                    rres = self.daemon._spawn_hostile_creature(
                        ('revan_fake', 'g_darkpc', 'g_darkjedi005'), rpos, tier='champion', target_level=50,
                    )
                    if rres:
                        self.revan_add_id = int(rres[0])
                        self.daemon._tune_npc_combat_ai(self.revan_add_id, rres[1], tier='champion', hp_override=9500, target_level=50)
                    self.daemon._say("[PHASE 2!] Malak tore open a Dark Vision: PHANTOM OF DARTH REVAN (Lv 50) joins the Star Forge!")
                if self._is_lv50_mode() and not self.phase3_shatterpoint and hp <= int(mhp * 0.33):
                    self.phase3_shatterpoint = True
                    self.daemon._say("[PHASE 3 — SHATTERPOINT!] Malak fractures the tank's armor! Off-tank taunt & burn remaining HP!")
                self._run_malak_telegraphs(bpos, ppts, now)
                if self.stasis_tanks and hp <= int(mhp * 0.55) and now >= self.next_drain_at:
                    tid = self.stasis_tanks.pop(0)
                    self._remove_prop(tid)
                    healed_hp = min(mhp, hp + (5500 if self._is_lv50_mode() else 3500))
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
                        f'[STAR FORGE DRAIN!] Darth Malak drained Stasis Tank #{tid} (HP -> {healed_hp}) and re-raised his Force Ward!'
                    )
            super().tick(by_id, clients, now)


class RavagerRaidEncounterManager(FlashpointEncounterManager):
    """KotOR II Lv 50 Endgame Raid (`raid_ravager` -> `852nih`): Bridge of the Ravager & Darth Nihilus."""

    STAGE_TITLES = {
        1: 'Ravager 1/3: Proton Breach',
        2: 'Ravager 2/3: Tractor Stabilizer',
        3: 'Ravager 3/3: Darth Nihilus (Lv50)',
        4: 'The Ravager Shattered!',
    }
    STAGE_DETAILS = {
        1: 'Arm Proton Core or slay Sith Boarding Party',
        2: 'Stabilize Deck & defeat Dark Masters',
        3: 'Stack 2P Void Breach Soaks & slay Nihilus!',
        4: 'Endgame loot vaulted - use Shuttle',
    }

    def __init__(self, daemon):
        super().__init__(daemon)
        self.next_mech_at: float = 0.0
        self.mech_seq: int = 0
        self.phase2_hunger: bool = False

    def _start_stage1(self):
        base = self._base()
        self.stage = 1
        self.stage1_guards = []
        self.mine_console_id = self._spawn_term(
            23, 'mmo_rav_core', 'fp_rav_core',
            (base[0] + 2.8, base[1] + 1.8, base[2]),
            'Mandalorian Proton Core',
        )
        for idx in range(4):
            off_y = (-2.6, -0.9, 0.9, 2.6)[idx]
            pos = self.daemon._safe_point((base[0] + 6.2, base[1] + off_y, base[2]), clearance=0.80)
            res = self.daemon._spawn_hostile_creature(
                ('g_sithcomm002', 'g_sithtroop003', 'g_sithtroop004', 'n_sithsoldier01'),
                pos,
                tier='champion',
                target_level=50,
            )
            if res:
                did, dtpl, _ = res
                self.daemon._tune_npc_combat_ai(did, dtpl, tier='champion', hp_override=6400, target_level=50)
                self.stage1_guards.append(int(did))
        self.daemon._say('[RAVAGER RAID 1/3] Lv 50 Sith Commandos swarm the hangar — prime the Proton Core or wipe them out!')

    def _arm_proton_core(self, actor_name: str):
        if self.stage != 1:
            return
        for did in list(self.stage1_guards):
            try:
                self.daemon._sandbox_op('vfx', 4004, int(did))
            except Exception:
                pass
            self.daemon._apply_npc_damage(did, 3400)
        self._remove_prop(self.mine_console_id)
        self.mine_console_id = None
        self.daemon._say(f'[RAVAGER] {actor_name} armed the Mandalorian Proton Core (3400 thermal blast across Sith Raiders)!')

    def _start_stage2(self):
        base = self._base()
        self.stage = 2
        self.stage2_droids = []
        self.stage2_overseer_id = None
        self.turret_console_id = self._spawn_term(
            58, 'mmo_rav_beam', 'fp_rav_beam',
            (base[0] + 3.0, base[1] - 2.0, base[2]),
            'Bridge Mass-Shadow Stabilizer',
        )
        for idx in range(2):
            off_y = -2.0 if idx == 0 else 2.0
            pos = self.daemon._safe_point((base[0] + 6.6, base[1] + off_y, base[2]), clearance=0.85)
            res = self.daemon._spawn_hostile_creature(
                ('g_dark_jed01m001', 'g_dark_jed01f001', 'g_darkjedi005'),
                pos,
                tier='champion',
                target_level=50,
            )
            if res:
                mid, mtpl, _ = res
                self.daemon._tune_npc_combat_ai(mid, mtpl, tier='champion', hp_override=10500, target_level=50)
                self.stage2_droids.append(int(mid))
        self.daemon._say("[RAVAGER RAID 2/3] Lv 50 Sith Masters guard the Bridge — trigger the Mass-Shadow Stabilizer & slay them!")

    def _fire_stabilizer(self, actor_name: str):
        if self.stage != 2:
            return
        for mid in list(self.stage2_droids):
            try:
                self.daemon._sandbox_op('vfx', 1011, int(mid))
            except Exception:
                pass
            self.daemon._apply_npc_damage(mid, 3800)
        self._remove_prop(self.turret_console_id)
        self.turret_console_id = None
        self.daemon._say(f'[RAVAGER] {actor_name} slammed the Mass-Shadow Stabilizer (-3800 HP to Nihilus Guard)!')

    def _start_stage3(self):
        base = self._base()
        self.stage = 3
        self.next_mech_at = time.monotonic() + 4.5
        self.mech_seq = 0
        self.phase2_hunger = False
        pcount = max(4, len(self.daemon._active_guest_names))
        target_hp = 38000 + 6000 * min(4, max(0, pcount - 2))
        boss_pos = self.daemon._safe_point((base[0] + 7.4, base[1] + 0.0, base[2]), clearance=0.95)
        res = self.daemon._spawn_hostile_creature(
            ('n_darthnihilu001', 'g_darkjedi005', 'g_darkjedi01'),
            boss_pos,
            boss_buff=True,
            tier='raid_boss',
            player_count=pcount,
            target_level=50,
        )
        if res:
            cid, tpl, _ = res
            self.boss_id = int(cid)
            tuned = self.daemon._tune_npc_combat_ai(
                self.boss_id, tpl, tier='raid_boss', hp_override=target_hp, player_count=pcount, target_level=50,
            )
            maxhp = max(target_hp, int(tuned or target_hp))
            self.daemon.boss = dict(
                name='Darth Nihilus (Lv 50)',
                tpl=tpl,
                add_tpl='g_dark_jed01m001',
                xp=7500,
                credits=6000,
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
                self.boss_id, tpl, tier='raid_boss',
                custom_text='The Wound in the Force answers — hunger consumes you all!',
                sound_entry=11, style=2, duration=4.5,
            )
            self.daemon._say(
                f'[RAVAGER ENDGAME] Darth Nihilus ({maxhp} HP, Lv 50) manifests! Dodge Drain Life circles & share 2P Void Breach soaks!'
            )

    def _finish_flashpoint(self, clients):
        self._finish_operation(
            clients,
            xp=7500,
            credits=6000,
            loot_items=('a_robe_15', 'g_w_lghtsbr06', 'u_l_crys_18'),
            announcement='[RAVAGER DESTROYED!] Darth Nihilus consumed (+7500 XP, +6000 cr, Visas/Nihilus Endgame Robe & Void Crystal vaulted)!',
            is_raid=True,
        )

    def handle_interact(self, client_entry, cid: int, pname: str, role: str, target_id: int) -> bool:
        if role == 'fp_rav_core' and self.stage == 1:
            spec = {
                'button': 'Proton Core',
                'title': 'MANDALORIAN PROTON CORE',
                'text': 'Overcharge the Bridge Proton Core against Lv 50 Sith Raiders?',
                'rows': ['1. Detonate Proton Core (3400 AoE)', '2. Cancel'],
                'back': 'Close',
            }
            self.daemon.send_remote_menu(cid, spec, [lambda: self._arm_proton_core(pname), lambda: None])
            return True
        if role == 'fp_rav_beam' and self.stage == 2:
            spec = {
                'button': 'Mass-Shadow',
                'title': 'BRIDGE MASS-SHADOW',
                'text': 'Pulse bridge gravity plates to shatter Sith Guard wards?',
                'rows': ['1. Pulse Stabilizer (-3800 Dark Masters)', '2. Cancel'],
                'back': 'Close',
            }
            self.daemon.send_remote_menu(cid, spec, [lambda: self._fire_stabilizer(pname), lambda: None])
            return True
        return False

    def tick(self, by_id: dict, clients: list, now: float):
        if self.stage == 1:
            self.telegraphs.tick(now, clients)
            alive = [did for did in self.stage1_guards if did in by_id and not (by_id[did] or {}).get('dead')]
            if self.stage1_guards and not alive:
                self._remove_prop(self.mine_console_id)
                self.mine_console_id = None
                self._reward_all_shard_players(1800, 1000)
                self._start_stage2()
        elif self.stage == 2:
            self.telegraphs.tick(now, clients)
            alive = [mid for mid in self.stage2_droids if mid in by_id and not (by_id[mid] or {}).get('dead')]
            if self.stage2_droids and not alive:
                self._remove_prop(self.turret_console_id)
                self.turret_console_id = None
                self._reward_all_shard_players(2400, 1400)
                self._start_stage3()
        elif self.stage == 3:
            bid = self.boss_id or (self.daemon.boss or {}).get('id')
            bobj = by_id.get(bid) if bid else None
            if bid is not None and bobj is not None and not bobj.get('dead') and self.daemon.boss:
                hp = int(bobj.get('hp') or 0)
                mhp = max(self.daemon.boss['maxhp'], int(bobj.get('maxhp') or 1))
                bpos = bobj.get('position') or self.daemon.boss.get('anchor') or self._base()
                ppts = self._player_positions(clients, by_id)
                if not self.phase2_hunger and hp <= int(mhp * 0.50):
                    self.phase2_hunger = True
                    self.daemon._say('[PHASE 2 — FORCE HUNGER!] Nihilus devours ambient Force energy! Never soak alone!')
                if now >= self.next_mech_at and ppts:
                    self.next_mech_at = now + 8.0
                    tname, tpos = ppts[self.mech_seq % len(ppts)]
                    step = self.mech_seq % 3
                    self.mech_seq += 1
                    if step == 0:
                        self.telegraphs.spawn(
                            self.telegraphs.next_id('nih_drain'),
                            'circle', tpos, 4.5, dur_ms=3200, color_kind='hazard',
                            effect_kind='damage', amount=480, label='Drain Life Nova', now=now,
                        )
                        self.daemon._say(f'[MECHANIC] DRAIN LIFE NOVA on {tname} — run out of the red pool!')
                    elif step == 1:
                        soak_pos = self.daemon._safe_point((float(bpos[0]) - 2.4, float(bpos[1]), float(bpos[2])), clearance=0.6)
                        self.telegraphs.spawn(
                            self.telegraphs.next_id('nih_soak'),
                            'soak', soak_pos, 3.0, dur_ms=3800, color_kind='soak',
                            effect_kind='heal', amount=300, min_soak=2, strict_multiplayer=True,
                            on_soak_pass=self._soak_shatter_callback('Darth Nihilus'),
                            on_soak_fail=self._soak_punish_callback('Darth Nihilus', bpos[0], bpos[1], bpos[2], 560, 2200),
                            label='Void Breach Anchor', now=now,
                        )
                        self.daemon._say('[MECHANIC] VOID BREACH! 2+ players MUST soak the Cyan Anchor or Nihilus heals +2200!')
                    else:
                        self.telegraphs.spawn(
                            self.telegraphs.next_id('nih_ring'),
                            'ring', bpos, 15.0, inner_radius=4.0, dur_ms=3400, color_kind='hazard',
                            effect_kind='damage', amount=460, label='Ravager Force Repulse', now=now,
                        )
                        self.daemon._say('[MECHANIC] FORCE REPULSE RING — stand close inside the safe center (< 4m)!')
            super().tick(by_id, clients, now)


class TrayusCoreRaidEncounterManager(FlashpointEncounterManager):
    """Malachor V Trayus Core Lv 50 Endgame Raid (`raid_trayus` -> `907mal`): Sion & Darth Traya."""

    STAGE_TITLES = {
        1: 'Trayus 1/3: Sith Vanguard',
        2: 'Trayus 2/3: Darth Sion (Lv50)',
        3: 'Trayus 3/3: Darth Traya (Lv50)',
        4: 'Malachor V Purged!',
    }
    STAGE_DETAILS = {
        1: 'Clear Trayus Assassins & Marauders',
        2: 'Shatter Sion Will & dodge Pain Cones',
        3: 'Dodge Telekinetic Sabers & Soak Crush!',
        4: 'Endgame loot vaulted - use Shuttle',
    }

    def __init__(self, daemon):
        super().__init__(daemon)
        self.next_mech_at: float = 0.0
        self.mech_seq: int = 0
        self.saber_adds: list[int] = []

    def _start_stage1(self):
        base = self._base()
        self.stage = 1
        self.stage1_guards = []
        self.mine_console_id = self._spawn_term(
            23, 'mmo_tr_conduit', 'fp_tr_conduit',
            (base[0] + 2.8, base[1] + 1.8, base[2]),
            'Malachor Core Conduit',
        )
        for idx in range(3):
            off_y = (-2.2, 0.0, 2.2)[idx]
            pos = self.daemon._safe_point((base[0] + 6.2, base[1] + off_y, base[2]), clearance=0.80)
            res = self.daemon._spawn_hostile_creature(
                ('g_sithass002', 'g_sithass003', 'g_darkjedi005'),
                pos, tier='champion', target_level=50,
            )
            if res:
                did, dtpl, _ = res
                self.daemon._tune_npc_combat_ai(did, dtpl, tier='champion', hp_override=7200, target_level=50)
                self.stage1_guards.append(int(did))
        self.daemon._say('[TRAYUS CORE 1/3] Lv 50 Sith Assassins cloak the approach — surge the Core Conduit or eliminate them!')

    def _surge_conduit(self, actor_name: str):
        if self.stage != 1:
            return
        for did in list(self.stage1_guards):
            try:
                self.daemon._sandbox_op('vfx', 4004, int(did))
            except Exception:
                pass
            self.daemon._apply_npc_damage(did, 3500)
        self._remove_prop(self.mine_console_id)
        self.mine_console_id = None
        self.daemon._say(f'[TRAYUS CORE] {actor_name} overloaded the Core Conduit (-3500 shock across Sith Assassins)!')

    def _start_stage2(self):
        base = self._base()
        self.stage = 2
        self.next_mech_at = time.monotonic() + 4.5
        self.mech_seq = 0
        pos = self.daemon._safe_point((base[0] + 7.0, base[1] + 0.0, base[2]), clearance=0.95)
        res = self.daemon._spawn_hostile_creature(
            ('n_darthsion001', 'g_sithass003', 'g_darkjedi005'),
            pos, tier='raid_boss', player_count=max(4, len(self.daemon._active_guest_names)), target_level=50,
        )
        self.stage2_overseer_id = None
        if res:
            cid, tpl, _ = res
            self.stage2_overseer_id = int(cid)
            self.daemon._tune_npc_combat_ai(self.stage2_overseer_id, tpl, tier='raid_boss', hp_override=22000, player_count=4, target_level=50)
        self.daemon._say('[TRAYUS CORE 2/3] DARTH SION, Lord of Pain (Lv 50, 22000 HP) blocks the Core! Dodge Pain Slam cones!')

    def _start_stage3(self):
        base = self._base()
        self.stage = 3
        self.saber_adds = []
        self.next_mech_at = time.monotonic() + 4.0
        self.mech_seq = 0
        pcount = max(4, len(self.daemon._active_guest_names))
        target_hp = 42000 + 6000 * min(4, max(0, pcount - 2))
        boss_pos = self.daemon._safe_point((base[0] + 7.4, base[1] + 0.0, base[2]), clearance=0.95)
        res = self.daemon._spawn_hostile_creature(
            ('p_kreia_evil001', 'g_darkjedi005', 'g_darkjedi01'),
            boss_pos, boss_buff=True, tier='raid_boss', player_count=pcount, target_level=50,
        )
        for idx in range(3):
            ang = idx * (2.0 * math.pi / 3.0)
            spos = self.daemon._safe_point((boss_pos[0] + math.cos(ang) * 2.4, boss_pos[1] + math.sin(ang) * 2.4, boss_pos[2]), clearance=0.65)
            sres = self.daemon._spawn_hostile_creature(('c_lightsaber004', 'g_sithass002'), spos, tier='champion', target_level=50)
            if sres:
                sid, stpl, _ = sres
                self.daemon._tune_npc_combat_ai(sid, stpl, tier='champion', hp_override=5500, target_level=50)
                self.saber_adds.append(int(sid))
        if res:
            cid, tpl, _ = res
            self.boss_id = int(cid)
            tuned = self.daemon._tune_npc_combat_ai(
                self.boss_id, tpl, tier='raid_boss', hp_override=target_hp, player_count=pcount, target_level=50,
            )
            maxhp = max(target_hp, int(tuned or target_hp))
            self.daemon.boss = dict(
                name='Darth Traya (Lv 50)',
                tpl=tpl,
                add_tpl='c_lightsaber004',
                xp=9000,
                credits=7500,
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
            self.daemon._say(
                f'[TRAYUS CORE ENDGAME] Darth Traya ({maxhp} HP, Lv 50) & 3 Floating Sabers awaken! Dodge Telekinetic Barrages & share Malachor Echo soaks!'
            )

    def _finish_flashpoint(self, clients):
        self._finish_operation(
            clients,
            xp=9000,
            credits=7500,
            loot_items=('a_robe_16', 'g_w_drkjdisbr01', 'u_l_crys_19'),
            announcement='[TRAYUS CORE CLEARED!] Darth Sion & Darth Traya vanquished (+9000 XP, +7500 cr, Traya Robes & Betrayal Saber vaulted)!',
            is_raid=True,
        )

    def handle_interact(self, client_entry, cid: int, pname: str, role: str, target_id: int) -> bool:
        if role == 'fp_tr_conduit' and self.stage == 1:
            spec = {
                'button': 'Core Conduit',
                'title': 'MALACHOR CORE CONDUIT',
                'text': 'Discharge Malachor storm energy into Lv 50 Trayus Assassins?',
                'rows': ['1. Surge Core Conduit (-3500 AoE)', '2. Cancel'],
                'back': 'Close',
            }
            self.daemon.send_remote_menu(cid, spec, [lambda: self._surge_conduit(pname), lambda: None])
            return True
        return False

    def tick(self, by_id: dict, clients: list, now: float):
        if self.stage == 1:
            self.telegraphs.tick(now, clients)
            alive = [did for did in self.stage1_guards if did in by_id and not (by_id[did] or {}).get('dead')]
            if self.stage1_guards and not alive:
                self._remove_prop(self.mine_console_id)
                self.mine_console_id = None
                self._reward_all_shard_players(2000, 1200)
                self._start_stage2()
        elif self.stage == 2:
            self.telegraphs.tick(now, clients)
            ov = by_id.get(self.stage2_overseer_id) if self.stage2_overseer_id else None
            if self.stage2_overseer_id and (ov is None or ov.get('dead')):
                self._reward_all_shard_players(3500, 2000)
                self._start_stage3()
            elif ov is not None and now >= self.next_mech_at:
                ppts = self._player_positions(clients, by_id)
                if ppts:
                    self.next_mech_at = now + 7.5
                    spos = ov.get('position') or self._base()
                    _tn, tpos = ppts[self.mech_seq % len(ppts)]
                    self.mech_seq += 1
                    ang = self._aim_deg(spos, tpos)
                    self.telegraphs.spawn(
                        self.telegraphs.next_id('sion_slam'),
                        'cone', spos, 7.5, facing_deg=ang, arc_deg=110.0, dur_ms=2800,
                        color_kind='hazard', effect_kind='damage', amount=490, label="Sion's Pain Slam", now=now,
                    )
                    self.daemon._say('[MECHANIC] Darth Sion slams PAIN CLEAVE — get behind him!')
        elif self.stage == 3:
            bid = self.boss_id or (self.daemon.boss or {}).get('id')
            bobj = by_id.get(bid) if bid else None
            if bid is not None and bobj is not None and not bobj.get('dead') and self.daemon.boss:
                bpos = bobj.get('position') or self.daemon.boss.get('anchor') or self._base()
                ppts = self._player_positions(clients, by_id)
                if now >= self.next_mech_at and ppts:
                    self.next_mech_at = now + 7.5
                    tname, tpos = ppts[self.mech_seq % len(ppts)]
                    step = self.mech_seq % 2
                    self.mech_seq += 1
                    if step == 0:
                        self.telegraphs.spawn(
                            self.telegraphs.next_id('traya_sabers'),
                            'circle', tpos, 4.2, dur_ms=3000, color_kind='hazard',
                            effect_kind='damage', amount=520, label='Telekinetic Saber Storm', now=now,
                        )
                        self.daemon._say(f'[MECHANIC] TELEKINETIC SABER STORM beneath {tname} — move!')
                    else:
                        soak_pos = self.daemon._safe_point((float(bpos[0]) - 2.2, float(bpos[1]), float(bpos[2])), clearance=0.6)
                        self.telegraphs.spawn(
                            self.telegraphs.next_id('traya_soak'),
                            'soak', soak_pos, 3.0, dur_ms=3800, color_kind='soak',
                            effect_kind='heal', amount=350, min_soak=2, strict_multiplayer=True,
                            on_soak_pass=self._soak_shatter_callback('Darth Traya'),
                            on_soak_fail=self._soak_punish_callback('Darth Traya', bpos[0], bpos[1], bpos[2], 580, 0),
                            label='Malachor Echo Seal', now=now,
                        )
                        self.daemon._say('[MECHANIC] MALACHOR ECHO! 2+ players MUST soak the Cyan Seal to break Force Crush!')
            super().tick(by_id, clients, now)


class RevanApexRaidEncounterManager(FlashpointEncounterManager):
    """Apex Lv 50 Secret Raid (`raid_revan` -> `711kor`): Korriban Secret Tomb & Echo of Darth Revan."""

    STAGE_TITLES = {
        1: 'Secret Tomb 1/3: Tomb Shadows',
        2: 'Secret Tomb 2/3: Vision of Malak',
        3: 'Secret Tomb 3/3: Echo of Revan (Lv50)',
        4: 'Revan Crucible Conquered!',
    }
    STAGE_DETAILS = {
        1: 'Cleanse Sith Tomb Beasts',
        2: 'Defeat the Dark Vision of Malak',
        3: 'Balance Light/Dark & share 2P Dual Soak!',
        4: 'Apex Revan loot vaulted - use Shuttle',
    }

    def __init__(self, daemon):
        super().__init__(daemon)
        self.next_mech_at: float = 0.0
        self.mech_seq: int = 0
        self.pylon_ids: list[int] = []
        self.apex_phase2: bool = False

    def _start_stage1(self):
        base = self._base()
        self.stage = 1
        self.stage1_guards = []
        for idx in range(3):
            off_y = (-2.4, 0.0, 2.4)[idx]
            pos = self.daemon._safe_point((base[0] + 5.8, base[1] + off_y, base[2]), clearance=0.80)
            res = self.daemon._spawn_hostile_creature(
                ('hssiss', 'shyrack_wyrm', 'g_darkjedi01'),
                pos, tier='champion', target_level=50,
            )
            if res:
                did, dtpl, _ = res
                self.daemon._tune_npc_combat_ai(did, dtpl, tier='champion', hp_override=7500, target_level=50)
                self.stage1_guards.append(int(did))
        self.daemon._say('[SECRET TOMB 1/3] Lv 50 Hssiss Horrors stalk the Korriban Vision Cavern — clear the outer chamber!')

    def _start_stage2(self):
        base = self._base()
        self.stage = 2
        pos = self.daemon._safe_point((base[0] + 6.8, base[1], base[2]), clearance=0.95)
        res = self.daemon._spawn_hostile_creature(
            ('npc_v_malak', 'g_darkpc', 'g_darkjedi005'),
            pos, tier='raid_boss', player_count=max(4, len(self.daemon._active_guest_names)), target_level=50,
        )
        self.stage2_overseer_id = None
        if res:
            cid, tpl, _ = res
            self.stage2_overseer_id = int(cid)
            self.daemon._tune_npc_combat_ai(self.stage2_overseer_id, tpl, tier='raid_boss', hp_override=20000, player_count=4, target_level=50)
        self.daemon._say('[SECRET TOMB 2/3] A Phantom of Malak (Lv 50, 20000 HP) emerges from the cavern mist — defeat him!')

    def _start_stage3(self):
        base = self._base()
        self.stage = 3
        self.next_mech_at = time.monotonic() + 4.0
        self.mech_seq = 0
        self.apex_phase2 = False
        self.pylon_ids = []
        pcount = max(4, len(self.daemon._active_guest_names))
        target_hp = 48000 + 6000 * min(4, max(0, pcount - 2))
        boss_pos = self.daemon._safe_point((base[0] + 7.2, base[1] + 0.0, base[2]), clearance=0.95)
        for off_y, role, name in ((-3.2, 'fp_rev_light', 'Revan Light Resonance Pylon'), (3.2, 'fp_rev_dark', 'Revan Dark Crucible Pylon')):
            pid = self._spawn_term(91, f'mmo_{role}', role, (base[0] + 5.2, base[1] + off_y, base[2]), name)
            if pid:
                self.pylon_ids.append(int(pid))
        res = self.daemon._spawn_hostile_creature(
            ('revan_fake', 'g_darkpc_male', 'g_darkjedi005'),
            boss_pos, boss_buff=True, tier='raid_boss', player_count=pcount, target_level=50,
        )
        if res:
            cid, tpl, _ = res
            self.boss_id = int(cid)
            tuned = self.daemon._tune_npc_combat_ai(
                self.boss_id, tpl, tier='raid_boss', hp_override=target_hp, player_count=pcount, target_level=50,
            )
            maxhp = max(target_hp, int(tuned or target_hp))
            self.daemon.boss = dict(
                name='Echo of Darth Revan (Lv 50)',
                tpl=tpl,
                add_tpl='g_darkpc',
                xp=12000,
                credits=10000,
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
                self.boss_id, tpl, tier='raid_boss',
                custom_text='Light and Dark converge in me — prove your strength together!',
                sound_entry=11, style=2, duration=4.5,
            )
            self.daemon._say(
                f'[APEX RAID Lv50] ECHO OF DARTH REVAN ({maxhp} HP) awaits! Shatter his Ward at the Light/Dark Pylons & survive Dual-Force telegraphs!'
            )

    def _activate_pylon(self, actor_name: str, target_id: int, light: bool):
        if self.stage != 3 or target_id not in self.pylon_ids:
            return
        self.pylon_ids.remove(target_id)
        self._remove_prop(target_id)
        if self.daemon.boss:
            self.daemon.boss['ward_active'] = False
            self.daemon.boss['ward_vulnerable_until'] = time.monotonic() + 12.0
            self.daemon.wards_shattered += 1
        if self.boss_id:
            try:
                self.daemon._sandbox_op('vfx', 4004, int(self.boss_id))
            except Exception:
                pass
            self.daemon._apply_npc_damage(self.boss_id, 3500)
        pol = 'Light' if light else 'Dark'
        self.daemon._say(f'[REVAN PYLON] {actor_name} harmonized the {pol} Resonance Pylon (-3500 dmg & Force Ward SHATTERED)!')

    def _finish_flashpoint(self, clients):
        for pid in list(self.pylon_ids):
            self._remove_prop(pid)
        self.pylon_ids.clear()
        self._finish_operation(
            clients,
            xp=12000,
            credits=10000,
            loot_items=('g_a_mstrrobe07', 'g_w_lghtsbr06', 'g_w_sbrcrstl18', 'g_w_sbrcrstl19'),
            announcement='[APEX CRUCIBLE CLEARED!] Echo of Darth Revan defeated (+12000 XP, +10000 cr, Mantle + Heart of the Guardian vaulted)!',
            is_raid=True,
        )

    def handle_interact(self, client_entry, cid: int, pname: str, role: str, target_id: int) -> bool:
        if role in ('fp_rev_light', 'fp_rev_dark') and self.stage == 3 and target_id in self.pylon_ids:
            light = role == 'fp_rev_light'
            spec = {
                'button': 'Revan Pylon',
                'title': 'REVAN FORCE RESONANCE',
                'text': f"Channel {'Light' if light else 'Dark'} Force through this Star Map pylon to shatter Revan's Ward?",
                'rows': ["1. Shatter Revan's Ward (-3500 HP)", '2. Cancel'],
                'back': 'Close',
            }
            self.daemon.send_remote_menu(cid, spec, [lambda: self._activate_pylon(pname, target_id, light), lambda: None])
            return True
        return False

    def tick(self, by_id: dict, clients: list, now: float):
        if self.stage == 1:
            self.telegraphs.tick(now, clients)
            alive = [did for did in self.stage1_guards if did in by_id and not (by_id[did] or {}).get('dead')]
            if self.stage1_guards and not alive:
                self._reward_all_shard_players(2000, 1200)
                self._start_stage2()
        elif self.stage == 2:
            self.telegraphs.tick(now, clients)
            ov = by_id.get(self.stage2_overseer_id) if self.stage2_overseer_id else None
            if self.stage2_overseer_id and (ov is None or ov.get('dead')):
                self._reward_all_shard_players(3500, 2000)
                self._start_stage3()
        elif self.stage == 3:
            bid = self.boss_id or (self.daemon.boss or {}).get('id')
            bobj = by_id.get(bid) if bid else None
            if bid is not None and bobj is not None and not bobj.get('dead') and self.daemon.boss:
                hp = int(bobj.get('hp') or 0)
                mhp = max(self.daemon.boss['maxhp'], int(bobj.get('maxhp') or 1))
                bpos = bobj.get('position') or self.daemon.boss.get('anchor') or self._base()
                ppts = self._player_positions(clients, by_id)
                if not self.apex_phase2 and hp <= int(mhp * 0.50):
                    self.apex_phase2 = True
                    self.daemon._say('[PHASE 2 — PRODIGAL KNIGHT!] Revan wields Light & Dark simultaneously — telegraphs accelerate!')
                cd = 6.5 if self.apex_phase2 else 8.0
                if now >= self.next_mech_at and ppts:
                    self.next_mech_at = now + cd
                    tname, tpos = ppts[self.mech_seq % len(ppts)]
                    step = self.mech_seq % 3
                    self.mech_seq += 1
                    if step == 0:
                        self.telegraphs.spawn(
                            self.telegraphs.next_id('rev_storm'),
                            'circle', tpos, 4.4, dur_ms=3000, color_kind='hazard',
                            effect_kind='damage', amount=560, label="Revan's Dark Storm", now=now,
                        )
                        self.daemon._say(f"[MECHANIC] REVAN'S DARK STORM targets {tname} — evacuate the red zone!")
                    elif step == 1:
                        ang = self._aim_deg(bpos, tpos)
                        self.telegraphs.spawn(
                            self.telegraphs.next_id('rev_arc'),
                            'cone', bpos, 8.5, facing_deg=ang, arc_deg=100.0, dur_ms=2800,
                            color_kind='hazard', effect_kind='damage', amount=600, label='Prodigal Saber Arc', now=now,
                        )
                        self.daemon._say('[MECHANIC] PRODIGAL SABER ARC — clear the red frontal cone!')
                    else:
                        soak_pos = self.daemon._safe_point((float(bpos[0]) - 2.4, float(bpos[1]), float(bpos[2])), clearance=0.6)
                        self.telegraphs.spawn(
                            self.telegraphs.next_id('rev_ring'),
                            'ring', bpos, 15.0, inner_radius=4.5, dur_ms=3600,
                            color_kind='hazard', effect_kind='damage', amount=540, label='Star Map Outer Pulse', now=now,
                        )
                        self.telegraphs.spawn(
                            self.telegraphs.next_id('rev_soak'),
                            'soak', soak_pos, 3.0, dur_ms=3600, color_kind='soak',
                            effect_kind='heal', amount=400, min_soak=2, strict_multiplayer=True,
                            on_soak_pass=self._soak_shatter_callback('Echo of Darth Revan'),
                            on_soak_fail=self._soak_punish_callback('Echo of Darth Revan', bpos[0], bpos[1], bpos[2], 640, 2500),
                            label='Dual-Alignment Crucible', now=now,
                        )
                        self.daemon._say('[MECHANIC] DUAL-ALIGNMENT CRUCIBLE! 2+ heroes soak Cyan center while dodging the outer ring!')
            super().tick(by_id, clients, now)


def create_encounter_manager(daemon):
    zid = str(getattr(getattr(daemon, 'zone', None), 'zone_id', '') or '').strip().lower()
    if zid == 'raid_leviathan':
        return LeviathanRaidEncounterManager(daemon)
    if zid == 'raid_star_forge':
        return StarForgeRaidEncounterManager(daemon)
    if zid == 'raid_ravager':
        return RavagerRaidEncounterManager(daemon)
    if zid == 'raid_trayus':
        return TrayusCoreRaidEncounterManager(daemon)
    if zid == 'raid_revan':
        return RevanApexRaidEncounterManager(daemon)
    return FlashpointEncounterManager(daemon)
