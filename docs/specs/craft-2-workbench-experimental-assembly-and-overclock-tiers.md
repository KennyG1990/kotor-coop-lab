---
id: CRAFT-2
title: 4-Axis Synthesis Mini-Game, Feat Imprinting, and Corrupted Over-Tuning
repo: kotor-unscripted
milestone: v0.9.0-mmo-pillars
status: Done
labels: enhancement, crafting, economy
source_ref: kotor_player2/mmo_crafting.py, engine/src/libs/game/coopfree.cpp
commits: 78e16e7 (main)
validation: validation/2026-12-06-craft-0-to-4-deep-crafting-and-balance-audit.json
---

# [CRAFT-2] 4-Axis Synthesis Mini-Game, Feat Imprinting, and Corrupted Over-Tuning

## Problem

Vanilla KotOR 2's workbench recipes (`engine/src/libs/game/crafting.cpp`, `upgradebench.cpp`) produce identical, flat items solved in 10 minutes, while Endgame progression hits a dead end after Tier 5 vendor items (`v070-1`) with no build-defining craft customization.

## Scope & Target Functions

- `kotor_player2/mmo_crafting.py`: `start_synthesis_session`, `advance_synthesis_session`, `_step_session_action`, `_handle_failed_synthesis`, `_finalize_forged_item`, `derive_forged_properties`, `build_turn_condition`, `open_synthesis_screen`, and `open_workbench_menu`.
- `engine/src/libs/game/coopfree.cpp`: `buildAllowlistedCraftProperty` and `coopsandbox forge_item` validating `<= 6` allowlisted `PropertyEntry` items, Maker's Marks, and Corrupted drawbacks (`damage_vulnerability`, `decreased_ac`, `decreased_save`).

## Design & Contracts

- **Skill-Driven 4-to-6 Turn Workbench Synthesis Mini-Game (Zero Catalyst Destruction):**
  1. Crafter loads 3 modular sub-components (`CRAFT-4`) plus optional `RAID-2` BoP Catalyst, `CRAFT-4` Augment Essence, and `IMPRINTABLE_FEATS` Bonus Feat slot inside `ModMenuScreen` (`open_synthesis_screen` / `!craft step`).
  2. Live workbench conditions rotate (`STABLE`, `HARMONIC`, `SURGING`, `VOLATILE`) while the crafter balances `Progress (0..100)`, `Quality (250..1000)`, and `Stability` using non-combat skills (`weld`/Repair, `tune`/Computer Use, `overcharge`/Demolitions, `stabilize`/Treat Injury, `finish`/Seal). Pushing `stability < 0` on completion unlocks **Corrupted Over-Tuning** (`kCraftFlagCorrupted`, paired with real `>= 20%` EHP drawback penalties such as `DecreasedAc` + `DamageVulnerability`); controlled blow-outs (`stability <= -30` mid-craft or timeout) consume sub-components cleanly while recovering the customer's BoP Raid Catalyst intact.

## Acceptance Criteria

- Workbenches support assembling 3-part modular sub-components, playing the 4-to-6 turn synthesis mini-game inside `ModMenuScreen`, imprinting `BonusFeat` perks, and applying Corrupted Over-Tuning drawbacks cleanly across K1 and K2 shards.
- Re-log and `k1 <-> k2` epoch travel retain all forged custom properties (`CRAFT-0`) and Maker's Marks cleanly.
- Assembly credits and materials deduct atomically before `forge_item`, rolling back on failure (`STRESS-1` standard).

## Negative & Edge-Case Checks

- Synthesis blow-outs / timeouts never destroy a BoP `RAID-2` Catalyst.
- Corrupted Over-Tuning must pair bonus offense with real `>= 20%` EHP survivability penalties (`tools/crafting_balance_audit.py`).
- Over-limit `ModMenuSpec` strings stay within C++ `ModMenuModel` bounds (`button <= 24`, `title <= 40`, `rows 1..5 x <= 64` bytes).

## Validation

- Python synthesis & `ModMenuModel` tests in `tests/test_mmo_crafting.py`, D20 combat balance simulation in `tools/crafting_balance_audit.py`, and live 2-client OpenGL probe recorded in `validation/2026-12-06-craft-0-to-4-deep-crafting-and-balance-audit.json` (`craft-workbench-synthesis.png`).
