---
id: RC10-6
title: Packaged GitHub Release Auto-Updater & --delay-ms Swap
repo: kotor-coop-lab
milestone: v0.6.0-rc10
status: Done
labels: enhancement, packaging, updater, spec-sheet, repo:kotor-coop-lab
source_ref: Packaged KotOR-Unscripted-Setup self-updater
commits: kotor-coop@3d82360, kotor-coop@2bd1d8f
validation: validation/2026-12-04-rc10-stability-and-packaged-updater.json
---

# [RC10-6] Packaged GitHub Release Auto-Updater & --delay-ms Swap

## Problem

Players running packaged Windows installs had no safe in-place way to pull newer GitHub Releases, verify archive integrity, or replace locked `.exe` binaries without failing on file locks.

## Scope & Target Functions

- `kotor-coop/kotor_player2/updater.py` & `launcher_app.py`: `/releases/latest` check & installer launch
- `kotor-coop/installer/`: `KOTORUNS` trailer verification, `--delay-ms`, identical-file fast-skip, `MoveFileExW` `.old_update` rename-aside

## Design & Contracts

- Poll GitHub `/releases/latest` metadata, compare release tag, download `KotOR-Unscripted-Setup-*.exe`, and verify embedded `KOTORUNS` payload trailer before execution.
- Launch installer with `--delay-ms` so the exiting Launcher releases locks, and rename any still-locked binaries to `.old_update` via `MoveFileExW`.

## Acceptance Criteria

- Packaged installs detect newer releases, verify payload magic trailer, cleanly replace binaries in place, and restart cleanly.

## Negative & Edge-Case Checks

- Corrupted or missing `KOTORUNS` trailer aborts update before touching installed binaries.
- Network failure on `/releases/latest` leaves the current installation untouched.

## Validation

- Verified via `Start-Process -Wait -PassThru` packaged updater tests in `validation/2026-12-04-rc10-stability-and-packaged-updater.json`.
