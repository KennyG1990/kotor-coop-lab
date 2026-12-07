---
id: CRAFT-4
title: 3-Part Modular Sub-Components, Augment Essences, and Pity-Protected Reverse Engineering
repo: kotor-coop
milestone: v0.9.0-mmo-pillars
status: Done
labels: enhancement, crafting, economy, testing
source_ref: kotor-coop/kotor_player2/{mmo_crafting.py,mmo_vendors.py,mmo_economy.py}, kotor-coop/tools/crafting_balance_audit.py
commits: 78e16e7 (main)
validation: validation/2026-12-06-craft-0-to-4-deep-crafting-and-balance-audit.json
---

# [CRAFT-4] 3-Part Modular Sub-Components, Augment Essences, and Pity-Protected Reverse Engineering

## Problem

Single-click assembly of finished weapons/armor eliminates specialization and interdependence between crafters (`CRAFT-1` harvesters -> `CRAFT-2` Master Crafters), while pure-RNG reverse engineering frustrates players and uncapped dismantle scrap creates buy->dismantle infinite-credit exploits (`STRESS-1`).

## Scope & Target Functions

- `kotor-coop/kotor_player2/mmo_crafting.py`: `SUBCOMPONENT_RECIPES` (3 modular slots per family: Lightsaber, Armor, Blaster), `AUGMENT_ESSENCES` (`8` build-defining essences including `keen_edge`, `ion_capacitor` `1d4`, `slow_resonator`, `deflection_field`, `beskar_weave`, `force_conduit`, `mind_ward`, `precision_optics`), `craft_subcomponent`, `transfer_subcomponent`, `reverse_engineer_item`, and `re_scrap_credit_cap`.
- `kotor-coop/kotor_player2/mmo_vendors.py`: `_take_marketable_asset` & `_deliver_listing_item` enabling full `MARKET-1` / `MARKET-2` player vendor trade of forged items (`craft_id` + `maker_mark` + `forge_spec` intact), sub-components (`sc*`), and Augment Essences while capping NPC buyer bids (`crafted_material_value`) across `0.25x..5.0x`.
- `kotor-coop/kotor_player2/mmo_economy.py`: `_clamp_price_multiplier` & `live_buy_price` supporting strict scrap & vendor anti-arbitrage caps across multipliers.

## Design & Contracts

- Assembling a finished weapon or armor consumes 3 family sub-components (which can be independently crafted from specialized planetary harvests + Salvage Cores and sold/traded between players) plus an optional tradeable Augment Essence and BoP `RAID-2` Catalyst.
- Reverse Engineering (`!re <item>`) dismantles unequipped non-raid gear for bounded scrap (`re_scrap_credit_cap < live_buy_price` across `0.25x..5.0x`), 1 Tech Parts, Augment Essence extraction roll, and a deterministic `RE_PITY_THRESHOLD = 6` pity counter guaranteeing variant schematic discovery on attempt 6.

## Acceptance Criteria

- Players can craft, transfer, consign, and purchase modular sub-components, Augment Essences, and finished custom forged gear through `MARKET-1` / `MARKET-2` vendors with atomic credit rollback on failure.
- Reverse engineering guarantees schematic discovery within `RE_PITY_THRESHOLD = 6` attempts while prioritizing plain blueprints over crafted gear unless exact `craftId` or custom name is given.

## Negative & Edge-Case Checks

- `re_scrap_credit_cap` stays strictly `< live_buy_price` and `max_npc_bid(..., crafted_material_value=...)` stays strictly `< craft_cost` across `(0.25, 0.5, 1.0, 2.0, 5.0)` price multipliers.
- Equipped items, BoP raid items, and generic-query forged items (`!re g_w_lghtsbr01` when vanilla copy is absent) are refused without consuming gear.

## Validation

- D20 combat balance & economy audit (`tools/crafting_balance_audit.py`), unit/trade suite (`tests/test_mmo_crafting.py`), and live 2-client probe (`validation/2026-12-06-craft-0-to-4-deep-crafting-and-balance-audit.json`).
