---
id: CRAFT-2
title: SWG-Style Experimental Workbench Assembly, +1..+5 Overclock Tiers, and Crystal Slotting
repo: kotor-coop-player2
milestone: v0.9.0-mmo-pillars
status: Done
labels: enhancement, crafting, economy
source_ref: kotor-coop/kotor_player2/{mmo_crafting.py,mmo_comlink.py,settings_page.py}, kotor-coop-player2/src/libs/game/coopfree.cpp
commits: pending
validation: validation/2026-12-06-craft-0-to-4-deep-crafting-and-balance-audit.json
---

# [CRAFT-2] SWG-Style Experimental Workbench Assembly, +1..+5 Overclock Tiers, and Crystal Slotting

## Problem

Vanilla KotOR 2's workbench recipes ([crafting.cpp](file:///g:/DEV_ENV/projects/SwToR_Co-Op_Player2/kotor-coop-player2/src/libs/game/crafting.cpp), [upgradebench.cpp](file:///g:/DEV_ENV/projects/SwToR_Co-Op_Player2/kotor-coop-player2/src/libs/game/upgradebench.cpp)) produce identical, flat items solved in 10 minutes, while Endgame progression hits a dead end after Tier 5 vendor items (`v070-1`) with no upgrade sink or blade/hilt customization.

## Scope & Target Functions

- `kotor-coop-player2/src/libs/game/{coopbench.cpp,guestbench.cpp,upgradebench.cpp,crafting.cpp,guestbenchscreen.cpp}`: extend live multiplayer `BenchView` (message 27, [guest_workbench.md](file:///g:/DEV_ENV/projects/SwToR_Co-Op_Player2/kotor-coop-player2/docs/guest_workbench.md)) with host-authoritative overclock tier application (`+1..+5`) and deterministic experimentation stat bonuses stamped onto upgraded weapons, lightsabers, and armor.
- `kotor-coop/kotor_player2/mmo_comlink.py` & `mmo_economy.py`: expose Experimental Assembly, `+1..+5` Overclocking, and Lightsaber Color/Focusing Crystal customization via `ModMenuScreen` at Workbenches / `!menu`, consuming `CRAFT-1` materials, Salvage Cores, `RAID-2` BoP Catalysts / Schematics, and credits.
- `kotor-coop-player2/include/reone/net/protocol.h`: ensure custom enhancement tiers & saber color/crystal bits travel cleanly inside `GuestCharacter` and `BenchView` across K1/K2 epochs (`RC10-2`).

## Design & Contracts

- **Two-Stage Skill-Driven Loop (Zero Gacha Catalyst Loss):**
  1. *Experimental Assembly:* Crafter selects a known Schematic (`blueprint_<slug>` or base recipe), slots `CRAFT-1` planetary materials + optional `RAID-2` Exotic Catalyst, and allocates limited Experimentation Points across stats (e.g., `Keen / Threat Range`, `Pure Energy Damage`, `Force Focus`, `Blaster Penetration`, `Defense Overlay`). Weighted by `Security/Repair/Treat Injury` skill + material stats (`Purity`/`Conductivity`), outcomes roll `Critical Success -> Great -> Standard -> Moderate Fail`; **critical failures reduce bonus roll percentage cleanly and NEVER delete the player's BoP Raid Catalyst**.
  2. *Overclocking (`+1..+5`):* Consumes **Salvage Cores + Credits** on non-unique or catalyst-forged gear inside safe atomic debit-before-apply flows (`mmo_economy.py`), plus cosmetic blade color/emitter visual swaps cleanly using verified retail UTI properties.

## Acceptance Criteria

- Workbenches and Comlink Workbench menus support assembling schematics with variable `CRAFT-1` material stats, allocating Experimentation Points, and applying `+1..+5` Overclock tiers cleanly across K1 and K2 modules.
- Re-log, save, and `k1 <-> k2` epoch travel retain all forged enhancement stats, overclock level, and saber blade color cleanly.
- Credits, materials, and Salvage Cores deduct atomically before item mutation with full rollback on `coopsandbox` grant/upgrade failure (`STRESS-1` standard).

## Negative & Edge-Case Checks

- Failed experimental rolls never destroy a BoP `RAID-2` Catalyst or leave negative Experimentation Points.
- Attempting to overclock past `+5`, overclock another player's item remotely, or sell forged items back to vendors for `>= buy + craft cost` is strictly refused.
- Over-limit `ModMenuSpec` strings stay within C++ `ModMenuModel` bounds (`button <= 24`, `title <= 40`, `rows 1..5 x <= 64` bytes).

## Validation

- Python synthesis & `ModMenuModel` tests in `tests/test_mmo_crafting.py`, D20 combat balance simulation in `tools/crafting_balance_audit.py`, and live 2-client OpenGL probe recorded in `validation/2026-12-06-craft-0-to-4-deep-crafting-and-balance-audit.json` (`craft-workbench-synthesis.png`).
