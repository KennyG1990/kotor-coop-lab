---
id: CRAFT-3
title: Maker's Mark Provenance, Non-Destructive Gear Wear, and Master Repair Kit Sink
repo: kotor-coop
milestone: v0.9.0-mmo-pillars
status: Done
labels: enhancement, crafting, economy
source_ref: kotor-coop/kotor_player2/{mmo_crafting.py,sandbox_server.py,mmo_comlink.py}, kotor-coop-player2/src/libs/game/{coopfree.cpp,itemdescription.cpp,object/item.cpp}
commits: pending
validation: validation/2026-12-06-craft-0-to-4-deep-crafting-and-balance-audit.json
---

# [CRAFT-3] Maker's Mark Provenance, Non-Destructive Gear Wear, and Master Repair Kit Sink

## Problem

Without item provenance or gradual durability wear, a handful of early Master Crafters saturate the galaxy market permanently with top-rolled gear (`CRAFT-2`), collapsing demand for crafters and planetary harvesting (`CRAFT-1`) after week one. Conversely, hard item deletion causes player quit-moments.

## Scope & Target Functions

- `kotor-coop/kotor_player2/mmo_economy.py` & `sandbox_server.py`: store per-item craft metadata (`maker_name`, `purity_pct`, `durability`, `max_durability = 100`) on forged items inside `players.json` (`players_lock`), applying controlled durability loss on player death (`death_credit_penalty_pct` sibling hook) and extended raid boss combat.
- `kotor-coop/kotor_player2/mmo_comlink.py` & `mmo_economy.py`: add **Master Repair Kit** (`!repair` / Comlink Character Services / crafter repair trade slot) consuming credits + modest `CRAFT-1` Tech Parts / Ore to restore items to `100/100`.
- `kotor-coop-player2/src/libs/game/coopitem.cpp` / `item.cpp`: render Maker's Mark (`Forged by <PlayerName> — Purity <N>%`) and current condition tier in item inspect/inventory text when set.

## Design & Contracts

- **Soft-Floor Non-Destructive Decay:** Durability drops `-8..15` on death and `-1` per prolonged combat milestone, floored strictly at `0/100`. At `0..19` durability, items **never vanish or unequip**—only their `CRAFT-2` Overclock/Experimentation bonus scales down to baseline retail stats until repaired, keeping combat playable during a wipe while incentivizing repair preparation.
- **Maker's Mark Identity:** Crafters achieving `>= 85%` Experimentation roll stamp their persistent handle cleanly on the item description across `!trade`, `MARKET-1`, and inspect logs, driving crafter reputation and repeat business.

## Acceptance Criteria

- Forged items show `"Forged by <MakerName> — Purity <N>%"` cleanly across restarts, `!trade`, and `MARKET-1` listings.
- Deaths and heavy raid fights decrement durability down to floor `0`, clearly warning players when condition falls below `20%`.
- Applying a Master Repair Kit or crafter repair restores `100/100` durability atomically while deducting credits/materials.

## Negative & Edge-Case Checks

- Item durability MUST never go negative (`< 0`), never delete or destroy a player's equipped weapon/armor, and never allow zero-credit or partial-debit free repairs (`_bank_lock` / atomic credit guard).
- Non-crafted stock loot / starter items suffer `0` durability decay (preserving new-player onboarding).

## Validation

- C++ durability/attenuation tests in `test/game/craftforge.cpp` & `test/game/coopnet.cpp`, Python wear/repair unit tests in `tests/test_mmo_crafting.py`, and live 2-client OpenGL probe in `validation/2026-12-06-craft-0-to-4-deep-crafting-and-balance-audit.json`.
