---
id: PERF-1
title: Async Non-Blocking Cold-Shard Boot & Per-Tick IPC Deduplication
repo: kotor-unscripted
milestone: v0.9.0-alpha-hardening
status: Done
labels: bug, performance, cluster, networking, spec-sheet, repo:kotor-unscripted
source_ref: kotor-coop/kotor_player2/sandbox_cluster.py, kotor-coop/kotor_player2/sandbox_server.py, kotor-coop/kotor_player2/mmo_director.py, kotor-coop/kotor_player2/engine.py, kotor-coop/engine/src/libs/game/coopfree.cpp
commits: main (Option A Foundation Hardening wave)
validation: tests/test_perf_and_hardening.py (6/6 passed), C++ GTest 70/70 passed, validation/2026-12-07-perf1-data1-net1-bug11-e2e.json (4/4 live E2E passed; max_boot_tick_ms=94.0ms, steady_ipc_count=3), full pytest suite (2116 passed)
---

# [PERF-1] Async Non-Blocking Cold-Shard Boot & Per-Tick IPC Deduplication

## Problem

In `SandboxClusterCoordinator.request_player_transfer` (`sandbox_cluster.py:796-856`), booting a previously unspawned planet shard (`self.ensure_shard`) runs synchronously inside `step_all()`, stalling combat AI, medbay evacs, boss phases, and chat relays across every other active planet shard for 5-20+ seconds. Additionally, `step_all()` queries `netstatus` and `dumpstate` redundantly right after `daemon.step()` already fetched them, `_poll_force_combos` queries `dumpobject` for safe-zone guests, and `engine.Channel` used unbuffered `buffering=0` sockets (1-byte `recv` syscalls per byte of `dumpstate` JSON), multiplying TCP IPC roundtrips and latency per shard per tick.

## Scope & Target Functions

- `kotor-coop/kotor_player2/sandbox_cluster.py`: asynchronous background `_booting_shards` worker queue in `request_player_transfer` / `_poll_pending_transfers` + bounded multi-shard step overlap + `_relay_cross_shard_chat` consuming `poll_events` messages
- `kotor-coop/kotor_player2/sandbox_server.py` & `engine/src/libs/game/coopfree.cpp`: `coopsandbox poll_events` batching chat/interactions/relay messages and returning captured `(net, dump)` snapshot tuple from `SandboxServerDaemon.step()`
- `kotor-coop/kotor_player2/mmo_director.py`: short-circuit `_poll_force_combos` `dumpobject` polling in safe hubs without active combat entities
- `kotor-coop/kotor_player2/engine.py`: enable `TCP_NODELAY` and `makefile('rb', buffering=65536)` + `sendall` in `Channel`

## Design & Contracts

- **Non-Blocking Cold-Shard Boot:** When a destination shard is offline, `request_player_transfer` queues an async boot task and notifies only the transferring player ("Charting hyperspace coordinates..."), keeping every active shard ticking smoothly until `redirect_guest()` fires upon readiness.
- **Zero Duplicate Per-Tick IPC Queries:** `daemon.step()` returns its freshly fetched `net` and `dump` dictionaries, eliminating extra `netstatus` / `dumpstate` roundtrips per shard inside `step_all()`.

## Acceptance Criteria

- Cold-booting a secondary planet shard keeps active gateway shard `step_all()` tick latency below `0.25s` throughout startup.
- Total TCP console calls per occupied shard per cluster tick drop by >= 50%.

## Negative & Edge-Case Checks

- Failed or timed-out async shard boots clean up partial handles cleanly, report sanitized errors, and notify queued players without leaving orphaned `engine.exe` processes.
- Concurrent players transferring to the same offline destination share a single boot future rather than spawning duplicate shards.

## Validation

- Unit & concurrency suite testing duplicate cold-transfer coalescing, failure cleanup, and non-blocking `step_all()` latency (`tests/test_sandbox_cluster.py` / `tests/test_wave15_hotpath.py`).
- Live multi-shard timing probe confirming active gateway ticks remain `< 250ms` during simultaneous cold shard launch.
