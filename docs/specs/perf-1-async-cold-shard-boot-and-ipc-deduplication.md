---
id: PERF-1
title: Async Non-Blocking Cold-Shard Boot & Per-Tick IPC Deduplication
repo: kotor-unscripted
milestone: v0.9.0-alpha-hardening
status: Todo
labels: bug, performance, cluster, networking, spec-sheet, repo:kotor-unscripted
source_ref: kotor-coop/kotor_player2/sandbox_cluster.py, kotor-coop/kotor_player2/sandbox_server.py
commits: Pending implementation
validation: Pending multi-shard latency benchmark and concurrent cold-boot harness
---

# [PERF-1] Async Non-Blocking Cold-Shard Boot & Per-Tick IPC Deduplication

## Problem

In `SandboxClusterCoordinator.request_player_transfer` (`sandbox_cluster.py:796-856`), booting a previously unspawned planet shard (`self.ensure_shard`) runs synchronously inside `step_all()`, stalling combat AI, medbay evacs, boss phases, and chat relays across every other active planet shard for 5-20+ seconds. Additionally, `step_all()` queries `netstatus` and `dumpstate` redundantly right after `daemon.step()` already fetched them, multiplying TCP IPC roundtrips per shard per tick.

## Scope & Target Functions

- `kotor-coop/kotor_player2/sandbox_cluster.py`: asynchronous background `_booting_shards` worker queue in `request_player_transfer` / `_poll_pending_transfers` + bounded multi-shard step overlap
- `kotor-coop/kotor_player2/sandbox_server.py`: return captured `(net, dump)` snapshot tuple from `SandboxServerDaemon.step()` so `step_all()` reuses fresh tick telemetry without duplicate TCP roundtrips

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
