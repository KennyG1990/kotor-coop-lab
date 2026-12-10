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

Domain mixins (`V080-3`):
  - `WorldDirectorMixin` (`mmo_director.py`)
  - `ProgressionAndQuestsMixin` (`mmo_progression.py`)
  - `ChatAndInteractionsMixin` (`mmo_chat_commands.py`)
  - `TransitAndHudMixin` (`mmo_transit.py`)
"""
from dataclasses import asdict, dataclass, field
import base64
import collections
import concurrent.futures
import json
import math
import os
from pathlib import Path
import random
import re
import secrets
import threading
import time

from . import (
    ailive_cards as ailive_cards_mod,
    backend,
    cluster_store as store_mod,
    conquest as conquest_mod,
    destiny as destiny_mod,
    diagnostics as diag_mod,
    engine as eng_mod,
    games as games_mod,
    github_updater as updater_mod,
    jedi,
    locker as locker_mod,
    mmo_bounties as bounties_mod,
    mmo_crafting as craft_mod,
    mmo_directory as dir_mod,
    mmo_economy as econ_mod,
    mmo_events as events_mod,
    mmo_krayt as krayt_mod,
    mmo_mercenaries as merc_mod,
    mmo_raids as raids_mod,
    mmo_ship_fleet as fleet_mod,
    mmo_social as social_mod,
    mmo_vendors as vendors_mod,
    openrouter_setup,
    origins as origins_mod,
    sandbox as sandbox_mod,
    settings_page,
    story_director as story_mod,
)
from .mmo_chat_commands import ChatAndInteractionsMixin
from .mmo_director import (
    BANNED_STATIC_PREFIXES,
    BOSS_BY_ZONE,
    CAMP_BLUEPRINTS_BY_ZONE,
    CHEST_LOOT_TABLE,
    COMBAT_BARK_POOLS,
    DEFAULT_BOSS,
    DEFAULT_CAMPS,
    FORCE_PRIMER_SPELLS,
    HUB_NPCS,
    K2_CHEST_LOOT_TABLE,
    LIGHTNING_DETONATOR_SPELLS,
    MOB_LOOT_TABLE,
    PRIMER_SPELL_LABELS,
    RAID_ONLY_UNIQUES,
    RELIC_CRYSTAL_LOOT,
    SABER_DETONATOR_SPELLS,
    TECH_DETONATOR_FEATS,
    TECH_DETONATOR_SPELLS,
    TECH_PRIMER_FEATS,
    TECH_PRIMER_SPELLS,
    WARD_BREAKING_ORDNANCE_SPELLS,
    WORLD_BOSS_UNIQUE_LOOT,
    WorldDirectorMixin,
    ZONE_HUB_SPAWN_OVERRIDES,
    _BEAST_TOKENS,
    _segment_clear_of_triggers,
    is_unique_item,
    select_combat_bark_for_template,
    strip_and_seed_containers,
)
from .mmo_progression import (
    D20_K2_LEVEL_THRESHOLDS,
    D20_LEVEL_THRESHOLDS,
    ProgressionAndQuestsMixin,
    d20_level_from_xp,
)
from .mmo_transit import TransitAndHudMixin


MODEL_SLUG_RE = re.compile(r'^[A-Za-z0-9_.:-]+/[A-Za-z0-9_.:-]+$')
_SANDBOX_OP_NAME_RE = re.compile(r'^[A-Za-z0-9_]+$')


class _BoundMenuActions(list):
    """Callable action list bound to a single player's cid, name, nonce, TTL, and spatial origin."""

    def __init__(
        self,
        actions=(),
        *,
        cid=None,
        player_name: str = '',
        nonce: str = '',
        created_at: float = 0.0,
        ttl: float = 120.0,
        origin_pos=None,
        max_dist: float | None = 20.0,
        menu_kind: str = '',
        on_dismiss=None,
        zone_id: str = '',
    ):
        super().__init__(actions or ())
        self.cid = cid
        self.player_name = str(player_name or '').strip()
        self.nonce = str(nonce or secrets.token_hex(6))
        self.created_at = float(created_at)
        self.ttl = float(ttl)
        self.origin_pos = tuple(origin_pos) if origin_pos is not None else None
        self.max_dist = float(max_dist) if max_dist is not None else None
        self.menu_kind = str(menu_kind or '').strip()
        self.on_dismiss = on_dismiss
        self.zone_id = str(zone_id or '').strip().lower()

DEFAULT_PROJECT_GAME_ID = '00000000-0000-4000-8000-000000000001'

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

MAX_PLAYERS_PER_ZONE = 32
DEFAULT_PLAYERS_PER_ZONE = 16
MAX_GALAXY_PLAYERS = 128
DEFAULT_GALAXY_PLAYERS = 64


def _clean_int(val, default: int, lo: int, hi: int) -> int:
    fallback = max(lo, min(hi, int(default)))
    if isinstance(val, bool) or val is None:
        return fallback
    if isinstance(val, int):
        n = val
    elif isinstance(val, float):
        if not math.isfinite(val):
            return fallback
        n = int(val)
    elif isinstance(val, str):
        s = val.strip()
        if not s:
            return fallback
        try:
            n = int(s)
        except ValueError:
            try:
                f = float(s)
            except (ValueError, OverflowError):
                return fallback
            if not math.isfinite(f):
                return fallback
            n = int(f)
    else:
        try:
            f = float(val)
            if not math.isfinite(f):
                return fallback
            n = int(f)
        except (TypeError, ValueError, OverflowError):
            return fallback
    return max(lo, min(hi, n))


def _clean_float(val, default: float, lo: float, hi: float, ndigits: int = 2) -> float:
    if isinstance(val, bool) or val is None:
        f = float(default)
    else:
        try:
            f = float(val)
        except (TypeError, ValueError, OverflowError):
            f = float(default)
        if not math.isfinite(f):
            f = float(default)
    return round(max(lo, min(hi, f)), ndigits)


def _clean_bool(val, default: bool) -> bool:
    if isinstance(val, bool):
        return val
    if val is None:
        return bool(default)
    if isinstance(val, float) and not math.isfinite(val):
        return bool(default)
    if isinstance(val, (int, float)):
        return bool(val)
    if isinstance(val, str):
        s = val.strip().lower()
        if s in ('1', 'true', 'yes', 'on', 'y'):
            return True
        if s in ('0', 'false', 'no', 'off', 'n', ''):
            return False
        return bool(default)
    return bool(val)


@dataclass
class SandboxServerConfig:
    server_name: str = 'KotOR: Unscripted Persistent Galaxy'
    port: int = 27016
    max_players: int = DEFAULT_PLAYERS_PER_ZONE
    max_galaxy_players: int = DEFAULT_GALAXY_PLAYERS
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
    event_interval_sec: int = 2700
    krayt_hunt_interval_sec: int = 14400
    krayt_hunt_window_sec: int = 1800
    krayt_damage_multiplier: float = 1.0
    krayt_fear_dc: int = 35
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
    allow_player_chat_commands: bool = False
    admin_players: list = field(default_factory=list)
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
    gear_attunement_enabled: bool = False
    species_traits: bool = False
    alignment_boons: bool = False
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
    max_llm_calls_per_hour: int = 60
    council_enabled: bool = True
    council_autonomy_mode: str = 'directives_only'
    council_cadence_minutes: int = 10
    council_max_llm_calls_per_hour: int = 12
    public_listing: bool = False
    directory_url: str = dir_mod.DEFAULT_DIRECTORY_URL

    def clean(self):
        self.server_name = ' '.join(str(self.server_name or 'KotOR Persistent Galaxy').split())[:48] or 'KotOR Persistent Galaxy'
        self.port = _clean_int(self.port, 27016, 1024, 65535)
        self.max_players = _clean_int(self.max_players, DEFAULT_PLAYERS_PER_ZONE, 1, MAX_PLAYERS_PER_ZONE)
        raw_galaxy = getattr(self, 'max_galaxy_players', DEFAULT_GALAXY_PLAYERS)
        if raw_galaxy in (0, '', None) or isinstance(raw_galaxy, bool):
            raw_galaxy = DEFAULT_GALAXY_PLAYERS
        self.max_galaxy_players = _clean_int(raw_galaxy, DEFAULT_GALAXY_PLAYERS, self.max_players, MAX_GALAXY_PLAYERS)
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
        self.bot_count = _clean_int(self.bot_count, 4, 0, 8)
        self.xp_multiplier = _clean_float(self.xp_multiplier, 1.0, 0.25, 5.0, 2)
        max_unlock_lvl = 50 if self.galaxy_mode in ('k2', 'combined') else 20
        self.jedi_unlock_level = _clean_int(self.jedi_unlock_level, 8, 1, max_unlock_lvl)
        self.camp_respawn_sec = _clean_int(self.camp_respawn_sec, 90, 15, 3600)
        self.chest_respawn_sec = _clean_int(self.chest_respawn_sec, 240, 20, 3600)
        self.boss_respawn_sec = _clean_int(self.boss_respawn_sec, 600, 30, 7200)
        self.patrol_respawn_sec = _clean_int(self.patrol_respawn_sec, 120, 15, 3600)
        self.npc_respawn_sec = _clean_int(self.npc_respawn_sec, 60, 10, 3600)
        raw_ev_iv = _clean_int(self.event_interval_sec, 2700, -1, 86400)
        self.event_interval_sec = 0 if raw_ev_iv <= 0 else max(60, min(86400, raw_ev_iv))
        raw_kh_iv = _clean_int(self.krayt_hunt_interval_sec, 14400, -1, 604800)
        self.krayt_hunt_interval_sec = 0 if raw_kh_iv <= 0 else max(600, raw_kh_iv)
        self.krayt_hunt_window_sec = _clean_int(self.krayt_hunt_window_sec, 1800, 300, 7200)
        self.krayt_damage_multiplier = _clean_float(self.krayt_damage_multiplier, 1.0, 0.25, 5.0, 3)
        self.krayt_fear_dc = _clean_int(self.krayt_fear_dc, 35, 10, 60)
        self.boss_hp_multiplier = _clean_float(self.boss_hp_multiplier, 5.0, 2.0, 12.0, 2)
        self.boss_force_ward = _clean_bool(self.boss_force_ward, True)
        self.rift_hold_sec = _clean_int(self.rift_hold_sec, 45, 5, 300)
        self.enemy_scaling_per_player = _clean_float(self.enemy_scaling_per_player, 0.0, 0.0, 2.0, 2)
        self.enemy_hp_multiplier = _clean_float(self.enemy_hp_multiplier, 1.0, 0.25, 10.0, 2)
        self.enemy_damage_multiplier = _clean_float(self.enemy_damage_multiplier, 1.0, 0.25, 5.0, 2)
        self.boss_damage_multiplier = _clean_float(self.boss_damage_multiplier, 1.0, 0.25, 5.0, 2)
        self.credit_multiplier = _clean_float(self.credit_multiplier, 1.0, 0.25, 10.0, 2)
        self.loot_drop_multiplier = _clean_float(self.loot_drop_multiplier, 1.0, 0.25, 5.0, 2)
        self.vendor_price_multiplier = _clean_float(self.vendor_price_multiplier, 1.0, 0.25, 5.0, 2)
        self.vendor_commission_pct = _clean_int(self.vendor_commission_pct, 5, 0, 25)
        self.vendor_npc_buyer_window_sec = _clean_int(self.vendor_npc_buyer_window_sec, 1800, 0, 86400)
        self.vendor_npc_daily_cap_items = _clean_int(self.vendor_npc_daily_cap_items, 6, 0, 50)
        self.vendor_npc_daily_cap_credits = _clean_int(self.vendor_npc_daily_cap_credits, 5000, 0, 100000)
        max_lvl = 50 if self.galaxy_mode in ('k2', 'combined') else 20
        self.starting_level = _clean_int(self.starting_level, 1, 1, max_lvl)
        self.starting_credits = _clean_int(self.starting_credits, 500, 0, 100000)
        self.death_credit_penalty_pct = _clean_int(self.death_credit_penalty_pct, 0, 0, 50)
        self.pvp_enabled = _clean_bool(self.pvp_enabled, False)
        self.allow_player_chat_commands = _clean_bool(self.allow_player_chat_commands, False)
        raw_admins = self.admin_players
        if isinstance(raw_admins, str):
            raw_admins = [x.strip() for x in raw_admins.split(',')]
        cleaned_admins = []
        for adm in raw_admins or ():
            aname = str(adm or '').strip()
            if aname and aname.lower() not in {x.lower() for x in cleaned_admins}:
                cleaned_admins.append(aname[:48])
        self.admin_players = cleaned_admins[:32]
        self.motd = ' '.join(str(self.motd or '').split())[:160]
        raw_rcon = _clean_int(self.rcon_port, 0, -1, 65535)
        self.rcon_port = 0 if raw_rcon <= 0 else max(1024, min(65535, raw_rcon))
        slot = _clean_int(self.save_slot, 1000, 0, 999999)
        self.save_slot = 1000 if slot in (0, 1) else max(2, min(999999, slot))
        self.public_host = str(self.public_host or '').strip()[:120]
        self.idle_shard_ttl_sec = _clean_int(self.idle_shard_ttl_sec, 180, 30, 3600)
        self.day_night_cycle_sec = _clean_float(self.day_night_cycle_sec, 1200.0, 10.0, 86400.0, 1)
        try:
            hr_raw = None if (isinstance(self.initial_world_hour, bool) or self.initial_world_hour is None) else float(self.initial_world_hour)
        except (TypeError, ValueError, OverflowError):
            hr_raw = None
        if hr_raw is None or not math.isfinite(hr_raw):
            self.initial_world_hour = 10.0
        else:
            self.initial_world_hour = round(hr_raw % 24.0, 2)
        self.npc_barks_enabled = _clean_bool(self.npc_barks_enabled, True)
        self.authoritative_vault = _clean_bool(self.authoritative_vault, True)
        self.shard_port_span = _clean_int(self.shard_port_span, 16, 2, 64)
        self.single_port_mux = _clean_bool(self.single_port_mux, False)
        self.enforce_raid_level_gate = _clean_bool(self.enforce_raid_level_gate, True)
        self.enforce_raid_attunement = _clean_bool(self.enforce_raid_attunement, True)
        self.gear_attunement_enabled = _clean_bool(getattr(self, 'gear_attunement_enabled', False), False)
        self.species_traits = _clean_bool(getattr(self, 'species_traits', False), False)
        self.alignment_boons = _clean_bool(getattr(self, 'alignment_boons', False), False)
        self.auto_update_enabled = _clean_bool(self.auto_update_enabled, False)
        self.auto_report_crashes = _clean_bool(self.auto_report_crashes, False)
        try:
            self.github_repo = updater_mod.validate_github_repo(str(self.github_repo or 'KennyG1990/kotor-unscripted'))
        except ValueError:
            self.github_repo = 'KennyG1990/kotor-unscripted'
        try:
            self.github_branch = updater_mod.validate_git_branch(str(self.github_branch or 'main'))
        except ValueError:
            self.github_branch = 'main'
        raw_remote = str(self.github_remote_url or '').strip()[:260]
        if raw_remote:
            try:
                self.github_remote_url = updater_mod.validate_git_remote_url(raw_remote, allow_local_dir=False)
            except ValueError:
                self.github_remote_url = ''
        else:
            self.github_remote_url = ''
        self.update_check_interval_sec = _clean_float(self.update_check_interval_sec, 120.0, 10.0, 86400.0, 1)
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
        self.temperature = _clean_float(self.temperature, 0.7, 0.0, 1.5, 2)
        self.usd_hour_cap = _clean_float(self.usd_hour_cap, 1.0, 0.05, 50.0, 2)
        self.max_llm_calls_per_hour = _clean_int(self.max_llm_calls_per_hour, 60, 0, 1000)
        self.council_enabled = _clean_bool(self.council_enabled, True)
        cmode = str(self.council_autonomy_mode or 'directives_only').strip().lower()
        self.council_autonomy_mode = (
            cmode
            if cmode in ('directives_only', 'autonomous_skirmishes', 'full_autonomous')
            else 'directives_only'
        )
        self.council_cadence_minutes = _clean_int(self.council_cadence_minutes, 10, 1, 120)
        self.council_max_llm_calls_per_hour = _clean_int(self.council_max_llm_calls_per_hour, 12, 0, 120)
        self.public_listing = _clean_bool(self.public_listing, False)
        raw_dir_url = str(self.directory_url or '').strip()[:260]
        if raw_dir_url:
            try:
                self.directory_url = dir_mod.validate_directory_url(raw_dir_url)
            except ValueError:
                self.directory_url = ''
        else:
            self.directory_url = ''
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
    path.write_text(json.dumps(asdict(cfg), indent=2, allow_nan=False) + '\n', encoding='utf-8')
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
    """Routes dedicated server NPC queries & ping checks across OpenRouter (with fallbacks) or Player2.

    Supports non-blocking bounded background execution (`submit_async` / `drain_completed`) so live
    LLM calls never stall shard combat, Medbay evacuations, or cluster `step()` ticks (`MMO-BUG-10`).
    """

    def __init__(self, root, config: SandboxServerConfig, *, explicit_key='', client_factory=None,
                 ai_cooldown_sec: float = 3.5, max_workers: int = 4):
        self.root = Path(root)
        self.config = config.clean()
        self.explicit_key = str(explicit_key or '').strip()
        self._custom_client_factory = client_factory is not None
        if client_factory is None:
            from .player2 import Player2Client
            self.client_factory = Player2Client
        else:
            self.client_factory = client_factory
        self.game_client_id = _project_game_client_id(self.root)
        self.ai_cooldown_sec = max(0.0, float(ai_cooldown_sec))
        self._max_workers = max(1, min(8, int(max_workers or 4)))
        self._async_lock = threading.RLock()
        self._executor = concurrent.futures.ThreadPoolExecutor(
            max_workers=self._max_workers,
            thread_name_prefix='sbx_ai',
        )
        self._inflight = {}         # (player_lower, kind_lower) -> dict(token, submitted_at, timeout_sec, fallback, callback)
        self._completed = collections.deque()
        self._player_cooldowns = {} # player_lower -> monotonic_ready_at
        self._closed = False
        self._call_timestamps = {
            'npc': collections.deque(),
            'council': collections.deque(),
        }
        self._npcCalls = {
            'attempted': 0,
            'executed': 0,
            'fallback': 0,
            'capped': 0,
            'errors': 0,
            'council_executed': 0,
            'council_fallback': 0,
            'skip_reasons': {},
        }

    def allow_llm_call(self, kind: str = 'npc', *, cap: int | None = None, now: float | None = None) -> tuple[bool, str]:
        """Enforce server-wide hourly Joule/call limits (`SPEC-409 §1b`) using a 3600s sliding window."""
        k = 'council' if str(kind).strip().lower() == 'council' else 'npc'
        ts = time.monotonic() if now is None else float(now)
        if cap is None:
            limit = int(self.config.council_max_llm_calls_per_hour if k == 'council' else self.config.max_llm_calls_per_hour)
        else:
            limit = max(0, int(cap))
        with self._async_lock:
            self._npcCalls['attempted'] = int(self._npcCalls['attempted']) + 1
            dq = self._call_timestamps.setdefault(k, collections.deque())
            while dq and (ts - dq[0]) >= 3600.0:
                dq.popleft()
            if limit <= 0 or len(dq) >= limit:
                self._npcCalls['capped'] = int(self._npcCalls['capped']) + 1
                self._npcCalls['fallback'] = int(self._npcCalls['fallback']) + 1
                reasons = self._npcCalls['skip_reasons']
                rkey = f'{k}:capped'
                reasons[rkey] = int(reasons.get(rkey, 0)) + 1
                return False, 'hourly_cap_reached'
            dq.append(ts)
            if k == 'council':
                self._npcCalls['council_executed'] = int(self._npcCalls['council_executed']) + 1
            else:
                self._npcCalls['executed'] = int(self._npcCalls['executed']) + 1
            return True, 'ok'

    def record_fallback(self, kind: str = 'npc', reason: str = 'offline') -> None:
        k = 'council' if str(kind).strip().lower() == 'council' else 'npc'
        with self._async_lock:
            if k == 'council':
                self._npcCalls['council_fallback'] = int(self._npcCalls['council_fallback']) + 1
            self._npcCalls['fallback'] = int(self._npcCalls['fallback']) + 1
            reasons = self._npcCalls['skip_reasons']
            rkey = f'{k}:{str(reason or "offline")[:32]}'
            reasons[rkey] = int(reasons.get(rkey, 0)) + 1

    def ai_telemetry_snapshot(self, *, now: float | None = None) -> dict:
        ts = time.monotonic() if now is None else float(now)
        with self._async_lock:
            for dq in self._call_timestamps.values():
                while dq and (ts - dq[0]) >= 3600.0:
                    dq.popleft()
            return {
                'attempted': int(self._npcCalls['attempted']),
                'executed': int(self._npcCalls['executed']),
                'fallback': int(self._npcCalls['fallback']),
                'capped': int(self._npcCalls['capped']),
                'errors': int(self._npcCalls['errors']),
                'council_executed': int(self._npcCalls['council_executed']),
                'council_fallback': int(self._npcCalls['council_fallback']),
                'npc_calls_last_hour': len(self._call_timestamps.get('npc') or ()),
                'council_calls_last_hour': len(self._call_timestamps.get('council') or ()),
                'max_llm_calls_per_hour': int(self.config.max_llm_calls_per_hour),
                'council_max_llm_calls_per_hour': int(self.config.council_max_llm_calls_per_hour),
                'skip_reasons': dict(self._npcCalls['skip_reasons']),
            }

    def has_live_backend(self) -> bool:
        """Return True when a live AI route (or test client factory) is active for async dispatch."""
        if self._custom_client_factory:
            return True
        if self.config.ai_provider == 'player2':
            return True
        return bool(_resolve_openrouter_key(self.root, self.explicit_key))

    def inflight_count(self) -> int:
        with self._async_lock:
            return len(self._inflight)

    def submit_async(self, player_name: str, request_kind: str, fn, callback, *,
                     fallback=None, timeout_sec: float = 12.0,
                     bypass_cooldown: bool = False, now: float | None = None) -> tuple[bool, str]:
        """Submit a blocking LLM call to the bounded background worker pool without stalling tick loops."""
        ts = time.monotonic() if now is None else float(now)
        p_key = str(player_name or 'server').strip().lower() or 'server'
        k_key = str(request_kind or 'npc').strip().lower() or 'npc'
        req_key = (p_key, k_key)
        with self._async_lock:
            if self._closed:
                return False, 'closed'
            if req_key in self._inflight:
                return False, 'in_flight'
            cd_until = float(self._player_cooldowns.get(p_key, 0.0))
            if not bypass_cooldown and ts < cd_until:
                return False, 'cooldown'
            self._player_cooldowns[p_key] = ts + self.ai_cooldown_sec
            token = object()
            self._inflight[req_key] = dict(
                token=token,
                submitted_at=ts,
                timeout_sec=max(0.05, float(timeout_sec)),
                fallback=fallback,
                callback=callback,
            )

        def _worker():
            try:
                out = fn()
            except Exception:
                out = fallback
            with self._async_lock:
                self._completed.append((req_key, token, out, callback))

        try:
            self._executor.submit(_worker)
        except Exception:
            with self._async_lock:
                self._inflight.pop(req_key, None)
            return False, 'executor_unavailable'
        return True, 'queued'

    def drain_completed(self, *, now: float | None = None, max_items: int = 16) -> int:
        """Invoke completed or timed-out AI callbacks safely on the main server thread."""
        ts = time.monotonic() if now is None else float(now)
        ready = []
        with self._async_lock:
            timed_out_keys = [
                rk for rk, info in self._inflight.items()
                if (ts - float(info['submitted_at'])) >= float(info['timeout_sec'])
            ]
            for rk in timed_out_keys:
                info = self._inflight.pop(rk, None)
                if info and callable(info.get('callback')):
                    ready.append((info['callback'], info.get('fallback')))
            count = 0
            while self._completed and count < max_items:
                req_key, token, payload, cb = self._completed.popleft()
                cur = self._inflight.get(req_key)
                if cur is None or cur.get('token') is not token:
                    continue
                self._inflight.pop(req_key, None)
                if callable(cb):
                    ready.append((cb, payload if payload is not None else cur.get('fallback')))
                count += 1
        for cb, payload in ready:
            try:
                cb(payload)
            except Exception:
                pass
        return len(ready)

    def prune_cooldowns(self, *, now: float | None = None) -> int:
        """Remove expired per-player cooldown timestamps without disturbing active cooldowns."""
        ts = time.monotonic() if now is None else float(now)
        removed = 0
        with self._async_lock:
            expired = [k for k, v in self._player_cooldowns.items() if float(v or 0.0) <= ts]
            for k in expired:
                self._player_cooldowns.pop(k, None)
                removed += 1
        return removed

    def shutdown(self, wait: bool = False):
        with self._async_lock:
            if self._closed:
                return
            self._closed = True
            self._inflight.clear()
            self._completed.clear()
        try:
            self._executor.shutdown(wait=wait, cancel_futures=True)
        except TypeError:
            self._executor.shutdown(wait=wait)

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
                f"Speak to faction recruiters at their HQs, inspect '!jobs', or check '!story' to forge your path."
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
            f"You are NPC ({npc_role}) on {zone_label} in Star Wars KotOR Persistent Galaxy Server. "
            f"Addressing {player_name} (Rank: {player_rank}, Level {player_level}; Jedi/Sith Force Trial unlock is Lv {self.config.jedi_unlock_level}). "
            f"Never claim instant '!join' chat shortcuts; direct hopefuls to HQ faction recruiters for lore induction. "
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

    def run_grounded_npc_turn(self, dossier: dict, speech: str, *, fallback: dict,
                              max_tokens: int = 240, wait: int = 25, compiled_prompt: str = '') -> dict:
        """Run a PDVA-grounded NPC dialogue turn against Player2 or OpenRouter using canonical state dossier."""
        offers = dossier.get('available_offers') or []
        max_offer_idx = max(0, len(offers) - 1)
        schema = dict(
            type='object',
            additionalProperties=False,
            properties=dict(
                reply=dict(type='string', minLength=6, maxLength=220),
                npc_bark=dict(type='string', maxLength=96),
                proposed_action=dict(
                    type='string',
                    enum=[
                        'none',
                        'start_induction',
                        'complete_induction',
                        'offer_storylet',
                        'check_turnin',
                        'open_board',
                        'reveal_lore_lead',
                        'accept_offer',
                        'counter_offer',
                        'refuse_offer',
                        'dispatch_contract',
                        'adjust_local_tariff',
                        'share_intel',
                        'guard_secret',
                        'issue_local_bounty',
                        'call_guards',
                    ],
                ),
                offer_index=dict(type='integer', minimum=-1, maximum=max_offer_idx),
                mood=dict(type='string', enum=['respectful', 'cautious', 'hostile', 'warm', 'conspiratorial']),
            ),
            required=['reply', 'npc_bark', 'proposed_action', 'offer_index', 'mood'],
        )
        npc = dossier.get('npc') or {}
        player = dossier.get('player') or {}
        ind = dossier.get('induction_status') or {}
        active_lines = '\n'.join(
            f"- [{q.get('archetype')}] {q.get('title')} | stage={q.get('stage_label')} | has_item={q.get('has_required_item')}"
            for q in (dossier.get('active_quests') or ())
        ) or '- None active'
        offer_lines = '\n'.join(
            f"- {idx}: [{o.get('quest_tier')}/{o.get('archetype')}] {o.get('title')}"
            for idx, o in enumerate(offers)
        ) or '- None on board'
        mem_lines = '; '.join(npc.get('memory') or ()) or 'First meeting.'
        deed_lines = '; '.join(player.get('recent_deeds') or ()) or 'No major deeds recorded yet.'
        nemesis_lines = ', '.join(player.get('active_nemeses') or ()) or 'None'
        sys_prompt = compiled_prompt.strip() if str(compiled_prompt or '').strip() else (
            f"You are {npc.get('name')} ({npc.get('title')}, role={npc.get('role')}, faction={npc.get('faction_id') or 'Independent'}) "
            f"in {dossier.get('zone_label')} ({dossier.get('planet')}).\n"
            f"PLAYER DOSSIER (CANONICAL SERVER TRUTH — NEVER CONTRADICT):\n"
            f"- Name={player.get('name')}, Lv={player.get('level')}, Class={player.get('class_key')}, Align={player.get('alignment_band')}, "
            f"Act={player.get('act_title')}\n"
            f"- Affiliations={', '.join(player.get('affiliations') or ()) or 'Unaligned'} | RivalConflicts={', '.join(player.get('rival_conflicts') or ()) or 'None'}\n"
            f"- Deeds: {deed_lines} | Nemeses: {nemesis_lines} | Past Memory With You: {mem_lines}\n"
            f"- Faction Induction State Here: {ind.get('status')} ({ind.get('detail')})\n"
            f"ACTIVE QUESTS:\n{active_lines}\nAVAILABLE OFFERS HERE:\n{offer_lines}\n"
            f"RULES: Reply in 1-2 vivid in-character KotOR sentences matching exact deeds/alignment/faction state. "
            f"FIRST-PERSON SPOKEN DIALOGUE ONLY (no third-person narration or *actions*, max 135 chars). "
            f"NEVER claim the player joined via '!join' or invent quests outside ACTIVE/AVAILABLE. "
            f"Pick `proposed_action` strictly from the enum; validator will reject impossible actions."
        )
        allowed, cap_reason = self.allow_llm_call('npc')
        if not allowed:
            fb = dict(fallback)
            fb['capped'] = True
            fb['skip_reason'] = cap_reason
            return fb
        try:
            out, _, _ = self._call_structured(
                [
                    dict(role='system', content=sys_prompt),
                    dict(role='user', content=str(speech or 'What guidance do you have for me?')[:220]),
                ],
                'sandbox_grounded_npc_pdva',
                schema,
                lambda v: dict(
                    reply=' '.join(str(v['reply']).split())[:220],
                    npc_bark=' '.join(str(v.get('npc_bark') or '').split())[:96],
                    proposed_action=str(v.get('proposed_action') or 'none'),
                    offer_index=int(v.get('offer_index', -1)),
                    mood=str(v.get('mood') or 'cautious'),
                ),
                max_tokens=max_tokens,
                wait=wait,
            )
            return out
        except Exception:
            with self._async_lock:
                self._npcCalls['errors'] = int(self._npcCalls['errors']) + 1
            self.record_fallback('npc', 'call_error')
            return fallback

    def run_council_sitting(self, picture: dict, legal_moves: list[dict], *, fallback: dict,
                            max_tokens: int = 220, wait: int = 20) -> dict:
        """Run one batched LLM Faction Council strategic sitting (`AILIVE-3`), bounded by council cap."""
        if not legal_moves or not self.has_live_backend():
            self.record_fallback('council', 'offline_or_empty')
            return dict(fallback)
        allowed, cap_reason = self.allow_llm_call('council', cap=self.config.council_max_llm_calls_per_hour)
        if not allowed:
            fb = dict(fallback)
            fb['capped'] = True
            fb['skip_reason'] = cap_reason
            return fb

        move_enums = sorted({str(m.get('move') or '') for m in legal_moves if m.get('move')})
        if not move_enums:
            self.record_fallback('council', 'no_moves')
            return dict(fallback)
        schema = dict(
            type='object',
            additionalProperties=False,
            properties=dict(
                chosen_move=dict(type='string', enum=move_enums),
                target_zone=dict(type='string', maxLength=32),
                target_faction=dict(type='string', maxLength=32),
                casus_belli=dict(type='string', minLength=8, maxLength=150),
            ),
            required=['chosen_move', 'target_zone', 'target_faction', 'casus_belli'],
        )
        move_lines = '\n'.join(
            f"- move={m.get('move')} | zone={m.get('target_zone', '')} | rival={m.get('target_faction', '')} | note={m.get('summary', '')}"
            for m in legal_moves[:8]
        )
        sys_prompt = (
            f"You convene the {picture.get('faction_name', 'Faction')} High Council in Star Wars KotOR.\n"
            f"FACTUAL GALAXY CENSUS (IMMUTABLE STATE):\n"
            f"{picture.get('strat_picture_text', '')}\n"
            f"LEGAL MOVES:\n{move_lines}\n"
            f"Pick one legal move and write a crisp in-character `casus_belli` reason (ASCII <= 120 chars)."
        )
        try:
            out, model_used, _ = self._call_structured(
                [
                    dict(role='system', content=sys_prompt),
                    dict(role='user', content='Issue the Council decree now.'),
                ],
                'sandbox_ailive_council_sitting',
                schema,
                lambda v: dict(
                    chosen_move=str(v['chosen_move']).strip(),
                    target_zone=str(v.get('target_zone') or '').strip().lower()[:32],
                    target_faction=str(v.get('target_faction') or '').strip().lower()[:32],
                    casus_belli=' '.join(str(v['casus_belli']).split())[:150],
                ),
                max_tokens=max_tokens,
                wait=wait,
            )
            out['source'] = self.config.ai_provider
            out['model'] = model_used
            return out
        except Exception:
            with self._async_lock:
                self._npcCalls['errors'] = int(self._npcCalls['errors']) + 1
            self.record_fallback('council', 'call_error')
            return dict(fallback)

    def voice_quest_beat(self, packet: dict, *, fallback: dict,
                         max_tokens: int = 160, wait: int = 25) -> dict:
        """Have Player2/OpenRouter voice an NPC quest beat strictly from engine-invented parameters."""
        began = time.monotonic()
        schema = dict(
            type='object',
            additionalProperties=False,
            properties=dict(
                spoken=dict(type='string', minLength=6, maxLength=150),
                npc_bark=dict(type='string', maxLength=72),
                mood=dict(type='string', enum=['respectful', 'cautious', 'hostile', 'warm', 'conspiratorial', 'desperate', 'proud']),
            ),
            required=['spoken', 'npc_bark', 'mood'],
        )
        pl = packet.get('player') or {}
        ex = packet.get('extra') or {}
        bk = str(packet.get('beat_kind') or 'quest_briefing')
        extra_bits = []
        for k, v in ex.items():
            if bk == 'quest_briefing' and k in ('culprit_index', 'culprit_name', 'is_guilty'):
                continue
            extra_bits.append(f"{k}={v}")
        extra_str = ', '.join(extra_bits) or 'none'
        if bk in ('suspect_alibi', 'suspect_confront'):
            beat_rule_4 = (
                "4. Stay strictly consistent with your guilt flag, fixed alibi, and discovered clues "
                "(if confronted with clues and guilty, react defensively or hint at silence). "
            )
        elif bk == 'disputant_plea':
            beat_rule_4 = (
                "4. On beat=disputant_plea, argue ONLY your own side's grievance (`side_claim`) against "
                "`opposing_disputant` without echoing any neutral patron briefing. "
            )
        elif bk in ('confront_persuade', 'confront_buyoff'):
            beat_rule_4 = (
                "4. On beat=confront_persuade or confront_buyoff, YOU (the speaker) currently hold the "
                "item and are surrendering/selling it to the player—never ask the player to hand it to you. "
            )
        else:
            beat_rule_4 = "4. Ground every word in the exact planet, item, faction, or target above. "
        sys_prompt = (
            f"ROLEPLAY: YOU are NPC {packet.get('speaker_name')} ({packet.get('speaker_role')}) on "
            f"{packet.get('zone_label')} ({packet.get('planet')}) in Star Wars KotOR.\n"
            f"ADDRESSEE: Player {pl.get('name')} (Lv {pl.get('level')} {pl.get('class_key')}, {pl.get('alignment_band')}, "
            f"{pl.get('act_title')}, factions={', '.join(pl.get('affiliations') or ()) or 'Unaligned'}, "
            f"deeds={'; '.join(pl.get('recent_deeds') or ()) or 'none'}, "
            f"nemeses={', '.join(pl.get('active_nemeses') or ()) or 'none'}).\n"
            f"ENGINE-INVENTED QUEST PARAMETERS (IMMUTABLE TRUTH - YOU ONLY VOICE YOUR NPC REACTION):\n"
            f"- beat={bk} | archetype={packet.get('archetype')} | title='{packet.get('title')}'\n"
            f"- briefing='{packet.get('briefing')}' | active_stage={packet.get('stage_kind')}\n"
            f"- target={packet.get('target_name') or 'none'} | item={packet.get('required_item_label') or 'none'} | "
            f"resolution={packet.get('resolution_method') or 'active'}\n"
            f"- extra: {extra_str}\n"
            f"STRICT VOICE RULES:\n"
            f"1. Speak strictly as NPC {packet.get('speaker_name')} addressing {pl.get('name')} ('you'). NEVER speak from the player's POV ('I was tasked').\n"
            f"2. FIRST-PERSON SPOKEN DIALOGUE ONLY - no third-person narration, no *stage directions*, no [Name]: prefix, UNDER 120 chars ending cleanly.\n"
            f"3. NEVER invent quests, NPCs, items, planets, or mechanics outside the engine parameters above.\n"
            f"4. On beat=quest_briefing for murder_investigation, NEVER reveal or guess who committed the crime.\n"
            f"{beat_rule_4}`npc_bark` <= 6 spoken words (or empty)."
        )
        usr_prompt = (
            f"Speak in-character as {packet.get('speaker_name')} to {pl.get('name')} for beat '{bk}'."
        )
        try:
            out, model_used, _ = self._call_structured(
                [dict(role='system', content=sys_prompt), dict(role='user', content=usr_prompt[:200])],
                'sandbox_quest_beat_voice',
                schema,
                lambda v: dict(
                    spoken=' '.join(str(v['spoken']).split()),
                    npc_bark=' '.join(str(v.get('npc_bark') or '').split()),
                    mood=str(v.get('mood') or 'cautious'),
                ),
                max_tokens=max_tokens,
                wait=wait,
            )
            out['source'] = self.config.ai_provider
            out['model'] = model_used
            out['latency_ms'] = max(1, int(round((time.monotonic() - began) * 1000)))
            return out
        except Exception as err:
            fb_err = dict(fallback)
            fb_err['error'] = f'{type(err).__name__}: {err}'[:160]
            return fb_err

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


class SandboxServerDaemon(
    WorldDirectorMixin,
    ProgressionAndQuestsMixin,
    ChatAndInteractionsMixin,
    TransitAndHudMixin,
):
    """Authoritative MMO world simulator driving `--dedicated` real-time sandbox instances."""

    STARTER_KITS = STARTER_KITS

    def __init__(self, root, host, server_dir, config: SandboxServerConfig, *,
                 ai_router=None, seed=None, transfer_callback=None, broadcast_callback=None,
                 shared_players_lock=None, game_dir=None, conquest_mgr=None, cluster_store=None,
                 npc_cards=None, council_mgr=None):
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
        self._owns_cluster_store = cluster_store is None
        self.cluster_store = (
            cluster_store
            if cluster_store is not None
            else store_mod.ClusterStore(self.server_dir, lock=self.shared_players_lock, keep_open=False)
        )
        self._supports_poll_events = None
        self._last_relay_messages = []
        self._last_step_snapshot = None

        self.leader_id = None
        self.player_id = None
        self.last_give_error = ''
        self.anchors = []
        self._vanilla_entry_pos = None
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
        self.seen_chat_events_window = []
        self.players = self._load_players()
        self._active_guest_names = set()
        self._active_client_cids = {}
        self._latest_clients_cache = []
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
        self._synced_contestant = {}
        self._beacon_contestant_until = {}
        self._zone_entry_grace_sent = set()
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
        self.guild_mgr = social_mod.GuildManager(
            self.server_dir, lock=self.shared_players_lock, cluster_store=self.cluster_store
        )
        self.ops_mgr = raids_mod.OpsGroupManager(
            self.server_dir, lock=self.shared_players_lock, cluster_store=self.cluster_store
        )
        self.shard_key = self.config.zone_id
        self.whisper_mgr = social_mod.WhisperManager()
        self.vendor_mgr = vendors_mod.VendorManager(
            self.server_dir, lock=self.shared_players_lock, cluster_store=self.cluster_store
        )
        self.craft_mgr = craft_mod.CraftingManager(
            self.server_dir, lock=self.shared_players_lock, cluster_store=self.cluster_store
        )
        self.merc_mgr = merc_mod.MercenaryManager()
        self.event_mgr = events_mod.GalaxyEventManager()
        self.krayt_mgr = krayt_mod.KraytHuntManager()
        self.holodeck_mgr = raids_mod.HolodeckPracticeManager()
        self.bounty_mgr = bounties_mod.WeeklyBountyManager()
        self.conquest_mgr = (
            conquest_mgr
            if conquest_mgr is not None
            else conquest_mod.ConquestManager(
                self.server_dir,
                galaxy_mode=self.config.galaxy_mode,
                lock=self.shared_players_lock,
                cluster_store=self.cluster_store,
            )
        )
        self.npc_cards = (
            npc_cards
            if npc_cards is not None
            else ailive_cards_mod.NpcCardStore(self.server_dir, lock=self.shared_players_lock)
        )
        self.council_mgr = council_mgr
        self._negotiations = {}
        self.zone_consignment_vendor = None
        self.zone_player_vendors = {}
        self.zone_craft_nodes = {}
        self.zone_harvesters = {}
        self.zone_workbench = None
        self.zone_conquest_beacon = None
        self.zone_garrison = {'owner': '', 'patrol_ids': [], 'quartermaster': None}
        self._last_vendor_tick = 0.0
        self._last_harvester_tick = 0.0
        self._last_fleet_payroll_tick = 0.0
        self._last_conquest_upkeep_at = 0.0
        self._last_runtime_prune_at = 0.0
        self._vendor_walkable_pts = []
        self._vendor_occupied_hub = []
        self._prev_guest_hp = {}
        self._last_combat_hit = {}
        self.menus_opened = 0
        self.interactions_handled = 0
        self.events = []

    def _sandbox_op(self, op, *args):
        op_s = str(op or '')
        if not _SANDBOX_OP_NAME_RE.fullmatch(op_s):
            raise RuntimeError(f'sandbox_op: invalid op {op!r}')
        clean_args = []
        for a in args:
            s = str(a)
            if '\r' in s or '\n' in s or '\x00' in s:
                raise RuntimeError(f'sandbox_op {op_s}: control characters rejected')
            clean_args.append(s)
        cmd_str = 'coopsandbox ' + ' '.join((op_s, *clean_args))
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

    @staticmethod
    def _invoke_menu_dismiss(entry) -> None:
        cb = getattr(entry, 'on_dismiss', None)
        if callable(cb):
            try:
                cb()
            except Exception:
                pass

    def _clear_pending_menus_for(self, player_name: str = '', cid=None, *, invoke_dismiss: bool = True) -> int:
        p_low = str(player_name or '').strip().lower()
        cid_int = None
        if cid is not None:
            try:
                cid_int = int(cid)
            except (TypeError, ValueError):
                cid_int = None
        to_drop = []
        for k, entry in list(self._pending_menus.items()):
            matched = False
            if cid_int is not None and k == cid_int:
                matched = True
            elif p_low and isinstance(k, str) and k.strip().lower() == p_low:
                matched = True
            elif isinstance(entry, _BoundMenuActions):
                if p_low and entry.player_name.lower() == p_low:
                    matched = True
                elif cid_int is not None and entry.cid == cid_int:
                    matched = True
            if matched:
                to_drop.append(k)
        for k in to_drop:
            removed = self._pending_menus.pop(k, None)
            if invoke_dismiss and removed is not None:
                self._invoke_menu_dismiss(removed)
        return len(to_drop)

    def _prune_expired_menus(self, now: float) -> None:
        expired_keys = [
            k
            for k, entry in list(self._pending_menus.items())
            if isinstance(entry, _BoundMenuActions)
            and entry.ttl > 0.0
            and (now - entry.created_at) > entry.ttl
        ]
        for k in expired_keys:
            removed = self._pending_menus.pop(k, None)
            if removed is not None:
                self._invoke_menu_dismiss(removed)

    def _evict_player(self, gname, *, transferring: bool = False):
        if not gname:
            return
        prev_cid = self._active_client_cids.pop(gname, None)
        self._clear_pending_menus_for(gname, cid=prev_cid, invoke_dismiss=True)
        if hasattr(self, 'craft_mgr') and hasattr(self.craft_mgr, 'abort_synthesis_session'):
            try:
                self.craft_mgr.abort_synthesis_session(gname)
            except Exception:
                pass
        partner = self.trade_mgr.clear_player(gname)
        if partner:
            self._say(f"[TRADE] Trade between {gname} and {partner} cancelled (player left zone).")
        self.whisper_mgr.clear_player(gname)
        if hasattr(self, 'merc_mgr') and self.merc_mgr is not None:
            self.merc_mgr.dismiss_for_owner(self, gname, target='all')
        if hasattr(self, 'holodeck_mgr') and self.holodeck_mgr is not None:
            self.holodeck_mgr.on_player_leave(self, gname)
        self._prev_guest_hp.pop(gname, None)
        self._last_combat_hit.pop(gname, None)
        self._despawn_personal_champion(gname)
        for qid, sp in list((getattr(self, 'dq_spawns', None) or {}).items()):
            if isinstance(sp, dict) and str(sp.get('owner') or '').lower() == gname.lower():
                if hasattr(self, '_despawn_dynamic_quest_props'):
                    self._despawn_dynamic_quest_props(qid)
                else:
                    self.dq_spawns.pop(qid, None)
        self._leave_party_by_name(gname, silent=True, evicting=True)
        if not transferring and hasattr(self, 'ops_mgr'):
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
        self._synced_contestant.pop(gname, None)
        self._beacon_contestant_until.pop(gname, None)
        self._zone_entry_grace_sent.discard(gname)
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
            self._save_players(names=updated_names, write_vaults=True)
        return len(updated_names)

    def import_player_vault(self, name: str) -> bool:
        """Seed a player's persisted authoritative vault snapshot into C++ before they connect."""
        prec = self._ensure_player(name, refresh_from_disk=True)
        store = getattr(self, 'cluster_store', None)
        if store is not None:
            vtok, vb64 = self._call_store(store.load_player_vault_unlocked, store.load_player_vault, name)
            if vtok and vtok != '0':
                prec['owner_token'] = vtok
            if vb64:
                prec['vault_b64'] = vb64
        tok = str(prec.get('owner_token') or '').strip()
        b64 = str(prec.get('vault_b64') or '').strip()
        if not tok or tok == '0' or not b64:
            return False
        try:
            res = self._sandbox_op('vault_import', name, tok, b64)
            return bool((res or {}).get('ok', True))
        except Exception:
            return False

    def _latest_clients(self):
        try:
            net = self.host.state('netstatus')
            return list((net or {}).get('clients') or ())
        except Exception:
            return []

    def send_remote_menu(
        self,
        client_ref,
        spec: dict,
        actions: list,
        *,
        player_name: str = '',
        origin_pos=None,
        ttl: float = 120.0,
        max_dist: float | None = 20.0,
        menu_kind: str = '',
        on_dismiss=None,
    ) -> bool:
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
            int_cid = key
        except (TypeError, ValueError):
            key = str(client_ref)
            int_cid = None

        resolved_name = str(player_name or '').strip()
        resolved_pos = origin_pos
        def _resolve_from_clients(pool) -> bool:
            nonlocal resolved_name, resolved_pos, int_cid
            for c in pool:
                if not isinstance(c, dict):
                    continue
                cname = str((c.get('guest') or {}).get('name') or c.get('name') or '').strip()
                c_cid = c.get('id')
                hit = (int_cid is not None and c_cid is not None and int(c_cid) == int_cid) or (
                    resolved_name and cname.lower() == resolved_name.lower()
                ) or (
                    not resolved_name and isinstance(key, str) and cname.lower() == key.lower()
                )
                if hit:
                    if not resolved_name:
                        resolved_name = cname
                    if resolved_pos is None:
                        pos = (c.get('guest') or {}).get('position')
                        if isinstance(pos, (list, tuple)) and len(pos) >= 2:
                            resolved_pos = (
                                float(pos[0]),
                                float(pos[1]),
                                float(pos[2]) if len(pos) >= 3 else 0.0,
                            )
                    if int_cid is None and c_cid is not None:
                        try:
                            int_cid = int(c_cid)
                        except (TypeError, ValueError):
                            pass
                    return True
            return False

        if not resolved_name or resolved_pos is None:
            found = bool(self._latest_clients_cache and _resolve_from_clients(self._latest_clients_cache))
            if not found:
                _resolve_from_clients(self._latest_clients())
        if not resolved_name and int_cid is not None:
            for pname, pcid in self._active_client_cids.items():
                if pcid == int_cid:
                    resolved_name = pname
                    break
        if not resolved_name and isinstance(key, str):
            resolved_name = key

        prev_entry = self._pending_menus.get(key)
        if isinstance(prev_entry, _BoundMenuActions):
            new_kind = str(menu_kind or '').strip()
            same_owner = bool(
                resolved_name
                and prev_entry.player_name
                and prev_entry.player_name.lower() == resolved_name.lower()
            )
            if not (same_owner and new_kind and prev_entry.menu_kind == new_kind):
                self._invoke_menu_dismiss(prev_entry)

        self._pending_menus[key] = _BoundMenuActions(
            actions or (),
            cid=int_cid,
            player_name=resolved_name,
            created_at=time.monotonic(),
            ttl=float(ttl),
            origin_pos=resolved_pos,
            max_dist=max_dist,
            menu_kind=menu_kind,
            on_dismiss=on_dismiss,
            zone_id=self.zone.zone_id,
        )
        try:
            res = self._sandbox_op('send_menu', client_ref, b64)
            ok = bool((res or {}).get('ok', True))
            if ok:
                self.menus_opened += 1
            else:
                self._pending_menus.pop(key, None)
            return ok
        except Exception as err:
            self._pending_menus.pop(key, None)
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
                self._evict_player(gname, transferring=True)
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

    def _call_store(self, unlocked_fn, locked_fn, *args, **kwargs):
        store = self.cluster_store
        lock = self.shared_players_lock
        if lock is not None:
            lock.acquire()
            try:
                if store.lock is lock:
                    return unlocked_fn(*args, **kwargs)
                return locked_fn(*args, **kwargs)
            finally:
                lock.release()
        return locked_fn(*args, **kwargs)

    def _load_players(self):
        store = getattr(self, 'cluster_store', None)
        if store is not None:
            return self._call_store(
                store.load_all_players_unlocked,
                store.load_all_players,
                include_vaults=True,
            )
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

    def _save_players(self, names=None, *, write_vaults: bool = False):
        store = getattr(self, 'cluster_store', None)
        if store is not None:
            target_names = set(names) if names is not None else (set(self._dirty_players) | set(self._active_guest_names))
            subset = {pname: self.players[pname] for pname in target_names if pname in self.players}
            if subset:
                self._call_store(
                    store.save_players_unlocked,
                    store.save_players,
                    subset,
                    write_vaults=write_vaults,
                )
            if names is None:
                self._dirty_players.clear()
            return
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

    def _say_to_ship(self, speaker: str, text: str):
        clean = ' '.join(str(text or '').split())[:180]
        if not clean:
            return
        if not sandbox_mod.is_ship_zone(self.zone.zone_id):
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
        if not sandbox_mod.is_ship_zone(self.zone.zone_id):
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
        cur = self.players.get(name)
        rec = None if refresh_from_disk else cur
        if rec is None:
            store = getattr(self, 'cluster_store', None)
            disk_row = None
            if store is not None:
                disk_row = self._call_store(
                    store.load_player_unlocked,
                    store.load_player,
                    name,
                    include_vault=False,
                )
            else:
                disk = self._load_players()
                if name in disk and isinstance(disk[name], dict):
                    disk_row = disk[name]
            if isinstance(disk_row, dict):
                if isinstance(cur, dict):
                    prev_vault = str(cur.get('vault_b64') or '')
                    prev_tok = str(cur.get('owner_token') or '')
                    cur.clear()
                    cur.update(disk_row)
                    if prev_vault and not cur.get('vault_b64'):
                        cur['vault_b64'] = prev_vault
                    if prev_tok and not cur.get('owner_token'):
                        cur['owner_token'] = prev_tok
                    rec = cur
                else:
                    rec = disk_row
                    self.players[name] = rec
            elif isinstance(cur, dict):
                rec = cur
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
                unlocked_ships=['ship_ebon_hawk'],
                active_ship_hull='ship_ebon_hawk',
                ship_guest_invites=[],
                visiting_ship_owner='',
                ship_staging={},
                ship_last_jump_at={},
                ship_fuel_escrow=0,
                ship_crew={},
                ship_upgrades={},
                ship_missions=[],
                party_id=0,
                party_leader='',
                origin_chosen=False,
                starting_zone='',
                background='',
                background_skill_pick='',
                background_offered=False,
                background_seeded=False,
                destiny=destiny_mod.default_state(),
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
            rec.setdefault('unlocked_ships', ['ship_ebon_hawk'])
            rec.setdefault('active_ship_hull', 'ship_ebon_hawk')
            rec.setdefault('ship_guest_invites', [])
            rec.setdefault('visiting_ship_owner', '')
            fleet_mod.ensure_fleet_fields(rec)
            rec.setdefault('party_id', 0)
            rec.setdefault('party_leader', '')
            rec.setdefault('origin_chosen', False)
            rec.setdefault('starting_zone', '')
            origins_mod.ensure_origin_fields(rec)
            destiny_mod.ensure_destiny_fields(rec)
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
        if not prec.get('starter_stipend_granted'):
            start_cr = max(0, int(getattr(self.config, 'starting_credits', 0) or 0))
            if start_cr > 0:
                try:
                    self._sandbox_op('grant', tref, 0, start_cr, '-')
                    prec['credits_granted'] = int(prec.get('credits_granted') or 0) + start_cr
                except RuntimeError as err:
                    self.last_give_error = f'{tref} stipend: {err}'
            max_lvl = 50 if self.config.galaxy_mode in ('k2', 'combined') else 20
            start_lvl = max(1, min(max_lvl, int(getattr(self.config, 'starting_level', 1) or 1)))
            if start_lvl > 1 and self._effective_level(guest_entry) < start_lvl:
                try:
                    self._sandbox_op('set_level', tref, start_lvl)
                except RuntimeError as err:
                    self.last_give_error = f'{tref} starting_level: {err}'
            prec['starter_stipend_granted'] = True
            self._dirty_players.add(gname)
        self._save_players()
        if announce and newly:
            self._say(f"[ARRIVAL] {gname} outfitted with {cls_key.title()} starter gear ({newly} items equipped/in bag).")
        return newly

    def _provision_new_guests(self, clients):
        now_prov = time.monotonic()
        self._latest_clients_cache = list(clients or ())
        prev_active = set(self._active_guest_names)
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
            if cid is not None:
                try:
                    cid_int = int(cid)
                except (TypeError, ValueError):
                    cid_int = None
                if cid_int is not None:
                    prev_bound = self._pending_menus.get(cid_int)
                    if (
                        isinstance(prev_bound, _BoundMenuActions)
                        and prev_bound.player_name
                        and prev_bound.player_name.lower() != str(gname).lower()
                    ):
                        self._clear_pending_menus_for(cid=cid_int, invoke_dismiss=True)
                    old_cid = self._active_client_cids.get(gname)
                    if old_cid is not None and old_cid != cid_int:
                        self._clear_pending_menus_for(gname, cid=old_cid, invoke_dismiss=True)
                    self._active_client_cids[gname] = cid_int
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
            moved_district = False
            if needs_kit:
                cls_key = self._guest_class_key(c, prec)
                self._grant_starter_kit(c, cls_key, announce=True)
                if not prec.get('district') and self.districts:
                    dname = DISTRICT_ORDER[idx % len(DISTRICT_ORDER)]
                    prec['district'] = dname
                    if dname != 'hub_plaza':
                        moved_district = self._move_guest(tref, self.districts[dname])
                self._save_players()
            if (
                arriving
                and not moved_district
                and self.zone.zone_id in ZONE_HUB_SPAWN_OVERRIDES
                and self.districts.get('hub_plaza')
            ):
                gpos = g.get('pos') or c.get('pos')
                near_vanilla = (
                    not isinstance(gpos, (list, tuple))
                    or len(gpos) < 2
                    or (
                        self._vanilla_entry_pos is not None
                        and math.hypot(
                            float(gpos[0]) - self._vanilla_entry_pos[0],
                            float(gpos[1]) - self._vanilla_entry_pos[1],
                        ) <= 12.0
                    )
                )
                if near_vanilla or needs_kit:
                    self._move_guest(tref, self.districts['hub_plaza'])
        for dname in sorted(prev_active - connected_now):
            if now_prov >= float(self._recently_evicted.get(dname, 0.0)):
                self._evict_player(dname, transferring=True)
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
                    if hasattr(self, 'bounty_mgr') and self.bounty_mgr is not None:
                        self.bounty_mgr.sync_engine_title(self, aname, guest_entry=ag)
                    motd = str(getattr(self.config, 'motd', '') or '').strip()
                    if motd:
                        self._say_private(aname, ag, f"[MOTD] {motd}")
                    ag_cid = ag.get('id')
                    if isinstance(ag_cid, int) and ag_cid > 0 and not self._pending_menus.get(ag_cid):
                        self._maybe_offer_background_once(ag_cid, aname, ag)

    def _prune_runtime_state(self, now: float, *, clients=None, wall_now: float | None = None) -> dict:
        """Periodically remove expired monotonic cooldowns and stale transient sessions without harming active state."""
        ts = float(now)
        epoch_now = float(time.time() if wall_now is None else wall_now)
        counts = {
            'cooldowns': 0,
            'hud': 0,
            'negotiations': 0,
            'crafting_sessions': 0,
            'router_cooldowns': 0,
        }

        def _prune_deadline_map(store: dict) -> int:
            if not isinstance(store, dict) or not store:
                return 0
            expired = [k for k, v in store.items() if float(v or 0.0) <= ts]
            for k in expired:
                store.pop(k, None)
            return len(expired)

        for dmap in (
            self._unstuck_cd,
            self._rest_cd,
            self._rally_cd,
            self._medbay_grace_until,
            self._beacon_contestant_until,
            self._npc_bark_cd,
            self._recently_evicted,
        ):
            counts['cooldowns'] += _prune_deadline_map(dmap)

        if isinstance(self._sealed_transit_cd, dict) and self._sealed_transit_cd:
            stale_transit = [k for k, v in self._sealed_transit_cd.items() if (ts - float(v or 0.0)) >= 60.0]
            for k in stale_transit:
                self._sealed_transit_cd.pop(k, None)
            counts['cooldowns'] += len(stale_transit)

        if isinstance(self._tech_cd, dict) and self._tech_cd:
            stale_tech = [k for k, v in self._tech_cd.items() if float(v or 0.0) <= (ts - 600.0)]
            for k in stale_tech:
                self._tech_cd.pop(k, None)
            counts['cooldowns'] += len(stale_tech)

        active_cids = {
            int(c['id'])
            for c in (clients or ())
            if isinstance(c, dict) and c.get('id') is not None
        }
        if isinstance(self._last_hud_sent, dict) and self._last_hud_sent:
            stale_hud = []
            for k, val in self._last_hud_sent.items():
                sent_at = float(val[1]) if isinstance(val, (tuple, list)) and len(val) >= 2 else 0.0
                if clients is not None:
                    if int(k) not in active_cids and (ts - sent_at) >= 60.0:
                        stale_hud.append(k)
                elif (ts - sent_at) >= 300.0:
                    stale_hud.append(k)
            for k in stale_hud:
                self._last_hud_sent.pop(k, None)
            counts['hud'] = len(stale_hud)

        if isinstance(self._negotiations, dict) and self._negotiations:
            stale_neg = []
            for skey, sess in self._negotiations.items():
                if not isinstance(sess, dict):
                    stale_neg.append(skey)
                    continue
                if sess.get('status') != 'open':
                    stale_neg.append(skey)
                    continue
                upd = float(sess.get('updated_at') or sess.get('opened_at') or 0.0)
                if upd <= 0.0 or (epoch_now - upd) > 900.0:
                    stale_neg.append(skey)
            for skey in stale_neg:
                self._negotiations.pop(skey, None)
            counts['negotiations'] = len(stale_neg)

        if hasattr(self, 'craft_mgr') and self.craft_mgr is not None and hasattr(self.craft_mgr, 'prune_stale_sessions'):
            counts['crafting_sessions'] = len(
                self.craft_mgr.prune_stale_sessions(now_ts=epoch_now, max_idle_sec=1800.0)
            )
        if hasattr(self.ai_router, 'prune_cooldowns'):
            counts['router_cooldowns'] = int(self.ai_router.prune_cooldowns(now=ts))
        return counts

    def consume_relay_messages(self) -> list:
        msgs = list(getattr(self, '_last_relay_messages', ()) or ())
        self._last_relay_messages = []
        return msgs

    def step(self):
        """Advance server tick: real-time zero-pause enforcement, chests, spawns, boss, chat, GTA bots."""
        now = time.monotonic()
        if hasattr(self.ai_router, 'drain_completed'):
            self.ai_router.drain_completed(now=now)
        dump = None
        net = None
        polled_chat = None
        polled_chat_events = None
        polled_events = None
        bundled_guest_actions = None
        self._last_relay_messages = []

        if getattr(self, '_supports_step_bundle', None) is not False:
            want_actions = 1 if (hasattr(self, '_has_combat_entities') and self._has_combat_entities()) else 0
            try:
                sb = self._sandbox_op('step_bundle', 1000, want_actions)
            except RuntimeError as err:
                msg = str(err).lower()
                if getattr(self, '_supports_step_bundle', None) is None and (
                    'unknown' in msg or 'usage:' in msg or 'unsupported' in msg
                ):
                    self._supports_step_bundle = False
                else:
                    raise
            else:
                if (
                    isinstance(sb, dict)
                    and 'dump' in sb
                    and 'net' in sb
                    and 'chat' in sb
                    and 'events' in sb
                ):
                    self._supports_step_bundle = True
                    self._supports_poll_events = True
                    dump = sb.get('dump') or {}
                    net = sb.get('net') or {}
                    polled_chat = sb.get('chat') or ()
                    if 'chat_events' in sb:
                        polled_chat_events = sb.get('chat_events') or ()
                    polled_events = sb.get('events') or ()
                    self._last_relay_messages = list(sb.get('messages') or ())
                    raw_ga = sb.get('guest_actions')
                    bundled_guest_actions = raw_ga if isinstance(raw_ga, dict) else {}
                elif getattr(self, '_supports_step_bundle', None) is None:
                    self._supports_step_bundle = False

        if dump is None or net is None:
            dump = self.host.state('dumpstate 1000')
            net = self.host.state('netstatus')
            if getattr(self, '_supports_poll_events', None) is not False:
                try:
                    pe = self._sandbox_op('poll_events')
                except RuntimeError as err:
                    msg = str(err).lower()
                    if getattr(self, '_supports_poll_events', None) is None and (
                        'unknown' in msg or 'usage:' in msg or 'unsupported' in msg
                    ):
                        self._supports_poll_events = False
                else:
                    if isinstance(pe, dict) and 'chat' in pe and 'events' in pe:
                        self._supports_poll_events = True
                        polled_chat = pe.get('chat') or ()
                        if 'chat_events' in pe:
                            polled_chat_events = pe.get('chat_events') or ()
                        polled_events = pe.get('events') or ()
                        self._last_relay_messages = list(pe.get('messages') or ())
                    elif getattr(self, '_supports_poll_events', None) is None:
                        self._supports_poll_events = False
        self._clear_story_blockers(dump)
        if self.zone.zone_id == 'liv_m99aa':
            self._cleanup_liv_m99aa_npcs(dump.get('nearby'))
        if dump.get('leader'):
            self.leader_id = int(dump['leader'])
        if dump.get('player') or self.leader_id:
            self.player_id = int(dump.get('player') or self.leader_id)

        clients_pre = net.get('clients') or []
        last_container_scan = float(getattr(self, '_last_container_scan_at', 0.0) or 0.0)
        if clients_pre or last_container_scan <= 0.0 or ((now - last_container_scan) >= 2.0):
            stripped, seeded = strip_and_seed_containers(
                self.host, self.leader_id, dump.get('nearby'),
                container_timers=self.container_timers, rng=self.rng,
                chest_respawn_sec=self.config.chest_respawn_sec, now=now,
                loot_table=(K2_CHEST_LOOT_TABLE if (self.zone.game_id == 'k2' or self.config.galaxy_mode == 'k2') else CHEST_LOOT_TABLE),
            )
            self.containers_stripped += stripped
            self.containers_seeded += seeded
            self._last_container_scan_at = now

        self._provision_new_guests(clients_pre)
        self._prune_expired_menus(now)
        by_id = {x.get('id'): x for x in (dump.get('nearby') or []) if isinstance(x, dict) and x.get('id')}
        self._update_combat_and_spawns(net, dump, now, guest_actions=bundled_guest_actions)
        self._process_chat_and_clicks(net, by_id=by_id, chat_lines=polled_chat, chat_events=polled_chat_events)
        clients = net.get('clients') or []
        self._poll_interactions(clients, by_id, now, polled_events=polled_events)
        if hasattr(self, 'merc_mgr') and self.merc_mgr is not None:
            self.merc_mgr.step(self, clients, by_id, now)
        if hasattr(self, 'event_mgr') and self.event_mgr is not None:
            self.event_mgr.step(self, clients, by_id, now)
        if getattr(self, 'krayt_mgr', None) is not None:
            self.krayt_mgr.step(self, clients, by_id, now)
        if hasattr(self, 'holodeck_mgr') and self.holodeck_mgr is not None:
            self.holodeck_mgr.step(self, clients, by_id, now, polled_events=polled_events)
        self._publish_mmo_hud(clients, by_id, now)
        if (now - self._last_vendor_tick) >= 15.0:
            self._last_vendor_tick = now
            vendors_mod.step_vendors(self, now)
        if (now - self._last_harvester_tick) >= 15.0:
            self._last_harvester_tick = now
            if hasattr(self, 'craft_mgr') and self.craft_mgr is not None:
                for h_msg in self.craft_mgr.step_harvesters(self):
                    self._say(h_msg)
        if (now - getattr(self, '_last_fleet_payroll_tick', 0.0)) >= 30.0:
            self._last_fleet_payroll_tick = now
            for c_ent in clients or ():
                pn_c = ((c_ent.get('guest') or {}).get('name') or c_ent.get('name') or '').strip()
                if pn_c:
                    for p_msg in fleet_mod.process_crew_payroll(self, pn_c):
                        self._say_to_player(pn_c, c_ent, p_msg)
        if (now - self._last_conquest_upkeep_at) >= 15.0:
            self._last_conquest_upkeep_at = now
            for ev in self.conquest_mgr.tick_upkeep():
                prev_n = conquest_mod.faction_short_name(ev.get('previous_owner') or '')
                self._say(f"[CONQUEST UPKEEP] {prev_n} overextension collapsed at {ev.get('label') or ev.get('zone_id')}!")
                if ev.get('zone_id') == self.zone.zone_id:
                    conquest_mod.sync_zone_conquest_garrison(self, force_respawn=True)
            if conquest_mod.is_contestable_zone(self.zone.zone_id, self.config.galaxy_mode)[0]:
                t_now = self.conquest_mgr.get_territory(self.zone.zone_id) or {}
                if str(t_now.get('owner') or '') != str((getattr(self, 'zone_garrison', None) or {}).get('owner') or ''):
                    conquest_mod.sync_zone_conquest_garrison(self)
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

        if (now - self._last_runtime_prune_at) >= 30.0:
            self._last_runtime_prune_at = now
            self._prune_runtime_state(now, clients=clients)

        if now - self.last_status_write >= 2.0:
            self.last_status_write = now
            if self.transfer_callback is None:
                self.write_status(net=net)
        self._last_step_snapshot = (net, dump)
        return (net, dump)

    def shutdown(self):
        if hasattr(self, 'merc_mgr') and self.merc_mgr is not None:
            try:
                self.merc_mgr.despawn_all(self)
            except Exception:
                pass
        if hasattr(self, 'event_mgr') and self.event_mgr is not None:
            try:
                self.event_mgr.cleanup(self)
            except Exception:
                pass
        if getattr(self, 'krayt_mgr', None) is not None:
            try:
                self.krayt_mgr.cleanup(self)
            except Exception:
                pass
        if hasattr(self, 'holodeck_mgr') and self.holodeck_mgr is not None:
            try:
                self.holodeck_mgr.cleanup(self)
            except Exception:
                pass
        if hasattr(self.ai_router, 'shutdown'):
            self.ai_router.shutdown(wait=False)
        if getattr(self, '_owns_cluster_store', False) and getattr(self, 'cluster_store', None) is not None:
            self.cluster_store.close()

    def _handle_destiny_spend_event(
        self,
        pname: str,
        guest_entry: dict | None,
        mode: str,
        *,
        target_alive: bool = True,
        ally_distance_m: float = 0.0,
        now: float | None = None,
    ) -> dict:
        prec = self._ensure_player(pname, mark_dirty=True)
        force_class_ids = {
            int(s['class_id'])
            for s in (*sandbox_mod.ADVANCED_CLASS_SPECS.values(), *sandbox_mod.PRESTIGE_CLASS_SPECS.values())
            if s.get('force')
        }
        g_info = (guest_entry or {}).get('guest') or {}
        g_cids = {int(g_info.get('class_id') or -1)} | {
            int(c.get('class') or -1) for c in (g_info.get('classes') or ()) if isinstance(c, dict)
        }
        is_force = bool(
            prec.get('awakened')
            or story_mod.class_group_of(prec) == 'force'
            or bool(g_cids & force_class_ids)
        )
        res = destiny_mod.spend(
            prec,
            mode,
            now=now,
            target_alive=target_alive,
            ally_distance_m=ally_distance_m,
            is_force_user=is_force,
        )
        if res.get('ok'):
            self._dirty_players.add(pname)
            self._save_players(names=[pname])
        if res.get('message'):
            if guest_entry is not None:
                self._say_to_player(pname, guest_entry, f"[DESTINY] {pname}: {res['message']}")
            else:
                self._say(f"[DESTINY] {pname}: {res['message']}")
        return res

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
            mercs_active=len(self.merc_mgr.active_mercs) if hasattr(self, 'merc_mgr') and self.merc_mgr is not None else 0,
            active_event=(
                dict(
                    event_id=self.event_mgr.active_event.get('event_id'),
                    name=self.event_mgr.active_event.get('name'),
                    stage=self.event_mgr.active_event.get('stage'),
                )
                if hasattr(self, 'event_mgr') and self.event_mgr is not None and self.event_mgr.active_event
                else None
            ),
            events=self.events[-8:],
            updated_at=time.time(),
        )
        (self.server_dir / 'server-status.json').write_text(json.dumps(summary, indent=2), encoding='utf-8')
        return summary
