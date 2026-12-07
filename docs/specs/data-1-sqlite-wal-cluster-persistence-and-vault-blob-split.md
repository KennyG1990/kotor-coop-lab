---
id: DATA-1
title: Transactional SQLite WAL Cluster Persistence & Vault Blob Separation
repo: kotor-unscripted
milestone: v0.9.0-alpha-hardening
status: Done
labels: architecture, performance, persistence, cluster, spec-sheet, repo:kotor-unscripted
source_ref: kotor-coop/kotor_player2/cluster_store.py, kotor-coop/kotor_player2/sandbox_server.py, kotor-coop/kotor_player2/conquest.py, kotor-coop/kotor_player2/mmo_crafting.py, kotor-coop/kotor_player2/mmo_vendors.py, kotor-coop/kotor_player2/mmo_social.py
commits: main (Option A Foundation Hardening wave)
validation: tests/test_cluster_store.py, tests/test_conquest.py, tests/test_sandbox_server.py, validation/2026-12-07-perf1-data1-net1-bug11-e2e.json (4/4 live E2E passed; WAL + vault split + restart continuity), full pytest suite (2116 passed)
---

# [DATA-1] Transactional SQLite WAL Cluster Persistence & Vault Blob Separation

## Problem

Shared MMO state is fragmented across five independent JSON files (`players.json`, `conquest.json`, `crafting.json`, `vendors.json`, `guilds.json`). Every player kill, loot drop, or quest increment in `_save_players()` re-reads `players.json`, serializes all character profiles including large `vault_b64` blobs with `indent=2`, and runs double `os.fsync()` rewrites (`.bak` + primary) under `shared_players_lock`—degrading I/O latency as player count grows and complicating cross-system atomic transactions.

## Scope & Target Functions

- `kotor-coop/kotor_player2/cluster_store.py` (new module): unified `sqlite3` connection manager configured with `PRAGMA journal_mode=WAL` and `PRAGMA synchronous=NORMAL`, keyed player profile rows, separate `player_vaults` blob table, and normalized state tables (`conquest_territories`, `guilds`, `crafting`, `vendor_listings`)
- `kotor-coop/kotor_player2/sandbox_server.py`, `conquest.py`, `mmo_crafting.py`, `mmo_vendors.py`, `mmo_social.py`: transparent migration from existing `*.json` files on first boot + atomic cross-table save adapters

## Design & Contracts

- **Single Transactional Store With Blob Separation:** Updating credits, XP, reputation, faction censure, or quest stages updates only the dirty player row without touching `vault_b64` unless inventory/vault state changed.
- **Seamless Legacy JSON Import:** On startup against an existing `cluster-state/` directory containing legacy `*.json` files and no `cluster.db`, automatically import and verify row parity once before archiving backups.

## Acceptance Criteria

- Hot-path player saves perform O(1) indexed row writes instead of rewriting the full cluster player JSON + base64 vaults on every mob kill.
- Multi-system operations (e.g., War Bond grants, bank escrow, and conquest state updates) commit inside one atomic SQLite transaction with zero torn writes on crash simulation.

## Negative & Edge-Case Checks

- Interrupted transactions roll back cleanly via SQLite WAL without data loss or manual `.bak` scrambling.
- Existing installations with legacy `players.json` / `conquest.json` migrate losslessly with 100% field parity on first boot.

## Validation

- Multi-thread contention, crash-rollback, and JSON-to-SQLite migration parity tests in `tests/test_cluster_store.py`.
- Save-latency benchmark at 16+ populated player profiles confirming sub-millisecond row updates.
