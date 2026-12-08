---
id: PERF-2
title: Event-Driven Dedicated IPC, Presentation Skip, Coalesced Step/HUD Bundle & Parallel Shard Tick
repo: kotor-unscripted
milestone: v0.9.0-alpha-hardening
status: Done
labels: performance, cluster, dedicated, engine, spec-sheet, repo:kotor-unscripted
source_ref: kotor-coop/engine/src/apps/engine/controlprotocol.h, kotor-coop/engine/src/apps/engine/controlprotocol.cpp, kotor-coop/engine/src/apps/engine/controlchannel.h, kotor-coop/engine/src/apps/engine/controlchannel.cpp, kotor-coop/engine/src/apps/engine/engine.cpp, kotor-coop/engine/src/libs/game/game.cpp, kotor-coop/engine/src/libs/game/coopfree.cpp, kotor-coop/kotor_player2/engine.py, kotor-coop/kotor_player2/sandbox_server.py, kotor-coop/kotor_player2/mmo_director.py, kotor-coop/kotor_player2/mmo_transit.py, kotor-coop/kotor_player2/sandbox_cluster.py
commits: main (Tier 1 Server Performance Wave)
validation: validation/2026-12-08-perf2-perf3-net4-benchmark.json (all_passed=True, orphans=0; idle GW step_all p95 53.92->3.61ms [14.94x], 4-shard idle p95 320.74->14.43ms [22.23x], 8-shard idle p95 29.8ms; 3-shard/2-client combat soak step_all p50 272.65->8.09ms [33.7x], p95 351.10->14.7ms [23.88x], max 438.10->32.42ms; soak IPC total 16707->1839ms, aoe_resolve avg 30.78->0.204ms, sethp 30.49->0.156ms, mmo_hud_batch 0.268ms avg, dumpobject 59->0), C++ GTest (355/355 Coop/Dedicated/control_protocol/NoStory), full pytest (2151 passed)
---

# [PERF-2] Event-Driven Dedicated IPC, Presentation Skip, Coalesced Step/HUD Bundle & Parallel Shard Tick

## Problem

Full-scale live hardware profiling (`validation/2026-12-08-fullscale-load-profile.json`, `6e376ab`) exposed four compounded server-loop bottlenecks:
1. `Engine::run()` on `--dedicated` sleeps blindly for fixed `16.67ms` frames (`std::this_thread::sleep_for`, hitting `15.6ms` Windows timer resolution) without waking on incoming `ControlChannel` TCP commands and without enabling `TCP_NODELAY` on accepted sockets, forcing every `Channel.cmd()` roundtrip to stall `17–30ms` (`705` IPC calls consumed `16,707ms` during a `25s` soak).
2. Dedicated shards run full `60 Hz` `GameplayRandomForbidden` presentation work in `Game::update()` (`presentInterpolation`, `updateCamera`, `gui->update`, `updateVisualEffects`, `updateSceneGraph`, `updateDrawDebug`, `updateMusic`) and never lower tick rate when `clients == 0`, causing `4` empty shards to take `320.74ms p95` (`~3.3 Hz`) for `step_all()`.
3. Each occupied combat shard tick issues multiple sequential console calls (`dumpstate 1000`, `netstatus`, `coopsandbox poll_events`, per-guest `dumpobject`, and per-client `mmo_hud_to`) serially across all shards (`p95 = 351.10ms`, `max = 438.10ms`).
4. `SandboxClusterCoordinator.step_all()` steps all shard daemons sequentially on one thread instead of overlapping per-shard IPC across threads.

## Scope & Target Functions

- `kotor-coop/engine/src/apps/engine/controlprotocol.{h,cpp}` & `controlchannel.{h,cpp}`: add condition-variable `ControlQueue::waitForRequestUntil`, `ControlQueue::notifyStop`, `ControlChannel::waitForCommandUntil`, and `TCP_NODELAY` on accepted control sockets.
- `kotor-coop/engine/src/apps/engine/engine.cpp`: replace blind `sleep_for` on `--dedicated` with wakeable `waitForCommandUntil` loop and adaptive tick rate (`60 Hz` booting, `30 Hz` occupied, `10 Hz` idle `InGame` with `0` clients).
- `kotor-coop/engine/src/libs/game/game.cpp`: gate out dedicated `updateMusic` and `InGame` presentation block (`presentInterpolation`, camera, floating text, GUI/VFX/scene graph update).
- `kotor-coop/engine/src/libs/game/coopfree.cpp`: implement `coopsandbox step_bundle [radius] [include_actions]` (combining `dumpstate`, `netstatus`, `poll_events`, and active guest `actions` queues) and `coopsandbox mmo_hud_batch <base64_json>`.
- `kotor-coop/kotor_player2/engine.py`, `sandbox_server.py`, `mmo_director.py`, `mmo_transit.py`, `sandbox_cluster.py`: thread-safe `Channel._io_lock`, `step_bundle` + `mmo_hud_batch` with legacy fallbacks, and parallel `step_all()` via bounded `ThreadPoolExecutor`.

## Design & Contracts

- **Event-Driven Wake & Immediate Sync Replies:** Incoming control requests wake `Engine::run` via `std::condition_variable` immediately; synchronous control commands reply inside the sleep wait without waiting for the next timer quantum. Multi-frame commands (`_captureRequest`, `_scriptPauseFrames`, `hasCommandBlocker`, `dedicated->shuttingDown()`) exit the wait immediately to advance frames.
- **Adaptive Dedicated Tick Cadence:** Boot/transition runs at `60 Hz`; active dedicated shards with connected players run at `30 Hz`; idle `InGame` shards with `0` connected players run at `10 Hz`.
- **Single-Trip IPC With Mock/Legacy Fallback:** `SandboxServerDaemon.step()` tries `coopsandbox step_bundle` and falls back permanently on unsupported hosts (`_supports_step_bundle = False`); `_publish_mmo_hud` batches dirty clients into `coopsandbox mmo_hud_batch` (bounded to `<= 32` entries / `<= 42 KB` base64 per chunk) and falls back cleanly on unsupported hosts (`_supports_hud_batch = False`).
- **Thread-Safe Parallel `step_all()`:** `Channel.cmd()` acquires `self._io_lock`, and shared coordinator state (`_boot_lock`, `_log_event`, `_record_error`) is synchronized so concurrent shard stepping cannot interleave sockets or corrupt cluster lists.

## Acceptance Criteria

- Per-call localhost TCP IPC roundtrip drops from `17–30ms` baseline to `< 3ms` median under live dedicated shards.
- Occupied combat shard ticks collapse `dumpstate` + `netstatus` + `poll_events` + per-guest `dumpobject` into `1` `step_bundle` call and multiple dirty HUD pushes into `1` `mmo_hud_batch` call.
- Live `step_all() p95` improves markedly over archived `6e376ab` (`320.74ms` 4-shard idle, `351.10ms` 3-shard/2-client soak) across server-scale and multi-zone benchmarks.

## Negative & Edge-Case Checks

- `ControlQueue::waitForRequestUntil` returns `false` on deadline expiration without commands and wakes immediately on `notifyStop()`.
- `coopsandbox mmo_hud_batch` rejects non-array JSON, >32 entries, oversized payloads (`> 48 KB`), malformed tuples, invalid base64, and invalid HUD JSON without crashing or mutating state.
- Legacy/fake test hosts lacking `step_bundle` / `mmo_hud_batch` fall back transparently with zero regressions across the unit suite.

## Validation

- C++ GTests (`tests.exe --gtest_filter="*Coop*:*Dedicated*:*Control*:*Net*:*NoStory*"`) + staged `engine.exe` verification across `play/fork/{,host,join}/`.
- Targeted + full `pytest tests` (`0` failures, `0` warnings) and live before-vs-after hardware benchmark comparison via `tools/mmo_fullscale_load_benchmark.py`.
