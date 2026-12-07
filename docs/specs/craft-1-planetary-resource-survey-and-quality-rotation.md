---
id: CRAFT-1
title: Planetary Resource Quality Rotation, Field Nodes, and Salvage Core Drops
repo: kotor-coop
milestone: v0.9.0-mmo-pillars
status: Done
labels: enhancement, crafting, world
source_ref: kotor-coop/kotor_player2/{mmo_crafting.py,sandbox_server.py,dynamic_quests.py,flashpoint.py,sandbox.py}
commits: 78e16e7 (main)
validation: validation/2026-12-06-craft-0-to-4-deep-crafting-and-balance-audit.json
---

# [CRAFT-1] Planetary Resource Quality Rotation, Field Nodes, and Salvage Core Drops

## Problem

KotOR 2's stock workbench uses two flat integers (Components and Chemicals), which leaves zero reason to explore frontier planets, harvest specific regions, or trade materials between players (`guest_workbench.md`). Simultaneously, Flashpoints, World Bosses, and Dynamic Quests lack a shared upgrade-material loop.

## Scope & Target Functions

- `kotor-coop/kotor_player2/mmo_crafting.py`: `roll_planet_survey`, `galaxy_survey_snapshot`, `sync_zone_crafting_objects`, `handle_node_harvest`, `CraftingManager.{add_material_lot, grant_salvage_core}`.
- `kotor-coop/kotor_player2/sandbox_server.py`: spawn and respawn clickable harvesting veins (`PLC_RESOURCE_VEINS = (14, 9, 44)`) ONLY in non-safe frontier/wilds zones inside `initialize_world()` + `_poll_interactions()`.
- `kotor-coop/kotor_player2/flashpoint.py` & `sandbox_server.py`: award **Salvage Cores** (`salvage_core_t1..t3`) + regional harvests and Boss Catalysts cleanly under `CraftingManager.lock`.
- `kotor-coop/kotor_player2/mmo_crafting.py`: persist crafting resource stacks (`Ore`, `Crystal`, `Biopolymer`, `Tech Parts`) with deterministic 4-axis chemistry (`Conductivity`, `Density`, `Resonance`, `Stability`, `1..1000`) in `crafting.json`.

## Design & Contracts

- **Server-Seeded Planet Rotations:** Every `6–24h` world epoch, each planet rolls deterministic quality attributes (`1..1000`) seeded by `server_seed + planet + epoch_index` (e.g., Korriban crystal veins spiking `Conductivity`, Dxun beskar/ore nodes spiking `Malleability`), surfaced via `!survey` and Frontier Comlink hints.
- **Zero-Arbitrage Storage:** Stackable crafting lots quantize quality buckets cleanly (`<= 25` slots per player) so database growth stays bounded under `players.json` while retaining real quality differentiation between average (`400`) and elite (`920+`) spawns.
- Harvesting interacts via standard `interact_poll` placeable clicks without opening multi-player blocking conversations (`--dedicated` rule).

## Acceptance Criteria

- Players in frontier zones click spawned resource nodes cleanly (`interact_poll`) and receive planet-typed materials stamped with current server-seeded quality attributes (`1..1000`).
- Completing Dynamic Quests (`dynamic_quests.py`), Flashpoints (`fp_enclave`), and World Bosses yields Salvage Cores + regional resource caches persisted under `players_lock`.
- Rotating the world seed/epoch deterministically shifts resource quality distributions and updates `!survey`.

## Negative & Edge-Case Checks

- Spam-clicking the same depleted node honors per-node harvest cooldowns without granting duplicate stacks (`node['harvested_until']`).
- Attempting to sell raw crafting mats to NPC vendors never produces positive arbitrage above shop baseline (`DEFAULT_SELL_PRICE` / multiplier bounds from `STRESS-1`).
- Exceeding per-player crafting material bag cap fails closed cleanly before removing/despawning the field node.

## Validation

- Unit tests in `tests/test_mmo_crafting.py`, placeable checks in `tests/test_sandbox_server.py`, and live 2-client OpenGL probe recorded in `validation/2026-12-06-craft-0-to-4-deep-crafting-and-balance-audit.json`.
