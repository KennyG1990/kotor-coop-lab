"""Dedicated Real-Time Galaxy Sandbox Server Core, AI Fallback Ping & MMO Economy.

Runs on top of `play/fork/host/engine.exe --dedicated --coop-no-pause` so the
server owns all combat, XP, credits, quest progression, respawning monster camps,
5-phase raid World Bosses, Level-8 Jedi Order / Sith Academy trials, static-unique
stripping, and randomized respawning container loot.

IMPORTANT (--dedicated rule): `Game::Screen::Conversation` on `--dedicated`
broadcasts the conversation GUI to EVERY connected player (`coopdedicated.cpp`).
All NPC dialogue, quests, and trial prompts therefore run in 100% real time via
creature clicks (`talkRequests`) + Co-Op Chat (`coopchat` / `coopsay`) — never
calling `talkopen` on the dedicated host.
"""
from dataclasses import asdict, dataclass, field
import base64
import hashlib
import json
import math
import os
from pathlib import Path
import random
import re
import threading
import time

from . import (
    backend,
    diagnostics as diag_mod,
    dynamic_quests as dq_mod,
    engine as eng_mod,
    factions as factions_mod,
    flashpoint as flashpoint_mod,
    games as games_mod,
    jedi,
    locker as locker_mod,
    mmo_comlink as comlink_mod,
    mmo_crafting as craft_mod,
    mmo_economy as econ_mod,
    mmo_raids as raids_mod,
    mmo_social as social_mod,
    mmo_vendors as vendors_mod,
    openrouter_setup,
    sandbox as sandbox_mod,
    settings_page,
)

MODEL_SLUG_RE = re.compile(r'^[A-Za-z0-9_.:-]+/[A-Za-z0-9_.:-]+$')
DEFAULT_PROJECT_GAME_ID = '00000000-0000-4000-8000-000000000001'
D20_LEVEL_THRESHOLDS = tuple(lvl * (lvl - 1) * 500 for lvl in range(1, 21))
D20_K2_LEVEL_THRESHOLDS = tuple(lvl * (lvl - 1) * 500 for lvl in range(1, 51))

# Static high-tier uniques stripped from containers and restricted to 5-player World Boss drops.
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

# Randomized world chest loot (never drops raid-only uniques).
CHEST_LOOT_TABLE = (
    ('g_i_medeqpmnt01', 'Medpac'),
    ('g_i_medeqpmnt04', 'Advanced Medpac'),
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

# KotOR II native chest loot & starter kits (verified in games/k2/chitin.key)
K2_CHEST_LOOT_TABLE = (
    ('g_i_medeqpmnt01', 'Medpac'),
    ('g_i_medeqpmnt04', 'Advanced Medpac'),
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

# Proficiency-legal D20 starter loadouts provisioned automatically on server arrival.
STARTER_KITS = {
    'soldier': (
        'g_a_class6001', 'g_w_rptnblstr01', 'g_w_vbroswrd04',
        'g_w_fraggren01', 'g_w_iongren01', 'g_i_medeqpmnt01', 'g_i_frarmbnds05',
    ),
    'scout': (
        'g_a_class5001', 'g_w_dsrptrfl001', 'g_w_sonicrfl01',
        'g_w_stungren01', 'g_w_sonicgren01', 'g_i_medeqpmnt01', 'g_i_frarmbnds01',
    ),
    'scoundrel': (
        'g_a_class4001', 'g_w_dsrptpstl001', 'g_w_sonicpstl01',
        'g_w_iongren01', 'g_w_cryobgren001', 'g_i_medeqpmnt01', 'g_i_frarmbnds01',
    ),
}

K2_STARTER_KITS = {
    'soldier': ('a_light_01', 'w_melee_01', 'w_blaste_01', 'g_w_fraggren01', 'g_w_iongren01', 'g_i_medeqpmnt01'),
    'scout': ('a_light_01', 'w_blaste_01', 'w_melee_01', 'g_w_stungren01', 'g_w_sonicgren01', 'g_i_medeqpmnt01'),
    'scoundrel': ('g_a_clothes01', 'w_blaste_01', 'g_w_iongren01', 'g_i_medeqpmnt01'),
}

NONFORCE_STARTER_FEATS = {
    'soldier': (30, 29, 28, 84),     # RapidShot, PowerBlast, PowerAttack, Toughness
    'scout': (30, 31, 11, 84),       # RapidShot, SniperShot, Flurry, Toughness
    'scoundrel': (30, 31, 8, 84),    # RapidShot, SniperShot, CriticalStrike, Toughness
}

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
CLASS_ID_TO_KEY = {
    0: 'soldier',
    1: 'scout',
    2: 'scoundrel',
    3: 'guardian',
    4: 'consular',
    5: 'sentinel',
    9: 'tech_specialist',
    10: 'bounty_hunter',
    11: 'weapon_master',
    12: 'jedi_master',
    13: 'watchman',
    14: 'sith_marauder',
    15: 'sith_lord',
    16: 'sith_assassin',
    17: 'commando',
}
DISTRICT_ORDER = ('hub_plaza', 'frontier_camp', 'outpost_ridge')

# Randomized non-unique camp & wandering monster drops (`is_unique_item(tpl)` always False).
MOB_LOOT_TABLE = (
    ('g_w_blstrrfl001', 'Blaster Rifle'),
    ('g_w_blstrcrbn001', 'Blaster Carbine'),
    ('g_w_blstrpstl001', 'Blaster Pistol'),
    ('g_w_vbroswrd01', 'Vibrosword'),
    ('g_a_class4001', 'Combat Suit'),
    ('g_a_class5001', 'Heavy Combat Suit'),
    ('g_i_medeqpmnt04', 'Advanced Medpac'),
    ('g_i_frarmbnds01', 'Energy Shield'),
)

# Verified global templates from retail chitin.key (`templates.bif`).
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
    'tar_m05aa': ('Sewer Alpha Terentatek', 'g_rancor01', 'c_rakghoul', 1700, 950),
    'manm27aa': ('Sith Base Commander', 'g_sithcomm01', 'g_darkjedi01', 1850, 1050),
    'kas_m24aa': ('Shadowlands Terentatek', 'g_rancor01', 'g_kinrath02', 1900, 1100),
    '303nar': ("Visquis's Exchange Enforcer", 'g_darkjedi01', 'g_assaultdroid01', 1950, 1150),
    '401dxn': ('Elder Dxun Zakkeg', 'c_boma01', 'c_cannok01', 2200, 1350),
    '402dxn': ('Mandalorian Arena Champion', 'c_boma01', 'c_cannok01', 2400, 1450),
    '501ond': ('Iziz Royal Sith Inquisitor', 'g_darkjedi005', 'g_sithtroop01', 2350, 1400),
}
DEFAULT_BOSS = ('Apex Rancor Titan', 'g_rancor01', 'g_assaultdroid01', 1600, 900)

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

# Force Resonance Combo spell classifications (matching reone SpellType IDs)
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


@dataclass
class SandboxServerConfig:
    server_name: str = 'KotOR: Unscripted Galaxy Server'
    port: int = 27016
    max_players: int = 16
    password: str = ''
    galaxy_mode: str = 'k1'
    zone_id: str = sandbox_mod.DEFAULT_HUB_ZONE_ID
    bot_count: int = 4
    xp_multiplier: float = 1.0
    jedi_unlock_level: int = 8
    camp_respawn_sec: int = 90
    chest_respawn_sec: int = 240
    boss_respawn_sec: int = 600
    patrol_respawn_sec: int = 120
    npc_respawn_sec: int = 60
    boss_hp_multiplier: float = 5.0
    boss_force_ward: bool = True
    rift_hold_sec: int = 45
    enemy_scaling_per_player: float = 0.0
    enemy_hp_multiplier: float = 1.0
    enemy_damage_multiplier: float = 1.0
    boss_damage_multiplier: float = 1.0
    credit_multiplier: float = 1.0
    loot_drop_multiplier: float = 1.0
    vendor_price_multiplier: float = 1.0
    vendor_commission_pct: int = 5
    vendor_npc_buyer_window_sec: int = 1800
    vendor_npc_daily_cap_items: int = 6
    vendor_npc_daily_cap_credits: int = 5000
    starting_level: int = 1
    starting_credits: int = 500
    death_credit_penalty_pct: int = 0
    pvp_enabled: bool = False
    motd: str = ''
    rcon_port: int = 0
    save_slot: int = 1000
    public_host: str = ''
    idle_shard_ttl_sec: int = 180
    day_night_cycle_sec: float = 1200.0
    initial_world_hour: float = 10.0
    npc_barks_enabled: bool = True
    authoritative_vault: bool = True
    shard_port_span: int = 16
    single_port_mux: bool = False
    enforce_raid_level_gate: bool = True
    enforce_raid_attunement: bool = True
    auto_update_enabled: bool = False
    auto_report_crashes: bool = False
    github_repo: str = 'KennyG1990/kotor-unscripted'
    github_branch: str = 'main'
    github_remote_url: str = ''
    update_check_interval_sec: float = 120.0
    ai_provider: str = 'openrouter'
    primary_model: str = openrouter_setup.MODELS[0][0]
    fallback_models: list = field(default_factory=lambda: [
        'google/gemini-2.5-flash',
        'deepseek/deepseek-chat-v3.1',
    ])
    temperature: float = 0.7
    usd_hour_cap: float = 1.0

    def clean(self):
        self.server_name = ' '.join(str(self.server_name or 'KotOR Galaxy Server').split())[:48] or 'KotOR Galaxy Server'
        self.port = max(1024, min(65535, int(self.port)))
        self.max_players = max(1, min(16, int(self.max_players)))
        self.password = str(self.password or '').strip()[:32]
        self.galaxy_mode = sandbox_mod.normalize_galaxy_mode(self.galaxy_mode)
        zid = str(self.zone_id or sandbox_mod.DEFAULT_HUB_ZONE_ID).strip().lower()
        if zid not in sandbox_mod.ZONE_BY_ID:
            zid = '301nar' if self.galaxy_mode == 'k2' else sandbox_mod.DEFAULT_HUB_ZONE_ID
        else:
            zspec = sandbox_mod.ZONE_BY_ID[zid]
            if self.galaxy_mode == 'k2' and zspec.game_id != 'k2':
                zid = '301nar'
            elif self.galaxy_mode == 'k1' and zspec.game_id != 'k1':
                zid = sandbox_mod.DEFAULT_HUB_ZONE_ID
        self.zone_id = zid
        self.bot_count = max(0, min(8, int(self.bot_count)))
        self.xp_multiplier = round(max(0.25, min(5.0, float(self.xp_multiplier))), 2)
        max_unlock_lvl = 50 if self.galaxy_mode in ('k2', 'combined') else 20
        self.jedi_unlock_level = max(1, min(max_unlock_lvl, int(self.jedi_unlock_level)))
        self.camp_respawn_sec = max(15, min(3600, int(self.camp_respawn_sec)))
        self.chest_respawn_sec = max(20, min(3600, int(self.chest_respawn_sec)))
        self.boss_respawn_sec = max(30, min(7200, int(self.boss_respawn_sec)))
        self.patrol_respawn_sec = max(15, min(3600, int(self.patrol_respawn_sec)))
        self.npc_respawn_sec = max(10, min(3600, int(self.npc_respawn_sec)))
        self.boss_hp_multiplier = round(max(2.0, min(12.0, float(self.boss_hp_multiplier))), 2)
        self.boss_force_ward = bool(self.boss_force_ward)
        self.rift_hold_sec = max(5, min(300, int(self.rift_hold_sec)))
        self.enemy_scaling_per_player = round(max(0.0, min(2.0, float(self.enemy_scaling_per_player))), 2)
        self.enemy_hp_multiplier = round(max(0.25, min(10.0, float(self.enemy_hp_multiplier))), 2)
        self.enemy_damage_multiplier = round(max(0.25, min(5.0, float(self.enemy_damage_multiplier))), 2)
        self.boss_damage_multiplier = round(max(0.25, min(5.0, float(self.boss_damage_multiplier))), 2)
        self.credit_multiplier = round(max(0.25, min(10.0, float(self.credit_multiplier))), 2)
        self.loot_drop_multiplier = round(max(0.25, min(5.0, float(self.loot_drop_multiplier))), 2)
        self.vendor_price_multiplier = round(max(0.25, min(5.0, float(self.vendor_price_multiplier))), 2)
        self.vendor_commission_pct = max(0, min(25, int(self.vendor_commission_pct)))
        self.vendor_npc_buyer_window_sec = max(0, min(86400, int(self.vendor_npc_buyer_window_sec)))
        self.vendor_npc_daily_cap_items = max(0, min(50, int(self.vendor_npc_daily_cap_items)))
        self.vendor_npc_daily_cap_credits = max(0, min(100000, int(self.vendor_npc_daily_cap_credits)))
        max_lvl = 50 if self.galaxy_mode in ('k2', 'combined') else 20
        self.starting_level = max(1, min(max_lvl, int(self.starting_level)))
        self.starting_credits = max(0, min(100000, int(self.starting_credits)))
        self.death_credit_penalty_pct = max(0, min(50, int(self.death_credit_penalty_pct)))
        self.pvp_enabled = bool(self.pvp_enabled)
        self.motd = ' '.join(str(self.motd or '').split())[:160]
        raw_rcon = int(self.rcon_port or 0)
        self.rcon_port = 0 if raw_rcon <= 0 else max(1024, min(65535, raw_rcon))
        slot = int(self.save_slot)
        self.save_slot = 1000 if slot in (0, 1) else max(2, min(999999, slot))
        self.public_host = str(self.public_host or '').strip()[:120]
        self.idle_shard_ttl_sec = max(30, min(3600, int(self.idle_shard_ttl_sec)))
        self.day_night_cycle_sec = round(max(10.0, min(86400.0, float(self.day_night_cycle_sec))), 1)
        hr = float(self.initial_world_hour) % 24.0
        self.initial_world_hour = round(hr, 2)
        self.npc_barks_enabled = bool(self.npc_barks_enabled)
        self.authoritative_vault = bool(self.authoritative_vault)
        self.shard_port_span = max(2, min(64, int(self.shard_port_span)))
        self.single_port_mux = bool(self.single_port_mux)
        self.enforce_raid_level_gate = bool(self.enforce_raid_level_gate)
        self.enforce_raid_attunement = bool(self.enforce_raid_attunement)
        self.auto_update_enabled = bool(self.auto_update_enabled)
        self.auto_report_crashes = bool(self.auto_report_crashes)
        self.github_repo = str(self.github_repo or 'KennyG1990/kotor-unscripted').strip()[:120]
        self.github_branch = str(self.github_branch or 'main').strip()[:80]
        self.github_remote_url = str(self.github_remote_url or '').strip()[:260]
        self.update_check_interval_sec = round(max(10.0, min(86400.0, float(self.update_check_interval_sec))), 1)
        prov = str(self.ai_provider or 'openrouter').strip().lower()
        self.ai_provider = prov if prov in ('openrouter', 'player2') else 'openrouter'
        pm = str(self.primary_model or '').strip()
        self.primary_model = pm if MODEL_SLUG_RE.fullmatch(pm) else openrouter_setup.MODELS[0][0]
        raw_fb = self.fallback_models
        if isinstance(raw_fb, str):
            raw_fb = [x.strip() for x in raw_fb.split(',')]
        cleaned_fb = []
        for item in raw_fb or ():
            slug = str(item or '').strip()
            if slug and MODEL_SLUG_RE.fullmatch(slug) and slug != self.primary_model and slug not in cleaned_fb:
                cleaned_fb.append(slug)
        self.fallback_models = cleaned_fb[:5]
        self.temperature = round(max(0.0, min(1.5, float(self.temperature))), 2)
        self.usd_hour_cap = round(max(0.05, min(50.0, float(self.usd_hour_cap))), 2)
        return self


SERVER_PRESETS: dict[str, dict] = {
    'standard': dict(
        xp_multiplier=1.0,
        credit_multiplier=1.0,
        loot_drop_multiplier=1.0,
        vendor_price_multiplier=1.0,
        enemy_scaling_per_player=0.0,
        enemy_hp_multiplier=1.0,
        enemy_damage_multiplier=1.0,
        boss_hp_multiplier=5.0,
        boss_damage_multiplier=1.0,
        death_credit_penalty_pct=0,
        pvp_enabled=False,
        enforce_raid_attunement=True,
    ),
    'hardcore': dict(
        xp_multiplier=1.0,
        credit_multiplier=0.85,
        loot_drop_multiplier=1.0,
        vendor_price_multiplier=1.25,
        enemy_scaling_per_player=0.35,
        enemy_hp_multiplier=1.75,
        enemy_damage_multiplier=1.5,
        boss_hp_multiplier=7.5,
        boss_damage_multiplier=1.5,
        death_credit_penalty_pct=10,
        pvp_enabled=True,
        enforce_raid_attunement=True,
    ),
    'fast-progression': dict(
        xp_multiplier=2.5,
        credit_multiplier=2.0,
        loot_drop_multiplier=2.0,
        vendor_price_multiplier=0.75,
        enemy_scaling_per_player=0.0,
        enemy_hp_multiplier=1.0,
        enemy_damage_multiplier=1.0,
        boss_hp_multiplier=4.0,
        boss_damage_multiplier=1.0,
        death_credit_penalty_pct=0,
        pvp_enabled=False,
        enforce_raid_attunement=False,
    ),
    'raid-night': dict(
        xp_multiplier=1.5,
        credit_multiplier=1.5,
        loot_drop_multiplier=2.5,
        vendor_price_multiplier=1.0,
        enemy_scaling_per_player=0.5,
        enemy_hp_multiplier=1.5,
        enemy_damage_multiplier=1.25,
        boss_hp_multiplier=8.5,
        boss_damage_multiplier=1.5,
        death_credit_penalty_pct=0,
        pvp_enabled=False,
        enforce_raid_attunement=False,
    ),
}


def apply_server_preset(cfg: SandboxServerConfig, preset_name: str) -> SandboxServerConfig:
    """Apply a named Conan-style gameplay preset (`standard`, `hardcore`, `fast-progression`, `raid-night`)."""
    key = str(preset_name or '').strip().lower()
    if key not in SERVER_PRESETS:
        raise ValueError(f"Unknown server preset {preset_name!r}; expected one of: {', '.join(sorted(SERVER_PRESETS))}.")
    for field_name, val in SERVER_PRESETS[key].items():
        setattr(cfg, field_name, val)
    return cfg.clean()


def server_config_path(root):
    server_dir, _, _ = diag_mod.resolve_sandbox_server_dir(root)
    preferred = server_dir / 'server-config.json'
    if preferred.is_file():
        return preferred
    legacy = Path(root) / 'local' / 'sandbox-server' / 'server-config.json'
    if legacy.is_file() and preferred != legacy:
        return legacy
    return preferred


def save_server_config(root, config: SandboxServerConfig):
    cfg = config.clean()
    server_dir, _, _ = diag_mod.resolve_sandbox_server_dir(root)
    path = server_dir / 'server-config.json'
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(asdict(cfg), indent=2) + '\n', encoding='utf-8')
    return cfg, path


def load_server_config(root) -> SandboxServerConfig:
    path = server_config_path(root)
    if path.is_file():
        try:
            raw = json.loads(path.read_text(encoding='utf-8'))
            if isinstance(raw, dict):
                known = {k: v for k, v in raw.items() if k in SandboxServerConfig.__dataclass_fields__}
                return SandboxServerConfig(**known).clean()
        except (OSError, ValueError, TypeError):
            pass
    return SandboxServerConfig(galaxy_mode=games_mod.default_mmo_galaxy_mode(root)).clean()


def _project_game_client_id(root):
    try:
        raw = json.loads((Path(root) / 'player2-game.json').read_text(encoding='utf-8'))
        gid = str(raw.get('game_client_id') or '').strip()
        if gid:
            return gid
    except (OSError, ValueError):
        pass
    return DEFAULT_PROJECT_GAME_ID


def _resolve_openrouter_key(root, explicit_key=''):
    key = str(explicit_key or '').strip()
    if key:
        return key
    env_key = str(os.environ.get('OPENROUTER_API_KEY') or '').strip()
    if env_key:
        return env_key
    try:
        via = locker_mod.route('openrouter', root)
        if via and via.key:
            return via.key
    except Exception:
        pass
    kept_key, _ = backend.openrouter_choice(root)
    return kept_key


class SandboxAiRouter:
    """Routes dedicated server NPC queries & ping checks across OpenRouter (with fallbacks) or Player2."""

    def __init__(self, root, config: SandboxServerConfig, *, explicit_key='', client_factory=None):
        self.root = Path(root)
        self.config = config.clean()
        self.explicit_key = str(explicit_key or '').strip()
        if client_factory is None:
            from .player2 import Player2Client
            self.client_factory = Player2Client
        else:
            self.client_factory = client_factory
        self.game_client_id = _project_game_client_id(self.root)

    def _call_structured(self, messages, name, schema, check, *, max_tokens=220, wait=15):
        from .player2 import Player2Error
        if self.config.ai_provider == 'player2':
            client = self.client_factory(self.game_client_id, route=backend.player2_route(), root=self.root)
            out = client._structured_call(
                messages, name, schema, 'sandbox', check,
                temperature=self.config.temperature, max_tokens=max_tokens,
                failed='Player2 server AI call failed.', wait=wait,
            )
            used = getattr(client, 'last_model', None) or 'player2/app-default'
            return out, used, False

        key = _resolve_openrouter_key(self.root, self.explicit_key)
        if not key:
            raise Player2Error('No OpenRouter API key configured (set OPENROUTER_API_KEY or save key in Locker).')
        models_to_try = [self.config.primary_model] + [
            m for m in self.config.fallback_models if m != self.config.primary_model
        ]
        last_err = None
        for idx, model_slug in enumerate(models_to_try):
            route = backend.openrouter_route(
                key, model_slug, usd_hour_cap=self.config.usd_hour_cap, root=str(self.root)
            )
            client = self.client_factory(self.game_client_id, route=route, root=self.root)
            try:
                out = client._structured_call(
                    messages, name, schema, 'sandbox', check,
                    temperature=self.config.temperature, max_tokens=max_tokens,
                    failed=f'OpenRouter model {model_slug} failed.', wait=wait,
                )
                return out, (getattr(client, 'last_model', None) or model_slug), idx > 0
            except Player2Error as err:
                last_err = err
                if err.status in (401, 402, 'no_key'):
                    raise
                continue
        raise last_err or Player2Error('All OpenRouter server models failed.')

    def ping(self):
        """Perform a live AI round-trip (trying fallbacks on OpenRouter errors) and measure latency."""
        began = time.monotonic()
        schema = dict(
            type='object',
            additionalProperties=False,
            properties=dict(
                connected=dict(type='boolean'),
                greeting=dict(type='string', minLength=3, maxLength=140),
            ),
            required=['connected', 'greeting'],
        )
        messages = [
            dict(role='system', content='You are the KotOR Galaxy Server responder. Reply strictly in JSON.'),
            dict(role='user', content='Ping check: set connected=true and a short in-universe greeting.'),
        ]
        try:
            res, model_used, fallback_used = self._call_structured(
                messages,
                'sandbox_server_ping',
                schema,
                lambda v: dict(connected=bool(v['connected']), greeting=str(v['greeting']).strip()),
                max_tokens=100,
                wait=12,
            )
            latency_ms = max(1, int(round((time.monotonic() - began) * 1000)))
            fb_note = ' (via fallback)' if fallback_used else ''
            return dict(
                ok=True,
                provider=self.config.ai_provider,
                model_used=model_used,
                fallback_used=fallback_used,
                latency_ms=latency_ms,
                greeting=res['greeting'],
                message=f"Yep, connected! {self.config.ai_provider} ({model_used}){fb_note} replied in {latency_ms} ms.",
            )
        except Exception as err:
            return dict(
                ok=False,
                provider=self.config.ai_provider,
                model_used='',
                fallback_used=False,
                latency_ms=max(1, int(round((time.monotonic() - began) * 1000))),
                error=str(err),
                message=f'AI ping failed: {err}',
            )

    def generate_npc_interaction(self, npc_role, player_name, player_level, player_rank, speech, zone_label):
        """Return bounded NPC speech + optional quest contract, with deterministic offline fallback."""
        fallback = dict(
            reply=(
                f"{zone_label} stays restless, {player_name} ({player_rank}, Lv {player_level}). "
                f"Check '!factions', take '!quest', or chase '!jedi' / '!sith' at Lv {self.config.jedi_unlock_level}."
            ),
            quest_kind='hunt_camp' if ('bounty' in str(npc_role) or 'officer' in str(npc_role)) else 'none',
            quest_title='Thin the Perimeter Hostiles' if ('bounty' in str(npc_role) or 'officer' in str(npc_role)) else '',
            target_count=3 if ('bounty' in str(npc_role) or 'officer' in str(npc_role)) else 0,
        )
        schema = dict(
            type='object',
            additionalProperties=False,
            properties=dict(
                reply=dict(type='string', minLength=8, maxLength=220),
                quest_kind=dict(type='string', enum=['none', 'hunt_camp', 'slay_champion']),
                quest_title=dict(type='string', maxLength=64),
                target_count=dict(type='integer', minimum=0, maximum=8),
            ),
            required=['reply', 'quest_kind', 'quest_title', 'target_count'],
        )
        sys_prompt = (
            f"You are NPC ({npc_role}) on {zone_label} in Star Wars KotOR Real-Time MMO Server. "
            f"Addressing {player_name} (Rank: {player_rank}, Level {player_level}; Jedi/Sith unlock is Lv {self.config.jedi_unlock_level}). "
            f"Reply in 1-2 crisp in-universe sentences. Only assign quest_kind 'hunt_camp' or 'slay_champion' if asked for work."
        )
        try:
            out, _, _ = self._call_structured(
                [dict(role='system', content=sys_prompt), dict(role='user', content=str(speech or 'Any work around here?')[:200])],
                'sandbox_npc_chat',
                schema,
                lambda v: dict(
                    reply=' '.join(str(v['reply']).split())[:220],
                    quest_kind=v['quest_kind'],
                    quest_title=' '.join(str(v['quest_title']).split())[:64],
                    target_count=int(v['target_count']),
                ),
                max_tokens=180,
                wait=10,
            )
            return out
        except Exception:
            return fallback


def ping_ai_backend(root, config_payload=None, *, explicit_key='', client_factory=None):
    cfg = load_server_config(root)
    if isinstance(config_payload, dict):
        for field_name in (
            'ai_provider', 'primary_model', 'fallback_models', 'temperature', 'usd_hour_cap',
        ):
            if field_name in config_payload:
                setattr(cfg, field_name, config_payload[field_name])
        cfg, _ = save_server_config(root, cfg)
    router = SandboxAiRouter(root, cfg, explicit_key=explicit_key, client_factory=client_factory)
    return router.ping()


def d20_level_from_xp(xp, *, max_level: int = 20):
    xp_val = max(0, int(xp or 0))
    cap = max(1, min(50, int(max_level or 20)))
    level = 1
    for idx, req in enumerate(D20_K2_LEVEL_THRESHOLDS[:cap], 1):
        if xp_val >= req:
            level = idx
    return level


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


class SandboxServerDaemon:
    """Authoritative MMO world simulator driving `--dedicated` real-time sandbox instances."""

    # Placeables.2da appearances verified against test-install/data/2da.bif
    PLC_COMP_PANEL = 23      # PLC_CompPnl (1.69m x 0.40m x 1.44m tech console)
    PLC_FOOTLOCKER = 39      # PLC_FootLker (0.60m x 1.20m x 0.40m med/supply chest)
    PLC_INFO_TERMINAL = 53   # PLC_InfoTerm (0.80m x 0.49m x 1.55m slim transit kiosk)
    PLC_RAKATAN_HOLO = 133   # PLC_RakatHol (1.00m x 1.00m x 0.50m wilderness rift relic)
    _SAFE_ZONE_STORY_AMBUSHER_TAGS = frozenset({
        'trooper1', 'droid1', 'droid2', 'calonord', 'darthbandon',
    })

    def __init__(self, root, host, server_dir, config: SandboxServerConfig, *,
                 ai_router=None, seed=None, transfer_callback=None, broadcast_callback=None,
                 shared_players_lock=None, game_dir=None):
        self.root = Path(root)
        self.game_dir = Path(game_dir) if game_dir is not None else (self.root / 'test-install')
        self.host = host
        self.server_dir = Path(server_dir)
        self.server_dir.mkdir(parents=True, exist_ok=True)
        self.config = config.clean()
        self.zone = sandbox_mod.ZONE_BY_ID[self.config.zone_id]
        self.rng = random.Random(seed)
        self.ai_router = ai_router or SandboxAiRouter(self.root, self.config)
        self.transfer_callback = transfer_callback
        self.broadcast_callback = broadcast_callback
        self.shared_players_lock = shared_players_lock

        self.leader_id = None
        self.player_id = None
        self.last_give_error = ''
        self.anchors = []
        self.districts = {}       # district_name -> (x, y, z)
        self.hub_legends = {}     # tag -> dict(id, role, name, tag, talkRequests)
        self.roaming_bots = {}    # tag -> dict(...)
        self.container_timers = {}
        self.containers_stripped = 0
        self.containers_seeded = 0
        self.mob_drops_granted = 0
        self.travels_completed = 0

        self.camps = []           # list of dict(name, xp, credits, templates, anchor, mobs={id: dict}, slots=[...], respawn_at)
        self.patrols = []         # periodic wandering hostile patrol squads
        self.boss = None          # dict(name, tpl, add_tpl, xp, credits, anchor, id, phase, total_phases, maxhp, dead_until)
        self.boss_kills = 0
        self.relic_rift = None
        self.rifts_captured = 0
        self._force_primers = {}
        self._seen_cast_keys = {}
        self.force_combos_triggered = 0
        self.wards_shattered = 0
        self.trials = {}          # client_name -> dict(side, champion_id, champion_name, spawned_at, missing_since)
        self.hidden_spawns = {}   # client_name -> dict(faction_id, champion_id, champion_name, spawned_at, missing_since)
        self.seen_chat_window = []
        self.players = self._load_players()
        self._active_guest_names = set()
        self._dirty_players = set()
        self._recently_evicted = {}
        self._unstuck_cd = {}
        self._rest_cd = {}
        self._rally_cd = {}
        self.parties = {}          # party_id -> dict(id=int, leader=str, members=[str, ...])
        self.party_invites = {}    # invitee_name -> party_id
        self._next_party_id = 1
        self._medbay_grace_until = {}
        self._synced_party = {}
        self._synced_align = {}
        self._synced_sanctuary = {}
        self._synced_ffa = {}
        self._synced_order = {}
        self._synced_align_pvp = {}
        self._synced_phase = {}
        self._tech_cd = {}
        self.last_bot_move = 0.0
        self.last_patrol_move = 0.0
        self.last_npc_check = 0.0
        self.last_status_write = 0.0
        self._autoskip_active = False
        self._downed_players = {}
        self.world_hour = float(self.config.initial_world_hour)
        self._world_clock_synced_at = time.monotonic()
        self._npc_bark_cd = {}
        self._last_shard_bark_at = 0.0
        self._npc_barks_sent = 0
        self.terminals = {}       # role -> dict(id, tag, name, pos)
        self._pending_menus = {}  # clientId -> list[callable]
        self._last_hud_sent = {}  # clientId -> (hash, monotonic_ts)
        self._last_vault_sync = 0.0
        self.flashpoint = None
        self._zone_has_default_hostiles = False
        self._removed_story_ids = set()
        self._sealed_transit_cd = {}
        self.quest_broker = None
        self.board_offers = []
        self.dq_spawns = {}
        self.zone_consignment_vendor = None
        self.zone_player_vendors = {}
        self.trade_mgr = econ_mod.TradeManager()
        self.guild_mgr = social_mod.GuildManager(self.server_dir, lock=self.shared_players_lock)
        self.ops_mgr = raids_mod.OpsGroupManager(self.server_dir, lock=self.shared_players_lock)
        self.shard_key = self.config.zone_id
        self.whisper_mgr = social_mod.WhisperManager()
        self.vendor_mgr = vendors_mod.VendorManager(self.server_dir, lock=self.shared_players_lock)
        self.craft_mgr = craft_mod.CraftingManager(self.server_dir, lock=self.shared_players_lock)
        self.zone_consignment_vendor = None
        self.zone_player_vendors = {}
        self.zone_craft_nodes = {}
        self.zone_workbench = None
        self._last_vendor_tick = 0.0
        self._vendor_walkable_pts = []
        self._vendor_occupied_hub = []
        self._prev_guest_hp = {}
        self._last_combat_hit = {}
        self.menus_opened = 0
        self.interactions_handled = 0
        self.events = []

    def _sandbox_op(self, op, *args):
        cmd_str = 'coopsandbox ' + ' '.join(str(a) for a in (op, *args))
        res = self.host.cmd(cmd_str)
        out_lines = (res or {}).get('output') or []
        if out_lines:
            try:
                parsed = json.loads(out_lines[-1])
                if isinstance(parsed, dict):
                    return parsed
            except (ValueError, TypeError):
                pass
        return {'ok': bool((res or {}).get('ok', True))}

    def _safe_point(self, pos, clearance=0.85):
        px, py, pz = float(pos[0]), float(pos[1]), float(pos[2])
        try:
            res = self._sandbox_op('safe_point', f'{px:.2f}', f'{py:.2f}', f'{pz:.2f}', f'{float(clearance):.2f}')
            if isinstance(res, dict) and res.get('ok') and 'x' in res and 'y' in res and 'z' in res:
                return (float(res['x']), float(res['y']), float(res['z']))
        except RuntimeError:
            pass
        return (px, py, pz)

    def _despawn_personal_champion(self, gname):
        for store in (self.trials, self.hidden_spawns):
            rec = store.pop(gname, None)
            if rec and rec.get('champion_id'):
                try:
                    self._sandbox_op('kill', int(rec['champion_id']))
                except RuntimeError:
                    pass

    def _evict_player(self, gname):
        if not gname:
            return
        partner = self.trade_mgr.clear_player(gname)
        if partner:
            self._say(f"[TRADE] Trade between {gname} and {partner} cancelled (player left zone).")
        self.whisper_mgr.clear_player(gname)
        self._prev_guest_hp.pop(gname, None)
        self._last_combat_hit.pop(gname, None)
        self._despawn_personal_champion(gname)
        self._leave_party_by_name(gname, silent=True, evicting=True)
        if hasattr(self, 'ops_mgr'):
            self.ops_mgr.prune_player(gname)
        self.party_invites.pop(gname, None)
        self._medbay_grace_until.pop(gname, None)
        self._synced_party.pop(gname, None)
        self._synced_align.pop(gname, None)
        self._synced_sanctuary.pop(gname, None)
        self._synced_ffa.pop(gname, None)
        self._synced_order.pop(gname, None)
        self._synced_align_pvp.pop(gname, None)
        self._synced_phase.pop(gname, None)
        self._tech_cd.pop(gname, None)
        self._active_guest_names.discard(gname)
        self._dirty_players.discard(gname)
        self._recently_evicted[gname] = time.monotonic() + 5.0
        self.players.pop(gname, None)
        self._downed_players.pop(gname, None)

    def sync_vault_snapshots(self, filter_name: str = '', *, clients=None) -> int:
        """Export authoritative `GuestCharacter` binary + `owner_token` from C++ into `players.json`."""
        now_sync = time.monotonic()
        if filter_name:
            allowed_low = {str(filter_name).strip().lower()}
        else:
            cur_clients = clients
            if cur_clients is None:
                try:
                    cur_clients = (self.host.state('netstatus') or {}).get('clients') or ()
                except RuntimeError:
                    cur_clients = ()
            allowed_low = {
                str((c.get('guest') or {}).get('name') or c.get('name') or '').strip().lower()
                for c in (cur_clients or ())
                if ((c.get('guest') or {}).get('name') or c.get('name'))
            }
            if not allowed_low:
                return 0
        try:
            args = [filter_name] if filter_name else []
            res = self._sandbox_op('vault_export', *args)
        except Exception:
            return 0
        entries = (res or {}).get('players') or ()
        updated_names = []
        for item in entries:
            if not isinstance(item, dict):
                continue
            pname = str(item.get('name') or '').strip()
            tok = str(item.get('token') or '').strip()
            b64 = str(item.get('b64') or '').strip()
            if not pname or not b64 or pname.lower() not in allowed_low:
                continue
            if not filter_name and now_sync < float(self._recently_evicted.get(pname, 0.0)):
                continue
            prec = self._ensure_player(pname, mark_dirty=True)
            if tok and tok != '0':
                prec['owner_token'] = tok
            prec['vault_b64'] = b64
            updated_names.append(pname)
        if updated_names:
            self._last_vault_sync = time.monotonic()
            self._save_players(names=updated_names)
        return len(updated_names)

    def import_player_vault(self, name: str) -> bool:
        """Seed a player's persisted authoritative vault snapshot into C++ before they connect."""
        prec = self._ensure_player(name, refresh_from_disk=True)
        tok = str(prec.get('owner_token') or '').strip()
        b64 = str(prec.get('vault_b64') or '').strip()
        if not tok or tok == '0' or not b64:
            return False
        try:
            res = self._sandbox_op('vault_import', name, tok, b64)
            return bool((res or {}).get('ok', True))
        except Exception:
            return False

        else:
            return False

    def _ebon_hawk_zone_id(self):
        return sandbox_mod.EBON_HAWK_ZONE_ID

    def _latest_clients(self):
        try:
            net = self.host.state('netstatus')
            return list((net or {}).get('clients') or ())
        except Exception:
            return []

    def _unstuck_to_hub(self, speaker: str, guest_entry: dict) -> bool:
        dpt = self._safe_point(self.districts.get('hub_plaza') or (0.0, 0.0, 0.0), clearance=0.75)
        cid = guest_entry.get('id') if isinstance(guest_entry, dict) else None
        tref = str(int(cid)) if cid is not None else speaker
        self._move_guest(tref, dpt)
        prec = self._ensure_player(speaker, mark_dirty=True)
        prec['district'] = 'hub_plaza'
        self._dirty_players.add(speaker)
        self._save_players()
        self._say(f"[UNSTUCK] {speaker} returned cleanly to hub_plaza.")
        return True

    def send_remote_menu(self, client_ref, spec: dict, actions: list) -> bool:
        """Validate `ModMenuSpec` invariants (`settings_page._validate_spec`) and push to guest HUD."""
        clean_spec = dict(spec)
        clean_spec['button'] = settings_page._clip_utf8(clean_spec.get('button') or 'Menu', 24).strip() or 'Menu'
        clean_spec['title'] = settings_page._clip_utf8(clean_spec.get('title') or 'Menu', 40).strip() or 'Menu'
        clean_spec['back'] = settings_page._clip_utf8(clean_spec.get('back') or 'Close', 16).strip() or 'Close'
        clean_spec['text'] = settings_page._wrap_desc(str(clean_spec.get('text') or '').splitlines() or [''])
        clean_spec['rows'] = [
            settings_page._clip_utf8(r, 64).strip() or '-'
            for r in (clean_spec.get('rows') or ())[:5]
        ]
        settings_page._validate_spec(clean_spec)
        payload = json.dumps(clean_spec, separators=(',', ':'), ensure_ascii=True).encode('utf-8')
        b64 = base64.b64encode(payload).decode('ascii')
        try:
            key = int(client_ref)
        except (TypeError, ValueError):
            key = str(client_ref)
        self._pending_menus[key] = list(actions or ())
        try:
            res = self._sandbox_op('send_menu', client_ref, b64)
            ok = bool((res or {}).get('ok', True))
            if ok:
                self.menus_opened += 1
            return ok
        except Exception as err:
            self.last_give_error = f'send_menu {client_ref}: {err}'
            return False

    def redirect_guest(self, client_or_name, target_addr):
        gname = None
        try:
            net = self.host.state('netstatus')
            for c in (net or {}).get('clients') or ():
                if str(c.get('id')) == str(client_or_name) or str((c.get('guest') or {}).get('name') or c.get('name') or '').lower() == str(client_or_name).lower():
                    gname = (c.get('guest') or {}).get('name') or c.get('name')
                    if isinstance(c.get('id'), int):
                        self._pending_menus.pop(int(c['id']), None)
                        self._last_hud_sent.pop(int(c['id']), None)
                    break
        except Exception:
            pass
        if gname is None and str(client_or_name) in self.players:
            gname = str(client_or_name)
        if gname:
            self.sync_vault_snapshots(filter_name=gname)
            self._dirty_players.add(gname)
            had_hidden = gname in self.hidden_spawns
            prec = self.players.get(gname)
            if isinstance(prec, dict):
                fq = prec.get('active_faction_quest')
                if isinstance(fq, dict) and (fq.get('is_hidden') or had_hidden):
                    prec['active_faction_quest'] = None
            self._save_players(names=[gname])
        try:
            res = self._sandbox_op('redirect', client_or_name, target_addr)
            ok = bool(res.get('ok', True))
            if ok and gname:
                self._evict_player(gname)
            return ok
        except RuntimeError as err:
            self.last_give_error = str(err)
            return False

    def _players_path(self):
        return self.server_dir / 'players.json'

    def _players_backup_path(self):
        return self.server_dir / 'players.json.bak'

    @staticmethod
    def _read_json_dict(path: Path):
        if not path.is_file():
            return None
        try:
            data = json.loads(path.read_text(encoding='utf-8'))
            return data if isinstance(data, dict) else None
        except (OSError, ValueError):
            return None

    def _load_players(self):
        p = self._players_path()
        bak = self._players_backup_path()
        lock = self.shared_players_lock
        if lock is not None:
            lock.acquire()
        try:
            data = self._read_json_dict(p)
            if data is not None:
                return data
            bdata = self._read_json_dict(bak)
            if bdata is not None:
                try:
                    self.events.append('[VAULT] Recovered character vaults from players.json.bak after corrupt primary file.')
                    self.events = self.events[-20:]
                except Exception:
                    pass
                return bdata
            return {}
        finally:
            if lock is not None:
                lock.release()

    def _save_players(self, names=None):
        p = self._players_path()
        bak = self._players_backup_path()
        lock = self.shared_players_lock
        if lock is not None:
            lock.acquire()
        tmp_path = None
        bak_tmp = None
        try:
            p.parent.mkdir(parents=True, exist_ok=True)
            primary_existing = self._read_json_dict(p)
            if primary_existing is not None:
                existing = primary_existing
            else:
                if p.is_file():
                    try:
                        raw_bytes = p.read_bytes()
                        if raw_bytes.strip():
                            corrupt_path = p.with_name(f'players.json.corrupt.{int(time.time())}')
                            if not corrupt_path.exists():
                                corrupt_path.write_bytes(raw_bytes)
                    except OSError:
                        pass
                backup_existing = self._read_json_dict(bak)
                existing = backup_existing if backup_existing is not None else {}
            merged = dict(existing)
            target_names = set(names) if names is not None else (set(self._dirty_players) | set(self._active_guest_names))
            for pname in target_names:
                if pname in self.players:
                    merged[pname] = self.players[pname]
            payload = json.dumps(merged, indent=2)
            nonce = f'{os.getpid()}.{threading.get_ident()}'
            if primary_existing is not None:
                bak_tmp = p.with_name(f'players.json.bak.{nonce}.tmp')
                with bak_tmp.open('w', encoding='utf-8') as bf:
                    bf.write(json.dumps(primary_existing, indent=2))
                    bf.flush()
                    os.fsync(bf.fileno())
                os.replace(bak_tmp, bak)
                bak_tmp = None
            tmp_path = p.with_name(f'players.json.{nonce}.tmp')
            with tmp_path.open('w', encoding='utf-8') as f:
                f.write(payload)
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp_path, p)
            tmp_path = None
            if names is None:
                self._dirty_players.clear()
        finally:
            for orphan in (tmp_path, bak_tmp):
                if orphan is not None:
                    try:
                        orphan.unlink(missing_ok=True)
                    except OSError:
                        pass
            if lock is not None:
                lock.release()

    def _say(self, text):
        clean = ' '.join(str(text or '').split())[:180]
        if not clean:
            return
        self.events.append(clean)
        self.events = self.events[-20:]
        try:
            self.host.cmd(f'coopsay {clean}')
        except RuntimeError:
            pass

    def _say_combat(self, text):
        clean = ' '.join(str(text or '').split())[:174]
        if not clean:
            return
        self.events.append(clean)
        self.events = self.events[-20:]
        try:
            self.host.cmd(f'coopsay [#C] {clean}')
        except RuntimeError:
            pass

    def _ship_instance_for(self, pname: str, *, refresh_owner: bool = False) -> dict:
        party = self._party_of(pname)
        if party:
            pid = int(party['id'])
            owner = str(party.get('leader') or pname).strip() or pname
            if refresh_owner:
                prec = self._ensure_player(pname, refresh_from_disk=True)
                saved_leader = str(prec.get('party_leader') or '').strip()
                if int(prec.get('party_id') or 0) == pid and saved_leader:
                    owner = saved_leader
                    party['leader'] = saved_leader
        else:
            prec = self._ensure_player(pname, refresh_from_disk=refresh_owner)
            saved_pid = int(prec.get('party_id') or 0)
            if saved_pid > 0:
                pid = saved_pid
                owner = str(prec.get('party_leader') or '').strip() or pname
            else:
                pid = 0
                owner = pname
        mode = 'party' if pid > 0 else 'solo'
        is_captain = (mode == 'solo') or (owner.lower() == str(pname or '').strip().lower())
        phase_id = sandbox_mod.ebon_hawk_phase_id(party_id=pid, player_name=owner)
        owner_prec = self._ensure_player(owner, refresh_from_disk=refresh_owner)
        ship_planet = str(owner_prec.get('ship_planet') or '').strip().lower()
        sp_spec = sandbox_mod.ZONE_BY_ID.get(ship_planet)
        if sp_spec is None or (
            ship_planet not in sandbox_mod.PLANET_SPACEPORT.values()
            and sp_spec.kind not in ('flashpoint', 'raid')
        ):
            ship_planet = 'manm26aa'
        return dict(
            mode=mode,
            owner=owner,
            party_id=pid,
            phase_id=int(phase_id),
            is_captain=is_captain,
            ship_planet=ship_planet,
        )

    def expect_player_phase(self, player_name: str, phase_id: int) -> bool:
        try:
            self._sandbox_op('phase', 'expect', str(player_name), int(phase_id))
            return True
        except RuntimeError:
            return False

    def _say_to_ship(self, speaker: str, text: str):
        clean = ' '.join(str(text or '').split())[:180]
        if not clean:
            return
        if self.zone.zone_id != sandbox_mod.EBON_HAWK_ZONE_ID:
            self._say(clean)
            return
        self.events.append(clean)
        self.events = self.events[-20:]
        sinfo = self._ship_instance_for(speaker)
        try:
            self._sandbox_op('say_phase', int(sinfo['phase_id']), clean)
        except RuntimeError:
            pass

    def _say_to_player(self, speaker: str, guest_entry, text: str):
        clean = ' '.join(str(text or '').split())[:180]
        if not clean:
            return
        if self.zone.zone_id != sandbox_mod.EBON_HAWK_ZONE_ID:
            self._say(clean)
            return
        self.events.append(clean)
        self.events = self.events[-20:]
        cid = guest_entry.get('id') if isinstance(guest_entry, dict) else None
        tref = str(int(cid)) if cid is not None else speaker
        try:
            self._sandbox_op('say_to', tref, clean)
        except RuntimeError:
            sinfo = self._ship_instance_for(speaker)
            try:
                self._sandbox_op('say_phase', int(sinfo['phase_id']), clean)
            except RuntimeError:
                pass

    def _say_private(self, speaker: str, guest_entry, text: str):
        clean = ' '.join(str(text or '').split())[:180]
        if not clean:
            return
        cid = guest_entry.get('id') if isinstance(guest_entry, dict) else None
        tref = str(int(cid)) if cid is not None else speaker
        try:
            self._sandbox_op('say_to', tref, clean)
        except RuntimeError:
            self._say_to_player(speaker, guest_entry, clean)

    def _ensure_player(self, name, *, refresh_from_disk=False, mark_dirty=False):
        rec = None if refresh_from_disk else self.players.get(name)
        if rec is None:
            disk = self._load_players()
            if name in disk and isinstance(disk[name], dict):
                rec = disk[name]
                self.players[name] = rec
        if rec is None:
            rec = dict(
                name=name,
                class_key='',
                district='',
                starter_kit_granted=False,
                granted_kits=[],
                granted_items=[],
                drops_received=0,
                faction='freelancer',
                rank='Spacer',
                awakened=False,
                affiliations=[],
                reputation={},
                faction_ranks={},
                unlocked_perks=[],
                hidden_completed=[],
                active_faction_quest=None,
                xp_granted=0,
                credits_granted=0,
                quests_completed=0,
                active_quest=None,
                last_level=1,
                alignment=50,
                pvp_ffa=False,
                pvp_align=False,
                pvp_kills=0,
                pvp_deaths=0,
                bounty_credits=0,
                owner_token='',
                vault_b64='',
                flashpoint_clears=0,
                uniques_earned=[],
                nonforce_spec='',
                starter_feats_granted=False,
                ship_planet='manm26aa',
                party_id=0,
                party_leader='',
                origin_chosen=False,
                starting_zone='',
                active_dynamic_quests=[],
                dynamic_quests_completed=0,
                influence=0,
                npc_opinions={},
                bank_credits=0,
                bank_items=[],
                guild_tag='',
                last_death_recap='',
                raid_attunements=[],
                raid_trophies=[],
                raid_titles=[],
                fp_enclave_mastery=False,
                raid_clears=0,
            )
            self.players[name] = rec
            self._dirty_players.add(name)
        else:
            rec.setdefault('granted_items', [])
            rec.setdefault('raid_attunements', [])
            rec.setdefault('raid_trophies', [])
            rec.setdefault('raid_titles', [])
            rec.setdefault('fp_enclave_mastery', False)
            rec.setdefault('raid_clears', 0)
            rec.setdefault('affiliations', [])
            rec.setdefault('reputation', {})
            rec.setdefault('faction_ranks', {})
            rec.setdefault('unlocked_perks', [])
            rec.setdefault('hidden_completed', [])
            rec.setdefault('active_faction_quest', None)
            rec.setdefault('alignment', 50)
            rec.setdefault('pvp_ffa', False)
            rec.setdefault('pvp_align', False)
            rec.setdefault('pvp_kills', 0)
            rec.setdefault('pvp_deaths', 0)
            rec.setdefault('bounty_credits', 0)
            rec.setdefault('owner_token', '')
            rec.setdefault('vault_b64', '')
            rec.setdefault('flashpoint_clears', 0)
            rec.setdefault('uniques_earned', [])
            rec.setdefault('nonforce_spec', '')
            rec.setdefault('starter_feats_granted', False)
            rec.setdefault('ship_planet', 'manm26aa')
            rec.setdefault('party_id', 0)
            rec.setdefault('party_leader', '')
            rec.setdefault('origin_chosen', False)
            rec.setdefault('starting_zone', '')
            rec.setdefault('active_dynamic_quests', [])
            rec.setdefault('dynamic_quests_completed', 0)
            rec.setdefault('influence', 0)
            rec.setdefault('npc_opinions', {})
            rec.setdefault('bank_credits', 0)
            rec.setdefault('bank_items', [])
            rec.setdefault('guild_tag', '')
            rec.setdefault('last_death_recap', '')
        if mark_dirty:
            self._dirty_players.add(name)
        return rec

    @staticmethod
    def _alignment_band(val: int) -> str:
        aval = int(val)
        if aval >= 65:
            return 'Light'
        if aval <= 35:
            return 'Dark'
        return 'Neutral'

    @staticmethod
    def _pvp_order_of(prec: dict) -> str:
        affs = set((prec or {}).get('affiliations') or ())
        if 'jedi_order' in affs:
            return 'jedi'
        if 'sith_academy' in affs:
            return 'sith'
        return 'none'

    @classmethod
    def _is_pvp_pair_hostile(cls, prec_a: dict, prec_b: dict, *, same_party: bool = False, in_sanctuary: bool = False):
        if same_party or in_sanctuary:
            return (False, 'safe')
        oa = cls._pvp_order_of(prec_a)
        ob = cls._pvp_order_of(prec_b)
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
        return self._zone_is_safe()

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

            if self.zone.zone_id == sandbox_mod.EBON_HAWK_ZONE_ID:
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

            ffa = bool(prec.get('pvp_ffa', False))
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
                self._say(
                    f"[TRADE] {p1} ({o1['credits']}cr, {sum(o1['items'].values())} items, ok={o1['confirmed']}) "
                    f"<-> {p2} ({o2['credits']}cr, {sum(o2['items'].values())} items, ok={o2['confirmed']})"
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
            if self.zone.zone_id == sandbox_mod.EBON_HAWK_ZONE_ID:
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
            if self.zone.zone_id == sandbox_mod.EBON_HAWK_ZONE_ID:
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
            if self.zone.zone_id == sandbox_mod.EBON_HAWK_ZONE_ID:
                self._sync_guest_party_and_pvp(clients, time.monotonic(), force_names=tuple(party['members']))
            self._say(f"[PARTY] {speaker} joined Party #{pid} ({', '.join(party['members'])})!")
            return party

        if sub == 'leave':
            prev_party = self._party_of(speaker)
            prev_members = list(prev_party['members']) if prev_party else []
            prev_dest = (
                self._ship_instance_for(prev_party['leader'])['ship_planet']
                if (prev_party and self.zone.zone_id == sandbox_mod.EBON_HAWK_ZONE_ID)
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
                if self.zone.zone_id == sandbox_mod.EBON_HAWK_ZONE_ID:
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
                if self.zone.zone_id == sandbox_mod.EBON_HAWK_ZONE_ID
                else ''
            )
            self._leave_party_by_name(target_member, clients=clients, silent=True)
            if prev_dest:
                mp = self._ensure_player(target_member, mark_dirty=True)
                mp['ship_planet'] = prev_dest
                self._save_players()
            if self.zone.zone_id == sandbox_mod.EBON_HAWK_ZONE_ID:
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
            try:
                self._sandbox_op('pvp', 'ffa', tref, 0)
                self._synced_ffa[speaker] = False
            except RuntimeError:
                pass
            self._save_players()
            self._say(f"[PVP] {speaker} disabled FFA PvP flag (Sworn Jedi vs Sith still fight; unaffiliated PvE stays safe unless '!pvp align on').")
            return False
        gpos = (guest_entry.get('guest') or {}).get('position') or [0.0, 0.0, 0.0]
        sanc = self._is_in_sanctuary(speaker, gpos, now)
        band = self._alignment_band(int(prec.get('alignment', 50)))
        order_now = self._pvp_order_of(prec)
        align_pvp = bool(prec.get('pvp_align', False))
        self._say(
            f"[PVP STATUS] {speaker}: {'Sanctuary' if sanc else 'Field'} | Order={order_now} | Align {band}({int(prec.get('alignment', 50))}) "
            f"| AlignPvP={'ON' if align_pvp else 'OFF'} | FFA={'ON' if prec.get('pvp_ffa') else 'OFF'} "
            f"| K/D={int(prec.get('pvp_kills') or 0)}/{int(prec.get('pvp_deaths') or 0)} "
            f"| Bounty={int(prec.get('bounty_credits') or 0)}cr"
        )
        return bool(prec.get('pvp_ffa') or align_pvp or order_now != 'none')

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

    def _guest_class_key(self, guest_entry, prec):
        if prec.get('class_key') in STARTER_KITS:
            return prec['class_key']
        g = (guest_entry or {}).get('guest') or {}
        classes = g.get('classes') or []
        if classes and isinstance(classes[0], dict):
            cid = classes[0].get('clazz') if 'clazz' in classes[0] else classes[0].get('id')
            if cid is not None and int(cid) in CLASS_ID_TO_KEY:
                return CLASS_ID_TO_KEY[int(cid)]
        raw_cls = str(g.get('class') or '').strip().lower()
        if raw_cls in STARTER_KITS:
            return raw_cls
        return 'soldier'

    def _move_guest(self, who_or_gid, pos):
        if not who_or_gid or not pos:
            return False
        try:
            res = self._sandbox_op(
                'move', str(who_or_gid),
                f'{float(pos[0]):.2f}', f'{float(pos[1]):.2f}', f'{float(pos[2]):.2f}',
            )
            return bool(res.get('ok', True))
        except RuntimeError:
            return False

    def _current_epoch_tag(self) -> str:
        return 'k2' if (self.zone.game_id == 'k2' or self.config.galaxy_mode == 'k2') else 'k1'

    def _grant_starter_kit(self, guest_entry, cls_key, *, announce=True):
        epoch = self._current_epoch_tag()
        kits = K2_STARTER_KITS if epoch == 'k2' else STARTER_KITS
        cls_key = cls_key if cls_key in kits else 'soldier'
        kit_token = f'{epoch}:{cls_key}'
        g = (guest_entry or {}).get('guest') or {}
        cid = guest_entry.get('id')
        gname = g.get('name') or guest_entry.get('name') or 'Traveller'
        tref = str(int(cid)) if cid is not None else gname
        prec = self._ensure_player(gname)
        prec['class_key'] = cls_key
        granted_list = list(prec.get('granted_kits') or [])
        granted_items = list(prec.get('granted_items') or [])
        newly = 0
        # Track kits per epoch (`k1:soldier` vs `k2:soldier`) so ferrying K1 -> K2
        # still outfits & auto-equips valid K2 armor/weapons on first arrival.
        has_epoch_kit = (kit_token in granted_list) or (epoch == 'k1' and cls_key in granted_list)
        if not has_epoch_kit:
            missing = [tpl for tpl in kits[cls_key] if tpl not in granted_items or epoch == 'k2']
            if missing:
                try:
                    res = self._sandbox_op('grant', tref, 0, 0, ','.join(missing))
                    added = res.get('items') if isinstance(res.get('items'), list) else None
                    added_set = set(added) if added is not None else set(missing)
                    for tpl in missing:
                        if tpl in added_set or added is None:
                            if tpl not in granted_items:
                                granted_items.append(tpl)
                            newly += 1
                except RuntimeError as err:
                    self.last_give_error = f'{tref} kit: {err}'
            prec['granted_items'] = granted_items
            if kit_token not in granted_list:
                granted_list.append(kit_token)
            if epoch == 'k1' and cls_key not in granted_list:
                granted_list.append(cls_key)
            prec['granted_kits'] = granted_list
            prec['starter_kit_granted'] = True
        feats = NONFORCE_STARTER_FEATS.get(cls_key) or ()
        if feats and not prec.get('awakened') and (not prec.get('starter_feats_granted') or prec.get('feat_class_key') != cls_key):
            try:
                self._sandbox_op('perk', tref, ','.join(str(f) for f in feats), '-', '-')
                prec['starter_feats_granted'] = True
                prec['feat_class_key'] = cls_key
            except RuntimeError:
                pass
        self._save_players()
        if announce and newly:
            self._say(f"[ARRIVAL] {gname} outfitted with {cls_key.title()} starter gear ({newly} items equipped/in bag).")
        return newly

    def _provision_new_guests(self, clients):
        now_prov = time.monotonic()
        raw_names = {
            str((c.get('guest') or {}).get('name') or c.get('name') or '').strip()
            for c in (clients or ())
            if ((c.get('guest') or {}).get('name') or c.get('name'))
        }
        for ename in [
            k for k, exp in self._recently_evicted.items()
            if now_prov >= float(exp) or k not in raw_names
        ]:
            self._recently_evicted.pop(ename, None)
        arriving_names = []
        connected_now = set()
        for idx, c in enumerate(clients or ()):
            g = c.get('guest') or {}
            gid = g.get('id')
            cid = c.get('id')
            gname = g.get('name') or c.get('name')
            if not gid or not gname:
                continue
            if now_prov < float(self._recently_evicted.get(gname, 0.0)):
                continue
            connected_now.add(gname)
            tref = str(int(cid)) if cid is not None else gname
            arriving = gname not in self._active_guest_names
            if arriving:
                arriving_names.append(gname)
            prec = self._ensure_player(gname, refresh_from_disk=arriving)
            self._active_guest_names.add(gname)
            pid_saved = int(prec.get('party_id') or 0)
            if pid_saved > 0 and self._party_of(gname) is None:
                p_obj = self.parties.get(pid_saved)
                if p_obj is None:
                    leader_saved = str(prec.get('party_leader') or '').strip() or gname
                    p_obj = dict(id=pid_saved, leader=leader_saved, members=[])
                    self.parties[pid_saved] = p_obj
                    self._next_party_id = max(self._next_party_id, pid_saved + 1)
                if gname not in p_obj['members'] and len(p_obj['members']) < 4:
                    p_obj['members'].append(gname)
            wanted_cls = prec.get('class_key') or self._guest_class_key(c, prec)
            epoch_tag = f'{self._current_epoch_tag()}:{wanted_cls}'
            granted_kits = prec.get('granted_kits') or ()
            needs_kit = (
                (not prec.get('starter_kit_granted'))
                or (
                    wanted_cls in STARTER_KITS
                    and epoch_tag not in granted_kits
                    and not (self._current_epoch_tag() == 'k1' and wanted_cls in granted_kits)
                )
            )
            if needs_kit:
                cls_key = self._guest_class_key(c, prec)
                self._grant_starter_kit(c, cls_key, announce=True)
                if not prec.get('district') and self.districts:
                    dname = DISTRICT_ORDER[idx % len(DISTRICT_ORDER)]
                    prec['district'] = dname
                    if dname != 'hub_plaza':
                        self._move_guest(tref, self.districts[dname])
                self._save_players()
        self._active_guest_names &= connected_now
        if arriving_names:
            self._sync_guest_party_and_pvp(clients, time.monotonic(), force_names=arriving_names)
            self.sync_vault_snapshots(clients=clients)
            self.broadcast_world_clock()
            for aname in arriving_names:
                ag = self._find_guest_by_name(clients, aname)
                if ag is not None:
                    self._materialize_player_quests_for_zone(aname, guest_entry=ag)
                    self._sync_player_dynamic_journals(aname, guest_entry=ag, notify=False)
                    motd = str(getattr(self.config, 'motd', '') or '').strip()
                    if motd:
                        self._say_private(ag, aname, f"[MOTD] {motd}")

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

    _FORCE_BOSS_SPELLS = '19,20,17,40,22,31,26,25,35,38,11,15,32,4'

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
    _FORCE_ADEPT_SPELLS = '18,48,30,23,45,43,9,15,49'
    _MELEE_FEATS = '11,28'
    _RANGED_FEATS = '30,29'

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
        sc_players = int(player_count)
        if tier == 'raid_boss' and eff_level is not None and eff_level >= 45:
            sc_players = max(4, sc_players)
        if tier == 'raid_boss':
            extra_mult = min(2.5, 1.0 + 0.25 * max(0, sc_players - 2))
            if hp_override is not None:
                hp_spec = str(int(hp_override))
            else:
                hp_spec = str(max(2000, int(round(480 * float(self.config.boss_hp_multiplier) * extra_mult * lv_hp_mult))))
            ai_profile = 'raid_boss'
            fp_pool = (1400 if (eff_level or 0) >= 45 else 500) if force_tpl else 0
            spells_csv = self._FORCE_BOSS_SPELLS if force_tpl else '-'
        elif tier == 'champion':
            ai_profile = 'force_boss' if force_tpl else 'skirmisher'
            enemy_hp_mult = float(getattr(self.config, 'enemy_hp_multiplier', 1.0))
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
            enemy_hp_mult = float(getattr(self.config, 'enemy_hp_multiplier', 1.0))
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
            res = self._sandbox_op('tune_npc', *args)
            return int(res.get('maxhp') or 0) if isinstance(res, dict) else 0
        except RuntimeError:
            return 0

    def _spawn_hostile_creature(self, templates, pos, *, boss_buff=False, tier='mob', player_count=1, target_level=None):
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
                if self.zone.kind not in ('flashpoint', 'raid') and hub_pt and rx is not None and ry is not None:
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
        if self.zone.is_safe_zone:
            for obj in dump.get('nearby') or ():
                if not isinstance(obj, dict) or obj.get('type') != 'creature' or obj.get('dead'):
                    continue
                oid = int(obj.get('id') or 0)
                if oid <= 0 or oid in (self.leader_id, self.player_id) or obj.get('isGuest'):
                    continue
                tag_low = str(obj.get('tag') or '').strip().lower()
                if tag_low in self._SAFE_ZONE_STORY_AMBUSHER_TAGS and oid not in self._removed_story_ids:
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
            (0.0, 0.0), (2.4, 1.8), (-2.4, 1.8), (3.2, -2.2), (-3.2, -2.2), (-4.5, 4.0), (4.5, -3.5), (0.0, 5.2)
        )
        res = None
        oid = 0
        try:
            for idx_o, (dx, dy) in enumerate(offsets):
                cand_pt = seed_pos if idx_o == 0 else (px + dx, py + dy, pz)
                if role != 'rift_holo' and any(math.hypot(cand_pt[0] - ax, cand_pt[1] - ay) < 2.2 for ax, ay in avoid):
                    # Try further offsets before accepting a tight spot
                    if idx_o < len(offsets) - 1:
                        continue
                if oid > 0:
                    try:
                        self._sandbox_op('remove_object', oid)
                    except RuntimeError:
                        pass
                    oid = 0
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
                res = cand_res
                oid = cand_id
                rx, ry = res.get('x'), res.get('y')
                ax_pt = (float(rx), float(ry)) if (rx is not None and ry is not None) else (cand_pt[0], cand_pt[1])
                too_close = role != 'rift_holo' and any(math.hypot(ax_pt[0] - ax, ax_pt[1] - ay) < 2.0 for ax, ay in avoid)
                if ('wall_hugged' not in res or bool(res.get('wall_hugged'))) and not too_close:
                    break
            if oid > 0 and isinstance(res, dict):
                rx = res.get('x')
                ry = res.get('y')
                rz = res.get('z')
                actual_pos = (
                    (float(rx), float(ry), float(rz))
                    if (rx is not None and ry is not None and rz is not None)
                    else seed_pos
                )
                rec = dict(
                    id=oid,
                    tag=tag,
                    role=role,
                    name=name,
                    pos=actual_pos,
                    appearance=int(appearance),
                    wall_hugged=bool((res or {}).get('wall_hugged', False)),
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

    def _spawn_hub_terminals(self, base_pt, nearby, safe_zone_active: bool):
        bx, by, bz = float(base_pt[0]), float(base_pt[1]), float(base_pt[2])
        occupied_terms = []
        avoid = [base_pt]
        if self.zone.zone_id == sandbox_mod.EBON_HAWK_ZONE_ID:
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
                            name='Ebon Hawk Galaxy Map',
                            pos=gmpos,
                        )
                        occupied_terms.append(gmpos)
                        break
                    except RuntimeError:
                        pass
            if 'galaxy_map' not in self.terminals:
                rec = self._spawn_placeable_terminal(
                    self.PLC_COMP_PANEL, 'mmo_galaxy_map', 'galaxy_map',
                    (bx - 1.8, by - 1.2, bz),
                    'Ebon Hawk Galaxy Map',
                    avoid_pts=avoid,
                )
                if rec:
                    occupied_terms.append(rec['pos'])
            ramp_pos = (
                (62.5, 51.5, 1.8)
                if math.hypot(bx - 52.8, by - 75.7) < 25.0
                else (bx + 2.8, by - 2.0, bz)
            )
            rec = self._spawn_placeable_terminal(
                self.PLC_INFO_TERMINAL, 'mmo_ebon_ramp', 'ebon_ramp',
                ramp_pos,
                'Boarding Ramp Control',
                avoid_pts=avoid,
            )
            if rec:
                occupied_terms.append(rec['pos'])
            kolto_pos = (
                (49.8, 57.5, 1.8)
                if math.hypot(bx - 52.8, by - 75.7) < 25.0
                else (bx - 2.5, by - 2.5, bz)
            )
            rec = self._spawn_placeable_terminal(
                self.PLC_FOOTLOCKER, 'mmo_kolto_tank', 'kolto_tank',
                kolto_pos,
                'Ship Kolto Locker',
                avoid_pts=avoid,
            )
            if rec:
                occupied_terms.append(rec['pos'])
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
        for pname in list(self.players.keys()):
            self.import_player_vault(pname)

        dump = self.host.state('dumpstate 1000')
        self.leader_id = int(dump['leader'])
        self.player_id = int(dump.get('player') or self.leader_id)
        removed_ids = self._clear_story_blockers(dump)
        lpos = dump.get('leaderPos') or [0.0, 0.0, 0.0]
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
        if math.hypot(float(lpos[0]), float(lpos[1])) < 2.0 and walkable_pts:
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
        occupied_hub.extend(self._spawn_hub_terminals(base_pt, nearby, safe_zone_active))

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
                self.hub_legends[npc['tag']] = dict(
                    id=info['id'], tag=npc['tag'], name=npc['name'], role=npc['role'], talkRequests=0, pos=list(spot)
                )

        if self.zone.zone_id != sandbox_mod.EBON_HAWK_ZONE_ID and self.zone.kind not in ('flashpoint', 'raid'):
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
        if not combo_label:
            if spell_id in SABER_DETONATOR_SPELLS:
                combo_label = 'SHATTERPOINT!'
            elif spell_id in TECH_DETONATOR_SPELLS:
                combo_label = 'TECH BREACH!'
            else:
                combo_label = 'TEMPEST CHAIN!'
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

    def _poll_force_combos(self, living_guests, by_id, now):
        for k in [key for key, exp in self._seen_cast_keys.items() if now > exp]:
            del self._seen_cast_keys[k]
        for k in [tid for tid, pr in self._force_primers.items() if now > float(pr.get('expires_at') or 0.0)]:
            del self._force_primers[k]
        for c in living_guests or ():
            g = c.get('guest') or {}
            gid = g.get('id')
            gname = g.get('name') or c.get('name')
            if not gid or not gname:
                continue
            try:
                odump = self.host.state(f'dumpobject {int(gid)}')
            except Exception:
                continue
            for act in (odump or {}).get('actions') or ():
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

    def _promote_player_class(self, speaker, guest_entry, target_cls_key: str) -> dict:
        raw = str(target_cls_key or '').strip().lower()
        raw = sandbox_mod.LEGACY_CLASS_ALIASES.get(raw, raw)
        spec = sandbox_mod.ADVANCED_CLASS_SPECS.get(raw)
        if spec is None:
            self._say(f"{speaker}: unknown advanced class '{target_cls_key}'.")
            return dict(promoted=False, reason='unknown_class')

        g = (guest_entry or {}).get('guest') or {}
        gname = g.get('name') or (guest_entry or {}).get('name') or speaker
        prec = self._ensure_player(gname, mark_dirty=True)
        affs = list(prec.get('affiliations') or ())
        lvl = self._effective_level(guest_entry)
        req_lvl = int(self.config.jedi_unlock_level)

        if prec.get('advanced_class') == spec['key']:
            self._say(f"{gname}: already promoted to {prec.get('composed_title') or spec['label']}.")
            return dict(promoted=False, reason='already_promoted')

        if not spec['force']:
            if (
                prec.get('awakened')
                or prec.get('class_key') in ('guardian', 'consular', 'sentinel')
                or 'jedi_order' in affs
                or 'sith_academy' in affs
            ):
                self._say(f"{gname}: Force-sensitive characters cannot claim {spec['label']} (non-Force specialization).")
                return dict(promoted=False, reason='force_locked')
            if prec.get('advanced_class'):
                self._say(f"{gname}: already specialized as {prec['advanced_class']}.")
                return dict(promoted=False, reason='already_promoted')
        else:
            if prec.get('nonforce_locked') or prec.get('advanced_class') in ('commando', 'bounty_hunter', 'tech_specialist'):
                self._say(f"{gname}: committed non-Force {prec.get('rank') or prec.get('class_key')} builds cannot awaken to the Force.")
                return dict(promoted=False, reason='nonforce_locked')

        if lvl < req_lvl:
            self._say(f"{gname}: reach Level {req_lvl} first to claim {spec['label']} (currently Level {lvl}).")
            return dict(promoted=False, reason='level_too_low', level=lvl, required=req_lvl)

        cid = (guest_entry or {}).get('id')
        tref = str(int(cid)) if cid is not None else gname
        try:
            self._sandbox_op('promote_class', tref, int(spec['class_id']))
        except RuntimeError as exc:
            self._say(f"{gname}: class promotion rejected ({exc}).")
            return dict(promoted=False, reason='engine_rejected', error=str(exc))

        granted = list(prec.get('granted_items') or [])
        new_items = [tpl for tpl in spec['items'] if tpl not in granted]
        if new_items:
            try:
                self._sandbox_op('grant', tref, 0, 0, ','.join(new_items))
                granted.extend(new_items)
            except RuntimeError:
                pass
        prec['granted_items'] = granted
        prec['advanced_class'] = spec['key']
        prec['class_label'] = spec['label']
        if not spec['force']:
            prec['nonforce_locked'] = True
        else:
            prec['class_key'] = spec['key']
            prec['awakened'] = True
        composed = sandbox_mod.compose_player_title(affs, spec['label'])
        prec['composed_title'] = composed
        prec['rank'] = composed
        prec['starter_feats_granted'] = True
        self._dirty_players.add(gname)
        self._save_players()
        self.sync_vault_snapshots()
        self._say(f"[CLASS PROMOTION] {gname} advanced to {composed}! {spec['blurb']}")
        return dict(promoted=True, advanced_class=spec['key'], class_id=spec['class_id'], title=composed)

    def _promote_prestige_class(self, speaker: str, guest_entry, prestige_key: str) -> dict:
        if self.config.galaxy_mode == 'k1':
            self._say(f"{speaker}: Prestige classes require Combined or KotOR II server ruleset.")
            return dict(promoted=False, reason='k1_mode_disallowed')
        raw = str(prestige_key or '').strip().lower().replace('-', '_')
        spec = sandbox_mod.PRESTIGE_CLASS_SPECS.get(raw)
        if spec is None:
            opts = ', '.join(sandbox_mod.PRESTIGE_CLASS_SPECS.keys())
            self._say(f"{speaker}: unknown Prestige class '{prestige_key}'. Choose: {opts}.")
            return dict(promoted=False, reason='unknown_prestige_class')
        g = (guest_entry or {}).get('guest') or {}
        gname = g.get('name') or (guest_entry or {}).get('name') or speaker
        prec = self._ensure_player(gname, mark_dirty=True)
        lvl = self._effective_level(guest_entry)
        if lvl < 15:
            self._say(f"{gname}: reach Level 15 first to unlock {spec['label']} Prestige trials (currently Level {lvl}).")
            return dict(promoted=False, reason='level_too_low', level=lvl, required=15)
        cid = (guest_entry or {}).get('id')
        tref = str(int(cid)) if cid is not None else gname
        try:
            self._sandbox_op('promote_class', tref, int(spec['class_id']))
        except RuntimeError as exc:
            self._say(f"{gname}: Prestige promotion rejected ({exc}).")
            return dict(promoted=False, reason='engine_rejected', error=str(exc))
        feats = tuple(spec.get('feats') or ())
        if feats:
            try:
                self._sandbox_op('perk', tref, ','.join(str(int(f)) for f in feats), '-', '-')
            except RuntimeError:
                pass
        granted = list(prec.get('granted_items') or [])
        new_items = [tpl for tpl in spec.get('items', ()) if tpl not in granted]
        if new_items:
            try:
                self._sandbox_op('grant', tref, 0, 0, ','.join(new_items))
                granted.extend(new_items)
            except RuntimeError:
                pass
        prec['granted_items'] = granted
        prec['prestige_class'] = spec['key']
        prec['advanced_class'] = spec['key']
        prec['class_key'] = spec['key']
        prec['class_id'] = int(spec['class_id'])
        prec['class_label'] = spec['label']
        prec['awakened'] = True
        affs = list(prec.get('affiliations') or ())
        composed = sandbox_mod.compose_player_title(affs, spec['label'])
        prec['composed_title'] = composed
        prec['rank'] = composed
        self._dirty_players.add(gname)
        self._save_players()
        self.sync_vault_snapshots()
        self._say(f"[PRESTIGE ASCENSION] {gname} ascended to {composed}! {spec['blurb']}")
        return dict(promoted=True, prestige_class=spec['key'], class_id=spec['class_id'], title=composed)

    def _open_class_promotion_menu(self, cid: int, pname: str, guest, *, page: int = 1):
        prec = self._ensure_player(pname)
        lvl = self._effective_level(guest)
        cur_lbl = prec.get('composed_title') or prec.get('class_label') or prec.get('class_key') or 'Soldier'
        if page == 2:
            spec = {
                'button': 'Class Promote',
                'title': 'LEVEL 8+ CLASS PROMOTION',
                'text': (
                    f"Hero: {pname} (Lv {lvl} — {cur_lbl})\n\n"
                    "Force Disciplines require Level 8+ and are blocked once Non-Force specialized:"
                ),
                'rows': [
                    '1. Guardian (1:1 BAB, Force Jump)',
                    '2. Sentinel (Force Immunity, Balanced)',
                    '3. Consular (Force Focus, High FP)',
                    '4. << Non-Force Advanced Classes',
                ],
                'back': 'Close',
            }
            callbacks = [
                lambda p=pname, g=guest: self._promote_player_class(p, g, 'guardian'),
                lambda p=pname, g=guest: self._promote_player_class(p, g, 'sentinel'),
                lambda p=pname, g=guest: self._promote_player_class(p, g, 'consular'),
                lambda c=int(cid), p=pname, g=guest: self._open_class_promotion_menu(c, p, g, page=1),
            ]
        else:
            spec = {
                'button': 'Class Promote',
                'title': 'LEVEL 8+ CLASS PROMOTION',
                'text': (
                    f"Hero: {pname} (Lv {lvl} — {cur_lbl})\n\n"
                    "Non-Force Specialists require Level 8+, lock out the Force, and use pure vanilla feats/saves:"
                ),
                'rows': [
                    '1. Commando (d12 HP, 1:1 BAB, 1 Feat/Lv)',
                    '2. Bounty Hunter (1:1 BAB, +6 Def, Sneak)',
                    '3. Tech Specialist (High Saves, 8 Sk/Lv)',
                    '4. Force Disciplines (Guardian/Consular) >>',
                ],
                'back': 'Close',
            }
            callbacks = [
                lambda p=pname, g=guest: self._promote_player_class(p, g, 'commando'),
                lambda p=pname, g=guest: self._promote_player_class(p, g, 'bounty_hunter'),
                lambda p=pname, g=guest: self._promote_player_class(p, g, 'tech_specialist'),
                lambda c=int(cid), p=pname, g=guest: self._open_class_promotion_menu(c, p, g, page=2),
            ]
        self.send_remote_menu(int(cid), spec, callbacks)

    def _grant_xp_and_credits(self, guest_entry, xp_delta, credit_delta):
        guest = guest_entry.get('guest') or {}
        cid = guest_entry.get('id')
        gname = guest.get('name') or guest_entry.get('name')
        tref = str(int(cid)) if cid is not None else gname
        prec = self._ensure_player(gname, mark_dirty=True)

        bonuses = factions_mod.passive_bonuses_for_player(prec)
        scaled_xp = (
            int(round(max(0, xp_delta) * self.config.xp_multiplier * bonuses['xp_mult']))
            if xp_delta > 0 else 0
        )
        credit_mult = float(getattr(self.config, 'credit_multiplier', 1.0))
        cr_delta = (
            int(round(max(0, credit_delta) * credit_mult * bonuses['credit_mult']))
            if credit_delta > 0 else 0
        )
        if (scaled_xp > 0 or cr_delta > 0) and tref:
            try:
                res = self._sandbox_op('grant', tref, scaled_xp, cr_delta, '-')
                if scaled_xp > 0:
                    prec['xp_granted'] += scaled_xp
                if cr_delta > 0:
                    prec['credits_granted'] += cr_delta
                    if 'credits' in res:
                        prec['server_credits'] = int(res['credits'])
                    else:
                        prec['server_credits'] = int(prec.get('server_credits') or 0) + cr_delta
            except RuntimeError as err:
                self.last_give_error = f'{tref} grant: {err}'
        return scaled_xp

    def _give_item_to_guest(self, client_or_name, tpl):
        try:
            res = self._sandbox_op('grant', client_or_name, 0, 0, tpl)
            return bool(res.get('ok', True))
        except RuntimeError as err:
            self.last_give_error = f'{client_or_name} {tpl}: {err}'
            return False

    def _find_guest_by_name(self, clients, name):
        for c in clients or ():
            g = c.get('guest') or {}
            if str(g.get('name') or c.get('name') or '').lower() == str(name).lower():
                return c
        return None

    def _nearest_guest(self, clients, pos):
        best, best_d = None, 9999.0
        for c in clients or ():
            g = c.get('guest') or {}
            gpos = g.get('position')
            if gpos:
                d = math.dist(pos[:2], gpos[:2])
                if d < best_d:
                    best, best_d = c, d
        return best if best_d <= 8.5 else None

    def _effective_level(self, guest_entry):
        g = guest_entry.get('guest') or {}
        gname = g.get('name') or guest_entry.get('name') or 'Traveller'
        prec = self._ensure_player(gname)
        max_lvl = 50 if self.config.galaxy_mode in ('k2', 'combined') else 20
        class_lvl_sum = sum(
            int(c.get('level') or 0)
            for c in (g.get('classes') or ())
            if isinstance(c, dict)
        )
        lvl = max(
            int(g.get('level') or 1),
            class_lvl_sum,
            d20_level_from_xp(int(g.get('xp') or 0), max_level=max_lvl),
            d20_level_from_xp(int(prec.get('xp_granted') or 0), max_level=max_lvl),
        )
        prec['last_level'] = lvl
        return lvl

    def _handle_trial_request(self, guest_entry, side):
        g = guest_entry.get('guest') or {}
        gname = g.get('name') or guest_entry.get('name')
        prec = self._ensure_player(gname)
        lvl = self._effective_level(guest_entry)
        req_lvl = self.config.jedi_unlock_level
        order_label = 'Jedi Order' if side == 'jedi' else 'Sith Academy'
        target_fid = 'jedi_order' if side == 'jedi' else 'sith_academy'
        spec_order = factions_mod.FACTION_BY_ID.get(target_fid)
        if spec_order is not None:
            conflicts = factions_mod.check_join_conflicts(spec_order, prec.get('affiliations') or ())
            if conflicts:
                rnames = ', '.join(f"{c.name} ({c.faction_id})" for c in conflicts)
                self._say(f"[RIVAL CONFLICT] {gname}: cannot join {spec_order.name} while allied with {rnames}. Use '!leave <faction>' first.")
                return dict(accepted=False, reason='rival_conflict', conflicts=[c.faction_id for c in conflicts])
        if prec.get('nonforce_locked') or prec.get('advanced_class') in ('commando', 'bounty_hunter', 'tech_specialist'):
            self._say(f"{gname}: committed non-Force {prec.get('rank') or prec.get('class_key')} builds cannot awaken to the Force.")
            return dict(accepted=False, reason='nonforce_locked')
        if prec.get('awakened'):
            self._say(f"{gname}, you already walk as {prec.get('rank')} of the {prec.get('faction').title()}.")
            return dict(accepted=False, reason='already_awakened')
        if lvl < req_lvl:
            self._say(
                f"{gname}, you are Level {lvl}. Earn Level {req_lvl} through camps and bounties before challenging the {order_label} Trials!"
            )
            return dict(accepted=False, reason='level_too_low', level=lvl, required=req_lvl)
        if gname in self.trials:
            self._say(f"{gname}, your {order_label} Trial Champion already awaits you in the field!")
            return dict(accepted=False, reason='already_in_trial')

        gpos = g.get('position') or [0.0, 0.0, 0.0]
        champ_pos = (float(gpos[0]) + 4.5, float(gpos[1]) + 2.0, float(gpos[2]))
        champ_tpls = ('g_assaultdroid01', 'g_darkjedi01') if side == 'jedi' else ('g_darkjedi02', 'g_darkjedi01')
        champ_name = 'Trial Arbiter Droid' if side == 'jedi' else 'Korriban Duelist Shade'
        res = self._spawn_hostile_creature(champ_tpls, champ_pos, tier='champion')
        if not res:
            self._say(f"{gname}, the Trial grounds are unsettled — wait a moment and try again.")
            return dict(accepted=False, reason='spawn_failed')
        champ_id, _tpl, _hp = res
        self.trials[gname] = dict(
            side=side, champion_id=champ_id, champion_name=champ_name,
            spawned_at=time.monotonic(), missing_since=None,
        )
        self._say(f"[{order_label.upper()} TRIAL] {gname}, defeat {champ_name} (ID {champ_id}) to earn your lightsaber!")
        return dict(accepted=True, champion_id=champ_id, side=side)

    def _apply_perk_op(self, target_ref, feats, spells, fp_bonus):
        if not feats and not spells and int(fp_bonus or 0) <= 0:
            return True
        f_arg = ','.join(str(int(f)) for f in feats) if feats else '-'
        s_arg = ','.join(str(int(s)) for s in spells) if spells else '-'
        fp_arg = str(max(0, int(fp_bonus or 0)))
        try:
            self._sandbox_op('perk', target_ref, f_arg, s_arg, fp_arg)
            return True
        except RuntimeError as err:
            self.last_give_error = f'{target_ref} perk: {err}'
            return False

    def _sync_faction_rank_and_perks(self, guest_entry, spec: factions_mod.FactionSpec, prec: dict):
        g = (guest_entry or {}).get('guest') or {}
        cid = (guest_entry or {}).get('id')
        gname = g.get('name') or (guest_entry or {}).get('name')
        tref = str(int(cid)) if cid is not None else gname
        fid = spec.faction_id
        rep = int((prec.get('reputation') or {}).get(fid, 0))
        _, rank_title = factions_mod.rank_for_reputation(spec, rep)
        prec.setdefault('faction_ranks', {})[fid] = rank_title
        if prec.get('faction') in (fid, 'jedi' if fid == 'jedi_order' else ('sith' if fid == 'sith_academy' else '')):
            prec['rank'] = rank_title

        unlocked = list(prec.get('unlocked_perks') or [])
        newly_unlocked = []
        for perk in factions_mod.unlocked_perks_for_rep(spec, rep):
            key = f'{fid}:{perk.rank_index}'
            if key in unlocked:
                continue
            self._apply_perk_op(tref, perk.feats, perk.spells, perk.fp_bonus)
            for tpl in perk.items:
                self._give_item_to_guest(tref, tpl)
            unlocked.append(key)
            newly_unlocked.append(perk.label)
        prec['unlocked_perks'] = unlocked
        if newly_unlocked:
            self._say(f"[PERK UNLOCKED] {gname} ({spec.name} — {rank_title}): {newly_unlocked[-1]}")
        return rank_title, newly_unlocked

    def _complete_trial(self, guest_entry, trial):
        g = guest_entry.get('guest') or {}
        cid = guest_entry.get('id')
        gname = g.get('name') or guest_entry.get('name')
        target_ref = str(int(cid)) if cid is not None else gname
        side = trial['side']
        fid = 'jedi_order' if side == 'jedi' else 'sith_academy'
        spec = factions_mod.FACTION_BY_ID[fid]
        prec = self._ensure_player(gname, mark_dirty=True)

        affs = list(prec.get('affiliations') or [])
        if fid not in affs:
            affs.append(fid)
        prec['affiliations'] = affs
        rep_map = dict(prec.get('reputation') or {})
        gain = max(0, 100 - int(rep_map.get(fid, 0)))
        if gain > 0:
            factions_mod.apply_reputation_delta(prec, fid, gain)
        else:
            rep_map.setdefault(fid, 100)
            prec['reputation'] = rep_map
        prec['faction'] = side
        prec['awakened'] = True
        prec['rank'] = 'Padawan' if side == 'jedi' else 'Sith Acolyte'
        if side == 'jedi':
            prec['alignment'] = max(85, int(prec.get('alignment', 50)))
        else:
            prec['alignment'] = min(15, int(prec.get('alignment', 50)))
        try:
            self._sandbox_op('set_alignment', target_ref, int(prec['alignment']))
            self._synced_align[gname] = int(prec['alignment'])
            pvp_order = self._pvp_order_of(prec)
            self._sandbox_op('pvp', 'order', target_ref, pvp_order)
            self._synced_order[gname] = pvp_order
        except RuntimeError:
            pass

        saber = 'g_w_lghtsbr01' if side == 'jedi' else 'g_w_lghtsbr02'
        robe = 'g_a_jedirobe01' if side == 'jedi' else 'g_a_clothes05'
        self._give_item_to_guest(target_ref, saber)
        self._give_item_to_guest(target_ref, robe)
        rank_title, _ = self._sync_faction_rank_and_perks(guest_entry, spec, prec)
        self._save_players()
        self._say(f"[ASCENSION] {gname} passed the Trial and awakened as a {rank_title} ({spec.name})!")

    def _default_player_faction(self, prec: dict, raw_faction: str = ''):
        if str(raw_faction or '').strip():
            return factions_mod.resolve_faction(raw_faction)
        hq_spec, _ = factions_mod.hq_npcs_for_zone(self.zone.zone_id, galaxy_mode=self.config.galaxy_mode)
        if hq_spec is not None:
            return hq_spec
        for fid in prec.get('affiliations') or ():
            if fid in factions_mod.FACTION_BY_ID:
                return factions_mod.FACTION_BY_ID[fid]
        return None

    def _join_faction(self, guest_entry, raw_faction: str):
        g = guest_entry.get('guest') or {}
        gname = g.get('name') or guest_entry.get('name')
        prec = self._ensure_player(gname, mark_dirty=True)
        spec = factions_mod.resolve_faction(raw_faction)
        if spec is None and not str(raw_faction or '').strip():
            spec, _ = factions_mod.hq_npcs_for_zone(self.zone.zone_id, galaxy_mode=self.config.galaxy_mode)
        if spec is None:
            names = ', '.join(f.faction_id for f in factions_mod.FACTIONS)
            self._say(f"{gname}: unknown faction '{raw_faction}'. Options: {names}")
            return dict(joined=False, reason='unknown_faction')

        affs = list(prec.get('affiliations') or [])
        conflicts = factions_mod.check_join_conflicts(spec, affs)
        if conflicts:
            rnames = ', '.join(f"{c.name} ({c.faction_id})" for c in conflicts)
            self._say(f"[RIVAL CONFLICT] {gname}: cannot join {spec.name} while allied with {rnames}. Use '!leave <faction>' first.")
            return dict(joined=False, reason='rival_conflict', conflicts=[c.faction_id for c in conflicts])

        if spec.faction_id in affs:
            rep = int((prec.get('reputation') or {}).get(spec.faction_id, 0))
            _, rtitle = factions_mod.rank_for_reputation(spec, rep)
            self._say(f"{gname}: already a {rtitle} of {spec.name} ({rep} rep).")
            return dict(joined=True, already=True, faction=spec.faction_id, rank=rtitle, rep=rep)

        if spec.trial_required:
            side = 'jedi' if spec.faction_id == 'jedi_order' else 'sith'
            res = self._handle_trial_request(guest_entry, side)
            return dict(joined=False, trial=res)
        if spec.faction_id == 'mandalorians' and prec.get('awakened'):
            self._say(f"{gname}: Force-awakened characters cannot swear into the Mandalorian Clans.")
            return dict(joined=False, reason='force_locked_out')

        affs.append(spec.faction_id)
        prec['affiliations'] = affs
        rep_map = dict(prec.get('reputation') or {})
        join_delta = max(0, 100 - int(rep_map.get(spec.faction_id, 0)))
        if join_delta > 0:
            factions_mod.apply_reputation_delta(prec, spec.faction_id, join_delta)
        else:
            rep_map.setdefault(spec.faction_id, 100)
            prec['reputation'] = rep_map
        rep_map = prec.get('reputation') or {}
        if prec.get('faction') in ('', 'freelancer') or spec.faction_id == 'mandalorians':
            prec['faction'] = spec.faction_id
        if spec.faction_id in ('the_exchange', 'black_vulkars', 'genoharadan'):
            prec['alignment'] = min(30, int(prec.get('alignment', 50)))
        elif spec.faction_id in ('republic_fleet', 'hidden_beks', 'wookiee_resistance'):
            prec['alignment'] = max(70, int(prec.get('alignment', 50)))
        cid = guest_entry.get('id')
        tref = str(int(cid)) if cid is not None else gname
        try:
            self._sandbox_op('set_alignment', tref, int(prec['alignment']))
            self._synced_align[gname] = int(prec['alignment'])
        except RuntimeError:
            pass
        rank_title, _ = self._sync_faction_rank_and_perks(guest_entry, spec, prec)
        cls_key = prec.get('advanced_class') or prec.get('class_key') or 'soldier'
        cls_spec = sandbox_mod.ADVANCED_CLASS_SPECS.get(cls_key) or sandbox_mod.CLASS_BY_KEY.get(cls_key)
        cls_lbl = prec.get('class_label') or (cls_spec['label'] if isinstance(cls_spec, dict) else (cls_spec.label if cls_spec else 'Soldier'))
        composed_title = sandbox_mod.compose_player_title(prec.get('affiliations') or (), cls_lbl)
        prec['composed_title'] = composed_title
        self._save_players()
        hq_lbl = factions_mod.hq_zone_for_mode(spec.faction_id, self.config.galaxy_mode)
        self._say(f"[AFFILIATION] {gname} swore into {spec.name} as {rank_title} ({composed_title}, {rep_map[spec.faction_id]} rep, HQ: {hq_lbl})!")
        return dict(joined=True, faction=spec.faction_id, rank=rank_title, title=composed_title, rep=rep_map[spec.faction_id])

    def _leave_faction(self, guest_entry, raw_faction: str):
        g = guest_entry.get('guest') or {}
        gname = g.get('name') or guest_entry.get('name')
        prec = self._ensure_player(gname, mark_dirty=True)
        spec = self._default_player_faction(prec, raw_faction)
        affs = list(prec.get('affiliations') or [])
        if spec is None or spec.faction_id not in affs:
            self._say(f"{gname}: you are not currently affiliated with '{raw_faction or 'that faction'}'.")
            return dict(left=False)
        fid = spec.faction_id
        affs.remove(fid)
        prec['affiliations'] = affs
        factions_mod.apply_reputation_delta(prec, fid, -100, floor=0)
        rep_map = dict(prec.get('reputation') or {})
        prec.get('faction_ranks', {}).pop(fid, None)
        if prec.get('faction') in (fid, 'jedi' if fid == 'jedi_order' else ('sith' if fid == 'sith_academy' else '')):
            prec['faction'] = affs[0] if affs else 'freelancer'
            prec['rank'] = (prec.get('faction_ranks') or {}).get(prec['faction'], 'Spacer')
            cls_key = prec.get('advanced_class') or prec.get('class_key') or 'soldier'
            cls_spec = sandbox_mod.ADVANCED_CLASS_SPECS.get(cls_key) or sandbox_mod.CLASS_BY_KEY.get(cls_key)
            cls_lbl = prec.get('class_label') or (cls_spec['label'] if isinstance(cls_spec, dict) else (cls_spec.label if cls_spec else 'Soldier'))
            prec['composed_title'] = sandbox_mod.compose_player_title(affs, cls_lbl)
            if fid in ('jedi_order', 'sith_academy'):
                prec['awakened'] = False
                cid = guest_entry.get('id')
                tref = str(int(cid)) if cid is not None else gname
                try:
                    pvp_order = self._pvp_order_of(prec)
                    self._sandbox_op('pvp', 'order', tref, pvp_order)
                    self._synced_order[gname] = pvp_order
                except RuntimeError:
                    pass
        fq = prec.get('active_faction_quest')
        if isinstance(fq, dict) and fq.get('faction_id') == fid:
            prec['active_faction_quest'] = None
        self._save_players()
        self._say(f"[DEFECTED] {gname} left {spec.name} (standing reduced to {rep_map[fid]}).")
        return dict(left=True, faction=fid, rep=rep_map[fid])

    def _assign_or_turn_in_faction_quest(self, guest_entry, raw_faction: str = ''):
        g = guest_entry.get('guest') or {}
        gname = g.get('name') or guest_entry.get('name')
        prec = self._ensure_player(gname, mark_dirty=True)
        fq = prec.get('active_faction_quest')
        if isinstance(fq, dict):
            spec = factions_mod.FACTION_BY_ID.get(fq.get('faction_id', ''))
            if spec and int(fq.get('progress', 0)) >= int(fq.get('target', 3)):
                xp_got = self._grant_xp_and_credits(guest_entry, int(fq.get('xp_reward', 650)), int(fq.get('credit_reward', 350)))
                rep_gain = int(fq.get('rep_reward', 125))
                rep_res = factions_mod.apply_reputation_delta(prec, spec.faction_id, rep_gain)
                rep_map = dict(prec.get('reputation') or {})
                prec['quests_completed'] = int(prec.get('quests_completed') or 0) + 1
                prec['active_faction_quest'] = None
                rank_title, _ = self._sync_faction_rank_and_perks(guest_entry, spec, prec)
                self._save_players()
                rc_txt = (
                    ' | Rivals: ' + ', '.join(f'{k}->{nv}' for k, (_, nv) in rep_res['rival_changes'].items())
                    if rep_res.get('rival_changes')
                    else ''
                )
                self._say(f"[FACTION QUEST COMPLETE] {gname}: +{rep_gain} {spec.name} rep ({rep_map[spec.faction_id]}), {xp_got} XP, Rank {rank_title}{rc_txt}!")
                return dict(completed=True, faction=spec.faction_id, rep=rep_map[spec.faction_id], rank=rank_title)
            self._say(f"{gname}, active faction contract ({(spec.name if spec else fq.get('faction_id'))}): {fq.get('title')} ({fq.get('progress', 0)}/{fq.get('target', 3)}).")
            return dict(assigned=False, quest=fq)

        spec = self._default_player_faction(prec, raw_faction)
        if spec is None:
            self._say(f"{gname}: join a group first with '!join <faction>' (see '!factions') before taking a faction contract.")
            return dict(assigned=False, reason='no_faction')
        if spec.faction_id not in (prec.get('affiliations') or ()):
            self._say(f"{gname}: swear in with '!join {spec.faction_id}' before taking {spec.name} contracts.")
            return dict(assigned=False, reason='not_affiliated', faction=spec.faction_id)

        lvl = self._effective_level(guest_entry)
        rep = int((prec.get('reputation') or {}).get(spec.faction_id, 0))
        _, rtitle = factions_mod.rank_for_reputation(spec, rep)
        res = self.ai_router.generate_npc_interaction(
            f"{spec.name} officer", gname, lvl, rtitle, f"Assign a dynamic {spec.name} mission.", self.zone.label
        )
        default_title, default_desc = self.rng.choice(spec.dynamic_quests)
        title = res.get('quest_title') if res.get('quest_kind') == 'hunt_camp' and res.get('quest_title') else default_title
        target = max(2, min(5, int(res.get('target_count') or 3)))
        prec['active_faction_quest'] = dict(
            faction_id=spec.faction_id,
            title=title,
            target=target,
            progress=0,
            rep_reward=125,
            xp_reward=650,
            credit_reward=350,
            is_hidden=False,
        )
        self._save_players()
        self._say(f"[{spec.short_label.upper()} QUEST] {gname}: {title} ({target} camp kills, +125 rep). {default_desc}")
        return dict(assigned=True, quest=prec['active_faction_quest'])

    def _handle_hidden_quest(self, guest_entry, raw_faction: str = ''):
        g = guest_entry.get('guest') or {}
        gname = g.get('name') or guest_entry.get('name')
        prec = self._ensure_player(gname, mark_dirty=True)
        spec = self._default_player_faction(prec, raw_faction)
        if spec is None:
            self._say(f"{gname}: join a faction first ('!join <faction>') to uncover secret missions.")
            return dict(accepted=False, reason='no_faction')
        fid = spec.faction_id
        if fid not in (prec.get('affiliations') or ()):
            self._say(f"{gname}: you must join {spec.name} before accessing their secret contracts.")
            return dict(accepted=False, reason='not_affiliated', faction=fid)
        hq = spec.hidden_quest
        rep = int((prec.get('reputation') or {}).get(fid, 0))
        ok_feat, feat_msg = factions_mod.can_access_faction_feature(prec, fid, min_rep=hq.rep_required)
        if not ok_feat:
            self._say(f"[HIDDEN LOCKED] {gname}: '{hq.title}' — {feat_msg}")
            reason_code = 'rival_conflict' if 'Blocked by rival' in feat_msg else 'rep_too_low'
            return dict(accepted=False, reason=reason_code, rep=rep, required=hq.rep_required)
        if fid in (prec.get('hidden_completed') or ()):
            self._say(f"{gname}: you already completed {spec.name}'s secret operation '{hq.title}'.")
            return dict(accepted=False, reason='already_completed')
        if gname in self.hidden_spawns:
            self._say(f"{gname}: {hq.target_name} is already marked on your perimeter!")
            return dict(accepted=False, reason='already_active')

        gpos = g.get('position') or [0.0, 0.0, 0.0]
        spawn_pt = (float(gpos[0]) + 4.2, float(gpos[1]) + 2.0, float(gpos[2]))
        res = self._spawn_hostile_creature((hq.target_tpl, 'g_darkjedi01', 'g_mandalor01'), spawn_pt, tier='champion')
        if not res:
            self._say(f"{gname}: covert grounds unsettled — retry '!hidden {fid}' in a moment.")
            return dict(accepted=False, reason='spawn_failed')
        cid, _tpl, _hp = res
        self.hidden_spawns[gname] = dict(
            faction_id=fid, champion_id=cid, champion_name=hq.target_name,
            spawned_at=time.monotonic(), missing_since=None,
        )
        prec['active_faction_quest'] = dict(
            faction_id=fid,
            title=hq.title,
            target=1,
            progress=0,
            rep_reward=200,
            xp_reward=900,
            credit_reward=500,
            is_hidden=True,
        )
        self._save_players()
        self._say(f"[HIDDEN QUEST] {gname}: {hq.title} — {hq.prompt} (ID {cid})")
        return dict(accepted=True, champion_id=cid, faction=fid, title=hq.title)

    def _complete_hidden_quest(self, guest_entry, hidden_spawn):
        g = guest_entry.get('guest') or {}
        cid = guest_entry.get('id')
        gname = g.get('name') or guest_entry.get('name')
        tref = str(int(cid)) if cid is not None else gname
        fid = hidden_spawn['faction_id']
        spec = factions_mod.FACTION_BY_ID[fid]
        hq = spec.hidden_quest
        prec = self._ensure_player(gname, mark_dirty=True)

        xp_got = self._grant_xp_and_credits(guest_entry, 900, 500)
        factions_mod.apply_reputation_delta(prec, fid, 200)
        rep_map = dict(prec.get('reputation') or {})
        for tpl in hq.reward_items:
            self._give_item_to_guest(tref, tpl)
        self._apply_perk_op(tref, hq.bonus_feats, hq.bonus_spells, hq.bonus_fp)
        unlocked = list(prec.get('unlocked_perks') or [])
        if f'{fid}:hidden' not in unlocked:
            unlocked.append(f'{fid}:hidden')
        prec['unlocked_perks'] = unlocked
        completed_list = list(prec.get('hidden_completed') or [])
        if fid not in completed_list:
            completed_list.append(fid)
        prec['hidden_completed'] = completed_list
        prec['quests_completed'] = int(prec.get('quests_completed') or 0) + 1
        fq = prec.get('active_faction_quest')
        if isinstance(fq, dict) and fq.get('faction_id') == fid and fq.get('is_hidden'):
            prec['active_faction_quest'] = None
        rank_title, _ = self._sync_faction_rank_and_perks(guest_entry, spec, prec)
        self._save_players()
        self._say(
            f"[SECRET VICTORY] {gname} completed '{hq.title}' ({xp_got} XP, +200 {spec.name} rep -> {rank_title})! Earned {hq.perk_label or 'Relic Cache'}!"
        )

    def _talk_to_hq_npc(self, guest_entry, legend_rec, speech=''):
        g = guest_entry.get('guest') or {}
        gname = g.get('name') or guest_entry.get('name')
        fid = legend_rec.get('faction_id')
        role = legend_rec.get('role')
        prec = self._ensure_player(gname)
        lvl = self._effective_level(guest_entry)
        if speech and (role == 'quest_broker' or dq_mod.looks_like_quest_inquiry(speech)):
            if not self.board_offers and self.zone.zone_id != sandbox_mod.EBON_HAWK_ZONE_ID:
                self.board_offers = dq_mod.generate_board_offers(
                    self.ai_router,
                    self.zone,
                    self.rng,
                    planet_hunting_zone=sandbox_mod.PLANET_HUNTING_ZONE.get(self.zone.planet),
                    player_level=lvl,
                )
            ans = dq_mod.answer_npc_with_quest_board(
                self.ai_router,
                str(legend_rec.get('name') or 'Arbiter'),
                str(role or 'arbiter'),
                gname,
                lvl,
                str(prec.get('rank') or 'Traveller'),
                speech,
                self.zone.label,
                self.board_offers,
                list(prec.get('active_dynamic_quests') or []),
            )
            self._say(f"[{legend_rec['name']}] {ans['reply']}")
            return ans
        if role == 'quest_broker':
            cid = guest_entry.get('id')
            if cid is not None:
                self._open_job_board_menu(int(cid), gname, guest_entry)
            return dict(broker=True)
        if not fid:
            if role == 'bounty':
                return self._assign_or_turn_in_bounty(guest_entry)
            if role in ('jedi', 'sith'):
                return self._join_faction(guest_entry, 'jedi_order' if role == 'jedi' else 'sith_academy')
            return None

        spec = factions_mod.FACTION_BY_ID.get(fid)
        rep = int((prec.get('reputation') or {}).get(fid, 0))
        _, rtitle = factions_mod.rank_for_reputation(spec, rep)
        if speech:
            res = self.ai_router.generate_npc_interaction(
                f"{spec.name} {role}", gname, lvl, rtitle, speech, self.zone.label
            )
            self._say(f"[{legend_rec['name']}] {res['reply']}")
        else:
            self._say(f"[{legend_rec['name']} — {legend_rec.get('title', role)}] {legend_rec.get('greeting', spec.join_blurb)}")
        if role == 'leader':
            return self._join_faction(guest_entry, fid)
        if role == 'officer':
            return self._assign_or_turn_in_faction_quest(guest_entry, fid)
        if role == 'secret':
            return self._handle_hidden_quest(guest_entry, fid)
        if role == 'quartermaster':
            ok_qm, qm_msg = factions_mod.can_access_faction_feature(prec, fid, min_rep=100)
            if not ok_qm and 'Blocked by rival' in qm_msg:
                self._say(f"[{legend_rec['name']}] {qm_msg}")
                return dict(quartermaster=False, faction=fid, blocked=True, reason='rival_conflict')
            perks = factions_mod.unlocked_perks_for_rep(spec, rep)
            if fid in (prec.get('affiliations') or ()):
                self._sync_faction_rank_and_perks(guest_entry, spec, prec)
                self._save_players()
            self._say(f"[{legend_rec['name']}] {spec.name} Armory ({rtitle}): {len(perks)} rank tier(s) active. Try '!perks' or '!rep'.")
            return dict(quartermaster=True, faction=fid, tiers=len(perks))
        return None

    def _sync_player_dynamic_journals(self, pname: str, *, guest_entry=None, notify: bool = True):
        prec = self._ensure_player(pname)
        quests = list(prec.get('active_dynamic_quests') or [])
        if not quests:
            return 0
        tref = pname
        if isinstance(guest_entry, dict) and guest_entry.get('id') is not None:
            tref = str(int(guest_entry['id']))
        pushed = 0
        for q in quests:
            if not isinstance(q, dict):
                continue
            payload = dq_mod.format_dynamic_quest_journal(q, notify=notify)
            b64 = base64.b64encode(json.dumps(payload, separators=(',', ':')).encode('utf-8')).decode('ascii')
            try:
                self._sandbox_op('journal_to', tref, b64)
                pushed += 1
            except RuntimeError:
                pass
        return pushed

    def _despawn_dynamic_quest_props(self, qid: str):
        sp = self.dq_spawns.pop(str(qid), None)
        if not isinstance(sp, dict):
            return
        ids = []
        for k in ('corpse_id', 'clue_id', 'salvage_id', 'champion_id'):
            if sp.get(k):
                ids.append(int(sp[k]))
        for arr_k in ('suspect_ids', 'node_ids'):
            for oid in (sp.get(arr_k) or ()):
                if oid:
                    ids.append(int(oid))
        for oid in ids:
            try:
                self._sandbox_op('remove_object', oid)
            except RuntimeError:
                try:
                    self._sandbox_op('kill', oid)
                except RuntimeError:
                    pass

    def _quest_spawn_spot(self, idx: int = 0):
        pool = list(getattr(self, 'outer_anchors', ()) or ())
        if not pool:
            pool = list(getattr(self, 'anchors', ()) or ())
        if not pool:
            hub = self.districts.get('hub_plaza') or (0.0, 0.0, 0.0)
            return (hub[0] + 4.0 + idx * 1.6, hub[1] + 2.5, hub[2])
        pt = pool[idx % len(pool)]
        return self._safe_point((float(pt[0]) + (idx % 3) * 0.9, float(pt[1]) - (idx % 2) * 0.9, float(pt[2])), clearance=0.75)

    def _materialize_player_quests_for_zone(self, pname: str, *, guest_entry=None):
        prec = self._ensure_player(pname)
        quests = list(prec.get('active_dynamic_quests') or [])
        if not quests:
            return 0
        hub_pt = self.districts.get('hub_plaza') or (0.0, 0.0, 0.0)
        made = 0
        for q in quests:
            if not isinstance(q, dict) or q.get('completed'):
                continue
            qid = str(q.get('qid') or q.get('id') or '')
            if not qid or qid in self.dq_spawns:
                continue
            arch = str(q.get('archetype') or '')
            target_z = str(q.get('target_zone') or q.get('origin_zone') or q.get('zone_id') or '').lower()
            origin_z = str(q.get('origin_zone') or q.get('zone_id') or '').lower()
            if arch == 'murder_investigation':
                if self.zone.zone_id not in (origin_z, target_z):
                    continue
                scene_spot = self._quest_spawn_spot(0)
                clue_spot = self._safe_point((scene_spot[0] + 1.6, scene_spot[1] + 1.1, scene_spot[2]), clearance=0.7)
                sp_rec = dict(zone_id=self.zone.zone_id, corpse_id=0, clue_id=0, suspect_ids=[])
                victim = str(q.get('victim_name') or q.get('victim') or 'Murdered Courier')[:36]
                try:
                    c_res = self._sandbox_op(
                        'spawn_placeable', dq_mod.PLC_CORPSE, f'dq_corpse_{qid}', f'dq_corpse_{qid}',
                        f'{scene_spot[0]:.2f}', f'{scene_spot[1]:.2f}', f'{scene_spot[2]:.2f}',
                        '0.0', '0', f'{victim} (Corpse)'
                    )
                    if c_res.get('id'):
                        sp_rec['corpse_id'] = int(c_res['id'])
                        self._sandbox_op('interact_register', int(c_res['id']), f'dq_corpse_{qid}')
                except RuntimeError:
                    pass
                try:
                    k_res = self._sandbox_op(
                        'spawn_placeable', dq_mod.PLC_METAL_CASE, f'dq_clue_{qid}', f'dq_clue_{qid}',
                        f'{clue_spot[0]:.2f}', f'{clue_spot[1]:.2f}', f'{clue_spot[2]:.2f}',
                        '0.0', '0', 'Encrypted Evidence Case'
                    )
                    if k_res.get('id'):
                        sp_rec['clue_id'] = int(k_res['id'])
                        self._sandbox_op('interact_register', int(k_res['id']), f'dq_clue_{qid}')
                except RuntimeError:
                    pass
                suspects = list(q.get('suspects') or ())
                for s_idx, sus in enumerate(suspects[:2]):
                    sname = str(sus.get('name') or f'Suspect {s_idx + 1}')
                    sspot = self._safe_point((hub_pt[0] - 2.6 + s_idx * 5.0, hub_pt[1] + 2.4, hub_pt[2]), clearance=0.75)
                    try:
                        sinfo = sandbox_mod.spawn_and_equip_bot(
                            self.host,
                            dict(name=sname, tag=f'dq_sus_{qid}_{s_idx}', class_key='scoundrel', faction='suspect'),
                        )
                        sid = int(sinfo['id'])
                        try:
                            self._sandbox_op('set_faction', sid, 5)
                        except RuntimeError:
                            pass
                        try:
                            self.host.cmd(f"moveto {float(sspot[0]):.2f} {float(sspot[1]):.2f} run=0 @dq_sus_{qid}_{s_idx}")
                        except RuntimeError:
                            pass
                        self._sandbox_op('interact_register', sid, f'dq_suspect_{qid}_{s_idx}')
                        sp_rec['suspect_ids'].append(sid)
                    except RuntimeError:
                        pass
                q['scene_pos'] = [round(scene_spot[0], 1), round(scene_spot[1], 1)]
                self.dq_spawns[qid] = sp_rec
                made += 1
            elif arch == 'salvage_recovery' and self.zone.zone_id == target_z:
                spot = self._quest_spawn_spot(1)
                try:
                    f_res = self._sandbox_op(
                        'spawn_placeable', dq_mod.PLC_FOOTLOCKER, f'dq_salvage_{qid}', f'dq_salvage_{qid}',
                        f'{spot[0]:.2f}', f'{spot[1]:.2f}', f'{spot[2]:.2f}',
                        '0.0', '0', 'Stranded Supply Cache'
                    )
                    if f_res.get('id'):
                        oid = int(f_res['id'])
                        self._sandbox_op('interact_register', oid, f'dq_salvage_{qid}')
                        self.dq_spawns[qid] = dict(zone_id=self.zone.zone_id, salvage_id=oid)
                        made += 1
                except RuntimeError:
                    pass
            elif arch == 'sabotage_sweep' and self.zone.zone_id == target_z:
                cnt = max(1, min(4, int(q.get('target_count') or 2)))
                nids = []
                for ni in range(cnt):
                    spot = self._quest_spawn_spot(ni + 2)
                    try:
                        n_res = self._sandbox_op(
                            'spawn_placeable', dq_mod.PLC_COMP_PANEL, f'dq_node_{qid}_{ni}', f'dq_node_{qid}_{ni}',
                            f'{spot[0]:.2f}', f'{spot[1]:.2f}', f'{spot[2]:.2f}',
                            '0.0', '1', f'Hostile Relay #{ni + 1}'
                        )
                        if n_res.get('id'):
                            oid = int(n_res['id'])
                            self._sandbox_op('interact_register', oid, f'dq_node_{qid}_{ni}')
                            nids.append(oid)
                    except RuntimeError:
                        pass
                if nids:
                    self.dq_spawns[qid] = dict(zone_id=self.zone.zone_id, node_ids=nids)
                    made += 1
            elif arch == 'bounty_execution' and self.zone.zone_id == target_z:
                spot = self._quest_spawn_spot(3)
                try:
                    lvl = self._effective_level(guest_entry) if guest_entry else 4
                    hp_val = 220 + lvl * 35
                    s_res = self._sandbox_op(
                        'spawn', 'g_darkjedi01', f'{spot[0]:.2f}', f'{spot[1]:.2f}', f'{spot[2]:.2f}',
                        f'dq_fug_{qid}', str(hp_val)
                    )
                    cid = int(s_res.get('id') or 0)
                    if cid:
                        try:
                            self._sandbox_op('set_faction', cid, 1)
                        except RuntimeError:
                            pass
                        self.dq_spawns[qid] = dict(zone_id=self.zone.zone_id, champion_id=cid)
                        made += 1
                except RuntimeError:
                    pass
        return made

    def _accept_dynamic_quest(self, pname: str, guest_entry: dict, quest: dict):
        prec = self._ensure_player(pname, mark_dirty=True)
        quests = list(prec.get('active_dynamic_quests') or [])
        qid = str(quest.get('qid') or quest.get('id') or '')
        if any(str(q.get('qid') or q.get('id') or '') == qid for q in quests):
            self._say(f"{pname}: contract '{quest.get('title')}' is already active in your Journal (J).")
            return False
        active_incomplete = [q for q in quests if not q.get('completed')]
        if len(active_incomplete) >= 3:
            self._say(f"{pname}: max 3 active dynamic contracts — finish or !abandon one first.")
            return False
        qcopy = json.loads(json.dumps(quest))
        quests.append(qcopy)
        prec['active_dynamic_quests'] = quests
        self._dirty_players.add(pname)
        self._materialize_player_quests_for_zone(pname, guest_entry=guest_entry)
        self._sync_player_dynamic_journals(pname, guest_entry=guest_entry, notify=True)
        self._save_players()
        tz = str(qcopy.get('target_zone') or qcopy.get('origin_zone') or qcopy.get('zone_id') or '')
        brief = qcopy.get('briefing') or qcopy.get('objective') or ''
        self._say(
            f"[CONTRACT ACCEPTED] {pname}: '{qcopy['title']}' added to KotOR Journal [J] -> Sector {tz} ({brief})."
        )
        return True

    def _complete_dynamic_quest(self, pname: str, guest_entry: dict, quest: dict, resolution: str = 'standard'):
        if quest.get('completed'):
            return False
        prec = self._ensure_player(pname, mark_dirty=True)
        cid = guest_entry.get('id') if isinstance(guest_entry, dict) else None
        tref = str(int(cid)) if cid is not None else pname
        rw = dict(quest.get('rewards') or {})
        xp_amt = max(50, int(quest.get('xp_reward') or rw.get('xp') or 450))
        cr_amt = max(25, int(quest.get('credit_reward') or rw.get('credits') or 250))
        rep_amt = int(quest.get('rep_reward') or rw.get('reputation') or 100)
        inf_amt = int(quest.get('influence_reward') or rw.get('influence') or 2)
        op_amt = int(quest.get('opinion_reward') or rw.get('opinion') or 8)
        align_d = int(quest.get('alignment_delta') or rw.get('alignment_delta') or 0)
        rpair = quest.get('reward_item') or ()
        item_tpl = str((rpair[0] if isinstance(rpair, (list, tuple)) and rpair else '') or rw.get('item_tpl') or 'g_i_medeqpmnt04')
        grant_item = True

        if resolution == 'bribe':
            cr_amt += max(300, int(quest.get('bribe_credits') or cr_amt // 2))
            rep_amt = max(20, rep_amt // 3)
            op_amt = -10
            align_d = -12
            quest['outcome'] = 'bribed'
        elif resolution == 'false_accuse':
            xp_amt = max(50, xp_amt // 4)
            cr_amt = 0
            rep_amt = -40
            inf_amt = -1
            op_amt = -20
            align_d = -8
            grant_item = False
            quest['outcome'] = 'false_verdict'
        else:
            quest['outcome'] = 'righteous_conviction' if quest.get('archetype') == 'murder_investigation' else 'completed'

        xp_got = 0
        if guest_entry is not None:
            xp_got = self._grant_xp_and_credits(guest_entry, xp_amt, cr_amt)
            if grant_item and item_tpl and not is_unique_item(item_tpl):
                self._give_item_to_guest(tref, item_tpl)
            if resolution != 'false_accuse' and getattr(self, 'craft_mgr', None) is not None:
                self.craft_mgr.grant_salvage_core(pname, 'salvage_core_t1', 1)
                planet = getattr(self.zone, 'planet', 'Dantooine') or 'Dantooine'
                sv = craft_mod.roll_planet_survey(self.craft_mgr.server_seed, planet, craft_mod.current_epoch_index())
                self.craft_mgr.add_material_lot(pname, 'ore', planet, sv, 1)
        else:
            prec['xp_granted'] = int(prec.get('xp_granted') or 0) + xp_amt
            prec['credits_granted'] = int(prec.get('credits_granted') or 0) + cr_amt

        fid = str(quest.get('faction_id') or rw.get('faction_id') or '').strip()
        if not fid:
            fid = dq_mod._default_faction_for_planet(self.zone.planet)[0]
        if fid and fid in factions_mod.FACTION_BY_ID:
            factions_mod.apply_reputation_delta(prec, fid, rep_amt)
            if guest_entry is not None:
                self._sync_faction_rank_and_perks(guest_entry, factions_mod.FACTION_BY_ID[fid], prec)

        prec['influence'] = int(prec.get('influence') or 0) + inf_amt
        patron = str(quest.get('patron_name') or quest.get('patron') or self.zone.planet)
        opinions = dict(prec.get('npc_opinions') or {})
        opinions[patron] = max(-100, min(100, int(opinions.get(patron, 0)) + op_amt))
        prec['npc_opinions'] = opinions

        cur_align = int(prec.get('alignment', 50))
        new_align = max(0, min(100, cur_align + align_d))
        prec['alignment'] = new_align
        if guest_entry is not None and align_d != 0:
            try:
                self._sandbox_op('set_align', tref, new_align)
            except RuntimeError:
                pass

        quest['completed'] = True
        prec['quests_completed'] = int(prec.get('quests_completed') or 0) + 1
        prec['dynamic_quests_completed'] = int(prec.get('dynamic_quests_completed') or 0) + 1
        self._dirty_players.add(pname)
        self._despawn_dynamic_quest_props(str(quest.get('qid') or quest.get('id') or ''))
        self._sync_player_dynamic_journals(pname, guest_entry=guest_entry, notify=True)
        self._save_players()
        tag_lbl = '[BOTCHED ARBITRATION]' if resolution == 'false_accuse' else '[CONTRACT COMPLETE]'
        item_note = f", Item={item_tpl}" if grant_item else ', No Bonus Gear'
        self._say(
            f"{tag_lbl} {pname} resolved '{quest.get('title')}': "
            f"+{xp_got or xp_amt} XP, +{cr_amt} cr{item_note}, {rep_amt:+d} Rep({fid or 'Local'}), "
            f"{inf_amt:+d} Influence, Opinion({patron})={opinions[patron]}, Align={new_align}."
        )
        return True

    def _open_job_board_menu(self, cid: int, pname: str, guest_entry: dict):
        prec = self._ensure_player(pname)
        lvl = self._effective_level(guest_entry)
        if not self.board_offers:
            self.board_offers = dq_mod.generate_board_offers(
                self.ai_router,
                self.zone,
                self.rng,
                planet_hunting_zone=sandbox_mod.PLANET_HUNTING_ZONE.get(self.zone.planet),
                player_level=lvl,
            )
        active = [q for q in (prec.get('active_dynamic_quests') or []) if not q.get('completed')]
        rows = []
        actions = []
        for idx, off in enumerate(self.board_offers[:3]):
            rows.append(f"{idx + 1}. {off['title']} ({off.get('target_zone', '')})"[:62])
            actions.append(lambda p=pname, g=guest_entry, q=off: self._accept_dynamic_quest(p, g, q))
        rows.append('4. New Murder Investigation (Arbiter)')
        def _spawn_murder(p=pname, g=guest_entry, l=lvl):
            m_q = dq_mod.generate_on_spot_quest(
                self.ai_router,
                self.zone,
                'murder_investigation',
                p,
                l,
                rng=self.rng,
                planet_hunting_zone=sandbox_mod.PLANET_HUNTING_ZONE.get(self.zone.planet),
            )
            self._accept_dynamic_quest(p, g, m_q)
        actions.append(_spawn_murder)
        if active:
            rows.append(f"5. Inspect Active ({active[0]['title']})"[:62])
            actions.append(lambda q=active[0], p=pname: self._say(f"[ACTIVE CASE] {p}: {q['title']} | {q.get('briefing') or q.get('objective') or ''}"))
        else:
            rows.append('5. Refresh Local Job Board')
            def _refresh(c=cid, p=pname, g=guest_entry, l=lvl):
                self.board_offers = dq_mod.generate_board_offers(
                    self.ai_router,
                    self.zone,
                    self.rng,
                    planet_hunting_zone=sandbox_mod.PLANET_HUNTING_ZONE.get(self.zone.planet),
                    player_level=l,
                )
                self._open_job_board_menu(c, p, g)
            actions.append(_refresh)
        spec = {
            'button': 'Job Board',
            'title': f'{self.zone.planet.upper()} JOB BOARD'[:40],
            'text': f'Active Dynamic Contracts: {len(active)}/3\nSelect a generated contract or Murder Arbitration (updates KotOR Journal [J]):',
            'rows': rows,
            'back': 'Close',
        }
        self.send_remote_menu(cid, spec, actions)

    def _apply_starting_world(self, pname: str, guest_entry: dict, raw_zone: str, *, allow_already_chosen: bool = False):
        prec = self._ensure_player(pname, mark_dirty=True)
        if prec.get('origin_chosen') and not allow_already_chosen:
            return False
        mode = self.config.galaxy_mode
        default_zid = '301nar' if mode == 'k2' else 'tar_m02aa'
        zid = sandbox_mod.resolve_starting_zone(raw_zone)
        if not zid or zid == 'choose' or zid not in sandbox_mod.ZONE_BY_ID:
            zid = default_zid
        zspec = sandbox_mod.ZONE_BY_ID[zid]
        if mode == 'k1' and zspec.game_id != 'k1':
            self._say(f"{pname}: {zspec.label} requires Combined or KotOR II server mode; starting on {default_zid}.")
            zspec = sandbox_mod.ZONE_BY_ID[default_zid]
        elif mode == 'k2' and zspec.game_id != 'k2':
            self._say(f"{pname}: {zspec.label} requires Combined or KotOR I server mode; starting on {default_zid}.")
            zspec = sandbox_mod.ZONE_BY_ID[default_zid]
        prec['origin_chosen'] = True
        prec['starting_zone'] = zspec.zone_id
        prec['ship_planet'] = sandbox_mod.PLANET_SPACEPORT.get(zspec.planet, zspec.zone_id)
        self._dirty_players.add(pname)
        self._save_players()
        if zspec.zone_id != self.zone.zone_id:
            return self._travel_to_zone(
                pname,
                zspec.zone_id,
                guest_entry=guest_entry,
                bypass_cross_planet_check=True,
            )
        self._say(f"[STARTING WORLD] {pname} begins their journey on {zspec.label}.")
        return True

    def _open_starting_world_menu(self, cid: int, pname: str, guest_entry: dict, page: int = 0):
        worlds = list(sandbox_mod.starting_worlds_for_mode(self.config.galaxy_mode))
        if len(worlds) <= 5:
            rows = [f"{i + 1}. {w['planet']} ({w['zone_id']})"[:62] for i, w in enumerate(worlds)]
            actions = [
                lambda p=pname, g=guest_entry, z=w['zone_id']: self._apply_starting_world(p, g, z, allow_already_chosen=False)
                for w in worlds
            ]
            title = 'CHOOSE STARTING WORLD'
        else:
            page_size = 4
            total_pages = (len(worlds) + page_size - 1) // page_size
            cur_page = int(page) % total_pages
            chunk = worlds[cur_page * page_size:(cur_page + 1) * page_size]
            rows = [
                f"{i + 1}. [{w.get('game_id', 'k1').upper()}] {w['planet']} ({w['zone_id']})"[:62]
                for i, w in enumerate(chunk)
            ]
            actions = [
                lambda p=pname, g=guest_entry, z=w['zone_id']: self._apply_starting_world(p, g, z, allow_already_chosen=False)
                for w in chunk
            ]
            next_page = (cur_page + 1) % total_pages
            rows.append(f"{len(chunk) + 1}. More Worlds (Page {next_page + 1}/{total_pages})"[:62])
            actions.append(
                lambda c=cid, p=pname, g=guest_entry, np=next_page: self._open_starting_world_menu(c, p, g, page=np)
            )
            title = f'CHOOSE STARTING WORLD ({cur_page + 1}/{total_pages})'[:40]
        spec = {
            'button': 'Origin World',
            'title': title,
            'text': 'Pick the planet where your character begins.\nEach world pairs a Safe Hub with an adjacent Hunting Ground:',
            'rows': rows,
            'back': f'Stay ({self.zone.planet})'[:16],
        }
        self.send_remote_menu(cid, spec, actions)

    def _resolve_murder_verdict(self, pname: str, guest_entry: dict, quest: dict, suspect_idx: int, mode: str = 'accuse'):
        if quest.get('completed'):
            self._say(f"{pname}: case '{quest.get('title')}' is already closed.")
            return False
        suspects = list(quest.get('suspects') or ())
        if not (0 <= suspect_idx < len(suspects)):
            self._say(f"{pname}: no suspect #{suspect_idx + 1} in '{quest.get('title')}'.")
            return False
        suspect = suspects[suspect_idx]
        if not (quest.get('corpse_examined') and quest.get('evidence_examined')):
            self._say(
                f"[ARBITER] {pname}: inspect BOTH the Victim Corpse and Evidence Case at the crime scene before delivering a verdict!"
            )
            return False
        if mode == 'bribe':
            self._say(
                f"[CORRUPT VERDICT] {pname} pockets {quest.get('bribe_credits', 400)} hush-money credits from {suspect['name']} and buries the file!"
            )
            return self._complete_dynamic_quest(pname, guest_entry, quest, resolution='bribe')
        culprit_idx = int(quest.get('culprit_index', 0))
        if suspect_idx == culprit_idx:
            self._say(
                f"[JUSTICE SERVED] {pname} exposed {suspect['name']} with physical forensics!"
            )
            return self._complete_dynamic_quest(pname, guest_entry, quest, resolution='standard')
        self._say(
            f"[FALSE ACCUSATION] {pname} falsely condemned {suspect['name']}! The real killer slipped away."
        )
        return self._complete_dynamic_quest(pname, guest_entry, quest, resolution='false_accuse')

    def _open_murder_suspect_menu(self, cid: int, pname: str, guest_entry: dict, quest: dict, suspect_idx: int):
        suspects = list(quest.get('suspects') or ())
        if not (0 <= suspect_idx < len(suspects)):
            return
        sus = suspects[suspect_idx]
        bribe_amt = int(quest.get('bribe_credits') or 350)
        evidence_note = (
            'Scene Evidence: BODY + CLUE VERIFIED.'
            if (quest.get('corpse_examined') and quest.get('evidence_examined'))
            else 'Warning: Inspect victim corpse & evidence case before accusing!'
        )
        spec = {
            'button': 'Interrogate',
            'title': f"SUSPECT: {sus.get('name', 'Suspect')}"[:40],
            'text': f"Case: {quest.get('title')}\nRole: {sus.get('title', 'Witness')}\n{evidence_note}",
            'rows': [
                '1. Ask for Alibi (Statement)',
                '2. Press with Forensics (Testimony)',
                f"3. Accuse {sus.get('name', 'Suspect')} of Murder"[:62],
                f'4. Take Hush Money ({bribe_amt} cr, Dark)'[:62],
            ],
            'back': 'Leave',
        }
        def _ask(mode):
            interr = list(quest.get('interrogated') or [])
            if suspect_idx not in interr:
                interr.append(suspect_idx)
                quest['interrogated'] = interr
            line = dq_mod.interrogate_suspect(self.ai_router, quest, suspect_idx, mode, pname, self.zone.label)
            self._say(f"[{sus.get('name')}] {line}")
        self.send_remote_menu(
            cid,
            spec,
            [
                lambda: _ask('alibi'),
                lambda: _ask('confront'),
                lambda p=pname, g=guest_entry, q=quest, idx=suspect_idx: self._resolve_murder_verdict(p, g, q, idx, mode='accuse'),
                lambda p=pname, g=guest_entry, q=quest, idx=suspect_idx: self._resolve_murder_verdict(p, g, q, idx, mode='bribe'),
            ],
        )

    def _assign_or_turn_in_bounty(self, guest_entry):
        g = guest_entry.get('guest') or {}
        gname = g.get('name') or guest_entry.get('name')
        prec = self._ensure_player(gname)
        q = prec.get('active_quest')
        if q and q.get('kills', 0) >= q.get('target', 3):
            xp_got = self._grant_xp_and_credits(guest_entry, 650, 300)
            prec['quests_completed'] += 1
            prec['active_quest'] = None
            if not prec.get('awakened'):
                prec['rank'] = f"Veteran Merc (T{min(5, prec['quests_completed'])})"
            elif prec['faction'] == 'jedi' and prec['quests_completed'] >= 4:
                prec['rank'] = 'Jedi Knight'
            elif prec['faction'] == 'sith' and prec['quests_completed'] >= 4:
                prec['rank'] = 'Sith Marauder'
            self._save_players()
            self._say(f"[BOUNTY COMPLETE] {gname} earned {xp_got} XP, 300 cr — Rank: {prec['rank']}!")
            return dict(completed=True, rank=prec['rank'])
        if q:
            self._say(f"{gname}, bounty active: {q['title']} ({q['kills']}/{q['target']} kills).")
            return dict(assigned=False, quest=q)
        lvl = self._effective_level(guest_entry)
        res = self.ai_router.generate_npc_interaction('bounty', gname, lvl, prec['rank'], 'Need a bounty contract.', self.zone.label)
        target = max(2, min(6, int(res.get('target_count') or 3)))
        title = res.get('quest_title') or 'Clear Wild Packs & Raiders'
        prec['active_quest'] = dict(title=title, target=target, kills=0)
        self._save_players()
        self._say(f"[NEW BOUNTY] {gname}: {title} ({target} camp kills). {res['reply']}")
        return dict(assigned=True, quest=prec['active_quest'])

    def _process_chat_and_clicks(self, net, by_id=None):
        by_id = by_id or {}
        clients = net.get('clients') or []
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

        try:
            chat_lines = self.host.cmd('coopchat 100').get('output', [])
        except RuntimeError:
            chat_lines = []
        prev = self.seen_chat_window
        overlap = 0
        for k in range(min(len(prev), len(chat_lines)), 0, -1):
            if list(prev[-k:]) == list(chat_lines[:k]):
                overlap = k
                break
        new_lines = list(chat_lines[overlap:])
        self.seen_chat_window = list(chat_lines)

        now = time.monotonic()
        for line in new_lines:
            if ':' not in line:
                continue
            speaker, _, body = line.partition(':')
            speaker = speaker.strip()
            msg = body.strip()
            if speaker in ('Server', '') or not msg:
                continue
            guest = self._find_guest_by_name(clients, speaker)
            if not guest:
                continue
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
                if dq_mod.looks_like_quest_inquiry(msg):
                    gpos = (guest.get('guest') or {}).get('position') or self.districts.get('hub_plaza') or (0.0, 0.0, 0.0)
                    cand = None
                    best_d = 18.5
                    pool_npcs = list(self.hub_legends.values())
                    if isinstance(self.quest_broker, dict):
                        pool_npcs.insert(0, self.quest_broker)
                    for nrec in pool_npcs:
                        npos = nrec.get('pos')
                        d = math.dist(gpos[:2], npos[:2]) if (isinstance(npos, (list, tuple)) and len(npos) >= 2 and isinstance(gpos, (list, tuple)) and len(gpos) >= 2) else 5.0
                        if d <= best_d:
                            best_d = d
                            cand = nrec
                    if cand is not None:
                        prec = self._ensure_player(speaker)
                        lvl = self._effective_level(guest)
                        if not self.board_offers and self.zone.zone_id != sandbox_mod.EBON_HAWK_ZONE_ID:
                            self.board_offers = dq_mod.generate_board_offers(
                                self.ai_router,
                                self.zone,
                                self.rng,
                                planet_hunting_zone=sandbox_mod.PLANET_HUNTING_ZONE.get(self.zone.planet),
                                player_level=lvl,
                            )
                        ans = dq_mod.answer_npc_with_quest_board(
                            self.ai_router,
                            str(cand.get('name') or 'Arbiter'),
                            str(cand.get('role') or 'arbiter'),
                            speaker,
                            lvl,
                            str(prec.get('rank') or 'Traveller'),
                            msg,
                            self.zone.label,
                            self.board_offers,
                            list(prec.get('active_dynamic_quests') or []),
                        )
                        self._say(f"[{cand['name']}] {ans['reply']}")
                continue
            self._active_guest_names.add(speaker)
            verb, _, arg_rest = msg.partition(' ')
            vlow = verb.lower()
            arg = arg_rest.strip()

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
            elif vlow == '!_menu':
                try:
                    pick_idx = int(arg.strip())
                except ValueError:
                    continue
                cid_num = guest.get('id')
                actions = None
                if cid_num is not None and int(cid_num) in self._pending_menus:
                    actions = self._pending_menus.pop(int(cid_num), None)
                elif speaker in self._pending_menus:
                    actions = self._pending_menus.pop(speaker, None)
                if actions and 0 <= pick_idx < len(actions):
                    fn = actions[pick_idx]
                    if callable(fn):
                        fn()
                continue
            elif vlow == '!flashpoint':
                if self.zone.zone_id == sandbox_mod.EBON_HAWK_ZONE_ID:
                    sinfo = self._ship_instance_for(speaker, refresh_owner=True)
                    if not sinfo['is_captain']:
                        self._say_to_player(
                            speaker,
                            guest,
                            f"[EBON HAWK] Only Party Leader {sinfo['owner']} can launch Flashpoints from {sinfo['owner']}'s Ebon Hawk.",
                        )
                        continue
                    self._chart_ebon_hawk_course(speaker, 'fp_enclave', clients)
                    self._disembark_ebon_hawk_crew(speaker, guest, 'fp_enclave', clients)
                else:
                    self._say(f"[EBON HAWK REQUIRED] {speaker}: board the Ebon Hawk ('!board' at any Spaceport) and chart Flashpoint from the Galaxy Map.")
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
            elif vlow == '!board' and not arg:
                self._travel_to_zone(speaker, sandbox_mod.EBON_HAWK_ZONE_ID, guest_entry=guest)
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
                if not self.board_offers and self.zone.zone_id != sandbox_mod.EBON_HAWK_ZONE_ID:
                    self.board_offers = dq_mod.generate_board_offers(
                        self.ai_router,
                        self.zone,
                        self.rng,
                        planet_hunting_zone=sandbox_mod.PLANET_HUNTING_ZONE.get(self.zone.planet),
                        player_level=lvl,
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
                    self.board_offers = dq_mod.generate_board_offers(
                        self.ai_router,
                        self.zone,
                        self.rng,
                        planet_hunting_zone=sandbox_mod.PLANET_HUNTING_ZONE.get(self.zone.planet),
                        player_level=lvl,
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
                    '!guild | !g | /w <p> | !r | !recap | !status | !jobs | !party | !rift | !travel <z> | !boss'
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
            elif vlow == '!re':
                craft_mod.handle_re_command(self, speaker, guest, arg)
            elif vlow == '!repair':
                craft_mod.handle_repair_command(self, speaker, guest, arg)
            elif vlow == '!respec':
                _, msg = econ_mod.respec_player(self, guest, speaker, confirm=(arg.strip().lower() == 'confirm'))
                self._say(msg)
            elif vlow == '!taunt':
                comlink_mod.taunt_nearest_hostile(self, guest, speaker)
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
                    self._say(f"{speaker}: no faction standings yet. Use '!factions' or '!join <faction>'.")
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
                if not arg:
                    npc_names = ', '.join(f"{r['name']}({r['role']})" for r in self.hub_legends.values())
                    self._say(f"{speaker}: NPCs here: {npc_names or 'none'}. Use '!talk <role_or_name> [message]'.")
                else:
                    who_q, _, speech_q = arg.partition(' ')
                    wlow = who_q.lower()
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
                if req_cls not in STARTER_KITS:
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
                if self.zone.zone_id == sandbox_mod.EBON_HAWK_ZONE_ID:
                    sinfo = self._ship_instance_for(speaker, refresh_owner=True)
                    if not sinfo['is_captain']:
                        self._say_to_player(
                            speaker,
                            guest,
                            f"[EBON HAWK] Only Party Leader {sinfo['owner']} can pilot {sinfo['owner']}'s Ebon Hawk (or '!party leave' to fly solo).",
                        )
                        continue
                    spec_dest = sandbox_mod.resolve_zone(arg)
                    dest_id = spec_dest.zone_id if spec_dest is not None else str(arg or '').strip().lower()
                    if self._chart_ebon_hawk_course(speaker, dest_id, clients):
                        self._disembark_ebon_hawk_crew(speaker, guest, dest_id, clients)
                else:
                    self._travel_to_zone(speaker, arg, guest_entry=guest)
            elif vlow == '!bounty':
                self._assign_or_turn_in_bounty(guest)
            elif vlow == '!jedi':
                self._join_faction(guest, 'jedi_order')
            elif vlow == '!sith':
                self._join_faction(guest, 'sith_academy')
            elif vlow in ('!tech', '!spec', '!commando', '!hunter', '!gunslinger'):
                self._say(
                    f"{speaker}: {vlow} chat commands are retired — use quickbar Ion/Sonic/Thermal Grenades in combat "
                    "and Row 2 on any Operations Board for Level 8+ Class Promotion."
                )
            elif vlow == '!ask':
                lvl = self._effective_level(guest)
                prec = self._ensure_player(speaker)
                res = self.ai_router.generate_npc_interaction('envoy', speaker, lvl, prec['rank'], arg, self.zone.label)
                self._say(f"[ENVOY] {res['reply']}")
            else:
                self._say(f"{speaker}: unknown command '{verb}'. Type !help.")

    def _transfer_player_or_party(self, speaker, guest_entry, target_zone, clients):
        """Transfer `speaker` — or their entire local custom party — to `target_zone`."""
        party = self._party_of(speaker)
        if party and self.transfer_callback is not None and clients:
            to_move = []
            for mname in list(party.get('members') or ()):
                ge = self._find_guest_by_name(clients, mname)
                if ge is not None:
                    to_move.append((mname, ge))
            if to_move:
                moved = False
                for mname, ge in to_move:
                    if self._travel_to_zone(mname, target_zone, guest_entry=ge):
                        moved = True
                return moved
        return self._travel_to_zone(speaker, target_zone, guest_entry=guest_entry)

    def _disembark_ebon_hawk_crew(self, speaker, guest_entry, dest_id: str, clients):
        """Disembark from the Ebon Hawk: Party Leader moves all aboard party members together; others move solo."""
        sinfo = self._ship_instance_for(speaker, refresh_owner=True)
        dest_spec = sandbox_mod.ZONE_BY_ID.get(dest_id)
        dest_lbl = dest_spec.label if dest_spec else dest_id
        live_clients = clients
        try:
            net = self.host.state('netstatus')
            if isinstance(net, dict) and net.get('clients') is not None:
                live_clients = net.get('clients') or ()
        except RuntimeError:
            pass
        if sinfo['mode'] == 'party' and sinfo['is_captain'] and self.transfer_callback is not None and live_clients:
            party = self._party_of(speaker)
            members = list(party.get('members') or ()) if party else [speaker]
            to_move = []
            for mname in members:
                ge = self._find_guest_by_name(live_clients, mname)
                if ge is not None:
                    to_move.append((mname, ge))
            if to_move:
                crew_names = [m for m, _ in to_move]
                if dest_id in ('raid_star_forge', 'raid_ravager', 'raid_trayus', 'raid_revan') and self._raid_level_block(dest_id, speaker, guest_entry, crew_names):
                    return False
                if self._raid_attunement_block(dest_id, speaker, guest_entry, crew_names):
                    return False
                self._say_to_ship(
                    speaker,
                    f"[EBON HAWK] {speaker}'s crew ({len(to_move)}) disembarking together at {dest_lbl}!",
                )
                moved = False
                for mname, ge in to_move:
                    if self._travel_to_zone(mname, dest_id, guest_entry=ge):
                        moved = True
                return moved
        return self._travel_to_zone(speaker, dest_id, guest_entry=guest_entry)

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
        if avail < 200:
            self._say(f'{speaker}: Kolto Supply Crate costs 200 cr (you have {avail} cr).')
            return False
        try:
            res = self._sandbox_op('grant', tref, 0, -200, '-')
        except RuntimeError as err:
            self._say(f'{speaker}: Kolto Supply requisition failed ({err}).')
            return False
        new_cr = int(res['credits']) if isinstance(res, dict) and 'credits' in res else max(0, avail - 200)
        prec['server_credits'] = new_cr
        self._dirty_players.add(speaker)
        self._save_players()
        crystal_tpl = 'u_l_crys_01' if getattr(self.zone, 'game_id', 'k1') == 'k2' else 'g_w_sbrcrstl01'
        crystal_name = 'Focusing Crystal' if crystal_tpl == 'u_l_crys_01' else 'Adegan Crystal'
        self._give_item_to_guest(tref, 'g_i_medeqpmnt04')
        self._give_item_to_guest(tref, crystal_tpl)
        self._say(f'[SUPPLY] {speaker} requisitioned Advanced Medpac & {crystal_name} (-200 cr, {new_cr} cr left)!')
        return True

    def _poll_interactions(self, clients, by_id, now):
        try:
            res = self._sandbox_op('interact_poll')
        except RuntimeError:
            return
        events = (res or {}).get('events') or ()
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
                        row_lbl = (
                            f"1. Board {sinfo['owner'][:18]}'s Ebon Hawk"[:62]
                            if (sinfo['mode'] == 'party' and not sinfo['is_captain'])
                            else '1. Board Your Ebon Hawk (Extract)'
                        )
                        hdr_lbl = 'RAID EXTRACTION' if self.zone.kind == 'raid' else 'FLASHPOINT EXTRACTION'
                        spec = {
                            'button': 'Ebon Hawk',
                            'title': hdr_lbl,
                            'text': f'Active Operation: {self.zone.label}\n\nBoard the Ebon Hawk to extract from the operation:',
                            'rows': [
                                row_lbl,
                            ],
                            'back': 'Close',
                        }
                        callbacks = [
                            lambda g=guest, p=pname: self._travel_to_zone(p, sandbox_mod.EBON_HAWK_ZONE_ID, guest_entry=g),
                        ]
                        self.send_remote_menu(int(cid), spec, callbacks)
                        continue
                    role = 'ebon_board' if self.zone.zone_id in sandbox_mod.PLANET_SPACEPORT.values() else 'local_transit'

                local_zones = sandbox_mod.same_planet_zones(self.zone.zone_id)
                if role == 'ebon_board':
                    sinfo = self._ship_instance_for(pname, refresh_owner=True)
                    if sinfo['mode'] == 'party' and not sinfo['is_captain']:
                        row_board = f"1. Board {sinfo['owner'][:16]}'s Ebon Hawk"[:62]
                        board_desc = (
                            f"Docked Sector: {self.zone.label}\n\n"
                            f"Walk onto Party Leader {sinfo['owner']}'s Ebon Hawk to travel together:"
                        )
                    elif sinfo['mode'] == 'party':
                        row_board = '1. Board Your Ebon Hawk (Party)'
                        board_desc = (
                            f"Docked Sector: {self.zone.label}\n\n"
                            f"Board your Ebon Hawk. Party members walking aboard travel with you:"
                        )
                    else:
                        row_board = '1. Board Your Ebon Hawk (Solo)'
                        board_desc = (
                            f"Docked Sector: {self.zone.label}\n\n"
                            f"Board your own private Ebon Hawk instance to travel solo:"
                        )
                    rows = [row_board]
                    callbacks = [
                        lambda g=guest, p=pname: self._travel_to_zone(p, sandbox_mod.EBON_HAWK_ZONE_ID, guest_entry=g),
                    ]
                    for idx_z, sz in enumerate(local_zones[:4], 2):
                        rows.append(f'{idx_z}. Travel: {sz.label}'[:62])
                        callbacks.append(lambda g=guest, p=pname, z=sz.zone_id: self._travel_to_zone(p, z, guest_entry=g))
                    spec = {
                        'button': 'Ebon Hawk',
                        'title': 'EBON HAWK DOCKING BAY',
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
                        f"Your Ebon Hawk — Plotted Course: {dest_lbl}\n\n"
                        f"Launch down the ramp to travel together with your Strike Party ({max(1, aboard_n)} aboard), or re-chart the Galaxy Map:"
                    )
                    row2 = '2. Open Cockpit Galaxy Map'
                elif sinfo['mode'] == 'party':
                    row1 = f'1. Step Off Ramp Alone: {dest_lbl}'[:62]
                    ramp_txt = (
                        f"{sinfo['owner']}'s Ebon Hawk — Plotted Course: {dest_lbl}\n\n"
                        f"Party Leader {sinfo['owner']} flies the ship cleanly for everyone aboard, or you may step off alone:"
                    )
                    row2 = "2. View Captain's Nav Console"
                else:
                    row1 = f'1. Disembark Solo: {dest_lbl}'[:62]
                    ramp_txt = (
                        f"Your Ebon Hawk (Solo) — Plotted Course: {dest_lbl}\n\n"
                        f"Walk down the ramp to land solo at this destination, or re-chart the Galaxy Map:"
                    )
                    row2 = '2. Open Cockpit Galaxy Map'
                spec = {
                    'button': 'Boarding Ramp',
                    'title': 'EBON HAWK BOARDING RAMP',
                    'text': ramp_txt,
                    'rows': [
                        row1,
                        row2,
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
            elif role == 'module_transition':
                target_mod = str(ev.get('tag') or '').strip().lower()
                if target_mod == sandbox_mod.EBON_HAWK_ZONE_ID:
                    self._travel_to_zone(pname, sandbox_mod.EBON_HAWK_ZONE_ID, guest_entry=guest)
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
            elif role.startswith('vc_'):
                vendors_mod.open_consignment_vendor_menu(self, int(cid), pname, guest, vendor_id=f'hub_{role[3:]}')
            elif role.startswith('pv_'):
                vendors_mod.open_player_vendor_menu(self, int(cid), pname, guest, vendor_id=role[3:])
            elif role.startswith('craft_node_'):
                craft_mod.handle_node_harvest(self, int(cid), pname, guest, role)
            elif role == 'craft_bench':
                craft_mod.open_workbench_menu(self, int(cid), pname, guest)
            elif role.startswith('dq_corpse_'):
                qid = role[len('dq_corpse_'):]
                prec = self._ensure_player(pname, mark_dirty=True)
                q = next((x for x in (prec.get('active_dynamic_quests') or []) if str(x.get('qid') or x.get('id') or '') == qid and not x.get('completed')), None)
                if q is not None:
                    q['corpse_examined'] = True
                    note = q.get('corpse_note') or q.get('forensics_body') or 'Precision vibroblade wound noted.'
                    clues = list(q.get('clues_found') or [])
                    if note and note not in clues:
                        clues.append(note)
                    q['clues_found'] = clues
                    self._dirty_players.add(pname)
                    self._sync_player_dynamic_journals(pname, guest_entry=guest, notify=True)
                    self._save_players()
                    self._say(f"[FORENSICS] {pname} examined {q.get('victim_name') or q.get('victim') or 'the victim'}: {note}")
            elif role.startswith('dq_clue_'):
                qid = role[len('dq_clue_'):]
                prec = self._ensure_player(pname, mark_dirty=True)
                q = next((x for x in (prec.get('active_dynamic_quests') or []) if str(x.get('qid') or x.get('id') or '') == qid and not x.get('completed')), None)
                if q is not None:
                    q['evidence_examined'] = True
                    note = q.get('evidence_note') or q.get('forensics_clue') or 'Encrypted dock log matched.'
                    clues = list(q.get('clues_found') or [])
                    if note and note not in clues:
                        clues.append(note)
                    q['clues_found'] = clues
                    self._dirty_players.add(pname)
                    self._sync_player_dynamic_journals(pname, guest_entry=guest, notify=True)
                    self._save_players()
                    self._say(f"[EVIDENCE] {pname} decrypted datalog: {note}")
            elif role.startswith('dq_suspect_'):
                rest = role[len('dq_suspect_'):]
                qid, _, s_str = rest.rpartition('_')
                prec = self._ensure_player(pname)
                q = next((x for x in (prec.get('active_dynamic_quests') or []) if str(x.get('qid') or x.get('id') or '') == qid and not x.get('completed')), None)
                if q is not None and s_str.isdigit():
                    self._open_murder_suspect_menu(int(cid), pname, guest, q, int(s_str))
            elif role.startswith('dq_salvage_'):
                qid = role[len('dq_salvage_'):]
                prec = self._ensure_player(pname, mark_dirty=True)
                q = next((x for x in (prec.get('active_dynamic_quests') or []) if str(x.get('qid') or x.get('id') or '') == qid and not x.get('completed')), None)
                if q is not None:
                    q['progress'] = int(q.get('target_count') or 1)
                    self._complete_dynamic_quest(pname, guest, q, resolution='standard')
            elif role.startswith('dq_node_'):
                rest = role[len('dq_node_'):]
                qid, _, _nidx = rest.rpartition('_')
                prec = self._ensure_player(pname, mark_dirty=True)
                q = next((x for x in (prec.get('active_dynamic_quests') or []) if str(x.get('qid') or x.get('id') or '') == qid and not x.get('completed')), None)
                if q is not None:
                    try:
                        self._sandbox_op('remove_object', int(target_id))
                    except RuntimeError:
                        pass
                    q['progress'] = int(q.get('progress') or 0) + 1
                    tgt = max(1, int(q.get('target_count') or 2))
                    if q['progress'] >= tgt:
                        self._complete_dynamic_quest(pname, guest, q, resolution='standard')
                    else:
                        self._dirty_players.add(pname)
                        self._sync_player_dynamic_journals(pname, guest_entry=guest, notify=True)
                        self._save_players()
                        self._say(f"[SABOTAGE] {pname} disabled hostile relay ({q['progress']}/{tgt}).")
            elif role == 'rift_holo':
                self._handle_claim_command(pname, guest, now)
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
                            lambda p=pname, g=guest, n=now: self._handle_pvp_command(p, g, 'on', n),
                            lambda p=pname, g=guest, cl=clients: self._handle_party_command(p, g, 'accept', cl),
                            lambda p=pname, g=guest, n=now: self._handle_pvp_command(p, g, 'align', n),
                        ],
                    )

    def _publish_mmo_hud(self, clients, by_id, now):
        if not clients:
            return
        hud_sanctuary = self._zone_is_safe()
        # Objective header + detail (<= 38 ASCII chars so bitmap font stays inside 290*scale card)
        if self.flashpoint is not None:
            ot, od = self.flashpoint.current_objective()
        elif self.zone.zone_id == sandbox_mod.EBON_HAWK_ZONE_ID:
            ot = 'Ebon Hawk - Starship Interior'
            od = 'Plot Galaxy Map, exit via Ramp!'
        elif self.relic_rift and self.relic_rift.get('active'):
            carrier = self.relic_rift.get('carrier')
            if carrier:
                eta = max(0, int(round(float(self.relic_rift.get('capture_at') or 0.0) - now)))
                ot = 'HOLOCRON RIFT CONTESTED'
                od = f'Carrier: {str(carrier)[:12]} ({eta}s left)'
            else:
                ot = 'ANCIENT HOLOCRON RIFT'
                od = 'Clear Sentinels & click Holocron!'
        else:
            ot = self.zone.label[:32]
            od = (
                'Use Terminals to deploy or !party'
                if (self.zone.is_hub and hud_sanctuary)
                else 'HOSTILE ZONE - PvP & Bosses active!'
            )

        boss_active = False
        boss_name = ''
        boss_phase = 1
        boss_max_phase = 4
        boss_hp = 0
        boss_max_hp = 1
        boss_ward = False
        if self.boss and self.boss.get('id') is not None:
            bid = int(self.boss['id'])
            bobj = by_id.get(bid)
            if bobj and not bobj.get('dead'):
                bx = float(bobj.get('x', self.boss['anchor'][0]))
                by = float(bobj.get('y', self.boss['anchor'][1]))
                near_player = False
                for c in clients:
                    pos = ((c.get('guest') or {}).get('position') or [])
                    if len(pos) >= 2 and math.hypot(float(pos[0]) - bx, float(pos[1]) - by) <= 48.0:
                        near_player = True
                        break
                if self.zone.kind == 'flashpoint' or bool(self.boss.get('engaged')) or near_player:
                    boss_active = True
                    base_bname = str(self.boss.get('name') or 'World Boss')
                    btgt = int(bobj.get('attackTarget') or bobj.get('target') or 0)
                    tgt_name = ''
                    if btgt > 0:
                        for c in clients:
                            cg = c.get('guest') or {}
                            if int(cg.get('id') or 0) == btgt:
                                tgt_name = str(cg.get('name') or c.get('name') or '').strip()
                                break
                    boss_name = f"{base_bname[:30]} -> {tgt_name[:14]}"[:48] if tgt_name else base_bname[:48]
                    boss_phase, boss_max_phase = self._boss_human_phase()
                    boss_hp = max(0, int(bobj.get('hp') or 0))
                    boss_max_hp = max(1, int(bobj.get('maxhp') or self.boss.get('maxhp') or 1))
                    boss_ward = bool(self.boss.get('ward_active'))

        primers_arr = []
        for tid, pr in list(self._force_primers.items()):
            rem = float(pr.get('expires_at') or 0.0) - now
            if rem <= 0.0:
                continue
            label = PRIMER_SPELL_LABELS.get(int(pr.get('spell_id') or 0), 'FORCE PRIMER')
            primers_arr.append([int(tid), label[:24], round(rem, 1)])

        carrier_hid = int((self.relic_rift or {}).get('carrier_id') or 0) if (self.relic_rift and self.relic_rift.get('active')) else 0
        is_ship = (self.zone.zone_id == sandbox_mod.EBON_HAWK_ZONE_ID)
        ship_infos = {
            (c.get('guest') or {}).get('name') or c.get('name'): self._ship_instance_for(
                (c.get('guest') or {}).get('name') or c.get('name')
            )
            for c in clients
            if (c.get('guest') or {}).get('name') or c.get('name')
        } if is_ship else {}
        fp_arr = []
        for c in clients:
            gid = int((c.get('guest') or {}).get('id') or 0)
            if gid <= 0:
                continue
            obj = by_id.get(gid) or {}
            cur_fp = int(obj.get('fp') if obj.get('fp') is not None else 0)
            max_fp = int(obj.get('maxfp') if obj.get('maxfp') is not None else 0)
            if max_fp > 0:
                fp_arr.append([gid, cur_fp, max_fp])

        for c in clients:
            cid = c.get('id')
            g = c.get('guest') or {}
            gname = g.get('name') or c.get('name')
            if cid is None or not gname:
                continue
            gpos = g.get('position') or self.districts.get('hub_plaza') or [0.0, 0.0, 0.0]
            in_sanc = self._is_in_sanctuary(gname, gpos, now)
            my_party = self._party_of(gname)
            my_prec = self._ensure_player(gname)
            my_ship = ship_infos.get(gname) if is_ship else None
            pt_ids = []
            pv_ids = []
            for oc in clients:
                og = oc.get('guest') or {}
                ogid = int(og.get('id') or 0)
                oname = og.get('name') or oc.get('name')
                if ogid <= 0 or not oname:
                    continue
                if is_ship and my_ship is not None:
                    oship = ship_infos.get(oname)
                    if oship is None or int(oship['phase_id']) != int(my_ship['phase_id']):
                        continue
                oparty = self._party_of(oname)
                if my_party and oparty and my_party['id'] == oparty['id']:
                    pt_ids.append(ogid)
                    continue
                if oname == gname:
                    continue
                oprec = self._ensure_player(oname)
                opos = og.get('position') or self.districts.get('hub_plaza') or [0.0, 0.0, 0.0]
                oin_sanc = self._is_in_sanctuary(oname, opos, now)
                pvp_hostile, _ = self._is_pvp_pair_hostile(
                    my_prec, oprec, same_party=False, in_sanctuary=(in_sanc or oin_sanc),
                )
                if pvp_hostile:
                    pv_ids.append(ogid)

            ot_c = ot
            od_c = od
            fp_arr_c = fp_arr
            if is_ship and my_ship is not None:
                dest_id = my_ship['ship_planet']
                dest_spec = sandbox_mod.ZONE_BY_ID.get(dest_id)
                short_map = {
                    'fp_enclave': 'Enclave Siege',
                    'raid_leviathan': 'Leviathan',
                    'raid_star_forge': 'Star Forge',
                    'raid_ravager': 'The Ravager',
                    'raid_trayus': 'Trayus Core',
                    'raid_revan': 'Echo of Revan',
                    'liv_m99aa': 'Mandalore HQ',
                    '402dxn': 'Dxun Camp',
                    '301nar': 'Nar Shaddaa',
                    '501ond': 'Onderon Iziz',
                    '201tel': 'Telos Station',
                }
                if dest_id in short_map:
                    dest_short = short_map[dest_id]
                elif dest_spec:
                    dest_short = dest_spec.planet
                else:
                    dest_short = dest_id
                if my_ship['mode'] == 'party':
                    ot_c = f"{my_ship['owner'][:13]}'s Ebon Hawk (Party)"[:32]
                else:
                    ot_c = f"{gname[:14]}'s Ebon Hawk (Solo)"[:32]
                od_c = f"Course: {dest_short[:15]} -> Ramp"[:32]
                fp_arr_c = []
                for oc in clients:
                    og = oc.get('guest') or {}
                    ogid = int(og.get('id') or 0)
                    oname = og.get('name') or oc.get('name')
                    if ogid <= 0 or not oname:
                        continue
                    oship = ship_infos.get(oname)
                    if oship is None or int(oship['phase_id']) != int(my_ship['phase_id']):
                        continue
                    obj = by_id.get(ogid) or {}
                    cur_fp = int(obj.get('fp') if obj.get('fp') is not None else 0)
                    max_fp = int(obj.get('maxfp') if obj.get('maxfp') is not None else 0)
                    if max_fp > 0:
                        fp_arr_c.append([ogid, cur_fp, max_fp])

            payload = {
                'ba': boss_active,
                'bn': boss_name,
                'bp': int(boss_phase),
                'bm': int(boss_max_phase),
                'bh': int(boss_hp),
                'bx': int(boss_max_hp),
                'bw': boss_ward,
                'ot': ot_c[:48],
                'od': od_c[:96],
                'sn': bool(hud_sanctuary),
                'cr': carrier_hid,
                'pt': pt_ids[:8],
                'pv': pv_ids[:12],
                'fp': fp_arr_c[:8],
                'pr': primers_arr[:6],
            }
            raw_json = json.dumps(payload, separators=(',', ':'), ensure_ascii=True).encode('utf-8')
            b64 = base64.b64encode(raw_json).decode('ascii')
            digest = hashlib.sha1(raw_json).hexdigest()
            prev = self._last_hud_sent.get(int(cid))
            if prev is None or prev[0] != digest or (now - prev[1]) >= 1.5:
                try:
                    self._sandbox_op('mmo_hud_to', int(cid), b64)
                    self._last_hud_sent[int(cid)] = (digest, now)
                except RuntimeError:
                    pass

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

    def _raid_level_block(self, dest_id: str, speaker: str, actor_c, names=None) -> bool:
        if not self.config.enforce_raid_level_gate:
            return False
        gmode = str(self.config.galaxy_mode or 'k1').lower()
        endgame_lv50 = gmode in ('combined', 'k2')
        raid_reqs = {
            'raid_star_forge': (50 if endgame_lv50 else 20, 'The Star Forge'),
            'raid_ravager': (50, 'The Ravager'),
            'raid_trayus': (50, 'Malachor V - Trayus Core'),
            'raid_revan': (50, 'Korriban Secret Tomb (Revan)'),
        }
        if dest_id not in raid_reqs:
            return False
        req_lvl, raid_title = raid_reqs[dest_id]
        try:
            net = self.host.state('netstatus')
            live_clients = (net or {}).get('clients') or ()
        except RuntimeError:
            live_clients = ()
        check_names = list(names or ()) or [speaker]
        under = []
        for pname in check_names:
            ge = self._find_guest_by_name(live_clients, pname)
            if ge is None and actor_c is not None and pname.lower() == str(speaker or '').lower():
                ge = actor_c
            if ge is not None:
                lvl = self._effective_level(ge)
            else:
                pr = self._ensure_player(pname)
                lvl = max(int(pr.get('last_level') or 1), d20_level_from_xp(int(pr.get('xp_granted') or 0)))
            if lvl < req_lvl:
                under.append(f'{pname} (Lv {lvl})')
        if under:
            self._say_to_player(
                speaker,
                actor_c,
                f"[RAID GATE] {raid_title} is tuned for Level {req_lvl} heroes! Under-leveled: {', '.join(under)}.",
            )
            return True
        return False

    def _star_forge_level_block(self, speaker: str, actor_c, names=None) -> bool:
        return self._raid_level_block('raid_star_forge', speaker, actor_c, names)

    def _raid_attunement_block(self, dest_id: str, speaker: str, actor_c, names=None) -> bool:
        blk, msg = raids_mod.check_raid_attunement_gate(self, dest_id, speaker, actor_c, names)
        if blk and msg:
            self._say_to_player(speaker, actor_c, msg)
        return blk

    def _handle_ops_command(self, speaker, guest_entry, arg, clients):
        parts = str(arg or '').strip().split()
        sub = parts[0].lower() if parts else 'status'
        rest = ' '.join(parts[1:]).strip()
        if sub in ('status', 'info', 'roster'):
            self._say(self.ops_mgr.status(speaker))
            return self.ops_mgr.ops_of(speaker)
        if sub == 'create':
            ok, msg = self.ops_mgr.create(self, speaker)
            self._say(msg)
            if ok:
                self._sync_guest_party_and_pvp(clients, time.monotonic(), force=True)
            return self.ops_mgr.ops_of(speaker)
        if sub == 'invite':
            _, msg = self.ops_mgr.invite(self, speaker, rest, clients)
            self._say(msg)
            return self.ops_mgr.ops_of(speaker)
        if sub in ('accept', 'join'):
            ok, msg = self.ops_mgr.accept(self, speaker)
            self._say(msg)
            if ok:
                self._sync_guest_party_and_pvp(clients, time.monotonic(), force=True)
            return self.ops_mgr.ops_of(speaker)
        if sub == 'leave':
            ok, msg, _ = self.ops_mgr.leave(speaker)
            self._say(msg)
            if ok:
                self._sync_guest_party_and_pvp(clients, time.monotonic(), force=True)
            return None
        if sub == 'kick':
            ok, msg = self.ops_mgr.kick(speaker, rest)
            self._say(msg)
            if ok:
                self._sync_guest_party_and_pvp(clients, time.monotonic(), force=True)
            return self.ops_mgr.ops_of(speaker)
        self._say(f"{speaker}: use '!ops [status|create|invite <p>|accept|leave|kick <p>]' or '!o <msg>'.")
        return None

    def _chart_ebon_hawk_course(self, speaker, dest_zone_id: str, clients=None) -> bool:
        dest_id = str(dest_zone_id or '').strip().lower()
        spec = sandbox_mod.ZONE_BY_ID.get(dest_id)
        actor_c = self._find_guest_by_name(clients, speaker) if clients else None
        if spec is None or (dest_id not in sandbox_mod.PLANET_SPACEPORT.values() and spec.kind not in ('flashpoint', 'raid')):
            self._say_to_player(speaker, actor_c, f"{speaker}: Ebon Hawk can only chart Spaceports, Flashpoints, or Raids (not '{dest_zone_id}').")
            return False
        if self.config.galaxy_mode == 'k1' and spec.game_id == 'k2':
            self._say_to_player(speaker, actor_c, f"[GALAXY MODE] {speaker}: KotOR II worlds ({dest_id}) require a Combined or KotOR II server.")
            return False
        if self.config.galaxy_mode == 'k2' and spec.game_id == 'k1':
            self._say_to_player(speaker, actor_c, f"[GALAXY MODE] {speaker}: KotOR I worlds ({dest_id}) require a Combined or KotOR I server.")
            return False
        if not (sandbox_mod.zone_installed(self.game_dir, dest_id) or sandbox_mod.zone_installed(self.root, dest_id)):
            self._say_to_player(speaker, actor_c, f"{speaker}: '{spec.label}' is not installed on this server.")
            return False
        sinfo = self._ship_instance_for(speaker, refresh_owner=True)
        if not sinfo['is_captain']:
            self._say_to_player(
                speaker,
                actor_c,
                f"[EBON HAWK] Only Party Leader {sinfo['owner']} can plot hyperspace jumps on {sinfo['owner']}'s Ebon Hawk.",
            )
            return False
        party = self._party_of(speaker)
        names = list(party.get('members') or ()) if party else [speaker]
        if speaker not in names:
            names.append(speaker)
        if dest_id in ('raid_star_forge', 'raid_ravager', 'raid_trayus', 'raid_revan') and self._raid_level_block(dest_id, speaker, actor_c, names):
            return False
        if self._raid_attunement_block(dest_id, speaker, actor_c, names):
            return False
        for pname in names:
            prec = self._ensure_player(pname, mark_dirty=True)
            prec['ship_planet'] = dest_id
        self._save_players()
        actor_gid = int((actor_c or {}).get('guest', {}).get('id') or 0)
        if actor_gid > 0:
            try:
                self._sandbox_op('vfx', 1011, actor_gid)
            except RuntimeError:
                pass
        self._say_to_ship(speaker, f"[EBON HAWK] Course plotted to {spec.label}! Walk down the Boarding Ramp to disembark.")
        return True

    def _open_galaxy_map_menu(self, cid: int, pname: str, guest, clients, *, page: int = 1):
        sinfo = self._ship_instance_for(pname, refresh_owner=True)
        cur_dest = sinfo['ship_planet']
        cur_spec = sandbox_mod.ZONE_BY_ID.get(cur_dest)
        cur_lbl = (cur_spec.label if cur_spec else cur_dest)[:36]
        if not sinfo['is_captain']:
            spec = {
                'button': 'Galaxy Map',
                'title': 'EBON HAWK - NAV CONSOLE',
                'text': (
                    f"Ship: {sinfo['owner']}'s Ebon Hawk\n"
                    f"Plotted Course: {cur_lbl}\n\n"
                    f"Only Party Leader {sinfo['owner']} can chart hyperspace jumps."
                ),
                'rows': [
                    '1. Refresh Plotted Course',
                ],
                'back': 'Close',
            }
            callbacks = [
                lambda c=int(cid), p=pname, g=guest, cl=clients: self._open_galaxy_map_menu(c, p, g, cl, page=1),
            ]
            self.send_remote_menu(int(cid), spec, callbacks)
            return
        ship_hdr = "Your Ebon Hawk (Party)" if sinfo['mode'] == 'party' else "Your Ebon Hawk (Solo)"
        has_k2 = str(self.config.galaxy_mode or 'k1').lower() in ('combined', 'k2')
        if has_k2 and page == 5:
            spec = {
                'button': 'Galaxy Map',
                'title': 'EBON HAWK - LV50 ENDGAME',
                'text': f'{ship_hdr}\nPlotted Course: {cur_lbl}\n\nSith Triumvirate & Secret Tomb Lv 50 Raids:',
                'rows': [
                    '1. Raid: The Ravager - Nihilus (Lv50)',
                    '2. Raid: Trayus Core - Sion/Traya (50)',
                    '3. Raid: Secret Tomb - Revan (Lv 50)',
                    '4. << KotOR II Worlds',
                    '5. << Classic Core Worlds',
                ],
                'back': 'Close',
            }
            callbacks = [
                lambda p=pname, cl=clients: self._chart_ebon_hawk_course(p, 'raid_ravager', cl),
                lambda p=pname, cl=clients: self._chart_ebon_hawk_course(p, 'raid_trayus', cl),
                lambda p=pname, cl=clients: self._chart_ebon_hawk_course(p, 'raid_revan', cl),
                lambda c=int(cid), p=pname, g=guest, cl=clients: self._open_galaxy_map_menu(c, p, g, cl, page=4),
                lambda c=int(cid), p=pname, g=guest, cl=clients: self._open_galaxy_map_menu(c, p, g, cl, page=1),
            ]
        elif has_k2 and page == 4:
            spec = {
                'button': 'Galaxy Map',
                'title': 'EBON HAWK - K2 & TRIUMVIRATE',
                'text': f'{ship_hdr}\nPlotted Course: {cur_lbl}\n\nPlot KotOR II Frontier Worlds or advance to Lv 50 Triumvirate Raids:',
                'rows': [
                    '1. Fly to Nar Shaddaa (301nar)',
                    '2. Fly to Dxun Camp (402dxn)',
                    '3. Fly to Onderon Iziz (501ond)',
                    '4. Sith Triumvirate & Revan (Lv50) >>',
                    '5. << Co-Op Flashpoints & Raids',
                ],
                'back': 'Close',
            }
            callbacks = [
                lambda p=pname, cl=clients: self._chart_ebon_hawk_course(p, '301nar', cl),
                lambda p=pname, cl=clients: self._chart_ebon_hawk_course(p, '402dxn', cl),
                lambda p=pname, cl=clients: self._chart_ebon_hawk_course(p, '501ond', cl),
                lambda c=int(cid), p=pname, g=guest, cl=clients: self._open_galaxy_map_menu(c, p, g, cl, page=5),
                lambda c=int(cid), p=pname, g=guest, cl=clients: self._open_galaxy_map_menu(c, p, g, cl, page=3),
            ]
        elif page == 3:
            sf_row = '3. Raid: The Star Forge (Lv 50 Malak)' if has_k2 else '3. Raid: The Star Forge (Lv 20 Endgame)'
            nav_row4 = '4. K2 Worlds & Lv 50 Raids >>' if has_k2 else '4. << Outer Rim Worlds'
            nav_cb4 = (
                (lambda c=int(cid), p=pname, g=guest, cl=clients: self._open_galaxy_map_menu(c, p, g, cl, page=4))
                if has_k2
                else (lambda c=int(cid), p=pname, g=guest, cl=clients: self._open_galaxy_map_menu(c, p, g, cl, page=2))
            )
            spec = {
                'button': 'Galaxy Map',
                'title': 'EBON HAWK - CO-OP RAIDS',
                'text': f'{ship_hdr}\nPlotted Course: {cur_lbl}\n\nSelect Co-Op Flashpoint or Raid Operation, then use the Boarding Ramp:',
                'rows': [
                    '1. Flashpoint: Enclave Siege',
                    '2. Raid: Interdictor Leviathan (Malak)',
                    sf_row,
                    nav_row4,
                    '5. << Core Worlds',
                ],
                'back': 'Close',
            }
            callbacks = [
                lambda p=pname, cl=clients: self._chart_ebon_hawk_course(p, 'fp_enclave', cl),
                lambda p=pname, cl=clients: self._chart_ebon_hawk_course(p, 'raid_leviathan', cl),
                lambda p=pname, cl=clients: self._chart_ebon_hawk_course(p, 'raid_star_forge', cl),
                nav_cb4,
                lambda c=int(cid), p=pname, g=guest, cl=clients: self._open_galaxy_map_menu(c, p, g, cl, page=1),
            ]
        elif page == 2:
            spec = {
                'button': 'Galaxy Map',
                'title': 'EBON HAWK - OUTER RIM',
                'text': f'{ship_hdr}\nPlotted Course: {cur_lbl}\n\nSelect Outer Rim destination, or continue to Co-Op Raids:',
                'rows': [
                    '1. Fly to Korriban (Dreshdae)',
                    '2. Fly to Kashyyyk (Czerka Port)',
                    '3. Fly to Taris (Upper City)',
                    '4. Fly to Lehon (Rakatan Beach)',
                    '5. Co-Op Flashpoints & Raids >>',
                ],
                'back': 'Close',
            }
            callbacks = [
                lambda p=pname, cl=clients: self._chart_ebon_hawk_course(p, 'korr_m33aa', cl),
                lambda p=pname, cl=clients: self._chart_ebon_hawk_course(p, 'kas_m22aa', cl),
                lambda p=pname, cl=clients: self._chart_ebon_hawk_course(p, 'tar_m02aa', cl),
                lambda p=pname, cl=clients: self._chart_ebon_hawk_course(p, 'unk_m41aa', cl),
                lambda c=int(cid), p=pname, g=guest, cl=clients: self._open_galaxy_map_menu(c, p, g, cl, page=3),
            ]
        else:
            spec = {
                'button': 'Galaxy Map',
                'title': 'EBON HAWK - GALAXY MAP',
                'text': f'{ship_hdr}\nPlotted Course: {cur_lbl}\n\nPlot hyperspace coordinates, then walk down the Boarding Ramp to land:',
                'rows': [
                    '1. Fly to Manaan (Ahto Spaceport)',
                    '2. Fly to Tatooine (Anchorhead)',
                    '3. Fly to Dantooine (Enclave Pad)',
                    '4. Fly to Mandalore Sector (War-Station)',
                    '5. Outer Rim & Raids >>',
                ],
                'back': 'Close',
            }
            callbacks = [
                lambda p=pname, cl=clients: self._chart_ebon_hawk_course(p, 'manm26aa', cl),
                lambda p=pname, cl=clients: self._chart_ebon_hawk_course(p, 'tat_m17aa', cl),
                lambda p=pname, cl=clients: self._chart_ebon_hawk_course(p, 'danm13', cl),
                lambda p=pname, cl=clients: self._chart_ebon_hawk_course(p, 'liv_m99aa', cl),
                lambda c=int(cid), p=pname, g=guest, cl=clients: self._open_galaxy_map_menu(c, p, g, cl, page=2),
            ]
        self.send_remote_menu(int(cid), spec, callbacks)

    def _travel_to_zone(self, speaker, target_zone, *, guest_entry=None, bypass_cross_planet_check=False):
        spec_z = sandbox_mod.resolve_zone(target_zone)
        zid = spec_z.zone_id if spec_z is not None else str(target_zone or '').strip().lower()
        if zid not in sandbox_mod.ZONE_BY_ID:
            self._say(f"{speaker}: unknown zone '{target_zone}'. Use '!zones' to browse.")
            return False
        dest_spec = sandbox_mod.ZONE_BY_ID[zid]
        if self.config.galaxy_mode == 'k1' and dest_spec.game_id == 'k2':
            self._say(f"[GALAXY MODE] {speaker}: KotOR II worlds ({zid}) require a Combined or KotOR II server.")
            return False
        if self.config.galaxy_mode == 'k2' and dest_spec.game_id == 'k1':
            self._say(f"[GALAXY MODE] {speaker}: KotOR I worlds ({zid}) require a Combined or KotOR I server.")
            return False
        if not (sandbox_mod.zone_installed(self.game_dir, zid) or sandbox_mod.zone_installed(self.root, zid)):
            self._say(f"{speaker}: zone '{zid}' is not installed on this server.")
            return False
        if zid == self.zone.zone_id:
            self._say(f"{speaker}: already stationed on {self.zone.label}.")
            return False
        spaceport_ids = set(sandbox_mod.PLANET_SPACEPORT.values())
        inter_epoch_ferry = (
            self.config.galaxy_mode == 'combined'
            and dest_spec.game_id != self.zone.game_id
            and self.zone.zone_id in spaceport_ids
            and zid in spaceport_ids
        )
        ok_route, route_reason = (True, 'inter_epoch_ferry') if (bypass_cross_planet_check or inter_epoch_ferry) else sandbox_mod.validate_travel_route(self.zone.zone_id, zid)
        if not ok_route:
            if route_reason == 'need_spaceport':
                sp_id = sandbox_mod.PLANET_SPACEPORT.get(self.zone.planet, 'manm26aa')
                self._say(
                    f"[EBON HAWK REQUIRED] {speaker}: return to your planet's Spaceport "
                    f"('!travel {sp_id}' or Local Transit) before boarding the Ebon Hawk."
                )
            elif route_reason == 'ship_lands_at_spaceport':
                self._say(
                    f"[EBON HAWK REQUIRED] {speaker}: the Ebon Hawk can only dock at planetary Spaceports, "
                    f"Flashpoints, or Raids — land at a Spaceport first."
                )
            else:
                sp_id = sandbox_mod.PLANET_SPACEPORT.get(self.zone.planet, '')
                if sp_id and sp_id == self.zone.zone_id:
                    self._say(
                        f"[EBON HAWK REQUIRED] {speaker}: cannot teleport across planets! "
                        f"Board the Ebon Hawk ('!board' or Boarding Hatch) and use the Galaxy Map."
                    )
                else:
                    hint = f"Return to {sp_id} and '!board' the Ebon Hawk" if sp_id else "Board the Ebon Hawk"
                    self._say(
                        f"[EBON HAWK REQUIRED] {speaker}: no cross-planet teleporting! "
                        f"{hint}, plot a course at the Galaxy Map, then take the Boarding Ramp."
                    )
            return False
        if zid in ('raid_star_forge', 'raid_ravager', 'raid_trayus', 'raid_revan') and self._raid_level_block(zid, speaker, guest_entry, [speaker]):
            return False
        if self._raid_attunement_block(zid, speaker, guest_entry, [speaker]):
            return False
        prec = self._ensure_player(speaker)
        if zid == sandbox_mod.EBON_HAWK_ZONE_ID:
            sinfo = self._ship_instance_for(speaker, refresh_owner=True)
            if sinfo['is_captain']:
                dock_z = self.zone.zone_id if self.zone.zone_id in sandbox_mod.PLANET_SPACEPORT.values() else 'danm13'
                prec['ship_planet'] = dock_z
                action_msg = (
                    f"boarding {speaker}'s Ebon Hawk ({sinfo['mode'].title()})"
                    if sinfo['mode'] == 'party'
                    else "boarding your solo Ebon Hawk"
                )
            else:
                owner = sinfo['owner']
                owner_prec = self._ensure_player(owner, refresh_from_disk=True)
                existing_dest = str(owner_prec.get('ship_planet') or '').strip().lower()
                if not existing_dest or existing_dest not in sandbox_mod.ZONE_BY_ID:
                    dock_z = self.zone.zone_id if self.zone.zone_id in sandbox_mod.PLANET_SPACEPORT.values() else 'danm13'
                    owner_prec['ship_planet'] = dock_z
                    self._dirty_players.add(owner)
                    prec['ship_planet'] = dock_z
                else:
                    prec['ship_planet'] = sinfo['ship_planet']
                action_msg = f"walking onto {owner}'s Ebon Hawk"
            self._dirty_players.add(speaker)
        elif self.zone.zone_id == sandbox_mod.EBON_HAWK_ZONE_ID:
            prec['ship_planet'] = zid if zid in sandbox_mod.PLANET_SPACEPORT.values() else 'danm13'
            self._dirty_players.add(speaker)
            action_msg = f"disembarking at {sandbox_mod.ZONE_BY_ID[zid].label}"
        else:
            action_msg = f"taking local transit to {sandbox_mod.ZONE_BY_ID[zid].label}"
        if self.transfer_callback is not None and guest_entry is not None:
            self._despawn_personal_champion(speaker)
            fq = prec.get('active_faction_quest')
            if isinstance(fq, dict) and fq.get('is_hidden'):
                prec['active_faction_quest'] = None
            self._dirty_players.add(speaker)
            self._save_players()
            if self.zone.zone_id == sandbox_mod.EBON_HAWK_ZONE_ID:
                self._say_to_player(speaker, guest_entry, f"[TRAVEL] {speaker} {action_msg}...")
            else:
                self._say(f"[TRAVEL] {speaker} {action_msg}...")
            ok = bool(self.transfer_callback(self, guest_entry, zid))
            if ok:
                self._evict_player(speaker)
            return ok
        self._save_players()
        self._say(f"[TRAVEL] {speaker} departing to {sandbox_mod.ZONE_BY_ID[zid].label}...")
        try:
            self.host.cmd(f'warp {zid}')
        except RuntimeError as err:
            self._say(f"[SHUTTLE] Warp failed: {err}")
            return False
        deadline = time.monotonic() + 45.0
        while time.monotonic() < deadline:
            st = self.host.state('dumpstate')
            if st.get('paused'):
                try:
                    self.host.cmd('key Space')
                except RuntimeError:
                    pass
            if str(st.get('module') or '').strip().lower() == zid and st.get('screen') == 'in_game':
                break
            time.sleep(0.25)
        self.zone = sandbox_mod.ZONE_BY_ID[zid]
        self.flashpoint = None
        self.terminals = {}
        self._pending_menus.clear()
        self._last_hud_sent.clear()
        self.camps = []
        self.patrols = []
        self.boss = None
        self.hub_legends = {}
        self.roaming_bots = {}
        self.container_timers = {}
        self.trials = {}
        self.hidden_spawns = {}
        self.quest_broker = None
        self.board_offers = []
        self.dq_spawns = {}
        self.zone_consignment_vendor = None
        self.zone_player_vendors = {}
        for prec in self.players.values():
            prec['district'] = ''
        self.travels_completed += 1
        self.initialize_world()
        self._say(f"[SHUTTLE ARRIVED] Welcome to {self.zone.label}!")
        return True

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
                    dq['progress'] = int(dq.get('progress') or 0) + 1
                    tgt_c = max(1, int(dq.get('target_count') or 4))
                    self._dirty_players.add(gname)
                    if dq['progress'] >= tgt_c:
                        self._complete_dynamic_quest(gname, c, dq, resolution='standard')
                    else:
                        self._sync_player_dynamic_journals(gname, guest_entry=c, notify=False)
            first_drop = int(prec.get('drops_received') or 0) == 0
            if first_drop or self.rng.random() < (0.55 + float(bonuses['drop_bonus'])):
                tpl, label = self.rng.choice(MOB_LOOT_TABLE)
                if not is_unique_item(tpl) and self._give_item_to_guest(tref, tpl):
                    prec['drops_received'] = int(prec.get('drops_received') or 0) + 1
                    self.mob_drops_granted += 1
                    self._say(f"[LOOT] {gname} recovered {label} from {camp['name']}!")
        self._save_players()

    def _update_combat_and_spawns(self, net, dump, now):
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
            if self.zone_consignment_vendor and self.zone_consignment_vendor.get('id'):
                managed_ids.add(int(self.zone_consignment_vendor['id']))
            for pv in (self.zone_player_vendors or {}).values():
                if isinstance(pv, dict) and pv.get('id'):
                    managed_ids.add(int(pv['id']))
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

        # Individual Medbay Evacuation: fallen guests respawn solo at their chosen district after 3s (zero combat heal crutch)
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
            self._record_guest_damage(gname, gid, g, obj, by_id, clients, now)
            is_dead = bool((obj and obj.get('dead')) or int(g.get('hp') or 0) <= 0)
            drec = self._downed_players.get(gname)
            if is_dead and drec is None:
                drec = dict(at=now, gid=int(gid))
                self._downed_players[gname] = drec
                craft_mod.apply_death_wear(self, gname, cid, delta=-10)
                vpos = g.get('position') or (obj.get('pos') if isinstance(obj, dict) else None) or [0.0, 0.0, 0.0]
                if not self._is_in_sanctuary(gname, vpos, now):
                    vparty = self._party_of(gname)
                    valign = int(prec.get('alignment', 50))
                    vband = self._alignment_band(valign)
                    best_k, best_d, best_reason = None, 24.01, 'pve'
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
                        ktarget = (kobj.get('target') == gid)
                        pvp_hostile, reason = self._is_pvp_pair_hostile(
                            prec, kprec, same_party=False, in_sanctuary=False,
                        )
                        if pvp_hostile or ktarget:
                            if kd < best_d:
                                best_k, best_d = kc, kd
                                best_reason = reason if pvp_hostile else 'ffa'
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
                        continue
                hit = self._last_combat_hit.get(gname)
                if hit and (now - float(hit['at'])) <= 15.0:
                    recap = f"{hit['attacker']} (-{hit['dmg']} HP) in {hit['zone']}"
                    prec['last_death_recap'] = recap
                    self._dirty_players.add(gname)
                    self._save_players()
                    self._say(f"[DEATH RECAP] {gname} was defeated by {recap} — medical evac in 3s...")
                else:
                    self._say(f"[DOWNED] {gname} fell in combat — medical evac in 3s...")
            elif not is_dead and drec is not None:
                # Keep countdown active if C++ hostUpdateGuests respawns a decayed corpse at 1 HP in-place
                respawned_in_place = (int(gid) != int(drec['gid'])) or (int(g.get('hp') or 0) <= 1)
                if not respawned_in_place:
                    self._downed_players.pop(gname, None)
                    continue
            drec = self._downed_players.get(gname)
            if drec is None:
                continue
            if now - float(drec['at']) >= 3.0:
                self._downed_players.pop(gname, None)
                dname = prec.get('district') or 'hub_plaza'
                dpt = self.districts.get(dname) or self.districts.get('hub_plaza') or (0.0, 0.0, 0.0)
                tref = str(int(cid)) if cid is not None else gname
                try:
                    self._sandbox_op(
                        'revive', tref,
                        f'{float(dpt[0]):.2f}', f'{float(dpt[1]):.2f}', f'{float(dpt[2]):.2f}', 100,
                    )
                    self._medbay_grace_until[gname] = now + 5.0
                    try:
                        self._sandbox_op('pvp', 'sanctuary', tref, 1)
                        self._sandbox_op('pvp', 'peace', tref)
                        self._synced_sanctuary[gname] = True
                    except RuntimeError:
                        pass
                    self._say(f"[MEDBAY] {gname} evacuated and revived at {dname} (5s sanctuary grace).")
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
        self._poll_force_combos(living_guests, by_id, now)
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
            champ_id = int(sp.get('champion_id') or 0)
            if not champ_id:
                continue
            obj = by_id.get(champ_id)
            if obj is None or obj.get('dead'):
                self.dq_spawns.pop(qid, None)
                for c in clients:
                    gn = (c.get('guest') or {}).get('name') or c.get('name')
                    if not gn:
                        continue
                    prec_dq = self._ensure_player(gn)
                    qm = next((x for x in (prec_dq.get('active_dynamic_quests') or []) if str(x.get('qid') or x.get('id') or '') == qid and not x.get('completed')), None)
                    if qm is not None:
                        self._complete_dynamic_quest(gn, c, qm, resolution='standard')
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
                    self._save_players()
                    lbl = last_wb['label'] if last_wb else 'Chassis & Schematic'
                    tr_lbl = last_wb['trophy'] if last_wb else 'Trophy'
                    self._say(f"[WORLD BOSS SLAIN] {self.boss['name']} defeated! Heroes looted: {lbl}, {tr_lbl} & Schematic!")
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

    def step(self):
        """Advance server tick: real-time zero-pause enforcement, chests, spawns, boss, chat, GTA bots."""
        now = time.monotonic()
        dump = self.host.state('dumpstate 1000')
        net = self.host.state('netstatus')
        self._clear_story_blockers(dump)
        if self.zone.zone_id == 'liv_m99aa':
            self._cleanup_liv_m99aa_npcs(dump.get('nearby'))
        if dump.get('leader'):
            self.leader_id = int(dump['leader'])
        if dump.get('player') or self.leader_id:
            self.player_id = int(dump.get('player') or self.leader_id)

        stripped, seeded = strip_and_seed_containers(
            self.host, self.leader_id, dump.get('nearby'),
            container_timers=self.container_timers, rng=self.rng,
            chest_respawn_sec=self.config.chest_respawn_sec, now=now,
            loot_table=(K2_CHEST_LOOT_TABLE if (self.zone.game_id == 'k2' or self.config.galaxy_mode == 'k2') else CHEST_LOOT_TABLE),
        )
        self.containers_stripped += stripped
        self.containers_seeded += seeded

        self._provision_new_guests(net.get('clients') or [])
        by_id = {x.get('id'): x for x in (dump.get('nearby') or []) if isinstance(x, dict) and x.get('id')}
        self._update_combat_and_spawns(net, dump, now)
        self._process_chat_and_clicks(net, by_id=by_id)
        clients = net.get('clients') or []
        self._poll_interactions(clients, by_id, now)
        self._publish_mmo_hud(clients, by_id, now)
        if (now - self._last_vendor_tick) >= 15.0:
            self._last_vendor_tick = now
            vendors_mod.step_vendors(self, now)
        if clients and (now - self._last_vault_sync) >= 5.0:
            self.sync_vault_snapshots(clients=clients)

        if self.anchors and now - self.last_bot_move >= 4.0:
            self.last_bot_move = now
            for bot in self.roaming_bots.values():
                if now >= bot['next_move_at']:
                    pt = self.rng.choice(self.anchors)
                    try:
                        self.host.cmd(f"moveto {pt[0]:.2f} {pt[1]:.2f} run=0 @{bot['tag']}")
                    except RuntimeError:
                        pass
                    bot['next_move_at'] = now + self.rng.uniform(4.0, 9.0)

        if now - self.last_status_write >= 2.0:
            self.last_status_write = now
            if self.transfer_callback is None:
                self.write_status(net=net)

    def write_status(self, *, net=None):
        clients = (net or {}).get('clients') or []
        summary = dict(
            server_name=self.config.server_name,
            port=self.config.port,
            zone=self.zone.zone_id,
            zone_label=self.zone.label,
            players=[
                dict(
                    id=c.get('id'),
                    name=(c.get('guest') or {}).get('name') or c.get('name'),
                    level=self._effective_level(c),
                    xp=(c.get('guest') or {}).get('xp', 0),
                    credits=(c.get('guest') or {}).get('credits', 0),
                    party_id=(self._party_of((c.get('guest') or {}).get('name') or c.get('name')) or {}).get('id', 0),
                    alignment=int(self._ensure_player((c.get('guest') or {}).get('name') or c.get('name')).get('alignment', 50)),
                    pvp_kills=int(self._ensure_player((c.get('guest') or {}).get('name') or c.get('name')).get('pvp_kills', 0)),
                    pvp_deaths=int(self._ensure_player((c.get('guest') or {}).get('name') or c.get('name')).get('pvp_deaths', 0)),
                    bounty_credits=int(self._ensure_player((c.get('guest') or {}).get('name') or c.get('name')).get('bounty_credits', 0)),
                    affiliations=list(self._ensure_player((c.get('guest') or {}).get('name') or c.get('name')).get('affiliations') or ()),
                    reputation=dict(self._ensure_player((c.get('guest') or {}).get('name') or c.get('name')).get('reputation') or {}),
                )
                for c in clients
            ],
            parties=[dict(id=p['id'], leader=p['leader'], members=list(p['members'])) for p in self.parties.values()],
            camps_alive=sum(len(c['mobs']) for c in self.camps),
            patrols_alive=sum(1 for p in self.patrols if p.get('mob_id') is not None),
            containers_stripped=self.containers_stripped,
            containers_seeded=self.containers_seeded,
            boss=(
                dict(
                    name=self.boss['name'],
                    phase=self._boss_human_phase()[0],
                    total_phases=self._boss_human_phase()[1],
                    alive=self.boss['id'] is not None,
                    ward_active=bool(self.boss.get('ward_active')),
                )
                if self.boss else None
            ),
            boss_kills=self.boss_kills,
            relic_rift=(
                dict(
                    active=bool(self.relic_rift.get('active')),
                    carrier=self.relic_rift.get('carrier'),
                    guards=len(self.relic_rift.get('guards') or {}),
                )
                if self.relic_rift else None
            ),
            rifts_captured=self.rifts_captured,
            force_combos_triggered=self.force_combos_triggered,
            wards_shattered=self.wards_shattered,
            events=self.events[-8:],
            updated_at=time.time(),
        )
        (self.server_dir / 'server-status.json').write_text(json.dumps(summary, indent=2), encoding='utf-8')
        return summary
