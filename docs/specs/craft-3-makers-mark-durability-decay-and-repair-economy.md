---
id: CRAFT-3
title: Maker's Mark Provenance, Non-Destructive Gear Wear, and Master Repair Kit Sink
repo: kotor-coop
milestone: v0.9.0-mmo-pillars
status: Done
labels: enhancement, crafting, economy
source_ref: kotor_player2/{mmo_crafting.py,sandbox_server.py,mmo_comlink.py}, engine/src/libs/game/{coopfree.cpp,itemdescription.cpp,object/item.cpp}
commits: 78e16e7 (main)
validation: validation/2026-12-06-craft-0-to-4-deep-crafting-and-balance-audit.json
---

# [CRAFT-3] Maker's Mark Provenance, Non-Destructive Gear Wear, and Master Repair Kit Sink

## Problem

Without item provenance or gradual durability wear, a handful of early Master Crafters saturate the galaxy market permanently with top-rolled gear (`CRAFT-2`), collapsing demand for crafters and planetary harvesting (`CRAFT-1`) after week one. Conversely, hard item deletion causes player quit-moments.

## Scope & Target Functions

- `kotor_player2/mmo_crafting.py` & `sandbox_server.py`: persist forged item ledger (`craft_id`, `maker_mark`, `durability`, `forge_spec`, `material_value`) in `crafting.json` (`CraftingManager.lock`), applying `-10` wear (`apply_death_wear`) on player defeat via `coopsandbox item_durability`.
- `kotor_player2/mmo_crafting.py` & `mmo_comlink.py`: add **Master Repair Kit** (`buy_repair_kit`, `repair_crafted_item`, `!repair`) restoring forged items to `100/100` cleanly.
- `engine/src/libs/game/object/item.cpp` & `itemdescription.cpp`: render Maker's Mark (`Forged by <PlayerName> - Q<N>`) and condition state (`Condition: N/100` / `(Worn - Craft Bonuses Attenuated)`) in item tooltips while attenuating positive custom properties below `20/100`.

## Design & Contracts

- **Soft-Floor Non-Destructive Decay:** Durability drops `-8..15` on death and `-1` per prolonged combat milestone, floored strictly at `0/100`. At `0..19` durability, items **never vanish or unequip**—only their `CRAFT-2` Overclock/Experimentation bonus scales down to baseline retail stats until repaired, keeping combat playable during a wipe while incentivizing repair preparation.
- **Maker's Mark Identity:** Finished items stamp `"Forged by <MakerName> - Q<N>"` cleanly on `craftId` instances across `!trade`, `MARKET-1`/`MARKET-2`, and inspect tooltips, driving crafter reputation and repeat repair business.

## Acceptance Criteria

- Forged items show `"Forged by <MakerName> - Q<N>"` cleanly across restarts, `!trade`, and `MARKET-1` listings.
- Deaths and heavy raid fights decrement durability down to floor `0`, clearly warning players when condition falls below `20%`.
- Applying a Master Repair Kit or crafter repair restores `100/100` durability atomically while deducting credits/materials.

## Negative & Edge-Case Checks

- Item durability MUST never go negative (`< 0`), never delete or destroy a player's equipped weapon/armor, and never allow zero-credit or partial-debit free repairs (`_bank_lock` / atomic credit guard).
- Non-crafted stock loot / starter items suffer `0` durability decay (preserving new-player onboarding).

## Validation

- C++ durability/attenuation tests in `test/game/craftforge.cpp` & `test/game/coopnet.cpp`, Python wear/repair unit tests in `tests/test_mmo_crafting.py`, and live 2-client OpenGL probe in `validation/2026-12-06-craft-0-to-4-deep-crafting-and-balance-audit.json`.
