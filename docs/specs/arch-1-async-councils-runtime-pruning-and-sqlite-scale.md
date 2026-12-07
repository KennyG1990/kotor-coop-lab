---
id: ARCH-1
title: Non-Blocking AI Councils, Bounded Runtime State Pruning, SQLite Scale & Test Hygiene
repo: kotor-unscripted
milestone: v0.9.0-alpha-hardening
status: Done
labels: architecture, performance, bug, cleanup, spec-sheet, repo:kotor-unscripted
source_ref: kotor-coop/kotor_player2/{sandbox_cluster.py,sandbox_server.py,ailive_councils.py,ailive_cards.py,mmo_vendors.py,mmo_crafting.py,mmo_social.py,mmo_comlink.py,cluster_store.py}, kotor-coop/tests/{test_ailive_councils.py,test_cluster_store.py,test_loot.py,test_mmo_crafting.py,test_mmo_vendors.py,test_perf_and_hardening.py}
commits: arch(ARCH-1) pending push on main
validation: Targeted 7 suites (67 passed, 0 warnings); full `python -m pytest tests -q --tb=short` (2144 passed, 0 failed, 0 warnings, ORPHAN_ENGINE_COUNT=0).
---

# [ARCH-1] Non-Blocking AI Councils, Bounded Runtime State Pruning, SQLite Scale & Test Hygiene

## Problem

`[REPRODUCED]` Architecture review identified coordinator-loop blocking, unbounded memory/database growth under long-running dedicated servers, and minor UI/test polish defects:
1. `SandboxClusterCoordinator.step_all()` (`sandbox_cluster.py:1575`) executes `council_mgr.maybe_tick_census()` synchronously on the main tick thread, potentially blocking shard ticks, cross-shard chat relay, transfers, and RCON (15s timeout) for up to `120s` when remote LLM APIs respond slowly.
2. Unbounded runtime maps grow without eviction across multi-day uptime: `_pending_menus`, `_last_hud_sent`, `_negotiations`, cooldown dicts (`_unstuck_cd`, `_rest_cd`, `_rally_cd`, `_sealed_transit_cd`), `SandboxAiRouter._player_cooldowns`, `_expected_shard_for_player`, hibernated shard metrics (`_shard_tick_state`, `_shard_cached_npcs`), `NpcCardStore._cache`, `CraftingManager.sessions`, and `active_tariffs` (only pruned lazily on read); `_chat_seen_seqs` clears wholesale at `4096` causing a replay burst, and `coopchat` overlap assumes `< 100` lines/tick.
3. Persistent SQLite churn (`cluster_store.py:726-787`, `mmo_vendors.py`, `mmo_crafting.py`, `mmo_social.py`): closed/expired vendor listings, completed work orders, `crafted_ledger` entries, and arbitrary `GuildManager.invites` never age out, and vendor saves wipe & rewrite the full `vendor_listings` table on every save.
4. `open_influence_book_menu` (`mmo_comlink.py:470`) slices *casus belli* mid-word at `[:64]`, and `tests/test_loot.py::test_doing_door` returns a `dict` instead of asserting cleanly (causing persistent pytest warning).

## Scope & Target Functions

- `kotor-coop/kotor_player2/ailive_councils.py` & `sandbox_cluster.py`: asynchronous council sitting dispatch on `ai_router` executor + non-blocking decree drain inside `step_all()` (`<= 50ms` tick impact)
- `kotor-coop/kotor_player2/sandbox_server.py`, `sandbox_cluster.py`, `ailive_cards.py`, `mmo_crafting.py`, `mmo_social.py`: periodic TTL pruning sweeps, LRU bound on `NpcCardStore._cache`, shard-hibernate cleanup, ordered partial eviction on `_chat_seen_seqs`, and capped `GuildManager.invites`
- `kotor-coop/kotor_player2/cluster_store.py` & `mmo_vendors.py`: archival/pruning of terminal vendor listings/work orders + targeted row upserts instead of full-table wipe-and-rewrite
- `kotor-coop/kotor_player2/mmo_comlink.py` & `tests/test_loot.py`: word-boundary Influence Book preview clipping + clean assertion in `test_doing_door`

## Design & Contracts

- Never run blocking HTTP LLM calls synchronously inside `step_all()`; submit council sittings onto `ai_router`'s background worker pool (preserving deterministic `stage1_offline` execution when unconfigured/disabled) and apply validated decrees on completion.
- Bound every in-memory map by player disconnect / shard hibernate / idle TTL and cap persistent historical logs/invites without breaking active player inventories, listings, or crafting state.

## Acceptance Criteria

- `step_all()` stays below `< 0.10s` even when remote LLM Council calls sleep 10+ seconds in tests.
- Multi-hour simulated player churn keeps runtime dicts (`_negotiations`, cooldowns, `_chat_seen_seqs`, `NpcCardStore._cache`, hibernated shard maps, `invites`) strictly bounded.
- Full `python -m pytest tests -q` completes with `0` failures and `0` `PytestReturnNotNoneWarning` warnings.

## Negative & Edge-Case Checks

- Duplicate concurrent council sitting dispatches for the same faction are deduplicated while a sitting is in flight.
- Pruning stale cooldowns, abandoned negotiations, or closed listings never deletes active online player sessions or in-flight escrow items.

## Validation

- Targeted 7 suites (`test_ailive_councils.py`, `test_cluster_store.py`, `test_mmo_vendors.py`, `test_mmo_crafting.py`, `test_perf_and_hardening.py`, `test_loot.py`, `test_spec_sheets.py`): `67 passed in 20.28s`, `0` warnings.
- Full regression `python -m pytest tests -q --tb=short`: `2144 passed in 237.16s`, `0` failed, `0` warnings, `ORPHAN_ENGINE_COUNT=0`.
