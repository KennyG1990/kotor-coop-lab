---
id: CRAFT-7
title: Deployable Planetary Extraction Harvesters and Frontier Territory Resource Sinks
repo: kotor-unscripted
milestone: v0.9.0-mmo-pillars
status: Done
labels: enhancement, crafting, world, economy
source_ref: kotor_player2/{mmo_crafting.py,cluster_store.py,mmo_chat_commands.py,sandbox_server.py}, tools/crafting_balance_audit.py
commits: pending-push
validation: tools/crafting_balance_audit.py (FINDINGS: []) + pytest tests/test_mmo_crafting.py tests/test_cluster_store.py + live danm14aa OpenGL verification (`validation/2026-12-10-merc2-craft7-verification.json`)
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

- Verified via `tools/crafting_balance_audit.py` (`FINDINGS: []`, `econ_issues: []` across `0.25x..5.0x` vendor multipliers), `tests/test_mmo_crafting.py` (`HarvesterTests`: safe-hub `tar_m02aa` rejection, deed/fuel/techparts lifecycle, `<= 2` per-account & `<= 12` per-shard caps, non-owner denial, dry-fuel auto-reap to `harvester_vault` without loss, `MAX_MATERIAL_LOTS = 30` overflow preservation, `ThreadPoolExecutor` concurrency + `ClusterStore` SQLite WAL reload persistence, `ModMenuScreen` `_validate_spec` checks), and `tests/test_cluster_store.py`.
- Live isolated `danm14aa` headless OpenGL verification (`validation/2026-12-10-merc2-craft7-verification.json`): deployed `hv0001`, confirmed live placeable in `dumpstate`, extracted & collected epoch-stamped Dantooine Crystal lot, inspected `1280x720` OpenGL frame capture, and packed rig cleanly (`orphan_engine_count=0`).
