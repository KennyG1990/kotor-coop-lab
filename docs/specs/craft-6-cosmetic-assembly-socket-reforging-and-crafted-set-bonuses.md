---
id: CRAFT-6
title: Cosmetic Model Selection, Socket Reforging, and 2-Piece/4-Piece Crafted Set Synergies
repo: kotor-unscripted
milestone: v0.9.0-mmo-pillars
status: Todo
labels: enhancement, crafting, ux, graphics
source_ref: kotor_player2/mmo_crafting.py, engine/src/libs/game/coopfree.cpp
commits: pending
validation: pending (Todo spec sheet; implementation not started)
---

# [CRAFT-6] Cosmetic Model Selection, Socket Reforging, and 2-Piece/4-Piece Crafted Set Synergies

## Problem

1. `CHASSIS_FRAMES` in `mmo_crafting.py` hardcodes one `k1_resref`/`k2_resref` and `model_var` per weapon/armor family (`g_w_lghtsbr01` `model_var: 3`, `g_a_class6001`), preventing crafters from picking lightsaber blade colors, hilt variants, or armor visual styles at final assembly.
2. Forged items have no **Socket Recalibration / Corruption Purifier** (`reforge`), forcing players to discard an entire forged piece if one secondary roll misses or if they want to cleanse Corrupted Over-Tuning drawbacks using Salvage Cores + credits.
3. Wearing multiple forged items from matched planetary families gives no **2-piece / 4-piece crafted synergy bonuses**, leaving armor/weapon sets less cohesive than dedicated raid sets.

## Scope & Target Functions

- `kotor_player2/mmo_crafting.py`: add curated cosmetic chassis variants (validated against retail K1+K2 `chitin.key`), `reforge_crafted_item` (Salvage Core + Essence recalibration & Corrupted purifier), and 2pc/4pc planetary synergy set detection.
- `engine/src/libs/game/coopfree.cpp` & `object/creature.cpp`: pass curated cosmetic `model_var` / verified blade-color UTIs safely on `forge_item` and apply/recompute passive set-synergy bonuses cleanly on equip/unequip.

## Design & Contracts

- Cosmetic chassis options MUST be chosen strictly from pre-verified retail UTIs and `model_var` indices (`chitin.key` verified) with zero stat variance so visual identity never destabilizes `CRAFT-2` combat envelopes.
- Socket Reforging allows swapping 1 slotted Augment Essence or purifying `kCraftFlagCorrupted` (which simultaneously removes both the drawback and the extra Corrupted Tier-S stat so Corrupted trade-offs stay fair).
- Crafted set synergies grant capped passive utility (e.g. `2pc`: `+1 All Saves`, `4pc`: `+1 Regeneration` or `+2 Defense`) tracked cleanly against active durability `>= 20`.

## Acceptance Criteria

- Crafters pick blade color / hilt / armor look cleanly at workbench assembly and see the chosen visual live on host and remote clients.
- Reforging swaps 1 socketed essence or purifies corruption atomically without losing Maker's Mark provenance.
- Equipping 2 or 4 worn-healthy (`>= 20/100`) forged pieces activates/deactivates set bonuses cleanly across equip/unequip/wear cycles.

## Negative & Edge-Case Checks

- Purifying Corruption strips the extra Corrupted bonus stat alongside the negative vulnerability/AC drawback (no free Corrupted stats without drawbacks).
- Unrecognized or unverified `model_var` / `resref` pairs are rejected by `coopsandbox forge_item`.

## Validation

- Pending C++ `CraftForgeTest` + `tools/crafting_balance_audit.py` + `tests/test_mmo_crafting.py` + live 2-client visual screenshot verification.
