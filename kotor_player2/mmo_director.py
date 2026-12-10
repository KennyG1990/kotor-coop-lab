"""MMO World Director, Bosses, Camps, Loot, Combat AI, and Dynamic Events (`V080-3`)."""
import math
import random
import time

from . import (
    conquest as conquest_mod,
    dynamic_quests as dq_mod,
    factions as factions_mod,
    flashpoint as flashpoint_mod,
    mmo_crafting as craft_mod,
    mmo_krayt as krayt_mod,
    mmo_raids as raids_mod,
    mmo_vendors as vendors_mod,
    sandbox as sandbox_mod,
)


RAID_ONLY_UNIQUES = (
    'g_a_mstrrobe01',
    'g_a_mstrrobe02',
    'g_a_mstrrobe03',
    'g_a_kghtrobe03',
    'g_a_class8005',
    'g_w_dblsbr001',
    'g_w_lghtsbr05',
    'g_w_lghtsbr06',
    'g_w_sbrcrstl14',
    'g_w_sbrcrstl15',
    'g_w_sbrcrstl18',
    'g_w_sbrcrstl19',
)

BANNED_STATIC_PREFIXES = ('g_a_mstrrobe', 'g_w_sbrcrstl14', 'g_w_sbrcrstl15', 'g_w_sbrcrstl18', 'g_w_sbrcrstl19')

CHEST_LOOT_TABLE = (
    ('g_i_medeqpmnt01', 'Medpac'),
    ('g_i_medeqpmnt02', 'Advanced Medpac'),
    ('g_i_adrnaline001', 'Adrenal Alacrity'),
    ('g_i_adrnaline002', 'Adrenal Strength'),
    ('g_i_adrnaline003', 'Adrenal Stamina'),
    ('g_i_frarmbnds01', 'Energy Shield'),
    ('g_w_fraggren01', 'Frag Grenade'),
    ('g_w_iongren01', 'Ion Grenade'),
    ('g_w_stungren01', 'Stun Grenade'),
    ('g_w_blstrpstl001', 'Blaster Pistol'),
    ('g_w_blstrcrbn001', 'Blaster Carbine'),
    ('g_w_vbroshort01', 'Vibroblade'),
    ('g_a_class4001', 'Combat Suit'),
)

K2_CHEST_LOOT_TABLE = (
    ('g_i_medeqpmnt01', 'Medpac'),
    ('g_i_medeqpmnt02', 'Advanced Medpac'),
    ('g_w_fraggren01', 'Frag Grenade'),
    ('g_w_iongren01', 'Ion Grenade'),
    ('g_w_stungren01', 'Stun Grenade'),
    ('w_blaste_01', 'Blaster Pistol'),
    ('w_blaste_05', 'Heavy Blaster'),
    ('w_melee_01', 'Short Sword'),
    ('a_light_01', 'Light Combat Suit'),
    ('a_robe_05', 'Jedi Robe'),
)

WORLD_BOSS_UNIQUE_LOOT = (
    ('g_a_mstrrobe01', 'Jedi Master Robes'),
    ('g_w_dblsbr001', 'Double-Bladed Lightsaber'),
    ('g_w_sbrcrstl14', 'Solari Color Crystal'),
    ('g_w_sbrcrstl18', 'Mantle of the Force'),
    ('g_w_sbrcrstl19', 'Heart of the Guardian'),
    ('g_a_class8005', "Calrissian's Utility Belt Armor"),
)

WARD_BREAKING_ORDNANCE_SPELLS = {
    78: 'Shield Disruptor',
    79: 'Advanced Shield Disruptor',
    88: 'Concussion Grenade',
    89: 'Thermal Detonator',
    91: 'Sonic Grenade',
    93: 'CryoBan Grenade',
    95: 'Ion Grenade',
}

TECH_PRIMER_SPELLS = {
    78: ('Shield Disruptor', 'stagger'),
    79: ('Adv. Disruptor', 'stagger'),
    88: ('Stun Grenade', 'stagger'),
    90: ('Poison Grenade', 'stagger'),
    91: ('Sonic Grenade', 'stagger'),
    92: ('Adhesive Grenade', 'freeze'),
    93: ('CryoBan Grenade', 'freeze'),
    95: ('Ion Grenade', 'shock'),
}

TECH_DETONATOR_SPELLS = {
    87: 'Frag Detonation',
    89: 'Thermal Detonation',
    94: 'Plasma Incineration',
}

TECH_PRIMER_FEATS = {
    20: ('Imp. Sniper Shot', 'stagger'),
    31: ('Sniper Shot', 'stagger'),
    77: ('Master Sniper Shot', 'stagger'),
    8: ('Critical Strike', 'stagger'),
    19: ('Imp. Critical Strike', 'stagger'),
    81: ('Master Critical Strike', 'stagger'),
}

TECH_DETONATOR_FEATS = {
    18: 'Overcharged Power Blast',
    29: 'Power Blast',
    30: 'Rapid Shot',
    92: 'Suppressed Rapid Barrage',
    82: 'Master Power Blast',
    17: 'Imp. Power Attack',
    28: 'Power Attack',
    83: 'Master Power Attack',
    11: 'Flurry',
    91: 'Improved Flurry',
}

MOB_LOOT_TABLE = (
    ('g_w_blstrrfl001', 'Blaster Rifle'),
    ('g_w_blstrcrbn001', 'Blaster Carbine'),
    ('g_w_blstrpstl001', 'Blaster Pistol'),
    ('g_w_vbroswrd01', 'Vibrosword'),
    ('g_a_class4001', 'Combat Suit'),
    ('g_a_class5001', 'Heavy Combat Suit'),
    ('g_i_medeqpmnt02', 'Advanced Medpac'),
    ('g_i_frarmbnds01', 'Energy Shield'),
)

CAMP_BLUEPRINTS_BY_ZONE = {
    'danm14aa': (
        dict(name='Kath Pack', xp=220, credits=75, templates=('g_kathhound01', 'g_kathhound02')),
        dict(name='Rogue Kinrath Nest', xp=260, credits=90, templates=('g_kinrath01', 'g_kinrath02')),
        dict(name='Mandalorian Scouting Party', xp=340, credits=140, templates=('g_mandalor01', 'g_mandalor02')),
    ),
    'korr_m36aa': (
        dict(name='Tuk\'ata Stalker Pack', xp=280, credits=95, templates=('g_tukata01', 'g_tukata02')),
        dict(name='Rogue Dark Acolytes', xp=380, credits=150, templates=('g_darkjedi01', 'g_darkjedi02')),
        dict(name='Sith War Droid Patrol', xp=340, credits=130, templates=('g_wardroid01', 'g_assaultdroid01')),
    ),
    'tat_m18aa': (
        dict(name='Dune Wraid Pride', xp=260, credits=100, templates=('g_wraid01', 'g_wraid02')),
        dict(name='Desert Gammorean Raiders', xp=300, credits=130, templates=('c_gammorean', 'g_mandalor01')),
    ),
    'tar_m03aa': (
        dict(name='Rakghoul Pack', xp=220, credits=80, templates=('c_rakghoul', 'g_blkvulkgang01')),
        dict(name='Sith Patrol Squad', xp=280, credits=110, templates=('g_sithtroop01', 'g_sithcomm01')),
    ),
    'manm27aa': (
        dict(name='Sith Academy Security', xp=310, credits=130, templates=('g_sithtroop01', 'g_sithcomm01')),
        dict(name='Dark Jedi Inquisitors', xp=390, credits=170, templates=('g_darkjedi01', 'g_wardroid01')),
    ),
    'kas_m24aa': (
        dict(name='Shadowlands Kinrath Brood', xp=290, credits=110, templates=('g_kinrath01', 'g_kinrath02')),
        dict(name='Czerka Slaver Patrol', xp=350, credits=150, templates=('g_mandalor01', 'g_assaultdroid01')),
    ),
    '303nar': (
        dict(name='Exchange Enforcer Squad', xp=340, credits=140, templates=('g_sithcomm01', 'g_assaultdroid01')),
        dict(name='Serocco Street Gang', xp=380, credits=165, templates=('g_sithass01', 'g_darkjedi01')),
    ),
    '401dxn': (
        dict(name='Dxun Cannok Pack', xp=360, credits=130, templates=('c_cannok01', 'c_boma01')),
        dict(name='Sith Jungle Stalkers', xp=440, credits=190, templates=('g_sithass01', 'g_darkjedi01')),
    ),
    'unk_m41aa': (
        dict(name='Rakata Temple Guards', xp=380, credits=160, templates=('g_mandalor01', 'g_darkjedi01')),
        dict(name='Lehon Assault Droids', xp=360, credits=150, templates=('g_wardroid01', 'g_assaultdroid01')),
    ),
    '501ond': (
        dict(name='Vaklu Shock Patrol', xp=390, credits=165, templates=('g_sithtroop01', 'g_sithcomm01')),
        dict(name='Iziz Sith Infiltrators', xp=450, credits=195, templates=('g_sithass01', 'g_darkjedi01')),
    ),
    '701kor': (
        dict(name='Tomb Lurkers', xp=420, credits=175, templates=('g_sithass01', 'g_darkjedi01')),
        dict(name='Valley Sentinel Droids', xp=390, credits=160, templates=('g_sithtroop01', 'g_assaultdroid01')),
    ),
    '901mal': (
        dict(name='Malachor Core Beasts', xp=460, credits=200, templates=('c_boma01', 'c_cannok01')),
        dict(name='Trayus Vanguard Patrol', xp=520, credits=230, templates=('g_sithass01', 'g_darkjedi01')),
    ),
}

DEFAULT_CAMPS = (
    dict(name='Outer Rim Raiders', xp=240, credits=90, templates=('g_mandalor01', 'g_blkvulkgang01')),
    dict(name='Rogue Security Droids', xp=280, credits=115, templates=('g_combatdroid01', 'g_assaultdroid01')),
)

BOSS_BY_ZONE = {
    'danm14aa': ('Exiled Dark Master', 'g_darkjedi005', 'g_darkjedi01', 1600, 900),
    'korr_m36aa': ('Dread Lord of Korriban', 'g_darkjedi005', 'g_tukata01', 1800, 1000),
    'tat_m18aa': ('Elder Krayt Matriarch', 'g_kraytdragon01', 'g_wraid01', 2000, 1200),
    'unk_m41aa': ('Ancient Rakatan Warlord', 'g_rancor01', 'g_darkjedi01', 1850, 1050),
    'tar_m03aa': ('Swoop Syndicate Enforcer', 'g_mandalor01', 'g_blkvulkgang01', 1500, 800),
    'tar_m05aa': ('Sewer Alpha Rancor', 'g_rancor01', 'c_rakghoul', 1700, 950),
    'manm27aa': ('Sith Base Commander', 'g_sithcomm01', 'g_darkjedi01', 1850, 1050),
    'kas_m24aa': ('Shadowlands Rancor', 'g_rancor01', 'g_kinrath02', 1900, 1100),
    '303nar': ("Visquis's Exchange Enforcer", 'g_darkjedi01', 'g_assaultdroid01', 1950, 1150),
    '401dxn': ('Elder Dxun Zakkeg', 'c_boma01', 'c_cannok01', 2200, 1350),
    '402dxn': ('Mandalorian Arena Champion', 'c_boma01', 'c_cannok01', 2400, 1450),
    '501ond': ('Iziz Royal Sith Inquisitor', 'g_darkjedi005', 'g_sithtroop01', 2350, 1400),
    '701kor': ('Tomb Lord of Ruined Dreshdae', 'g_darkjedi005', 'g_sithass01', 2350, 1400),
    '901mal': ('Shattered Storm Sovereign', 'g_darkjedi005', 'g_sithass01', 2500, 1500),
}

DEFAULT_BOSS = ('Apex Rancor Titan', 'g_rancor01', 'g_assaultdroid01', 1600, 900)

# Zones whose vanilla module .ifo entry point places players in an unlit cliff corner
# or immediate hostile pit; anchor the shard hub and fresh arrivals on a verified lit overlook.
ZONE_HUB_SPAWN_OVERRIDES: dict[str, tuple[float, float, float]] = {
    '901mal': (21.38, -22.38, 81.16),
}

COMBAT_BARK_POOLS = {
    'boss_high': (
        (11, 'You dare challenge the dark side here?!'),
        (12, 'Strike together if you want to survive this!'),
        (13, 'Your feeble blades cannot pierce my guard!'),
    ),
    'boss_low': (
        (26, 'Impossible... I will drag you down with me!'),
        (25, 'Feel everything the dark side commands!'),
    ),
    'sith': (
        (11, 'For the Sith! Cut them down!'),
        (12, 'Your hesitation seals your fate!'),
        (14, 'Channel the Force - break their line!'),
    ),
    'sith_low': (
        (26, 'No... the dark side will sustain me!'),
    ),
    'mandalorian': (
        (11, 'Finally, a worthy hunt! Stand and fight!'),
        (12, 'For Mandalore - focus fire on the Jedi!'),
        (13, 'Keep moving, do not let them flank!'),
    ),
    'droid': (
        (11, 'Hostile organics detected. Engaging lethal protocol.'),
        (12, 'Targeting primary threat. Weapons free.'),
        (25, 'Warning: combat servos at peak output.'),
    ),
    'gang': (
        (11, 'Wrong sector, spacer - drop your credits!'),
        (12, 'Spread out and pin them down!'),
    ),
}

_BEAST_TOKENS = ('kath', 'kinrath', 'tukata', 'wraid', 'rakghoul', 'krayt', 'rancor')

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

HUB_NPCS = (
    dict(tag='p2legend_srv_jedi', name="Master Vandar's Envoy", role='jedi',
         class_slot=2, alignment=85, armor_tpl='g_a_jedirobe01', weapon_tpl='g_w_lghtsbr01'),
    dict(tag='p2legend_srv_sith', name='Overseer Harkun', role='sith',
         class_slot=0, alignment=12, armor_tpl='g_a_clothes05', weapon_tpl='g_w_lghtsbr02'),
    dict(tag='p2legend_srv_bounty', name='Marshal Cassus', role='bounty',
         class_slot=0, alignment=50, armor_tpl='g_a_class6001', weapon_tpl='g_w_blstrrfl001'),
)

FORCE_PRIMER_SPELLS = frozenset({9, 23, 26, 27, 29, 31, 32, 38, 45, 46, 47, 50})

PRIMER_SPELL_LABELS = {
    9: 'FORCE CHOKE',
    23: 'FORCE PUSH',
    26: 'FORCE WAVE',
    27: 'WHIRLWIND',
    29: 'HORROR',
    31: 'INSANITY',
    32: 'FORCE KILL',
    38: 'AFFLICTION',
    45: 'STASIS FIELD',
    46: 'FORCE STUN',
    47: 'STASIS',
    50: 'FORCE WOUND',
}

SABER_DETONATOR_SPELLS = frozenset({4, 49})

LIGHTNING_DETONATOR_SPELLS = frozenset({11, 25, 35, 43})

RELIC_CRYSTAL_LOOT = ('g_w_sbrcrstl18', 'Mantle of the Force')

def is_unique_item(tpl):
    low = str(tpl or '').strip().lower()
    return low in RAID_ONLY_UNIQUES or any(low.startswith(pref) for pref in BANNED_STATIC_PREFIXES)

def strip_and_seed_containers(host, leader_id, nearby, *, container_timers, rng, chest_respawn_sec, now, boot_origin=None,
                              loot_table=None):
    """Strip vanilla items from all world containers and seed/respawn randomized non-unique supplies."""
    stripped_now = 0
    seeded_now = 0
    moved_leader = False
    active_table = loot_table if loot_table is not None else CHEST_LOOT_TABLE
    for obj in nearby or ():
        if not isinstance(obj, dict) or obj.get('type') != 'placeable' or not obj.get('hasInventory'):
            continue
        cid = obj.get('id')
        tag = str(obj.get('tag') or '').strip()
        if not cid or not tag:
            continue
        rec = container_timers.get(cid)
        if rec is None:
            try:
                host.cmd(f'takefrom {int(cid)}')
                stripped_now += 1
            except RuntimeError:
                pos = obj.get('pos')
                if boot_origin is not None and isinstance(pos, (list, tuple)) and len(pos) >= 3 and not obj.get('locked'):
                    try:
                        host.cmd('selectleader')
                        host.cmd(f'setposition {float(pos[0]) + 0.6:.2f} {float(pos[1]):.2f} {float(pos[2]):.2f}')
                        moved_leader = True
                        host.cmd(f'click {int(cid)} now')
                        time.sleep(0.15)
                        try:
                            host.cmd('takeall')
                        except RuntimeError:
                            pass
                        try:
                            host.cmd('closescreen')
                        except RuntimeError:
                            pass
                        stripped_now += 1
                    except RuntimeError:
                        pass
            rec = dict(tag=tag, next_refill_at=0.0, stripped=True, has_loot=False, pos=list(obj.get('pos') or []))
            container_timers[cid] = rec
        count_now = int(obj.get('itemCount') or 0)
        if not rec.get('has_loot') and (rec['next_refill_at'] == 0.0 or now >= rec['next_refill_at'] or count_now == 0):
            if rec['next_refill_at'] == 0.0 or now >= rec['next_refill_at']:
                picks = rng.sample(active_table, k=rng.choice((1, 2)))
                placed = False
                for tpl, _label in picks:
                    if is_unique_item(tpl):
                        continue
                    try:
                        host.cmd(f'giveloot {int(leader_id)} {tpl}')
                        host.cmd(f'containergive {tpl} {tag}')
                        placed = True
                    except RuntimeError:
                        continue
                if placed:
                    seeded_now += 1
                    rec['has_loot'] = True
                rec['next_refill_at'] = now + float(chest_respawn_sec)
    if moved_leader and boot_origin is not None:
        try:
            host.cmd('selectleader')
            host.cmd(f'setposition {float(boot_origin[0]):.2f} {float(boot_origin[1]):.2f} {float(boot_origin[2]):.2f}')
        except RuntimeError:
            pass
    return stripped_now, seeded_now

def _segment_clear_of_triggers(p0, p1, trigger_pts, min_dist=13.5):
    """Return True when the 2D path p0->p1 stays at least `min_dist` away from every module trigger."""
    if not trigger_pts:
        return True
    x0, y0 = float(p0[0]), float(p0[1])
    x1, y1 = float(p1[0]), float(p1[1])
    dx, dy = x1 - x0, y1 - y0
    seg_len2 = dx * dx + dy * dy
    for tx, ty in trigger_pts:
        tx_f, ty_f = float(tx), float(ty)
        if seg_len2 <= 1e-6:
            d = math.hypot(tx_f - x0, ty_f - y0)
        else:
            t = max(0.0, min(1.0, ((tx_f - x0) * dx + (ty_f - y0) * dy) / seg_len2))
            px, py = x0 + t * dx, y0 + t * dy
            d = math.hypot(tx_f - px, ty_f - py)
        if d < min_dist:
            return False
    return True


class WorldDirectorMixin:
    """World clock, camp spawning, boss encounters, relic rifts, combat AI, and combo combos."""

    # Placeables.2da appearances verified against test-install/data/2da.bif
    PLC_COMP_PANEL = 23      # PLC_CompPnl (1.69m x 0.40m x 1.44m tech console)
    PLC_FOOTLOCKER = 39      # PLC_FootLker (0.60m x 1.20m x 0.40m med/supply chest)
    PLC_INFO_TERMINAL = 53   # PLC_InfoTerm (0.80m x 0.49m x 1.55m slim transit kiosk)
    PLC_RAKATAN_HOLO = 133   # PLC_RakatHol (1.00m x 1.00m x 0.50m wilderness rift relic)
    _SAFE_ZONE_STORY_AMBUSHER_TAGS = frozenset({
        'trooper1', 'droid1', 'droid2', 'calonord', 'darthbandon',
    })
    _FORCE_BOSS_SPELLS = '19,20,17,40,22,31,26,25,35,38,11,15,32,4'
    _FORCE_ADEPT_SPELLS = '18,48,30,23,45,43,9,15,49'
    _MELEE_FEATS = '11,28'
    _RANGED_FEATS = '30,29'

    def current_world_hour(self, now=None):
        ts = time.monotonic() if now is None else float(now)
        dt = max(0.0, ts - float(self._world_clock_synced_at))
        cycle = max(10.0, float(self.config.day_night_cycle_sec))
        return (self.world_hour + (dt / cycle) * 24.0) % 24.0

    @staticmethod
    def world_phase_name(hour):
        h = float(hour) % 24.0
        if 5.0 <= h < 7.5:
            return 'Dawn'
        if 7.5 <= h < 17.5:
            return 'Day'
        if 17.5 <= h < 19.8:
            return 'Dusk'
        return 'Night'

    def broadcast_world_clock(self, hour=None, enabled=True):
        now = time.monotonic()
        if hour is None:
            self.world_hour = self.current_world_hour(now)
        else:
            self.world_hour = float(hour) % 24.0
        self._world_clock_synced_at = now
        try:
            self._sandbox_op(
                'set_time',
                f'{self.world_hour:.3f}',
                f'{float(self.config.day_night_cycle_sec):.1f}',
                1 if enabled else 0,
            )
        except RuntimeError:
            pass
        return self.world_hour

    def _send_npc_bark(self, mob_id, tpl, *, hp_ratio=1.0, tier='mob', custom_text=None, sound_entry=None, style=None, duration=4.0):
        if not self.config.npc_barks_enabled or not mob_id:
            return False
        picked = select_combat_bark_for_template(tpl, hp_ratio=hp_ratio, tier=tier, rng=self.rng)
        text = picked['text'] if custom_text is None else str(custom_text)
        entry = picked['sound_entry'] if sound_entry is None else int(sound_entry)
        stl = picked['style'] if style is None else int(style)
        if not text and entry < 0:
            return False
        try:
            res = self._sandbox_op('npc_bark', int(mob_id), int(entry), int(stl), f'{float(duration):.1f}', text)
            if isinstance(res, dict) and res.get('ok'):
                self._npc_barks_sent += 1
                return True
        except RuntimeError:
            pass
        return False

    def _poll_hostile_combat_barks(self, by_id, clients, now):
        if not self.config.npc_barks_enabled or not clients:
            return
        if (now - self._last_shard_bark_at) < 3.0:
            return
        engaged_positions = []
        for c in clients:
            g = c.get('guest') or {}
            pos = g.get('position')
            if g.get('hp', 0) > 0 and isinstance(pos, (list, tuple)) and len(pos) >= 2:
                engaged_positions.append(pos)
        if not engaged_positions:
            return

        candidates = []
        if self.boss and self.boss.get('id'):
            candidates.append((int(self.boss['id']), self.boss.get('tpl'), 'raid_boss'))
        for camp in self.camps:
            for mid, info in (camp.get('mobs') or {}).items():
                candidates.append((int(mid), info.get('tpl'), 'mob'))
        for pat in self.patrols:
            if pat.get('mob_id'):
                candidates.append((int(pat['mob_id']), pat.get('tpl'), 'mob'))

        for mid, tpl, tier in candidates:
            obj = by_id.get(mid)
            if not isinstance(obj, dict) or obj.get('dead'):
                continue
            if float(self._npc_bark_cd.get(mid, 0.0)) > now:
                continue
            pos = obj.get('pos')
            in_combat = bool(obj.get('inCombat') or obj.get('target'))
            near_player = bool(
                isinstance(pos, (list, tuple)) and len(pos) >= 2
                and any(math.dist(pos[:2], pp[:2]) <= 15.0 for pp in engaged_positions)
            )
            if not (in_combat or near_player):
                continue
            hp = float(obj.get('hp') or 0)
            mhp = max(1.0, float(obj.get('maxhp') or 1))
            if self._send_npc_bark(mid, tpl, hp_ratio=(hp / mhp), tier=tier, duration=4.2):
                self._npc_bark_cd[mid] = now + 9.0
                self._last_shard_bark_at = now
                if len(self._npc_bark_cd) > 256:
                    self._npc_bark_cd.clear()
                break

    def _boss_human_phase(self):
        if not self.boss:
            return 0, 0
        total = int(self.boss.get('total_phases') or 4)
        rem = int(self.boss.get('phase') or total)
        cur = max(1, min(total, total - rem + 1))
        return cur, total

    @staticmethod
    def _compass_bearing(from_pos, to_pos):
        dx = float(to_pos[0]) - float(from_pos[0])
        dy = float(to_pos[1]) - float(from_pos[1])
        dist = math.hypot(dx, dy)
        ang = math.degrees(math.atan2(dy, dx)) % 360.0
        dirs = ('E', 'NE', 'N', 'NW', 'W', 'SW', 'S', 'SE')
        cardinal = dirs[int((ang + 22.5) // 45.0) % 8]
        return dist, cardinal

    @staticmethod
    def _is_force_blueprint(tpl):
        low = str(tpl or '').lower()
        return any(k in low for k in ('darkjedi', 'jedi', 'sithmaster', 'revan', 'malak', 'bandon', 'nihilu', 'sion', 'traya', 'kreia', 'darkpc', 'lightsaber'))

    @staticmethod
    def _is_ranged_blueprint(tpl):
        low = str(tpl or '').lower()
        return any(k in low for k in ('droid', 'trp', 'troop', 'mandalor', 'bounty', 'sithcomm'))

    def _effective_zone_target_level(self, target_level=None):
        if target_level is not None:
            lvl = int(target_level)
            return max(1, min(50, lvl)) if lvl > 0 else None
        gmode = str(getattr(getattr(self, 'config', None), 'galaxy_mode', 'k1') or 'k1').lower()
        if gmode not in ('combined', 'k2'):
            return None
        zid = getattr(getattr(self, 'zone', None), 'zone_id', '')
        if not zid:
            return None
        return sandbox_mod.zone_target_level(zid, gmode)

    def _tune_npc_combat_ai(self, cid, tpl, *, tier='mob', hp_override=None, player_count=1, target_level=None):
        force_tpl = self._is_force_blueprint(tpl)
        ranged_tpl = self._is_ranged_blueprint(tpl)
        feats_csv = self._RANGED_FEATS if ranged_tpl else self._MELEE_FEATS
        eff_level = self._effective_zone_target_level(target_level)
        lv_hp_mult = 1.0 + max(0, (eff_level or 0) - 20) * 0.12
        per_player = max(0.0, float(getattr(self.config, 'enemy_scaling_per_player', 0.0) or 0.0))
        sc_players = max(1, int(player_count))
        scale_mult = min(4.0, 1.0 + per_player * max(0, sc_players - 1))
        if tier == 'raid_boss' and eff_level is not None and eff_level >= 45:
            sc_players = max(4, sc_players)
        if tier == 'raid_boss':
            step_rate = max(0.25, per_player) if per_player > 0.0 else 0.25
            extra_players = max(0, sc_players - (1 if per_player > 0.0 else 2))
            cap_mult = 4.0 if per_player > 0.0 else 2.5
            extra_mult = min(cap_mult, 1.0 + step_rate * extra_players)
            if hp_override is not None:
                hp_spec = str(int(hp_override))
            else:
                hp_spec = str(max(2000, int(round(480 * float(self.config.boss_hp_multiplier) * extra_mult * lv_hp_mult))))
            ai_profile = 'raid_boss'
            fp_pool = (1400 if (eff_level or 0) >= 45 else 500) if force_tpl else 0
            spells_csv = self._FORCE_BOSS_SPELLS if force_tpl else '-'
        elif tier == 'champion':
            ai_profile = 'force_boss' if force_tpl else 'skirmisher'
            enemy_hp_mult = float(getattr(self.config, 'enemy_hp_multiplier', 1.0)) * scale_mult
            if hp_override is not None:
                hp_spec = str(int(hp_override))
            elif eff_level is not None and eff_level >= 25:
                hp_spec = str(max(900, int(round(120 * eff_level * 0.65 * enemy_hp_mult))))
            else:
                hp_spec = 'x2.0' if abs(enemy_hp_mult - 1.0) < 1e-6 else f'x{round(2.0 * enemy_hp_mult, 2):.2f}'
            fp_pool = (700 if (eff_level or 0) >= 45 else 260) if force_tpl else 0
            spells_csv = self._FORCE_BOSS_SPELLS if force_tpl else '-'
        else:
            ai_profile = 'force_adept' if force_tpl else 'skirmisher'
            enemy_hp_mult = float(getattr(self.config, 'enemy_hp_multiplier', 1.0)) * scale_mult
            if hp_override is not None:
                hp_spec = str(int(hp_override))
            elif eff_level is not None and eff_level >= 25:
                hp_spec = str(max(350, int(round(42 * eff_level * enemy_hp_mult))))
            else:
                hp_spec = '-' if abs(enemy_hp_mult - 1.0) < 1e-6 else f'x{enemy_hp_mult:.2f}'
            fp_pool = (450 if (eff_level or 0) >= 45 else 200) if force_tpl else 0
            spells_csv = self._FORCE_ADEPT_SPELLS if force_tpl else '-'
        try:
            args = [int(cid), hp_spec, fp_pool, ai_profile, spells_csv, feats_csv]
            if eff_level is not None:
                args.append(int(eff_level))
            raw_dmg_mult = getattr(
                self.config,
                'boss_damage_multiplier' if tier == 'raid_boss' else 'enemy_damage_multiplier',
                1.0,
            )
            try:
                dmg_mult = float(1.0 if raw_dmg_mult is None else raw_dmg_mult)
            except (TypeError, ValueError):
                dmg_mult = 1.0
            if not math.isfinite(dmg_mult):
                dmg_mult = 1.0
            dmg_mult = max(0.25, min(5.0, dmg_mult))
            if abs(dmg_mult - 1.0) >= 1e-4:
                if eff_level is None:
                    args.append('-')
                args.append(f'{dmg_mult:.3f}')
            res = self._sandbox_op('tune_npc', *args)
            return int(res.get('maxhp') or 0) if isinstance(res, dict) else 0
        except RuntimeError:
            return 0

    def _spawn_hostile_creature(self, templates, pos, *, boss_buff=False, tier='mob', player_count=1, target_level=None, allow_near_hub=False):
        tpl_list = (templates,) if isinstance(templates, str) else tuple(templates)
        actual_tier = 'raid_boss' if boss_buff else tier
        for tpl in tpl_list:
            try:
                res = self._sandbox_op(
                    'spawn', tpl,
                    f'{float(pos[0]):.2f}', f'{float(pos[1]):.2f}', f'{float(pos[2]):.2f}',
                    1, 0,
                )
            except RuntimeError:
                continue
            cid = int(res.get('id') or 0)
            mhp = int(res.get('maxhp') or 60)
            if cid:
                hub_pt = self.districts.get('hub_plaza')
                rx, ry = res.get('x'), res.get('y')
                if (not allow_near_hub) and self.zone.kind not in ('flashpoint', 'raid') and hub_pt and rx is not None and ry is not None:
                    if math.hypot(float(rx) - float(hub_pt[0]), float(ry) - float(hub_pt[1])) < 16.0:
                        try:
                            self._sandbox_op('remove_object', cid)
                        except RuntimeError:
                            pass
                        continue
                tuned_hp = self._tune_npc_combat_ai(
                    cid, tpl, tier=actual_tier, player_count=player_count, target_level=target_level,
                )
                if tuned_hp > 0:
                    mhp = tuned_hp
                return cid, tpl, mhp
        return None

    def _clear_story_blockers(self, dump: dict):
        """Ensure real-time dedicated host is never held by pause, movie, vanilla dialog, or hub cutscene thugs."""
        if dump.get('paused'):
            try:
                self.host.cmd('key Space')
            except RuntimeError:
                pass
        if dump.get('movie'):
            try:
                self.host.cmd('skipmovie')
            except RuntimeError:
                pass
        conv = dump.get('conversation')
        if isinstance(conv, dict):
            try:
                self.host.cmd('coopsandbox abort_dialog')
            except RuntimeError:
                pass
            if not self._autoskip_active:
                self._autoskip_active = True
                for cmd_line in (
                    'autoskipenable 1',
                    'autoskipentries ' + ' '.join(['1'] * 256),
                    'autoskipreplies ' + ' '.join(['1'] * 64),
                ):
                    try:
                        self.host.cmd(cmd_line)
                    except RuntimeError:
                        pass
            if conv.get('entryEnded') and conv.get('replies'):
                try:
                    self.host.cmd('pickreply 0')
                except RuntimeError:
                    pass
        elif self._autoskip_active:
            self._autoskip_active = False
            try:
                self.host.cmd('autoskipenable 0')
            except RuntimeError:
                pass
        strip_non_ebon_ship_npcs = (
            sandbox_mod.is_ship_zone(self.zone.zone_id)
            and self.zone.zone_id != sandbox_mod.EBON_HAWK_ZONE_ID
        )
        if self.zone.is_safe_zone or strip_non_ebon_ship_npcs:
            protected_ids = {self.leader_id, self.player_id}
            for rec in (getattr(self, 'hub_legends', None) or {}).values():
                if isinstance(rec, dict) and int(rec.get('id') or 0) > 0:
                    protected_ids.add(int(rec['id']))
            qb = getattr(self, 'quest_broker', None)
            if isinstance(qb, dict) and int(qb.get('id') or 0) > 0:
                protected_ids.add(int(qb['id']))
            hmgr = getattr(self, 'holodeck_mgr', None)
            if hmgr is not None and hasattr(hmgr, 'active_mob_ids'):
                protected_ids.update(int(mid) for mid in hmgr.active_mob_ids() if int(mid) > 0)
            for obj in dump.get('nearby') or ():
                if not isinstance(obj, dict) or obj.get('type') != 'creature' or obj.get('dead'):
                    continue
                oid = int(obj.get('id') or 0)
                if oid <= 0 or oid in protected_ids or obj.get('isGuest'):
                    continue
                tag_low = str(obj.get('tag') or '').strip().lower()
                if tag_low.startswith(('mmo_', 'p2legend_', 'merc_', 'holo_')):
                    continue
                should_strip = strip_non_ebon_ship_npcs or (
                    self.zone.is_safe_zone and tag_low in self._SAFE_ZONE_STORY_AMBUSHER_TAGS
                )
                if should_strip and oid not in self._removed_story_ids:
                    self._removed_story_ids.add(oid)
                    try:
                        self._sandbox_op('remove_object', oid)
                    except RuntimeError:
                        pass
        return set(self._removed_story_ids)

    def _spawn_placeable_terminal(self, appearance: int, tag: str, role: str, pos, name: str, facing: float = 0.0,
                                  *, avoid_pts=()):
        px, py, pz = float(pos[0]), float(pos[1]), float(pos[2])
        seed_pos = self._safe_point((px, py, pz), clearance=0.95) if role == 'rift_holo' else (px, py, pz)
        avoid = [tuple(float(v) for v in p[:2]) for p in (avoid_pts or ()) if p]
        for rec in self.terminals.values():
            rpos = rec.get('pos')
            if rpos and len(rpos) >= 2:
                avoid.append((float(rpos[0]), float(rpos[1])))

        offsets = ((0.0, 0.0),) if role == 'rift_holo' else (
            (0.0, 0.0), (2.8, 0.0), (-2.8, 0.0), (0.0, 2.8), (0.0, -2.8),
            (4.8, 0.0), (-4.8, 0.0), (0.0, 4.8), (0.0, -4.8),
            (2.6, 2.0), (-2.6, 2.0), (2.6, -2.0), (-2.6, -2.0),
        )
        base_xy = avoid[0] if avoid else None
        best_oid = 0
        best_res = None
        best_pt = seed_pos
        best_score = None
        try:
            for idx_o, (dx, dy) in enumerate(offsets):
                cand_pt = seed_pos if idx_o == 0 else (px + dx, py + dy, pz)
                if role != 'rift_holo' and any(math.hypot(cand_pt[0] - ax, cand_pt[1] - ay) < 2.2 for ax, ay in avoid):
                    # Skip tight candidate coordinates unless we have no clear fallback yet.
                    if idx_o < len(offsets) - 1 or best_oid > 0:
                        continue
                cand_res = self._sandbox_op(
                    'spawn_placeable',
                    int(appearance),
                    tag,
                    role,
                    f'{float(cand_pt[0]):.2f}',
                    f'{float(cand_pt[1]):.2f}',
                    f'{float(cand_pt[2]):.2f}',
                    f'{float(facing):.2f}',
                    name,
                )
                cand_id = int((cand_res or {}).get('id') or 0)
                if cand_id <= 0:
                    continue
                rx, ry = cand_res.get('x'), cand_res.get('y')
                ax_pt = (float(rx), float(ry)) if (rx is not None and ry is not None) else (cand_pt[0], cand_pt[1])
                d_base = math.hypot(ax_pt[0] - base_xy[0], ax_pt[1] - base_xy[1]) if base_xy is not None else 99.0
                d_min = min((math.hypot(ax_pt[0] - ax, ax_pt[1] - ay) for ax, ay in avoid), default=99.0)
                wall_ok = ('wall_hugged' not in cand_res or bool(cand_res.get('wall_hugged')))
                score = (
                    1 if d_base >= 1.8 else 0,
                    1 if d_min >= 2.0 else 0,
                    1 if wall_ok else 0,
                    round(min(d_base, 6.0), 2),
                    round(min(d_min, 6.0), 2),
                )
                if best_score is None or score > best_score:
                    if best_oid > 0:
                        try:
                            self._sandbox_op('remove_object', best_oid)
                        except RuntimeError:
                            pass
                    best_oid = cand_id
                    best_res = cand_res
                    best_pt = cand_pt
                    best_score = score
                else:
                    try:
                        self._sandbox_op('remove_object', cand_id)
                    except RuntimeError:
                        pass
                if wall_ok and d_min >= 2.0 and d_base >= 1.8:
                    break
            if best_oid > 0 and isinstance(best_res, dict):
                rx = best_res.get('x')
                ry = best_res.get('y')
                rz = best_res.get('z')
                actual_pos = (
                    (float(rx), float(ry), float(rz))
                    if (rx is not None and ry is not None and rz is not None)
                    else best_pt
                )
                rec = dict(
                    id=best_oid,
                    tag=tag,
                    role=role,
                    name=name,
                    pos=actual_pos,
                    appearance=int(appearance),
                    wall_hugged=bool((best_res or {}).get('wall_hugged', False)),
                )
                self.terminals[role] = rec
                return rec
        except RuntimeError:
            pass
        return None

    @staticmethod
    def _pick_clear_hub_spot(base_pt, walkable_pts, occupied, *, min_base=2.5, max_base=11.0, min_sep=2.2):
        bx, by, bz = float(base_pt[0]), float(base_pt[1]), float(base_pt[2])
        for pt in (walkable_pts or ()):
            d_base = math.hypot(pt[0] - bx, pt[1] - by)
            if not (min_base <= d_base <= max_base):
                continue
            if any(math.hypot(pt[0] - ox, pt[1] - oy) < min_sep for ox, oy, *_ in occupied):
                continue
            spot = (float(pt[0]), float(pt[1]), float(pt[2] if len(pt) >= 3 else bz))
            occupied.append(spot)
            return spot
        for ring in (3.0, 4.4, 5.8):
            for step in range(8):
                ang = (2.0 * math.pi * step) / 8.0 + 0.35
                cx, cy = bx + ring * math.cos(ang), by + ring * math.sin(ang)
                if any(math.hypot(cx - ox, cy - oy) < min_sep for ox, oy, *_ in occupied):
                    continue
                spot = (cx, cy, bz)
                occupied.append(spot)
                return spot
        ang = 0.65 * max(1, len(occupied))
        spot = (bx + 3.2 * math.cos(ang), by + 3.2 * math.sin(ang), bz)
        occupied.append(spot)
        return spot

    def _clear_arrival_hostiles(self, base_pt, nearby, walkable_pts, *, min_clearance=18.0):
        bx, by, bz = float(base_pt[0]), float(base_pt[1]), float(base_pt[2])
        relocated = []
        far_spots = [
            pt for pt in (walkable_pts or ())
            if math.hypot(pt[0] - bx, pt[1] - by) >= 28.0
        ]
        beast_tokens = ('cannok', 'boma', 'zakkeg', 'kinrath', 'rakghoul', 'tukata', 'kath')
        for idx, obj in enumerate(nearby or ()):
            if not isinstance(obj, dict) or obj.get('dead') or obj.get('type') != 'creature':
                continue
            oid = int(obj.get('id') or 0)
            if oid <= 0 or oid in (self.leader_id, self.player_id):
                continue
            label = f"{obj.get('tag') or ''} {obj.get('name') or ''}".lower()
            is_hazard = (
                bool(obj.get('hostile'))
                or obj.get('faction') in (1, 3, 6, 10)
                or any(tok in label for tok in beast_tokens)
            )
            if not is_hazard:
                continue
            pos = obj.get('pos')
            if not isinstance(pos, (list, tuple)) or len(pos) < 2:
                continue
            dist = math.hypot(float(pos[0]) - bx, float(pos[1]) - by)
            if dist >= min_clearance:
                continue
            dst = far_spots[idx % len(far_spots)] if far_spots else (bx + 30.0, by + 18.0, bz)
            try:
                res = self._sandbox_op('move', str(oid), f'{float(dst[0]):.2f}', f'{float(dst[1]):.2f}', f'{float(dst[2]):.2f}')
                rx = (res or {}).get('x') if isinstance(res, dict) else None
                ry = (res or {}).get('y') if isinstance(res, dict) else None
                if rx is not None and ry is not None and math.hypot(float(rx) - bx, float(ry) - by) < min_clearance:
                    self._sandbox_op('remove_object', oid)
                relocated.append(oid)
            except RuntimeError:
                try:
                    self._sandbox_op('remove_object', oid)
                    relocated.append(oid)
                except RuntimeError:
                    pass
        return relocated

    def _spawn_hub_terminals(self, base_pt, nearby, safe_zone_active: bool, walkable_pts=()):
        bx, by, bz = float(base_pt[0]), float(base_pt[1]), float(base_pt[2])
        occupied_terms = []
        avoid = [base_pt]
        if sandbox_mod.is_ship_zone(self.zone.zone_id):
            non_ebon_ship = self.zone.zone_id != sandbox_mod.EBON_HAWK_ZONE_ID

            def _ship_seed(fallback_pt):
                if non_ebon_ship and walkable_pts:
                    scratch = list(avoid) + list(occupied_terms)
                    return self._pick_clear_hub_spot(
                        base_pt, walkable_pts, scratch, min_base=2.8, max_base=11.0, min_sep=2.4,
                    )
                return fallback_pt

            try:
                self._sandbox_op('phase', 'isolate', 1)
            except RuntimeError:
                pass
            try:
                self._sandbox_op('open_doors')
            except RuntimeError:
                pass
            for obj in (nearby or ()):
                if (
                    isinstance(obj, dict)
                    and obj.get('type') == 'placeable'
                    and str(obj.get('tag') or '').strip().lower() == 'galaxymap'
                    and int(obj.get('id') or 0) > 0
                ):
                    gmid = int(obj['id'])
                    gmpos = tuple(float(v) for v in (obj.get('pos') or base_pt)[:3])
                    try:
                        self._sandbox_op('interact_register', gmid, 'galaxy_map')
                        self.terminals['galaxy_map'] = dict(
                            id=gmid,
                            tag=str(obj.get('tag') or 'GalaxyMap'),
                            role='galaxy_map',
                            name='Starship Galaxy Map',
                            pos=gmpos,
                        )
                        occupied_terms.append(gmpos)
                        break
                    except RuntimeError:
                        pass
            if 'galaxy_map' not in self.terminals:
                rec = self._spawn_placeable_terminal(
                    self.PLC_COMP_PANEL, 'mmo_galaxy_map', 'galaxy_map',
                    _ship_seed((bx - 1.8, by - 1.2, bz)),
                    'Starship Galaxy Map',
                    avoid_pts=avoid,
                )
                if rec:
                    occupied_terms.append(rec['pos'])
            ramp_pos = (
                (62.5, 51.5, 1.8)
                if (not non_ebon_ship and math.hypot(bx - 52.8, by - 75.7) < 25.0)
                else _ship_seed((bx + 2.8, by - 2.0, bz))
            )
            rec = self._spawn_placeable_terminal(
                self.PLC_INFO_TERMINAL, 'mmo_ebon_ramp', 'ebon_ramp',
                ramp_pos,
                'Boarding Ramp Control',
                avoid_pts=avoid + occupied_terms,
            )
            if rec:
                occupied_terms.append(rec['pos'])
            kolto_pos = (
                (49.8, 57.5, 1.8)
                if (not non_ebon_ship and math.hypot(bx - 52.8, by - 75.7) < 25.0)
                else _ship_seed((bx - 2.5, by - 2.5, bz))
            )
            rec = self._spawn_placeable_terminal(
                self.PLC_FOOTLOCKER, 'mmo_kolto_tank', 'kolto_tank',
                kolto_pos,
                'Ship Kolto Locker',
                avoid_pts=avoid + occupied_terms,
            )
            if rec:
                occupied_terms.append(rec['pos'])
            holo_pos = (
                (49.8, 61.2, 1.8)
                if (not non_ebon_ship and math.hypot(bx - 52.8, by - 75.7) < 25.0)
                else _ship_seed((bx + 2.0, by + 2.6, bz))
            )
            rec_holo = self._spawn_placeable_terminal(
                self.PLC_INFO_TERMINAL, 'mmo_holodeck', 'holodeck_term',
                holo_pos,
                'Combat Holodeck Terminal',
                avoid_pts=avoid + occupied_terms,
            )
            if rec_holo:
                occupied_terms.append(rec_holo['pos'])
            vault_pos = (
                (55.4, 59.5, 1.8)
                if (not non_ebon_ship and math.hypot(bx - 52.8, by - 75.7) < 25.0)
                else _ship_seed((bx - 3.6, by + 1.8, bz))
            )
            rec_vault = self._spawn_placeable_terminal(
                self.PLC_FOOTLOCKER, 'mmo_ship_vault', 'ship_vault',
                vault_pos,
                'Ship Galactic Vault',
                avoid_pts=avoid + occupied_terms,
            )
            if rec_vault:
                occupied_terms.append(rec_vault['pos'])
            bench_pos = (
                (57.8, 56.2, 1.8)
                if (not non_ebon_ship and math.hypot(bx - 52.8, by - 75.7) < 25.0)
                else _ship_seed((bx + 3.8, by + 1.2, bz))
            )
            rec_bench = self._spawn_placeable_terminal(
                self.PLC_COMP_PANEL, 'mmo_ship_workbench', 'craft_bench',
                bench_pos,
                'Starship Master Workbench',
                avoid_pts=avoid + occupied_terms,
            )
            if rec_bench:
                occupied_terms.append(rec_bench['pos'])
        elif self.zone.is_hub and self.zone.is_safe_zone:
            is_spaceport = self.zone.zone_id in sandbox_mod.PLANET_SPACEPORT.values()
            t_role = 'ebon_board' if is_spaceport else 'local_transit'
            t_tag = 'mmo_ebon_board' if is_spaceport else 'mmo_local_transit'
            t_name = 'Ebon Hawk Docking Terminal' if is_spaceport else 'Local City Transit'
            rec1 = self._spawn_placeable_terminal(
                self.PLC_INFO_TERMINAL, t_tag, t_role,
                (bx + 2.8, by + 2.4, bz), t_name, avoid_pts=avoid,
            )
            if rec1:
                occupied_terms.append(rec1['pos'])
            rec2 = self._spawn_placeable_terminal(
                self.PLC_FOOTLOCKER, 'mmo_kolto_tank', 'kolto_tank',
                (bx - 3.2, by + 2.2, bz), 'Sanctuary Med-Station', avoid_pts=avoid,
            )
            if rec2:
                occupied_terms.append(rec2['pos'])
            rec3 = self._spawn_placeable_terminal(
                self.PLC_COMP_PANEL, 'mmo_ops_board', 'ops_board',
                (bx + 0.4, by - 3.2, bz), 'Galactic Operations Console', avoid_pts=avoid,
            )
            if rec3:
                occupied_terms.append(rec3['pos'])
            rec4 = self._spawn_placeable_terminal(
                self.PLC_INFO_TERMINAL, 'mmo_holodeck', 'holodeck_term',
                (bx - 2.8, by - 2.8, bz), 'Combat Holodeck Terminal', avoid_pts=avoid + occupied_terms,
            )
            if rec4:
                occupied_terms.append(rec4['pos'])
        else:
            if self.zone.zone_id == 'unk_m41aa' or self.zone.kind in ('flashpoint', 'raid'):
                rec = self._spawn_placeable_terminal(
                    self.PLC_INFO_TERMINAL, 'mmo_ebon_board', 'ebon_board',
                    (bx + 3.0, by + 2.4, bz), 'Ebon Hawk Docking Terminal', avoid_pts=avoid,
                )
            else:
                rec = self._spawn_placeable_terminal(
                    self.PLC_INFO_TERMINAL, 'mmo_local_transit', 'local_transit',
                    (bx + 3.0, by + 2.4, bz), 'Surface Speeder Transit', avoid_pts=avoid,
                )
            if rec:
                occupied_terms.append(rec['pos'])
        return occupied_terms

    def initialize_world(self):
        """Discover anchors, configure authoritative vault, spawn 3D terminals / Flashpoint / World Boss."""
        try:
            self.host.cmd('coopchatsize 2.2')
            self.host.cmd('coopchattime 14 0.08')
        except RuntimeError:
            pass
        try:
            self._sandbox_op('vault_mode', 1 if self.config.authoritative_vault else 0)
        except RuntimeError:
            pass
        try:
            self._sandbox_op('pvp', 'rival', 'clear')
            seen_rival_pairs = set()
            for fspec in factions_mod.FACTIONS:
                a_fid = fspec.faction_id
                a_ord = 'jedi' if a_fid == 'jedi_order' else ('sith' if a_fid == 'sith_academy' else a_fid)
                for b_fid in factions_mod.effective_rivals(a_fid):
                    pair = tuple(sorted((a_fid, b_fid)))
                    if pair in seen_rival_pairs:
                        continue
                    seen_rival_pairs.add(pair)
                    b_ord = 'jedi' if b_fid == 'jedi_order' else ('sith' if b_fid == 'sith_academy' else b_fid)
                    self._sandbox_op('pvp', 'rival', a_ord, b_ord, 1)
        except RuntimeError:
            pass
        for pname in list(self.players.keys()):
            self.import_player_vault(pname)

        dump = self.host.state('dumpstate 1000')
        self.leader_id = int(dump['leader'])
        self.player_id = int(dump.get('player') or self.leader_id)
        removed_ids = self._clear_story_blockers(dump)
        lpos = dump.get('leaderPos') or [0.0, 0.0, 0.0]
        self._vanilla_entry_pos = (
            (float(lpos[0]), float(lpos[1]), float(lpos[2]))
            if isinstance(lpos, (list, tuple)) and len(lpos) >= 3
            else None
        )
        nearby = [
            obj for obj in (dump.get('nearby') or [])
            if not (isinstance(obj, dict) and int(obj.get('id') or 0) in removed_ids)
        ]
        self._zone_has_default_hostiles = any(
            isinstance(obj, dict)
            and obj.get('type') == 'creature'
            and not obj.get('dead')
            and (obj.get('hostile') or obj.get('faction') == 1)
            and int(obj.get('id') or 0) not in (self.leader_id, self.player_id)
            for obj in nearby
        )
        walkable_pts = []
        for obj in nearby:
            if not isinstance(obj, dict) or obj.get('dead'):
                continue
            if obj.get('type') not in ('creature', 'waypoint'):
                continue
            if int(obj.get('id') or 0) in (self.leader_id, self.player_id):
                continue
            pos = obj.get('pos')
            if isinstance(pos, (list, tuple)) and len(pos) >= 2 and math.hypot(float(pos[0]), float(pos[1])) > 5.0:
                z_val = float(pos[2]) if len(pos) >= 3 else float(lpos[2] if len(lpos) >= 3 else 0.0)
                walkable_pts.append((float(pos[0]), float(pos[1]), z_val))
        override_pt = ZONE_HUB_SPAWN_OVERRIDES.get(self.zone.zone_id)
        if override_pt is not None:
            hub_pt = self._safe_point(override_pt, clearance=0.75)
            lpos = [hub_pt[0], hub_pt[1], hub_pt[2]]
            try:
                self.host.cmd('selectleader')
                self.host.cmd(f'setposition {float(hub_pt[0]):.2f} {float(hub_pt[1]):.2f} {float(hub_pt[2]):.2f}')
            except RuntimeError:
                pass
        elif math.hypot(float(lpos[0]), float(lpos[1])) < 2.0 and walkable_pts:
            far_pts = [pt for pt in walkable_pts if math.hypot(pt[0], pt[1]) > 25.0]
            if far_pts:
                xs = sorted(pt[0] for pt in far_pts)
                ys = sorted(pt[1] for pt in far_pts)
                mx, my = xs[len(xs) // 2], ys[len(ys) // 2]
                hub_pt = min(far_pts, key=lambda pt: math.hypot(pt[0] - mx, pt[1] - my))
                lpos = [hub_pt[0], hub_pt[1], hub_pt[2]]
                try:
                    self.host.cmd('selectleader')
                    self.host.cmd(f'setposition {float(hub_pt[0]):.2f} {float(hub_pt[1]):.2f} {float(hub_pt[2]):.2f}')
                except RuntimeError:
                    pass

        self.anchors = sandbox_mod.discover_anchors(nearby, lpos)
        base_pt = (float(lpos[0]), float(lpos[1]), float(lpos[2]))
        frontier_pt = next(
            (pt for pt in walkable_pts if 3.5 <= math.hypot(pt[0] - base_pt[0], pt[1] - base_pt[1]) <= 9.5),
            None,
        ) or (base_pt[0] + 4.2, base_pt[1] - 2.6, base_pt[2])
        outpost_pt = next(
            (
                pt for pt in reversed(walkable_pts)
                if 3.5 <= math.hypot(pt[0] - base_pt[0], pt[1] - base_pt[1]) <= 9.5
                and math.hypot(pt[0] - frontier_pt[0], pt[1] - frontier_pt[1]) >= 2.5
            ),
            None,
        ) or (base_pt[0] - 4.2, base_pt[1] + 2.6, base_pt[2])
        self.districts = dict(
            hub_plaza=base_pt,
            frontier_camp=frontier_pt,
            outpost_ridge=outpost_pt,
        )

        # Protect dummy host avatar (immortal + Neutral) & neutralize vanilla module guards atomically
        try:
            self._sandbox_op('init_host', 1)
        except RuntimeError:
            pass

        relocated_hostiles = set(self._clear_arrival_hostiles(base_pt, nearby, walkable_pts, min_clearance=18.0))
        if relocated_hostiles:
            nearby = [
                obj for obj in nearby
                if not (isinstance(obj, dict) and int(obj.get('id') or 0) in relocated_hostiles)
            ]

        if self.zone.zone_id == 'liv_m99aa':
            try:
                self._sandbox_op('open_doors')
            except RuntimeError:
                pass
            self._cleanup_liv_m99aa_npcs(nearby)

        stripped, seeded = strip_and_seed_containers(
            self.host, self.leader_id, dump.get('nearby'),
            container_timers=self.container_timers, rng=self.rng,
            chest_respawn_sec=self.config.chest_respawn_sec, now=time.monotonic(),
            boot_origin=lpos,
            loot_table=(K2_CHEST_LOOT_TABLE if (self.zone.game_id == 'k2' or self.config.galaxy_mode == 'k2') else CHEST_LOOT_TABLE),
        )
        self.containers_stripped += stripped
        self.containers_seeded += seeded

        if self.zone.kind in ('flashpoint', 'raid'):
            try:
                self._sandbox_op('open_doors')
            except RuntimeError:
                pass
            self.flashpoint = flashpoint_mod.create_encounter_manager(self)
            self.flashpoint.start()
            self.broadcast_world_clock(self.world_hour, enabled=True)
            self.write_status()
            return dict(
                zone=self.zone.zone_id,
                flashpoint=(self.zone.kind == 'flashpoint'),
                raid=(self.zone.kind == 'raid'),
                stage=self.flashpoint.stage,
                containers_stripped=self.containers_stripped,
                containers_seeded=self.containers_seeded,
            )

        has_nearby_stocked = any(
            rec.get('has_loot') and rec.get('pos')
            and math.dist(base_pt[:2], rec['pos'][:2]) <= 18.0
            for rec in self.container_timers.values()
        )
        if not has_nearby_stocked:
            for key, off in (('hub_supply_alpha', (2.4, -1.8)), ('hub_supply_beta', (-2.4, -1.8))):
                self.container_timers.setdefault(key, dict(
                    tag='hub_supply_cache',
                    has_loot=True,
                    next_refill_at=0.0,
                    pos=[base_pt[0] + off[0], base_pt[1] + off[1], base_pt[2]],
                ))

        safe_zone_active = self._zone_is_safe()
        occupied_hub = [base_pt]
        occupied_hub.extend(self._spawn_hub_terminals(base_pt, nearby, safe_zone_active, walkable_pts=walkable_pts))

        hq_spec, hq_npcs = factions_mod.hq_npcs_for_zone(self.zone.zone_id, galaxy_mode=self.config.galaxy_mode)
        if hq_npcs:
            for npc in hq_npcs:
                info = sandbox_mod.spawn_and_equip_bot(
                    self.host,
                    dict(name=npc.name, tag=npc.tag, class_key=npc.class_key, faction=hq_spec.faction_id),
                )
                spot = self._pick_clear_hub_spot(base_pt, walkable_pts, occupied_hub, min_base=2.6, max_base=11.0, min_sep=2.2)
                nid = int(info['id'])
                try:
                    self._sandbox_op('move', str(nid), f'{float(spot[0]):.2f}', f'{float(spot[1]):.2f}', f'{float(spot[2]):.2f}')
                except RuntimeError:
                    pass
                try:
                    self._sandbox_op('set_faction', nid, 5)
                except RuntimeError:
                    pass
                try:
                    self._sandbox_op('interact_register', nid, f'hqnpc_{npc.tag[:24]}')
                except RuntimeError:
                    pass
                self.hub_legends[npc.tag] = dict(
                    id=info['id'], tag=npc.tag, name=npc.name, role=npc.role,
                    class_key=npc.class_key, faction_id=hq_spec.faction_id, title=npc.title, greeting=npc.greeting,
                    talkRequests=0, pos=list(spot),
                )
        else:
            for npc in HUB_NPCS:
                info = sandbox_mod.spawn_and_equip_bot(
                    self.host,
                    dict(name=npc['name'], tag=npc['tag'], class_key='guardian' if npc['role'] != 'bounty' else 'soldier',
                         faction=npc['role']),
                )
                spot = self._pick_clear_hub_spot(base_pt, walkable_pts, occupied_hub, min_base=2.6, max_base=11.0, min_sep=2.2)
                nid = int(info['id'])
                try:
                    self._sandbox_op('move', str(nid), f'{float(spot[0]):.2f}', f'{float(spot[1]):.2f}', f'{float(spot[2]):.2f}')
                except RuntimeError:
                    pass
                try:
                    self._sandbox_op('set_faction', nid, 5)  # Faction::Neutral: clickable hub NPCs do not steal player camps
                except RuntimeError:
                    pass
                try:
                    self._sandbox_op('interact_register', nid, f"hqnpc_{npc['tag'][:24]}")
                except RuntimeError:
                    pass
                self.hub_legends[npc['tag']] = dict(
                    id=info['id'], tag=npc['tag'], name=npc['name'], role=npc['role'], talkRequests=0, pos=list(spot)
                )

        if not sandbox_mod.is_ship_zone(self.zone.zone_id) and self.zone.kind not in ('flashpoint', 'raid'):
            flavor = dq_mod.PLANET_FLAVOR.get(self.zone.planet, dq_mod.PLANET_FLAVOR['Taris'])
            hunt_z = sandbox_mod.PLANET_HUNTING_ZONE.get(self.zone.planet)
            self.board_offers = dq_mod.generate_board_offers(
                self.ai_router,
                self.zone,
                self.rng,
                planet_hunting_zone=hunt_z,
            )
            bspot = self._pick_clear_hub_spot(base_pt, walkable_pts, occupied_hub, min_base=2.6, max_base=11.0, min_sep=2.2)
            try:
                binfo = sandbox_mod.spawn_and_equip_bot(
                    self.host,
                    dict(
                        name=flavor['broker_name'],
                        tag='mmo_quest_broker',
                        class_key='consular',
                        faction='arbiter',
                    ),
                )
                bid = int(binfo['id'])
                try:
                    self._sandbox_op('set_faction', bid, 5)
                except RuntimeError:
                    pass
                try:
                    self._sandbox_op('move', str(bid), f'{float(bspot[0]):.2f}', f'{float(bspot[1]):.2f}', f'{float(bspot[2]):.2f}')
                except RuntimeError:
                    pass
                try:
                    self._sandbox_op('interact_register', bid, 'quest_broker')
                except RuntimeError:
                    pass
                self.quest_broker = dict(
                    id=bid,
                    tag='mmo_quest_broker',
                    name=flavor['broker_name'],
                    title=flavor['broker_title'],
                    role='quest_broker',
                    talkRequests=0,
                    pos=list(bspot),
                )
            except RuntimeError:
                self.quest_broker = None
            self._vendor_walkable_pts = list(walkable_pts)
            self._vendor_occupied_hub = list(occupied_hub)
            vendors_mod.sync_zone_vendors(
                self,
                base_pt=base_pt,
                walkable_pts=self._vendor_walkable_pts,
                occupied_hub=self._vendor_occupied_hub,
                nearby=nearby,
            )
            craft_mod.sync_zone_crafting_objects(
                self,
                base_pt=base_pt,
                walkable_pts=self._vendor_walkable_pts,
                avoid_pts=self._vendor_occupied_hub,
            )
            conquest_mod.sync_zone_conquest_beacon(
                self,
                base_pt=base_pt,
                walkable_pts=self._vendor_walkable_pts,
                avoid_pts=self._vendor_occupied_hub,
            )
            conquest_mod.sync_zone_conquest_garrison(self)

        roster = sandbox_mod.generate_galaxy_roster(
            self.config.bot_count, self.zone.zone_id, local_count=self.config.bot_count, seed=19,
            root=self.root, galaxy_mode=self.config.galaxy_mode,
        )
        for idx, entry in enumerate(roster):
            binfo = sandbox_mod.spawn_and_equip_bot(self.host, entry)
            spot = self._pick_clear_hub_spot(base_pt, walkable_pts, occupied_hub, min_base=3.0, max_base=14.0, min_sep=2.2)
            bid = int(binfo['id'])
            try:
                self._sandbox_op('move', str(bid), f'{float(spot[0]):.2f}', f'{float(spot[1]):.2f}', f'{float(spot[2]):.2f}')
            except RuntimeError:
                pass
            try:
                self._sandbox_op('set_faction', bid, 5)
            except RuntimeError:
                pass
            self.roaming_bots[binfo['tag']] = dict(
                id=binfo['id'], tag=binfo['tag'], name=entry['name'], role='traveller',
                class_key=entry['class_key'], talkRequests=0, pos=list(spot),
                next_move_at=time.monotonic() + idx * 1.5,
            )

        # Pick outer area coordinates outside KotOR aggro radius (`28m..56m` from hub, inside kCoopMaxCommandRange=60m,
        # and clear of module triggers so moving from hub plaza never trips vanilla Screen::Conversation triggers)
        trigger_pts = [
            (float(o['pos'][0]), float(o['pos'][1]))
            for o in nearby
            if isinstance(o, dict) and o.get('type') == 'trigger'
            and isinstance(o.get('pos'), (list, tuple)) and len(o['pos']) >= 2
        ]
        min_x = 122.0 if self.zone.zone_id == 'danm14aa' else -1e9
        outer_candidates = sorted(
            (
                pt for pt in walkable_pts
                if 28.0 <= math.hypot(pt[0] - base_pt[0], pt[1] - base_pt[1]) <= 56.0
                and all(math.hypot(pt[0] - dp[0], pt[1] - dp[1]) >= 22.0 for dp in self.districts.values())
                and _segment_clear_of_triggers(base_pt, pt, trigger_pts, min_dist=13.5)
                and pt[0] >= min_x
            ),
            key=lambda pt: math.hypot(pt[0] - base_pt[0], pt[1] - base_pt[1]),
        )
        outer_anchors = []
        for pt in outer_candidates:
            if all(math.hypot(pt[0] - op[0], pt[1] - op[1]) >= 8.0 for op in outer_anchors):
                outer_anchors.append(pt)
        if not outer_anchors and trigger_pts:
            outer_anchors = [
                (
                    base_pt[0] + 34.0 * math.cos(math.radians(ang)),
                    base_pt[1] + 34.0 * math.sin(math.radians(ang)),
                    base_pt[2],
                )
                for ang in (0, -35, 35, -70, 70, -110, 110, 180)
                if _segment_clear_of_triggers(
                    base_pt,
                    (base_pt[0] + 34.0 * math.cos(math.radians(ang)), base_pt[1] + 34.0 * math.sin(math.radians(ang))),
                    trigger_pts,
                    min_dist=13.5,
                )
            ]
        if not outer_anchors:
            min_hq_dist = 10.0 if self.zone.kind in ('hq', 'sanctuary', 'cantina') else 24.0
            outer_anchors = sorted(
                (pt for pt in walkable_pts if math.hypot(pt[0] - base_pt[0], pt[1] - base_pt[1]) >= min_hq_dist),
                key=lambda pt: math.hypot(pt[0] - base_pt[0], pt[1] - base_pt[1]),
                reverse=True,
            )[:6]
        if not outer_anchors:
            outer_anchors = [
                pt for pt in self.anchors
                if math.hypot(pt[0] - base_pt[0], pt[1] - base_pt[1]) >= 22.0
            ] or [
                (base_pt[0] + 32.0, base_pt[1] + 8.0, base_pt[2]),
                (base_pt[0] - 28.0, base_pt[1] + 20.0, base_pt[2]),
            ]
        self.outer_anchors = list(outer_anchors)
        suppress_wild_spawns = bool(safe_zone_active or self.zone.kind in ('hq', 'sanctuary', 'cantina', 'ship'))
        blueprints = CAMP_BLUEPRINTS_BY_ZONE.get(self.zone.zone_id, DEFAULT_CAMPS)
        now_boot = time.monotonic()
        if not suppress_wild_spawns:
            for c_idx, bp in enumerate(blueprints):
                anchor = outer_anchors[c_idx % len(outer_anchors)]
                slots = [
                    dict(
                        slot_idx=m_idx,
                        pos=(anchor[0] + m_idx * 1.8, anchor[1] - m_idx * 1.4, anchor[2]),
                        mob_id=None,
                        tpl=None,
                        maxhp=0,
                        xp=bp['xp'],
                        credits=bp['credits'],
                        respawn_at=0.0,
                        defer_count=0,
                    )
                    for m_idx in range(2)
                ]
                self.camps.append(dict(
                    name=bp['name'],
                    xp=bp['xp'],
                    credits=bp['credits'],
                    templates=bp['templates'],
                    anchor=(anchor[0], anchor[1], anchor[2]),
                    mobs={},
                    slots=slots,
                    respawn_at=0.0,
                ))
            self._respawn_due_camps(now_boot)

            if outer_anchors:
                patrol_count = min(2, max(1, len(outer_anchors) // 2))
                for p_idx in range(patrol_count):
                    bp = blueprints[p_idx % len(blueprints)]
                    wps = outer_anchors[p_idx:] + outer_anchors[:p_idx]
                    self.patrols.append(dict(
                        name=f"{bp['name']} Patrol",
                        xp=bp['xp'] + 40,
                        credits=bp['credits'] + 25,
                        templates=bp['templates'],
                        waypoints=wps,
                        wp_idx=0,
                        mob_id=None,
                        tpl=None,
                        maxhp=0,
                        respawn_at=0.0,
                        next_move_at=now_boot + 4.0 + p_idx * 2.0,
                        defer_count=0,
                    ))
                self._respawn_due_patrols(now_boot)

        if suppress_wild_spawns:
            self.boss = None
        else:
            bname, btpl, badd, bxp, bcred = BOSS_BY_ZONE.get(self.zone.zone_id, DEFAULT_BOSS)
            camp0_anchor = self.camps[0]['anchor'] if self.camps else base_pt
            boss_anchor = next(
                (
                    pt for pt in sorted(
                        walkable_pts,
                        key=lambda pt: math.hypot(pt[0] - base_pt[0], pt[1] - base_pt[1]),
                        reverse=True,
                    )
                    if 50.0 <= math.hypot(pt[0] - base_pt[0], pt[1] - base_pt[1]) <= 95.0
                    and math.hypot(pt[0] - camp0_anchor[0], pt[1] - camp0_anchor[1]) >= 22.0
                    and all(math.hypot(pt[0] - dp[0], pt[1] - dp[1]) >= 45.0 for dp in self.districts.values())
                    and all(math.hypot(pt[0] - tp[0], pt[1] - tp[1]) >= 16.0 for tp in trigger_pts)
                    and pt[0] >= min_x
                ),
                None,
            ) or (
                outer_anchors[-1] if len(outer_anchors) > 1
                else (base_pt[0] - 56.0, base_pt[1] + 32.0, base_pt[2])
            )
            boss_anchor = self._safe_point(boss_anchor, clearance=0.95)
            self.boss = dict(
                name=bname, tpl=btpl, add_tpl=badd, xp=bxp, credits=bcred,
                anchor=boss_anchor, id=None, phase=4, total_phases=4,
                maxhp=2400, base_maxhp=2400, scaled_players=1, dead_until=0.0,
                ward_active=False, ward_triggered=False, ward_hp_floor=0, ward_guards=set(),
                ward_vulnerable_until=0.0,
            )
            self._spawn_world_boss()
        self.broadcast_world_clock(self.world_hour, enabled=True)
        self.write_status()
        return dict(
            zone=self.zone.zone_id,
            containers_stripped=self.containers_stripped,
            containers_seeded=self.containers_seeded,
            camps=len(self.camps),
            terminals=len(self.terminals),
            boss=self.boss['name'] if self.boss else None,
            boss_id=self.boss['id'] if self.boss else None,
        )

    def _player_near_point(self, pos, living_guests, radius=8.0):
        for c in (living_guests or ()):
            gpos = (c.get('guest') or {}).get('position')
            if isinstance(gpos, (list, tuple)) and len(gpos) >= 2:
                if math.hypot(float(gpos[0]) - float(pos[0]), float(gpos[1]) - float(pos[1])) <= radius:
                    return True
        return False

    def _respawn_due_camps(self, now, living_guests=None):
        for camp in self.camps:
            slots = camp.get('slots')
            if slots is None:
                if camp['mobs'] or now < camp['respawn_at']:
                    continue
                for m_idx in range(2):
                    off = (camp['anchor'][0] + m_idx * 1.8, camp['anchor'][1] - m_idx * 1.4, camp['anchor'][2])
                    res = self._spawn_hostile_creature(camp['templates'], off, tier='mob')
                    if res:
                        cid, tpl, mhp = res
                        camp['mobs'][cid] = dict(id=cid, tpl=tpl, maxhp=mhp, xp=camp['xp'], credits=camp['credits'])
                continue
            for slot in slots:
                if slot['mob_id'] is not None or now < slot['respawn_at']:
                    continue
                if living_guests and self._player_near_point(slot['pos'], living_guests, radius=8.0) and slot['defer_count'] < 3:
                    slot['defer_count'] += 1
                    slot['respawn_at'] = now + 10.0
                    continue
                res = self._spawn_hostile_creature(camp['templates'], slot['pos'], tier='mob')
                if res:
                    cid, tpl, mhp = res
                    slot['mob_id'] = cid
                    slot['tpl'] = tpl
                    slot['maxhp'] = mhp
                    slot['defer_count'] = 0
                    camp['mobs'][cid] = dict(
                        id=cid, tpl=tpl, maxhp=mhp, xp=slot['xp'], credits=slot['credits'], slot_idx=slot['slot_idx'],
                    )

    def _respawn_due_patrols(self, now, living_guests=None):
        for pat in self.patrols:
            if pat['mob_id'] is not None or now < pat['respawn_at']:
                continue
            wps = pat.get('waypoints') or ()
            if not wps:
                continue
            pos = wps[pat['wp_idx'] % len(wps)]
            if living_guests and self._player_near_point(pos, living_guests, radius=8.0) and pat['defer_count'] < 3:
                pat['defer_count'] += 1
                pat['respawn_at'] = now + 10.0
                continue
            res = self._spawn_hostile_creature(pat['templates'], pos, tier='mob')
            if res:
                cid, tpl, mhp = res
                pat['mob_id'] = cid
                pat['tpl'] = tpl
                pat['maxhp'] = mhp
                pat['defer_count'] = 0
                pat['next_move_at'] = now + 4.0

    def _tick_patrols(self, now, by_id):
        for pat in self.patrols:
            mid = pat.get('mob_id')
            if mid is None or now < pat.get('next_move_at', 0.0):
                continue
            obj = by_id.get(mid)
            if obj is not None and (obj.get('dead') or obj.get('inCombat') or obj.get('target')):
                pat['next_move_at'] = now + 6.0
                continue
            wps = pat.get('waypoints') or ()
            if wps:
                pat['wp_idx'] = (pat['wp_idx'] + 1) % len(wps)
                wp = wps[pat['wp_idx']]
                try:
                    self.host.cmd(f"moveto {float(wp[0]):.2f} {float(wp[1]):.2f} run=0 @{int(mid)}")
                except RuntimeError:
                    pass
            pat['next_move_at'] = now + 6.0

    def _maintain_ambient_and_hq_npcs(self, now, by_id):
        if now - self.last_npc_check < 5.0:
            return
        self.last_npc_check = now
        hq_spec, _ = factions_mod.hq_npcs_for_zone(self.zone.zone_id, galaxy_mode=self.config.galaxy_mode)
        for tag, rec in list(self.hub_legends.items()):
            nid = rec.get('id')
            obj = by_id.get(nid) if nid else None
            missing_or_dead = (obj is None or bool(obj.get('dead')))
            if not missing_or_dead:
                rec.pop('down_until', None)
                continue
            du = float(rec.get('down_until') or 0.0)
            if du <= 0.0:
                rec['down_until'] = now + float(self.config.npc_respawn_sec)
                continue
            if now < du:
                continue
            class_key = rec.get('class_key') or ('guardian' if rec.get('role') != 'bounty' else 'soldier')
            faction_arg = hq_spec.faction_id if hq_spec else (rec.get('faction_id') or rec.get('role') or 'neutral')
            info = sandbox_mod.spawn_and_equip_bot(
                self.host,
                dict(name=rec['name'], tag=tag, class_key=class_key, faction=faction_arg),
            )
            spot = rec.get('pos')
            if isinstance(spot, (list, tuple)) and len(spot) >= 2:
                try:
                    self.host.cmd(f"moveto {float(spot[0]):.2f} {float(spot[1]):.2f} run=0 @{tag}")
                except RuntimeError:
                    pass
            try:
                self._sandbox_op('set_faction', int(info['id']), 5)
            except RuntimeError:
                pass
            rec['id'] = info['id']
            rec.pop('down_until', None)

        for tag, bot in list(self.roaming_bots.items()):
            bid = bot.get('id')
            obj = by_id.get(bid) if bid else None
            missing_or_dead = (obj is None or bool(obj.get('dead')))
            if not missing_or_dead:
                bot.pop('down_until', None)
                continue
            du = float(bot.get('down_until') or 0.0)
            if du <= 0.0:
                bot['down_until'] = now + float(self.config.npc_respawn_sec)
                continue
            if now < du:
                continue
            info = sandbox_mod.spawn_and_equip_bot(
                self.host,
                dict(name=bot['name'], tag=tag, class_key=bot.get('class_key') or 'scoundrel'),
            )
            try:
                self._sandbox_op('set_faction', int(info['id']), 5)
            except RuntimeError:
                pass
            bot['id'] = info['id']
            bot['pos'] = info.get('position') or bot.get('pos')
            bot.pop('down_until', None)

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
            f"Clear Relic Sentinels & hold '!claim' for {self.config.rift_hold_sec}s (+50% payout)!"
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
                self._say(f"[HOLOCRON RIFT] Unclaimed ({guards_left} Sentinels defending) — {rdist:.0f}m {rdir} — use '!claim' nearby!")
            return
        cd_until = float((self.relic_rift or {}).get('cooldown_until') or 0.0)
        if cd_until > now:
            self._say(f"{speaker}: next Holocron Rift stabilizes in {int(math.ceil(cd_until - now))}s.")
            return
        self._spawn_relic_rift(now)

    def _handle_claim_command(self, speaker, guest, now):
        if not self.relic_rift or not self.relic_rift.get('active'):
            self._say(f"{speaker}: no active Holocron Rift here (use '!rift' first).")
            return
        g = guest.get('guest') or {}
        if int(g.get('hp') or 0) <= 0 or speaker in self._downed_players:
            self._say(f"{speaker}: downed players cannot claim the Holocron Relic!")
            return
        gpos = g.get('position') or [0.0, 0.0, 0.0]
        rpos = self.relic_rift['pos']
        if math.dist(gpos[:2], rpos[:2]) > 10.0:
            self._say(f"{speaker}: move within 10m of the Holocron Rift to '!claim' it.")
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

    def broadcast_world_event(self, text: str):
        clean = str(text or '').strip()
        if not clean:
            return
        if callable(self.broadcast_callback):
            try:
                self.broadcast_callback(clean)
                return
            except Exception:
                pass
        self._say(f'[WORLD EVENT] {clean}')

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

    def _apply_npc_damage(self, target_id, amount, *, cur_hp=None, max_hp=None):
        tid = int(target_id)
        try:
            res = self._sandbox_op('damage', tid, int(max(1, amount)))
            if isinstance(res, dict) and 'hp' in res:
                return int(res['hp'])
        except RuntimeError:
            pass
        return cur_hp

    def _clamp_boss_ward_hp(self, boss_id, ward_floor):
        bid = int(boss_id)
        try:
            self._sandbox_op('sethp', bid, int(max(1, ward_floor)))
            return
        except RuntimeError:
            pass

    def record_force_cast(self, caster_name, spell_id, target_id, now=None, *, clients=None, by_id=None):
        if now is None:
            now = time.monotonic()
        try:
            sid = int(spell_id)
            tid = int(target_id)
        except (TypeError, ValueError):
            return False
        if not caster_name or tid <= 0:
            return False
        if (
            sid in WARD_BREAKING_ORDNANCE_SPELLS
            and hasattr(self, 'holodeck_mgr')
            and self.holodeck_mgr is not None
            and self.holodeck_mgr.is_practice_mob(tid)
        ):
            return self.holodeck_mgr.on_ward_shattered(self, tid, 280, now)
        if (
            sid in WARD_BREAKING_ORDNANCE_SPELLS
            and self.boss
            and int(self.boss.get('id') or 0) == tid
            and self.boss.get('ward_active')
        ):
            self.boss['ward_active'] = False
            self.boss['ward_vulnerable_until'] = now + 10.0
            self.wards_shattered += 1
            try:
                self._sandbox_op('vfx', 4004, tid)
            except RuntimeError:
                pass
            burst = 280
            self._apply_npc_damage(tid, burst)
            actor_c = self._find_guest_by_name(clients, caster_name) if clients else None
            if actor_c is not None:
                self._grant_xp_and_credits(actor_c, 120, 40)
            ord_label = WARD_BREAKING_ORDNANCE_SPELLS[sid]
            self._say(
                f"[WARD SHATTERED!] [ORDNANCE BREACH!] {caster_name}'s {ord_label} shattered {self.boss['name']}'s Force Ward ({burst} dmg)!"
            )
            return True
        if sid in FORCE_PRIMER_SPELLS:
            self._force_primers[tid] = dict(caster=caster_name, spell_id=sid, kind='force', expires_at=now + 8.0)
            return False
        if sid in TECH_PRIMER_SPELLS:
            self._force_primers[tid] = dict(caster=caster_name, spell_id=sid, kind='tech', expires_at=now + 8.0)
            return False
        detonators = SABER_DETONATOR_SPELLS | LIGHTNING_DETONATOR_SPELLS | set(TECH_DETONATOR_SPELLS)
        if sid not in detonators:
            return False
        primer = self._force_primers.get(tid)
        if not primer or now > float(primer.get('expires_at') or 0.0):
            return False
        # Negative rule: a single player cannot self-detonate their own primer
        if str(primer.get('caster') or '') == str(caster_name):
            return False
        # Must not be hostile enemies
        if not self._same_alignment_friendly(primer['caster'], caster_name):
            return False
        self._force_primers.pop(tid, None)
        return self._detonate_force_combo(primer['caster'], caster_name, sid, tid, now, clients=clients, by_id=by_id)

    def record_combat_feat(self, caster_name, feat_id, target_id, now=None, *, clients=None, by_id=None):
        if now is None:
            now = time.monotonic()
        try:
            fid = int(feat_id)
            tid = int(target_id)
        except (TypeError, ValueError):
            return False
        if not caster_name or tid <= 0:
            return False
        if fid in TECH_PRIMER_FEATS:
            self._force_primers[tid] = dict(caster=caster_name, feat_id=fid, kind='tech', expires_at=now + 8.0)
            return False
        if fid not in TECH_DETONATOR_FEATS:
            return False
        primer = self._force_primers.get(tid)
        if not primer or now > float(primer.get('expires_at') or 0.0):
            return False
        if str(primer.get('caster') or '') == str(caster_name):
            return False
        if not self._same_alignment_friendly(primer['caster'], caster_name):
            return False
        self._force_primers.pop(tid, None)
        return self._detonate_force_combo(
            primer['caster'], caster_name, 0, tid, now,
            clients=clients, by_id=by_id, combo_label='CONCUSSIVE BREACH!',
        )

    def _same_alignment_friendly(self, p1, p2):
        pa = self._party_of(p1)
        pb = self._party_of(p2)
        if pa and pb and pa['id'] == pb['id']:
            return True
        if hasattr(self, 'ops_mgr') and self.ops_mgr.same_ops(p1, p2):
            return True
        b1 = self._alignment_band(int(self._ensure_player(p1).get('alignment', 50)))
        b2 = self._alignment_band(int(self._ensure_player(p2).get('alignment', 50)))
        if (b1 == 'Dark' and b2 == 'Light') or (b1 == 'Light' and b2 == 'Dark'):
            return False
        return True

    def _detonate_force_combo(self, primer_name, det_name, spell_id, target_id, now, *, clients=None, by_id=None, combo_label=None):
        is_practice = bool(
            hasattr(self, 'holodeck_mgr')
            and self.holodeck_mgr is not None
            and self.holodeck_mgr.is_practice_mob(target_id)
        )
        if not combo_label:
            if spell_id in SABER_DETONATOR_SPELLS:
                combo_label = 'SHATTERPOINT!'
            elif spell_id in TECH_DETONATOR_SPELLS:
                combo_label = 'TECH BREACH!'
            else:
                combo_label = 'TEMPEST CHAIN!'
        if is_practice:
            try:
                self._sandbox_op('vfx', 4004, int(target_id))
            except RuntimeError:
                pass
            if self.holodeck_mgr.on_ward_shattered(self, int(target_id), 350, now):
                return True
            self._apply_npc_damage(target_id, 260)
            self._say(f"[HOLODECK] [FORCE COMBO: {combo_label}] {primer_name} + {det_name} dealt 260 practice dmg (0 XP/cr)!")
            return True
        self.force_combos_triggered += 1
        try:
            self._sandbox_op('vfx', 4004, int(target_id))
            det_c = self._find_guest_by_name(clients, det_name) if clients else None
            det_gid = (det_c or {}).get('guest', {}).get('id')
            if det_gid:
                self._sandbox_op('vfx', 2038, int(target_id), int(det_gid))
        except RuntimeError:
            pass
        ward_broken = False
        if self.boss and self.boss.get('id') == int(target_id) and self.boss.get('ward_active'):
            self.boss['ward_active'] = False
            self.boss['ward_vulnerable_until'] = now + 10.0
            self.wards_shattered += 1
            ward_broken = True
        burst = 350 if ward_broken else 260
        self._apply_npc_damage(target_id, burst)
        if clients:
            for pname in (primer_name, det_name):
                pc = self._find_guest_by_name(clients, pname)
                if pc:
                    self._grant_xp_and_credits(pc, 120, 40)
        if ward_broken:
            self._say(
                f"[WARD SHATTERED!] [FORCE COMBO: {combo_label}] {primer_name} + {det_name} broke {self.boss['name']}'s Force Ward ({burst} dmg)!"
            )
        else:
            self._say(f"[FORCE COMBO: {combo_label}] {primer_name} + {det_name} unleashed {burst} resonance damage!")
        return True

    def _has_combat_entities(self) -> bool:
        return bool(
            (not self._zone_is_safe())
            or self.boss
            or self.camps
            or self.patrols
            or self.trials
            or self.hidden_spawns
            or self.relic_rift
            or (hasattr(self, 'holodeck_mgr') and self.holodeck_mgr is not None and self.holodeck_mgr.has_active_session())
            or any(
                isinstance(sp, dict) and sp.get('champion_id')
                for sp in (self.dq_spawns or {}).values()
            )
        )

    def _poll_force_combos(self, living_guests, by_id, now, *, guest_actions=None):
        for k in [key for key, exp in self._seen_cast_keys.items() if now > exp]:
            del self._seen_cast_keys[k]
        for k in [tid for tid, pr in self._force_primers.items() if now > float(pr.get('expires_at') or 0.0)]:
            del self._force_primers[k]
        if not self._has_combat_entities():
            return
        for c in living_guests or ():
            g = c.get('guest') or {}
            gid = g.get('id')
            gname = g.get('name') or c.get('name')
            if not gid or not gname:
                continue
            if guest_actions is not None:
                actions = guest_actions.get(str(int(gid))) or guest_actions.get(int(gid)) or ()
            else:
                try:
                    odump = self.host.state(f'dumpobject {int(gid)}')
                except Exception:
                    continue
                actions = (odump or {}).get('actions') or ()
            for act in actions:
                if not isinstance(act, dict):
                    continue
                atype = str(act.get('type') or '').strip().lower()
                if atype in ('use_talent_on_object', 'usetalentonobject') and isinstance(act.get('sub'), dict):
                    act = act['sub']
                    atype = str(act.get('type') or '').strip().lower()
                if atype in ('cast_spell_at_object', 'castspellatobject'):
                    sid = act.get('spell')
                    tid = act.get('target')
                    if sid is None or not tid:
                        continue
                    dedup = ('spell', int(gid), int(sid), int(tid))
                    if dedup in self._seen_cast_keys:
                        continue
                    self._seen_cast_keys[dedup] = now + 2.5
                    self.record_force_cast(gname, sid, tid, now, clients=living_guests, by_id=by_id)
                elif atype in ('use_feat', 'usefeat'):
                    fid = act.get('feat')
                    tid = act.get('target')
                    if fid is None or not tid:
                        continue
                    dedup = ('feat', int(gid), int(fid), int(tid))
                    if dedup in self._seen_cast_keys:
                        continue
                    self._seen_cast_keys[dedup] = now + 2.0
                    self.record_combat_feat(gname, fid, tid, now, clients=living_guests, by_id=by_id)

    def _on_mob_killed(self, camp, mob_info, nearby_guests, all_clients):
        base_recipients = list(nearby_guests or all_clients)
        by_name = {
            ((c.get('guest') or {}).get('name') or c.get('name')): c
            for c in (all_clients or ())
            if ((c.get('guest') or {}).get('name') or c.get('name'))
        }
        recipients = list(base_recipients)
        seen_names = {((c.get('guest') or {}).get('name') or c.get('name')) for c in recipients}
        for c in base_recipients:
            cname = (c.get('guest') or {}).get('name') or c.get('name')
            cpos = (c.get('guest') or {}).get('position')
            party = self._party_of(cname)
            if not party:
                continue
            for mname in party.get('members', ()):
                if mname in seen_names or mname not in by_name:
                    continue
                mc = by_name[mname]
                mpos = (mc.get('guest') or {}).get('position')
                if cpos and mpos and math.dist(cpos[:2], mpos[:2]) > 45.0:
                    continue
                recipients.append(mc)
                seen_names.add(mname)
        for c in recipients:
            cid = c.get('id')
            gname = (c.get('guest') or {}).get('name') or c.get('name')
            party = self._party_of(gname)
            synergy = 1.0
            if party:
                present = sum(1 for m in party.get('members', ()) if m in seen_names)
                if present >= 2:
                    synergy = min(1.36, 1.0 + 0.12 * (present - 1))
            self._grant_xp_and_credits(c, int(round(mob_info['xp'] * synergy)), int(round(mob_info['credits'] * synergy)))
            tref = str(int(cid)) if cid is not None else gname
            prec = self._ensure_player(gname)
            bonuses = factions_mod.passive_bonuses_for_player(prec)
            q = prec.get('active_quest')
            if q and q.get('kills', 0) < q.get('target', 3):
                q['kills'] += 1
            fq = prec.get('active_faction_quest')
            if isinstance(fq, dict) and not fq.get('is_hidden') and int(fq.get('progress', 0)) < int(fq.get('target', 3)):
                fq['progress'] = int(fq.get('progress', 0)) + 1
            for dq in list(prec.get('active_dynamic_quests') or ()):
                if not isinstance(dq, dict) or dq.get('completed'):
                    continue
                if dq.get('archetype') == 'cull_hunt' and str(dq.get('target_zone') or self.zone.zone_id).lower() == self.zone.zone_id:
                    st_dq = dq_mod.current_stage(dq)
                    if isinstance(dq.get('stages'), list):
                        if st_dq and st_dq.get('kind') == 'defeat_or_confront':
                            self._advance_dynamic_quest_stage(gname, c, dq, detail='Culled hostile camp target.')
                    else:
                        dq['progress'] = int(dq.get('progress') or 0) + 1
                        tgt_c = max(1, int(dq.get('target_count') or 4))
                        self._dirty_players.add(gname)
                        if dq['progress'] >= tgt_c:
                            self._complete_dynamic_quest(gname, c, dq, resolution='standard')
                        else:
                            self._sync_player_dynamic_journals(gname, guest_entry=c, notify=False)
            first_drop = int(prec.get('drops_received') or 0) == 0
            loot_mult = max(0.25, float(getattr(self.config, 'loot_drop_multiplier', 1.0) or 1.0))
            eff_rate = (0.55 + float(bonuses['drop_bonus'])) * loot_mult
            whole_drops = int(eff_rate)
            drop_count = whole_drops + (1 if self.rng.random() < (eff_rate - whole_drops) else 0)
            if first_drop and drop_count < 1:
                drop_count = 1
            drop_count = min(3, drop_count)
            for _ in range(drop_count):
                tpl, label = self.rng.choice(MOB_LOOT_TABLE)
                if not is_unique_item(tpl) and self._give_item_to_guest(tref, tpl):
                    prec['drops_received'] = int(prec.get('drops_received') or 0) + 1
                    self.mob_drops_granted += 1
                    self._say(f"[LOOT] {gname} recovered {label} from {camp['name']}!")
        self._save_players()
        if hasattr(self, 'conquest_mgr') and conquest_mod.is_contestable_zone(
            self.zone.zone_id, getattr(self.config, 'galaxy_mode', 'k1')
        )[0]:
            for c in recipients:
                cname = (c.get('guest') or {}).get('name') or c.get('name')
                if not cname:
                    continue
                cprec = self._ensure_player(cname)
                cfid = conquest_mod.player_primary_faction(cprec)
                if cfid:
                    cres = self.conquest_mgr.award_war_kill_pressure(self.zone.zone_id, cname, cfid)
                    if cres.get('flipped'):
                        self.broadcast_world_event(cres['message'])
                    break

    def _update_combat_and_spawns(self, net, dump, now, *, guest_actions=None):
        by_id = {x.get('id'): x for x in (dump.get('nearby') or []) if isinstance(x, dict) and x.get('id')}
        clients = net.get('clients') or []
        self._sync_guest_party_and_pvp(clients, now)
        self._poll_hostile_combat_barks(by_id, clients, now)
        living_guests = [
            c for c in clients
            if (c.get('guest') or {}).get('hp', 0) > 0
            and not (by_id.get((c.get('guest') or {}).get('id')) or {}).get('dead')
        ]

        hub_pt = self.districts.get('hub_plaza')
        if hub_pt and self._zone_is_safe():
            managed_ids = {m for camp in self.camps for m in camp['mobs']}
            for pat in self.patrols:
                if pat.get('mob_id'):
                    managed_ids.add(pat['mob_id'])
            if self.boss and self.boss.get('id'):
                managed_ids.add(self.boss['id'])
            if self.boss and self.boss.get('ward_guards'):
                managed_ids.update(self.boss['ward_guards'])
            if self.relic_rift and self.relic_rift.get('guards'):
                managed_ids.update(self.relic_rift['guards'].keys())
            for tr in self.trials.values():
                if tr.get('champion_id'):
                    managed_ids.add(tr['champion_id'])
            for hs in self.hidden_spawns.values():
                if hs.get('champion_id'):
                    managed_ids.add(hs['champion_id'])
            for sp in self.dq_spawns.values():
                for sk in ('champion_id', 'thief_id', 'vip_id', 'hostage_id', 'patron_id'):
                    if sp.get(sk):
                        managed_ids.add(int(sp[sk]))
                for arr_sk in ('suspect_ids', 'disputant_ids'):
                    for sid_v in (sp.get(arr_sk) or ()):
                        if sid_v:
                            managed_ids.add(int(sid_v))
            if self.zone_consignment_vendor and self.zone_consignment_vendor.get('id'):
                managed_ids.add(int(self.zone_consignment_vendor['id']))
            for pv in (self.zone_player_vendors or {}).values():
                if isinstance(pv, dict) and pv.get('id'):
                    managed_ids.add(int(pv['id']))
            if getattr(self, 'zone_conquest_beacon', None) and self.zone_conquest_beacon.get('id'):
                managed_ids.add(int(self.zone_conquest_beacon['id']))
            gar = getattr(self, 'zone_garrison', None) or {}
            managed_ids.update(int(pid) for pid in (gar.get('patrol_ids') or ()) if pid)
            gqm = gar.get('quartermaster')
            if isinstance(gqm, dict) and gqm.get('id'):
                managed_ids.add(int(gqm['id']))
            if hasattr(self, 'merc_mgr') and self.merc_mgr is not None:
                managed_ids.update(int(mid) for mid in self.merc_mgr.active_mercs.keys())
            ev_active = getattr(getattr(self, 'event_mgr', None), 'active_event', None)
            if isinstance(ev_active, dict):
                managed_ids.update(int(mid) for mid in (ev_active.get('mob_ids') or ()) if mid)
            if hasattr(self, 'holodeck_mgr') and self.holodeck_mgr is not None:
                managed_ids.update(self.holodeck_mgr.active_mob_ids())
            managed_ids.update(x for x in (self.leader_id, self.player_id) if x)
            pacify_radius = 65.0 if self.zone.kind in ('hq', 'sanctuary') else 24.0
            for cid_raw, obj in by_id.items():
                if (obj.get('type') == 'creature' and not obj.get('dead')
                        and cid_raw not in managed_ids
                        and (obj.get('hostile') or obj.get('faction') == 1)):
                    opos = obj.get('pos')
                    if isinstance(opos, (list, tuple)) and len(opos) >= 2 and math.hypot(float(opos[0]) - hub_pt[0], float(opos[1]) - hub_pt[1]) <= pacify_radius:
                        try:
                            self._sandbox_op('set_faction', int(cid_raw), 5)
                        except RuntimeError:
                            pass

        living_by_name = {
            ((c.get('guest') or {}).get('name') or c.get('name')): (c.get('guest') or {})
            for c in living_guests
            if ((c.get('guest') or {}).get('name') or c.get('name'))
        }

        def _has_nearby_living_party_ally(player_name: str, player_pos) -> bool:
            ops_mgr = getattr(self, 'ops_mgr', None)
            members = ()
            if ops_mgr is not None:
                ops = ops_mgr.ops_of(player_name)
                if ops is not None:
                    members = ops_mgr.members_of(ops)
            if not members:
                party = self._party_of(player_name)
                if party and party.get('members'):
                    members = party['members']
            for m in members:
                if not m or m == player_name or m not in living_by_name:
                    continue
                ally_g = living_by_name[m]
                apos = ally_g.get('position')
                if isinstance(player_pos, (list, tuple)) and len(player_pos) >= 2 and isinstance(apos, (list, tuple)) and len(apos) >= 2:
                    if math.dist(player_pos[:2], apos[:2]) <= 30.0:
                        return True
                else:
                    return True
            return False

        # Individual Medbay Evacuation: fallen guests respawn solo at their chosen district after 3s
        # (15s field-revive window when a living Party/Ops ally is nearby <=30m, paused while being revived).
        for c in clients:
            g = c.get('guest') or {}
            gid = g.get('id')
            cid = c.get('id')
            gname = g.get('name') or c.get('name')
            if not gid or not gname:
                continue
            prec = self._ensure_player(gname)
            prec.pop('downed_at', None)
            obj = by_id.get(gid)
            if hasattr(self, 'holodeck_mgr') and self.holodeck_mgr is not None and self.holodeck_mgr.is_participant(gname):
                g_dead = bool((obj and obj.get('dead')) or int(g.get('hp') or 0) <= 0)
                if g_dead or int(g.get('hp') or 0) <= 1:
                    self.holodeck_mgr.handle_participant_ko(self, gname, g, obj, now)
                continue
            self._record_guest_damage(gname, gid, g, obj, by_id, clients, now)
            is_dead = bool((obj and obj.get('dead')) or int(g.get('hp') or 0) <= 0)
            vpos = g.get('position') or (obj.get('pos') if isinstance(obj, dict) else None) or [0.0, 0.0, 0.0]
            drec = self._downed_players.get(gname)
            if is_dead and drec is None:
                evac_delay = 15.0 if _has_nearby_living_party_ally(gname, vpos) else 3.0
                drec = dict(at=now, gid=int(gid), paused_sec=0.0, last_ts=now, evac_delay=evac_delay)
                self._downed_players[gname] = drec
                craft_mod.apply_death_wear(self, gname, cid, delta=-10)
                if not self._is_in_sanctuary(gname, vpos, now):
                    vparty = self._party_of(gname)
                    valign = int(prec.get('alignment', 50))
                    vband = self._alignment_band(valign)
                    best_k, best_score, best_reason = None, (99, 24.01), 'pve'
                    for kc in living_guests:
                        kg = kc.get('guest') or {}
                        kname = kg.get('name') or kc.get('name')
                        if not kname or kname == gname:
                            continue
                        kparty = self._party_of(kname)
                        if vparty is not None and kparty is not None and vparty['id'] == kparty['id']:
                            continue
                        kpos = kg.get('position')
                        if not kpos or self._is_in_sanctuary(kname, kpos, now):
                            continue
                        kd = math.dist(vpos[:2], kpos[:2])
                        if kd > 24.0:
                            continue
                        kprec = self._ensure_player(kname)
                        kobj = by_id.get(kg.get('id')) or {}
                        ktarget = (kobj.get('attackTarget') == gid or kobj.get('target') == gid)
                        pvp_hostile, reason = self._is_pvp_pair_hostile(
                            prec,
                            kprec,
                            same_party=False,
                            in_sanctuary=False,
                            contestant_a=(self._is_beacon_contestant(gname, now) if hasattr(self, '_is_beacon_contestant') else False),
                            contestant_b=(self._is_beacon_contestant(kname, now) if hasattr(self, '_is_beacon_contestant') else False),
                        )
                        if pvp_hostile:
                            score = (0 if ktarget else 1, kd)
                            if score < best_score:
                                best_k, best_score = kc, score
                                best_reason = reason
                    if best_k is not None:
                        kg = best_k.get('guest') or {}
                        kname = kg.get('name') or best_k.get('name')
                        kprec = self._ensure_player(kname, mark_dirty=True)
                        kprec['pvp_kills'] = int(kprec.get('pvp_kills') or 0) + 1
                        prec['pvp_deaths'] = int(prec.get('pvp_deaths') or 0) + 1
                        self._dirty_players.add(gname)
                        kband = self._alignment_band(int(kprec.get('alignment', 50)))
                        vbounty = int(prec.get('bounty_credits') or 0)
                        if vbounty > 0:
                            prec['bounty_credits'] = 0
                            self._grant_xp_and_credits(best_k, 300, vbounty)
                            self._say(f"[BOUNTY CLAIMED] {kname} defeated outlaw {gname} and collected {vbounty} cr!")
                        else:
                            self._grant_xp_and_credits(best_k, 250, 75)
                            if best_reason in ('order_war', 'force_war'):
                                self._say(f"[FORCE WAR PVP] {kname} ({kband}) vanquished {gname} ({vband}) (+250 XP, +75 cr)!")
                            else:
                                kprec['bounty_credits'] = int(kprec.get('bounty_credits') or 0) + 150
                                self._say(f"[PVP KILL] {kname} struck down {gname}! Outlaw bounty on {kname}: {kprec['bounty_credits']} cr.")
                        self._save_players()
                        kfid = conquest_mod.player_primary_faction(kprec)
                        vfid = conquest_mod.player_primary_faction(prec)
                        if kfid and kfid == vfid:
                            cres_strike = factions_mod.record_censure_strike(kprec, kfid, 'allied_pvp_betrayal')
                            self._dirty_players.add(kname)
                            self._save_players()
                            self._say(
                                f"[CENSURE] {kname} attacked allied {conquest_mod.faction_short_name(kfid)} member {gname} "
                                f"(Strike {cres_strike['strikes']}/3 - {cres_strike['status'].upper()})!"
                            )
                        if hasattr(self, 'conquest_mgr') and conquest_mod.is_contestable_zone(
                            self.zone.zone_id, getattr(self.config, 'galaxy_mode', 'k1')
                        )[0]:
                            if kfid and kfid != vfid:
                                cres = self.conquest_mgr.award_war_kill_pressure(
                                    self.zone.zone_id,
                                    kname,
                                    kfid,
                                    base_pressure=conquest_mod.WAR_KILL_BASE_PRESSURE * 2.0,
                                )
                                if cres.get('flipped'):
                                    conquest_mod.sync_zone_conquest_garrison(self, force_respawn=True)
                                    self.broadcast_world_event(cres['message'])
                        continue
                hit = self._last_combat_hit.get(gname)
                delay_s = int(evac_delay)
                if hit and (now - float(hit['at'])) <= 15.0:
                    recap = f"{hit['attacker']} (-{hit['dmg']} HP) in {hit['zone']}"
                    prec['last_death_recap'] = recap
                    self._dirty_players.add(gname)
                    self._save_players()
                    self._say(f"[DEATH RECAP] {gname} was defeated by {recap} — medical evac in {delay_s}s...")
                else:
                    self._say(f"[DOWNED] {gname} fell in combat — medical evac in {delay_s}s...")
            elif not is_dead and drec is not None:
                # Keep countdown active if C++ hostUpdateGuests respawns a decayed corpse at 1 HP in-place
                respawned_in_place = (int(gid) != int(drec['gid'])) or (int(g.get('hp') or 0) <= 1)
                if not respawned_in_place:
                    self._downed_players.pop(gname, None)
                    continue
            drec = self._downed_players.get(gname)
            if drec is None:
                continue
            being_revived = bool(g.get('beingRevived'))
            dt_tick = max(0.0, now - float(drec.get('last_ts', now)))
            drec['last_ts'] = now
            if being_revived:
                drec['paused_sec'] = float(drec.get('paused_sec', 0.0)) + dt_tick
                continue
            evac_delay = 15.0 if _has_nearby_living_party_ally(gname, vpos) else 3.0
            drec['evac_delay'] = evac_delay
            elapsed_active = (now - float(drec['at'])) - float(drec.get('paused_sec', 0.0))
            if elapsed_active >= evac_delay:
                self._downed_players.pop(gname, None)
                dname = prec.get('district') or 'hub_plaza'
                dpt = self.districts.get(dname) or self.districts.get('hub_plaza') or (0.0, 0.0, 0.0)
                tref = str(int(cid)) if cid is not None else gname
                try:
                    self._sandbox_op(
                        'revive', tref,
                        f'{float(dpt[0]):.2f}', f'{float(dpt[1]):.2f}', f'{float(dpt[2]):.2f}', 100,
                    )
                    self._medbay_grace_until[gname] = now + 15.0
                    fee_note = ''
                    pen_pct = max(0, min(50, int(getattr(self.config, 'death_credit_penalty_pct', 0) or 0)))
                    if pen_pct > 0:
                        try:
                            inv_res = self._sandbox_op('inventory', tref)
                            cur_cr = max(0, int((inv_res or {}).get('credits') or 0))
                            fee = int(round(cur_cr * pen_pct / 100.0))
                            if fee > 0:
                                self._sandbox_op('grant', tref, 0, -fee, '-')
                                fee_note = f' (-{fee} cr medical fee)'
                        except RuntimeError:
                            pass
                    try:
                        self._sandbox_op('pvp', 'sanctuary', tref, 1)
                        self._sandbox_op('pvp', 'grace', tref, 15)
                        self._sandbox_op('pvp', 'peace', tref)
                        self._synced_sanctuary[gname] = True
                    except RuntimeError:
                        pass
                    self._say(f"[MEDBAY] {gname} evacuated and revived at {dname} (15s sanctuary grace){fee_note}.")
                except RuntimeError:
                    pass

        # 1. Monitor camps (per-slot periodic respawns + 8m anti-spawn-camp deferral)
        for camp in self.camps:
            dead_ids = []
            for mid, minfo in camp['mobs'].items():
                obj = by_id.get(mid)
                if obj is None or obj.get('dead'):
                    dead_ids.append(mid)
            for mid in dead_ids:
                minfo = camp['mobs'].pop(mid)
                slot_pos = camp['anchor']
                for slot in camp.get('slots') or ():
                    if slot.get('mob_id') == mid:
                        slot['mob_id'] = None
                        slot['respawn_at'] = now + float(self.config.camp_respawn_sec)
                        slot['defer_count'] = 0
                        slot_pos = slot['pos']
                        break
                near = [
                    c for c in living_guests
                    if math.dist(((c.get('guest') or {}).get('position') or slot_pos)[:2], slot_pos[:2]) <= 45.0
                ]
                self._on_mob_killed(camp, minfo, near, living_guests)
                if hasattr(self, 'bounty_mgr') and self.bounty_mgr is not None:
                    for nc in (near or living_guests):
                        nname = (nc.get('guest') or {}).get('name') or nc.get('name')
                        if nname:
                            self.bounty_mgr.record_progress(self, nname, 'cull', 1)
                if not camp['mobs']:
                    camp['respawn_at'] = now + float(self.config.camp_respawn_sec)
        self._respawn_due_camps(now, living_guests=living_guests)

        # 1b. Monitor periodic wandering patrols
        for pat in self.patrols:
            pmid = pat.get('mob_id')
            if pmid is None:
                continue
            obj = by_id.get(pmid)
            if obj is None or obj.get('dead'):
                pat['mob_id'] = None
                pat['respawn_at'] = now + float(self.config.patrol_respawn_sec)
                pat['defer_count'] = 0
                wps = pat.get('waypoints') or ((0.0, 0.0, 0.0),)
                ref_pos = (obj.get('pos') if isinstance(obj, dict) and obj.get('pos') else wps[pat['wp_idx'] % len(wps)])
                near = [
                    c for c in living_guests
                    if math.dist(((c.get('guest') or {}).get('position') or ref_pos)[:2], ref_pos[:2]) <= 45.0
                ]
                self._on_mob_killed(
                    dict(name=pat['name']),
                    dict(xp=pat['xp'], credits=pat['credits']),
                    near,
                    living_guests,
                )
        self._respawn_due_patrols(now, living_guests=living_guests)
        self._tick_patrols(now, by_id)
        self._maintain_ambient_and_hq_npcs(now, by_id)
        self._poll_force_combos(living_guests, by_id, now, guest_actions=guest_actions)
        self._tick_relic_rift(now, clients, by_id)
        if self.flashpoint is not None:
            self.flashpoint.tick(by_id, clients, now)

        # 2. Monitor personal Jedi/Sith Trial champions & Hidden Quest champions (+ orphan/timeout cleanup)
        connected_names = {
            str((c.get('guest') or {}).get('name') or c.get('name') or '')
            for c in clients
        }
        for gname in list(self.trials):
            tr = self.trials[gname]
            obj = by_id.get(tr['champion_id'])
            if obj is None or obj.get('dead'):
                del self.trials[gname]
                guest = self._find_guest_by_name(clients, gname)
                if guest:
                    self._complete_trial(guest, tr)
                continue
            if gname in connected_names:
                tr['missing_since'] = None
            else:
                if tr.get('missing_since') is None:
                    tr['missing_since'] = now
                if now - float(tr['missing_since']) >= 15.0:
                    self._despawn_personal_champion(gname)
                    continue
            if tr.get('spawned_at') and now - float(tr['spawned_at']) >= 300.0:
                self._despawn_personal_champion(gname)

        for gname in list(self.hidden_spawns):
            hs = self.hidden_spawns[gname]
            obj = by_id.get(hs['champion_id'])
            if obj is None or obj.get('dead'):
                del self.hidden_spawns[gname]
                guest = self._find_guest_by_name(clients, gname)
                if guest:
                    self._complete_hidden_quest(guest, hs)
                continue
            stale = False
            if gname in connected_names:
                hs['missing_since'] = None
            else:
                if hs.get('missing_since') is None:
                    hs['missing_since'] = now
                if now - float(hs['missing_since']) >= 15.0:
                    stale = True
            if hs.get('spawned_at') and now - float(hs['spawned_at']) >= 300.0:
                stale = True
            if stale:
                self._despawn_personal_champion(gname)
                prec_h = self.players.get(gname)
                if isinstance(prec_h, dict):
                    fq_h = prec_h.get('active_faction_quest')
                    if isinstance(fq_h, dict) and fq_h.get('is_hidden'):
                        prec_h['active_faction_quest'] = None
                        self._dirty_players.add(gname)
                        self._save_players()

        for qid, sp in list(self.dq_spawns.items()):
            champ_id = int(sp.get('champion_id') or sp.get('thief_id') or 0)
            if not champ_id:
                continue
            obj = by_id.get(champ_id)
            if obj is None or obj.get('dead'):
                self.dq_spawns.pop(qid, None)
                owner = str(sp.get('owner') or '').strip()
                ordered_clients = list(clients)
                if owner:
                    ordered_clients.sort(
                        key=lambda oc: 0 if ((oc.get('guest') or {}).get('name') or oc.get('name')) == owner else 1
                    )
                for c in ordered_clients:
                    gn = (c.get('guest') or {}).get('name') or c.get('name')
                    if not gn:
                        continue
                    if owner and not self._same_dq_party(owner, gn):
                        continue
                    target_owner = owner or gn
                    prec_dq = self._ensure_player(target_owner)
                    qm = next((x for x in (prec_dq.get('active_dynamic_quests') or []) if str(x.get('qid') or x.get('id') or '') == qid and not x.get('completed')), None)
                    if qm is not None:
                        owner_guest = self._find_guest_by_name(ordered_clients, target_owner) or c
                        was_completed = False
                        if isinstance(qm.get('stages'), list):
                            _, was_completed = self._advance_dynamic_quest_stage(target_owner, owner_guest, qm, detail='Defeated target.')
                        else:
                            was_completed = bool(self._complete_dynamic_quest(target_owner, owner_guest, qm, resolution='standard'))
                        if was_completed and owner:
                            for ac in ordered_clients:
                                aname = (ac.get('guest') or {}).get('name') or ac.get('name')
                                if not aname or aname == target_owner or not self._same_dq_party(target_owner, aname):
                                    continue
                                self._grant_xp_and_credits(ac, 150, 75)
                                self._say_to_player(aname, ac, f"[CONTRACT ASSIST] Helped {target_owner} finish '{qm.get('title')}': +150 XP, +75 cr!")
                        break

        # 3. Monitor 4-phase Percentage Raid World Boss (multi-factor HP pool, zero 100%-reset cheese)
        if self.boss and not self.boss.get('flashpoint_managed'):
            bid = self.boss['id']
            if bid is None:
                if now >= self.boss['dead_until']:
                    self._spawn_world_boss(player_count=max(1, len(clients)))
            else:
                bobj = by_id.get(bid)
                if bobj is None or bobj.get('dead'):
                    self.boss['id'] = None
                    self.boss['dead_until'] = now + float(self.config.boss_respawn_sec)
                    self.boss_kills += 1
                    raid_heroes = list(living_guests or clients)
                    raid_names = {((c.get('guest') or {}).get('name') or c.get('name')) for c in raid_heroes}
                    last_wb = None
                    for c in raid_heroes:
                        cname = (c.get('guest') or {}).get('name') or c.get('name')
                        party = self._party_of(cname)
                        ops = self.ops_mgr.ops_of(cname) if hasattr(self, 'ops_mgr') else None
                        synergy = 1.0
                        present = 1
                        if party:
                            present = max(present, sum(1 for m in party.get('members', ()) if m in raid_names))
                        if ops:
                            present = max(present, sum(1 for m in self.ops_mgr.members_of(ops) if m in raid_names))
                        if present >= 2:
                            synergy = min(1.36, 1.0 + 0.12 * (present - 1))
                        self._grant_xp_and_credits(
                            c, int(round(self.boss['xp'] * synergy)), int(round(self.boss['credits'] * synergy)),
                        )
                        last_wb = raids_mod.award_world_boss_rewards(self, c, cname, rng=self.rng)
                        if hasattr(self, 'bounty_mgr') and self.bounty_mgr is not None and cname:
                            self.bounty_mgr.record_progress(self, cname, 'elite', 1)
                    self._save_players()
                    lbl = last_wb['label'] if last_wb else 'Chassis & Schematic'
                    tr_lbl = last_wb['trophy'] if last_wb else 'Trophy'
                    self._say(f"[WORLD BOSS SLAIN] {self.boss['name']} defeated! Heroes looted: {lbl}, {tr_lbl} & Schematic!")
                    if hasattr(self, 'merc_mgr') and self.merc_mgr is not None:
                        self.merc_mgr.on_boss_slain(self, self.boss['name'], raid_heroes, now=now)
                else:
                    hp = int(bobj.get('hp') or 0)
                    mhp = max(self.boss['maxhp'], int(bobj.get('maxhp') or 1))
                    self.boss['maxhp'] = mhp
                    if self.boss.get('ward_active'):
                        prev_hp = int(self.boss.get('ward_last_hp') or self.boss.get('ward_hp_floor') or hp)
                        if hp < prev_hp:
                            raw_dmg = prev_hp - hp
                            # Force Ward mitigates 80% of non-combo damage until shattered by 2-player Force Combo
                            allowed_dmg = max(1, int(round(raw_dmg * 0.20)))
                            mitigated_hp = max(1, prev_hp - allowed_dmg)
                            if mitigated_hp > hp:
                                self._clamp_boss_ward_hp(bid, mitigated_hp)
                                hp = mitigated_hp
                        self.boss['ward_last_hp'] = hp
                    cur_players = max(len(living_guests), len(clients))
                    if (
                        self.boss['phase'] == self.boss['total_phases']
                        and cur_players > max(2, int(self.boss.get('scaled_players') or 1))
                    ):
                        new_extra = min(2.5, 1.0 + 0.25 * max(0, cur_players - 2))
                        base_mhp = int(self.boss.get('base_maxhp') or mhp)
                        new_mhp = max(mhp, int(round(base_mhp * new_extra)))
                        if new_mhp > mhp:
                            try:
                                res_scale = self._sandbox_op('tune_npc', int(bid), int(new_mhp), '-', 'raid_boss', '-', '-')
                                if isinstance(res_scale, dict) and int(res_scale.get('maxhp') or 0) > 0:
                                    new_mhp = int(res_scale['maxhp'])
                            except RuntimeError:
                                pass
                            self.boss['maxhp'] = new_mhp
                            self.boss['scaled_players'] = cur_players
                            mhp = new_mhp
                            self._say(f"[WORLD BOSS] {self.boss['name']} surges to {new_mhp} HP to match {cur_players} heroes!")
                    frac_map = {4: 0.75, 3: 0.50, 2: 0.25}
                    while self.boss['phase'] in frac_map and hp <= max(15, int(mhp * frac_map[self.boss['phase']])):
                        self.boss['phase'] -= 1
                        phase_num = self.boss['total_phases'] - self.boss['phase'] + 1
                        if self.config.boss_force_ward and self.boss['phase'] == 3 and not self.boss.get('ward_triggered'):
                            self.boss['ward_triggered'] = True
                            self.boss['ward_active'] = True
                            self.boss['ward_hp_floor'] = hp
                            self.boss['ward_last_hp'] = hp
                            ward_guards = set()
                            for wg_idx, wgtpl in enumerate(('g_assaultdroid01', 'g_sithtroop01')):
                                wgpos = self._safe_point(
                                    (self.boss['anchor'][0] + (2.4 if wg_idx == 0 else -2.4),
                                     self.boss['anchor'][1] - 2.0,
                                     self.boss['anchor'][2]),
                                    clearance=0.75,
                                )
                                wres = self._spawn_hostile_creature(wgtpl, wgpos, tier='mob')
                                if wres:
                                    ward_guards.add(wres[0])
                            self.boss['ward_guards'] = ward_guards
                            try:
                                self._sandbox_op('vfx', 1011, int(bid))
                            except RuntimeError:
                                pass
                            self._say(
                                f"[BOSS FORCE WARD!] {self.boss['name']} raises an impenetrable Force Ward — "
                                f"shatter it with a 2-Player Force/Tech Combo or Ion/Sonic/Thermal Grenades!"
                            )
                            self._send_npc_bark(
                                int(bid),
                                self.boss.get('tpl'),
                                hp_ratio=0.5,
                                tier='raid_boss',
                                custom_text='The Force Ward shields me — shatter it if you can!',
                                sound_entry=25,
                                style=2,
                                duration=4.5,
                            )
                        try:
                            self.host.cmd(f'vfx 1011 {int(bid)} - 4.0')
                        except RuntimeError:
                            pass
                        try:
                            self._sandbox_op('tune_npc', int(bid), '-', 120, 'raid_boss', '-', '-')
                        except RuntimeError:
                            pass
                        add_count = 2 if self.boss['phase'] == 1 else 1
                        for a_idx in range(add_count):
                            self._spawn_hostile_creature(
                                self.boss['add_tpl'],
                                (self.boss['anchor'][0] + 2.5 + a_idx * 1.5, self.boss['anchor'][1] - 2.0, self.boss['anchor'][2]),
                                tier='mob',
                            )
                        pct = int(round(frac_map.get(self.boss['phase'] + 1, 0.25) * 100))
                        self._say(
                            f"[WORLD BOSS] {self.boss['name']} enters Phase {phase_num}/{self.boss['total_phases']} "
                            f"({pct}% HP) and summons reinforcements!"
                        )

    def _cleanup_liv_m99aa_npcs(self, nearby):
        if self.zone.zone_id != 'liv_m99aa':
            return
        guest_names = {
            str(n or '').strip().lower()
            for n in getattr(self, '_active_guest_names', ())
        }
        protected_ids = {self.leader_id, self.player_id}
        protected_ids.update(
            int(r['id']) for r in self.hub_legends.values() if isinstance(r, dict) and r.get('id')
        )
        protected_ids.update(
            int(b['id']) for b in self.roaming_bots.values() if isinstance(b, dict) and b.get('id')
        )
        if self.zone_consignment_vendor and self.zone_consignment_vendor.get('id'):
            protected_ids.add(int(self.zone_consignment_vendor['id']))
        protected_ids.update(
            int(pv['id']) for pv in (self.zone_player_vendors or {}).values()
            if isinstance(pv, dict) and pv.get('id')
        )
        for obj in nearby or ():
            if not isinstance(obj, dict) or obj.get('type') != 'creature':
                continue
            oid = int(obj.get('id') or 0)
            if oid <= 0 or oid in protected_ids:
                continue
            otag = str(obj.get('tag') or '').lower()
            otpl = str(obj.get('resref') or obj.get('tpl') or '').lower()
            oname = str(obj.get('name') or '').lower()
            if oname in guest_names:
                continue
            if otag.startswith('yav47') or otpl.startswith('yav47') or 'suvam' in oname:
                try:
                    self._sandbox_op('remove_object', oid)
                except RuntimeError:
                    pass
