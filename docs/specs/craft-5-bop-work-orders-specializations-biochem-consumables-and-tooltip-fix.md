---
id: CRAFT-5
title: BoP Work-Order Escrow, 2-of-4 Crafting Specializations, Bio-Chem Consumables, and DamageVulnerability Tooltip Fix
repo: kotor-unscripted
milestone: v0.9.0-mmo-pillars
status: Done
labels: enhancement, crafting, economy, bug
source_ref: kotor_player2/{mmo_crafting.py,mmo_vendors.py}, tools/crafting_balance_audit.py, engine/src/libs/game/itemdescription.cpp
commits: 765f36d (main)
validation: validation/2026-12-06-craft-5-work-orders-specializations-biochem-and-tooltip-fix.json
---

# [CRAFT-5] BoP Work-Order Escrow, 2-of-4 Crafting Specializations, Bio-Chem Consumables, and DamageVulnerability Tooltip Fix

## Problem

1. **BoP Raid Catalysts Deadlock Crafters:** `RAID-2` made `star_forge_alloy`, `nihilus_void_essence`, and `malachor_conduit` Bind-on-Pickup (`BoP`) so raiders would depend on Master Crafters, yet `mmo_crafting.py` has no Work-Order / Commission Escrow allowing a non-crafter holding a BoP Catalyst to commission a Master Crafter without giving up BoP.
2. **No Specialization Interdependence:** Every player crafts all sub-components, catalysts, and frames equally well from raw skills, shrinking inter-player trade across `MARKET-1` and `MARKET-2`.
3. **No Recurring Consumable Sinks:** Durable gear wears slowly (`CRAFT-3`), so raw `biopolymer`, `crystal`, and `techparts` stall once squads finish forging durable armor/weapons unless squads burn raid-night consumables (`Stims`, `Adrenals`, `Medpacs`, `Shields`, `Grenades`).
4. **C++ Tooltip Formatting Bug:** `engine/src/libs/game/itemdescription.cpp` falls through `default: -> fallbackPropertyLine` for `ItemProperty::DamageVulnerability`, printing raw table row indices (`"Damage Vulnerability: Energy 4"`) instead of percentage severity (`"Damage Vulnerability: Energy 50%"`).

## Scope & Target Functions

- `kotor_player2/mmo_crafting.py`: add `CRAFT_SPECIALIZATIONS` (`artifice`, `armormech`, `armstech`, `biochem`; max `2` per character, `SPEC_RESPEC_COST = 500`), specialist perks (`-15%` sub-component fee, `+60` sub quality, `+10` start stability, `+80` start Q) and hard gates (`catalyst_id`, work orders, Tier-2 biochem); add `work_orders` commission escrow (`post_work_order`, `cancel_work_order`, `list_work_orders` with `900s` TTL reap, `claim_work_order`, `collect_work_order_rewards`, atomic delivery + `bound_to` lock); add `CONSUMABLE_RECIPES` (`10` recipes using verified K1/K2 UTIs) + `craft_consumable`; add Workbench `ModMenuScreen` submenus and `!craft spec|order|chem`.
- `kotor_player2/mmo_vendors.py`: enforce `bound_to` consignment rejection and consumable `npc_unit_cap` inside `max_npc_bid()`.
- `tools/crafting_balance_audit.py`: extend anti-arbitrage sweep across `(0.25, 0.5, 1.0, 2.0, 5.0)` for all K1/K2 consumables.
- `engine/src/libs/game/itemdescription.cpp` & `engine/test/game/craftforge.cpp`: fix `resolveCost`/`resolveParam`/`itemPropertyName`/`addProperties` for `DamageVulnerability` + add unit test.

## Design & Contracts

- **Choose 2 of 4 Specializations:** Any character may learn at most 2 professions (`artifice`, `armormech`, `armstech`, `biochem`); swapping costs `500` credits (`SPEC_RESPEC_COST`) and enforces hard gates on BoP Catalyst forges, Work Order claims, and Tier-2 Bio-Chem batches.
- **BoP Work-Order Escrow:** Customer deposits BoP Catalyst + optional Augment Essence + credit fee into escrow; only a distinct Master Crafter with the matching specialization and 3 sub-components may claim (`900s` TTL before auto-reopening). Controlled blow-outs consume only the crafter's sub-components and reopen the order untouched; completion binds the finished item (`bound_to`, non-consignable on `MARKET-1`/`MARKET-2`) to the customer (immediate online `forge_item` or offline `pending_deliveries`) and credits `pending_payouts` to the crafter.
- **Zero-Arbitrage Consumables:** Every `CONSUMABLE_RECIPES` recipe strictly satisfies `max_qty * max_npc_bid(resref, price_multiplier) < craft_cost` across `(0.25, 0.5, 1.0, 2.0, 5.0)`.

## Acceptance Criteria

- Non-specialists cannot claim work orders, forge `RAID-2` BoP Catalyst gear, or craft Tier-2 Bio-Chem batches; specialists gain measurable sub-component and synthesis perks.
- End-to-end Work Order escrow transfers `BoP Catalyst + fee` -> specialist synthesis -> bound forged item to customer + fee payout to crafter cleanly across online/offline paths and blow-out recovery.
- `DamageVulnerability` renders `"Damage Vulnerability: Energy 50%"` (never raw row integer `4`) in C++ unit tests and live OpenGL inspect screenshots.

## Negative & Edge-Case Checks

- Self-claiming own work order, claiming without matching specialization, dropping below 0 or exceeding 2 specializations, and consigning `bound_to` commission gear are rejected cleanly.
- Work-order cancellation returns escrowed BoP catalyst, essence, and fee cleanly; `forge_item` failure during `craft_consumable` or commission delivery rolls back credits cleanly without loss.
- Consumable arbitrage sweep passes across `0.25x..5.0x` for both K1 and K2 UTIs.

## Validation

- C++ `CraftForgeTest.*:NetRoundTrip.*:CoopDedicatedSessionTest.*`, Python `pytest` (`test_mmo_crafting.py`, `test_mmo_vendors.py`, `test_raid_loot_split.py`, `test_spec_sheets.py`), `tools/crafting_balance_audit.py`, and live 2-client OpenGL probe + screenshot inspection (`craft5-forged-tooltip-pct.png`).
