---
id: CRAFT-7
title: Deployable Planetary Extraction Harvesters and Frontier Territory Resource Sinks
repo: kotor-unscripted
milestone: v0.9.0-mmo-pillars
status: Todo
labels: enhancement, crafting, world, economy
source_ref: kotor_player2/{mmo_crafting.py,sandbox_server.py,mmo_vendors.py}
commits: pending
validation: pending (Todo spec sheet; implementation not started)
---

# [CRAFT-7] Deployable Planetary Extraction Harvesters and Frontier Territory Resource Sinks

## Problem

Active frontier node harvesting (`CRAFT-1`) supplies manual crafters during exploration, but SWG-style crafters also need automated **Planetary Extraction Harvesters** deployed inside frontier zones (`Korriban`, `Dxun`, `Onderon`, `Kashyyyk`, `Dantooine`, `Tatooine`) that burn credits/Tech Parts/Batteries on maintenance cycles, collect epoch-locked 4-axis resource lots while the player raids or sells items, and incentivize defense / contested PvP frontier control.

## Scope & Target Functions

- `kotor_player2/mmo_crafting.py`: `HarvesterDeed` purchase (Bio-Chem / Armstech maintenance upkeep), `deploy_harvester`, `step_harvesters`, `collect_harvester`, and `pack_harvester` persisted cleanly in `crafting.json`.
- `kotor_player2/sandbox_server.py`: spawn clickable harvester placeables at validated walkmesh points in frontier shards (`!is_safe_zone`), replicating across connected clients without spawning inside safe hubs or blocking doorways.

## Design & Contracts

- **Hard Anti-Inflation Maintenance Caps:** Harvesters capped strictly at `<= 2` active units per account (`<= 12` total per shard), require upfront deed purchase + ongoing `Tech Parts` / credit fuel upkeep (`< NPC sell value` per collected stack across `0.25x..5.0x` multipliers), and decay/halt automatically if fuel runs dry (`idle` -> auto-reap to vault).
- Each extraction batch snapshots the active frontier planet's epoch 4-axis chemistry (`roll_planet_survey`) directly into the player's quantized material hopper (respecting `MAX_MATERIAL_LOTS = 30`).

## Acceptance Criteria

- Crafters can deploy fueled harvesters in frontier shards, observe visible shard placeables, and collect epoch-stamped 4-axis material lots once cycles elapse.
- Unfueled or expired harvesters halt production and return gracefully to vault without losing stored resources.

## Negative & Edge-Case Checks

- Deploying inside city hubs (`is_safe_zone=True`), exceeding per-account (`2`) or per-shard caps, or running without maintenance fuel is strictly refused.
- Harvester yield never produces net positive credits when dumped directly to NPC vendors (`0.25x..5.0x`).

## Validation

- Pending Python unit + concurrency + anti-arbitrage audit tests (`tests/test_mmo_crafting.py`, `tools/crafting_balance_audit.py`) and live shard harvester spawn/collect verification.
