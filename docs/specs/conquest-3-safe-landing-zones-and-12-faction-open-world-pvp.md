---
id: CONQUEST-3
title: Safe Landing Zones, 12-Faction C++ PvpOrder Expansion & Warfront vs Hardcore Open-World PvP
repo: kotor-unscripted
milestone: v0.10.0-conquest-and-ailive
status: Done
labels: enhancement, pvp, conquest, cpp, spec-sheet, repo:kotor-unscripted
source_ref: kotor-coop/engine/include/reone/game/reputes.h, kotor-coop/engine/src/libs/game/coopfree.cpp, kotor-coop/engine/src/libs/game/reputes.cpp, kotor-coop/kotor_player2/sandbox_server.py
commits: Implemented on main (DIEGETIC-1 + CONQUEST-2/3 + FACTION-3 wave)
validation: engine tests.exe --gtest_filter=*CoopNet*:*Repute*:*NoStory* (56/56) + pytest tests (2105/2105) + tools/mmo_conquest_full_e2e_harness.py (7/7, validation/2026-12-07-conquest-2-3-faction-3-diegetic-e2e.json)
---

# [CONQUEST-3] Safe Landing Zones, 12-Faction C++ PvpOrder Expansion & Warfront vs Hardcore Open-World PvP

## Problem

Currently C++ `PvpOrder` (`engine/include/reone/game/reputes.h:40`) only encodes 3 values (`None`, `Jedi`, `Sith`), making it impossible for Mandalorian Clans, Hidden Beks, Black Vulkars, The Exchange, Czerka, Sand People, Wookiee Resistance, GenoHaradan, Hunters' Lodge, or Republic Fleet to engage rival factions natively in 12-faction planetary Conquest. Additionally, unfiltered open-world FFA outside landing zones in 2003 KotOR d20 combat (long Force Stasis/Whirlwind stun + Lv 1-50 gaps) would enable spawn-ganking during module loads unless Landing Zones stay strictly protected and transition shields exist.

## Scope & Target Functions

- `kotor-coop/engine/include/reone/game/reputes.h`, `reputes.cpp`, `coopfree.cpp`, `coopsession.cpp`: expand `PvpOrder` `uint8_t` to cover all 12 factions (`0..12`), add server-configurable rival pair matrix (`coopsandbox pvp rival <orderA> <orderB> <0|1>`), add Beacon Contestant flag (`coopsandbox pvp contest <who> <0|1>`), and add `zoneEntryGraceUntil` 15-second invulnerability timer
- `kotor-coop/kotor_player2/sandbox_server.py` & `cfg_presets.py`: wire default **`Warfront Conquest`** vs optional **`Hardcore Open-World PvP`** (driven by `pvp_enabled` knob from `MMO-BUG-7`)
- `kotor-coop/kotor_player2/mmo_director.py` & `mmo_progression.py`: enforce Landing Zone / all-12 HQ / Ebon Hawk `sanctuary=True` shields (`pvp ffa 0`), sync 12-faction `PvpOrder`, and apply/expire zone-entry grace shields

## Design & Contracts

- **Hard-Safe Landing Zones, All 12 HQs & Ebon Hawk:** Every Spaceport Landing Zone (`tar_m02aa`, `tat_m17aa`, `manm26aa`, `301nar`, `201tel`, etc.), all 12 immutable Faction HQs, and the Ebon Hawk remain strict `sanctuary=True` (`canPvpEngage == false`), protecting vanilla vendors, banks, kiosks, and quest hubs.
- **12-Faction C++ `PvpOrder` + Contestant Matrix:** Extend `PvpOrder` to encode all 12 joinable factions cleanly over ENet replication (`coopsandbox pvp order <who> <faction_id>`), paired with an engine hostility table synced from `factions.effective_rivals()` plus a `contesting_beacon` flag so two rival groups fighting over the same Control Beacon automatically engage in outer frontier zones.
- **Default `Warfront Conquest` vs `Hardcore Open-World PvP`:**
  - `Warfront Conquest` (default): Outside safe Landing Zones/HQs, mutually rival factions (`effective_rivals`), Control Beacon contestants, and manually `!pvp`-flagged characters are mutually hostile; unaligned Lv 1-10 spacers remain non-hostile unless they contest a Beacon or flag `!pvp`.
  - `Hardcore Open-World PvP` (`pvp_enabled=True` preset): Everyone outside Landing Zones, HQs, and Ebon Hawk is FFA hostile (excluding same Strike Party members).
- **15-Second Zone-Entry & Respawn Grace Shield:** Entering any frontier module or respawning from Medbay grants 15s of PvP invulnerability (`kPvpShield`) that immediately clears early if the shielded player initiates an offensive attack or clicks a Control Beacon.

## Acceptance Criteria

- Two rival-faction clients (e.g., `hidden_beks` vs `black_vulkars`, or `mandalorians` vs `jedi_order`) cannot damage each other inside Safe Spaceport Landing Zones or immutable HQs, and automatically become hostile when meeting in contested frontier zones (`tar_m03aa`, `401dxn`, etc.) after the 15s entry grace expires.
- Switching server rules between `Warfront Conquest` and `Hardcore Open-World PvP` via `pvp_enabled` updates hostility evaluation accurately across all 12 factions without same-party friendly fire.

## Negative & Edge-Case Checks

- Attacking an unaligned Lv 4 newcomer in `Warfront Conquest` (when unflagged and not contesting a Beacon) is rejected by C++ `canPvpEngage`.
- Attacking a newly zoned player during their 15s `zoneEntryGrace` deals zero PvP damage; if the shielded player attacks first, their grace cancels immediately.
- Same-faction and same-Strike-Party players never trigger cross-fire even under `Hardcore Open-World PvP`.

## Validation

- C++ GTests covering `ReputeService::canPvpEngage` across all 12 `PvpOrder` values, Strike Party protection, sanctuary locks, and 15s grace expiration.
- Live 2-client hidden-engine harness testing Sanctuary blocking inside `tar_m02aa`, grace-shield blocking + offensive-action cancel in `tar_m03aa`, and rival faction combat.
