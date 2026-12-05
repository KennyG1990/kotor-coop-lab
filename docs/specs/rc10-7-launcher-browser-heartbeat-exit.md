---
id: RC10-7
title: Clean Launcher Exit via Browser Heartbeat on Edge --app Handoff
repo: kotor-coop-lab
milestone: v0.6.0-rc10
status: Done
labels: ux, launcher, spec-sheet, repo:kotor-coop-lab
source_ref: Orphan python.exe shutdown on Edge --app close
commits: kotor-coop@2bd1d8f
validation: validation/2026-12-04-rc10-stability-and-packaged-updater.json
---

# [RC10-7] Clean Launcher Exit via Browser Heartbeat on Edge --app Handoff

## Problem

When the Launcher opened in Edge `--app` mode and the Edge parent process handed off to an existing Edge instance, closing the window left an orphaned background `python.exe` Launcher process running.

## Scope & Target Functions

- `kotor-coop/kotor_player2/launcher_app.py`: `/api/heartbeat` tracker & idle auto-exit watchdog
- `kotor-coop/kotor_player2/launcher_ui.html`: periodic browser heartbeat beacon & `pagehide` signal

## Design & Contracts

- Emit periodic heartbeat pings from `launcher_ui.html` while the Launcher UI tab is open.
- Exit `launcher_app.py` cleanly after heartbeat timeout ONLY when zero managed game/server child processes are active.

## Acceptance Criteria

- Closing the Launcher Edge `--app` window terminates the idle `python.exe` server promptly while never killing an active game/server child.

## Negative & Edge-Case Checks

- Active server or game subprocess suppresses heartbeat auto-exit until children stop.
- `--no-browser` / headless test mode disables browser heartbeat exit unless explicitly enabled.

## Validation

- Verified in `kotor-coop@2bd1d8f`, `pytest tests/`, and `validation/2026-12-04-rc10-stability-and-packaged-updater.json`.
