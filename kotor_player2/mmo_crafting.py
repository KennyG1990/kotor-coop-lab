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

# The code lives in the crafting/ package, one module per concern. This module keeps the old import path
# (`from .mmo_crafting import X`, `mmo_crafting.X`) working; add new code to the module for its concern.
from __future__ import annotations

from .crafting.catalog import (  # noqa: F401
    ALLOWLISTED_HARD_CC_RIDERS,
    ALLOWLISTED_PROP_LIMITS,
    ALLOWLISTED_SOFT_RIDERS,
    AUGMENT_ESSENCES,
    AUGMENT_MODULES,
    AXES,
    CHASSIS_FRAMES,
    CONDITION_MODIFIERS,
    CONSUMABLE_CAP_BY_RESREF,
    CONSUMABLE_RECIPES,
    COSMETIC_VARIANTS,
    CRAFT_FLAG_ATTENUATED,
    CRAFT_FLAG_ATTUNED,
    CRAFT_FLAG_CORRUPTED,
    CRAFT_FLAG_MASTERWORK,
    CRAFT_FLAG_REQUIRES_ATTUNEMENT,
    CRAFT_FLAG_UNARMOURED_ONLY,
    CRAFT_SPECIALIZATIONS,
    EPOCH_DURATION_SEC,
    FRONTIER_HARVEST_ZONES,
    GADGET_CATALOG,
    GADGET_ROW_BASE,
    GADGET_ROW_MAX,
    GEAR_ATTUNE_MAX_LEVEL_TABLE,
    HARVESTER_BASE_YIELD,
    HARVESTER_CYCLE_SEC,
    HARVESTER_DEED_BASE_COST,
    HARVESTER_DRY_REAP_SEC,
    HARVESTER_FUEL_BASE_COST,
    HARVESTER_FUEL_CYCLES,
    HARVESTER_FUEL_TECH_BASE_COST,
    HARVESTER_HOPPER_CAP,
    HARVESTER_MIN_SEPARATION_M,
    IMPLANT_ABILITY_SAVE_MAP,
    IMPLANT_INSTALL_RETRY_COOLDOWN_SEC,
    IMPLANT_TIER_BASES,
    IMPRINTABLE_FEATS,
    KOTOR_ABILITIES,
    KOTOR_SKILLS,
    MATERIAL_FAMILIES,
    MAX_ESSENCE_STOCK,
    MAX_HARVESTERS_PER_ACCOUNT,
    MAX_HARVESTERS_PER_SHARD,
    MAX_MATERIAL_LOTS,
    MAX_OPEN_WORK_ORDERS_PER_PLAYER,
    MAX_SPECIALIZATIONS,
    MAX_SUBCOMPONENT_STOCK,
    MAX_TERMINAL_WORK_ORDERS,
    NODE_HARVEST_COOLDOWN_SEC,
    PLANET_SURVEY_PROFILES,
    PLANETARY_SET_BONUSES,
    PLC_HARVESTER,
    PLC_RESOURCE_VEIN_BY_FAMILY,
    PLC_RESOURCE_VEINS,
    PLC_WORKBENCH,
    PURIFY_BASE_COST,
    RAID_CATALYSTS,
    RE_PITY_THRESHOLD,
    REFORGE_BASE_COST,
    SALVAGE_CORES,
    SPEC_RESPEC_COST,
    SUBCOMPONENT_RECIPES,
    TERMINAL_WORK_ORDER_RETENTION_SEC,
    TURN_CONDITIONS,
    VARIANT_SCHEMATICS,
    WORK_ORDER_CLAIM_TTL_SEC,
    WORK_ORDER_MAX_FEE,
    WORK_ORDER_MIN_FEE,
)
from .crafting.rules_quality import (  # noqa: F401
    build_turn_condition,
    current_epoch_index,
    derive_quality_tier,
    _det_rng,
    galaxy_survey_snapshot,
    harvester_deed_cost_for,
    harvester_fuel_cost_for,
    _player_crafting_skills,
    _quantized_bucket,
    re_scrap_credit_cap,
    repair_cost_for,
    roll_planet_survey,
    weighted_quality,
)
from .crafting.rules_attunement import (  # noqa: F401
    gear_attune_companion_check,
    gear_attune_cost,
    gear_attune_enabled,
    gear_attune_slots,
    is_item_effectively_attenuated,
    item_requires_gear_attune,
)
from .crafting.rules_crystals import (  # noqa: F401
    check_essence_fit_cap,
    derive_crystal_grade,
    essence_properties,
    format_graded_saber_name,
    _format_graded_saber_with_grade,
)
from .crafting.rules_cosmetics import (  # noqa: F401
    _canonical_set_planet,
    evaluate_crafted_set_bonuses,
    _infer_frame_key_from_ledger,
    list_cosmetic_variants,
    reforge_cost_for,
    resolve_cosmetic_variant,
    validate_cosmetic_pair,
)
from .crafting.rules_implants import (  # noqa: F401
    build_implant_properties,
    implant_install_dc,
    implant_module_cap,
    _is_gear2_ion_side_effect,
    list_available_augment_modules,
)
from .crafting.rules_gadgets import (  # noqa: F401
    gadget_point_cost,
    gadget_power_level,
    gadget_save_dc,
    gadget_scale_summary,
    gadget_tech_point_pool,
    gadget_tier_from_quality,
    list_phase1_gadgets,
    validate_activate_gadget_prop,
    validate_gadget_props,
)
from .crafting.rules_forging import (  # noqa: F401
    derive_forged_properties,
    _step_session_action,
    validate_on_hit_rider,
)
from .crafting.manager import (  # noqa: F401
    CraftingManager,
)
from .crafting.world import (  # noqa: F401
    apply_death_wear,
    _craft_mgr,
    sync_zone_crafting_objects,
    sync_zone_harvesters,
)
from .crafting.menus import (  # noqa: F401
    open_biochem_menu,
    open_cosmetic_select_menu,
    open_forge_submenu,
    open_frame_picker_menu,
    open_gadget_select_menu,
    open_gear_attune_menu,
    open_harvester_menu,
    open_implant_workbench_menu,
    open_reforge_menu,
    open_specializations_menu,
    open_synthesis_screen,
    open_work_orders_menu,
    open_workbench_menu,
)
from .crafting.commands import (  # noqa: F401
    handle_craft_command,
    handle_harvester_command,
    handle_node_harvest,
    handle_re_command,
    handle_repair_command,
    handle_survey_command,
)
