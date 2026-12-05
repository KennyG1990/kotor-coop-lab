---
id: KJK-T1-3
title: One-Click F12 Bug-Report Bundle (Engine Hotkey + Sanitized .zip Exporter)
repo: Both
milestone: kjk-tier1
status: Done
labels: enhancement, qa, launcher, spec-sheet, repo:Both
source_ref: kjk-engine/kjk docs/BUG-REPORTS.md, crates/game/src/report.rs (MIT)
commits: kotor-coop-player2@8d49e72, kotor-coop@fd2e166
validation: validation/2026-12-04-kjk-tier1-fixes-and-f12-report.json
---

# [KJK-T1-3] One-Click F12 Bug-Report Bundle (Engine Hotkey + Sanitized .zip Exporter)

## Problem

Remote testers lacked an effortless way to capture the exact frame, zone breadcrumbs, and sanitized logs when a bug occurred without manually zipping files or leaking API keys/usernames/WAN IPs.

## Scope & Target Functions

- `kotor-coop-player2/src/libs/game/game.cpp`: `F12` hotkey & `bugreport [note...]` console command (`KOTOR_BUGREPORT_DIR`)
- `kotor-coop/kotor_player2/diagnostics.py`: `export_bug_report_zip` (TGA->PNG conversion, secret/WAN scrubber, 20 MB cap, pruning)
- `kotor-coop/kotor_player2/launcher_app.py` & `launcher_ui.html`: `/api/sandbox/report-issue` (`mode: 'export_zip'`) & **Export Bug Report (.zip)** button

## Design & Contracts

- Pressing `F12` in-game captures `f12-<stamp>-<seq>.tga` via `_captureRequest` plus sanitized JSON breadcrumbs (module, area, coords, HP, coop role, conversation state, note).
- Launcher packages the latest screenshot, breadcrumbs, and scrubbed server diagnostics into a `.zip` ready to attach to a GitHub Issue.

## Acceptance Criteria

- `F12` writes screenshot + breadcrumbs JSON in-game; Launcher exports a clean `< 20 MB` `.zip` containing zero secrets, paths with usernames, or public WAN IPs.

## Negative & Edge-Case Checks

- Synthetic secrets/API keys/home paths injected into logs are scrubbed out of every exported `.zip` member (asserted by `pytest`).

## Validation

- Verified via hidden-engine `F12` capture (`qa-tier1-f12-capture.png`), `browser` subagent UI inspection (`final_step_59.png`, `final_step_69.png`), and `pytest` in `validation/2026-12-04-kjk-tier1-fixes-and-f12-report.json`.
