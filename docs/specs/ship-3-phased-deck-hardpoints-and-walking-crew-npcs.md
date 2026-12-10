---
id: SHIP-3
title: Phased Per-Owner Flagship Deck Hardpoints & Visible Walking Crew NPCs
repo: kotor-unscripted
milestone: v0.9.0-mmo-pillars
status: Todo
labels: enhancement, strongholds, co-op, world
source_ref: kotor_player2/{mmo_ship_fleet.py,mmo_director.py}, engine/src/libs/game/coopfree.cpp
commits: pending
validation: pending (gated on coopsandbox phase set_obj in Claude #155 C++ lane)
---

# [SHIP-3] Phased Per-Owner Flagship Deck Hardpoints & Visible Walking Crew NPCs

## Problem

In `SHIP-2`, Flagship Deck Upgrade Bays (`Medbay`, `Engineering Bay`, `Crafting Forge`, `Cargo Vault`, `Tactical Holodeck`, `Trophy Hall`) and Hired Crew (`Captain`, `Chief Engineer`, `Armorer`, `Medical Officer`, `Quartermaster`) track state, gameplay bonuses, and payroll in `players.json` without yet spawning per-owner physical 3D placeables or walking crew NPCs inside shared ship shards. Because `coopsession.cpp` (`hostSendSnapshot`) already filters **all** entity types by `reputes.phaseOf(id)`, only a small C++ hook (`coopsandbox phase set_obj <object_id> <phase_id>`) is needed before Deck Hardpoints and Crew NPCs can appear exclusively inside the owner/party/guild's ship phase (`100` players on 1 shared `151HAR` / `lev_m40ab` shard).

## Scope & Target Functions

- `engine/src/libs/game/coopfree.cpp` (`#155` C++ lane prerequisite): add `coopsandbox phase set_obj <object_id> <phase_id>` calling `_game.services().game.reputes.setPhase(oid, pid)` (+ filtering out-of-phase interact clicks) so spawned placeables and NPCs replicate only to matching `phaseId` viewers.
- `kotor_player2/mmo_director.py` & `kotor_player2/mmo_ship_fleet.py`: define curated, walkmesh-verified **Deck Hardpoint Anchors** (`bridge_nav`, `medbay_slot`, `engineering_slot`, `forge_slot`, `vault_slot`, `trophy_slot_1..2`, `crew_post_1..5`) per flagship hull so installed `SHIP-2` Deck Upgrades physically materialize interactive upgraded stations, raid trophies, and idle walking crew/captains strictly inside the owner's `phaseId` without clipping tight KotOR corridors.

## Design & Contracts

- **Curated Hardpoints Only (Zero Free-Form Wall Clipping):** Players toggle or install owned modules (`Crafting Forge`, `Kolto Tank`, `Holo-Terminal`, `Raid Boss Trophy`, `Hired Crew`) onto validated per-hull hardpoint slots discovered from clean corridor/bridge waypoints (`>= 1.8m` spawn clearance).
- **Single-Shard Phase Isolation:** Hardpoint entities carry owner `phaseId` (`>= 1_000_000` solo or `party_id` for party/guild) and are reaped cleanly when a phase empties on the shard.

## Acceptance Criteria

- Upgrading a Deck Bay or hiring a Crew role in `SHIP-2` physically spawns that upgraded placeable or crew NPC strictly for players inside that owner/party phase, leaving other players on the same ship shard visually isolated.
- Players can click physical Crew NPCs / Hardpoints in 3D space to open Crew Ops, Salvage Missions, or Crafting Stations cleanly.

## Negative & Edge-Case Checks

- Without `coopsandbox phase set_obj`, `SHIP-3` never spawns global leak placeables/NPCs across player phases (`fails closed` until engine capability probe succeeds).
- All curated hardpoint slots must pass walkmesh verification and maintain `>= 1.8m` clearance from corridor doors and spawn points.

## Validation

- Pending live verification on `ship_leviathan_cmd` (`lev_m40ab`) and `ship_harbinger` (`151har`) after `coopsandbox phase set_obj` lands in `coopfree.cpp`.
