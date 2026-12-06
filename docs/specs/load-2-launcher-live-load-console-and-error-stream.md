---
id: LOAD-2
title: Live Progressive Server/Client File-Load & Error Stream in Launcher UI and CLI
repo: kotor-coop-lab
milestone: v0.9.0-alpha-hardening
status: Todo
labels: enhancement, ui, diagnostics, spec-sheet, repo:kotor-coop-lab
source_ref: kotor-coop/kotor_player2/launcher_app.py:865-925,1274-1338, launcher_ui.html, sandbox_cluster.py:334-386
commits: Pending implementation
validation: Pending `pytest tests/test_launcher_server.py` and `browser` subagent live stream verification
---

# [LOAD-2] Live Progressive Server/Client File-Load & Error Stream in Launcher UI and CLI

## Problem

`[REPRODUCED]` `launcher_app.py:865-925,1274-1338` sends server and client process output to flat log files, and `wait_for_dedicated_world` (`sandbox_cluster.py:334-386`) blocks silently for up to 150s before raising one giant `TimeoutError`. Neither the Launcher UI nor standalone CLI lets the user watch which files are loading, which assets are missing, or why startup failed progressively.

## Scope & Target Functions

- `kotor-coop/kotor_player2/sandbox_cluster.py`: `build_dedicated_args`, `wait_for_dedicated_world`, progressive NDJSON telemetry reader + early fatal-abort hook
- `kotor-coop/tools/sandbox_client.py` & `tools/sandbox_server.py`: attach `--load-telemetry` and stream parsed progress/errors to console in real time
- `kotor-coop/kotor_player2/launcher_app.py`: `/api/sandbox/load-events` (SSE or incremental cursor polling JSON endpoint) returning server + client NDJSON events
- `kotor-coop/kotor_player2/launcher_ui.html`: Live Boot & Asset Inspector widget on both Client and Dedicated Server tabs

## Design & Contracts

- Configure every launched server shard and client with an isolated telemetry NDJSON file (`<state_dir>/load-telemetry-<tag>.ndjson`) passed via `LOAD-1` `--load-telemetry`.
- `wait_for_dedicated_world` and `sandbox_client.py` tail the NDJSON stream continuously: immediately abort with exact file + error context upon any `kind="fatal"` or unexpected process exit instead of spinning for 150s.
- Add a clean Live Load & Asset Stream card inside Launcher UI showing:
  - Stage progress bar (`Mount Archives -> Merge K2 -> Load Module -> Network -> Ready`)
  - Live counters (`Loaded`, `Missing`, `Errors`)
  - Filterable scrolling feed highlighting `file_missing` (amber) and `file_error` / `fatal` (red) progressively as files load.

## Acceptance Criteria

- Starting either the Dedicated Server or Connect Client from Launcher UI or CLI streams individual loading stages, loaded/missing file counts, and error lines live in `< 1s` latency without blank waiting screens.

## Negative & Edge-Case Checks

- Launching with an occupied UDP port, invalid K2 folder, or missing module immediately turns the Launcher status badge red with the exact offending path/reason within `< 3s`.
- Stopping a server mid-boot or closing the browser tab terminates SSE/polling streams cleanly without leaking file handles or crashing `launcher_app.py`.

## Validation

- `NO_PROXY=127.0.0.1,localhost python -m pytest tests/test_launcher_server.py` (with new load-event cursor/abort tests).
- `browser` subagent verification inspecting rendered Launcher UI Live Boot Stream during both healthy boot and injected fatal load error, confirmed against `BROWSER_HOST_FACTS`.
