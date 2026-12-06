---
id: LOAD-1
title: Engine Progressive Per-File Load Telemetry (NDJSON) & Live Loading Screen Errors
repo: kotor-coop-player2
milestone: v0.9.0-alpha-hardening
status: Todo
labels: enhancement, diagnostics, ux, spec-sheet, repo:kotor-coop-player2
source_ref: kotor-coop/kotor_player2/sandbox_cluster.py:321, kotor-coop-player2/src/libs/system/renderdiag.cpp, src/libs/game/gui/loadscreen.cpp
commits: Pending implementation
validation: Pending C++ `loadtelemetry` tests + hidden-engine valid/broken module PNG & NDJSON checks
---

# [LOAD-1] Engine Progressive Per-File Load Telemetry (NDJSON) & Live Loading Screen Errors

## Problem

`[REPRODUCED]` Dedicated shards and sandbox clients launch with `--logsev 3` (Error-only) (`sandbox_cluster.py:321`, `tools/sandbox_client.py:51`), while `src/libs/resource/resources.cpp` and `2das.cpp` emit zero progressive file-load events. When archives fail to mount, K2 merges miss rows, modules fail to load, or handshakes reject, players and server admins sit on a blank screen until a 90-150s timeout dumps a wall-of-text error.

## Scope & Target Functions

- `kotor-coop-player2/include/reone/system/loadtelemetry.h` & `src/libs/system/loadtelemetry.cpp`: new thread-safe NDJSON stream writer
- `kotor-coop-player2/src/apps/engine/optionsparser.cpp` & `options.h`: `--load-telemetry <path>` flag
- `kotor-coop-player2/src/apps/engine/engine.cpp`: boot lifecycle stages (`init`, `mount_k1`, `mount_k2`, `merge_2da`, `load_module`, `net_listen`, `net_connect`, `ready`, `fatal`)
- `kotor-coop-player2/src/libs/resource/resources.cpp`, `provider/2das.cpp`, `provider/models.cpp`, `provider/textures.cpp`, `provider/audio.cpp`
- `kotor-coop-player2/src/libs/game/object/module.cpp`, `gui/loadscreen.cpp`, `coopsession.cpp`

## Design & Contracts

- Emit flushed NDJSON records `{ts_ms, kind, stage, resource, source, loaded_count, missing_count, error_count, ms, fatal, detail}` where `kind` is one of `stage | file_loaded | file_missing | file_error | net_stage | ready | fatal`.
- Emit progressive stage updates and missing/failed asset events in real time without changing existing `--logsev` defaults for stdout.
- Update `LoadingScreen` (`LBL_HINT` or non-destructive status line) during active load so human players visually see current stage, loaded/missing counters, and any fatal error message instead of an unresponsive black screen.
- Scrub user home directories and absolute OS profile prefixes from emitted `source`/`detail` fields so telemetry remains share-safe.

## Acceptance Criteria

- Both dedicated hosts and clients with `--load-telemetry <file>` emit live line-by-line stage progression, archive/2DA/module file load counts, missing resource names, and immediate `fatal` diagnostics upon load failure.
- Visible `LoadingScreen` shows live load stage text and surfaces errors on screen rather than staying silent/blank.

## Negative & Edge-Case Checks

- Missing `chitin.key`, invalid `--k2game`, or nonexistent module `.rim` emits `kind="fatal"` with exact filename and terminates cleanly within `< 2s` instead of hanging.
- High-volume module loads throttle verbose `file_loaded` batching (or stream lock-free/line-buffered) so normal startup latency increases by `< 5%`.
- Unwritable `--load-telemetry` path logs a single non-fatal warning and never crashes the engine.

## Validation

- C++ unit tests verifying NDJSON schema, counters, and path scrubbing.
- Hidden-engine capture of `LoadingScreen` plus live verification of both a clean module load and an intentionally corrupted/missing module error path.
