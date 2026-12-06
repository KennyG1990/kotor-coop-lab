---
id: QUEST-3
title: Zero-Cheat Live Hidden-Engine E2E Verification Harness for Dynamic Quests
repo: kotor-coop-lab
milestone: v0.9.0-dynamic-quests
status: Todo
labels: qa, quests, testing, spec-sheet, repo:kotor-coop-lab
source_ref: kotor-coop/tools/mmo_origins_and_dynamic_quests_harness.py:156-158
commits: Pending implementation
validation: Pending `tools/mmo_dynamic_quests_e2e_harness.py` report and captured PNG inspection
---

# [QUEST-3] Zero-Cheat Live Hidden-Engine E2E Verification Harness for Dynamic Quests

## Problem

`[REPRODUCED]` `tools/mmo_origins_and_dynamic_quests_harness.py:156-158` cheats during verification by directly mutating `mq['corpse_examined'] = True` and `mq['evidence_examined'] = True` in Python memory instead of commanding the live game client to walk to and click the spawned 3D props. None of the multi-step item theft, pickup, inventory verification, or turn-in loops are proven end-to-end without shortcuts.

## Scope & Target Functions

- `kotor-coop/tools/mmo_dynamic_quests_e2e_harness.py`: new zero-cheat hidden-engine multi-archetype verification suite
- `kotor-coop/tools/mmo_origins_and_dynamic_quests_harness.py`: remove direct in-memory dict mutation and verify real `click` on spawned `dq_corpse_*` / `dq_clue_*` / `dq_suspect_*` object IDs

## Design & Contracts

- Run isolated headless dedicated shards + `1920x1080` `engine.exe` client (`visible=False`, ephemeral UDP `!= 27015`, `REONE_COOP_LOOPBACK=1`) driving 100% real player interactions (`moveto`, `click <oid>`, real combat damage/kill, real container loot pickup, real engine inventory check, real `ModMenuScreen` choices, and cross-shard `!travel`).
- Verify at least 5 distinct archetypes end-to-end with zero Python state shortcuts:
  1. `stolen_heirloom_recovery` ("guy stole my robe" -> thief spawns -> defeat thief -> robe drops -> player picks up robe into engine inventory -> returns to patron -> negative check BEFORE pickup -> successful turn-in removes item & pays rewards)
  2. `murder_investigation` (real 3D click on corpse + clue + suspect interrogation -> `!verdict`)
  3. `bounty_execution`
  4. `sabotage_sweep`
  5. `smuggler_courier_run` or `droid_repair_fetch`
- Capture 1080p PNG screenshots of: (a) spawned thief & loot drop, (b) client inventory displaying the recovered robe, and (c) native KotOR `journal.gui` showing completed quest state.

## Acceptance Criteria

- All tested archetypes execute end-to-end solely via real in-game actions, inventory updates, and `ModMenuScreen`/`click` dispatch, leaving `orphan_engine_count == 0` and sanitized report saved under `validation/`.

## Negative & Edge-Case Checks

- Harness explicitly rejects any run that mutates `prec['active_dynamic_quests']` fields in test code (asserted structurally / via wrapper).
- Turn-in attempt before picking up the stolen item fails cleanly; `!abandon` removes all spawned thief/drop objects from live shard `dumpstate`.

## Validation

- Execute `python tools/mmo_dynamic_quests_e2e_harness.py` -> `kotor-coop/validation/YYYY-MM-DD-dynamic-quests-e2e.json`.
- Visually inspect captured thief/inventory/journal PNGs using `read_file`.
