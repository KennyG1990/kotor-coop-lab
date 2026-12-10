"""Deep MMO Crafting Engine (`CRAFT-1`..`CRAFT-8`) for KotOR: Unscripted.

Architecture:
- `CRAFT-1`: 4-axis planetary resource chemistry (`Conductivity`, `Density`, `Resonance`, `Stability`, 1..1000)
  with deterministic epoch rotations, frontier clickable harvesting nodes, and Salvage Core drops.
- `CRAFT-2`: Tactical 4-6 turn Workbench Synthesis mini-game inside `ModMenuScreen`, `BonusFeat` imprinting,
  deliberate Corrupted Over-Tuning (`stability < 0` -> Tier-S boon + real drawback), and zero-gacha
  BoP Raid Catalyst protection on blow-out.
- `CRAFT-3`: Maker's Mark provenance (`Forged by <Name> - Q<N>`), soft-floor non-destructive wear (`0..100`,
  attenuating craft bonuses below `20` without ever deleting items), and atomic Master Repair Kits.
- `CRAFT-4`: 3-part modular sub-components (tradeable via `MARKET-1`/`MARKET-2`), Augment Essence Cores,
  and deterministic pity-protected Reverse Engineering with strict anti-arbitrage scrap caps.
- `CRAFT-5`: 2-of-4 Crafting Specializations (`Artifice`, `Armormech`, `Armstech`, `Biochem`), BoP Raid
  Catalyst Work Orders / Commission Escrow (`bound_to`), and Bio-Chem / Ordnance Consumable Sinks.
- `CRAFT-6`: Curated `chitin.key`-verified cosmetic chassis selection, atomic Socket Reforging & Corruption
  Purifier (preserving Maker's Mark, CRAFT-8 crystal grade, GEAR-2 ion side effects, and clearing GEAR-3
  keying), and 2-piece/4-piece planetary crafted set synergies.
- `GEAR-2`: Cybernetic Augmentations on the Implant Slot (`implant` Mk I..III chassis bases, SW5e augmentation
  module caps & ordered ion side effects, Treat Injury workbench installation check & 10m retry cooldown).
- `GEAR-1`: Tech Gadget Framework for Non-Force Classes (`gadget` forearm-band chassis verified in K1+K2
  `chitin.key`, SW5e tech point pools & overcharge ladder, 5 Phase 1 gadgets with `GADGET_` labels & primers).
"""
from __future__ import annotations

import base64
from dataclasses import dataclass
import hashlib
import json
import math
import os
from pathlib import Path
import random
import threading
import time

from . import cluster_store as store_mod
from . import conquest as conquest_mod
from . import factions as factions_mod
from . import mmo_economy as econ
from . import sandbox as sandbox_mod
from . import settings_page

AXES: tuple[str, ...] = ('conductivity', 'density', 'resonance', 'stability')
MATERIAL_FAMILIES: dict[str, dict] = {
    'ore': {'name': 'Beskar / Cortosis Ore', 'short': 'Ore', 'sell_cap': 18},
    'crystal': {'name': 'Resonant Saber Crystal', 'short': 'Crystal', 'sell_cap': 22},
    'biopolymer': {'name': 'Refined Biopolymer', 'short': 'Bio', 'sell_cap': 16},
    'techparts': {'name': 'Precision Tech Parts', 'short': 'Tech', 'sell_cap': 20},
}
SALVAGE_CORES: dict[str, dict] = {
    'salvage_core_t1': {'name': 'Frontier Salvage Core (T1)', 'tier': 1, 'min_q': 460},
    'salvage_core_t2': {'name': 'Enclave Salvage Core (T2)', 'tier': 2, 'min_q': 680},
    'salvage_core_t3': {'name': 'Star Forge Salvage Core (T3)', 'tier': 3, 'min_q': 840},
}

EPOCH_DURATION_SEC = 21600  # 6h rotation
NODE_HARVEST_COOLDOWN_SEC = 90.0
MAX_MATERIAL_LOTS = 30
MAX_SUBCOMPONENT_STOCK = 36
MAX_ESSENCE_STOCK = 24
RE_PITY_THRESHOLD = 6

MAX_SPECIALIZATIONS = 2
SPEC_RESPEC_COST = 500
WORK_ORDER_MIN_FEE = 100
WORK_ORDER_MAX_FEE = 50000
WORK_ORDER_CLAIM_TTL_SEC = 900.0
MAX_OPEN_WORK_ORDERS_PER_PLAYER = 3
TERMINAL_WORK_ORDER_RETENTION_SEC = 14 * 86400.0
MAX_TERMINAL_WORK_ORDERS = 250

# Craft flag bitmask shared with reone Item::Flags (`GEAR-3` uses bits 3-4, `GEAR-2` uses bit 5)
CRAFT_FLAG_CORRUPTED = 1 << 0
CRAFT_FLAG_MASTERWORK = 1 << 1
CRAFT_FLAG_ATTENUATED = 1 << 2
CRAFT_FLAG_REQUIRES_ATTUNEMENT = 1 << 3
CRAFT_FLAG_ATTUNED = 1 << 4
CRAFT_FLAG_UNARMOURED_ONLY = 1 << 5
GEAR_ATTUNE_MAX_LEVEL_TABLE = ((4, 2), (8, 3), (12, 4), (16, 5))

CRAFT_SPECIALIZATIONS: dict[str, dict] = {
    'artifice': {
        'name': 'Artifice',
        'short': 'Artifice',
        'desc': 'Lightsabers, Shortsabers, Force Robes & BoP Force Catalysts',
        'frames': ('lightsaber', 'shortsaber', 'robe'),
        'parts': ('emitter_matrix', 'focusing_chamber', 'power_core'),
        'tier2_consumables': False,
    },
    'armormech': {
        'name': 'Armormech',
        'short': 'Armormech',
        'desc': 'Beskar Armor, Force Robes & BoP Armor Catalysts',
        'frames': ('armor', 'robe'),
        'parts': ('underlay_weave', 'overlay_plating', 'utility_harness'),
        'tier2_consumables': False,
    },
    'armstech': {
        'name': 'Armstech',
        'short': 'Armstech',
        'desc': 'Blasters, Pistols, Vibroblades, Wrist Gadgets & BoP Ordnance Catalysts',
        'frames': ('blaster', 'pistol', 'vibroblade', 'gadget'),
        'parts': ('rifled_barrel', 'targeting_scope', 'gas_power_pack'),
        'tier2_consumables': False,
    },
    'biochem': {
        'name': 'Biochem',
        'short': 'Biochem',
        'desc': 'Cybernetic Implants, Master Stims, Adrenals, Medpacs, Shields & Detonators',
        'frames': ('implant',),
        'parts': (),
        'tier2_consumables': True,
    },
}

# Verified K1+K2 retail consumable sinks (max_qty = base_qty + 1; max_qty * npc_unit_cap < craft_cost)
CONSUMABLE_RECIPES: dict[str, dict] = {
    'medpac': {
        'name': 'Field Medpac Batch',
        'tier': 1,
        'biochem_only': False,
        'k1_resref': 'g_i_medeqpmnt01',
        'k2_resref': 'g_i_medeqpmnt01',
        'inputs': {'biopolymer': 1},
        'craft_cost': 30,
        'base_qty': 2,
        'npc_unit_cap': 6,
    },
    'alacrity_stim': {
        'name': 'Battle Alacrity Stim',
        'tier': 1,
        'biochem_only': False,
        'k1_resref': 'g_i_adrnaline002',
        'k2_resref': 'g_i_adrnaline002',
        'inputs': {'biopolymer': 1, 'crystal': 1},
        'craft_cost': 45,
        'base_qty': 2,
        'npc_unit_cap': 10,
    },
    'frag_grenade': {
        'name': 'Fragmentation Grenades',
        'tier': 1,
        'biochem_only': False,
        'k1_resref': 'g_w_fraggren01',
        'k2_resref': 'g_w_fraggren01',
        'inputs': {'ore': 1, 'techparts': 1},
        'craft_cost': 50,
        'base_qty': 2,
        'npc_unit_cap': 11,
    },
    'energy_shield': {
        'name': 'Energy Shield Cell',
        'tier': 1,
        'biochem_only': False,
        'k1_resref': 'g_i_frarmbnds01',
        'k2_resref': 'a_shield_01',
        'inputs': {'techparts': 1, 'crystal': 1},
        'craft_cost': 55,
        'base_qty': 1,
        'npc_unit_cap': 18,
    },
    'life_support_pack': {
        'name': 'Life Support Pack Batch',
        'tier': 2,
        'biochem_only': True,
        'k1_resref': 'g_i_medeqpmnt03',
        'k2_resref': 'g_i_medeqpmnt03',
        'inputs': {'biopolymer': 2, 'crystal': 1},
        'craft_cost': 120,
        'base_qty': 2,
        'npc_unit_cap': 26,
    },
    'hyper_alacrity': {
        'name': 'Hyper-Alacrity Stim Pack',
        'tier': 2,
        'biochem_only': True,
        'k1_resref': 'g_i_adrnaline005',
        'k2_resref': 'g_i_adrnaline005',
        'inputs': {'biopolymer': 2, 'crystal': 1},
        'craft_cost': 140,
        'base_qty': 2,
        'npc_unit_cap': 30,
    },
    'hyper_strength': {
        'name': 'Hyper-Battle Strength Stim',
        'tier': 2,
        'biochem_only': True,
        'k1_resref': 'g_i_adrnaline004',
        'k2_resref': 'g_i_adrnaline004',
        'inputs': {'biopolymer': 2, 'ore': 1},
        'craft_cost': 140,
        'base_qty': 2,
        'npc_unit_cap': 30,
    },
    'hyper_stamina': {
        'name': 'Hyper-Endurance Stamina Stim',
        'tier': 2,
        'biochem_only': True,
        'k1_resref': 'g_i_adrnaline006',
        'k2_resref': 'g_i_adrnaline006',
        'inputs': {'biopolymer': 2, 'techparts': 1},
        'craft_cost': 140,
        'base_qty': 2,
        'npc_unit_cap': 30,
    },
    'verpine_shield': {
        'name': 'Verpine Prototype Shield',
        'tier': 2,
        'biochem_only': True,
        'k1_resref': 'g_i_frarmbnds09',
        'k2_resref': 'a_shield_07',
        'inputs': {'techparts': 2, 'crystal': 1},
        'craft_cost': 160,
        'base_qty': 1,
        'npc_unit_cap': 52,
    },
    'thermal_detonator': {
        'name': 'Thermal Detonator Pack',
        'tier': 2,
        'biochem_only': True,
        'k1_resref': 'g_w_thermldet01',
        'k2_resref': 'g_w_thermldet01',
        'inputs': {'ore': 2, 'techparts': 1, 'crystal': 1},
        'craft_cost': 180,
        'base_qty': 2,
        'npc_unit_cap': 38,
    },
}

CONSUMABLE_CAP_BY_RESREF: dict[str, int] = {}
for _rcp in CONSUMABLE_RECIPES.values():
    for _rk in ('k1_resref', 'k2_resref'):
        _rr = str(_rcp[_rk]).lower()
        _cap = int(_rcp['npc_unit_cap'])
        CONSUMABLE_CAP_BY_RESREF[_rr] = min(CONSUMABLE_CAP_BY_RESREF.get(_rr, _cap), _cap)

# Verified K1+K2 placeables.2da appearances (identical label & MDL in both games)
PLC_RESOURCE_VEIN_BY_FAMILY: dict[str, int] = {
    'ore': 72,          # MetalBox_octagonal (plc_metalbox, 0.97x0.97x0.69m)
    'crystal': 133,     # RakatanHolo (plc_rakathol, 1.00x1.00x0.50m)
    'biopolymer': 77,   # PlasticCrate_cylinder (plc_plstccrt, 0.75x0.75x0.83m)
    'techparts': 39,    # Footlocker (plc_footlker, 0.60x1.20x0.40m)
}
PLC_RESOURCE_VEINS = (72, 133, 77, 39)
PLC_WORKBENCH = 168  # RepairTable1 (plc_reptab1, 2.15x1.00x1.65m — Ebon Hawk Workbench)
PLC_HARVESTER = 165  # KoltoHarvester1 (plc_kolp1, 1.08x1.00x2.22m — upright extractor rig)

# CRAFT-7 Deployable Planetary Extraction Harvester constants & anti-arbitrage caps
HARVESTER_DEED_BASE_COST = 600
HARVESTER_FUEL_BASE_COST = 240
HARVESTER_FUEL_TECH_BASE_COST = 200
HARVESTER_FUEL_CYCLES = 4
HARVESTER_CYCLE_SEC = 180.0
HARVESTER_BASE_YIELD = 1
HARVESTER_HOPPER_CAP = 20
HARVESTER_DRY_REAP_SEC = 300.0
MAX_HARVESTERS_PER_ACCOUNT = 2
MAX_HARVESTERS_PER_SHARD = 12
HARVESTER_MIN_SEPARATION_M = 2.0


def harvester_deed_cost_for(price_multiplier: float = 1.0) -> int:
    """Return upfront Harvester Deed purchase price scaled defensively against multiplier arbitrage."""
    mult = max(1.0, float(price_multiplier or 1.0))
    return max(HARVESTER_DEED_BASE_COST, int(round(HARVESTER_DEED_BASE_COST * mult)))


def harvester_fuel_cost_for(price_multiplier: float = 1.0, *, use_techparts: bool = False) -> int:
    """Return fuel cell upkeep fee (`> 8 * max sell_cap` at all 0.25x..5.0x multipliers)."""
    base = HARVESTER_FUEL_TECH_BASE_COST if use_techparts else HARVESTER_FUEL_BASE_COST
    mult = max(1.0, float(price_multiplier or 1.0))
    return max(base, int(round(base * mult)))

PLANET_SURVEY_PROFILES: dict[str, dict[str, tuple[int, int]]] = {
    'Korriban': {
        'conductivity': (800, 975), 'density': (420, 620),
        'resonance': (780, 950), 'stability': (290, 500),
    },
    'Onderon': {
        'conductivity': (460, 650), 'density': (830, 985),
        'resonance': (280, 480), 'stability': (760, 930),
    },
    'Manaan': {
        'conductivity': (420, 620), 'density': (300, 500),
        'resonance': (820, 975), 'stability': (800, 960),
    },
    'Tatooine': {
        'conductivity': (770, 940), 'density': (760, 915),
        'resonance': (260, 460), 'stability': (480, 680),
    },
    'Kashyyyk': {
        'conductivity': (320, 520), 'density': (760, 920),
        'resonance': (760, 920), 'stability': (520, 720),
    },
    'Nar Shaddaa': {
        'conductivity': (760, 920), 'density': (440, 640),
        'resonance': (480, 680), 'stability': (740, 910),
    },
    'Dantooine': {
        'conductivity': (560, 770), 'density': (560, 770),
        'resonance': (600, 810), 'stability': (620, 820),
    },
    'Taris': {
        'conductivity': (440, 670), 'density': (450, 670),
        'resonance': (420, 640), 'stability': (520, 730),
    },
    'Telos': {
        'conductivity': (520, 720), 'density': (480, 690),
        'resonance': (640, 840), 'stability': (660, 860),
    },
}

FRONTIER_HARVEST_ZONES: dict[str, tuple[str, ...]] = {
    'danm14aa': ('ore', 'crystal', 'biopolymer'),
    'tat_m18aa': ('ore', 'techparts', 'biopolymer'),
    'korr_m36aa': ('crystal', 'ore', 'techparts'),
    'unk_m41aa': ('crystal', 'biopolymer', 'techparts'),
    'tar_m05aa': ('ore', 'techparts', 'biopolymer'),
    'kas_m24aa': ('biopolymer', 'crystal', 'ore'),
    '303nar': ('techparts', 'crystal', 'ore'),
    '401dxn': ('ore', 'biopolymer', 'techparts'),
    '501ond': ('ore', 'techparts', 'crystal'),
    'manm26aa': ('crystal', 'biopolymer'),
    'tar_m02aa': ('ore', 'techparts'),
    'tat_m17aa': ('ore', 'biopolymer'),
    'danm13': ('crystal', 'biopolymer'),
    'korr_m33aa': ('crystal', 'ore'),
    '301nar': ('techparts', 'ore'),
    '201tel': ('techparts', 'biopolymer'),
}

# 3-Part Modular Sub-Component Schematics (CRAFT-4)
SUBCOMPONENT_RECIPES: dict[str, dict] = {
    # Lightsaber parts
    'emitter_matrix': {
        'name': 'Lightsaber Emitter Matrix',
        'family': 'lightsaber',
        'slot_idx': 0,
        'inputs': {'ore': 2, 'crystal': 1},
        'weights': {'conductivity': 0.60, 'density': 0.20, 'resonance': 0.10, 'stability': 0.10},
        'craft_cost': 60,
        'npc_value_cap': 45,
    },
    'focusing_chamber': {
        'name': 'Focusing Lens Chamber',
        'family': 'lightsaber',
        'slot_idx': 1,
        'inputs': {'crystal': 2, 'techparts': 1},
        'weights': {'conductivity': 0.45, 'density': 0.05, 'resonance': 0.40, 'stability': 0.10},
        'craft_cost': 70,
        'npc_value_cap': 52,
    },
    'power_core': {
        'name': 'Diathium Power Core',
        'family': 'lightsaber',
        'slot_idx': 2,
        'inputs': {'techparts': 2, 'ore': 1},
        'weights': {'conductivity': 0.15, 'density': 0.10, 'resonance': 0.25, 'stability': 0.50},
        'craft_cost': 60,
        'npc_value_cap': 45,
    },
    # Armor parts
    'underlay_weave': {
        'name': 'Biopolymer Underlay Weave',
        'family': 'armor',
        'slot_idx': 0,
        'inputs': {'biopolymer': 2, 'crystal': 1},
        'weights': {'conductivity': 0.10, 'density': 0.15, 'resonance': 0.40, 'stability': 0.35},
        'craft_cost': 55,
        'npc_value_cap': 42,
    },
    'overlay_plating': {
        'name': 'Beskar Overlay Plating',
        'family': 'armor',
        'slot_idx': 1,
        'inputs': {'ore': 2, 'biopolymer': 1},
        'weights': {'conductivity': 0.05, 'density': 0.65, 'resonance': 0.05, 'stability': 0.25},
        'craft_cost': 70,
        'npc_value_cap': 52,
    },
    'utility_harness': {
        'name': 'Tactical Utility Harness',
        'family': 'armor',
        'slot_idx': 2,
        'inputs': {'techparts': 2, 'biopolymer': 1},
        'weights': {'conductivity': 0.15, 'density': 0.15, 'resonance': 0.25, 'stability': 0.45},
        'craft_cost': 55,
        'npc_value_cap': 42,
    },
    # Blaster parts
    'rifled_barrel': {
        'name': 'Precision Blaster Barrel',
        'family': 'blaster',
        'slot_idx': 0,
        'inputs': {'ore': 2, 'techparts': 1},
        'weights': {'conductivity': 0.55, 'density': 0.30, 'resonance': 0.05, 'stability': 0.10},
        'craft_cost': 55,
        'npc_value_cap': 42,
    },
    'targeting_scope': {
        'name': 'Pinpoint Targeting Scope',
        'family': 'blaster',
        'slot_idx': 1,
        'inputs': {'techparts': 2, 'crystal': 1},
        'weights': {'conductivity': 0.45, 'density': 0.05, 'resonance': 0.30, 'stability': 0.20},
        'craft_cost': 65,
        'npc_value_cap': 48,
    },
    'gas_power_pack': {
        'name': 'Tibanna Gas Power Pack',
        'family': 'blaster',
        'slot_idx': 2,
        'inputs': {'crystal': 2, 'biopolymer': 1},
        'weights': {'conductivity': 0.35, 'density': 0.10, 'resonance': 0.15, 'stability': 0.40},
        'craft_cost': 55,
        'npc_value_cap': 42,
    },
}

CHASSIS_FRAMES: dict[str, dict] = {
    'lightsaber': {
        'name': 'Custom Lightsaber',
        'k1_resref': 'g_w_lghtsbr01',
        'k2_resref': 'g_w_lghtsbr01',
        'parts': ('emitter_matrix', 'focusing_chamber', 'power_core'),
        'base_cost': 320,
        'model_var': 3,
    },
    'shortsaber': {
        'name': 'Balanced Guard Saber',
        'k1_resref': 'g_w_lghtsbr04',
        'k2_resref': 'g_w_lghtsbr04',
        'parts': ('emitter_matrix', 'focusing_chamber', 'power_core'),
        'base_cost': 340,
        'model_var': 2,
    },
    'vibroblade': {
        'name': 'Master Vibroblade',
        'k1_resref': 'g_w_vbroswrd01',
        'k2_resref': 'w_melee_10',
        'parts': ('emitter_matrix', 'focusing_chamber', 'power_core'),
        'base_cost': 220,
        'model_var': -1,
    },
    'armor': {
        'name': 'Battle Cuirass',
        'k1_resref': 'g_a_class6001',
        'k2_resref': 'a_heavy_06',
        'parts': ('underlay_weave', 'overlay_plating', 'utility_harness'),
        'base_cost': 300,
        'model_var': -1,
    },
    'robe': {
        'name': 'Harmonic Force Robe',
        'k1_resref': 'g_a_jedirobe01',
        'k2_resref': 'a_robe_05',
        'parts': ('underlay_weave', 'overlay_plating', 'utility_harness'),
        'base_cost': 280,
        'model_var': -1,
    },
    'blaster': {
        'name': 'Mandalorian Repeater',
        'k1_resref': 'g_w_blstrrfl001',
        'k2_resref': 'w_blaste_10',
        'parts': ('rifled_barrel', 'targeting_scope', 'gas_power_pack'),
        'base_cost': 260,
        'model_var': -1,
    },
    'pistol': {
        'name': 'Precision Sidearm',
        'k1_resref': 'g_w_blstrpstl001',
        'k2_resref': 'w_blaste_05',
        'parts': ('rifled_barrel', 'targeting_scope', 'gas_power_pack'),
        'base_cost': 240,
        'model_var': -1,
    },
    'implant': {
        'name': 'Cybernetic Implant',
        'k1_resref': 'g_i_implant101',
        'k2_resref': 'e_imp1_01',
        'parts': ('underlay_weave', 'overlay_plating', 'utility_harness'),
        'base_cost': 300,
        'model_var': -1,
    },
    'gadget': {
        'name': 'Tech Wrist Gadget',
        'k1_resref': 'g_i_frarmbnds10',
        'k2_resref': 'a_band_c01',
        'parts': ('rifled_barrel', 'targeting_scope', 'gas_power_pack'),
        'base_cost': 260,
        'model_var': -1,
    },
}

# Verified non-activating forearm-band gadget registry & overcharge constants (`GEAR-1`)
GADGET_ROW_BASE = 320
GADGET_ROW_MAX = 329
GADGET_CATALOG: dict[str, dict] = {
    'jump_jet': {
        'name': 'Jump Jet',
        'label': 'GADGET_JUMP_JET',
        'row': 320,
        'base_level': 1,
        'action_slot': 2,
        'hostile': False,
        'concentration': False,
        'cooldown_sec': 8,
        'phase': 1,
        'tech_primer': '',
    },
    'wire_tow': {
        'name': 'Wire Tow',
        'label': 'GADGET_WIRE_TOW',
        'row': 321,
        'base_level': 2,
        'action_slot': 0,
        'hostile': True,
        'concentration': True,
        'cooldown_sec': 10,
        'phase': 1,
        'tech_primer': 'stagger',
    },
    'overload': {
        'name': 'Overload',
        'label': 'GADGET_OVERLOAD',
        'row': 322,
        'base_level': 1,
        'action_slot': 0,
        'hostile': True,
        'concentration': False,
        'cooldown_sec': 8,
        'phase': 1,
        'tech_primer': 'stagger',
    },
    'kolto_dispenser': {
        'name': 'Kolto Dispenser',
        'label': 'GADGET_KOLTO_DISPENSER',
        'row': 323,
        'base_level': 2,
        'action_slot': 1,
        'hostile': False,
        'concentration': True,
        'cooldown_sec': 12,
        'phase': 1,
        'tech_primer': '',
    },
    'target_lock': {
        'name': 'Target Lock',
        'label': 'GADGET_TARGET_LOCK',
        'row': 324,
        'base_level': 1,
        'action_slot': 0,
        'hostile': True,
        'concentration': True,
        'cooldown_sec': 6,
        'phase': 1,
        'tech_primer': '',
    },
    'carbonite': {
        'name': 'Carbonite Projector',
        'label': 'GADGET_CARBONITE',
        'row': 325,
        'base_level': 6,
        'action_slot': 0,
        'hostile': True,
        'concentration': True,
        'cooldown_sec': 12,
        'phase': 2,
        'tech_primer': 'freeze',
    },
    'squad_shield': {
        'name': 'Squad Shield Emitter',
        'label': 'GADGET_SQUAD_SHIELD',
        'row': 326,
        'base_level': 7,
        'action_slot': 2,
        'hostile': False,
        'concentration': True,
        'cooldown_sec': 12,
        'phase': 2,
        'tech_primer': '',
    },
}

# Verified retail implant bases per Implant Level 1-3 (`GEAR-2`)
IMPLANT_TIER_BASES: dict[int, dict] = {
    1: {'label': 'Cybernetic Package (Implant Lv 1)', 'cosmetic_id': 'mk1', 'k1_resref': 'g_i_implant101', 'k2_resref': 'e_imp1_01', 'max_modules': 2},
    2: {'label': 'Retinal Bio-Frame (Implant Lv 2)', 'cosmetic_id': 'mk2', 'k1_resref': 'g_i_implant201', 'k2_resref': 'e_imp2_01', 'max_modules': 3},
    3: {'label': 'Cordio-Neuro Chassis (Implant Lv 3)', 'cosmetic_id': 'mk3', 'k1_resref': 'g_i_implant301', 'k2_resref': 'e_imp3_01', 'max_modules': 4},
}

KOTOR_ABILITIES: tuple[str, ...] = ('str', 'dex', 'con', 'int', 'wis', 'cha')
KOTOR_SKILLS: tuple[str, ...] = (
    'computer_use', 'demolitions', 'stealth', 'awareness',
    'persuade', 'repair', 'security', 'treat_injury',
)
IMPLANT_ABILITY_SAVE_MAP: dict[str, str] = {
    'str': 'fortitude',
    'con': 'fortitude',
    'dex': 'reflex',
    'int': 'will',
    'wis': 'will',
    'cha': 'will',
}
IMPLANT_INSTALL_RETRY_COOLDOWN_SEC = 600.0

AUGMENT_MODULES: dict[str, dict] = {
    'ability_enhancement_basic': {
        'name': 'Ability Enhancement (Basic)',
        'prop_count': 2,
        'k2_only': False,
        'unarmoured_only': False,
    },
    'ability_package': {
        'name': 'Ability Package',
        'prop_count': 2,
        'k2_only': False,
        'unarmoured_only': False,
    },
    'skills_package': {
        'name': 'Skills Enhancement Package',
        'prop_count': 2,
        'k2_only': False,
        'unarmoured_only': False,
    },
    'subdermal_armor_mk1': {
        'name': 'Integrated Subdermal Armor Mk I',
        'prop_count': 1,
        'ac_bonus': 3,
        'k2_only': False,
        'unarmoured_only': True,
    },
    'subdermal_armor_mk2': {
        'name': 'Integrated Subdermal Armor Mk II',
        'prop_count': 1,
        'ac_bonus': 4,
        'k2_only': False,
        'unarmoured_only': True,
    },
    'reflex_enhancer': {
        'name': 'Reflex Enhancer (Evasion)',
        'prop_count': 1,
        'k2_only': True,
        'unarmoured_only': False,
    },
    'skill_chip': {
        'name': 'Focused Neural Skill Chip',
        'prop_count': 1,
        'k2_only': False,
        'unarmoured_only': False,
    },
    'combat_sensor': {
        'name': 'Targeting Optic Sensor',
        'prop_count': 1,
        'k2_only': False,
        'unarmoured_only': False,
    },
    'adrenal_filter': {
        'name': 'Adrenal Stabilizer Filter',
        'prop_count': 1,
        'k2_only': False,
        'unarmoured_only': False,
    },
}

# Curated retail chitin.key-verified cosmetic chassis options with zero stat variance (`CRAFT-6`)
COSMETIC_VARIANTS: dict[str, dict[str, dict]] = {
    'lightsaber': {
        'green': {'label': 'Consular Green Blade', 'k1_resref': 'g_w_lghtsbr03', 'k2_resref': 'g_w_lghtsbr03', 'model_var': 3},
        'blue': {'label': 'Guardian Blue Blade', 'k1_resref': 'g_w_lghtsbr01', 'k2_resref': 'g_w_lghtsbr01', 'model_var': 1},
        'red': {'label': 'Crimson Sith Blade', 'k1_resref': 'g_w_lghtsbr02', 'k2_resref': 'g_w_lghtsbr02', 'model_var': 2},
        'yellow': {'label': 'Sentinel Gold Blade', 'k1_resref': 'g_w_lghtsbr04', 'k2_resref': 'g_w_lghtsbr04', 'model_var': 4},
        'violet': {'label': 'Master Violet Blade', 'k1_resref': 'g_w_lghtsbr05', 'k2_resref': 'g_w_lghtsbr05', 'model_var': 5},
    },
    'shortsaber': {
        'red': {'label': 'Crimson Guard Blade', 'k1_resref': 'g_w_lghtsbr04', 'k2_resref': 'g_w_lghtsbr04', 'model_var': 2},
        'blue': {'label': 'Guardian Blue Blade', 'k1_resref': 'g_w_lghtsbr01', 'k2_resref': 'g_w_lghtsbr01', 'model_var': 1},
        'green': {'label': 'Consular Green Blade', 'k1_resref': 'g_w_lghtsbr03', 'k2_resref': 'g_w_lghtsbr03', 'model_var': 3},
        'yellow': {'label': 'Sentinel Gold Blade', 'k1_resref': 'g_w_lghtsbr04', 'k2_resref': 'g_w_lghtsbr04', 'model_var': 4},
        'violet': {'label': 'Master Violet Blade', 'k1_resref': 'g_w_lghtsbr05', 'k2_resref': 'g_w_lghtsbr05', 'model_var': 5},
    },
    'vibroblade': {
        'classic': {'label': 'Republic Vibroblade', 'k1_resref': 'g_w_vbroswrd01', 'k2_resref': 'w_melee_10', 'model_var': 1},
        'echani': {'label': 'Echani Foil Style', 'k1_resref': 'g_w_vbroswrd01', 'k2_resref': 'w_melee_10', 'model_var': 2},
        'mandalorian': {'label': 'Mandalorian Cleaver', 'k1_resref': 'g_w_vbroswrd01', 'k2_resref': 'w_melee_10', 'model_var': 3},
    },
    'blaster': {
        'republic': {'label': 'Republic Rifle Frame', 'k1_resref': 'g_w_blstrrfl001', 'k2_resref': 'w_blaste_10', 'model_var': 1},
        'czerka': {'label': 'Czerka Carbine Frame', 'k1_resref': 'g_w_blstrrfl001', 'k2_resref': 'w_blaste_10', 'model_var': 2},
        'mandalorian': {'label': 'Mandalorian Repeater', 'k1_resref': 'g_w_blstrrfl001', 'k2_resref': 'w_blaste_10', 'model_var': 3},
    },
    'pistol': {
        'standard': {'label': 'Republic Sidearm', 'k1_resref': 'g_w_blstrpstl001', 'k2_resref': 'w_blaste_05', 'model_var': 1},
        'officer': {'label': 'Officer Carbine Pistol', 'k1_resref': 'g_w_blstrpstl001', 'k2_resref': 'w_blaste_05', 'model_var': 2},
        'duelist': {'label': 'Duelist Heavy Barrel', 'k1_resref': 'g_w_blstrpstl001', 'k2_resref': 'w_blaste_05', 'model_var': 3},
        'smuggler': {'label': 'Smuggler Holdout Style', 'k1_resref': 'g_w_blstrpstl001', 'k2_resref': 'w_blaste_05', 'model_var': 4},
    },
    'robe': {
        'padawan_brown': {'label': 'Padawan Brown Robe', 'k1_resref': 'g_a_jedirobe01', 'k2_resref': 'a_robe_02', 'model_var': -1, 'texture_var': 1},
        'guardian_blue': {'label': 'Guardian Blue Robe', 'k1_resref': 'g_a_jedirobe02', 'k2_resref': 'a_robe_02', 'model_var': -1, 'texture_var': 2},
        'dark_jedi': {'label': 'Shadow Dark Robe', 'k1_resref': 'g_a_jedirobe03', 'k2_resref': 'a_robe_03', 'model_var': -1, 'texture_var': 3},
        'crimson_order': {'label': 'Crimson Council Robe', 'k1_resref': 'g_a_jedirobe04', 'k2_resref': 'a_robe_03', 'model_var': -1, 'texture_var': 4},
    },
    'armor': {
        'standard_plate': {'label': 'Standard Battle Cuirass', 'k1_resref': 'g_a_class6001', 'k2_resref': 'a_heavy_06', 'model_var': -1, 'texture_var': 1},
        'republic_cobalt': {'label': 'Republic Cobalt Trim', 'k1_resref': 'g_a_class6001', 'k2_resref': 'a_heavy_06', 'model_var': -1, 'texture_var': 2},
        'sith_obsidian': {'label': 'Obsidian Alloy Trim', 'k1_resref': 'g_a_class6001', 'k2_resref': 'a_heavy_06', 'model_var': -1, 'texture_var': 3},
        'mandalorian_beskar': {'label': 'Beskar Warplate Trim', 'k1_resref': 'g_a_class6001', 'k2_resref': 'a_heavy_06', 'model_var': -1, 'texture_var': 4},
    },
    'implant': {
        'mk1': {'label': 'Implant Lv 1 Base', 'k1_resref': 'g_i_implant101', 'k2_resref': 'e_imp1_01', 'model_var': -1},
        'mk2': {'label': 'Implant Lv 2 Base', 'k1_resref': 'g_i_implant201', 'k2_resref': 'e_imp2_01', 'model_var': -1},
        'mk3': {'label': 'Implant Lv 3 Base', 'k1_resref': 'g_i_implant301', 'k2_resref': 'e_imp3_01', 'model_var': -1},
    },
    'gadget': {
        'republic_gauntlet': {'label': 'Republic Vambrace', 'k1_resref': 'g_i_frarmbnds10', 'k2_resref': 'a_band_c01', 'model_var': 1},
        'czerka_emitter': {'label': 'Czerka Wrist Unit', 'k1_resref': 'g_i_frarmbnds10', 'k2_resref': 'a_band_c01', 'model_var': 2},
        'mandalorian_vambrace': {'label': 'Mandalorian Gauntlet', 'k1_resref': 'g_i_frarmbnds10', 'k2_resref': 'a_band_c01', 'model_var': 3},
    },
}

REFORGE_BASE_COST = 250
PURIFY_BASE_COST = 350

# Capped 2-piece / 4-piece Planetary Crafted Set Synergies (`CRAFT-6`)
PLANETARY_SET_BONUSES: dict[str, dict] = {
    'Korriban': {
        'set_name': 'Sith Warplate Mastery',
        '2pc': {'kind': 'save_bonus', 'subtype': 'all', 'value': 1},
        '4pc': {'kind': 'ac_bonus', 'value': 2},
    },
    'Onderon': {
        'set_name': 'Dxun Beskar Vanguard',
        '2pc': {'kind': 'save_bonus', 'subtype': 'all', 'value': 1},
        '4pc': {'kind': 'ac_bonus', 'value': 2},
    },
    'Manaan': {
        'set_name': 'Kolto Resonance Suit',
        '2pc': {'kind': 'save_bonus', 'subtype': 'all', 'value': 1},
        '4pc': {'kind': 'regen_hp', 'value': 1},
    },
    'Tatooine': {
        'set_name': 'Dune Stalker Rig',
        '2pc': {'kind': 'save_bonus', 'subtype': 'all', 'value': 1},
        '4pc': {'kind': 'ac_bonus', 'value': 2},
    },
    'Kashyyyk': {
        'set_name': 'Wroshyr Vitalist Harness',
        '2pc': {'kind': 'save_bonus', 'subtype': 'all', 'value': 1},
        '4pc': {'kind': 'regen_hp', 'value': 1},
    },
    'Nar Shaddaa': {
        'set_name': 'Shadow Syndicate Kit',
        '2pc': {'kind': 'save_bonus', 'subtype': 'all', 'value': 1},
        '4pc': {'kind': 'ac_bonus', 'value': 2},
    },
    'Dantooine': {
        'set_name': 'Enclave Guardian Vestments',
        '2pc': {'kind': 'save_bonus', 'subtype': 'all', 'value': 1},
        '4pc': {'kind': 'regen_hp', 'value': 1},
    },
    'Taris': {
        'set_name': 'Undercity Survivor Gear',
        '2pc': {'kind': 'save_bonus', 'subtype': 'all', 'value': 1},
        '4pc': {'kind': 'ac_bonus', 'value': 2},
    },
    'Telos': {
        'set_name': 'Restoration Bastion Kit',
        '2pc': {'kind': 'save_bonus', 'subtype': 'all', 'value': 1},
        '4pc': {'kind': 'regen_hp', 'value': 1},
    },
}

AUGMENT_ESSENCES: dict[str, dict] = {
    'keen_edge': {
        'name': 'Keen Edge Essence',
        'families': ('lightsaber', 'shortsaber', 'vibroblade', 'blaster', 'pistol'),
        'prop': {'kind': 'keen'},
        'npc_value_cap': 85,
    },
    'ion_capacitor': {
        'name': 'Ion Capacitor Essence',
        'families': ('lightsaber', 'shortsaber', 'vibroblade', 'blaster', 'pistol'),
        'prop': {'kind': 'damage_bonus', 'subtype': 'ion', 'value': '1d4'},
        'npc_value_cap': 80,
    },
    'slow_resonator': {
        'name': 'Chrono-Slow Essence',
        'families': ('lightsaber', 'shortsaber', 'vibroblade', 'blaster', 'pistol'),
        'prop': {'kind': 'on_hit', 'subtype': 'slow', 'value': 16},
        'npc_value_cap': 90,
    },
    'deflection_field': {
        'name': 'Deflection Matrix Essence',
        'families': ('lightsaber', 'shortsaber', 'armor', 'robe'),
        'prop': {'kind': 'blaster_deflect', 'value': 3},
        'npc_value_cap': 80,
    },
    'beskar_weave': {
        'name': 'Beskar Guard Essence',
        'families': ('armor', 'robe'),
        'prop': {'kind': 'damage_reduction', 'subtype': '1', 'value': 5},
        'npc_value_cap': 90,
    },
    'force_conduit': {
        'name': 'Force Conduit Essence',
        'families': ('robe', 'lightsaber', 'shortsaber'),
        'prop': {'kind': 'force_resistance', 'value': 18},
        'npc_value_cap': 85,
    },
    'mind_ward': {
        'name': 'Mind Ward Essence',
        'families': ('armor', 'robe'),
        'prop': {'kind': 'immunity', 'subtype': 'mind_affecting'},
        'npc_value_cap': 95,
    },
    'precision_optics': {
        'name': 'Precision Repair Essence',
        'families': ('armor', 'robe', 'blaster', 'pistol', 'lightsaber', 'shortsaber', 'vibroblade', 'gadget'),
        'prop': {'kind': 'skill_bonus', 'subtype': 'repair', 'value': 4},
        'npc_value_cap': 75,
    },
    'biting_crystal': {
        'name': 'Biting Crystal Essence',
        'families': ('lightsaber', 'shortsaber'),
        'element': 'acid',
        'prop': {'kind': 'on_hit', 'subtype': 'attack_disadvantage', 'value': 15, 'chance': 50},
        'grade_dc': True,
        'crystal_label': 'Biting',
        'requires_engine_riders': True,
        'npc_value_cap': 95,
    },
    'bright_crystal': {
        'name': 'Bright Crystal Essence',
        'families': ('lightsaber', 'shortsaber'),
        'element': 'fire',
        'prop': {'kind': 'on_hit', 'subtype': 'burn', 'value': 15, 'chance': 50},
        'grade_dc': True,
        'crystal_label': 'Bright',
        'requires_engine_riders': True,
        'npc_value_cap': 95,
    },
    'corruption_crystal': {
        'name': 'Corruption Crystal Essence',
        'families': ('lightsaber', 'shortsaber'),
        'element': 'darkside',
        'prop': {'kind': 'on_hit', 'subtype': 'heal_block', 'value': 15, 'chance': 50},
        'grade_dc': True,
        'crystal_label': 'Corruption',
        'requires_engine_riders': True,
        'npc_value_cap': 95,
    },
    'shocking_essence': {
        'name': 'Shocking Composite Essence',
        'families': ('lightsaber', 'shortsaber', 'vibroblade', 'blaster', 'pistol'),
        'props': [
            {'kind': 'damage_bonus', 'subtype': 'electrical', 'value': '1d4'},
            {'kind': 'on_hit', 'subtype': 'shocked', 'value': 15, 'chance': 50},
        ],
        'grade_dc': True,
        'crystal_label': 'Shocking',
        'requires_engine_riders': True,
        'npc_value_cap': 95,
    },
}

IMPRINTABLE_FEATS: dict[str, dict] = {
    'toughness': {'name': 'Toughness', 'families': ('armor', 'robe', 'lightsaber', 'shortsaber', 'vibroblade')},
    'double_weapon_fighting': {'name': 'Two-Weapon Fighting', 'families': ('lightsaber', 'shortsaber', 'vibroblade', 'pistol')},
    'dueling': {'name': 'Dueling', 'families': ('lightsaber', 'shortsaber', 'vibroblade', 'pistol')},
    'finesse_lightsabers': {'name': 'Finesse: Lightsabers', 'families': ('lightsaber', 'shortsaber')},
    'armor_prof_heavy': {'name': 'Armor Prof: Heavy', 'families': ('armor',)},
    'weapon_focus_lightsaber': {'name': 'Focus: Lightsaber', 'families': ('lightsaber', 'shortsaber')},
    'weapon_focus_blaster': {'name': 'Focus: Blaster Pistol', 'families': ('pistol',)},
    'weapon_focus_rifle': {'name': 'Focus: Blaster Rifle', 'families': ('blaster',)},
    'iron_will': {'name': 'Iron Will', 'families': ('armor', 'robe')},
    'gear_head': {'name': 'Gear Head', 'families': ('armor', 'robe', 'blaster', 'pistol')},
}

RAID_CATALYSTS: dict[str, dict] = {
    'star_forge_alloy': {'name': 'Star Forge Alloy', 'quality_bonus': 75, 'families': ('lightsaber', 'shortsaber', 'armor', 'implant')},
    'nihilus_void_essence': {'name': 'Nihilus Void Essence', 'quality_bonus': 85, 'families': ('lightsaber', 'shortsaber', 'robe')},
    'malachor_conduit': {'name': 'Malachor Conduit', 'quality_bonus': 80, 'families': ('blaster', 'pistol', 'armor', 'robe', 'implant', 'gadget')},
    # EVENT-2: one of these per kill of the Elder Krayt Matriarch (level 45+), weighted 40/30/30.
    'krayt_dragon_pearl': {'name': 'Krayt Dragon Pearl', 'quality_bonus': 90, 'families': ('lightsaber', 'shortsaber')},
    'elder_krayt_scale': {'name': 'Elder Krayt Scale', 'quality_bonus': 85, 'families': ('armor', 'robe')},
    'krayt_venom_sac': {'name': 'Krayt Venom Sac', 'quality_bonus': 85, 'families': ('vibroblade', 'blaster', 'pistol')},
}

VARIANT_SCHEMATICS: dict[str, dict] = {
    'sun_crusher_saber': {'family': 'lightsaber', 'name': 'Sun-Crusher Emitter Variant', 'bonus_q': 35},
    'mandalorian_beskargam': {'family': 'armor', 'name': 'Mandalorian Beskargam Plate', 'bonus_q': 35},
    'czerka_ion_carbine': {'family': 'blaster', 'name': 'Czerka Ion-Arc Carbine', 'bonus_q': 35},
    'arc_caster_robe': {'family': 'robe', 'name': 'Elder Arc-Conduit Robe', 'bonus_q': 35},
    # EVENT-2: the krayt hunt's own pool. 'pool' keeps them out of crafting discovery and other bosses' drops.
    'krayt_pearl_emitter': {'family': 'lightsaber', 'name': 'Krayt-Pearl Saber Emitter', 'bonus_q': 40, 'pool': 'krayt'},
    'elder_krayt_plate': {'family': 'armor', 'name': 'Elder Krayt Scale Plate', 'bonus_q': 40, 'pool': 'krayt'},
    'krayt_bone_vibroblade': {'family': 'vibroblade', 'name': 'Krayt Bone Vibroblade', 'bonus_q': 40, 'pool': 'krayt'},
    'dune_hunter_robe': {'family': 'robe', 'name': "Dune Hunter's Robe", 'bonus_q': 40, 'pool': 'krayt'},
}

ALLOWLISTED_PROP_LIMITS = {
    'attack_bonus': (1, 5),
    'enhancement': (1, 5),
    'ac_bonus': (1, 4),
    'ability_bonus': (1, 4),
    'skill_bonus': (1, 6),
    'save_bonus': (1, 4),
    'blaster_deflect': (1, 4),
    'force_resistance': (12, 24),
    'regen_hp': (1, 3),
    'regen_fp': (1, 3),
    'decreased_ac': (1, 4),
    'decreased_save': (1, 4),
    'decreased_ability': (1, 4),
    'decreased_skill': (1, 6),
}
ALLOWLISTED_HARD_CC_RIDERS: frozenset[str] = frozenset({'stun', 'paralyze', 'confusion', 'fear'})
ALLOWLISTED_SOFT_RIDERS: frozenset[str] = frozenset({
    'slow', 'ability_drain', 'poison',
    'attack_disadvantage', 'burn', 'heal_block', 'shocked',
})

TURN_CONDITIONS = ('STABLE', 'HARMONIC', 'SURGING', 'VOLATILE')
CONDITION_MODIFIERS = {
    'STABLE': {'prog': 1.00, 'qual': 1.00, 'stab': 1.00},
    'HARMONIC': {'prog': 1.05, 'qual': 1.40, 'stab': 0.75},
    'SURGING': {'prog': 1.35, 'qual': 1.30, 'stab': 1.25},
    'VOLATILE': {'prog': 1.15, 'qual': 1.55, 'stab': 1.55},
}


def current_epoch_index(now_ts: float | None = None, duration_sec: int = EPOCH_DURATION_SEC) -> int:
    ts = float(time.time() if now_ts is None else now_ts)
    return max(0, int(ts // max(60, int(duration_sec))))


def _det_rng(*parts) -> random.Random:
    joined = '|'.join(str(p) for p in parts)
    digest = hashlib.sha256(joined.encode('utf-8')).hexdigest()
    return random.Random(int(digest[:16], 16))


def roll_planet_survey(server_seed: int, planet: str, epoch_index: int) -> dict[str, int]:
    """Deterministically roll 4 competing quality attributes (1..1000) for a planet + epoch."""
    prof = PLANET_SURVEY_PROFILES.get(planet, PLANET_SURVEY_PROFILES['Dantooine'])
    rng = _det_rng('craft_survey', int(server_seed), str(planet), int(epoch_index))
    stats = {}
    for axis in AXES:
        lo, hi = prof[axis]
        stats[axis] = max(1, min(1000, int(rng.randint(lo, hi))))
    return stats


def galaxy_survey_snapshot(server_seed: int, now_ts: float | None = None) -> dict[str, dict]:
    epoch = current_epoch_index(now_ts)
    out = {}
    for planet in PLANET_SURVEY_PROFILES:
        stats = roll_planet_survey(server_seed, planet, epoch)
        avg = int(round(sum(stats.values()) / 4.0))
        top_axis = max(AXES, key=lambda a: stats[a])
        out[planet] = {
            'planet': planet,
            'epoch': epoch,
            'stats': stats,
            'avg': avg,
            'peak_axis': top_axis,
        }
    return out


def weighted_quality(stats: dict[str, int], weights: dict[str, float]) -> int:
    total_w = sum(float(weights.get(a, 0.0)) for a in AXES) or 1.0
    score = sum(float(stats.get(a, 500)) * float(weights.get(a, 0.0)) for a in AXES) / total_w
    return max(1, min(1000, int(round(score))))


def _quantized_bucket(stats: dict[str, int]) -> str:
    avg = int(round(sum(int(stats.get(a, 500)) for a in AXES) / 4.0))
    return f'q{max(1, min(9, avg // 100))}'


def repair_cost_for(price_multiplier: float = 1.0, *, use_materials: bool = False) -> int:
    mult = econ._clamp_price_multiplier(price_multiplier)
    base = 75 if use_materials else 160
    return max(15, int(round(base * mult)))


def re_scrap_credit_cap(item_resref: str, *, game_id: str = 'k1', price_multiplier: float = 1.0) -> int:
    """Strictly cap Reverse Engineering credit scrap below live vendor sell price across all multipliers."""
    mult = econ._clamp_price_multiplier(price_multiplier)
    live_buy = econ.live_buy_price(item_resref, game_id=game_id, price_multiplier=mult)
    live_sell = econ.sell_value_for(item_resref, game_id=game_id, price_multiplier=mult)
    if live_buy > 0:
        return max(5, min(int(live_sell * 0.55), int(live_buy * 0.25)))
    return max(5, min(25, int(round(live_sell * 0.50))))


def build_turn_condition(seed: int, turn: int) -> str:
    rng = _det_rng('craft_turn', int(seed), int(turn))
    roll = rng.random()
    if turn <= 1:
        return 'STABLE'
    if roll < 0.30:
        return 'STABLE'
    if roll < 0.58:
        return 'HARMONIC'
    if roll < 0.82:
        return 'SURGING'
    return 'VOLATILE'


def derive_quality_tier(quality: int, stability: int) -> str:
    if stability <= -35:
        return 'Degraded'
    if stability < 0 and quality >= 700:
        return 'Corrupted'
    if quality >= 850:
        return 'Masterwork'
    if quality >= 720:
        return 'Superior'
    if quality >= 550:
        return 'Fine'
    return 'Standard'


def gear_attune_enabled(daemon) -> bool:
    """Return True when the optional `gear_attunement_enabled` server rule is enabled."""
    return bool(getattr(getattr(daemon, 'config', None), 'gear_attunement_enabled', False))


def gear_attune_slots(level: int) -> int:
    """SW5e-aligned Keyed Gear slot count mirroring COMBAT-2 proficiency (+2..+6)."""
    lvl = max(1, int(level or 1))
    for cutoff, slots in GEAR_ATTUNE_MAX_LEVEL_TABLE:
        if lvl <= cutoff:
            return slots
    return 6


def gear_attune_cost(
    *,
    tier: str = 'Standard',
    quality: int = 0,
    catalyst_id: str | None = None,
    is_raid_unique: bool = False,
) -> int:
    """Slot cost: Standard/Fine/Superior = 1; Masterwork/Top/Catalyst/RAID-2 = 2."""
    if is_raid_unique or bool(catalyst_id) or int(quality or 0) >= 910:
        return 2
    t = str(tier or '').strip()
    if t == 'Masterwork' or (t == 'Corrupted' and int(quality or 0) >= 850):
        return 2
    return 1


def item_requires_gear_attune(
    *,
    gear_attunement_enabled: bool = False,
    tier: str = 'Standard',
    quality: int = 0,
    props=(),
    frame_key: str = '',
    catalyst_id: str | None = None,
    crystal_grade: str = '',
    implant_modules: int = 0,
    is_raid_unique: bool = False,
    is_forged: bool = True,
) -> bool:
    """Return True iff `gear_attunement_enabled` is on and the item qualifies for keying."""
    if not gear_attunement_enabled:
        return False
    if not is_forged and not is_raid_unique:
        return False
    if is_raid_unique or bool(catalyst_id):
        return True
    t = str(tier or '').strip()
    q = int(quality or 0)
    if t == 'Masterwork' or q >= 850:
        return True
    if any(isinstance(p, dict) and p.get('kind') == 'bonus_feat' for p in (props or ())):
        return True
    if str(crystal_grade or '').strip().lower() in ('journeyman', 'adept', 'master', 'ancient'):
        return True
    if int(implant_modules or 0) >= 3:
        return True
    if str(frame_key or '').strip().lower() in ('lightsaber', 'shortsaber') and q >= 720 and t not in ('Degraded', 'Corrupted'):
        return True
    return False


def is_item_effectively_attenuated(item_meta: dict, *, gear_attunement_enabled: bool = False) -> bool:
    """True when durability < 20 OR (rule enabled and item requires keying without being keyed)."""
    if not isinstance(item_meta, dict):
        return False
    dur = int(item_meta.get('durability') if item_meta.get('durability') is not None else 100)
    if dur < 20:
        return True
    if not gear_attunement_enabled:
        return False
    flags = int(item_meta.get('flags') or 0)
    req = bool(item_meta.get('requires_attunement') or (flags & CRAFT_FLAG_REQUIRES_ATTUNEMENT))
    if not req:
        return False
    keyed = bool(item_meta.get('attuned') or (flags & CRAFT_FLAG_ATTUNED))
    return not keyed


def gear_attune_companion_check(
    level: int,
    items: list[dict],
    *,
    gear_attunement_enabled: bool = True,
) -> dict:
    """Evaluate Keyed Gear slot budget for Player2 companion equipment (`kotor_player2/` only)."""
    cap = gear_attune_slots(level)
    if not gear_attunement_enabled:
        return {'cap': cap, 'used': 0, 'within_cap': True, 'overflow_ids': []}
    keyed = [
        it for it in (items or ())
        if isinstance(it, dict)
        and (it.get('requires_attunement') or (int(it.get('flags') or 0) & CRAFT_FLAG_REQUIRES_ATTUNEMENT))
        and (it.get('attuned') or (int(it.get('flags') or 0) & CRAFT_FLAG_ATTUNED))
    ]
    used = sum(
        gear_attune_cost(
            tier=str(it.get('tier') or 'Standard'),
            quality=int(it.get('quality') or 0),
            catalyst_id=it.get('catalyst_id'),
            is_raid_unique=bool(it.get('is_raid_unique')),
        )
        for it in keyed
    )
    overflow_ids: list[str] = []
    if used > cap:
        running = used
        for it in sorted(keyed, key=lambda r: float(r.get('attuned_at') or 0.0), reverse=True):
            if running <= cap:
                break
            cost = gear_attune_cost(
                tier=str(it.get('tier') or 'Standard'),
                quality=int(it.get('quality') or 0),
                catalyst_id=it.get('catalyst_id'),
                is_raid_unique=bool(it.get('is_raid_unique')),
            )
            running -= cost
            overflow_ids.append(str(it.get('craft_id') or it.get('resref') or ''))
    return {'cap': cap, 'used': used, 'within_cap': used <= cap, 'overflow_ids': overflow_ids}


def validate_on_hit_rider(prop: dict) -> tuple[bool, str]:
    """Validate an `on_hit` rider against CRAFT-0/CRAFT-8 DC and proc-chance caps."""
    if not isinstance(prop, dict) or str(prop.get('kind') or '').strip().lower() != 'on_hit':
        return False, 'property kind is not on_hit'
    sub = str(prop.get('subtype') or '').strip().lower()
    raw_dc = int(prop.get('value') if prop.get('value') is not None else 14)
    raw_chance = int(prop.get('chance') if prop.get('chance') is not None else 25)
    if sub in ALLOWLISTED_HARD_CC_RIDERS:
        if raw_dc < 10 or raw_dc > 14:
            return False, f"on_hit hard-CC DC {raw_dc} must be 10..14"
        if raw_chance < 1 or raw_chance > 25:
            return False, f"on_hit hard-CC chance {raw_chance} must be 1..25"
        return True, ''
    if sub in ALLOWLISTED_SOFT_RIDERS:
        if raw_dc < 10 or raw_dc > 18:
            return False, f"on_hit soft rider DC {raw_dc} must be 10..18"
        if raw_chance < 1 or raw_chance > 50:
            return False, f"on_hit soft rider chance {raw_chance} must be 1..50"
        return True, ''
    return False, f"unknown on_hit subtype '{sub}' refused"


def derive_crystal_grade(quality: int, tier: str, catalyst_id: str | None = None) -> tuple[str, int]:
    """Map CRAFT-2 quality tier + RAID-2 catalyst onto SW5e crystal grade & DC (`Novice 13`..`Ancient 18`)."""
    t = str(tier or '').strip()
    if t in ('Degraded', 'Corrupted'):
        return '', 0
    q = int(quality or 0)
    has_cat = bool(str(catalyst_id or '').strip())
    if has_cat and (q >= 910 or q >= 830):
        return 'Ancient', 18
    if q >= 910:
        return 'Master', 17
    if t == 'Masterwork' or q >= 850:
        return 'Adept', 16
    if t == 'Superior' or q >= 720:
        return 'Journeyman', 15
    if t == 'Fine' or q >= 550:
        return 'Apprentice', 14
    return 'Novice', 13


def list_cosmetic_variants(frame_key: str) -> list[dict]:
    """Return curated `CRAFT-6` cosmetic variants available for `frame_key`."""
    fkey = str(frame_key or '').strip().lower()
    variants = COSMETIC_VARIANTS.get(fkey) or {}
    return [{'cosmetic_id': cid, **dict(meta)} for cid, meta in variants.items()]


def resolve_cosmetic_variant(
    frame_key: str,
    cosmetic_id: str | None = None,
    *,
    game_id: str = 'k1',
) -> tuple[bool, str, dict | None]:
    """Resolve verified cosmetic resref + model_var (zero stat variance; empty `cosmetic_id` uses default)."""
    fkey = str(frame_key or '').strip().lower()
    frame = CHASSIS_FRAMES.get(fkey)
    if frame is None:
        return False, f"Unknown chassis frame '{frame_key}'.", None
    gid = 'k2' if str(game_id or 'k1').strip().lower() == 'k2' else 'k1'
    rkey = 'k2_resref' if gid == 'k2' else 'k1_resref'
    ckey = str(cosmetic_id or '').strip().lower()
    if not ckey:
        return True, '', {
            'cosmetic_id': '',
            'label': 'Default Style',
            'resref': str(frame[rkey]).lower(),
            'model_var': int(frame.get('model_var', -1)),
            'texture_var': int(frame.get('texture_var', -1)),
        }
    entry = (COSMETIC_VARIANTS.get(fkey) or {}).get(ckey)
    if entry is None:
        return False, f"Unknown cosmetic variant '{cosmetic_id}' for '{fkey}'.", None
    return True, '', {
        'cosmetic_id': ckey,
        'label': str(entry['label']),
        'resref': str(entry[rkey]).lower(),
        'model_var': int(entry.get('model_var', -1)),
        'texture_var': int(entry.get('texture_var', -1)),
    }


def validate_cosmetic_pair(
    frame_key: str,
    resref: str,
    model_var: int,
    *,
    game_id: str = 'k1',
) -> tuple[bool, str]:
    """Verify `(resref, model_var)` matches a curated retail pair for `frame_key` (`CRAFT-6` negative gate)."""
    fkey = str(frame_key or '').strip().lower()
    frame = CHASSIS_FRAMES.get(fkey)
    if frame is None:
        return False, f"Unknown chassis frame '{frame_key}'."
    gid = 'k2' if str(game_id or 'k1').strip().lower() == 'k2' else 'k1'
    rkey = 'k2_resref' if gid == 'k2' else 'k1_resref'
    rr = str(resref or '').strip().lower()
    try:
        mv = int(model_var)
    except (TypeError, ValueError):
        return False, f"Invalid model_var '{model_var}'."
    allowed: set[tuple[str, int]] = {(str(frame[rkey]).lower(), int(frame.get('model_var', -1)))}
    for entry in (COSMETIC_VARIANTS.get(fkey) or {}).values():
        allowed.add((str(entry[rkey]).lower(), int(entry.get('model_var', -1))))
    if (rr, mv) in allowed:
        return True, ''
    return False, f"Unverified cosmetic pair ({rr}, model_var={mv}) for '{fkey}' ({gid})."


def reforge_cost_for(price_multiplier: float = 1.0, *, mode: str = 'essence') -> int:
    """Return defensive credit cost for Socket Reforging or Corruption Purifier."""
    m = str(mode or 'essence').strip().lower()
    base = PURIFY_BASE_COST if m == 'purify' else REFORGE_BASE_COST
    mult = max(1.0, float(price_multiplier or 1.0))
    return max(base, int(round(base * mult)))


def _is_gear2_ion_side_effect(prop: dict) -> bool:
    """Return True iff `prop` is a non-socketed GEAR-2 implant ion side effect."""
    if not isinstance(prop, dict):
        return False
    kind = str(prop.get('kind') or '').strip().lower()
    sub = str(prop.get('subtype') or '').strip().lower()
    return (kind == 'save_edge' and sub == 'vs_ion') or (kind == 'damage_vulnerability' and sub == 'ion')


def _canonical_set_planet(planet: str) -> str:
    low = str(planet or '').strip().lower()
    if not low:
        return ''
    for pname in PLANETARY_SET_BONUSES:
        if pname.lower() == low:
            return pname
    return ''


def _infer_frame_key_from_ledger(led: dict) -> str:
    if not isinstance(led, dict):
        return ''
    explicit = str(led.get('frame_key') or '').strip().lower()
    if explicit in CHASSIS_FRAMES:
        return explicit
    spec = led.get('forge_spec') if isinstance(led.get('forge_spec'), dict) else {}
    rr = str(spec.get('resref') or led.get('resref') or '').strip().lower()
    name_low = str(led.get('name') or '').strip().lower()
    if 'guard saber' in name_low or 'shortsaber' in name_low:
        return 'shortsaber'
    for fkey, frame in CHASSIS_FRAMES.items():
        if rr in (str(frame.get('k1_resref') or '').lower(), str(frame.get('k2_resref') or '').lower()):
            return fkey
    for fkey, variants in COSMETIC_VARIANTS.items():
        for entry in variants.values():
            if rr in (str(entry.get('k1_resref') or '').lower(), str(entry.get('k2_resref') or '').lower()):
                return fkey
    return ''


def _format_graded_saber_with_grade(frame_key: str, grade_name: str, essence_id: str | None) -> str:
    ess = AUGMENT_ESSENCES.get(str(essence_id or '').strip().lower()) or {}
    c_lbl = str(ess.get('crystal_label') or '').strip()
    base_saber = 'Lightsaber' if frame_key == 'lightsaber' else 'Guard Saber'
    if c_lbl:
        return f"{grade_name} {c_lbl} {base_saber}"[:56]
    return f"{grade_name} {base_saber}"[:56]


def evaluate_crafted_set_bonuses(
    equipped_items: list[dict],
    crafted_ledger: dict[str, dict],
    *,
    gear_attunement_enabled: bool = False,
) -> dict:
    """Compute active capped 2-piece / 4-piece planetary crafted set synergies from worn gear (`CRAFT-6`)."""
    counts: dict[str, int] = {}
    excluded_worn: list[str] = []
    excluded_unkeyed: list[str] = []
    seen_cids: set[str] = set()

    for it in (equipped_items or ()):
        if not isinstance(it, dict) or not it.get('equipped'):
            continue
        cid = str(it.get('craftId') or it.get('craft_id') or '').strip()
        if not cid or cid in seen_cids:
            continue
        led = (crafted_ledger or {}).get(cid)
        if not isinstance(led, dict):
            continue
        seen_cids.add(cid)

        planet = _canonical_set_planet(str(it.get('set_planet') or led.get('set_planet') or ''))
        if not planet:
            continue

        dur = int(it['durability']) if it.get('durability') is not None else int(
            led['durability'] if led.get('durability') is not None else 100
        )
        live_flags = int(it.get('craftFlags') or it.get('flags') or 0)
        led_flags = int(led.get('flags') or 0)
        req_att = bool(
            led.get('requires_attunement')
            or (led_flags & CRAFT_FLAG_REQUIRES_ATTUNEMENT)
            or (live_flags & CRAFT_FLAG_REQUIRES_ATTUNEMENT)
        )
        is_att = bool(
            led.get('attuned')
            or (led_flags & CRAFT_FLAG_ATTUNED)
            or (live_flags & CRAFT_FLAG_ATTUNED)
        )
        if dur < 20:
            excluded_worn.append(cid)
            continue
        if is_item_effectively_attenuated(
            {'durability': dur, 'requires_attunement': req_att, 'attuned': is_att},
            gear_attunement_enabled=bool(gear_attunement_enabled),
        ):
            excluded_unkeyed.append(cid)
            continue
        counts[planet] = counts.get(planet, 0) + 1

    active_sets: list[dict] = []
    best_by_key: dict[tuple[str, str], dict] = {}
    for planet in sorted(counts):
        cnt = counts[planet]
        sdef = PLANETARY_SET_BONUSES.get(planet)
        if not sdef or cnt < 2:
            continue
        tiers = [2]
        bonuses = [dict(sdef['2pc'])]
        if cnt >= 4:
            tiers.append(4)
            bonuses.append(dict(sdef['4pc']))
        for b in bonuses:
            bkey = (str(b.get('kind') or ''), str(b.get('subtype') or ''))
            prev = best_by_key.get(bkey)
            if prev is None or int(b.get('value') or 0) > int(prev.get('value') or 0):
                best_by_key[bkey] = dict(b)
        active_sets.append({
            'planet': planet,
            'set_name': sdef['set_name'],
            'count': cnt,
            'tiers': tiers,
            'bonuses': bonuses,
        })

    return {
        'piece_counts': dict(sorted(counts.items())),
        'active_sets': active_sets,
        'active_bonuses': list(best_by_key.values()),
        'excluded_worn': excluded_worn,
        'excluded_unkeyed': excluded_unkeyed,
    }


def essence_properties(essence_id: str | None, *, grade_dc: int = 0) -> list[dict]:
    """Return copied property dicts for an `AUGMENT_ESSENCES` entry, scaling `grade_dc` `on_hit` DCs."""
    ess = AUGMENT_ESSENCES.get(str(essence_id or '').strip().lower())
    if not ess:
        return []
    raw_list = ess.get('props') if isinstance(ess.get('props'), (list, tuple)) else (
        [ess['prop']] if isinstance(ess.get('prop'), dict) else []
    )
    out: list[dict] = []
    dc_override = min(18, max(10, int(grade_dc))) if (ess.get('grade_dc') and int(grade_dc or 0) > 0) else 0
    for item in raw_list:
        cp = dict(item)
        if dc_override and cp.get('kind') == 'on_hit':
            cp['value'] = dc_override
        out.append(cp)
    return out


def check_essence_fit_cap(
    base_props: list[dict],
    essence_id: str | None,
    *,
    frame_key: str = '',
    grade_dc: int = 0,
    max_props: int = 5,
) -> tuple[bool, str, list[dict]]:
    """Verify an essence's properties deduplicate cleanly and do not exceed `max_props` (default 5)."""
    ekey = str(essence_id or '').strip().lower()
    if not ekey:
        return True, '', []
    ess = AUGMENT_ESSENCES.get(ekey)
    if not ess:
        return False, f"Unknown Augment Essence '{essence_id}'.", []
    if frame_key and frame_key not in ess.get('families', ()):
        return False, f"{ess['name']} cannot be slotted into '{frame_key}'.", []

    candidates = essence_properties(ekey, grade_dc=grade_dc)
    non_stack = ('keen', 'blaster_deflect', 'force_resistance', 'damage_reduction')
    to_add: list[dict] = []
    for p in candidates:
        pk = p.get('kind')
        psub = p.get('subtype')
        if pk in non_stack and any(bp.get('kind') == pk for bp in (base_props or ())):
            continue
        if any(bp.get('kind') == pk and bp.get('subtype') == psub for bp in (base_props or ())):
            continue
        to_add.append(p)

    cur_len = len(base_props or ())
    if (cur_len + len(to_add)) > int(max_props):
        return (
            False,
            f"{ess['name']} needs {len(to_add)} property slot(s) ({cur_len} + {len(to_add)} > {max_props} max)",
            [],
        )
    return True, '', to_add


def format_graded_saber_name(
    frame_key: str,
    tier: str,
    quality: int,
    *,
    catalyst_id: str | None = None,
    essence_id: str | None = None,
) -> str:
    """Format SW5e crystal-graded lightsaber/shortsaber names (e.g. `Adept Bright Lightsaber`)."""
    frame = CHASSIS_FRAMES[frame_key]
    if frame_key in ('lightsaber', 'shortsaber'):
        grade_name, _ = derive_crystal_grade(quality, tier, catalyst_id=catalyst_id)
        if grade_name:
            ess = AUGMENT_ESSENCES.get(str(essence_id or '').strip().lower()) or {}
            c_lbl = str(ess.get('crystal_label') or '').strip()
            base_saber = 'Lightsaber' if frame_key == 'lightsaber' else 'Guard Saber'
            if c_lbl:
                return f"{grade_name} {c_lbl} {base_saber}"[:56]
            return f"{grade_name} {base_saber}"[:56]
    return f"{tier} {frame['name']}"[:56]


def list_available_augment_modules(*, k2_available: bool = True) -> list[dict]:
    """Return `GEAR-2` cybernetic augmentation presets permitted for the active game data."""
    out = []
    for mid, meta in AUGMENT_MODULES.items():
        if meta.get('k2_only') and not k2_available:
            continue
        out.append({'module_id': mid, **dict(meta)})
    return out


def implant_module_cap(level: int, implant_level: int = 1) -> int:
    """Return max cybernetic modules (`min(4, proficiency, implant_base_max)`)."""
    ilvl = int(implant_level or 1)
    base = IMPLANT_TIER_BASES.get(ilvl)
    if base is None:
        return 0
    prof = gear_attune_slots(level)
    return min(4, int(prof), int(base['max_modules']))


def implant_install_dc(quality: int, tier: str, catalyst_id: str | None = None) -> int:
    """Map CRAFT-8 quality tiers onto SW5e implant installation Treat Injury DCs (`10 / 14 / 18 / 22 / 26 / 30`)."""
    t = str(tier or '').strip()
    q = int(quality or 0)
    has_cat = bool(str(catalyst_id or '').strip())
    if has_cat and q >= 830:
        return 30
    if q >= 910:
        return 26
    if t == 'Masterwork' or q >= 850:
        return 22
    if t == 'Superior' or q >= 720:
        return 18
    if t == 'Fine' or q >= 550:
        return 14
    return 10


def build_implant_properties(
    modules: list[dict | str],
    *,
    level: int = 12,
    implant_level: int = 1,
    k2_available: bool = True,
) -> tuple[bool, str, list[dict], int]:
    """Build ordered `GEAR-2` ion side effects + augmentation modules respecting level, base & 6-prop caps."""
    ilvl = int(implant_level or 1)
    if ilvl not in IMPLANT_TIER_BASES:
        return False, f"Invalid implant_level '{implant_level}' (must be 1, 2, or 3).", [], 0
    if not isinstance(modules, (list, tuple)) or len(modules) < 1:
        return False, 'Cybernetic implant requires at least 1 augmentation module.', [], 0

    cap = implant_module_cap(level, ilvl)
    if len(modules) > 4:
        return False, f"Implant cannot exceed hard 4-module cybernetic limit (requested {len(modules)}).", [], 0
    if len(modules) > cap:
        return False, f"Level {ilvl} implant at hero Lv {level} supports max {cap} module(s) (requested {len(modules)}).", [], 0

    # Side effects are emitted FIRST and cannot be removed (`GEAR-2` / `CRAFT-6`)
    props: list[dict] = []
    if len(modules) >= 2:
        props.append({'kind': 'save_edge', 'subtype': 'vs_ion', 'value': 'dis'})
    if len(modules) >= 4:
        props.append({'kind': 'damage_vulnerability', 'subtype': 'ion', 'value': 50})

    extra_flags = 0
    seen_subdermal = False
    for raw_mod in modules:
        mod = {'id': raw_mod} if isinstance(raw_mod, str) else dict(raw_mod or {})
        mid = str(mod.get('id') or mod.get('module_id') or '').strip().lower()
        mspec = AUGMENT_MODULES.get(mid)
        if mspec is None:
            return False, f"Unknown cybernetic module '{mid}'.", [], 0
        if mspec.get('k2_only') and not k2_available:
            return False, f"{mspec['name']} requires KotOR II content (unavailable in KotOR I-only mode).", [], 0

        if mid == 'ability_enhancement_basic':
            b_ab = str(mod.get('bonus_ability') or 'str').strip().lower()
            p_ab = str(mod.get('penalty_ability') or 'cha').strip().lower()
            if b_ab not in KOTOR_ABILITIES or p_ab not in KOTOR_ABILITIES or b_ab == p_ab:
                return False, 'Ability Enhancement (Basic) requires two distinct valid KotOR abilities.', [], 0
            props.append({'kind': 'ability_bonus', 'subtype': b_ab, 'value': 1})
            props.append({'kind': 'decreased_ability', 'subtype': p_ab, 'value': 1})
        elif mid == 'ability_package':
            ab = str(mod.get('ability') or 'dex').strip().lower()
            if ab not in KOTOR_ABILITIES:
                return False, f"Unknown ability '{ab}' for Ability Package.", [], 0
            props.append({'kind': 'ability_bonus', 'subtype': ab, 'value': 1})
            props.append({'kind': 'save_edge', 'subtype': IMPLANT_ABILITY_SAVE_MAP[ab], 'value': 'adv'})
        elif mid == 'skills_package':
            sks = list(mod.get('skills') or ('computer_use', 'repair'))
            if len(sks) != 2:
                return False, 'Skills Enhancement Package requires exactly 2 distinct KotOR skills.', [], 0
            s1, s2 = str(sks[0]).strip().lower(), str(sks[1]).strip().lower()
            if s1 not in KOTOR_SKILLS or s2 not in KOTOR_SKILLS or s1 == s2:
                return False, 'Skills Enhancement Package requires two distinct valid KotOR skills.', [], 0
            props.append({'kind': 'skill_bonus', 'subtype': s1, 'value': 2})
            props.append({'kind': 'skill_bonus', 'subtype': s2, 'value': 2})
        elif mid in ('subdermal_armor_mk1', 'subdermal_armor_mk2'):
            if seen_subdermal:
                return False, 'Only one Integrated Subdermal Armor module may be installed per implant.', [], 0
            seen_subdermal = True
            extra_flags |= CRAFT_FLAG_UNARMOURED_ONLY
            props.append({'kind': 'ac_bonus', 'value': int(mspec['ac_bonus'])})
        elif mid == 'reflex_enhancer':
            props.append({'kind': 'bonus_feat', 'subtype': 'evasion'})
        elif mid == 'skill_chip':
            sk = str(mod.get('skill') or 'treat_injury').strip().lower()
            if sk not in KOTOR_SKILLS:
                return False, f"Unknown skill '{sk}' for Focused Neural Skill Chip.", [], 0
            props.append({'kind': 'skill_bonus', 'subtype': sk, 'value': 2})
        elif mid == 'combat_sensor':
            props.append({'kind': 'attack_bonus', 'value': 1})
        elif mid == 'adrenal_filter':
            sv = str(mod.get('save') or 'fortitude').strip().lower()
            if sv not in ('fortitude', 'reflex', 'will'):
                return False, f"Unknown save '{sv}' for Adrenal Stabilizer Filter.", [], 0
            props.append({'kind': 'save_bonus', 'subtype': sv, 'value': 1})

    if len(props) > 6:
        return False, f"Implant configuration requires {len(props)} properties, exceeding 6-property engine cap.", [], 0
    return True, '', props, extra_flags


def list_phase1_gadgets() -> list[dict]:
    """Return Phase 1 `GEAR-1` wrist gadgets available for forging."""
    return [{'gadget_id': gid, **dict(meta)} for gid, meta in GADGET_CATALOG.items() if int(meta.get('phase') or 1) == 1]


def gadget_tech_point_pool(level: int, int_mod: int, *, is_tech_specialist: bool = False) -> int:
    """SW5e-aligned Tech Point pool (`level + Int` Scout/Soldier/Scoundrel, `2*level + Int` Tech Specialist)."""
    lvl = max(1, int(level or 1))
    imod = int(int_mod or 0)
    rate = (2 * lvl) if is_tech_specialist else lvl
    return max(1, rate + imod)


def gadget_save_dc(level: int, int_mod: int) -> int:
    """COMBAT-2 gadget save DC conversion (`10 + level // 2 + Int modifier`)."""
    return 10 + (max(1, int(level or 1)) // 2) + int(int_mod or 0)


def gadget_tier_from_quality(quality: int, tier: str, catalyst_id: str | None = None) -> int:
    """Map synthesis quality tier + catalyst onto gadget overcharge tier `1..6`."""
    t = str(tier or '').strip()
    q = int(quality or 0)
    has_cat = bool(str(catalyst_id or '').strip())
    if has_cat and q >= 830:
        return 6
    if q >= 910:
        return 5
    if t == 'Masterwork' or q >= 850:
        return 4
    if t == 'Superior' or q >= 720:
        return 3
    if t == 'Fine' or q >= 550:
        return 2
    return 1


def gadget_power_level(base_level: int, quality: int, tier: str, catalyst_id: str | None = None) -> int:
    """Overcharge mapping: `min(9, base_level + quality_tier - 1)`."""
    gtier = gadget_tier_from_quality(quality, tier, catalyst_id=catalyst_id)
    return min(9, max(1, int(base_level or 1) + gtier - 1))


def gadget_point_cost(power_level: int) -> int:
    """SW5e tech power point cost: `power_level + 1`."""
    return max(1, int(power_level or 1)) + 1


def gadget_scale_summary(gadget_id: str, *, power_level: int, int_mod: int = 2) -> dict:
    """Return converted COMBAT-2 mechanical scaling parameters for a Phase 1 wrist gadget."""
    gkey = str(gadget_id or '').strip().lower()
    meta = GADGET_CATALOG.get(gkey)
    if meta is None:
        return {}
    plvl = max(1, min(9, int(power_level or meta['base_level'])))
    imod = max(0, int(int_mod or 0))
    base_lvl = int(meta['base_level'])
    extra = max(0, plvl - base_lvl)
    cost = gadget_point_cost(plvl)
    out = {
        'gadget_id': gkey,
        'label': meta['label'],
        'row': int(meta['row']),
        'power_level': plvl,
        'point_cost': cost,
        'action_slot': int(meta['action_slot']),
        'concentration': bool(meta['concentration']),
        'cooldown_sec': int(meta['cooldown_sec']),
        'tech_primer': str(meta['tech_primer']),
    }
    if gkey == 'jump_jet':
        out['dash_m'] = round(1.5 * max(1, imod) + 1.5 * extra, 2)
    elif gkey == 'wire_tow':
        out['damage_dice'] = f'{2 + extra}d10'
        out['damage_type'] = 'kinetic'
        out['pull_max_m'] = 7.5
    elif gkey == 'overload':
        out['damage_dice'] = f'{2 + extra}d6'
        out['damage_type'] = 'ion'
        out['radius_m'] = 4.5
        out['push_m'] = 3.0
        out['save_type'] = 'reflex'
    elif gkey == 'kolto_dispenser':
        out['zone_radius_m'] = 1.5
        out['duration_sec'] = 30
        out['heal_dice'] = f'{1 + extra}d6'
        out['max_heals'] = max(2, 1 + imod)
        out['non_droid_only'] = True
    elif gkey == 'target_lock':
        out['bonus_damage_dice'] = '1d6'
        out['duration_sec'] = 1800
    return out


def validate_activate_gadget_prop(prop: dict, *, allow_phase2: bool = False) -> tuple[bool, str]:
    """Validate an `activate_gadget` property row stays strictly inside `GADGET_CATALOG` bounds."""
    if not isinstance(prop, dict) or str(prop.get('kind') or '').strip().lower() != 'activate_gadget':
        return False, 'property kind is not activate_gadget'
    raw_row = prop.get('value')
    try:
        row = int(raw_row)
    except (TypeError, ValueError):
        return False, f"invalid activate_gadget row '{raw_row}'"
    if row < GADGET_ROW_BASE or row > GADGET_ROW_MAX:
        return False, f"activate_gadget row {row} is outside gadget registry range ({GADGET_ROW_BASE}..{GADGET_ROW_MAX})"
    match = next((g for g in GADGET_CATALOG.values() if int(g['row']) == row), None)
    if match is None:
        return False, f"unregistered activate_gadget row {row}"
    if int(match.get('phase') or 1) != 1 and not allow_phase2:
        return False, f"gadget row {row} ({match['name']}) is Phase 2 and inactive"
    return True, ''


def validate_gadget_props(props: list[dict], *, allow_phase2: bool = False) -> tuple[bool, str]:
    """Enforce single `activate_gadget` property and max-6 property limit."""
    if len(props or ()) > 6:
        return False, 'gadget properties exceed 6-property engine cap'
    act_count = 0
    for p in (props or ()):
        if isinstance(p, dict) and str(p.get('kind') or '').strip().lower() == 'activate_gadget':
            act_count += 1
            if act_count > 1:
                return False, 'second activate_gadget property refused on single wrist gadget'
            ok_r, err_r = validate_activate_gadget_prop(p, allow_phase2=allow_phase2)
            if not ok_r:
                return False, err_r
    return True, ''


def derive_forged_properties(
    *,
    frame_key: str,
    quality: int,
    stability: int,
    subcomponents: list[dict],
    catalyst_id: str | None = None,
    essence_id: str | None = None,
    feat_key: str | None = None,
    gear_attunement_enabled: bool = False,
    crystal_grade: str = '',
    implant_modules: int = 0,
    implant_level: int = 1,
    augment_modules: list | None = None,
    wearer_level: int = 12,
    k2_available: bool = True,
    gadget_id: str | None = None,
) -> tuple[list[dict], int, str]:
    """Translate synthesis Quality, Stability, 3 Sub-Components, Essence, Catalyst & Feat into bounded reone properties."""
    frame = CHASSIS_FRAMES[frame_key]
    tier = derive_quality_tier(quality, stability)
    if tier == 'Degraded':
        return [], 0, tier

    if frame_key == 'implant':
        mods = list(augment_modules) if augment_modules else [{'id': 'skill_chip', 'skill': 'treat_injury'}]
        ok_imp, _err_imp, imp_props, imp_extra_flags = build_implant_properties(
            mods,
            level=wearer_level,
            implant_level=implant_level,
            k2_available=k2_available,
        )
        if not ok_imp:
            return [], 0, 'Invalid'
        mod_cnt = len(mods)
        flags = imp_extra_flags
        if tier in ('Masterwork', 'Corrupted'):
            flags |= CRAFT_FLAG_MASTERWORK
        if tier == 'Corrupted':
            flags |= CRAFT_FLAG_CORRUPTED
            ion_head = [p for p in imp_props if _is_gear2_ion_side_effect(p)]
            non_ion = [p for p in imp_props if not _is_gear2_ion_side_effect(p)]
            room_corrupt = max(0, 6 - len(ion_head) - 2)
            imp_props = ion_head + non_ion[:room_corrupt] + [
                {'kind': 'damage_vulnerability', 'subtype': 'energy', 'value': 50},
                {'kind': 'decreased_save', 'subtype': 'all', 'value': 2},
            ]
        if item_requires_gear_attune(
            gear_attunement_enabled=gear_attunement_enabled,
            tier=tier,
            quality=quality,
            props=imp_props,
            frame_key='implant',
            catalyst_id=catalyst_id,
            crystal_grade=crystal_grade,
            implant_modules=mod_cnt,
        ):
            flags |= CRAFT_FLAG_REQUIRES_ATTUNEMENT
        return imp_props[:6], flags, tier

    # Average 4 axes across the 3 sub-components
    avg_axes = {}
    for axis in AXES:
        vals = [int((sc.get('stats') or {}).get(axis, 500)) for sc in (subcomponents or ())]
        avg_axes[axis] = int(round(sum(vals) / len(vals))) if vals else 500

    corrupted = (tier == 'Corrupted')
    masterwork = (tier in ('Masterwork', 'Corrupted'))
    cat = RAID_CATALYSTS.get(catalyst_id or '')
    ess = AUGMENT_ESSENCES.get(essence_id or '')

    props: list[dict] = []
    # 1. Primary stat scaled gently so Masterwork + Catalyst lands cleanly ~1.30x-1.50x Tier-5 vendor
    atk_bonus = 1
    dmg_val: int | str = 2
    ac_bonus = 1
    dr_amt = 0
    if quality >= 910 or (cat and quality >= 830):
        atk_bonus = 4
        dmg_val = '1d8' if avg_axes['conductivity'] >= 650 else '1d6'
        ac_bonus = 4
        dr_amt = 10 if avg_axes['density'] >= 780 else 5
    elif quality >= 850:
        atk_bonus = 3
        dmg_val = '1d6'
        ac_bonus = 3
        dr_amt = 5
    elif quality >= 720:
        atk_bonus = 3
        dmg_val = '1d6'
        ac_bonus = 2
        dr_amt = 5 if avg_axes['density'] >= 650 else 0
    elif quality >= 550:
        atk_bonus = 2
        dmg_val = '1d4'
        ac_bonus = 2
    else:
        atk_bonus = 1
        dmg_val = 2
        ac_bonus = 1

    if corrupted:
        # Deliberate over-tune risk-reward: +1 offense tier bump capped inside reone limits
        atk_bonus = min(5, atk_bonus + 1)
        if avg_axes['conductivity'] >= 720 and dmg_val == '1d8':
            dmg_val = '2d4'

    # Axis identity bonus element (or crystal essence override on sabers)
    elem = 'energy'
    if avg_axes['conductivity'] >= 780 and avg_axes['resonance'] >= 740:
        elem = 'fire'
    elif avg_axes['conductivity'] >= 760:
        elem = 'ion'
    if ess and ess.get('element') and frame_key in ('lightsaber', 'shortsaber'):
        elem = str(ess['element'])

    saber_grade = ''
    saber_dc = 0
    if frame_key in ('lightsaber', 'shortsaber'):
        saber_grade, saber_dc = derive_crystal_grade(quality, tier, catalyst_id=catalyst_id)

    if frame_key in ('lightsaber', 'shortsaber', 'vibroblade'):
        props.append({'kind': 'attack_bonus', 'value': atk_bonus})
        props.append({'kind': 'damage_bonus', 'subtype': elem, 'value': dmg_val})
        if quality >= 760 and avg_axes['resonance'] >= 720 and not corrupted:
            props.append({'kind': 'blaster_deflect' if frame_key != 'vibroblade' else 'save_bonus',
                          'subtype': 'reflex', 'value': 2})
        elif quality >= 720 and not corrupted:
            props.append({'kind': 'skill_bonus', 'subtype': 'awareness' if frame_key == 'vibroblade' else 'persuade', 'value': 3})
    elif frame_key in ('armor', 'robe'):
        props.append({'kind': 'ac_bonus', 'value': ac_bonus})
        if frame_key == 'armor' and dr_amt > 0:
            props.append({'kind': 'damage_reduction', 'subtype': '1', 'value': dr_amt})
        elif frame_key == 'robe':
            fr_val = 18 if quality >= 850 else 14
            props.append({'kind': 'force_resistance', 'value': fr_val})
            if quality >= 750:
                props.append({'kind': 'regen_fp', 'value': 2 if quality >= 900 else 1})
        if quality >= 720 and avg_axes['stability'] >= 650:
            props.append({'kind': 'save_bonus', 'subtype': 'all', 'value': 2 if quality >= 860 else 1})
    elif frame_key == 'gadget':
        gkey = str(gadget_id or 'overload').strip().lower()
        gmeta = GADGET_CATALOG.get(gkey)
        if gmeta is None or int(gmeta.get('phase') or 1) != 1:
            return [], 0, 'Invalid'
        gp_lvl = gadget_power_level(int(gmeta['base_level']), quality, tier, catalyst_id=catalyst_id)
        props.append({
            'kind': 'activate_gadget',
            'subtype': gkey,
            'value': int(gmeta['row']),
            'power_level': gp_lvl,
            'cost': gadget_point_cost(gp_lvl),
        })
        props.append({'kind': 'save_bonus', 'subtype': 'reflex', 'value': 2 if quality >= 850 else 1})
        if quality >= 650:
            props.append({'kind': 'skill_bonus', 'subtype': 'computer_use', 'value': 3 if quality >= 850 else 2})
        if quality >= 760 and not corrupted:
            props.append({'kind': 'ac_bonus', 'value': 2 if quality >= 900 else 1})
    else:  # blaster / pistol
        props.append({'kind': 'attack_bonus', 'value': atk_bonus})
        props.append({'kind': 'damage_bonus', 'subtype': 'ion' if avg_axes['conductivity'] >= 750 else 'energy', 'value': dmg_val})
        if quality >= 760 and avg_axes['resonance'] >= 680:
            props.append({'kind': 'ability_bonus', 'subtype': 'dex', 'value': 2 if quality >= 880 else 1})

    # 2. Optional Augment Essence slot (`CRAFT-4` + `CRAFT-8` composite & crystal essences)
    if ess and frame_key in ess['families']:
        ok_ess, _, to_add = check_essence_fit_cap(
            props,
            essence_id,
            frame_key=frame_key,
            grade_dc=saber_dc,
            max_props=5,
        )
        if ok_ess and to_add:
            props.extend(to_add)

    # 3. Optional BonusFeat Imprint unlocked at Q >= 850 (or Q >= 780 with Raid Catalyst)
    if feat_key and feat_key in IMPRINTABLE_FEATS and frame_key in IMPRINTABLE_FEATS[feat_key]['families']:
        if (quality >= 850 or (cat and quality >= 780)) and len(props) < (4 if corrupted else 6):
            props.append({'kind': 'bonus_feat', 'subtype': feat_key})

    # 4. Corrupted Over-Tuning (`stability < 0`): add 1 Tier-S edge + 2 real drawbacks (total <= 6)
    if corrupted:
        # Leave room for 2 mandatory real drawbacks so every build pays true survivability cost
        props = props[:3]
        if frame_key in ('armor', 'robe', 'gadget'):
            sub_ab = 'int' if frame_key == 'gadget' else ('str' if frame_key == 'armor' else 'wis')
            props.append({'kind': 'ability_bonus', 'subtype': sub_ab, 'value': 3})
            props.append({'kind': 'damage_vulnerability', 'subtype': 'energy', 'value': 50})
            props.append({'kind': 'decreased_save', 'subtype': 'all', 'value': 2})
        else:
            if not any(p.get('kind') == 'massive_criticals' for p in props) and len(props) <= 3:
                props.append({'kind': 'massive_criticals', 'value': '1d10'})
            props.append({'kind': 'decreased_ac', 'value': 3})
            props.append({'kind': 'damage_vulnerability', 'subtype': 'energy', 'value': 50})

    flags = 0
    if masterwork:
        flags |= CRAFT_FLAG_MASTERWORK
    if corrupted:
        flags |= CRAFT_FLAG_CORRUPTED
    if item_requires_gear_attune(
        gear_attunement_enabled=gear_attunement_enabled,
        tier=tier,
        quality=quality,
        props=props,
        frame_key=frame_key,
        catalyst_id=catalyst_id,
        crystal_grade=(crystal_grade or saber_grade),
        implant_modules=implant_modules,
    ):
        flags |= CRAFT_FLAG_REQUIRES_ATTUNEMENT
    return props[:6], flags, tier


def _step_session_action(session: dict, action: str) -> tuple[bool, str]:
    """Advance one turn of the Workbench Synthesis mini-game (`ModMenuScreen` & CLI parity)."""
    if session.get('finished'):
        return False, 'Synthesis session already completed.'

    act = str(action or '').strip().lower()
    skills = session.get('skills') or {}
    cond = str(session.get('condition') or 'STABLE')
    cmod = CONDITION_MODIFIERS.get(cond, CONDITION_MODIFIERS['STABLE'])

    if act == 'finalize' and int(session['progress']) >= 100:
        session['finished'] = True
        session['outcome'] = 'ready'
        return True, 'Synthesis parameters locked — ready to forge!'

    if act == 'stabilize':
        left = int(session.get('stabilize_left', 0))
        if left <= 0:
            return False, 'No Flux Stabilize charges remaining (max 2 per craft).'
        med_skill = max(0, int(skills.get('treat_injury', 2)))
        stab_gain = min(38, 22 + med_skill)
        session['stabilize_left'] = left - 1
        session['stability'] = min(100, int(session['stability']) + stab_gain)
        session['progress'] = min(100, int(session['progress']) + 12)
        session['quality'] = max(1, int(session['quality']) - 6)
        msg = f'Stabilized matrix (+{stab_gain} Stability, +12% Progress, -6 Q).'
    elif act == 'weld':
        rep_skill = max(0, int(skills.get('repair', 3)))
        dp = int(round((28 + min(12, rep_skill)) * cmod['prog']))
        dq = int(round((12 + min(12, rep_skill)) * cmod['qual']))
        ds = int(round(11 * cmod['stab']))
        session['progress'] = min(100, int(session['progress']) + dp)
        session['quality'] = min(1000, int(session['quality']) + dq)
        session['stability'] = int(session['stability']) - ds
        msg = f'Steady Weld (+{dp}% Prog, +{dq} Q, -{ds} Stab).'
    elif act == 'tune':
        comp_skill = max(0, int(skills.get('computer_use', 3)))
        dp = int(round(18 * cmod['prog']))
        dq = int(round((34 + min(26, comp_skill * 2)) * cmod['qual']))
        ds = int(round(16 * cmod['stab']))
        session['progress'] = min(100, int(session['progress']) + dp)
        session['quality'] = min(1000, int(session['quality']) + dq)
        session['stability'] = int(session['stability']) - ds
        msg = f'Resonance Tune (+{dp}% Prog, +{dq} Q, -{ds} Stab).'
    elif act == 'overcharge':
        demo_skill = max(0, int(skills.get('demolitions', 2)))
        dp = int(round(20 * cmod['prog']))
        dq = int(round((58 + min(30, demo_skill * 2)) * cmod['qual']))
        ds = int(round(28 * cmod['stab']))
        session['progress'] = min(100, int(session['progress']) + dp)
        session['quality'] = min(1000, int(session['quality']) + dq)
        session['stability'] = int(session['stability']) - ds
        msg = f'Overcharge Surge (+{dp}% Prog, +{dq} Q, -{ds} Stab).'
    elif act in ('finish', 'finalize'):
        aware_skill = max(0, int(skills.get('awareness', 2)))
        dp = int(round((22 + min(8, aware_skill)) * cmod['prog']))
        dq = int(round(15 * cmod['qual']))
        ds = int(round(9 * cmod['stab']))
        session['progress'] = min(100, int(session['progress']) + dp)
        session['quality'] = min(1000, int(session['quality']) + dq)
        session['stability'] = int(session['stability']) - ds
        msg = f'Precision Finish (+{dp}% Prog, +{dq} Q, -{ds} Stab).'
    else:
        return False, f"Unknown synthesis action '{action}'."

    if int(session['stability']) < 0 and not session.get('corrupt_bonus_applied'):
        session['corrupt_bonus_applied'] = True
        session['quality'] = min(1000, int(session['quality']) + 85)
        msg += ' [CORRUPTED OVERTUNE THRESHOLD: +85 Q]'

    session['turn'] = int(session.get('turn', 1)) + 1
    session['last_log'] = msg

    if int(session['stability']) <= -35:
        session['finished'] = True
        session['outcome'] = 'blowout'
        return True, f'{msg} BLOW-OUT! Resonance collapsed (Raid Catalyst preserved cleanly).'
    if int(session['progress']) >= 100:
        session['finished'] = True
        session['outcome'] = 'ready'
        return True, f'{msg} 100% Progress reached — forging!'
    if int(session['turn']) > int(session.get('max_turns', 8)):
        session['finished'] = True
        session['outcome'] = 'timeout'
        return True, f'{msg} Synthesis timed out before 100% — degraded assembly (Catalyst preserved).'

    session['condition'] = build_turn_condition(int(session['seed']), int(session['turn']))
    return True, msg


class CraftingManager:
    """Thread/cluster-safe persistent state for planetary materials, sub-components, schematics, & crafted gear."""

    def __init__(self, server_dir, *, server_seed: int = 42, lock=None, cluster_store=None):
        self.server_dir = Path(server_dir)
        self.server_seed = int(server_seed)
        self.lock = lock if lock is not None else threading.RLock()
        self.cluster_store = (
            cluster_store
            if cluster_store is not None
            else store_mod.ClusterStore(self.server_dir, lock=self.lock, keep_open=False)
        )
        self.data: dict = {}
        self.sessions: dict[str, dict] = {}
        self._load()

    def _crafting_path(self) -> Path:
        return self.server_dir / 'crafting.json'

    @staticmethod
    def _empty_state(seed: int) -> dict:
        return {
            'version': 1,
            'server_seed': int(seed),
            'next_sub_id': 1,
            'next_craft_id': 1,
            'next_order_id': 1,
            'next_harvester_id': 1,
            'players': {},
            'crafted_ledger': {},
            'work_orders': [],
            'pending_deliveries': {},
            'pending_payouts': {},
            'harvesters': [],
            'harvester_vault': {},
        }

    @staticmethod
    def _atomic_write_json(path: Path, payload: dict) -> None:
        tmp = None
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            nonce = f'{os.getpid()}.{threading.get_ident()}'
            tmp = path.with_name(f'{path.name}.{nonce}.tmp')
            with tmp.open('w', encoding='utf-8') as f:
                f.write(json.dumps(payload, indent=2))
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp, path)
            tmp = None
        finally:
            if tmp is not None:
                try:
                    tmp.unlink(missing_ok=True)
                except OSError:
                    pass

    def _load_unlocked(self) -> dict:
        state = self._empty_state(self.server_seed)
        raw = (
            self.cluster_store.load_crafting_unlocked()
            if (self.cluster_store.lock is self.lock)
            else self.cluster_store.load_crafting()
        )
        if isinstance(raw, dict):
            if isinstance(raw.get('players'), dict):
                state['players'] = raw['players']
            if isinstance(raw.get('crafted_ledger'), dict):
                state['crafted_ledger'] = raw['crafted_ledger']
            if isinstance(raw.get('work_orders'), list):
                state['work_orders'] = raw['work_orders']
            if isinstance(raw.get('pending_deliveries'), dict):
                state['pending_deliveries'] = raw['pending_deliveries']
            if isinstance(raw.get('pending_payouts'), dict):
                state['pending_payouts'] = raw['pending_payouts']
            if isinstance(raw.get('harvesters'), list):
                state['harvesters'] = raw['harvesters']
            if isinstance(raw.get('harvester_vault'), dict):
                state['harvester_vault'] = raw['harvester_vault']
            try:
                state['next_sub_id'] = max(1, int(raw.get('next_sub_id') or 1))
            except (TypeError, ValueError):
                pass
            try:
                state['next_craft_id'] = max(1, int(raw.get('next_craft_id') or 1))
            except (TypeError, ValueError):
                pass
            try:
                state['next_order_id'] = max(1, int(raw.get('next_order_id') or 1))
            except (TypeError, ValueError):
                pass
            try:
                state['next_harvester_id'] = max(1, int(raw.get('next_harvester_id') or 1))
            except (TypeError, ValueError):
                pass
        self.data = state
        return state

    def _load(self) -> dict:
        with self.lock:
            return self._load_unlocked()

    def _save_unlocked(self) -> None:
        if self.cluster_store.lock is self.lock:
            self.cluster_store.save_crafting_unlocked(self.data)
        else:
            self.cluster_store.save_crafting(self.data)

    @staticmethod
    def _empty_crafter(name: str) -> dict:
        return {
            'name': name,
            'materials': [],       # list of {'lot_id', 'family', 'planet', 'bucket', 'stats', 'qty'}
            'subcomponents': [],   # list of {'sub_id', 'kind', 'family', 'quality', 'stats', 'qty'}
            'essences': {},        # essence_id -> count
            'catalysts': {},       # catalyst_id -> count (BoP RAID-2)
            'salvage_cores': {},   # salvage_core_t1..t3 -> count
            'repair_kits': 0,
            'schematics': [],      # unlocked variant slugs
            'schematic_scrolls': {},  # tradeable blueprint_<slug> -> count
            'transponder_keys': {},   # raid_key -> count (RAID-1 single-use keys)
            're_pity': {},         # family -> int
            'specializations': [], # up to MAX_SPECIALIZATIONS (CRAFT-5)
            'harvester_deeds': 0,  # CRAFT-7 deployable frontier deeds
        }

    def _ensure_crafter_unlocked(self, name: str) -> dict:
        key = str(name or '').strip().lower()
        rec = self.data['players'].get(key)
        if not isinstance(rec, dict):
            rec = self._empty_crafter(name)
            self.data['players'][key] = rec
        else:
            tmpl = self._empty_crafter(rec.get('name') or name)
            for k, v in tmpl.items():
                if k not in rec or not isinstance(rec[k], type(v)):
                    rec[k] = v
        return rec

    def _alloc_sub_id_unlocked(self) -> str:
        idx = int(self.data.get('next_sub_id') or 1)
        self.data['next_sub_id'] = idx + 1
        return f'sc{idx:04d}'

    def _alloc_craft_id_unlocked(self) -> str:
        idx = int(self.data.get('next_craft_id') or 1)
        self.data['next_craft_id'] = idx + 1
        return f'cr{idx:05d}'

    def _alloc_order_id_unlocked(self) -> str:
        idx = int(self.data.get('next_order_id') or 1)
        self.data['next_order_id'] = idx + 1
        return f'wo{idx:04d}'

    def _alloc_harvester_id_unlocked(self) -> str:
        idx = int(self.data.get('next_harvester_id') or 1)
        self.data['next_harvester_id'] = idx + 1
        return f'hv{idx:04d}'

    @staticmethod
    def has_specialization_for_frame(specs: list[str] | tuple[str, ...], frame_key: str) -> bool:
        fk = str(frame_key or '').strip().lower()
        for sk in specs or ():
            info = CRAFT_SPECIALIZATIONS.get(str(sk).strip().lower())
            if info and fk in info.get('frames', ()):
                return True
        return False

    @staticmethod
    def has_specialization_for_part(specs: list[str] | tuple[str, ...], part_kind: str) -> bool:
        pk = str(part_kind or '').strip().lower()
        for sk in specs or ():
            info = CRAFT_SPECIALIZATIONS.get(str(sk).strip().lower())
            if info and pk in info.get('parts', ()):
                return True
        return False

    @staticmethod
    def _matching_specs_for_frame(frame_key: str) -> list[str]:
        fk = str(frame_key or '').strip().lower()
        return [
            CRAFT_SPECIALIZATIONS[sk]['name']
            for sk, info in CRAFT_SPECIALIZATIONS.items()
            if fk in info.get('frames', ())
        ]

    def get_specializations(self, pname: str) -> list[str]:
        with self.lock:
            self._load_unlocked()
            rec = self._ensure_crafter_unlocked(pname)
            return list(rec.get('specializations') or ())

    def learn_specialization(
        self,
        daemon,
        guest_entry: dict | None,
        pname: str,
        spec_key: str,
    ) -> tuple[bool, str]:
        sk = str(spec_key or '').strip().lower()
        spec = CRAFT_SPECIALIZATIONS.get(sk)
        if spec is None:
            opts = ', '.join(sorted(CRAFT_SPECIALIZATIONS))
            return False, f"{pname}: unknown profession '{spec_key}'. Choices: {opts}."
        with self.lock:
            self._load_unlocked()
            rec = self._ensure_crafter_unlocked(pname)
            specs = [s for s in (rec.get('specializations') or []) if s in CRAFT_SPECIALIZATIONS]
            if sk in specs:
                return True, f"[SPEC] {pname} already specializes in {spec['name']}."
            if len(specs) >= MAX_SPECIALIZATIONS:
                cur_names = ', '.join(CRAFT_SPECIALIZATIONS[s]['name'] for s in specs)
                return False, (
                    f"{pname}: already holds {MAX_SPECIALIZATIONS}/{MAX_SPECIALIZATIONS} professions "
                    f"({cur_names}). Drop one first with '!craft spec drop <id>' ({SPEC_RESPEC_COST} cr)."
                )
            specs.append(sk)
            rec['specializations'] = specs
            self._save_unlocked()
        return True, f"[SPEC] {pname} learned crafting profession: {spec['name']} ({len(specs)}/{MAX_SPECIALIZATIONS})!"

    def drop_specialization(
        self,
        daemon,
        guest_entry: dict | None,
        pname: str,
        spec_key: str,
    ) -> tuple[bool, str]:
        sk = str(spec_key or '').strip().lower()
        spec = CRAFT_SPECIALIZATIONS.get(sk)
        if spec is None:
            return False, f"{pname}: unknown profession '{spec_key}'."
        tref = econ._target_ref(guest_entry, pname)
        with self.lock:
            self._load_unlocked()
            rec = self._ensure_crafter_unlocked(pname)
            specs = [s for s in (rec.get('specializations') or []) if s in CRAFT_SPECIALIZATIONS]
            if sk not in specs:
                return False, f"{pname}: not specialized in {spec['name']}."
            active_sess = self.sessions.get(pname.lower())
            if isinstance(active_sess, dict):
                return False, f"{pname}: finish or abort active Workbench synthesis before respeccing."
            for order in self.data.get('work_orders') or ():
                if (
                    str(order.get('status') or '') == 'claimed'
                    and str(order.get('crafter') or '').lower() == pname.lower()
                    and sk in [k for k, v in CRAFT_SPECIALIZATIONS.items() if order.get('frame_key') in v.get('frames', ())]
                ):
                    return False, f"{pname}: complete claimed Work Order {order.get('order_id')} before dropping {spec['name']}."

            if guest_entry is not None and daemon is not None:
                try:
                    credits, _ = econ.inspect_inventory(daemon, guest_entry, pname)
                except RuntimeError as err:
                    return False, f'{pname}: cannot verify wallet ({err}).'
                if credits < SPEC_RESPEC_COST:
                    return False, f"{pname}: need {SPEC_RESPEC_COST} cr to unlearn {spec['name']} (have {credits} cr)."
                try:
                    daemon._sandbox_op('grant', tref, 0, -SPEC_RESPEC_COST, '-')
                except RuntimeError as err:
                    return False, f'{pname}: respec fee deduction failed ({err}).'

            rec['specializations'] = [s for s in specs if s != sk]
            try:
                self._save_unlocked()
            except Exception as err:
                if guest_entry is not None and daemon is not None:
                    try:
                        daemon._sandbox_op('grant', tref, 0, SPEC_RESPEC_COST, '-')
                    except RuntimeError:
                        pass
                return False, f'{pname}: failed saving respec ({err}).'
        return True, f"[SPEC] {pname} unlearned {spec['name']} for {SPEC_RESPEC_COST} cr."

    def add_material_lot(
        self,
        pname: str,
        family: str,
        planet: str,
        stats: dict[str, int],
        qty: int = 1,
    ) -> tuple[bool, str, dict | None]:
        fam = str(family or '').strip().lower()
        if fam not in MATERIAL_FAMILIES:
            return False, f"Unknown material family '{family}'.", None
        if isinstance(qty, bool) or qty is None:
            return False, f"Material quantity must be a positive integer (got {qty!r}).", None
        parsed_qty: int | None = None
        if isinstance(qty, int):
            parsed_qty = qty
        elif isinstance(qty, float):
            if math.isfinite(qty) and qty.is_integer():
                parsed_qty = int(qty)
        elif isinstance(qty, str):
            try:
                parsed_qty = int(qty.strip())
            except ValueError:
                parsed_qty = None
        if parsed_qty is None or parsed_qty <= 0:
            return False, f"Material quantity must be a positive integer (got {qty!r}).", None
        amount = min(99, parsed_qty)

        raw_stats = stats if isinstance(stats, dict) else {}
        clean_stats: dict[str, int] = {}
        for a in AXES:
            sv = raw_stats.get(a, 500)
            if isinstance(sv, bool) or sv is None or (isinstance(sv, float) and not math.isfinite(sv)):
                clean_stats[a] = 500
            else:
                try:
                    clean_stats[a] = max(1, min(1000, int(sv)))
                except (TypeError, ValueError, OverflowError):
                    clean_stats[a] = 500
        bucket = _quantized_bucket(clean_stats)

        with self.lock:
            self._load_unlocked()
            rec = self._ensure_crafter_unlocked(pname)
            mats = rec['materials']
            for lot in mats:
                if (lot.get('family') == fam and lot.get('planet') == planet and lot.get('bucket') == bucket):
                    # Weighted running average keeps quality truthful while bounding bag growth
                    old_q = max(1, int(lot.get('qty') or 1))
                    new_q = old_q + amount
                    old_s = lot.get('stats') or clean_stats
                    lot['stats'] = {
                        a: max(1, min(1000, int(round((int(old_s.get(a, 500)) * old_q + clean_stats[a] * amount) / new_q))))
                        for a in AXES
                    }
                    lot['qty'] = new_q
                    self._save_unlocked()
                    return True, f"{MATERIAL_FAMILIES[fam]['short']} ({planet} {bucket}) x{new_q}", dict(lot)
            if len(mats) >= MAX_MATERIAL_LOTS:
                return False, f'{pname}: crafting material bag full (max {MAX_MATERIAL_LOTS} distinct lots).', None
            lot_id = f'{fam[:2]}_{planet[:3].lower()}_{bucket}'
            entry = {
                'lot_id': lot_id,
                'family': fam,
                'planet': planet,
                'bucket': bucket,
                'stats': clean_stats,
                'qty': amount,
            }
            mats.append(entry)
            self._save_unlocked()
            return True, f"{MATERIAL_FAMILIES[fam]['short']} ({planet} Q{sum(clean_stats.values()) // 4}) x{amount}", dict(entry)

    def grant_salvage_core(self, pname: str, core_tier: str = 'salvage_core_t1', qty: int = 1) -> tuple[bool, str]:
        cid = str(core_tier or 'salvage_core_t1').strip().lower()
        if cid not in SALVAGE_CORES:
            return False, f"Unknown salvage core '{core_tier}'."
        amount = max(1, min(20, int(qty)))
        with self.lock:
            self._load_unlocked()
            rec = self._ensure_crafter_unlocked(pname)
            rec['salvage_cores'][cid] = int(rec['salvage_cores'].get(cid) or 0) + amount
            self._save_unlocked()
        return True, f"[SALVAGE] {pname} earned {SALVAGE_CORES[cid]['name']} x{amount}."

    def salvage_balance(self, pname: str) -> dict[str, int]:
        with self.lock:
            self._load_unlocked()
            rec = self._ensure_crafter_unlocked(pname)
            return {k: int(v or 0) for k, v in (rec.get('salvage_cores') or {}).items()}

    def grant_catalyst(self, pname: str, catalyst_id: str, qty: int = 1) -> tuple[bool, str]:
        cat = str(catalyst_id or '').strip().lower()
        if cat not in RAID_CATALYSTS:
            return False, f"Unknown catalyst '{catalyst_id}'."
        amount = max(1, min(10, int(qty)))
        with self.lock:
            self._load_unlocked()
            rec = self._ensure_crafter_unlocked(pname)
            rec['catalysts'][cat] = int(rec['catalysts'].get(cat) or 0) + amount
            self._save_unlocked()
        return True, f"[CATALYST BoP] {pname} obtained {RAID_CATALYSTS[cat]['name']} x{amount}."

    def grant_essence(self, pname: str, essence_id: str, qty: int = 1) -> tuple[bool, str]:
        ess = str(essence_id or '').strip().lower()
        if ess not in AUGMENT_ESSENCES:
            return False, f"Unknown essence '{essence_id}'."
        amount = max(1, min(10, int(qty)))
        with self.lock:
            self._load_unlocked()
            rec = self._ensure_crafter_unlocked(pname)
            total = sum(int(v or 0) for v in rec['essences'].values())
            if total >= MAX_ESSENCE_STOCK and ess not in rec['essences']:
                return False, f'{pname}: essence pouch full.'
            rec['essences'][ess] = int(rec['essences'].get(ess) or 0) + amount
            self._save_unlocked()
        return True, f"[ESSENCE] {pname} extracted {AUGMENT_ESSENCES[ess]['name']} x{amount}."

    @staticmethod
    def _normalize_schematic_scroll_id(query: str) -> tuple[str, str]:
        q = str(query or '').strip().lower()
        slug = q[len('blueprint_'):] if q.startswith('blueprint_') else q
        if slug in VARIANT_SCHEMATICS:
            return f'blueprint_{slug}', slug
        return '', ''

    def grant_schematic_scroll(self, pname: str, blueprint_id: str, qty: int = 1) -> tuple[bool, str]:
        bp_id, slug = self._normalize_schematic_scroll_id(blueprint_id)
        if not bp_id:
            return False, f"Unknown schematic scroll '{blueprint_id}'."
        amount = max(1, min(20, int(qty)))
        with self.lock:
            self._load_unlocked()
            rec = self._ensure_crafter_unlocked(pname)
            rec['schematic_scrolls'][bp_id] = int(rec['schematic_scrolls'].get(bp_id) or 0) + amount
            self._save_unlocked()
        return True, f"[SCHEMATIC] {pname} obtained {VARIANT_SCHEMATICS[slug]['name']} ({bp_id}) x{amount}."

    def take_schematic_scroll(self, pname: str, blueprint_id: str, qty: int = 1) -> bool:
        bp_id, _ = self._normalize_schematic_scroll_id(blueprint_id)
        amount = max(1, int(qty))
        if not bp_id:
            return False
        with self.lock:
            self._load_unlocked()
            rec = self._ensure_crafter_unlocked(pname)
            have = int(rec['schematic_scrolls'].get(bp_id) or 0)
            if have < amount:
                return False
            if have == amount:
                rec['schematic_scrolls'].pop(bp_id, None)
            else:
                rec['schematic_scrolls'][bp_id] = have - amount
            self._save_unlocked()
        return True

    def learn_schematic_scroll(self, pname: str, query: str) -> tuple[bool, str]:
        bp_id, slug = self._normalize_schematic_scroll_id(query)
        if not bp_id:
            return False, f"{pname}: unknown schematic '{query}'."
        vspec = VARIANT_SCHEMATICS[slug]
        with self.lock:
            self._load_unlocked()
            rec = self._ensure_crafter_unlocked(pname)
            have = int(rec['schematic_scrolls'].get(bp_id) or 0)
            if have < 1:
                return False, f"{pname}: you do not hold '{bp_id}'."
            if slug in rec['schematics']:
                return (
                    False,
                    f"{pname}: already learned {vspec['name']} — trade the spare '{bp_id}' via '!trade', '!vendor consign', or '!craft salvage {bp_id}'.",
                )
            if have == 1:
                rec['schematic_scrolls'].pop(bp_id, None)
            else:
                rec['schematic_scrolls'][bp_id] = have - 1
            rec['schematics'].append(slug)
            self._save_unlocked()
        return True, f"[SCHEMATIC LEARNED] {pname} permanently learned {vspec['name']} (+{vspec['bonus_q']} Q variant)!"

    def salvage_schematic_scroll(self, daemon, guest_entry: dict | None, pname: str, query: str) -> tuple[bool, str]:
        bp_id, slug = self._normalize_schematic_scroll_id(query)
        if not bp_id:
            return False, f"{pname}: unknown schematic '{query}'."
        v_mult = econ._daemon_price_multiplier(daemon)
        cr_gain = max(20, int(round(120 * min(1.0, v_mult))))
        if not self.take_schematic_scroll(pname, bp_id, 1):
            return False, f"{pname}: you do not hold '{bp_id}'."
        tref = econ._target_ref(guest_entry, pname)
        try:
            daemon._sandbox_op('grant', tref, 0, cr_gain, '-')
        except RuntimeError as err:
            self.grant_schematic_scroll(pname, bp_id, 1)
            return False, f"{pname}: salvage payout failed ({err}) — schematic restored."
        return True, f"[SCHEMATIC SALVAGED] {pname} converted {VARIANT_SCHEMATICS[slug]['name']} into +{cr_gain} cr."

    def craft_transponder_key(self, pname: str, raid_query: str) -> tuple[bool, str]:
        from . import mmo_raids as raids_mod
        rkey = raids_mod.resolve_raid_key(raid_query)
        if rkey is None:
            opts = ', '.join(raids_mod.RAID_ATTUNEMENT_SPECS)
            return False, f"{pname}: unknown raid '{raid_query}'. Options: {opts}."
        spec = raids_mod.RAID_ATTUNEMENT_SPECS[rkey]
        core_tier = spec['core_tier']
        needed_fams = ('ore', 'crystal', 'techparts')

        with self.lock:
            self._load_unlocked()
            rec = self._ensure_crafter_unlocked(pname)
            have_cores = int(rec['salvage_cores'].get(core_tier) or 0)
            if have_cores < 1:
                cname = SALVAGE_CORES[core_tier]['name']
                return False, f"{pname}: {spec['key_name']} requires 1x {cname} (have 0)."
            picked = []
            for fam in needed_fams:
                lot = next((l for l in rec['materials'] if l.get('family') == fam and int(l.get('qty') or 0) > 0), None)
                if lot is None:
                    return False, f"{pname}: need 1x {MATERIAL_FAMILIES[fam]['short']} to craft {spec['key_name']}."
                picked.append(lot)
            for lot in picked:
                lot['qty'] = int(lot['qty']) - 1
            rec['materials'] = [l for l in rec['materials'] if int(l.get('qty') or 0) > 0]
            if have_cores == 1:
                rec['salvage_cores'].pop(core_tier, None)
            else:
                rec['salvage_cores'][core_tier] = have_cores - 1
            rec['transponder_keys'][rkey] = int(rec['transponder_keys'].get(rkey) or 0) + 1
            self._save_unlocked()
        return True, f"[TRANSPONDER KEY CRAFTED] {pname} forged {spec['key_name']}! Use '!attune use {rkey}' to bind."

    def craft_subcomponent(
        self,
        daemon,
        guest_entry: dict | None,
        pname: str,
        kind: str,
        *,
        salvage_tier: str | None = None,
    ) -> tuple[bool, str, dict | None]:
        """Assemble a tradeable 3-part modular sub-component from 4-axis planetary materials (+ optional Salvage Core boost)."""
        skey = str(kind or '').strip().lower()
        spec = SUBCOMPONENT_RECIPES.get(skey)
        if spec is None:
            return False, f"{pname}: unknown sub-component '{kind}'.", None
        fee = int(spec['craft_cost'])
        tref = econ._target_ref(guest_entry, pname)

        with self.lock:
            self._load_unlocked()
            rec = self._ensure_crafter_unlocked(pname)
            is_spec = self.has_specialization_for_part(rec.get('specializations') or (), skey)
            if is_spec:
                fee = max(1, int(round(fee * 0.85)))
            if len(rec['subcomponents']) >= MAX_SUBCOMPONENT_STOCK:
                return False, f'{pname}: sub-component locker full (max {MAX_SUBCOMPONENT_STOCK}).', None

            # Verify material availability (pick highest-quality matching lots greedily)
            chosen_deducts: list[tuple[dict, int, dict]] = []
            weighted_axes = {a: 0.0 for a in AXES}
            planet_units: dict[str, int] = {}
            total_units = 0
            for fam, need in spec['inputs'].items():
                matching = sorted(
                    (l for l in rec['materials'] if l.get('family') == fam and int(l.get('qty') or 0) > 0),
                    key=lambda l: weighted_quality(l.get('stats') or {}, spec['weights']),
                    reverse=True,
                )
                have = sum(int(l.get('qty') or 0) for l in matching)
                if have < need:
                    return False, f"{pname}: need {need}x {MATERIAL_FAMILIES[fam]['short']} (have {have}).", None
                rem = need
                for lot in matching:
                    if rem <= 0:
                        break
                    take = min(int(lot['qty']), rem)
                    chosen_deducts.append((lot, take, lot['stats']))
                    for a in AXES:
                        weighted_axes[a] += float((lot.get('stats') or {}).get(a, 500)) * take
                    raw_pl = str(lot.get('planet') or '').strip()
                    if raw_pl:
                        planet_units[raw_pl] = planet_units.get(raw_pl, 0) + take
                    total_units += take
                    rem -= take

            core_spec = SALVAGE_CORES.get((salvage_tier or '').strip().lower())
            if salvage_tier and core_spec is None:
                return False, f"{pname}: unknown salvage core '{salvage_tier}'.", None
            if core_spec:
                have_c = int(rec['salvage_cores'].get(salvage_tier.lower()) or 0)
                if have_c < 1:
                    return False, f"{pname}: no {core_spec['name']} in stock.", None

            if guest_entry is not None and daemon is not None:
                try:
                    credits, _ = econ.inspect_inventory(daemon, guest_entry, pname)
                except RuntimeError as err:
                    return False, f'{pname}: cannot check credits ({err}).', None
                if credits < fee:
                    return False, f'{pname}: need {fee} cr to assemble {spec["name"]} (have {credits} cr).', None
                try:
                    daemon._sandbox_op('grant', tref, 0, -fee, '-')
                except RuntimeError as err:
                    return False, f'{pname}: credit deduction failed ({err}).', None

            # Consume materials & core, compute sub-component stats
            for lot, take, _ in chosen_deducts:
                lot['qty'] = int(lot['qty']) - take
            rec['materials'] = [l for l in rec['materials'] if int(l.get('qty') or 0) > 0]
            if core_spec:
                rec['salvage_cores'][salvage_tier.lower()] = int(rec['salvage_cores'].get(salvage_tier.lower()) or 0) - 1

            avg_axes = {
                a: max(1, min(1000, int(round(weighted_axes[a] / max(1, total_units)))))
                for a in AXES
            }
            if core_spec:
                min_floor = int(core_spec['min_q'])
                for a in AXES:
                    if avg_axes[a] < min_floor:
                        avg_axes[a] = int(round((avg_axes[a] + min_floor) / 2.0))

            q_score = weighted_quality(avg_axes, spec['weights'])
            if is_spec:
                q_score = min(1000, q_score + 60)
            if daemon is not None:
                from . import mmo_ship_fleet as fleet_mod
                q_score = min(1000, q_score + fleet_mod.shipboard_crafting_quality_bonus(daemon, pname))
            primary_planet = min(planet_units.items(), key=lambda kv: (-kv[1], kv[0]))[0] if planet_units else ''
            sub_id = self._alloc_sub_id_unlocked()
            sub_obj = {
                'sub_id': sub_id,
                'kind': skey,
                'name': spec['name'],
                'family': spec['family'],
                'planet': primary_planet,
                'quality': q_score,
                'stats': avg_axes,
                'specialist': bool(is_spec),
            }
            rec['subcomponents'].append(sub_obj)
            try:
                self._save_unlocked()
            except Exception as err:
                # Rollback credits if disk save fails
                if guest_entry is not None and daemon is not None:
                    try:
                        daemon._sandbox_op('grant', tref, 0, fee, '-')
                    except RuntimeError:
                        pass
                return False, f'{pname}: failed saving sub-component ({err}).', None

        return True, f"[CRAFT] {pname} assembled {spec['name']} ({sub_id}, Q{q_score}) for {fee} cr.", dict(sub_obj)

    def transfer_subcomponent(self, from_player: str, to_player: str, sub_id: str) -> tuple[bool, str]:
        with self.lock:
            self._load_unlocked()
            src = self._ensure_crafter_unlocked(from_player)
            dst = self._ensure_crafter_unlocked(to_player)
            if len(dst['subcomponents']) >= MAX_SUBCOMPONENT_STOCK:
                return False, f"{to_player}'s sub-component locker is full."
            idx = next((i for i, s in enumerate(src['subcomponents']) if s.get('sub_id') == sub_id), None)
            if idx is None:
                return False, f"{from_player}: sub-component '{sub_id}' not found."
            item = src['subcomponents'].pop(idx)
            dst['subcomponents'].append(item)
            self._save_unlocked()
            return True, f"{item['name']} ({sub_id}) transferred to {to_player}."

    def buy_repair_kit(self, daemon, guest_entry: dict | None, pname: str, qty: int = 1) -> tuple[bool, str]:
        amount = max(1, min(10, int(qty)))
        unit = repair_cost_for(econ._daemon_price_multiplier(daemon), use_materials=False)
        cost = unit * amount
        tref = econ._target_ref(guest_entry, pname)

        if guest_entry is not None and daemon is not None:
            try:
                credits, _ = econ.inspect_inventory(daemon, guest_entry, pname)
            except RuntimeError as err:
                return False, f'{pname}: cannot read wallet ({err}).'
            if credits < cost:
                return False, f'{pname}: need {cost} cr for {amount}x Master Repair Kit (have {credits} cr).'
            try:
                daemon._sandbox_op('grant', tref, 0, -cost, '-')
            except RuntimeError as err:
                return False, f'{pname}: payment failed ({err}).'

        with self.lock:
            self._load_unlocked()
            rec = self._ensure_crafter_unlocked(pname)
            rec['repair_kits'] = int(rec.get('repair_kits') or 0) + amount
            try:
                self._save_unlocked()
            except Exception as err:
                if guest_entry is not None and daemon is not None:
                    try:
                        daemon._sandbox_op('grant', tref, 0, cost, '-')
                    except RuntimeError:
                        pass
                return False, f'{pname}: failed saving repair kit ({err}).'
        return True, f'[REPAIR KIT] {pname} bought Master Repair Kit x{amount} (-{cost} cr).'

    def repair_crafted_item(self, daemon, guest_entry: dict, pname: str, craft_id: str | None = None) -> tuple[bool, str]:
        tref = econ._target_ref(guest_entry, pname)
        cid_want = str(craft_id or '').strip()

        try:
            credits, items = econ.inspect_inventory(daemon, guest_entry, pname)
        except RuntimeError as err:
            return False, f'{pname}: cannot inspect gear ({err}).'

        crafted = [it for it in items if isinstance(it, dict) and str(it.get('craftId') or '').strip()]
        if not crafted:
            return False, f'{pname}: you have no crafted items to repair.'
        target = None
        if cid_want:
            target = next((it for it in crafted if str(it.get('craftId')).lower() == cid_want.lower()), None)
        else:
            def _dur_val(it: dict) -> int:
                raw = it.get('durability')
                return int(raw) if raw is not None else 100

            worn = [it for it in crafted if _dur_val(it) < 100]
            target = min(worn or crafted, key=_dur_val)
        if target is None:
            return False, f"{pname}: crafted item '{cid_want}' not found."

        tcid = str(target.get('craftId'))
        cur_dur = int(target['durability']) if target.get('durability') is not None else 100
        if cur_dur >= 100:
            return False, f"{target.get('name')} ({tcid}) is already at 100/100 durability."

        v_mult = econ._daemon_price_multiplier(daemon)
        fee = repair_cost_for(v_mult, use_materials=False)
        used_kit = False
        used_credits = 0

        with self.lock:
            self._load_unlocked()
            rec = self._ensure_crafter_unlocked(pname)
            if int(rec.get('repair_kits') or 0) > 0:
                rec['repair_kits'] = int(rec['repair_kits']) - 1
                used_kit = True
            else:
                if credits < fee:
                    return False, f'{pname}: repair requires 1x Master Repair Kit or {fee} cr (have {credits} cr).'
                try:
                    daemon._sandbox_op('grant', tref, 0, -fee, '-')
                    used_credits = fee
                except RuntimeError as err:
                    return False, f'{pname}: repair payment failed ({err}).'

            try:
                dres = daemon._sandbox_op('item_durability', tref, tcid, 'set', 100)
                updated = list((dres or {}).get('updated') or ())
                if not updated:
                    raise RuntimeError('no matching live crafted item updated')
            except RuntimeError as err:
                # Full rollback on engine failure
                if used_kit:
                    rec['repair_kits'] = int(rec.get('repair_kits') or 0) + 1
                if used_credits > 0:
                    try:
                        daemon._sandbox_op('grant', tref, 0, used_credits, '-')
                    except RuntimeError:
                        pass
                self._save_unlocked()
                return False, f'{pname}: repair failed ({err}) — refunded.'

            ledger = self.data['crafted_ledger'].get(tcid)
            if isinstance(ledger, dict):
                ledger['durability'] = 100
            self._save_unlocked()

        how = 'Master Repair Kit' if used_kit else f'{used_credits} cr'
        return True, f"[REPAIRED] {target.get('name')} ({tcid}) restored {cur_dur} -> 100/100 ({how})."

    def reverse_engineer_item(
        self,
        daemon,
        guest_entry: dict,
        pname: str,
        query: str,
        *,
        skill_bonus: int = 4,
    ) -> tuple[bool, str]:
        """Dismantle an unequipped item cleanly for bounded scrap, Augment Essence chance, and schematic pity."""
        tref = econ._target_ref(guest_entry, pname)
        q = str(query or '').strip()
        if not q:
            return False, f"{pname}: specify item name, resref, or craft_id ('!re <item>')."

        try:
            _, items = econ.inspect_inventory(daemon, guest_entry, pname)
        except RuntimeError as err:
            return False, f'{pname}: cannot read inventory ({err}).'

        unequipped = [it for it in items if not it.get('equipped')]
        match = next(
            (it for it in unequipped if str(it.get('craftId') or '').lower() == q.lower()),
            None,
        )
        if match is None:
            plain = [it for it in items if not str(it.get('craftId') or '').strip()]
            match, reason = econ.find_backpack_match(plain, q)
            if match is None:
                crafted_by_name = [
                    it for it in unequipped
                    if str(it.get('craftId') or '').strip()
                    and str(it.get('name') or '').strip().lower() == q.lower()
                ]
                if len(crafted_by_name) == 1:
                    match = crafted_by_name[0]
                elif any(
                    str(it.get('craftId') or '').strip()
                    and str(it.get('resref') or '').strip().lower() == q.lower()
                    for it in unequipped
                ):
                    return False, f"{pname}: specify the exact craft_id (e.g. '!re cr00001') to dismantle forged gear."
                else:
                    return False, f'{pname}: {reason}.'

        resref = str(match.get('resref') or '').strip().lower()
        craft_id = str(match.get('craftId') or '').strip()
        if match.get('equipped'):
            return False, f"{pname}: unequip '{econ.display_name_for(match)}' before reverse engineering."
        if econ.is_raid_restricted(resref):
            return False, f"{pname}: '{econ.display_name_for(match)}' cannot be dismantled."

        try:
            args = [tref, resref, 1] + ([craft_id] if craft_id else [])
            tres = daemon._sandbox_op('take_item', *args)
            if int((tres or {}).get('removed') or 0) != 1:
                return False, f"{pname}: could not dismantle '{econ.display_name_for(match)}'."
        except RuntimeError as err:
            return False, f'{pname}: dismantle failed ({err}).'

        gid = getattr(getattr(daemon, 'zone', None), 'game_id', 'k1') or 'k1'
        v_mult = econ._daemon_price_multiplier(daemon)
        scrap_cr = re_scrap_credit_cap(resref, game_id=gid, price_multiplier=v_mult)

        fam = 'armor' if ('robe' in resref or '_a_' in resref or resref.startswith('a_')) else (
            'blaster' if ('blstr' in resref or 'blaste' in resref or 'dsrpt' in resref) else 'lightsaber'
        )
        rng = _det_rng('craft_re', resref, craft_id or len(items), time.time())
        essence_chance = min(0.85, 0.35 + max(0, int(skill_bonus)) * 0.04 + (0.20 if craft_id else 0.0))
        extracted_ess = None
        if rng.random() < essence_chance:
            eligible_ess = [
                k for k, v in AUGMENT_ESSENCES.items()
                if fam in v['families'] and not v.get('requires_engine_riders')
            ]
            if eligible_ess:
                extracted_ess = rng.choice(eligible_ess)

        discovered_schem = None
        with self.lock:
            self._load_unlocked()
            rec = self._ensure_crafter_unlocked(pname)
            pity = int(rec['re_pity'].get(fam) or 0) + 1
            unowned = [
                k for k, v in VARIANT_SCHEMATICS.items()
                if v['family'] == fam and not v.get('pool') and k not in rec['schematics']
            ]
            if unowned and (pity >= RE_PITY_THRESHOLD or rng.random() < 0.25):
                discovered_schem = unowned[0]
                rec['schematics'].append(discovered_schem)
                rec['re_pity'][fam] = 0
            else:
                rec['re_pity'][fam] = pity

            if extracted_ess:
                rec['essences'][extracted_ess] = int(rec['essences'].get(extracted_ess) or 0) + 1
            if craft_id:
                self.data['crafted_ledger'].pop(craft_id, None)
            self._save_unlocked()

        if scrap_cr > 0:
            try:
                daemon._sandbox_op('grant', tref, 0, scrap_cr, '-')
            except RuntimeError:
                pass
        zone_planet = getattr(getattr(daemon, 'zone', None), 'planet', 'Dantooine') or 'Dantooine'
        survey = roll_planet_survey(self.server_seed, zone_planet, current_epoch_index())
        self.add_material_lot(pname, 'techparts', zone_planet, survey, 1)

        parts = [f"+{scrap_cr} cr scrap", '+1 Tech Parts']
        if extracted_ess:
            parts.append(f"+1 {AUGMENT_ESSENCES[extracted_ess]['name']}")
        if discovered_schem:
            parts.append(f"DISCOVERED SCHEMATIC: {VARIANT_SCHEMATICS[discovered_schem]['name']}!")
        return True, f"[REVERSE ENGINEER] {pname} dismantled {econ.display_name_for(match)}: {', '.join(parts)}"

    def start_synthesis_session(
        self,
        pname: str,
        frame_key: str,
        *,
        subcomponent_ids: tuple[str, str, str] | None = None,
        catalyst_id: str | None = None,
        essence_id: str | None = None,
        feat_key: str | None = None,
        cosmetic_id: str | None = None,
        custom_name: str | None = None,
        skills: dict[str, int] | None = None,
        seed: int | None = None,
        implant_level: int = 1,
        augment_modules: list | None = None,
        wearer_level: int = 12,
        k2_available: bool = True,
        gadget_id: str | None = None,
    ) -> tuple[bool, str, dict | None]:
        fkey = str(frame_key or '').strip().lower()
        frame = CHASSIS_FRAMES.get(fkey)
        if frame is None:
            return False, f"{pname}: unknown frame '{frame_key}'.", None
        gkey = ''
        if fkey == 'gadget':
            gkey = str(gadget_id or 'overload').strip().lower()
            gmeta = GADGET_CATALOG.get(gkey)
            if gmeta is None or int(gmeta.get('phase') or 1) != 1:
                opts = ', '.join(g['gadget_id'] for g in list_phase1_gadgets())
                return False, f"{pname}: invalid or inactive gadget '{gadget_id}' (Phase 1 options: {opts}).", None
        imp_lvl = int(implant_level or 1)
        imp_mods: list = []
        if fkey == 'implant':
            if imp_lvl == 1 and str(cosmetic_id or '').strip().lower() in ('mk2', 'mk3'):
                imp_lvl = 2 if str(cosmetic_id).strip().lower() == 'mk2' else 3
            if imp_lvl not in IMPLANT_TIER_BASES:
                return False, f"{pname}: invalid implant level '{implant_level}' (expected 1, 2, or 3).", None
            imp_mods = list(augment_modules) if augment_modules is not None else [{'id': 'skill_chip', 'skill': 'treat_injury'}]
            ok_imp, err_imp, _ip, _iflags = build_implant_properties(
                imp_mods,
                level=wearer_level,
                implant_level=imp_lvl,
                k2_available=k2_available,
            )
            if not ok_imp:
                return False, f'{pname}: {err_imp}', None
            if not cosmetic_id:
                cosmetic_id = IMPLANT_TIER_BASES[imp_lvl]['cosmetic_id']
        ok_cos, err_cos, cos_meta = resolve_cosmetic_variant(fkey, cosmetic_id)
        if not ok_cos or cos_meta is None:
            return False, f'{pname}: {err_cos}', None

        with self.lock:
            self._load_unlocked()
            rec = self._ensure_crafter_unlocked(pname)
            needed_kinds = frame['parts']
            picked: list[dict] = []
            if subcomponent_ids:
                if len(subcomponent_ids) != 3:
                    return False, f'{pname}: select exactly 3 sub-components.', None
                seen_ids = set()
                for idx, sid in enumerate(subcomponent_ids):
                    if sid in seen_ids:
                        return False, f'{pname}: duplicate sub-component {sid}.', None
                    seen_ids.add(sid)
                    sc = next((s for s in rec['subcomponents'] if s.get('sub_id') == sid), None)
                    if sc is None or sc.get('kind') != needed_kinds[idx]:
                        return False, f"{pname}: slot {idx + 1} requires '{needed_kinds[idx]}' sub-component.", None
                    picked.append(dict(sc))
            else:
                # Auto-pick best available sub-component for each required slot
                for kind in needed_kinds:
                    matches = sorted(
                        (s for s in rec['subcomponents'] if s.get('kind') == kind),
                        key=lambda s: int(s.get('quality') or 0),
                        reverse=True,
                    )
                    if not matches:
                        return False, f"{pname}: missing sub-component '{SUBCOMPONENT_RECIPES[kind]['name']}'.", None
                    picked.append(dict(matches[0]))

            cat = (catalyst_id or '').strip().lower() or None
            is_spec = self.has_specialization_for_frame(rec.get('specializations') or (), fkey)
            if cat:
                if cat not in RAID_CATALYSTS or int(rec['catalysts'].get(cat) or 0) < 1:
                    return False, f"{pname}: missing Raid Catalyst '{catalyst_id}'.", None
                if not is_spec:
                    req_specs = ' or '.join(self._matching_specs_for_frame(fkey) or ['matching profession'])
                    return False, (
                        f"{pname}: forging BoP {RAID_CATALYSTS[cat]['name']} ({frame['name']}) "
                        f"requires {req_specs} specialization. Post a Work Order ('!craft order post ...') or learn it ('!craft spec')."
                    ), None

            ess = (essence_id or '').strip().lower() or None
            if ess:
                if ess not in AUGMENT_ESSENCES or int(rec['essences'].get(ess) or 0) < 1:
                    return False, f"{pname}: missing Essence '{essence_id}'.", None

            fk = (feat_key or '').strip().lower() or None
            if fk and fk not in IMPRINTABLE_FEATS:
                return False, f"{pname}: unknown imprint feat '{feat_key}'.", None

            avg_q = int(round(sum(int(sc.get('quality') or 400) for sc in picked) / 3.0))
            avg_stab = int(round(sum(int((sc.get('stats') or {}).get('stability', 500)) for sc in picked) / 3.0))
            # Check discovered variant bonus
            variant_bonus = 0
            for vslug in rec.get('schematics') or ():
                vspec = VARIANT_SCHEMATICS.get(vslug)
                if vspec and vspec['family'] == fkey:
                    variant_bonus = max(variant_bonus, int(vspec['bonus_q']))
            if cat:
                avg_q = min(1000, avg_q + int(RAID_CATALYSTS[cat]['quality_bonus']))
            avg_q = min(1000, avg_q + variant_bonus)
            start_stab = max(36, min(68, 34 + avg_stab // 30))
            start_q = max(250, min(920, int(avg_q * 0.72)))
            if is_spec:
                start_stab = min(78, start_stab + 10)
                start_q = min(940, start_q + 80)
            s_seed = int(seed if seed is not None else int(time.time() * 1000) % 1_000_000)
            spec_tag = ' [Specialist]' if is_spec else ''
            sess_ts = round(time.time(), 2)
            sess = {
                'player': pname,
                'frame_key': fkey,
                'frame_name': frame['name'],
                'sub_ids': [sc['sub_id'] for sc in picked],
                'subcomponents': picked,
                'catalyst_id': cat,
                'essence_id': ess,
                'feat_key': fk,
                'cosmetic_id': cos_meta['cosmetic_id'],
                'implant_level': imp_lvl if fkey == 'implant' else 0,
                'augment_modules': imp_mods if fkey == 'implant' else [],
                'wearer_level': int(wearer_level or 12),
                'k2_available': bool(k2_available),
                'gadget_id': gkey if fkey == 'gadget' else '',
                'custom_name': str(custom_name or '').strip()[:56],
                'skills': dict(skills or {'repair': 5, 'computer_use': 5, 'treat_injury': 4, 'demolitions': 4, 'awareness': 4}),
                'seed': s_seed,
                'turn': 1,
                'max_turns': 8,
                'progress': 0,
                'quality': start_q,
                'stability': start_stab,
                'stabilize_left': 2,
                'condition': build_turn_condition(s_seed, 1),
                'finished': False,
                'outcome': '',
                'corrupt_bonus_applied': False,
                'specialist': bool(is_spec),
                'started_at': sess_ts,
                'updated_at': sess_ts,
                'last_log': f'Loaded {picked[0]["name"]} + 2 modules{spec_tag} (Start Q{start_q}, Stab {start_stab}).',
            }
            self.sessions[pname.lower()] = sess
            return True, sess['last_log'], sess

    def prune_stale_sessions(self, *, now_ts: float | None = None, max_idle_sec: float = 1800.0) -> list[str]:
        """Abort idle or already-finished synthesis sessions so abandoned work orders reopen cleanly."""
        now = float(time.time() if now_ts is None else now_ts)
        cutoff = max(60.0, float(max_idle_sec))
        removed: list[str] = []
        for pkey, sess in list(self.sessions.items()):
            if not isinstance(sess, dict):
                self.sessions.pop(pkey, None)
                removed.append(pkey)
                continue
            if sess.get('finished'):
                self.abort_synthesis_session(pkey)
                removed.append(pkey)
                continue
            last_ts = float(sess.get('updated_at') or sess.get('started_at') or 0.0)
            if last_ts > 0.0 and (now - last_ts) >= cutoff:
                self.abort_synthesis_session(pkey)
                removed.append(pkey)
        return removed

    def abort_synthesis_session(self, pname: str) -> tuple[bool, str]:
        pkey = str(pname or '').strip().lower()
        sess = self.sessions.pop(pkey, None)
        if not isinstance(sess, dict):
            return False, f'{pname}: no active Workbench Synthesis session to abort.'
        wo_id = str(sess.get('work_order_id') or '').strip()
        if wo_id:
            with self.lock:
                self._load_unlocked()
                order = next((o for o in self.data.get('work_orders') or () if o.get('order_id') == wo_id), None)
                if (
                    isinstance(order, dict)
                    and order.get('status') == 'claimed'
                    and str(order.get('crafter') or '').lower() == pkey
                ):
                    order['status'] = 'open'
                    order['crafter'] = None
                    order['claimed_at'] = None
                    order['expires_at'] = None
                    self._save_unlocked()
        return True, f'[WORKBENCH] {pname} aborted synthesis — all parts, catalysts & credits preserved.'

    def advance_synthesis_session(self, daemon, guest_entry: dict | None, pname: str, action: str) -> tuple[bool, str, dict | None]:
        act_low = str(action or '').strip().lower()
        if act_low in ('abort', 'cancel', 'quit'):
            ok_a, msg_a = self.abort_synthesis_session(pname)
            return ok_a, msg_a, None
        sess = self.sessions.get(pname.lower())
        if not isinstance(sess, dict):
            return False, f'{pname}: no active Workbench Synthesis session.', None
        if sess.get('finished'):
            self.sessions.pop(pname.lower(), None)
            return False, f'{pname}: stale synthesis session cleared — start a new forge when ready.', None
        ok, step_msg = _step_session_action(sess, action)
        if not ok:
            return False, step_msg, sess
        sess['updated_at'] = round(time.time(), 2)
        if not sess.get('finished'):
            return True, step_msg, sess

        # Completed session -> finalize outcome atomically!
        outcome = sess.get('outcome')
        if outcome in ('blowout', 'timeout'):
            self.sessions.pop(pname.lower(), None)
            return self._handle_failed_synthesis(daemon, guest_entry, pname, sess, step_msg)
        return self._finalize_forged_item(daemon, guest_entry, pname, sess)

    def _handle_failed_synthesis(self, daemon, guest_entry, pname: str, sess: dict, reason_msg: str) -> tuple[bool, str, dict | None]:
        """Consume sub-components on blow-out/timeout, keep BoP Raid Catalyst intact, and reset any claimed Work Order."""
        wo_id = str(sess.get('work_order_id') or '').strip()
        with self.lock:
            self._load_unlocked()
            rec = self._ensure_crafter_unlocked(pname)
            sub_ids = set(sess.get('sub_ids') or ())
            rec['subcomponents'] = [s for s in rec['subcomponents'] if s.get('sub_id') not in sub_ids]
            if wo_id:
                order = next((o for o in self.data.get('work_orders') or () if o.get('order_id') == wo_id), None)
                if isinstance(order, dict) and order.get('status') == 'claimed':
                    order['status'] = 'open'
                    order['crafter'] = None
                    order['claimed_at'] = None
                    order['expires_at'] = None
            self._save_unlocked()
        cat = sess.get('catalyst_id')
        cat_note = (
            f" Work Order {wo_id} reopened cleanly with customer's BoP {RAID_CATALYSTS[cat]['name']} in escrow!"
            if wo_id and cat
            else (f" Your BoP {RAID_CATALYSTS[cat]['name']} was recovered intact!" if cat else '')
        )
        return False, f'[CRAFT FAILED] {pname}: {reason_msg}{cat_note}', sess

    @staticmethod
    def _deliver_forge_spec(daemon, recipient: str, spec: dict) -> tuple[bool, str]:
        if daemon is None or getattr(daemon, 'host', None) is None:
            return False, 'offline'
        try:
            net = daemon.host.state('netstatus') or {}
        except Exception:
            net = {}
        entry = None
        rlow = str(recipient or '').strip().lower()
        for cl in (net.get('clients') or ()):
            if str((cl or {}).get('name') or '').strip().lower() == rlow:
                entry = cl
                break
        if entry is None:
            return False, 'recipient_offline'
        tref = econ._target_ref(entry, recipient)
        b64 = base64.b64encode(json.dumps(spec, separators=(',', ':')).encode('utf-8')).decode('ascii')
        try:
            fres = daemon._sandbox_op('forge_item', tref, b64)
            if isinstance(fres, dict) and fres.get('ok'):
                return True, ''
            return False, 'forge_item_rejected'
        except RuntimeError as err:
            return False, str(err)

    def _finalize_forged_item(self, daemon, guest_entry: dict | None, pname: str, sess: dict) -> tuple[bool, str, dict | None]:
        fkey = sess['frame_key']
        frame = CHASSIS_FRAMES[fkey]
        quality = int(sess['quality'])
        stability = int(sess['stability'])
        attune_on = gear_attune_enabled(daemon)
        ess_req = sess.get('essence_id')
        tier_pre = derive_quality_tier(quality, stability)
        saber_grade, saber_dc = (
            derive_crystal_grade(quality, tier_pre, catalyst_id=sess.get('catalyst_id'))
            if fkey in ('lightsaber', 'shortsaber')
            else ('', 0)
        )
        if ess_req and tier_pre != 'Degraded':
            base_only_props, _, _ = derive_forged_properties(
                frame_key=fkey,
                quality=quality,
                stability=stability,
                subcomponents=sess['subcomponents'],
                catalyst_id=sess.get('catalyst_id'),
                essence_id=None,
                feat_key=None,
                gear_attunement_enabled=attune_on,
                gadget_id=sess.get('gadget_id') or None,
            )
            pre_step4 = base_only_props[:-3] if (tier_pre == 'Corrupted' and len(base_only_props) >= 3) else base_only_props
            ok_ess_fit, ess_fit_err, _ = check_essence_fit_cap(
                pre_step4,
                ess_req,
                frame_key=fkey,
                grade_dc=saber_dc,
                max_props=3 if tier_pre == 'Corrupted' else 5,
            )
            if not ok_ess_fit:
                self.sessions.pop(pname.lower(), None)
                return False, f'{pname}: {ess_fit_err} — inputs & credits preserved.', None

        imp_lvl = int(sess.get('implant_level') or 1) if fkey == 'implant' else 0
        imp_mods = list(sess.get('augment_modules') or ()) if fkey == 'implant' else []
        w_lvl = int(sess.get('wearer_level') or 12)
        k2_avail = bool(sess.get('k2_available', True))
        if fkey == 'implant' and not imp_mods:
            imp_mods = [{'id': 'skill_chip', 'skill': 'treat_injury'}]

        g_id = str(sess.get('gadget_id') or '').strip().lower() if fkey == 'gadget' else ''
        if fkey == 'gadget' and not g_id:
            g_id = 'overload'
        props, flags, tier = derive_forged_properties(
            frame_key=fkey,
            quality=quality,
            stability=stability,
            subcomponents=sess['subcomponents'],
            catalyst_id=sess.get('catalyst_id'),
            essence_id=ess_req,
            feat_key=sess.get('feat_key'),
            gear_attunement_enabled=attune_on,
            implant_modules=len(imp_mods),
            implant_level=imp_lvl or 1,
            augment_modules=imp_mods or None,
            wearer_level=w_lvl,
            k2_available=k2_avail,
            gadget_id=g_id or None,
        )
        wo_id = str(sess.get('work_order_id') or '').strip()
        gid = getattr(getattr(daemon, 'zone', None), 'game_id', 'k1') or 'k1'
        ok_cos, err_cos, cos_meta = resolve_cosmetic_variant(fkey, sess.get('cosmetic_id'), game_id=gid)
        if not ok_cos or cos_meta is None:
            self.sessions.pop(pname.lower(), None)
            return False, f'{pname}: {err_cos}', None
        resref = str(cos_meta['resref'])
        model_var = int(cos_meta['model_var'])
        tex_var = int(cos_meta.get('texture_var', -1))
        ok_pair, err_pair = validate_cosmetic_pair(fkey, resref, model_var, game_id=gid)
        if not ok_pair:
            self.sessions.pop(pname.lower(), None)
            return False, f'{pname}: {err_pair}', None
        set_planet_counts: dict[str, int] = {}
        for sc in (sess.get('subcomponents') or ()):
            pl = _canonical_set_planet(str((sc or {}).get('planet') or ''))
            if pl:
                set_planet_counts[pl] = set_planet_counts.get(pl, 0) + 1
        if set_planet_counts:
            set_planet = min(set_planet_counts.items(), key=lambda kv: (-kv[1], kv[0]))[0]
        else:
            z_planet = str(getattr(getattr(daemon, 'zone', None), 'planet', '') or '')
            set_planet = _canonical_set_planet(z_planet)
        tref = econ._target_ref(guest_entry, pname)

        with self.lock:
            self._load_unlocked()
            rec = self._ensure_crafter_unlocked(pname)
            sub_ids = list(sess.get('sub_ids') or ())
            removed_subs = [s for s in rec['subcomponents'] if s.get('sub_id') in sub_ids]
            if len(removed_subs) != 3:
                self.sessions.pop(pname.lower(), None)
                return False, f'{pname}: sub-components changed before finalizing — craft aborted.', None

            order = None
            recipient = pname
            fee = int(frame['base_cost'])
            cat = sess.get('catalyst_id')
            ess = sess.get('essence_id')
            def _release_wedged_session() -> None:
                self.sessions.pop(pname.lower(), None)
                if wo_id and order is not None and order.get('status') == 'claimed':
                    order['status'] = 'open'
                    order['crafter'] = None
                    order['claimed_at'] = None
                    order['expires_at'] = None
                    try:
                        self._save_unlocked()
                    except Exception:
                        pass

            if wo_id:
                order = next((o for o in self.data.get('work_orders') or () if o.get('order_id') == wo_id), None)
                if not isinstance(order, dict) or order.get('status') != 'claimed' or str(order.get('crafter') or '').lower() != pname.lower():
                    self.sessions.pop(pname.lower(), None)
                    return False, f'{pname}: Work Order {wo_id} claim is no longer active.', None
                recipient = str(order['customer'])
                fee = 0  # Customer already escrowed fee + BoP Catalyst + optional essence
            else:
                if cat and int(rec['catalysts'].get(cat) or 0) < 1:
                    _release_wedged_session()
                    return False, f'{pname}: Raid Catalyst no longer in stock.', None
                if ess and int(rec['essences'].get(ess) or 0) < 1:
                    _release_wedged_session()
                    return False, f'{pname}: Augment Essence no longer in stock.', None

                if guest_entry is not None and daemon is not None:
                    try:
                        credits, _ = econ.inspect_inventory(daemon, guest_entry, pname)
                    except RuntimeError as err:
                        _release_wedged_session()
                        return False, f'{pname}: cannot verify wallet ({err}).', None
                    if credits < fee:
                        _release_wedged_session()
                        return False, f'{pname}: need {fee} cr assembly fee (have {credits} cr).', None
                    try:
                        daemon._sandbox_op('grant', tref, 0, -fee, '-')
                    except RuntimeError as err:
                        _release_wedged_session()
                        return False, f'{pname}: fee deduction failed ({err}).', None

            craft_id = self._alloc_craft_id_unlocked()
            custom_name = str(sess.get('custom_name') or '').strip()
            if not custom_name:
                if fkey == 'gadget' and g_id in GADGET_CATALOG:
                    custom_name = f"{tier} {GADGET_CATALOG[g_id]['name']} Wrist Gadget"[:56]
                else:
                    custom_name = format_graded_saber_name(
                        fkey, tier, quality, catalyst_id=cat, essence_id=ess,
                    )
            maker_mark = (
                f'Forged by {pname} for {recipient} - Q{quality}'[:64]
                if wo_id
                else f'Forged by {pname} - Q{quality}'[:64]
            )

            spec = {
                'resref': resref,
                'craft_id': craft_id,
                'name': custom_name,
                'maker_mark': maker_mark,
                'durability': 100,
                'flags': flags,
                'model_var': model_var,
                'equip': False,
                'props': props,
            }

            if wo_id:
                delivered_live, _ = self._deliver_forge_spec(daemon, recipient, spec)
                if not delivered_live:
                    qlist = list(self.data['pending_deliveries'].get(recipient.lower()) or [])
                    qlist.append(spec)
                    self.data['pending_deliveries'][recipient.lower()] = qlist
            elif daemon is not None:
                b64 = base64.b64encode(json.dumps(spec, separators=(',', ':')).encode('utf-8')).decode('ascii')
                try:
                    fres = daemon._sandbox_op('forge_item', tref, b64)
                    if not isinstance(fres, dict) or not fres.get('ok'):
                        raise RuntimeError('forge_item rejected spec')
                except RuntimeError as err:
                    if guest_entry is not None:
                        try:
                            daemon._sandbox_op('grant', tref, 0, fee, '-')
                        except RuntimeError:
                            pass
                    _release_wedged_session()
                    return False, f'{pname}: forging failed ({err}) — inputs & credits preserved.', None

            # Commit material consumption only AFTER engine delivery/escrow persistence
            rec['subcomponents'] = [s for s in rec['subcomponents'] if s.get('sub_id') not in sub_ids]
            if wo_id and order is not None:
                payout = int(order['fee'])
                self.data['pending_payouts'][pname.lower()] = int(self.data['pending_payouts'].get(pname.lower()) or 0) + payout
                order['status'] = 'completed'
                order['craft_id'] = craft_id
                order['completed_at'] = time.time()
            else:
                if cat:
                    rec['catalysts'][cat] = int(rec['catalysts'].get(cat) or 0) - 1
                if ess:
                    rec['essences'][ess] = int(rec['essences'].get(ess) or 0) - 1

            gmeta_led = GADGET_CATALOG.get(g_id) if (fkey == 'gadget' and g_id) else None
            gp_lvl_led = gadget_power_level(int(gmeta_led['base_level']), quality, tier, catalyst_id=cat) if gmeta_led else 0
            ledger_entry = {
                'craft_id': craft_id,
                'owner': recipient,
                'maker': pname,
                'bound_to': recipient if (wo_id or cat) else '',
                'work_order_id': wo_id or '',
                'frame_key': fkey,
                'cosmetic_id': cos_meta['cosmetic_id'],
                'texture_var': tex_var,
                'set_planet': set_planet,
                'resref': resref,
                'name': custom_name,
                'maker_mark': maker_mark,
                'quality': quality,
                'tier': tier,
                'stability': stability,
                'flags': flags,
                'catalyst_id': cat or '',
                'essence_id': ess or '',
                'feat_key': sess.get('feat_key') or '',
                'subcomponents': [dict(sc) for sc in (sess.get('subcomponents') or ())],
                'crystal_grade': saber_grade,
                'crystal_dc': saber_dc,
                'implant_level': imp_lvl,
                'implant_modules': len(imp_mods),
                'augment_modules': imp_mods,
                'install_dc': implant_install_dc(quality, tier, catalyst_id=cat) if fkey == 'implant' else 0,
                'installed': False,
                'installed_by': '',
                'install_retry_until': 0.0,
                'gadget_id': g_id,
                'gadget_row': int(gmeta_led['row']) if gmeta_led else 0,
                'gadget_power_level': gp_lvl_led,
                'gadget_point_cost': gadget_point_cost(gp_lvl_led) if gmeta_led else 0,
                'gadget_concentration': bool(gmeta_led['concentration']) if gmeta_led else False,
                'gadget_primer': str(gmeta_led['tech_primer']) if gmeta_led else '',
                'requires_attunement': bool(flags & CRAFT_FLAG_REQUIRES_ATTUNEMENT),
                'attune_cost': gear_attune_cost(tier=tier, quality=quality, catalyst_id=cat),
                'attuned': False,
                'attuned_by': '',
                'attuned_at': 0.0,
                'pending_attune_by': '',
                'durability': 100,
                'props': props,
                'forge_spec': spec,
                'material_value': int(order['fee']) if (wo_id and order is not None) else fee,
            }
            self.data['crafted_ledger'][craft_id] = ledger_entry
            self._save_unlocked()
            self.sessions.pop(pname.lower(), None)

        if wo_id and order is not None:
            delivery_note = 'delivered live' if (daemon is not None and delivered_live) else 'queued for login collection'
            return True, (
                f"[WORK ORDER] {pname} completed {wo_id}: {custom_name} ({craft_id}, Q{quality}, {tier}, "
                f"BoP -> {recipient}, {delivery_note})! Collect {order['fee']} cr payout via '!craft order collect'."
            ), ledger_entry
        return True, f"[FORGED] {pname} crafted {custom_name} ({craft_id}, Q{quality}, {tier}) — {len(props)} stats!", ledger_entry

    # -----------------------------------------------------------------------
    # CRAFT-5: BoP Raid Catalyst Work Orders & Bio-Chem Consumable Sinks
    # -----------------------------------------------------------------------

    def prune_terminal_records_unlocked(
        self,
        now_ts: float | None = None,
        *,
        retention_sec: float = TERMINAL_WORK_ORDER_RETENTION_SEC,
        max_terminal: int = MAX_TERMINAL_WORK_ORDERS,
    ) -> int:
        """Prune aged/excess terminal work orders while preserving all `'open'` and `'claimed'` orders."""
        now = float(time.time() if now_ts is None else now_ts)
        orders = list(self.data.get('work_orders') or ())
        if not orders:
            return 0
        cutoff = max(0.0, float(retention_sec))
        cap = max(0, int(max_terminal))
        active_indices: set[int] = set()
        terminal_survivors: list[tuple[float, int]] = []
        for idx, order in enumerate(orders):
            if not isinstance(order, dict):
                continue
            if order.get('status') in ('open', 'claimed'):
                active_indices.add(idx)
                continue
            ts_val = float(order.get('completed_at') or order.get('cancelled_at') or order.get('created_at') or 0.0)
            if ts_val > 0.0 and (now - ts_val) >= cutoff:
                continue
            terminal_survivors.append((ts_val, idx))
        if len(terminal_survivors) > cap:
            terminal_survivors.sort(key=lambda row: (row[0], row[1]))
            terminal_survivors = terminal_survivors[-cap:] if cap > 0 else []
        keep_indices = active_indices | {idx for _ts_val, idx in terminal_survivors}
        removed = len(orders) - len(keep_indices)
        if removed > 0:
            self.data['work_orders'] = [orders[i] for i in range(len(orders)) if i in keep_indices]
        return removed

    def _reap_expired_work_orders_unlocked(self, now_ts: float | None = None) -> bool:
        now = float(time.time() if now_ts is None else now_ts)
        changed = False
        for order in self.data.get('work_orders') or ():
            if order.get('status') == 'claimed' and order.get('expires_at') is not None:
                if now >= float(order['expires_at']):
                    old_crafter = str(order.get('crafter') or '').lower()
                    if old_crafter and isinstance(self.sessions.get(old_crafter), dict):
                        if self.sessions[old_crafter].get('work_order_id') == order.get('order_id'):
                            self.sessions.pop(old_crafter, None)
                    order['status'] = 'open'
                    order['crafter'] = None
                    order['claimed_at'] = None
                    order['expires_at'] = None
                    changed = True
        if self.prune_terminal_records_unlocked(now) > 0:
            changed = True
        return changed

    def post_work_order(
        self,
        daemon,
        guest_entry: dict | None,
        pname: str,
        frame_key: str,
        catalyst_id: str,
        fee: int,
        *,
        essence_id: str | None = None,
        feat_key: str | None = None,
        cosmetic_id: str | None = None,
        custom_name: str | None = None,
        now_ts: float | None = None,
        implant_level: int = 1,
        augment_modules: list | None = None,
        wearer_level: int = 12,
        k2_available: bool = True,
        gadget_id: str | None = None,
    ) -> tuple[bool, str, dict | None]:
        fkey = str(frame_key or '').strip().lower()
        frame = CHASSIS_FRAMES.get(fkey)
        if frame is None:
            return False, f"{pname}: unknown chassis frame '{frame_key}'.", None
        gkey = ''
        if fkey == 'gadget':
            gkey = str(gadget_id or 'overload').strip().lower()
            gmeta = GADGET_CATALOG.get(gkey)
            if gmeta is None or int(gmeta.get('phase') or 1) != 1:
                return False, f"{pname}: invalid or inactive gadget '{gadget_id}'.", None
        imp_lvl = int(implant_level or 1)
        imp_mods: list = []
        if fkey == 'implant':
            if imp_lvl == 1 and str(cosmetic_id or '').strip().lower() in ('mk2', 'mk3'):
                imp_lvl = 2 if str(cosmetic_id).strip().lower() == 'mk2' else 3
            if imp_lvl not in IMPLANT_TIER_BASES:
                return False, f"{pname}: invalid implant level '{implant_level}' (expected 1, 2, or 3).", None
            imp_mods = list(augment_modules) if augment_modules is not None else [{'id': 'skill_chip', 'skill': 'treat_injury'}]
            ok_imp, err_imp, _ip, _iflags = build_implant_properties(
                imp_mods,
                level=wearer_level,
                implant_level=imp_lvl,
                k2_available=k2_available,
            )
            if not ok_imp:
                return False, f'{pname}: {err_imp}', None
            if not cosmetic_id:
                cosmetic_id = IMPLANT_TIER_BASES[imp_lvl]['cosmetic_id']
        ok_cos, err_cos, cos_meta = resolve_cosmetic_variant(fkey, cosmetic_id)
        if not ok_cos or cos_meta is None:
            return False, f'{pname}: {err_cos}', None
        cat = str(catalyst_id or '').strip().lower()
        cat_spec = RAID_CATALYSTS.get(cat)
        if cat_spec is None:
            return False, f"{pname}: unknown BoP Raid Catalyst '{catalyst_id}'.", None
        if fkey not in (cat_spec.get('families') or ()):
            return False, f"{pname}: {cat_spec['name']} cannot be used on '{fkey}' ({', '.join(cat_spec['families'])}).", None
        try:
            fee_amt = int(fee)
        except (TypeError, ValueError):
            return False, f"{pname}: commission fee must be an integer ({WORK_ORDER_MIN_FEE}..{WORK_ORDER_MAX_FEE}).", None
        if fee_amt < WORK_ORDER_MIN_FEE or fee_amt > WORK_ORDER_MAX_FEE:
            return False, f"{pname}: commission fee must be {WORK_ORDER_MIN_FEE}..{WORK_ORDER_MAX_FEE} cr.", None

        ess = (essence_id or '').strip().lower() or None
        if ess and ess not in AUGMENT_ESSENCES:
            return False, f"{pname}: unknown Augment Essence '{essence_id}'.", None
        fk = (feat_key or '').strip().lower() or None
        if fk and fk not in IMPRINTABLE_FEATS:
            return False, f"{pname}: unknown imprint feat '{feat_key}'.", None

        tref = econ._target_ref(guest_entry, pname)
        ts = float(time.time() if now_ts is None else now_ts)
        with self.lock:
            self._load_unlocked()
            self._reap_expired_work_orders_unlocked(ts)
            rec = self._ensure_crafter_unlocked(pname)
            active_mine = sum(
                1 for o in (self.data.get('work_orders') or ())
                if str(o.get('customer') or '').lower() == pname.lower()
                and o.get('status') in ('open', 'claimed')
            )
            if active_mine >= MAX_OPEN_WORK_ORDERS_PER_PLAYER:
                return False, f"{pname}: max {MAX_OPEN_WORK_ORDERS_PER_PLAYER} active Work Orders reached.", None
            if int(rec['catalysts'].get(cat) or 0) < 1:
                return False, f"{pname}: no BoP {cat_spec['name']} in stock.", None
            if ess and int(rec['essences'].get(ess) or 0) < 1:
                return False, f"{pname}: no {AUGMENT_ESSENCES[ess]['name']} in stock.", None

            if guest_entry is not None and daemon is not None:
                try:
                    credits, _ = econ.inspect_inventory(daemon, guest_entry, pname)
                except RuntimeError as err:
                    return False, f'{pname}: cannot verify credits ({err}).', None
                if credits < fee_amt:
                    return False, f'{pname}: need {fee_amt} cr commission fee (have {credits} cr).', None
                try:
                    daemon._sandbox_op('grant', tref, 0, -fee_amt, '-')
                except RuntimeError as err:
                    return False, f'{pname}: escrow credit debit failed ({err}).', None

            # Lock BoP Catalyst (+ optional essence) into work-order escrow
            rec['catalysts'][cat] = int(rec['catalysts'].get(cat) or 0) - 1
            if ess:
                rec['essences'][ess] = int(rec['essences'].get(ess) or 0) - 1
            oid = self._alloc_order_id_unlocked()
            order = {
                'order_id': oid,
                'customer': pname,
                'frame_key': fkey,
                'frame_name': frame['name'],
                'catalyst_id': cat,
                'essence_id': ess,
                'feat_key': fk,
                'cosmetic_id': cos_meta['cosmetic_id'],
                'implant_level': imp_lvl if fkey == 'implant' else 0,
                'augment_modules': imp_mods if fkey == 'implant' else [],
                'wearer_level': int(wearer_level or 12),
                'k2_available': bool(k2_available),
                'gadget_id': gkey if fkey == 'gadget' else '',
                'custom_name': str(custom_name or '').strip()[:56],
                'fee': fee_amt,
                'status': 'open',
                'crafter': None,
                'created_at': ts,
                'claimed_at': None,
                'expires_at': None,
                'craft_id': None,
            }
            self.data['work_orders'].append(order)
            try:
                self._save_unlocked()
            except Exception as err:
                # Full rollback on save failure
                rec['catalysts'][cat] = int(rec['catalysts'].get(cat) or 0) + 1
                if ess:
                    rec['essences'][ess] = int(rec['essences'].get(ess) or 0) + 1
                self.data['work_orders'] = [o for o in self.data['work_orders'] if o.get('order_id') != oid]
                if guest_entry is not None and daemon is not None:
                    try:
                        daemon._sandbox_op('grant', tref, 0, fee_amt, '-')
                    except RuntimeError:
                        pass
                return False, f'{pname}: failed saving Work Order ({err}).', None

        req_specs = ' / '.join(self._matching_specs_for_frame(fkey) or ['Specialist'])
        return True, (
            f"[WORK ORDER] {pname} posted {oid}: {frame['name']} + {cat_spec['name']} "
            f"({fee_amt} cr fee, requires {req_specs})."
        ), dict(order)

    def cancel_work_order(
        self,
        daemon,
        guest_entry: dict | None,
        pname: str,
        order_id: str,
    ) -> tuple[bool, str]:
        oid = str(order_id or '').strip().lower()
        tref = econ._target_ref(guest_entry, pname)
        with self.lock:
            self._load_unlocked()
            self._reap_expired_work_orders_unlocked()
            order = next((o for o in (self.data.get('work_orders') or ()) if str(o.get('order_id') or '').lower() == oid), None)
            if order is None:
                return False, f"{pname}: Work Order '{order_id}' not found."
            if str(order.get('customer') or '').lower() != pname.lower():
                return False, f"{pname}: only {order['customer']} can cancel {order['order_id']}."
            if order.get('status') != 'open':
                return False, f"{pname}: cannot cancel {order['order_id']} (status={order.get('status')})."

            rec = self._ensure_crafter_unlocked(pname)
            cat = order['catalyst_id']
            ess = order.get('essence_id')
            fee_amt = int(order['fee'])
            rec['catalysts'][cat] = int(rec['catalysts'].get(cat) or 0) + 1
            if ess:
                rec['essences'][ess] = int(rec['essences'].get(ess) or 0) + 1
            order['status'] = 'cancelled'
            order['cancelled_at'] = time.time()

            refunded_live = False
            if guest_entry is not None and daemon is not None:
                try:
                    daemon._sandbox_op('grant', tref, 0, fee_amt, '-')
                    refunded_live = True
                except RuntimeError:
                    refunded_live = False
            if not refunded_live:
                self.data['pending_payouts'][pname.lower()] = int(self.data['pending_payouts'].get(pname.lower()) or 0) + fee_amt
            self._save_unlocked()

        note = f'{fee_amt} cr refunded' if refunded_live or daemon is None else f'{fee_amt} cr queued in payouts'
        return True, f"[WORK ORDER] Cancelled {order['order_id']} — BoP {RAID_CATALYSTS[cat]['name']} & {note}."

    def list_work_orders(
        self,
        frame_key: str | None = None,
        *,
        include_claimed: bool = False,
        now_ts: float | None = None,
    ) -> list[dict]:
        fk = (frame_key or '').strip().lower() or None
        allowed_statuses = ('open', 'claimed') if include_claimed else ('open',)
        with self.lock:
            self._load_unlocked()
            if self._reap_expired_work_orders_unlocked(now_ts):
                self._save_unlocked()
            out = [
                dict(o) for o in (self.data.get('work_orders') or ())
                if o.get('status') in allowed_statuses and (fk is None or o.get('frame_key') == fk)
            ]
        return out

    def claim_work_order(
        self,
        pname: str,
        order_id: str,
        *,
        subcomponent_ids: tuple[str, str, str] | None = None,
        skills: dict[str, int] | None = None,
        seed: int | None = None,
        now_ts: float | None = None,
    ) -> tuple[bool, str, dict | None]:
        oid = str(order_id or '').strip().lower()
        ts = float(time.time() if now_ts is None else now_ts)
        with self.lock:
            self._load_unlocked()
            self._reap_expired_work_orders_unlocked(ts)
            if pname.lower() in self.sessions:
                return False, f'{pname}: finish or abort active synthesis before claiming another Work Order.', None
            order = next((o for o in (self.data.get('work_orders') or ()) if str(o.get('order_id') or '').lower() == oid), None)
            if order is None:
                return False, f"{pname}: Work Order '{order_id}' not found.", None
            if order.get('status') != 'open':
                return False, f"{pname}: Work Order {order['order_id']} is not open (status={order.get('status')}).", None
            if str(order.get('customer') or '').lower() == pname.lower():
                return False, f"{pname}: cannot claim your own BoP Work Order {order['order_id']}.", None

            fkey = order['frame_key']
            frame = CHASSIS_FRAMES[fkey]
            rec = self._ensure_crafter_unlocked(pname)
            if not self.has_specialization_for_frame(rec.get('specializations') or (), fkey):
                req_specs = ' or '.join(self._matching_specs_for_frame(fkey) or ['matching profession'])
                return False, f"{pname}: claiming {order['order_id']} ({frame['name']}) requires {req_specs} specialization.", None

            needed_kinds = frame['parts']
            picked: list[dict] = []
            if subcomponent_ids:
                if len(subcomponent_ids) != 3:
                    return False, f'{pname}: select exactly 3 sub-components.', None
                seen_ids = set()
                for idx, sid in enumerate(subcomponent_ids):
                    if sid in seen_ids:
                        return False, f'{pname}: duplicate sub-component {sid}.', None
                    seen_ids.add(sid)
                    sc = next((s for s in rec['subcomponents'] if s.get('sub_id') == sid), None)
                    if sc is None or sc.get('kind') != needed_kinds[idx]:
                        return False, f"{pname}: slot {idx + 1} requires '{needed_kinds[idx]}' sub-component.", None
                    picked.append(dict(sc))
            else:
                for kind in needed_kinds:
                    matches = sorted(
                        (s for s in rec['subcomponents'] if s.get('kind') == kind),
                        key=lambda s: int(s.get('quality') or 0),
                        reverse=True,
                    )
                    if not matches:
                        return False, f"{pname}: missing sub-component '{SUBCOMPONENT_RECIPES[kind]['name']}'.", None
                    picked.append(dict(matches[0]))

            cat = order['catalyst_id']
            avg_q = int(round(sum(int(sc.get('quality') or 400) for sc in picked) / 3.0))
            avg_stab = int(round(sum(int((sc.get('stats') or {}).get('stability', 500)) for sc in picked) / 3.0))
            variant_bonus = 0
            for vslug in rec.get('schematics') or ():
                vspec = VARIANT_SCHEMATICS.get(vslug)
                if vspec and vspec['family'] == fkey:
                    variant_bonus = max(variant_bonus, int(vspec['bonus_q']))
            avg_q = min(1000, avg_q + int(RAID_CATALYSTS[cat]['quality_bonus']) + variant_bonus)
            start_stab = min(78, max(36, min(68, 34 + avg_stab // 30)) + 10)
            start_q = min(940, max(250, min(920, int(avg_q * 0.72))) + 80)
            s_seed = int(seed if seed is not None else int(ts * 1000) % 1_000_000)

            order['status'] = 'claimed'
            order['crafter'] = pname
            order['claimed_at'] = ts
            order['expires_at'] = ts + WORK_ORDER_CLAIM_TTL_SEC
            self._save_unlocked()

            sess = {
                'player': pname,
                'work_order_id': order['order_id'],
                'order_customer': order['customer'],
                'order_fee': int(order['fee']),
                'frame_key': fkey,
                'frame_name': frame['name'],
                'sub_ids': [sc['sub_id'] for sc in picked],
                'subcomponents': picked,
                'catalyst_id': cat,
                'essence_id': order.get('essence_id'),
                'feat_key': order.get('feat_key'),
                'cosmetic_id': order.get('cosmetic_id') or '',
                'implant_level': int(order.get('implant_level') or (1 if fkey == 'implant' else 0)),
                'augment_modules': list(order.get('augment_modules') or ()) if fkey == 'implant' else [],
                'wearer_level': int(order.get('wearer_level') or 12),
                'k2_available': bool(order.get('k2_available', True)),
                'gadget_id': str(order.get('gadget_id') or ''),
                'custom_name': str(order.get('custom_name') or '').strip()[:56],
                'skills': dict(skills or {'repair': 5, 'computer_use': 5, 'treat_injury': 4, 'demolitions': 4, 'awareness': 4}),
                'seed': s_seed,
                'turn': 1,
                'max_turns': 8,
                'progress': 0,
                'quality': start_q,
                'stability': start_stab,
                'stabilize_left': 2,
                'condition': build_turn_condition(s_seed, 1),
                'finished': False,
                'outcome': '',
                'corrupt_bonus_applied': False,
                'specialist': True,
                'started_at': round(ts, 2),
                'updated_at': round(ts, 2),
                'last_log': (
                    f"Claimed {order['order_id']} for {order['customer']} ({RAID_CATALYSTS[cat]['name']}, "
                    f"Start Q{start_q}, Stab {start_stab})."
                ),
            }
            self.sessions[pname.lower()] = sess
            return True, sess['last_log'], sess

    def collect_work_order_rewards(
        self,
        daemon,
        guest_entry: dict | None,
        pname: str,
    ) -> tuple[bool, str]:
        pkey = pname.lower()
        tref = econ._target_ref(guest_entry, pname)
        delivered_names: list[str] = []
        paid_credits = 0
        errors: list[str] = []

        with self.lock:
            self._load_unlocked()
            pending_items = list(self.data.get('pending_deliveries', {}).get(pkey) or [])
            payout = int(self.data.get('pending_payouts', {}).get(pkey) or 0)
            if not pending_items and payout <= 0:
                return False, f"{pname}: no pending Work Order items or payouts to collect."

            # Debit & persist BEFORE granting so concurrent calls or mid-grant crashes cannot double-payout.
            if pending_items:
                self.data['pending_deliveries'].pop(pkey, None)
            if payout > 0:
                self.data['pending_payouts'].pop(pkey, None)
            try:
                self._save_unlocked()
            except Exception as err:
                if pending_items:
                    self.data['pending_deliveries'][pkey] = pending_items
                if payout > 0:
                    self.data['pending_payouts'][pkey] = payout
                return False, f"{pname}: failed committing work-order state ({err})."

            remaining_items: list[dict] = []
            for idx, spec in enumerate(pending_items):
                if daemon is not None:
                    b64 = base64.b64encode(json.dumps(spec, separators=(',', ':')).encode('utf-8')).decode('ascii')
                    try:
                        fres = daemon._sandbox_op('forge_item', tref, b64)
                        if isinstance(fres, dict) and fres.get('ok'):
                            delivered_names.append(str(spec.get('name') or spec.get('craft_id') or 'Commission Gear'))
                            continue
                    except RuntimeError as err:
                        errors.append(str(err))
                remaining_items = pending_items[idx:]
                break

            failed_payout = 0
            if payout > 0:
                if guest_entry is not None and daemon is not None:
                    try:
                        daemon._sandbox_op('grant', tref, 0, payout, '-')
                        paid_credits = payout
                    except RuntimeError as err:
                        errors.append(str(err))
                        failed_payout = payout
                else:
                    paid_credits = payout

            if remaining_items or failed_payout > 0:
                if remaining_items:
                    cur_rem = list(self.data.get('pending_deliveries', {}).get(pkey) or [])
                    self.data['pending_deliveries'][pkey] = remaining_items + cur_rem
                if failed_payout > 0:
                    cur_pay = int(self.data.get('pending_payouts', {}).get(pkey) or 0)
                    self.data['pending_payouts'][pkey] = cur_pay + failed_payout
                self._save_unlocked()

        if not delivered_names and paid_credits <= 0:
            if errors:
                return False, f"{pname}: collection failed ({errors[0]})."
            return False, f"{pname}: no pending Work Order items or payouts to collect."
        parts = []
        if delivered_names:
            parts.append(f"received {len(delivered_names)} commissioned item(s): {', '.join(delivered_names)}")
        if paid_credits > 0:
            parts.append(f"collected {paid_credits} cr commission fee")
        return True, f"[WORK ORDER] {pname}: " + ' & '.join(parts) + '.'

    def craft_consumable(
        self,
        daemon,
        guest_entry: dict | None,
        pname: str,
        recipe_key: str,
    ) -> tuple[bool, str, dict | None]:
        rkey = str(recipe_key or '').strip().lower()
        spec = CONSUMABLE_RECIPES.get(rkey)
        if spec is None:
            return False, f"{pname}: unknown consumable recipe '{recipe_key}'.", None

        fee = int(spec['craft_cost'])
        gid = getattr(getattr(daemon, 'zone', None), 'game_id', 'k1') or 'k1'
        resref = spec['k2_resref'] if gid == 'k2' else spec['k1_resref']
        tref = econ._target_ref(guest_entry, pname)

        with self.lock:
            self._load_unlocked()
            rec = self._ensure_crafter_unlocked(pname)
            specs = list(rec.get('specializations') or ())
            if spec.get('biochem_only') and 'biochem' not in specs:
                return False, f"{pname}: '{spec['name']}' (Tier 2) requires Biochem specialization ('!craft spec learn biochem').", None

            chosen_deducts: list[tuple[dict, int]] = []
            stab_sum = 0.0
            total_units = 0
            for fam, need in spec['inputs'].items():
                matching = sorted(
                    (l for l in rec['materials'] if l.get('family') == fam and int(l.get('qty') or 0) > 0),
                    key=lambda l: int((l.get('stats') or {}).get('stability', 500)),
                    reverse=True,
                )
                have = sum(int(l.get('qty') or 0) for l in matching)
                if have < need:
                    return False, f"{pname}: need {need}x {MATERIAL_FAMILIES[fam]['short']} for {spec['name']} (have {have}).", None
                rem = need
                for lot in matching:
                    if rem <= 0:
                        break
                    take = min(int(lot['qty']), rem)
                    chosen_deducts.append((lot, take))
                    stab_sum += float((lot.get('stats') or {}).get('stability', 500)) * take
                    total_units += take
                    rem -= take

            avg_stab = stab_sum / max(1, total_units)
            bonus_qty = 1 if ('biochem' in specs or avg_stab >= 780) else 0
            out_qty = min(int(spec['base_qty']) + 1, int(spec['base_qty']) + bonus_qty)

            prev_materials = [dict(l) for l in rec['materials']]
            if guest_entry is not None and daemon is not None:
                try:
                    credits, _ = econ.inspect_inventory(daemon, guest_entry, pname)
                except RuntimeError as err:
                    return False, f'{pname}: cannot verify wallet ({err}).', None
                if credits < fee:
                    return False, f"{pname}: need {fee} cr to synthesize {spec['name']} (have {credits} cr).", None
                try:
                    daemon._sandbox_op('grant', tref, 0, -fee, '-')
                except RuntimeError as err:
                    return False, f'{pname}: credit deduction failed ({err}).', None

            for lot, take in chosen_deducts:
                lot['qty'] = int(lot['qty']) - take
            rec['materials'] = [l for l in rec['materials'] if int(l.get('qty') or 0) > 0]
            try:
                self._save_unlocked()
            except Exception as err:
                rec['materials'] = prev_materials
                if guest_entry is not None and daemon is not None:
                    try:
                        daemon._sandbox_op('grant', tref, 0, fee, '-')
                    except RuntimeError:
                        pass
                return False, f'{pname}: failed saving consumable state ({err}).', None

            if guest_entry is not None and daemon is not None:
                granted: list = []
                grant_err: str | None = None
                try:
                    gres = daemon._sandbox_op('grant', tref, 0, 0, ','.join([resref] * out_qty))
                    granted = list((gres or {}).get('items') or ())
                    if len(granted) < out_qty:
                        grant_err = f'granted {len(granted)}/{out_qty} units'
                except RuntimeError as err:
                    grant_err = str(err)
                if grant_err is not None:
                    if granted:
                        try:
                            daemon._sandbox_op('take_item', tref, resref, len(granted))
                        except RuntimeError:
                            pass
                    rec['materials'] = prev_materials
                    try:
                        self._save_unlocked()
                    except Exception:
                        pass
                    try:
                        daemon._sandbox_op('grant', tref, 0, fee, '-')
                    except RuntimeError:
                        pass
                    return False, f'{pname}: consumable grant failed ({grant_err}) — credits & materials preserved.', None

        return True, f"[BIOCHEM] {pname} synthesized {out_qty}x {spec['name']} ({resref}) for {fee} cr!", {
            'recipe': rkey,
            'resref': resref,
            'qty': out_qty,
            'craft_cost': fee,
        }

    # -----------------------------------------------------------------------
    # CRAFT-7: Deployable Planetary Extraction Harvesters
    # -----------------------------------------------------------------------

    @staticmethod
    def _merge_lot_list_unlocked(
        lots: list[dict],
        family: str,
        planet: str,
        stats: dict[str, int],
        qty: int,
        *,
        max_lots: int | None = None,
    ) -> tuple[bool, str]:
        fam = str(family or '').strip().lower()
        if fam not in MATERIAL_FAMILIES:
            return False, f"Unknown material family '{family}'."
        amount = max(1, int(qty))
        bucket = _quantized_bucket(stats)
        clean_stats = {a: max(1, min(1000, int(stats.get(a, 500)))) for a in AXES}
        for lot in lots:
            if lot.get('family') == fam and lot.get('planet') == planet and lot.get('bucket') == bucket:
                old_q = max(1, int(lot.get('qty') or 1))
                new_q = old_q + amount
                old_s = lot.get('stats') or clean_stats
                lot['stats'] = {
                    a: max(1, min(1000, int(round((int(old_s.get(a, 500)) * old_q + clean_stats[a] * amount) / new_q))))
                    for a in AXES
                }
                lot['qty'] = new_q
                return True, f"{MATERIAL_FAMILIES[fam]['short']} ({planet} {bucket}) x{new_q}"
        if max_lots is not None and len(lots) >= int(max_lots):
            return False, f'material bag full (max {int(max_lots)} distinct lots).'
        lot_id = f'{fam[:2]}_{planet[:3].lower()}_{bucket}'
        lots.append({
            'lot_id': lot_id,
            'family': fam,
            'planet': planet,
            'bucket': bucket,
            'stats': clean_stats,
            'qty': amount,
        })
        return True, f"{MATERIAL_FAMILIES[fam]['short']} ({planet} Q{sum(clean_stats.values()) // 4}) x{amount}"

    def list_harvesters(self, owner: str | None = None, zone_id: str | None = None) -> list[dict]:
        olow = str(owner or '').strip().lower()
        zlow = str(zone_id or '').strip().lower()
        with self.lock:
            self._load_unlocked()
            out = []
            for h in self.data.get('harvesters') or ():
                if not isinstance(h, dict):
                    continue
                if olow and str(h.get('owner') or '').lower() != olow:
                    continue
                if zlow and str(h.get('zone_id') or '').lower() != zlow:
                    continue
                out.append(dict(h))
            return out

    def buy_harvester_deed(
        self,
        daemon,
        guest_entry: dict | None,
        pname: str,
        qty: int = 1,
    ) -> tuple[bool, str]:
        amount = max(1, min(4, int(qty or 1)))
        v_mult = econ._daemon_price_multiplier(daemon)
        cost = harvester_deed_cost_for(v_mult) * amount
        tref = econ._target_ref(guest_entry, pname)

        if guest_entry is not None and daemon is not None:
            try:
                credits, _ = econ.inspect_inventory(daemon, guest_entry, pname)
            except RuntimeError as err:
                return False, f'{pname}: cannot verify wallet ({err}).'
            if credits < cost:
                return False, f'[HARVESTER] {pname}: need {cost} cr for {amount}x Harvester Deed (have {credits} cr).'
            try:
                daemon._sandbox_op('grant', tref, 0, -cost, '-')
            except RuntimeError as err:
                return False, f'[HARVESTER] {pname}: credit payment failed ({err}).'

        with self.lock:
            self._load_unlocked()
            rec = self._ensure_crafter_unlocked(pname)
            rec['harvester_deeds'] = int(rec.get('harvester_deeds') or 0) + amount
            try:
                self._save_unlocked()
            except Exception as err:
                if guest_entry is not None and daemon is not None:
                    try:
                        daemon._sandbox_op('grant', tref, 0, cost, '-')
                    except RuntimeError:
                        pass
                return False, f'[HARVESTER] {pname}: failed saving Harvester Deed ({err}).'
            held = int(rec['harvester_deeds'])
        return True, f"[HARVESTER] {pname} purchased Harvester Deed x{amount} (-{cost} cr; holding {held})."

    @staticmethod
    def _is_frontier_harvester_zone(daemon) -> tuple[bool, str]:
        zone = getattr(daemon, 'zone', None)
        if zone is None:
            return False, 'No active zone.'
        zid = str(getattr(zone, 'zone_id', '') or '').strip().lower()
        kind = str(getattr(zone, 'kind', '') or '').strip().lower()
        if zid == 'ebon_hawk' or bool(getattr(zone, 'is_safe_zone', False)):
            return False, f"{getattr(zone, 'label', zid)} is a safe sanctuary/ship zone — harvesters deploy only in frontier wilds."
        if kind in ('hub', 'hq', 'sanctuary', 'cantina', 'flashpoint', 'raid'):
            return False, f"{getattr(zone, 'label', zid)} ({kind}) does not permit orbital harvester drops."
        return True, ''

    def deploy_harvester(
        self,
        daemon,
        guest_entry: dict | None,
        pname: str,
        family: str = '',
        *,
        now_ts: float | None = None,
        pos: tuple[float, float, float] | None = None,
    ) -> tuple[bool, str, dict | None]:
        ok_z, reason_z = self._is_frontier_harvester_zone(daemon)
        if not ok_z:
            return False, f"[HARVESTER] {pname}: {reason_z}", None

        ts = float(time.time() if now_ts is None else now_ts)
        zone = daemon.zone
        zid = str(zone.zone_id).strip().lower()
        planet = str(getattr(zone, 'planet', 'Dantooine') or 'Dantooine')
        valid_fams = FRONTIER_HARVEST_ZONES.get(zid) or ('ore', 'crystal')
        req_fam = str(family or '').strip().lower()
        if not req_fam:
            req_fam = valid_fams[0]
        if req_fam not in valid_fams:
            return (
                False,
                f"[HARVESTER] {pname}: '{req_fam}' veins are absent in {zone.label}. Valid here: {', '.join(valid_fams)}.",
                None,
            )

        gpos = pos or ((guest_entry or {}).get('guest') or {}).get('position') or (getattr(daemon, 'districts', None) or {}).get('hub_plaza') or (0.0, 0.0, 0.0)
        bx, by = float(gpos[0]), float(gpos[1])
        bz = float(gpos[2]) if len(gpos) >= 3 else 0.0

        avoid_pts: list[tuple[float, float]] = []
        for dpt in (getattr(daemon, 'districts', None) or {}).values():
            if isinstance(dpt, (list, tuple)) and len(dpt) >= 2:
                avoid_pts.append((float(dpt[0]), float(dpt[1])))
        for trec in (getattr(daemon, 'terminals', None) or {}).values():
            tpos = trec.get('pos') if isinstance(trec, dict) else None
            if isinstance(tpos, (list, tuple)) and len(tpos) >= 2:
                avoid_pts.append((float(tpos[0]), float(tpos[1])))

        with self.lock:
            self._load_unlocked()
            rec = self._ensure_crafter_unlocked(pname)
            if int(rec.get('harvester_deeds') or 0) < 1:
                return False, f"[HARVESTER] {pname}: no Harvester Deeds held. Buy one first with '!harvester buy'.", None

            harvs = self.data['harvesters']
            owned = [h for h in harvs if str(h.get('owner') or '').lower() == pname.lower()]
            if len(owned) >= MAX_HARVESTERS_PER_ACCOUNT:
                return False, f"[HARVESTER] {pname}: account cap reached ({len(owned)}/{MAX_HARVESTERS_PER_ACCOUNT} active harvesters).", None
            in_shard = [h for h in harvs if str(h.get('zone_id') or '').lower() == zid]
            if len(in_shard) >= MAX_HARVESTERS_PER_SHARD:
                return False, f"[HARVESTER] {zone.label}: shard cap reached ({len(in_shard)}/{MAX_HARVESTERS_PER_SHARD} harvesters).", None

            for h in in_shard:
                hpos = h.get('pos')
                if isinstance(hpos, (list, tuple)) and len(hpos) >= 2:
                    avoid_pts.append((float(hpos[0]), float(hpos[1])))

            chosen_pos = None
            candidates = (
                ((0.0, 0.0),)
                if pos is not None
                else ((1.8, 1.4), (-2.2, 1.8), (2.6, -2.0), (-2.6, -2.2), (3.8, 0.2), (0.2, 3.8), (-3.8, 0.2))
            )
            for dx, dy in candidates:
                cand = (bx + dx, by + dy, bz)
                if hasattr(daemon, '_safe_point') and pos is None:
                    cand = daemon._safe_point(cand, clearance=1.2)
                if all(math.hypot(float(cand[0]) - ax, float(cand[1]) - ay) >= HARVESTER_MIN_SEPARATION_M for ax, ay in avoid_pts):
                    chosen_pos = [round(float(cand[0]), 2), round(float(cand[1]), 2), round(float(cand[2]), 2)]
                    break
            if chosen_pos is None:
                return False, f"[HARVESTER] {pname}: placement blocked (too close to doorway/terminal or another harvester).", None

            rec['harvester_deeds'] = int(rec['harvester_deeds']) - 1
            hid = self._alloc_harvester_id_unlocked()
            hrec = {
                'harvester_id': hid,
                'owner': pname,
                'zone_id': zid,
                'planet': planet,
                'family': req_fam,
                'pos': chosen_pos,
                'fuel_cycles_left': 1,
                'deployed_at': ts,
                'last_cycle_at': ts,
                'dry_since': 0.0,
                'hopper': [],
                'obj_id': 0,
            }
            harvs.append(hrec)
            self._save_unlocked()

        sync_zone_harvesters(daemon)
        return (
            True,
            f"[HARVESTER] {pname} deployed {MATERIAL_FAMILIES[req_fam]['short']} Extractor [{hid}] on {planet} "
            f"(1 starter cycle loaded; use '!harvester fuel {hid}' for +{HARVESTER_FUEL_CYCLES} cycles).",
            dict(hrec),
        )

    def fuel_harvester(
        self,
        daemon,
        guest_entry: dict | None,
        pname: str,
        harvester_id: str = '',
        *,
        use_techparts: bool = False,
        now_ts: float | None = None,
    ) -> tuple[bool, str]:
        ts = float(time.time() if now_ts is None else now_ts)
        v_mult = econ._daemon_price_multiplier(daemon)
        cost = harvester_fuel_cost_for(v_mult, use_techparts=bool(use_techparts))
        tref = econ._target_ref(guest_entry, pname)

        with self.lock:
            self._load_unlocked()
            hq = str(harvester_id or '').strip().lower()
            target = next(
                (h for h in self.data['harvesters'] if (not hq or str(h.get('harvester_id') or '').lower() == hq) and str(h.get('owner') or '').lower() == pname.lower()),
                None,
            )
            if target is None:
                other = next((h for h in self.data['harvesters'] if hq and str(h.get('harvester_id') or '').lower() == hq), None)
                if other is not None:
                    return False, f"[HARVESTER] {pname}: rig {other['harvester_id']} belongs to {other['owner']}."
                return False, f"[HARVESTER] {pname}: no matching active harvester found."

            rec = self._ensure_crafter_unlocked(pname)
            prev_materials = json.loads(json.dumps(rec['materials']))
            if use_techparts:
                slot = next((l for l in rec['materials'] if l.get('family') == 'techparts' and int(l.get('qty') or 0) > 0), None)
                if slot is None:
                    return False, f"[HARVESTER] {pname}: need 1x Precision Tech Parts in crafting bag for Tech discount refuel."
                slot['qty'] = int(slot['qty']) - 1
                rec['materials'] = [l for l in rec['materials'] if int(l.get('qty') or 0) > 0]

            if guest_entry is not None and daemon is not None:
                try:
                    credits, _ = econ.inspect_inventory(daemon, guest_entry, pname)
                except RuntimeError as err:
                    rec['materials'] = prev_materials
                    return False, f'{pname}: cannot verify wallet ({err}).'
                if credits < cost:
                    rec['materials'] = prev_materials
                    return False, f"[HARVESTER] {pname}: need {cost} cr to refuel {target['harvester_id']} (have {credits} cr)."
                try:
                    daemon._sandbox_op('grant', tref, 0, -cost, '-')
                except RuntimeError as err:
                    rec['materials'] = prev_materials
                    return False, f"[HARVESTER] {pname}: fuel payment failed ({err})."

            target['fuel_cycles_left'] = int(target.get('fuel_cycles_left') or 0) + HARVESTER_FUEL_CYCLES
            if not target.get('last_cycle_at') or float(target.get('dry_since') or 0.0) > 0.0:
                target['last_cycle_at'] = ts
            target['dry_since'] = 0.0
            try:
                self._save_unlocked()
            except Exception as err:
                rec['materials'] = prev_materials
                if guest_entry is not None and daemon is not None:
                    try:
                        daemon._sandbox_op('grant', tref, 0, cost, '-')
                    except RuntimeError:
                        pass
                return False, f"[HARVESTER] {pname}: failed saving fuel state ({err})."
            cycles_now = int(target['fuel_cycles_left'])
            hid = target['harvester_id']
        return True, f"[HARVESTER] {pname} refueled {hid} (+{HARVESTER_FUEL_CYCLES} cycles -> {cycles_now} total, -{cost} cr)."

    @staticmethod
    def _despawn_harvester_object(daemon, hrec: dict) -> None:
        hid = str(hrec.get('harvester_id') or '')
        zh = getattr(daemon, 'zone_harvesters', None)
        if isinstance(zh, dict):
            zh.pop(hid, None)
        terms = getattr(daemon, 'terminals', None)
        if isinstance(terms, dict):
            terms.pop(f'craft_harv_{hid}', None)
        oid = int(hrec.get('obj_id') or 0)
        if oid > 0 and daemon is not None and hasattr(daemon, '_sandbox_op'):
            try:
                daemon._sandbox_op('remove_object', oid)
            except RuntimeError:
                pass

    def step_harvesters(
        self,
        daemon,
        *,
        now_ts: float | None = None,
        reap_grace_sec: float = HARVESTER_DRY_REAP_SEC,
    ) -> list[str]:
        ts = float(time.time() if now_ts is None else now_ts)
        zid = str(getattr(getattr(daemon, 'zone', None), 'zone_id', '') or '').strip().lower()
        cmgr = getattr(daemon, 'conquest_mgr', None)
        gmode = getattr(getattr(daemon, 'config', None), 'galaxy_mode', 'k1') or 'k1'
        zone_owner = ''
        if cmgr is not None and zid and conquest_mod.is_contestable_zone(zid, gmode)[0]:
            snap = cmgr.get_territory(zid) or {}
            zone_owner = str(snap.get('owner') or '').strip().lower()

        messages: list[str] = []
        reaped: list[dict] = []
        changed = False

        with self.lock:
            self._load_unlocked()
            kept = []
            for h in self.data['harvesters']:
                if zid and str(h.get('zone_id') or '').lower() != zid:
                    kept.append(h)
                    continue
                owner = str(h.get('owner') or '')
                planet = str(h.get('planet') or 'Dantooine')
                fam = str(h.get('family') or 'ore')
                hopper = h.setdefault('hopper', [])
                cycles_left = int(h.get('fuel_cycles_left') or 0)
                last_at = float(h.get('last_cycle_at') or ts)

                yield_qty = HARVESTER_BASE_YIELD
                if zone_owner and hasattr(daemon, '_ensure_player'):
                    prec_o = daemon._ensure_player(owner, refresh_from_disk=True)
                    pfid = conquest_mod.player_primary_faction(prec_o)
                    if pfid == zone_owner and factions_mod.censure_record(prec_o, pfid).get('status') not in ('probation', 'excommunicated'):
                        yield_qty = 2

                while cycles_left > 0 and (ts - last_at) >= HARVESTER_CYCLE_SEC:
                    in_hopper = sum(int(l.get('qty') or 0) for l in hopper)
                    if in_hopper >= HARVESTER_HOPPER_CAP:
                        break
                    gain = min(yield_qty, HARVESTER_HOPPER_CAP - in_hopper)
                    cycle_ts = last_at + HARVESTER_CYCLE_SEC
                    epoch = current_epoch_index(now_ts=cycle_ts)
                    stats = roll_planet_survey(self.server_seed, planet, epoch)
                    self._merge_lot_list_unlocked(hopper, fam, planet, stats, gain)
                    cycles_left -= 1
                    last_at = cycle_ts
                    h['fuel_cycles_left'] = cycles_left
                    h['last_cycle_at'] = last_at
                    changed = True

                if cycles_left <= 0 and daemon is not None and hasattr(daemon, '_ensure_player'):
                    from . import mmo_ship_fleet as fleet_mod
                    refueled, fuel_spent = fleet_mod.try_orbital_refuel_harvester(daemon, owner, planet)
                    if refueled:
                        cycles_left = int(fleet_mod.ENGINEER_REFUEL_CYCLES)
                        h['fuel_cycles_left'] = cycles_left
                        h['dry_since'] = 0.0
                        h['last_cycle_at'] = ts
                        changed = True
                        messages.append(
                            f"[ORBITAL ENGINEER] {owner}'s shipboard Engineer refueled {h['harvester_id']} (+{cycles_left} cycles, -{fuel_spent} cr escrow)."
                        )

                if cycles_left <= 0:
                    dry_at = float(h.get('dry_since') or 0.0)
                    if dry_at <= 0.0:
                        h['dry_since'] = ts
                        changed = True
                        messages.append(
                            f"[HARVESTER] {owner}'s rig {h['harvester_id']} ran dry and halted — refuel or collect before auto-reap."
                        )
                        kept.append(h)
                    elif (ts - dry_at) >= float(reap_grace_sec):
                        crafter = self._ensure_crafter_unlocked(owner)
                        crafter['harvester_deeds'] = int(crafter.get('harvester_deeds') or 0) + 1
                        vault = self.data['harvester_vault'].setdefault(owner.lower(), [])
                        moved_u = 0
                        for lot in hopper:
                            self._merge_lot_list_unlocked(vault, lot['family'], lot['planet'], lot['stats'], int(lot.get('qty') or 1))
                            moved_u += int(lot.get('qty') or 1)
                        reaped.append(h)
                        changed = True
                        messages.append(
                            f"[HARVESTER REAPED] {owner}'s {h['harvester_id']} returned deed + {moved_u} stored units safely to Vault."
                        )
                    else:
                        kept.append(h)
                else:
                    kept.append(h)

            if changed:
                self.data['harvesters'] = kept
                self._save_unlocked()

        for rh in reaped:
            self._despawn_harvester_object(daemon, rh)
        return messages

    def collect_harvester(self, daemon, pname: str, harvester_id: str = '') -> tuple[bool, str]:
        hq = str(harvester_id or '').strip().lower()
        pkey = str(pname or '').strip().lower()
        with self.lock:
            self._load_unlocked()
            rec = self._ensure_crafter_unlocked(pname)
            if hq:
                targets = [h for h in self.data['harvesters'] if str(h.get('harvester_id') or '').lower() == hq]
                if not targets:
                    return False, f"[HARVESTER] {pname}: harvester '{harvester_id}' not found."
                if str(targets[0].get('owner') or '').lower() != pkey:
                    return False, f"[HARVESTER] {pname}: rig {targets[0]['harvester_id']} belongs to {targets[0]['owner']}."
            else:
                targets = [h for h in self.data['harvesters'] if str(h.get('owner') or '').lower() == pkey]

            moved_total = 0
            blocked_lots = 0
            for h in targets:
                rem = []
                for lot in h.get('hopper') or ():
                    ok_m, _ = self._merge_lot_list_unlocked(
                        rec['materials'], lot['family'], lot['planet'], lot['stats'], int(lot.get('qty') or 1), max_lots=MAX_MATERIAL_LOTS,
                    )
                    if ok_m:
                        moved_total += int(lot.get('qty') or 1)
                    else:
                        rem.append(lot)
                        blocked_lots += 1
                h['hopper'] = rem

            if not hq and pkey in self.data['harvester_vault']:
                rem_v = []
                for lot in self.data['harvester_vault'].get(pkey) or ():
                    ok_v, _ = self._merge_lot_list_unlocked(
                        rec['materials'], lot['family'], lot['planet'], lot['stats'], int(lot.get('qty') or 1), max_lots=MAX_MATERIAL_LOTS,
                    )
                    if ok_v:
                        moved_total += int(lot.get('qty') or 1)
                    else:
                        rem_v.append(lot)
                        blocked_lots += 1
                if rem_v:
                    self.data['harvester_vault'][pkey] = rem_v
                else:
                    self.data['harvester_vault'].pop(pkey, None)

            if moved_total == 0 and blocked_lots == 0:
                return False, f"[HARVESTER] {pname}: no extracted lots ready to collect yet."
            self._save_unlocked()

        if blocked_lots > 0 and moved_total == 0:
            return False, f"[HARVESTER] {pname}: crafting bag full ({MAX_MATERIAL_LOTS} lots max) — stored resources preserved safely."
        extra = f' ({blocked_lots} overflow lots kept safe in hopper)' if blocked_lots else ''
        return True, f"[HARVESTER] {pname} collected {moved_total} extracted units into crafting bag{extra}!"

    def pack_harvester(self, daemon, pname: str, harvester_id: str = '') -> tuple[bool, str]:
        hq = str(harvester_id or '').strip().lower()
        pkey = str(pname or '').strip().lower()
        removed = None
        preserved_overflow = 0
        collected = 0
        with self.lock:
            self._load_unlocked()
            for idx, h in enumerate(self.data['harvesters']):
                if (not hq or str(h.get('harvester_id') or '').lower() == hq) and str(h.get('owner') or '').lower() == pkey:
                    removed = self.data['harvesters'].pop(idx)
                    break
            if removed is None:
                other = next((h for h in self.data['harvesters'] if hq and str(h.get('harvester_id') or '').lower() == hq), None)
                if other is not None:
                    return False, f"[HARVESTER] {pname}: rig {other['harvester_id']} belongs to {other['owner']}."
                return False, f"[HARVESTER] {pname}: no matching active harvester to pack."

            rec = self._ensure_crafter_unlocked(pname)
            rec['harvester_deeds'] = int(rec.get('harvester_deeds') or 0) + 1
            vault = self.data['harvester_vault'].setdefault(pkey, [])
            for lot in removed.get('hopper') or ():
                q = int(lot.get('qty') or 1)
                ok_m, _ = self._merge_lot_list_unlocked(
                    rec['materials'], lot['family'], lot['planet'], lot['stats'], q, max_lots=MAX_MATERIAL_LOTS,
                )
                if ok_m:
                    collected += q
                else:
                    self._merge_lot_list_unlocked(vault, lot['family'], lot['planet'], lot['stats'], q)
                    preserved_overflow += q
            self._save_unlocked()

        self._despawn_harvester_object(daemon, removed)
        note = ''
        if collected:
            note += f' +{collected} units bagged'
        if preserved_overflow:
            note += f' +{preserved_overflow} units vaulted'
        return True, f"[HARVESTER PACKED] {pname} reclaimed {removed['harvester_id']} deed ({note.strip() or 'hopper empty'})."

    # -----------------------------------------------------------------------
    # GEAR-3: Keyed Gear (`gear_attune`) Slot Budgets & Short-Rest Keying
    # -----------------------------------------------------------------------

    def _live_craft_ids_for_player(self, daemon, guest_entry: dict | None, pname: str) -> set[str] | None:
        if daemon is None or guest_entry is None:
            return None
        try:
            _, inv_items = econ.inspect_inventory(daemon, guest_entry, pname)
            return {
                str(it.get('craftId') or '').strip()
                for it in (inv_items or ())
                if str(it.get('craftId') or '').strip()
            }
        except Exception:
            return None

    def _owned_keyable_ledger_items_unlocked(
        self,
        pname: str,
        live_cids: set[str] | None = None,
    ) -> list[dict]:
        pkey = str(pname or '').strip().lower()
        out = []
        for cid, led in (self.data.get('crafted_ledger') or {}).items():
            if not isinstance(led, dict):
                continue
            if str(led.get('owner') or '').strip().lower() != pkey:
                continue
            if live_cids is not None and str(cid) not in live_cids:
                continue
            flags = int(led.get('flags') or 0)
            req = bool(led.get('requires_attunement') or (flags & CRAFT_FLAG_REQUIRES_ATTUNEMENT))
            if req:
                out.append(led)
        return out

    @staticmethod
    def _ledger_attune_cost(led: dict) -> int:
        if led.get('attune_cost') is not None:
            return max(1, int(led.get('attune_cost') or 1))
        return gear_attune_cost(
            tier=str(led.get('tier') or 'Standard'),
            quality=int(led.get('quality') or 0),
            catalyst_id=led.get('catalyst_id') or None,
            is_raid_unique=bool(led.get('is_raid_unique')),
        )

    def player_gear_attune_summary(self, daemon, guest_entry: dict | None, pname: str) -> dict:
        enabled = gear_attune_enabled(daemon)
        lvl = (
            daemon._effective_level(guest_entry)
            if (daemon is not None and guest_entry is not None and hasattr(daemon, '_effective_level'))
            else 1
        )
        cap = gear_attune_slots(lvl)
        live_cids = self._live_craft_ids_for_player(daemon, guest_entry, pname)
        with self.lock:
            self._load_unlocked()
            items = [dict(led) for led in self._owned_keyable_ledger_items_unlocked(pname, live_cids)]
        pkey = str(pname or '').strip().lower()
        used = 0
        attuned_ids: list[str] = []
        pending_ids: list[str] = []
        for led in items:
            cost = self._ledger_attune_cost(led)
            flags = int(led.get('flags') or 0)
            is_att = bool((led.get('attuned') or (flags & CRAFT_FLAG_ATTUNED)) and str(led.get('attuned_by') or pname).lower() == pkey)
            is_pend = bool(str(led.get('pending_attune_by') or '').strip().lower() == pkey)
            if is_att:
                used += cost
                attuned_ids.append(str(led['craft_id']))
            elif is_pend:
                used += cost
                pending_ids.append(str(led['craft_id']))
        return {
            'enabled': enabled,
            'level': lvl,
            'cap': cap,
            'used': used,
            'attuned_ids': attuned_ids,
            'pending_ids': pending_ids,
            'items': items,
        }

    def queue_gear_attune(
        self,
        daemon,
        guest_entry: dict | None,
        pname: str,
        craft_id: str,
        *,
        guest_origin: bool = False,
    ) -> tuple[bool, str]:
        if guest_origin:
            return False, f"[KEYED] {pname}: guests cannot directly modify keyed gear slots."
        if not gear_attune_enabled(daemon):
            return False, f"[KEYED] {pname}: Keyed Gear rule is currently disabled on this server."
        cid = str(craft_id or '').strip()
        if not cid:
            return False, f"[KEYED] {pname}: specify a valid forged item craft_id."
        live_cids = self._live_craft_ids_for_player(daemon, guest_entry, pname)
        lvl = (
            daemon._effective_level(guest_entry)
            if (daemon is not None and guest_entry is not None and hasattr(daemon, '_effective_level'))
            else 1
        )
        cap = gear_attune_slots(lvl)
        pkey = str(pname or '').strip().lower()
        with self.lock:
            self._load_unlocked()
            led = (self.data.get('crafted_ledger') or {}).get(cid)
            if not isinstance(led, dict):
                return False, f"[KEYED] {pname}: unknown or non-forged item '{cid}'."
            if str(led.get('owner') or '').strip().lower() != pkey:
                return False, f"[KEYED] {pname}: item '{cid}' belongs to another player."
            if live_cids is not None and cid not in live_cids:
                return False, f"[KEYED] {pname}: item '{led.get('name', cid)}' is not in your inventory or equipped gear."
            flags = int(led.get('flags') or 0)
            req = bool(led.get('requires_attunement') or (flags & CRAFT_FLAG_REQUIRES_ATTUNEMENT))
            if not req:
                return False, f"[KEYED] {pname}: '{led.get('name', cid)}' works at full power without keying."
            if led.get('attuned') or (flags & CRAFT_FLAG_ATTUNED):
                return False, f"[KEYED] {pname}: '{led.get('name', cid)}' is already keyed."
            if str(led.get('pending_attune_by') or '').strip().lower() == pkey:
                return False, f"[KEYED] {pname}: '{led.get('name', cid)}' is already queued for your next short rest."

            owned = self._owned_keyable_ledger_items_unlocked(pname, live_cids)
            used = sum(
                self._ledger_attune_cost(row)
                for row in owned
                if (row.get('attuned') or (int(row.get('flags') or 0) & CRAFT_FLAG_ATTUNED))
                or str(row.get('pending_attune_by') or '').strip().lower() == pkey
            )
            cost = self._ledger_attune_cost(led)
            if (used + cost) > cap:
                return (
                    False,
                    f"[KEYED] {pname}: no keyed slots left ({used}/{cap} keyed, '{led.get('name', cid)}' needs {cost}).",
                )
            led['pending_attune_by'] = pname
            self._save_unlocked()
        return (
            True,
            f"[KEYED QUEUED] {pname}: '{led.get('name', cid)}' ({cost} slot{'s' if cost != 1 else ''}) will key at your next short rest (120 s out of combat).",
        )

    def complete_short_rest_attunement(
        self,
        daemon,
        guest_entry: dict | None,
        pname: str,
        *,
        now: float | None = None,
    ) -> tuple[list[str], str]:
        if not gear_attune_enabled(daemon):
            return [], ''
        ts = float(time.time() if now is None else now)
        live_cids = self._live_craft_ids_for_player(daemon, guest_entry, pname)
        lvl = (
            daemon._effective_level(guest_entry)
            if (daemon is not None and guest_entry is not None and hasattr(daemon, '_effective_level'))
            else 1
        )
        cap = gear_attune_slots(lvl)
        pkey = str(pname or '').strip().lower()
        tref = econ._target_ref(guest_entry, pname) if guest_entry is not None else pname

        keyed_now: list[str] = []
        skipped_names: list[str] = []
        with self.lock:
            self._load_unlocked()
            owned = self._owned_keyable_ledger_items_unlocked(pname, live_cids)
            used = sum(
                self._ledger_attune_cost(row)
                for row in owned
                if row.get('attuned') or (int(row.get('flags') or 0) & CRAFT_FLAG_ATTUNED)
            )
            for row in owned:
                if str(row.get('pending_attune_by') or '').strip().lower() != pkey:
                    continue
                cost = self._ledger_attune_cost(row)
                if (used + cost) <= cap:
                    used += cost
                    row['attuned'] = True
                    row['attuned_by'] = pname
                    row['attuned_at'] = ts
                    row['pending_attune_by'] = ''
                    row['flags'] = int(row.get('flags') or 0) | CRAFT_FLAG_ATTUNED
                    if isinstance(row.get('forge_spec'), dict):
                        row['forge_spec']['flags'] = int(row['forge_spec'].get('flags') or 0) | CRAFT_FLAG_ATTUNED
                    keyed_now.append(str(row['craft_id']))
                else:
                    row['pending_attune_by'] = ''
                    skipped_names.append(str(row.get('name') or row['craft_id']))
            if keyed_now or skipped_names:
                self._save_unlocked()

        if daemon is not None and guest_entry is not None:
            for cid in keyed_now:
                try:
                    daemon._sandbox_op('item_attune', tref, cid, 'on')
                except RuntimeError:
                    pass
        if not keyed_now:
            return [], ''
        return keyed_now, f"[KEYED] {pname}: keyed {len(keyed_now)} item(s) after short rest ({used}/{cap} keyed)."

    def unattune_gear(
        self,
        daemon,
        guest_entry: dict | None,
        pname: str,
        craft_id: str,
        *,
        guest_origin: bool = False,
    ) -> tuple[bool, str]:
        if guest_origin:
            return False, f"[KEYED] {pname}: guests cannot directly unkey items."
        cid = str(craft_id or '').strip()
        if not cid:
            return False, f"[KEYED] {pname}: specify a valid forged item craft_id."
        pkey = str(pname or '').strip().lower()
        tref = econ._target_ref(guest_entry, pname) if guest_entry is not None else pname
        item_name = cid
        with self.lock:
            self._load_unlocked()
            led = (self.data.get('crafted_ledger') or {}).get(cid)
            if not isinstance(led, dict):
                return False, f"[KEYED] {pname}: unknown or non-forged item '{cid}'."
            if str(led.get('owner') or '').strip().lower() != pkey:
                return False, f"[KEYED] {pname}: item '{cid}' belongs to another player."
            item_name = str(led.get('name') or cid)
            flags = int(led.get('flags') or 0)
            was_keyed = bool(led.get('attuned') or (flags & CRAFT_FLAG_ATTUNED) or str(led.get('pending_attune_by') or '').strip().lower() == pkey)
            if not was_keyed:
                return False, f"[KEYED] {pname}: '{item_name}' is not currently keyed."
            led['attuned'] = False
            led['attuned_by'] = ''
            led['attuned_at'] = 0.0
            led['pending_attune_by'] = ''
            led['flags'] = flags & ~CRAFT_FLAG_ATTUNED
            if isinstance(led.get('forge_spec'), dict):
                led['forge_spec']['flags'] = int(led['forge_spec'].get('flags') or 0) & ~CRAFT_FLAG_ATTUNED
            self._save_unlocked()

        if daemon is not None and guest_entry is not None:
            try:
                daemon._sandbox_op('item_attune', tref, cid, 'off')
            except RuntimeError:
                pass
        return True, f"[KEYED] {pname}: unkeyed '{item_name}'."

    def clear_item_attunement(self, craft_id: str, *, reason: str = 'transferred') -> bool:
        """Clear keying flags when a forged item changes hands or enters the Galactic Vault."""
        cid = str(craft_id or '').strip()
        if not cid:
            return False
        with self.lock:
            self._load_unlocked()
            led = (self.data.get('crafted_ledger') or {}).get(cid)
            if not isinstance(led, dict):
                return False
            flags = int(led.get('flags') or 0)
            changed = bool(
                led.get('attuned')
                or led.get('attuned_by')
                or led.get('pending_attune_by')
                or (flags & CRAFT_FLAG_ATTUNED)
            )
            led['attuned'] = False
            led['attuned_by'] = ''
            led['attuned_at'] = 0.0
            led['pending_attune_by'] = ''
            led['flags'] = flags & ~CRAFT_FLAG_ATTUNED
            if isinstance(led.get('forge_spec'), dict):
                led['forge_spec']['flags'] = int(led['forge_spec'].get('flags') or 0) & ~CRAFT_FLAG_ATTUNED
            if changed:
                self._save_unlocked()
            return changed

    def enforce_level_cap_after_respec(
        self,
        daemon,
        guest_entry: dict | None,
        pname: str,
        new_level: int = 1,
    ) -> list[str]:
        """Unkey newest keyed items until total slot cost fits `gear_attune_slots(new_level)`."""
        cap = gear_attune_slots(new_level)
        pkey = str(pname or '').strip().lower()
        tref = econ._target_ref(guest_entry, pname) if guest_entry is not None else pname
        unkeyed: list[str] = []
        with self.lock:
            self._load_unlocked()
            owned = self._owned_keyable_ledger_items_unlocked(pname)
            # Clear pending queues first, then unkey newest keyed items until within cap
            for row in owned:
                if str(row.get('pending_attune_by') or '').strip().lower() == pkey:
                    row['pending_attune_by'] = ''
                    unkeyed.append(str(row['craft_id']))
            active = [
                row for row in owned
                if row.get('attuned') or (int(row.get('flags') or 0) & CRAFT_FLAG_ATTUNED)
            ]
            used = sum(self._ledger_attune_cost(row) for row in active)
            if used > cap:
                active.sort(key=lambda r: float(r.get('attuned_at') or 0.0), reverse=True)
                for row in active:
                    if used <= cap:
                        break
                    used -= self._ledger_attune_cost(row)
                    row['attuned'] = False
                    row['attuned_by'] = ''
                    row['attuned_at'] = 0.0
                    row['flags'] = int(row.get('flags') or 0) & ~CRAFT_FLAG_ATTUNED
                    if isinstance(row.get('forge_spec'), dict):
                        row['forge_spec']['flags'] = int(row['forge_spec'].get('flags') or 0) & ~CRAFT_FLAG_ATTUNED
                    cid = str(row['craft_id'])
                    if cid not in unkeyed:
                        unkeyed.append(cid)
            if unkeyed:
                self._save_unlocked()

        if daemon is not None and guest_entry is not None:
            for cid in unkeyed:
                try:
                    daemon._sandbox_op('item_attune', tref, cid, 'off')
                except RuntimeError:
                    pass
        return unkeyed

    # -----------------------------------------------------------------------
    # CRAFT-6: Socket Reforging, Corruption Purifier & Set Synergies
    # -----------------------------------------------------------------------

    def evaluate_player_set_bonuses(self, daemon, guest_entry: dict | None, pname: str) -> dict:
        """Evaluate active 2pc/4pc planetary crafted set synergies for `pname`."""
        inv_items: list[dict] = []
        if daemon is not None and guest_entry is not None:
            try:
                _, inv_items = econ.inspect_inventory(daemon, guest_entry, pname)
            except Exception:
                inv_items = []
        attune_on = gear_attune_enabled(daemon)
        with self.lock:
            self._load_unlocked()
            ledger_snap = {k: dict(v) for k, v in (self.data.get('crafted_ledger') or {}).items() if isinstance(v, dict)}
        return evaluate_crafted_set_bonuses(inv_items, ledger_snap, gear_attunement_enabled=attune_on)

    def _find_ledger_entry_unlocked(self, craft_id: str) -> tuple[str, dict | None]:
        cid = str(craft_id or '').strip()
        ledger = self.data.get('crafted_ledger') or {}
        if cid in ledger and isinstance(ledger[cid], dict):
            return cid, ledger[cid]
        clow = cid.lower()
        for k, v in ledger.items():
            if str(k).lower() == clow and isinstance(v, dict):
                return str(k), v
        return cid, None

    @staticmethod
    def _strip_old_essence_props(
        props: list[dict],
        frame_key: str,
        old_essence_id: str | None,
        *,
        grade_dc: int = 0,
        new_essence_id: str | None = None,
        subcomponents: list[dict] | None = None,
    ) -> list[dict]:
        """Remove previous essence's added props while keeping primary base stats & GEAR-2 ion side effects."""
        old_ess = AUGMENT_ESSENCES.get(str(old_essence_id or '').strip().lower())
        new_ess = AUGMENT_ESSENCES.get(str(new_essence_id or '').strip().lower())
        out = [dict(p) for p in (props or ())]
        if old_ess:
            old_sigs = {
                (str(ep.get('kind') or ''), str(ep.get('subtype') or ''))
                for ep in essence_properties(str(old_essence_id), grade_dc=grade_dc)
            }
            protected_head = 2 if frame_key in ('lightsaber', 'shortsaber', 'vibroblade', 'blaster', 'pistol') else 1
            remaining_sigs = set(old_sigs)
            kept: list[dict] = []
            # Scan tail right-to-left so slotted essence traits peel off without disturbing primary stats
            for idx in range(len(out) - 1, -1, -1):
                p = out[idx]
                sig = (str(p.get('kind') or ''), str(p.get('subtype') or ''))
                if (
                    idx >= protected_head
                    and sig in remaining_sigs
                    and not _is_gear2_ion_side_effect(p)
                    and str(p.get('kind') or '') != 'bonus_feat'
                ):
                    remaining_sigs.remove(sig)
                    continue
                kept.append(p)
            kept.reverse()
            out = kept

        if frame_key in ('lightsaber', 'shortsaber'):
            base_elem = 'energy'
            if subcomponents:
                avg_axes = {}
                for axis in AXES:
                    vals = [int((sc.get('stats') or {}).get(axis, 500)) for sc in subcomponents]
                    avg_axes[axis] = int(round(sum(vals) / len(vals))) if vals else 500
                if avg_axes.get('conductivity', 500) >= 780 and avg_axes.get('resonance', 500) >= 740:
                    base_elem = 'fire'
                elif avg_axes.get('conductivity', 500) >= 760:
                    base_elem = 'ion'
            target_elem = str(new_ess['element']) if (new_ess and new_ess.get('element')) else (
                base_elem if (old_ess and old_ess.get('element')) else ''
            )
            if target_elem:
                for p in out:
                    if str(p.get('kind') or '') == 'damage_bonus':
                        p['subtype'] = target_elem
                        break
        return out

    @staticmethod
    def _cleanse_corrupted_props_fallback(
        props: list[dict],
        *,
        frame_key: str,
        quality: int,
        catalyst_id: str | None,
    ) -> list[dict]:
        """Strip Corrupted drawbacks AND Tier-S Corrupted stats when purifying an entry without subcomponents."""
        cat = RAID_CATALYSTS.get(str(catalyst_id or '').strip())
        if quality >= 910 or (cat and quality >= 830):
            atk_cap = 4
        elif quality >= 720:
            atk_cap = 3
        elif quality >= 550:
            atk_cap = 2
        else:
            atk_cap = 1
        cleaned: list[dict] = []
        for raw_p in (props or ()):
            p = dict(raw_p)
            if _is_gear2_ion_side_effect(p):
                cleaned.append(p)
                continue
            kind = str(p.get('kind') or '').strip().lower()
            sub = str(p.get('subtype') or '').strip().lower()
            if kind in ('decreased_ac', 'decreased_save', 'damage_vulnerability', 'massive_criticals'):
                continue
            if kind == 'ability_bonus' and frame_key in ('armor', 'robe') and sub in ('str', 'wis') and int(p.get('value') or 0) == 3:
                continue
            if kind == 'attack_bonus' and frame_key not in ('armor', 'robe'):
                p['value'] = min(atk_cap, int(p.get('value') or 1))
            if kind == 'damage_bonus' and str(p.get('value') or '') == '2d4':
                p['value'] = '1d8'
            cleaned.append(p)
        return cleaned

    def reforge_crafted_item(
        self,
        daemon,
        guest_entry: dict | None,
        pname: str,
        craft_id: str,
        *,
        mode: str = 'essence',
        new_essence_id: str | None = None,
        salvage_tier: str | None = None,
    ) -> tuple[bool, str, dict | None]:
        """Atomically swap 1 slotted Essence OR purify Corruption using Salvage Core + credits (`CRAFT-6`)."""
        m = str(mode or 'essence').strip().lower()
        if m not in ('essence', 'purify'):
            return False, f"{pname}: unknown reforge mode '{mode}' (expected 'essence' or 'purify').", None
        cid_want = str(craft_id or '').strip()
        if not cid_want:
            return False, f"{pname}: specify the exact craft_id (e.g. 'cr00001') to reforge.", None

        v_mult = econ._daemon_price_multiplier(daemon)
        fee = reforge_cost_for(v_mult, mode=m)
        gid = getattr(getattr(daemon, 'zone', None), 'game_id', 'k1') or 'k1'
        tref = econ._target_ref(guest_entry, pname) if guest_entry is not None else pname

        live_item = None
        if daemon is not None and guest_entry is not None:
            try:
                credits, inv_items = econ.inspect_inventory(daemon, guest_entry, pname)
            except RuntimeError as err:
                return False, f'{pname}: cannot inspect inventory ({err}).', None
            live_item = next(
                (it for it in (inv_items or ()) if str(it.get('craftId') or '').lower() == cid_want.lower()),
                None,
            )
            if live_item is None:
                return False, f"{pname}: crafted item '{cid_want}' is not in your inventory.", None
            if live_item.get('equipped'):
                return False, f"{pname}: unequip '{econ.display_name_for(live_item)}' before reforging.", None
            if credits < fee:
                return False, f"{pname}: reforge requires {fee} cr + 1 Salvage Core (have {credits} cr).", None

        with self.lock:
            self._load_unlocked()
            real_cid, led = self._find_ledger_entry_unlocked(cid_want)
            if led is None:
                return False, f"{pname}: crafted item '{cid_want}' not found in ledger.", None
            if str(led.get('owner') or '').strip().lower() != str(pname or '').strip().lower():
                return False, f"{pname}: '{real_cid}' belongs to another player.", None

            fkey = _infer_frame_key_from_ledger(led)
            if fkey not in CHASSIS_FRAMES:
                return False, f"{pname}: cannot resolve chassis family for '{real_cid}'.", None

            rec = self._ensure_crafter_unlocked(pname)
            if salvage_tier:
                chosen_core = str(salvage_tier).strip().lower()
                if chosen_core not in SALVAGE_CORES:
                    return False, f"{pname}: unknown salvage core '{salvage_tier}'.", None
                if int(rec['salvage_cores'].get(chosen_core) or 0) < 1:
                    return False, f"{pname}: need 1x {SALVAGE_CORES[chosen_core]['name']} (have 0).", None
            else:
                chosen_core = next(
                    (ck for ck in ('salvage_core_t1', 'salvage_core_t2', 'salvage_core_t3') if int(rec['salvage_cores'].get(ck) or 0) > 0),
                    '',
                )
                if not chosen_core:
                    return False, f"{pname}: reforging requires 1x Salvage Core (have 0).", None

            attune_on = gear_attune_enabled(daemon)
            old_flags = int(led.get('flags') or 0)
            old_tier = str(led.get('tier') or 'Standard')
            quality = int(led.get('quality') or 500)
            old_ess = str(led.get('essence_id') or '').strip().lower() or None
            old_grade = str(led.get('crystal_grade') or '').strip()
            old_dc = int(led.get('crystal_dc') or 0)
            cat = str(led.get('catalyst_id') or '').strip() or None
            fk = str(led.get('feat_key') or '').strip() or None
            old_name = str(led.get('name') or CHASSIS_FRAMES[fkey]['name'])
            old_props = [dict(p) for p in (led.get('props') or ())]
            ion_side_effects = [dict(p) for p in old_props if _is_gear2_ion_side_effect(p)]
            dur = (
                int(live_item['durability'])
                if (live_item is not None and live_item.get('durability') is not None)
                else int(led['durability'] if led.get('durability') is not None else 100)
            )
            old_spec = dict(led.get('forge_spec') or {
                'resref': str(led.get('resref') or (CHASSIS_FRAMES[fkey]['k2_resref'] if gid == 'k2' else CHASSIS_FRAMES[fkey]['k1_resref'])),
                'craft_id': real_cid,
                'name': old_name,
                'maker_mark': str(led.get('maker_mark') or ''),
                'durability': dur,
                'flags': old_flags,
                'model_var': int(CHASSIS_FRAMES[fkey].get('model_var', -1)),
                'equip': False,
                'props': [dict(p) for p in old_props],
            })
            new_resref = str(old_spec.get('resref') or led.get('resref') or '').strip().lower()
            new_model_var = int(old_spec.get('model_var') if old_spec.get('model_var') is not None else CHASSIS_FRAMES[fkey].get('model_var', -1))
            ok_pair, err_pair = validate_cosmetic_pair(fkey, new_resref, new_model_var, game_id=gid)
            if not ok_pair:
                return False, f'{pname}: {err_pair}', None

            new_name = old_name
            new_tier = old_tier
            new_ess = old_ess
            new_stability = int(led.get('stability') if led.get('stability') is not None else 15)

            if m == 'purify':
                if not ((old_flags & CRAFT_FLAG_CORRUPTED) or old_tier == 'Corrupted'):
                    return False, f"{pname}: '{old_name}' ({real_cid}) is not Corrupted.", None
                new_stability = max(15, new_stability)
                subs = led.get('subcomponents')
                if isinstance(subs, list) and subs:
                    clean_props, clean_flags, new_tier = derive_forged_properties(
                        frame_key=fkey,
                        quality=quality,
                        stability=15,
                        subcomponents=subs,
                        catalyst_id=cat,
                        essence_id=old_ess,
                        feat_key=fk,
                        gear_attunement_enabled=attune_on,
                        crystal_grade=old_grade,
                        implant_modules=int(led.get('implant_modules') or 0),
                        implant_level=int(led.get('implant_level') or 1),
                        augment_modules=led.get('augment_modules') or None,
                        gadget_id=led.get('gadget_id') or None,
                    )
                    new_flags = (old_flags | clean_flags) & ~CRAFT_FLAG_CORRUPTED
                else:
                    clean_props = self._cleanse_corrupted_props_fallback(
                        old_props, frame_key=fkey, quality=quality, catalyst_id=cat,
                    )
                    new_tier = derive_quality_tier(quality, 15)
                    new_flags = old_flags & ~CRAFT_FLAG_CORRUPTED
                # Always preserve GEAR-2 ion side effects on purify!
                missing_ions = [
                    dict(ion_p) for ion_p in ion_side_effects
                    if not any(
                        str(cp.get('kind') or '') == str(ion_p.get('kind') or '')
                        and str(cp.get('subtype') or '') == str(ion_p.get('subtype') or '')
                        for cp in clean_props
                    )
                ]
                room = max(0, 6 - len(missing_ions))
                new_props = list(clean_props[:room]) + missing_ions
                if old_name.startswith('Corrupted '):
                    new_name = f"{new_tier} {old_name[len('Corrupted '):]}"[:56]
            else:
                ekey = str(new_essence_id or '').strip().lower()
                if not ekey or ekey not in AUGMENT_ESSENCES:
                    return False, f"{pname}: unknown Augment Essence '{new_essence_id}'.", None
                ess_spec = AUGMENT_ESSENCES[ekey]
                if fkey not in ess_spec['families']:
                    return False, f"{pname}: {ess_spec['name']} cannot be slotted into '{fkey}'.", None
                if old_ess and ekey == old_ess:
                    return False, f"{pname}: '{old_name}' already holds {ess_spec['name']}.", None
                if int(rec['essences'].get(ekey) or 0) < 1:
                    return False, f"{pname}: missing {ess_spec['name']} in crafting pouch.", None

                stripped = self._strip_old_essence_props(
                    old_props,
                    fkey,
                    old_ess,
                    grade_dc=old_dc,
                    new_essence_id=ekey,
                    subcomponents=led.get('subcomponents'),
                )
                feat_tail = [p for p in stripped if str(p.get('kind') or '') == 'bonus_feat']
                ion_tail = [p for p in stripped if _is_gear2_ion_side_effect(p)]
                core_props = [
                    p for p in stripped
                    if str(p.get('kind') or '') != 'bonus_feat' and not _is_gear2_ion_side_effect(p)
                ]
                ok_fit, fit_err, to_add = check_essence_fit_cap(
                    core_props,
                    ekey,
                    frame_key=fkey,
                    grade_dc=old_dc,
                    max_props=5,
                )
                if not ok_fit:
                    return False, f'{pname}: {fit_err} - inputs & credits preserved.', None
                combined = list(core_props) + list(to_add) + feat_tail + ion_tail
                if len(combined) > 6:
                    return False, f'{pname}: {ess_spec["name"]} exceeds 6-property engine cap - inputs & credits preserved.', None
                new_props = combined
                new_ess = ekey
                new_flags = old_flags
                if fkey in ('lightsaber', 'shortsaber') and old_grade:
                    expected_auto = _format_graded_saber_with_grade(fkey, old_grade, old_ess)
                    if old_name == expected_auto or old_name == format_graded_saber_name(
                        fkey, old_tier, quality, catalyst_id=cat, essence_id=old_ess
                    ):
                        new_name = _format_graded_saber_with_grade(fkey, old_grade, ekey)

            # GEAR-3: Any reforge or purify clears active keying (`CRAFT_FLAG_ATTUNED`)
            new_flags &= ~CRAFT_FLAG_ATTUNED
            req_att = bool(
                (new_flags & CRAFT_FLAG_REQUIRES_ATTUNEMENT)
                or led.get('requires_attunement')
                or item_requires_gear_attune(
                    gear_attunement_enabled=attune_on,
                    tier=new_tier,
                    quality=quality,
                    props=new_props,
                    frame_key=fkey,
                    catalyst_id=cat,
                    crystal_grade=old_grade,
                    implant_modules=int(led.get('implant_modules') or 0),
                    is_raid_unique=bool(led.get('is_raid_unique')),
                )
            )
            if req_att:
                new_flags |= CRAFT_FLAG_REQUIRES_ATTUNEMENT

            new_spec = {
                'resref': new_resref,
                'craft_id': real_cid,
                'name': new_name,
                'maker_mark': str(led.get('maker_mark') or old_spec.get('maker_mark') or ''),
                'durability': dur,
                'flags': new_flags,
                'model_var': new_model_var,
                'equip': False,
                'props': new_props,
            }

            if daemon is not None and guest_entry is not None:
                try:
                    daemon._sandbox_op('grant', tref, 0, -fee, '-')
                except RuntimeError as err:
                    return False, f'{pname}: reforge fee deduction failed ({err}).', None
                try:
                    tres = daemon._sandbox_op('take_item', tref, new_resref, 1, real_cid)
                    if int((tres or {}).get('removed') or 0) != 1:
                        raise RuntimeError('live item removal returned 0')
                except RuntimeError as err:
                    try:
                        daemon._sandbox_op('grant', tref, 0, fee, '-')
                    except RuntimeError:
                        pass
                    return False, f'{pname}: failed withdrawing {real_cid} for reforge ({err}) - refunded.', None
                b64_new = base64.b64encode(json.dumps(new_spec, separators=(',', ':')).encode('utf-8')).decode('ascii')
                try:
                    fres = daemon._sandbox_op('forge_item', tref, b64_new)
                    if not isinstance(fres, dict) or not fres.get('ok'):
                        raise RuntimeError('forge_item rejected reforged spec')
                except RuntimeError as err:
                    b64_old = base64.b64encode(json.dumps(old_spec, separators=(',', ':')).encode('utf-8')).decode('ascii')
                    try:
                        daemon._sandbox_op('forge_item', tref, b64_old)
                    except RuntimeError:
                        pass
                    try:
                        daemon._sandbox_op('grant', tref, 0, fee, '-')
                    except RuntimeError:
                        pass
                    return False, f'{pname}: reforge aborted ({err}) - original item & credits restored.', None

            # Consume Salvage Core (+ new Essence) and persist updated ledger atomically
            rem_cores = int(rec['salvage_cores'].get(chosen_core) or 0) - 1
            if rem_cores <= 0:
                rec['salvage_cores'].pop(chosen_core, None)
            else:
                rec['salvage_cores'][chosen_core] = rem_cores
            if m == 'essence' and new_ess:
                rem_ess = int(rec['essences'].get(new_ess) or 0) - 1
                if rem_ess <= 0:
                    rec['essences'].pop(new_ess, None)
                else:
                    rec['essences'][new_ess] = rem_ess

            led['frame_key'] = fkey
            led['name'] = new_name
            led['tier'] = new_tier
            led['stability'] = new_stability
            led['flags'] = new_flags
            led['essence_id'] = new_ess or ''
            led['crystal_grade'] = old_grade
            led['crystal_dc'] = old_dc
            led['requires_attunement'] = req_att
            led['attune_cost'] = gear_attune_cost(
                tier=new_tier,
                quality=quality,
                catalyst_id=cat,
                is_raid_unique=bool(led.get('is_raid_unique')),
            )
            led['attuned'] = False
            led['attuned_by'] = ''
            led['attuned_at'] = 0.0
            led['pending_attune_by'] = ''
            led['durability'] = dur
            led['props'] = new_props
            led['forge_spec'] = new_spec
            self._save_unlocked()

        if m == 'purify':
            return True, f"[PURIFIED] {pname} cleansed {new_name} ({real_cid}) -> {new_tier} ({SALVAGE_CORES[chosen_core]['name']} + {fee} cr).", dict(led)
        return True, f"[REFORGED] {pname} recalibrated {new_name} ({real_cid}) with {AUGMENT_ESSENCES[new_ess]['name']} ({fee} cr).", dict(led)

    # -----------------------------------------------------------------------
    # GEAR-2: Workbench Cybernetic Implant Installation (Treat Injury)
    # -----------------------------------------------------------------------

    def attempt_implant_install(
        self,
        daemon,
        guest_entry: dict | None,
        wearer_name: str,
        craft_id: str,
        *,
        installer_name: str | None = None,
        treat_injury: int | None = None,
        d20_roll: int | None = None,
        now_ts: float | None = None,
    ) -> tuple[bool, str, dict]:
        """Execute a workbench d20 + Treat Injury surgical install check for a forged cybernetic implant."""
        ts = float(time.time() if now_ts is None else now_ts)
        cid_want = str(craft_id or '').strip()
        wlow = str(wearer_name or '').strip().lower()
        if not cid_want:
            return False, f"{wearer_name}: specify a valid forged implant craft_id.", {}

        if daemon is not None and guest_entry is not None:
            try:
                _, inv_items = econ.inspect_inventory(daemon, guest_entry, wearer_name)
            except RuntimeError as err:
                return False, f"{wearer_name}: cannot verify inventory ({err}).", {}
            if not any(str(it.get('craftId') or '').lower() == cid_want.lower() for it in (inv_items or ())):
                return False, f"{wearer_name}: implant '{cid_want}' not found in your inventory.", {}

        installer = str(installer_name or wearer_name).strip()
        skill_val = (
            int(treat_injury)
            if treat_injury is not None
            else int(_player_crafting_skills(daemon, installer).get('treat_injury', 5))
        )
        roll_val = max(1, min(20, int(d20_roll) if d20_roll is not None else random.randint(1, 20)))

        with self.lock:
            self._load_unlocked()
            real_cid, led = self._find_ledger_entry_unlocked(cid_want)
            if led is None:
                return False, f"{wearer_name}: implant '{cid_want}' not found.", {}
            if str(led.get('owner') or '').strip().lower() != wlow:
                return False, f"{wearer_name}: '{real_cid}' belongs to another character.", {}
            if _infer_frame_key_from_ledger(led) != 'implant':
                return False, f"{wearer_name}: '{led.get('name', real_cid)}' is not a cybernetic implant.", {}
            if led.get('installed'):
                return False, f"{wearer_name}: '{led.get('name', real_cid)}' is already medically installed.", {'craft_id': real_cid}

            retry_at = float(led.get('install_retry_until') or 0.0)
            if ts < retry_at:
                wait_s = max(1, int(math.ceil(retry_at - ts)))
                return (
                    False,
                    f"[IMPLANT INSTALL] {wearer_name}: surgical recovery cooldown active ({wait_s}s remaining; item preserved).",
                    {'craft_id': real_cid, 'cooldown_remaining': wait_s},
                )

            dc = int(
                led.get('install_dc')
                or implant_install_dc(
                    int(led.get('quality') or 400),
                    str(led.get('tier') or 'Standard'),
                    catalyst_id=led.get('catalyst_id') or None,
                )
            )
            total = roll_val + skill_val
            item_name = str(led.get('name') or real_cid)
            detail = {
                'craft_id': real_cid,
                'wearer': wearer_name,
                'installer': installer,
                'd20': roll_val,
                'treat_injury': skill_val,
                'total': total,
                'dc': dc,
            }
            if total >= dc:
                led['installed'] = True
                led['installed_by'] = installer
                led['install_retry_until'] = 0.0
                self._save_unlocked()
                msg = (
                    f"[IMPLANT INSTALL] {installer} -> {wearer_name} ({item_name}): "
                    f"d20({roll_val}) + Treat Injury({skill_val}) = {total} vs DC {dc} -> INSTALLED!"
                )
                return True, msg, {**detail, 'installed': True}

            led['install_retry_until'] = ts + IMPLANT_INSTALL_RETRY_COOLDOWN_SEC
            self._save_unlocked()
            msg = (
                f"[IMPLANT INSTALL] {installer} -> {wearer_name} ({item_name}): "
                f"d20({roll_val}) + Treat Injury({skill_val}) = {total} vs DC {dc} -> FAILED "
                f"(item kept safely; retry in 10m)."
            )
            return False, msg, {**detail, 'installed': False, 'retry_at': led['install_retry_until']}


# ---------------------------------------------------------------------------
# Live World Synchronization, ModMenuScreen Synthesis UI & Chat Commands
# ---------------------------------------------------------------------------

def _craft_mgr(daemon) -> CraftingManager:
    mgr = getattr(daemon, 'craft_mgr', None)
    if mgr is None:
        mgr = CraftingManager(daemon.server_dir, lock=getattr(daemon, 'shared_players_lock', None))
        daemon.craft_mgr = mgr
    return mgr


def sync_zone_crafting_objects(
    daemon,
    *,
    base_pt,
    walkable_pts: list,
    avoid_pts: list,
) -> None:
    """Spawn Master Workbench in Hub zones and clickable Resource Veins in non-safe frontier/wilds zones."""
    daemon.zone_craft_nodes = {}
    daemon.zone_workbench = None
    if sandbox_mod.is_ship_zone(daemon.zone.zone_id) or daemon.zone.kind in ('flashpoint', 'raid'):
        return

    bx, by, bz = float(base_pt[0]), float(base_pt[1]), float(base_pt[2])
    clean_avoid = [
        (float(p[0]), float(p[1]))
        for p in (avoid_pts or ())
        if isinstance(p, (list, tuple)) and len(p) >= 2
    ]

    # 1. Master Workbench ONLY in hub zones
    if bool(getattr(daemon.zone, 'is_hub', False)):
        wb = daemon._spawn_placeable_terminal(
            PLC_WORKBENCH, 'mmo_workbench', 'craft_bench',
            (bx - 3.0, by + 2.2, bz), 'Master Crafting Workbench', avoid_pts=clean_avoid,
        )
        if wb:
            daemon.zone_workbench = wb
            wpos = wb.get('pos') or (bx - 3.0, by + 2.2, bz)
            clean_avoid.append((float(wpos[0]), float(wpos[1])))

    # 2. Clickable Resource Veins ONLY in non-safe frontier / wilds zones
    if not bool(getattr(daemon.zone, 'is_safe_zone', False)):
        families = FRONTIER_HARVEST_ZONES.get(daemon.zone.zone_id) or ('ore', 'crystal')
        pool = [
            pt for pt in (walkable_pts or ())
            if math.hypot(float(pt[0]) - bx, float(pt[1]) - by) >= 6.0
            and all(math.hypot(float(pt[0]) - ax, float(pt[1]) - ay) >= 2.2 for ax, ay in clean_avoid)
        ]
        for idx, fam in enumerate(families[:3]):
            if idx < len(pool):
                pt = pool[idx]
            else:
                ang = idx * 2.1 + 0.7
                pt = (bx + math.cos(ang) * 7.0, by + math.sin(ang) * 7.0, bz)
            app = PLC_RESOURCE_VEIN_BY_FAMILY.get(fam, PLC_RESOURCE_VEINS[idx % len(PLC_RESOURCE_VEINS)])
            role = f'craft_node_{idx}'
            label = f'{daemon.zone.planet} {MATERIAL_FAMILIES[fam]["short"]} Vein'
            rec = daemon._spawn_placeable_terminal(
                app, f'mmo_vein_{idx}', role, pt, label, avoid_pts=clean_avoid,
            )
            if rec:
                rec['family'] = fam
                rec['harvested_until'] = 0.0
                daemon.zone_craft_nodes[role] = rec
                rpos = rec.get('pos') or pt
                clean_avoid.append((float(rpos[0]), float(rpos[1])))

    # 3. Persisted CRAFT-7 Frontier Harvesters in this zone
    sync_zone_harvesters(daemon)


def sync_zone_harvesters(daemon) -> list[dict]:
    """Spawn clickable placeable objects for deployed `CRAFT-7` harvesters in `daemon.zone`."""
    mgr = _craft_mgr(daemon)
    zid = str(getattr(getattr(daemon, 'zone', None), 'zone_id', '') or '').strip().lower()
    if not zid or not hasattr(daemon, '_spawn_placeable_terminal'):
        return []
    existing = getattr(daemon, 'zone_harvesters', None)
    if not isinstance(existing, dict):
        existing = {}
        daemon.zone_harvesters = existing
    spawned: list[dict] = []
    with mgr.lock:
        mgr._load_unlocked()
        changed = False
        for h in mgr.data.get('harvesters') or ():
            if str(h.get('zone_id') or '').lower() != zid:
                continue
            hid = str(h.get('harvester_id') or '')
            if hid in existing and int(existing[hid].get('id') or 0) > 0:
                continue
            pos = tuple(float(v) for v in (h.get('pos') or (0.0, 0.0, 0.0)))
            role = f'craft_harv_{hid}'
            label = f"{h['owner']}'s {MATERIAL_FAMILIES.get(h['family'], {}).get('short', h['family'])} Extractor ({hid})"
            rec = daemon._spawn_placeable_terminal(PLC_HARVESTER, f'mmo_harv_{hid}', role, pos, label)
            if rec:
                h['obj_id'] = int(rec['id'])
                if isinstance(rec.get('pos'), (list, tuple)) and len(rec['pos']) >= 3:
                    h['pos'] = [round(float(v), 2) for v in rec['pos'][:3]]
                rec['harvester_id'] = hid
                existing[hid] = rec
                spawned.append(rec)
                changed = True
        if changed:
            mgr._save_unlocked()
    return spawned


def open_harvester_menu(daemon, cid: int, pname: str, guest_entry: dict, harvester_id: str) -> bool:
    """Open `ModMenuScreen` status & management controls for a deployed `CRAFT-7` Harvester."""
    mgr = _craft_mgr(daemon)
    hq = str(harvester_id or '').strip().lower()
    with mgr.lock:
        mgr._load_unlocked()
        h = next((row for row in mgr.data.get('harvesters') or () if str(row.get('harvester_id') or '').lower() == hq), None)
    if h is None:
        daemon._say_to_player(pname, guest_entry, f"[HARVESTER] {pname}: rig '{harvester_id}' is no longer deployed.")
        return False
    is_owner = str(h.get('owner') or '').lower() == str(pname or '').lower()
    hopper_u = sum(int(l.get('qty') or 0) for l in (h.get('hopper') or ()))
    v_mult = econ._daemon_price_multiplier(daemon)
    fuel_cr = harvester_fuel_cost_for(v_mult, use_techparts=False)
    tech_cr = harvester_fuel_cost_for(v_mult, use_techparts=True)
    lines = [
        f"Rig: {h['harvester_id']} ({MATERIAL_FAMILIES.get(h['family'], {}).get('short', h['family'])})",
        f"Owner: {h['owner']} | Planet: {h['planet']}",
        f"Fuel Left: {int(h.get('fuel_cycles_left') or 0)} cycles | Hopper: {hopper_u}/{HARVESTER_HOPPER_CAP}",
    ]
    if not is_owner:
        lines.append('Read-only telemetry (owned by another crafter).')
        spec = settings_page._validate_spec({
            'button': 'Harvester',
            'title': settings_page._clip_utf8(f"HARVESTER {h['harvester_id']} ({h['owner'][:14]})", 40),
            'text': settings_page._wrap_desc(lines, width=44).replace('—', '-')[:1990],
            'rows': ['1. Refresh Harvester Telemetry'],
            'back': 'Close',
        })
        return daemon.send_remote_menu(
            int(cid),
            spec,
            [lambda c=int(cid), p=pname, g=guest_entry, hid=h['harvester_id']: open_harvester_menu(daemon, c, p, g, hid)],
        )

    rows = [
        settings_page._clip_utf8(f"1. Collect Hopper ({hopper_u} units)", 62),
        settings_page._clip_utf8(f"2. Refuel +{HARVESTER_FUEL_CYCLES} Cycles ({fuel_cr}cr)", 62),
        settings_page._clip_utf8(f"3. Tech-Parts Refuel ({tech_cr}cr + 1 Tech)", 62),
        '4. Pack Up Harvester (Reclaim Deed)',
        '5. Refresh Rig Telemetry',
    ]
    hid = str(h['harvester_id'])
    spec = settings_page._validate_spec({
        'button': 'Harvester',
        'title': settings_page._clip_utf8(f"EXTRACTOR {hid} // {str(h['planet']).upper()}", 40),
        'text': settings_page._wrap_desc(lines, width=44).replace('—', '-')[:1990],
        'rows': rows,
        'back': 'Close',
    })
    return daemon.send_remote_menu(
        int(cid),
        spec,
        [
            lambda c=int(cid), p=pname, g=guest_entry, i=hid: (
                daemon._say_to_player(p, g, mgr.collect_harvester(daemon, p, i)[1]),
                open_harvester_menu(daemon, c, p, g, i),
            ),
            lambda c=int(cid), p=pname, g=guest_entry, i=hid: (
                daemon._say_to_player(p, g, mgr.fuel_harvester(daemon, g, p, i, use_techparts=False)[1]),
                open_harvester_menu(daemon, c, p, g, i),
            ),
            lambda c=int(cid), p=pname, g=guest_entry, i=hid: (
                daemon._say_to_player(p, g, mgr.fuel_harvester(daemon, g, p, i, use_techparts=True)[1]),
                open_harvester_menu(daemon, c, p, g, i),
            ),
            lambda p=pname, g=guest_entry, i=hid: daemon._say_to_player(p, g, mgr.pack_harvester(daemon, p, i)[1]),
            lambda c=int(cid), p=pname, g=guest_entry, i=hid: open_harvester_menu(daemon, c, p, g, i),
        ],
    )


def handle_harvester_command(daemon, speaker: str, guest_entry: dict, arg: str) -> None:
    mgr = _craft_mgr(daemon)
    parts = str(arg or '').strip().split()
    sub = parts[0].lower() if parts else 'status'
    if sub == 'buy':
        qty = int(parts[1]) if len(parts) >= 2 and parts[1].isdigit() else 1
        _, msg = mgr.buy_harvester_deed(daemon, guest_entry, speaker, qty)
        daemon._say(msg)
        return
    if sub == 'deploy':
        fam = parts[1].lower() if len(parts) >= 2 else ''
        _, msg, _ = mgr.deploy_harvester(daemon, guest_entry, speaker, fam)
        daemon._say(msg)
        return
    if sub == 'fuel':
        hid = parts[1] if len(parts) >= 2 and parts[1].lower() != 'tech' else ''
        use_t = any(p.lower() in ('tech', 'techparts', 'parts') for p in parts[1:])
        _, msg = mgr.fuel_harvester(daemon, guest_entry, speaker, hid, use_techparts=use_t)
        daemon._say(msg)
        return
    if sub == 'collect':
        hid = parts[1] if len(parts) >= 2 else ''
        _, msg = mgr.collect_harvester(daemon, speaker, hid)
        daemon._say(msg)
        return
    if sub == 'pack':
        hid = parts[1] if len(parts) >= 2 else ''
        _, msg = mgr.pack_harvester(daemon, speaker, hid)
        daemon._say(msg)
        return
    with mgr.lock:
        mgr._load_unlocked()
        rec = mgr._ensure_crafter_unlocked(speaker)
        deeds = int(rec.get('harvester_deeds') or 0)
        vault_u = sum(int(l.get('qty') or 0) for l in (mgr.data.get('harvester_vault', {}).get(speaker.lower()) or ()))
        owned = [h for h in mgr.data.get('harvesters') or () if str(h.get('owner') or '').lower() == speaker.lower()]
    desc = ', '.join(
        f"{h['harvester_id']}({h['planet']}/{h['family']}, F:{h['fuel_cycles_left']}, H:{sum(int(l.get('qty') or 0) for l in (h.get('hopper') or ()))})"
        for h in owned
    ) or 'none'
    daemon._say(
        f"[HARVESTER] {speaker} | Deeds: {deeds} | Vault: {vault_u}u | Rigs ({len(owned)}/{MAX_HARVESTERS_PER_ACCOUNT}): {desc}. "
        f"Use '!harvester buy|deploy|fuel|collect|pack'."
    )


def handle_node_harvest(daemon, cid: int, pname: str, guest_entry: dict, role: str, *, now_ts: float | None = None) -> bool:
    nodes = getattr(daemon, 'zone_craft_nodes', None) or {}
    rec = nodes.get(role)
    if not isinstance(rec, dict):
        return False
    ts = float(time.monotonic() if now_ts is None else now_ts)
    cool_until = float(rec.get('harvested_until') or 0.0)
    if ts < cool_until:
        wait_s = max(1, int(math.ceil(cool_until - ts)))
        daemon._say(f'[SURVEY] {pname}: Vein depleted — respawns in {wait_s}s.')
        return False
    mgr = _craft_mgr(daemon)
    planet = getattr(daemon.zone, 'planet', 'Dantooine') or 'Dantooine'
    epoch = current_epoch_index()
    stats = roll_planet_survey(mgr.server_seed, planet, epoch)
    qty = 2 if getattr(daemon.zone, 'kind', 'hub') in ('frontier', 'wilds', 'contested') else 1
    conquest_tag = ''
    cmgr = getattr(daemon, 'conquest_mgr', None)
    gmode = getattr(getattr(daemon, 'config', None), 'galaxy_mode', 'k1') or 'k1'
    if cmgr is not None and conquest_mod.is_contestable_zone(daemon.zone.zone_id, gmode)[0]:
        snap = cmgr.get_territory(daemon.zone.zone_id) or {}
        owner = str(snap.get('owner') or '').strip().lower()
        prec = daemon._ensure_player(pname, refresh_from_disk=True) if hasattr(daemon, '_ensure_player') else {}
        pfid = conquest_mod.player_primary_faction(prec)
        if owner and pfid == owner:
            cen = factions_mod.censure_record(prec, pfid)
            if cen.get('status') not in ('probation', 'excommunicated'):
                qty = max(qty + 1, int(math.ceil(qty * 1.15)))
                conquest_tag = f" [CONQUEST +15% YIELD: {conquest_mod.faction_short_name(owner)}]"
    ok, summary, _ = mgr.add_material_lot(pname, rec['family'], planet, stats, qty=qty)
    if not ok:
        daemon._say(f'[SURVEY] {summary}')
        return False
    rec['harvested_until'] = ts + NODE_HARVEST_COOLDOWN_SEC
    daemon._say(
        f"[HARVEST] {pname} mined {summary}{conquest_tag} | C:{stats['conductivity']} D:{stats['density']} "
        f"R:{stats['resonance']} S:{stats['stability']}"
    )
    return True


def _player_crafting_skills(daemon, pname: str) -> dict[str, int]:
    """Read live Crafter skill values cleanly when available, else sensible fallback."""
    return {'repair': 6, 'computer_use': 6, 'treat_injury': 5, 'demolitions': 5, 'awareness': 5}


def open_synthesis_screen(daemon, cid: int, pname: str, guest_entry: dict) -> bool:
    mgr = _craft_mgr(daemon)
    sess = mgr.sessions.get(pname.lower())
    if not isinstance(sess, dict):
        return open_workbench_menu(daemon, cid, pname, guest_entry)
    turn = int(sess.get('turn', 1))
    max_t = int(sess.get('max_turns', 8))
    prog = int(sess.get('progress', 0))
    qual = int(sess.get('quality', 400))
    stab = int(sess.get('stability', 60))
    cond = str(sess.get('condition') or 'STABLE')
    tier_now = derive_quality_tier(qual, stab)
    risk_tag = 'CORRUPT RISK!' if stab < 15 else ('Worn Stab' if stab < 35 else 'Healthy')

    def _act(name: str):
        ok, msg, _ = mgr.advance_synthesis_session(daemon, guest_entry, pname, name)
        daemon._say(msg)
        if pname.lower() in mgr.sessions and not mgr.sessions[pname.lower()].get('finished'):
            open_synthesis_screen(daemon, cid, pname, guest_entry)

    last_line = str(sess.get('last_log') or '')[:96]
    spec = settings_page._validate_spec({
        'button': 'Workbench',
        'title': settings_page._clip_utf8(f'SYNTH T{turn}/{max_t} // {cond}', 40),
        'text': settings_page._clip_utf8(
            f"{sess['frame_name']} [{tier_now}]\n"
            f"Progress: {prog}% | Quality: {qual}/1000\n"
            f"Stability: {stab}/100 ({risk_tag})\n"
            f"Flux Charges: {sess.get('stabilize_left', 0)}/2\n"
            f"{last_line}",
            2000,
        ),
        'rows': [
            '1. Steady Weld (Repair) +Prog/+Q'[:64],
            '2. Resonance Tune (Comp) ++Quality'[:64],
            f"3. Flux Stabilize (Med) +Stab ({sess.get('stabilize_left', 0)})"[:64],
            '4. Overcharge Surge (Demo) +Risk/++Q'[:64],
            ('5. FINALIZE FORGE NOW!' if prog >= 100 else '5. Precision Finish (Aware) +Prog/+Q')[:64],
        ],
        'back': 'Abort',
    })
    actions = [
        lambda: _act('weld'),
        lambda: _act('tune'),
        lambda: _act('stabilize'),
        lambda: _act('overcharge'),
        lambda: _act('finalize' if prog >= 100 else 'finish'),
    ]
    if hasattr(daemon, '_clear_pending_menus_for'):
        return daemon.send_remote_menu(
            int(cid),
            spec,
            actions,
            player_name=pname,
            menu_kind='craft_synth',
            on_dismiss=lambda p=pname: mgr.abort_synthesis_session(p),
        )
    return daemon.send_remote_menu(int(cid), spec, actions)


def open_specializations_menu(daemon, cid: int, pname: str, guest_entry: dict) -> bool:
    mgr = _craft_mgr(daemon)
    with mgr.lock:
        mgr._load_unlocked()
        rec = mgr._ensure_crafter_unlocked(pname)
        specs = set(rec.get('specializations') or ())

    def _toggle(sk: str):
        if sk in specs:
            _, msg = mgr.drop_specialization(daemon, guest_entry, pname, sk)
        else:
            _, msg = mgr.learn_specialization(daemon, guest_entry, pname, sk)
        daemon._say(msg)
        open_specializations_menu(daemon, cid, pname, guest_entry)

    rows = []
    callbacks = []
    keys = ('artifice', 'armormech', 'armstech', 'biochem')
    for idx, sk in enumerate(keys, 1):
        info = CRAFT_SPECIALIZATIONS[sk]
        tag = f'[DROP {SPEC_RESPEC_COST}cr]' if sk in specs else '[LEARN FREE]'
        rows.append(settings_page._clip_utf8(f"{idx}. {info['name']} {tag}", 64))
        callbacks.append(lambda s=sk: _toggle(s))
    rows.append('5. Back to Master Workbench')
    callbacks.append(lambda: open_workbench_menu(daemon, cid, pname, guest_entry))

    cur_txt = ', '.join(CRAFT_SPECIALIZATIONS[s]['name'] for s in specs if s in CRAFT_SPECIALIZATIONS) or 'None'
    spec = settings_page._validate_spec({
        'button': 'Professions',
        'title': settings_page._clip_utf8('CRAFT PROFESSIONS (CHOOSE 2 OF 4)', 40),
        'text': settings_page._clip_utf8(
            f"{pname} | Active ({len(specs)}/{MAX_SPECIALIZATIONS}): {cur_txt}\n"
            f"Specialists gain -15% part cost, +60 Part Q, +80/+10 synth start, "
            f"BoP Catalyst mastery & Tier-2 Biochem batches.",
            2000,
        ),
        'rows': rows,
        'back': 'Back',
    })
    return daemon.send_remote_menu(int(cid), spec, callbacks)


def open_work_orders_menu(daemon, cid: int, pname: str, guest_entry: dict) -> bool:
    mgr = _craft_mgr(daemon)
    orders = mgr.list_work_orders(include_claimed=False)
    with mgr.lock:
        mgr._load_unlocked()
        pkey = pname.lower()
        p_items = len(mgr.data.get('pending_deliveries', {}).get(pkey) or ())
        p_pay = int(mgr.data.get('pending_payouts', {}).get(pkey) or 0)

    def _claim(oid: str):
        ok, msg, _ = mgr.claim_work_order(pname, oid, skills=_player_crafting_skills(daemon, pname))
        daemon._say(msg)
        if ok:
            open_synthesis_screen(daemon, cid, pname, guest_entry)
        else:
            open_work_orders_menu(daemon, cid, pname, guest_entry)

    def _collect():
        _, msg = mgr.collect_work_order_rewards(daemon, guest_entry, pname)
        daemon._say(msg)
        open_work_orders_menu(daemon, cid, pname, guest_entry)

    rows = []
    callbacks = []
    for idx, o in enumerate(orders[:3], 1):
        cat_short = RAID_CATALYSTS.get(o['catalyst_id'], {}).get('name', o['catalyst_id'])
        rows.append(settings_page._clip_utf8(
            f"{idx}. Claim {o['order_id']} {o['frame_name']} ({o['fee']}cr {cat_short})",
            64,
        ))
        callbacks.append(lambda oid=o['order_id']: _claim(oid))
    if not rows:
        rows.append('1. No Open Work Orders (!craft order post ...)')
        callbacks.append(lambda: daemon._say(f"{pname}: Post a commission via '!craft order post <frame> <catalyst> <fee>'"))

    rows.append(settings_page._clip_utf8(f"{len(rows)+1}. Collect Rewards (Items:{p_items} Pay:{p_pay}cr)", 64))
    callbacks.append(_collect)
    rows.append(settings_page._clip_utf8(f"{len(rows)+1}. Back to Master Workbench", 64))
    callbacks.append(lambda: open_workbench_menu(daemon, cid, pname, guest_entry))

    spec = settings_page._validate_spec({
        'button': 'Work Orders',
        'title': 'BOP WORK ORDER ESCROW',
        'text': settings_page._clip_utf8(
            f"{pname} | Open Orders: {len(orders)} | Pending Items: {p_items} | Payout: {p_pay} cr\n"
            f"Use '!craft order post <frame> <catalyst> <fee>' to commission a Specialist.",
            2000,
        ),
        'rows': rows,
        'back': 'Back',
    })
    return daemon.send_remote_menu(int(cid), spec, callbacks)


def open_biochem_menu(daemon, cid: int, pname: str, guest_entry: dict) -> bool:
    mgr = _craft_mgr(daemon)

    def _make(rkey: str):
        _, msg, _ = mgr.craft_consumable(daemon, guest_entry, pname, rkey)
        daemon._say(msg)
        open_biochem_menu(daemon, cid, pname, guest_entry)

    featured = ('medpac', 'alacrity_stim', 'life_support_pack', 'verpine_shield')
    rows = []
    callbacks = []
    for idx, rk in enumerate(featured, 1):
        rcp = CONSUMABLE_RECIPES[rk]
        t_lbl = 'T2' if rcp['biochem_only'] else 'T1'
        rows.append(settings_page._clip_utf8(f"{idx}. [{t_lbl}] {rcp['name']} ({rcp['craft_cost']}cr)", 64))
        callbacks.append(lambda k=rk: _make(k))
    rows.append('5. Back to Master Workbench')
    callbacks.append(lambda: open_workbench_menu(daemon, cid, pname, guest_entry))

    spec = settings_page._validate_spec({
        'button': 'Biochem',
        'title': 'BIO-CHEM & ORDNANCE LAB',
        'text': settings_page._clip_utf8(
            f"{pname} | T1 open to all, T2 requires Biochem spec. Or use '!craft chem <recipe>' "
            f"(also hyper_alacrity, hyper_strength, hyper_stamina, frag_grenade, thermal_detonator).",
            2000,
        ),
        'rows': rows,
        'back': 'Back',
    })
    return daemon.send_remote_menu(int(cid), spec, callbacks)


def open_cosmetic_select_menu(
    daemon,
    cid: int,
    pname: str,
    guest_entry: dict,
    frame_key: str,
    page: int = 0,
) -> bool:
    """Workbench ModMenu page allowing crafters to choose a verified visual style before Synthesis (`CRAFT-6`)."""
    mgr = _craft_mgr(daemon)
    fkey = str(frame_key or 'lightsaber').strip().lower()
    frame = CHASSIS_FRAMES.get(fkey) or CHASSIS_FRAMES['lightsaber']
    variants = list_cosmetic_variants(fkey)
    options = [{'cosmetic_id': '', 'label': f"Default {frame['name']}"}] + variants

    chunk_size = 3
    total_pages = max(1, (len(options) + chunk_size - 1) // chunk_size)
    pg = int(page) % total_pages
    chunk = options[pg * chunk_size:(pg + 1) * chunk_size]

    def _begin_with_cosmetic(ckey: str):
        gmode = str(getattr(getattr(daemon, 'config', None), 'galaxy_mode', 'combined') or 'combined').strip().lower()
        ok, msg, _ = mgr.start_synthesis_session(
            pname,
            fkey,
            cosmetic_id=ckey or None,
            skills=_player_crafting_skills(daemon, pname),
            k2_available=(gmode != 'k1'),
        )
        if not ok:
            daemon._say(msg)
            open_cosmetic_select_menu(daemon, cid, pname, guest_entry, fkey, page=pg)
            return
        open_synthesis_screen(daemon, cid, pname, guest_entry)

    rows: list[str] = []
    actions = []
    lines = [
        f"Chassis: {frame['name']}",
        'Choose visual look (zero stat variance):',
    ]
    for idx, opt in enumerate(chunk, 1):
        ckey = str(opt.get('cosmetic_id') or '')
        lbl = str(opt.get('label') or ckey or 'Default')
        rows.append(settings_page._clip_utf8(f'{idx}. {lbl}', 64))
        actions.append(lambda ck=ckey: _begin_with_cosmetic(ck))
        lines.append(f'{idx}. {lbl}')

    if total_pages > 1:
        nxt = (pg + 1) % total_pages
        rows.append(f'{len(rows) + 1}. Next Style Page ({nxt + 1}/{total_pages}) >'[:64])
        actions.append(lambda c=int(cid), p=pname, g=guest_entry, fk=fkey, np=nxt: open_cosmetic_select_menu(daemon, c, p, g, fk, page=np))
    rows.append(f'{len(rows) + 1}. < Back to Forge Menu'[:64])
    actions.append(lambda c=int(cid), p=pname, g=guest_entry: open_forge_submenu(daemon, c, p, g))

    spec = settings_page._validate_spec({
        'button': 'Cosmetic',
        'title': settings_page._clip_utf8(f'STYLE // {fkey.upper()}', 40),
        'text': settings_page._wrap_desc(lines, width=44).replace('\u2014', '-')[:1990],
        'rows': rows,
        'back': 'Back',
    })
    return daemon.send_remote_menu(int(cid), spec, actions)


def open_implant_workbench_menu(daemon, cid: int, pname: str, guest_entry: dict, page: int = 0) -> bool:
    """Workbench ModMenu screen for Cybernetic Implant installation & forging (`GEAR-2`, DIEGETIC-1)."""
    mgr = _craft_mgr(daemon)
    pkey = str(pname or '').strip().lower()
    gmode = str(getattr(getattr(daemon, 'config', None), 'galaxy_mode', 'combined') or 'combined').strip().lower()
    k2_avail = (gmode != 'k1')
    avail_mods = list_available_augment_modules(k2_available=k2_avail)

    with mgr.lock:
        mgr._load_unlocked()
        uninstalled = [
            dict(v) for v in (mgr.data.get('crafted_ledger') or {}).values()
            if isinstance(v, dict)
            and str(v.get('owner') or '').strip().lower() == pkey
            and _infer_frame_key_from_ledger(v) == 'implant'
            and not v.get('installed')
        ]
    uninstalled.sort(key=lambda r: str(r.get('craft_id') or ''))

    chunk_size = 2
    total_pages = max(1, (len(uninstalled) + chunk_size - 1) // chunk_size)
    pg = int(page) % total_pages
    chunk = uninstalled[pg * chunk_size:(pg + 1) * chunk_size]

    lines = [
        f'{pname} | Available Modules: {len(avail_mods)} (K2={"On" if k2_avail else "Off"})',
        'Select implant to run Treat Injury install or forge new chassis:',
    ]
    rows: list[str] = ['1. Forge New Cybernetic Implant']
    actions = [lambda c=int(cid), p=pname, g=guest_entry: open_cosmetic_select_menu(daemon, c, p, g, 'implant', page=0)]

    for led in chunk:
        rcid = str(led['craft_id'])
        dc = int(led.get('install_dc') or 10)
        idx_num = len(rows) + 1
        rows.append(settings_page._clip_utf8(f"{idx_num}. Install {rcid} (DC {dc})", 64))
        actions.append(
            lambda kcid=rcid, c=int(cid), p=pname, g=guest_entry, cur_pg=pg: (
                daemon._say(mgr.attempt_implant_install(daemon, g, p, kcid)[1]),
                open_implant_workbench_menu(daemon, c, p, g, page=cur_pg),
            )
        )
        lines.append(f"{rcid}: {led.get('name', rcid)} (DC {dc})")

    if total_pages > 1:
        nxt = (pg + 1) % total_pages
        rows.append(f'{len(rows) + 1}. Next Page ({nxt + 1}/{total_pages}) >'[:64])
        actions.append(lambda c=int(cid), p=pname, g=guest_entry, np=nxt: open_implant_workbench_menu(daemon, c, p, g, page=np))
    rows.append(f'{len(rows) + 1}. < Back to Forge Menu'[:64])
    actions.append(lambda c=int(cid), p=pname, g=guest_entry: open_forge_submenu(daemon, c, p, g))

    spec = settings_page._validate_spec({
        'button': 'Implants',
        'title': settings_page._clip_utf8('CYBERNETIC IMPLANT LAB', 40),
        'text': settings_page._wrap_desc(lines, width=44).replace('\u2014', '-')[:1990],
        'rows': rows,
        'back': 'Back',
    })
    return daemon.send_remote_menu(int(cid), spec, actions)


def open_gadget_select_menu(daemon, cid: int, pname: str, guest_entry: dict, page: int = 0) -> bool:
    """Workbench ModMenu selector for Phase 1 Tech Wrist Gadgets (`GEAR-1`, DIEGETIC-1)."""
    mgr = _craft_mgr(daemon)
    gadgets = list_phase1_gadgets()
    chunk_size = 3
    total_pages = max(1, (len(gadgets) + chunk_size - 1) // chunk_size)
    pg = int(page) % total_pages
    chunk = gadgets[pg * chunk_size:(pg + 1) * chunk_size]

    def _begin_gadget(gid: str):
        ok, msg, _ = mgr.start_synthesis_session(
            pname,
            'gadget',
            gadget_id=gid,
            skills=_player_crafting_skills(daemon, pname),
        )
        if not ok:
            daemon._say(msg)
            open_gadget_select_menu(daemon, cid, pname, guest_entry, page=pg)
            return
        open_synthesis_screen(daemon, cid, pname, guest_entry)

    rows: list[str] = []
    actions = []
    lines = [
        f'{pname}: Select Tech Wrist Gadget ({pg + 1}/{total_pages}):',
        'Overcharges scale power = base + tier - 1 (max 9).',
    ]
    for idx, g in enumerate(chunk, 1):
        gid = str(g['gadget_id'])
        cost = gadget_point_cost(int(g['base_level']))
        rows.append(settings_page._clip_utf8(f"{idx}. {g['name']} (Lv{g['base_level']}, {cost} TP)", 64))
        actions.append(lambda k=gid: _begin_gadget(k))
        lines.append(f"{idx}. {g['name']} [Row {g['row']}]")

    if total_pages > 1:
        nxt = (pg + 1) % total_pages
        rows.append(f'{len(rows) + 1}. More Gadgets ({nxt + 1}/{total_pages}) >'[:64])
        actions.append(lambda c=int(cid), p=pname, g=guest_entry, np=nxt: open_gadget_select_menu(daemon, c, p, g, page=np))
    rows.append(f'{len(rows) + 1}. < Back to Forge Menu'[:64])
    actions.append(lambda c=int(cid), p=pname, g=guest_entry: open_forge_submenu(daemon, c, p, g))

    spec = settings_page._validate_spec({
        'button': 'Gadgets',
        'title': settings_page._clip_utf8('FORGE TECH WRIST GADGET', 40),
        'text': settings_page._wrap_desc(lines, width=44).replace('\u2014', '-')[:1990],
        'rows': rows,
        'back': 'Back',
    })
    return daemon.send_remote_menu(int(cid), spec, actions)


def open_frame_picker_menu(daemon, cid: int, pname: str, guest_entry: dict, page: int = 0) -> bool:
    """Workbench ModMenu chassis selector covering all 9 CHASSIS_FRAMES with cosmetic/implant/gadget submenus."""
    all_frames = ('armor', 'robe', 'blaster', 'pistol', 'vibroblade', 'shortsaber', 'lightsaber', 'implant', 'gadget')
    chunk_size = 3
    total_pages = max(1, (len(all_frames) + chunk_size - 1) // chunk_size)
    pg = int(page) % total_pages
    chunk = all_frames[pg * chunk_size:(pg + 1) * chunk_size]

    rows: list[str] = []
    actions = []
    lines = [f'{pname}: Select chassis family ({pg + 1}/{total_pages}):']
    for idx, fkey in enumerate(chunk, 1):
        fname = CHASSIS_FRAMES[fkey]['name']
        rows.append(settings_page._clip_utf8(f'{idx}. Forge {fname}', 64))
        if fkey == 'implant':
            actions.append(lambda c=int(cid), p=pname, g=guest_entry: open_implant_workbench_menu(daemon, c, p, g, page=0))
        elif fkey == 'gadget':
            actions.append(lambda c=int(cid), p=pname, g=guest_entry: open_gadget_select_menu(daemon, c, p, g, page=0))
        else:
            actions.append(lambda fk=fkey: open_cosmetic_select_menu(daemon, cid, pname, guest_entry, fk, page=0))
        lines.append(f'{idx}. {fname}')

    nxt = (pg + 1) % total_pages
    rows.append(f'{len(rows) + 1}. More Chassis ({nxt + 1}/{total_pages}) >'[:64])
    actions.append(lambda c=int(cid), p=pname, g=guest_entry, np=nxt: open_frame_picker_menu(daemon, c, p, g, page=np))
    rows.append(f'{len(rows) + 1}. < Back to Forge Menu'[:64])
    actions.append(lambda c=int(cid), p=pname, g=guest_entry: open_forge_submenu(daemon, c, p, g))

    spec = settings_page._validate_spec({
        'button': 'Chassis',
        'title': settings_page._clip_utf8('SELECT CHASSIS FAMILY', 40),
        'text': settings_page._wrap_desc(lines, width=44).replace('\u2014', '-')[:1990],
        'rows': rows,
        'back': 'Back',
    })
    return daemon.send_remote_menu(int(cid), spec, actions)


def open_reforge_menu(daemon, cid: int, pname: str, guest_entry: dict, page: int = 0) -> bool:
    """Workbench ModMenu page for Corruption Purifier & Socket Reforging (`CRAFT-6`)."""
    mgr = _craft_mgr(daemon)
    pkey = str(pname or '').strip().lower()
    v_mult = econ._daemon_price_multiplier(daemon)
    purify_cr = reforge_cost_for(v_mult, mode='purify')
    reforge_cr = reforge_cost_for(v_mult, mode='essence')

    with mgr.lock:
        mgr._load_unlocked()
        rec = mgr._ensure_crafter_unlocked(pname)
        cores = sum(int(v or 0) for v in (rec.get('salvage_cores') or {}).values())
        owned_ess = [k for k, v in (rec.get('essences') or {}).items() if int(v or 0) > 0 and k in AUGMENT_ESSENCES]
        forged = [
            dict(v) for v in (mgr.data.get('crafted_ledger') or {}).values()
            if isinstance(v, dict) and str(v.get('owner') or '').strip().lower() == pkey
        ]
    forged.sort(key=lambda r: str(r.get('craft_id') or ''))

    chunk_size = 3
    total_pages = max(1, (len(forged) + chunk_size - 1) // chunk_size)
    pg = int(page) % total_pages
    chunk = forged[pg * chunk_size:(pg + 1) * chunk_size]

    lines = [
        f'{pname} | Cores: {cores} | Essences: {len(owned_ess)}',
        f'Purify: {purify_cr}cr | Swap Essence: {reforge_cr}cr',
    ]
    rows: list[str] = []
    actions = []
    if not chunk:
        lines.append('No forged gear recorded yet.')
        rows.append('1. View Forge Chassis')
        actions.append(lambda: open_frame_picker_menu(daemon, cid, pname, guest_entry))
    else:
        for idx, led in enumerate(chunk, 1):
            rcid = str(led['craft_id'])
            fkey = _infer_frame_key_from_ledger(led)
            is_corr = bool((int(led.get('flags') or 0) & CRAFT_FLAG_CORRUPTED) or led.get('tier') == 'Corrupted')
            if is_corr:
                rows.append(settings_page._clip_utf8(f"{idx}. Purify {led.get('name', rcid)}", 64))
                actions.append(
                    lambda kcid=rcid, c=int(cid), p=pname, g=guest_entry, cur_pg=pg: (
                        daemon._say(mgr.reforge_crafted_item(daemon, g, p, kcid, mode='purify')[1]),
                        open_reforge_menu(daemon, c, p, g, page=cur_pg),
                    )
                )
            else:
                old_ess = str(led.get('essence_id') or '').strip().lower()
                cand_ess = next(
                    (ek for ek in owned_ess if ek != old_ess and fkey in AUGMENT_ESSENCES[ek]['families']),
                    '',
                )
                if cand_ess:
                    ename = AUGMENT_ESSENCES[cand_ess]['name'].replace(' Essence', '')
                    rows.append(settings_page._clip_utf8(f"{idx}. Reforge {rcid} -> {ename}", 64))
                    actions.append(
                        lambda kcid=rcid, ek=cand_ess, c=int(cid), p=pname, g=guest_entry, cur_pg=pg: (
                            daemon._say(mgr.reforge_crafted_item(daemon, g, p, kcid, mode='essence', new_essence_id=ek)[1]),
                            open_reforge_menu(daemon, c, p, g, page=cur_pg),
                        )
                    )
                else:
                    rows.append(settings_page._clip_utf8(f"{idx}. {rcid} (Need Essence)", 64))
                    actions.append(
                        lambda kcid=rcid, p=pname: daemon._say(
                            f"{p}: extract a compatible Essence via '!re <item>' to reforge {kcid}."
                        )
                    )
            lines.append(f"{idx}. {led.get('name', rcid)} [{rcid}]")

    if total_pages > 1:
        nxt = (pg + 1) % total_pages
        rows.append(f'{len(rows) + 1}. Next Page ({nxt + 1}/{total_pages}) >'[:64])
        actions.append(lambda c=int(cid), p=pname, g=guest_entry, np=nxt: open_reforge_menu(daemon, c, p, g, page=np))
    rows.append(f'{len(rows) + 1}. < Back to Forge Menu'[:64])
    actions.append(lambda c=int(cid), p=pname, g=guest_entry: open_forge_submenu(daemon, c, p, g))

    spec = settings_page._validate_spec({
        'button': 'Reforge',
        'title': settings_page._clip_utf8('REFORGE & PURIFY SOCKET', 40),
        'text': settings_page._wrap_desc(lines, width=44).replace('\u2014', '-')[:1990],
        'rows': rows,
        'back': 'Back',
    })
    return daemon.send_remote_menu(int(cid), spec, actions)


def open_forge_submenu(daemon, cid: int, pname: str, guest_entry: dict) -> bool:
    mgr = _craft_mgr(daemon)

    def _quick_craft_parts(fkey: str):
        for kind in CHASSIS_FRAMES[fkey]['parts']:
            _, msg, _ = mgr.craft_subcomponent(daemon, guest_entry, pname, kind)
            daemon._say(msg)
        open_forge_submenu(daemon, cid, pname, guest_entry)

    set_info = mgr.evaluate_player_set_bonuses(daemon, guest_entry, pname)
    active_txt = ', '.join(
        f"{s['planet']} {max(s['tiers'])}pc" for s in (set_info.get('active_sets') or ())
    ) or 'None'
    lines = [
        f'{pname}: craft modules, pick visual style, or reforge sockets.',
        f'Active Crafted Sets: {active_txt}',
    ]
    spec = settings_page._validate_spec({
        'button': 'Forge Menu',
        'title': 'FORGE // MODULAR SYNTHESIS',
        'text': settings_page._wrap_desc(lines, width=44).replace('\u2014', '-')[:1990],
        'rows': [
            '1. Assemble Lightsaber Parts (3-Part)',
            '2. Forge Lightsaber (Pick Style)',
            '3. Forge Armor / Robe / Blaster / Pistol',
            '4. Reforge Socket / Purify Corruption',
            '5. Back to Master Workbench',
        ],
        'back': 'Back',
    })
    return daemon.send_remote_menu(
        int(cid),
        spec,
        [
            lambda: _quick_craft_parts('lightsaber'),
            lambda: open_cosmetic_select_menu(daemon, cid, pname, guest_entry, 'lightsaber', page=0),
            lambda: open_frame_picker_menu(daemon, cid, pname, guest_entry, page=0),
            lambda: open_reforge_menu(daemon, cid, pname, guest_entry, page=0),
            lambda: open_workbench_menu(daemon, cid, pname, guest_entry),
        ],
    )


def open_gear_attune_menu(daemon, cid: int, pname: str, guest_entry: dict, page: int = 0) -> bool:
    """Workbench ModMenu page for Keyed Gear (`GEAR-3`, DIEGETIC-1 — no chat commands)."""
    mgr = _craft_mgr(daemon)
    summary = mgr.player_gear_attune_summary(daemon, guest_entry, pname)
    items = list(summary.get('items') or ())
    used = int(summary.get('used') or 0)
    cap = int(summary.get('cap') or 2)
    pkey = str(pname or '').strip().lower()

    chunk_size = 3
    total_pages = max(1, (len(items) + chunk_size - 1) // chunk_size)
    pg = int(page) % total_pages
    chunk = items[pg * chunk_size:(pg + 1) * chunk_size]

    lines = [
        f"Hero: {pname} (Lv {summary['level']})",
        f"Keyed Slots: {used}/{cap} keyed",
        f"Keying applies on short rest (120s OOC). Unkeying is instant.",
    ]
    rows: list[str] = []
    actions = []
    if not chunk:
        lines.append('No Masterwork or high-grade forged gear requires keying.')
        rows.append('1. View Gear Synthesis & Parts')
        actions.append(lambda: open_forge_submenu(daemon, cid, pname, guest_entry))
    else:
        for idx, led in enumerate(chunk, 1):
            cost = mgr._ledger_attune_cost(led)
            flags = int(led.get('flags') or 0)
            is_att = bool(led.get('attuned') or (flags & CRAFT_FLAG_ATTUNED))
            is_pend = str(led.get('pending_attune_by') or '').strip().lower() == pkey
            if is_att:
                tag = 'KEYED'
                rows.append(f"{idx}. Unkey {str(led.get('name') or led['craft_id'])[:30]} ({cost})"[:64])
                actions.append(
                    lambda kcid=str(led['craft_id']), c=int(cid), p=pname, g=guest_entry, cur_pg=pg: (
                        daemon._say_to_player(p, g, mgr.unattune_gear(daemon, g, p, kcid)[1]),
                        open_gear_attune_menu(daemon, c, p, g, page=cur_pg),
                    )
                )
            elif is_pend:
                tag = 'QUEUED'
                rows.append(f"{idx}. Cancel Queue: {str(led.get('name') or led['craft_id'])[:26]}"[:64])
                actions.append(
                    lambda kcid=str(led['craft_id']), c=int(cid), p=pname, g=guest_entry, cur_pg=pg: (
                        daemon._say_to_player(p, g, mgr.unattune_gear(daemon, g, p, kcid)[1]),
                        open_gear_attune_menu(daemon, c, p, g, page=cur_pg),
                    )
                )
            else:
                tag = 'UNKEYED'
                rows.append(f"{idx}. Key {str(led.get('name') or led['craft_id'])[:32]} ({cost} sl)"[:64])
                actions.append(
                    lambda kcid=str(led['craft_id']), c=int(cid), p=pname, g=guest_entry, cur_pg=pg: (
                        daemon._say_to_player(p, g, mgr.queue_gear_attune(daemon, g, p, kcid)[1]),
                        open_gear_attune_menu(daemon, c, p, g, page=cur_pg),
                    )
                )
            lines.append(f"{idx}. {led.get('name', led['craft_id'])} [{tag}, {cost} sl]")

    kit_cost = repair_cost_for(econ._daemon_price_multiplier(daemon))
    rows.append(settings_page._clip_utf8(f"{len(rows) + 1}. Buy Master Repair Kit ({kit_cost} cr)", 64))
    actions.append(lambda: daemon._say(mgr.buy_repair_kit(daemon, guest_entry, pname, 1)[1]))
    if total_pages > 1:
        nxt = (pg + 1) % total_pages
        rows.append(f"{len(rows) + 1}. Next Page ({nxt + 1}/{total_pages}) >"[:64])
        actions.append(lambda c=int(cid), p=pname, g=guest_entry, np=nxt: open_gear_attune_menu(daemon, c, p, g, page=np))
    else:
        rows.append(f"{len(rows) + 1}. < Back to Master Workbench"[:64])
        actions.append(lambda c=int(cid), p=pname, g=guest_entry: open_workbench_menu(daemon, c, p, g))

    spec = settings_page._validate_spec({
        'button': 'Keyed Gear',
        'title': f'KEYED GEAR ({used}/{cap} KEYED)'[:40],
        'text': settings_page._wrap_desc(lines, width=44).replace('—', '-')[:1990],
        'rows': rows,
        'back': 'Back',
    })
    return daemon.send_remote_menu(int(cid), spec, actions)


def open_workbench_menu(daemon, cid: int, pname: str, guest_entry: dict) -> bool:
    mgr = _craft_mgr(daemon)
    if pname.lower() in mgr.sessions:
        return open_synthesis_screen(daemon, cid, pname, guest_entry)
    open_orders = mgr.list_work_orders()
    with mgr.lock:
        mgr._load_unlocked()
        rec = mgr._ensure_crafter_unlocked(pname)
        mat_cnt = sum(int(l.get('qty') or 0) for l in rec['materials'])
        sub_cnt = len(rec['subcomponents'])
        kits = int(rec.get('repair_kits') or 0)
        specs = list(rec.get('specializations') or ())
        pkey = pname.lower()
        pend = len(mgr.data.get('pending_deliveries', {}).get(pkey) or ()) + int(
            (mgr.data.get('pending_payouts', {}).get(pkey) or 0) > 0
        )

    if gear_attune_enabled(daemon):
        ksum = mgr.player_gear_attune_summary(daemon, guest_entry, pname)
        row5_lbl = settings_page._clip_utf8(f"5. Keyed Gear ({ksum['used']}/{ksum['cap']} keyed) & Kits", 64)
        row5_cb = lambda c=int(cid), p=pname, g=guest_entry: open_gear_attune_menu(daemon, c, p, g, page=0)
    else:
        row5_lbl = settings_page._clip_utf8(
            f'5. Buy Master Repair Kit ({repair_cost_for(econ._daemon_price_multiplier(daemon))} cr)',
            64,
        )
        row5_cb = lambda: daemon._say(mgr.buy_repair_kit(daemon, guest_entry, pname, 1)[1])

    spec = settings_page._validate_spec({
        'button': 'Workbench',
        'title': 'MASTER WORKBENCH // SYNTHESIS',
        'text': settings_page._clip_utf8(
            f'{pname} | Specs:{len(specs)}/{MAX_SPECIALIZATIONS} Mats:{mat_cnt} Parts:{sub_cnt} Kits:{kits}\n'
            f'Choose station module or !craft help in chat:',
            2000,
        ),
        'rows': [
            '1. Gear Synthesis & Parts (Saber/Armor/Blaster)',
            settings_page._clip_utf8(f'2. Professions ({len(specs)}/{MAX_SPECIALIZATIONS} Specs)', 64),
            settings_page._clip_utf8(f'3. BoP Work Orders ({len(open_orders)} Open, Pend:{pend})', 64),
            '4. Bio-Chem & Ordnance Consumables',
            row5_lbl,
        ],
        'back': 'Close',
    })
    return daemon.send_remote_menu(
        int(cid),
        spec,
        [
            lambda: open_forge_submenu(daemon, cid, pname, guest_entry),
            lambda: open_specializations_menu(daemon, cid, pname, guest_entry),
            lambda: open_work_orders_menu(daemon, cid, pname, guest_entry),
            lambda: open_biochem_menu(daemon, cid, pname, guest_entry),
            row5_cb,
        ],
    )


def apply_death_wear(daemon, pname: str, cid, *, delta: int = -10) -> None:
    mgr = _craft_mgr(daemon)
    tref = str(int(cid)) if cid is not None else pname
    try:
        res = daemon._sandbox_op('item_durability', tref, 'all_equipped', 'delta', int(delta))
    except RuntimeError:
        return
    updated = list((res or {}).get('updated') or ())
    if not updated:
        return
    warned = []
    with mgr.lock:
        mgr._load_unlocked()
        for row in updated:
            tcid = str(row.get('craftId') or '')
            dur = int(row.get('durability') or 0)
            if tcid in mgr.data['crafted_ledger']:
                mgr.data['crafted_ledger'][tcid]['durability'] = dur
            if row.get('attenuated'):
                warned.append(f"{row.get('name')} ({dur}/100)")
        mgr._save_unlocked()
    if warned:
        daemon._say(f"[WEAR WARNING] {pname}: {', '.join(warned)} <20/100 (bonuses attenuated — use '!repair'!).")


def handle_survey_command(daemon, speaker: str, guest_entry: dict, arg: str) -> None:
    mgr = _craft_mgr(daemon)
    snap = galaxy_survey_snapshot(mgr.server_seed)
    planet = getattr(daemon.zone, 'planet', 'Dantooine') or 'Dantooine'
    if arg.strip():
        q = arg.strip().lower()
        found = next((p for p in snap if q in p.lower()), None)
        if found:
            planet = found
    entry = snap.get(planet) or snap['Dantooine']
    st = entry['stats']
    best_p = max(snap.values(), key=lambda x: x['avg'])
    daemon._say(
        f"[SURVEY E{entry['epoch']}] {planet}: Cond={st['conductivity']} Dens={st['density']} "
        f"Res={st['resonance']} Stab={st['stability']} | Galaxy Peak: {best_p['planet']} ({best_p['peak_axis']})"
    )


def handle_craft_command(daemon, speaker: str, guest_entry: dict, arg: str, clients: list) -> None:
    mgr = _craft_mgr(daemon)
    parts = str(arg or '').strip().split()
    sub = parts[0].lower() if parts else ''
    cid = guest_entry.get('id') if isinstance(guest_entry, dict) else None

    if not sub or sub == 'menu':
        if cid is not None:
            if mgr.sessions.get(speaker.lower()):
                open_synthesis_screen(daemon, int(cid), speaker, guest_entry)
            else:
                open_workbench_menu(daemon, int(cid), speaker, guest_entry)
            return
        sub = 'bag'

    if sub in ('bag', 'status', 'mats'):
        with mgr.lock:
            mgr._load_unlocked()
            rec = mgr._ensure_crafter_unlocked(speaker)
            sp_txt = ', '.join(rec.get('specializations') or ()) or 'none'
            m_txt = ', '.join(f"{MATERIAL_FAMILIES[l['family']]['short']}x{l['qty']}" for l in rec['materials'][:5]) or 'none'
            s_txt = ', '.join(f"{s['sub_id']}(Q{s['quality']})" for s in rec['subcomponents'][:5]) or 'none'
            e_txt = ', '.join(f'{k}x{v}' for k, v in rec['essences'].items() if v > 0) or 'none'
            bp_txt = ', '.join(f'{k}x{v}' for k, v in rec['schematic_scrolls'].items() if v > 0) or 'none'
            key_txt = ', '.join(f'{k}x{v}' for k, v in rec['transponder_keys'].items() if v > 0) or 'none'
            daemon._say(
                f"[CRAFT BAG] {speaker} | Specs({len(rec.get('specializations') or ())}/2): {sp_txt} "
                f"| Mats: {m_txt} | Parts: {s_txt} | Ess: {e_txt} | Scrolls: {bp_txt} | Keys: {key_txt} | Kits: {rec['repair_kits']}"
            )
        return

    if sub in ('spec', 'prof', 'profession'):
        action = parts[1].lower() if len(parts) >= 2 else 'list'
        if action in ('learn', 'add') and len(parts) >= 3:
            _, msg = mgr.learn_specialization(daemon, guest_entry, speaker, parts[2])
            daemon._say(msg)
            return
        if action in ('drop', 'unlearn', 'remove') and len(parts) >= 3:
            _, msg = mgr.drop_specialization(daemon, guest_entry, speaker, parts[2])
            daemon._say(msg)
            return
        cur = mgr.get_specializations(speaker)
        cur_txt = ', '.join(cur) or 'none'
        avail = ', '.join(sorted(CRAFT_SPECIALIZATIONS))
        daemon._say(
            f"[SPEC] {speaker} ({len(cur)}/{MAX_SPECIALIZATIONS}): {cur_txt} | All: {avail}. "
            f"Use '!craft spec learn <id>' or '!craft spec drop <id>' ({SPEC_RESPEC_COST} cr)."
        )
        return

    if sub in ('order', 'orders', 'wo'):
        action = parts[1].lower() if len(parts) >= 2 else 'list'
        if action == 'list':
            orders = mgr.list_work_orders()
            if not orders:
                daemon._say('[WORK ORDER] No open BoP Work Orders. Post one via "!craft order post <frame> <catalyst> <fee>".')
                return
            summary = ' | '.join(
                f"{o['order_id']}:{o['customer']}->{o['frame_key']}+{o['catalyst_id']}({o['fee']}cr)"
                for o in orders[:5]
            )
            daemon._say(f'[WORK ORDERS] {summary}')
            return
        if action == 'post' and len(parts) >= 5:
            ess = None
            feat = None
            for tok in parts[5:]:
                tl = tok.lower()
                if tl in AUGMENT_ESSENCES:
                    ess = tl
                elif tl in IMPRINTABLE_FEATS:
                    feat = tl
            _, msg, _ = mgr.post_work_order(
                daemon, guest_entry, speaker, parts[2], parts[3], parts[4], essence_id=ess, feat_key=feat,
            )
            daemon._say(msg)
            return
        if action == 'claim' and len(parts) >= 3:
            ok, msg, _ = mgr.claim_work_order(speaker, parts[2], skills=_player_crafting_skills(daemon, speaker))
            daemon._say(msg)
            if ok and cid is not None:
                open_synthesis_screen(daemon, int(cid), speaker, guest_entry)
            return
        if action == 'cancel' and len(parts) >= 3:
            _, msg = mgr.cancel_work_order(daemon, guest_entry, speaker, parts[2])
            daemon._say(msg)
            return
        if action == 'collect':
            _, msg = mgr.collect_work_order_rewards(daemon, guest_entry, speaker)
            daemon._say(msg)
            return
        daemon._say(
            f"{speaker}: '!craft order [list | post <frame> <catalyst> <fee> | claim <id> | cancel <id> | collect]'"
        )
        return

    if sub in ('chem', 'biochem', 'consumable'):
        target = parts[1].lower() if len(parts) >= 2 else 'list'
        if target == 'list':
            items = ', '.join(f"{k}(T{v['tier']}:{v['craft_cost']}cr)" for k, v in CONSUMABLE_RECIPES.items())
            daemon._say(f"[BIOCHEM] {items}")
            return
        _, msg, _ = mgr.craft_consumable(daemon, guest_entry, speaker, target)
        daemon._say(msg)
        return

    if sub == 'learn' and len(parts) >= 2:
        _, msg = mgr.learn_schematic_scroll(speaker, parts[1])
        daemon._say(msg)
        return

    if sub == 'salvage' and len(parts) >= 2:
        _, msg = mgr.salvage_schematic_scroll(daemon, guest_entry, speaker, parts[1])
        daemon._say(msg)
        return

    if sub == 'key' and len(parts) >= 2:
        _, msg = mgr.craft_transponder_key(speaker, parts[1])
        daemon._say(msg)
        return

    if sub == 'part' and len(parts) >= 2:
        salv = parts[2] if len(parts) >= 3 else None
        _, msg, _ = mgr.craft_subcomponent(daemon, guest_entry, speaker, parts[1], salvage_tier=salv)
        daemon._say(msg)
        return

    if sub == 'cosmetics':
        fkey = parts[1].lower() if len(parts) >= 2 else 'lightsaber'
        variants = list_cosmetic_variants(fkey)
        if not variants:
            daemon._say(f"{speaker}: unknown frame '{fkey}' (options: {', '.join(sorted(CHASSIS_FRAMES))}).")
            return
        opts = ', '.join(f"{v['cosmetic_id']} ({v['label']})" for v in variants)
        daemon._say(f"[COSMETICS] {fkey}: {opts}")
        return

    if sub == 'reforge':
        if len(parts) < 3:
            daemon._say(f"{speaker}: Usage '!craft reforge <craft_id> <essence_id|purify> [salvage_core_t1..t3]'")
            return
        target_cid = parts[1]
        action_tok = parts[2].lower()
        salv = parts[3].lower() if len(parts) >= 4 else None
        if action_tok in ('purify', 'cleanse'):
            _, msg, _ = mgr.reforge_crafted_item(
                daemon, guest_entry, speaker, target_cid, mode='purify', salvage_tier=salv,
            )
        else:
            _, msg, _ = mgr.reforge_crafted_item(
                daemon, guest_entry, speaker, target_cid, mode='essence', new_essence_id=action_tok, salvage_tier=salv,
            )
        daemon._say(msg)
        return

    if sub in ('set', 'sets'):
        s_res = mgr.evaluate_player_set_bonuses(daemon, guest_entry, speaker)
        active = s_res.get('active_sets') or []
        if not active:
            counts = ', '.join(f'{k}:{v}' for k, v in (s_res.get('piece_counts') or {}).items()) or 'none'
            daemon._say(f"[CRAFT SETS] {speaker}: no 2pc/4pc planetary synergies active (equipped pieces: {counts}).")
            return
        desc = ' | '.join(f"{s['planet']} ({s['count']}pc -> {'/'.join(str(t) + 'pc' for t in s['tiers'])})" for s in active)
        daemon._say(f"[CRAFT SETS] {speaker}: {desc}")
        return

    if sub == 'start' and len(parts) >= 2:
        fkey = parts[1].lower()
        cat = None
        ess = None
        feat = None
        cos_id = None
        valid_cos = COSMETIC_VARIANTS.get(fkey) or {}
        for tok in parts[2:]:
            tl = tok.lower()
            if tl in RAID_CATALYSTS:
                cat = tl
            elif tl in AUGMENT_ESSENCES:
                ess = tl
            elif tl in IMPRINTABLE_FEATS:
                feat = tl
            elif tl in valid_cos:
                cos_id = tl
        ok, msg, _ = mgr.start_synthesis_session(
            speaker, fkey, catalyst_id=cat, essence_id=ess, feat_key=feat, cosmetic_id=cos_id,
            skills=_player_crafting_skills(daemon, speaker),
        )
        daemon._say(msg)
        if ok and cid is not None:
            open_synthesis_screen(daemon, int(cid), speaker, guest_entry)
        return

    if sub in ('step', 'act') and len(parts) >= 2:
        ok, msg, _ = mgr.advance_synthesis_session(daemon, guest_entry, speaker, parts[1])
        daemon._say(msg)
        return

    if sub in ('abort', 'cancel', 'quit'):
        _, msg = mgr.abort_synthesis_session(speaker)
        daemon._say(msg)
        return

    if sub in ('harvester', 'harvesters', 'harv'):
        handle_harvester_command(daemon, speaker, guest_entry, ' '.join(parts[1:]))
        return

    if sub == 'buykit':
        qty = int(parts[1]) if len(parts) >= 2 and parts[1].isdigit() else 1
        _, msg = mgr.buy_repair_kit(daemon, guest_entry, speaker, qty)
        daemon._say(msg)
        return

    daemon._say(
        f"{speaker}: '!craft [menu | bag | spec | order | chem | part <kind> | start <frame> [feat] | step <act> | buykit]'"
    )


def handle_re_command(daemon, speaker: str, guest_entry: dict, arg: str) -> None:
    mgr = _craft_mgr(daemon)
    _, msg = mgr.reverse_engineer_item(daemon, guest_entry, speaker, arg)
    daemon._say(msg)


def handle_repair_command(daemon, speaker: str, guest_entry: dict, arg: str) -> None:
    mgr = _craft_mgr(daemon)
    _, msg = mgr.repair_crafted_item(daemon, guest_entry, speaker, arg.strip() or None)
    daemon._say(msg)
