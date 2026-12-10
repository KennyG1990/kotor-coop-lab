---
id: REL-090
title: Launcher UI Full Signoff (KJK-T2-6/BRAND-1/LOAD-2) & v0.9.0-alpha Release Cut
repo: kotor-unscripted
milestone: v0.9.0-alpha-hardening
status: Todo
labels: release, ui, packaging, qa, spec-sheet, repo:kotor-unscripted
source_ref: kotor-coop/kotor_player2/launcher_app.py, kotor-coop/kotor_player2/launcher_ui.html, kotor-coop/tools/package.py, kotor-coop/tools/publish_release.py
commits: Pending implementation
validation: Pending Chromium Launcher UI signoff + SFX installer unpack check + CHAOS-1 Phase B green
---

# [REL-090] Launcher UI Full Signoff (KJK-T2-6/BRAND-1/LOAD-2) & v0.9.0-alpha Release Cut

## Problem

Multiple `v0.9.0` Launcher features (`KJK-T2-6` join codes, `BRAND-1` Persistent Galaxy wording, `START-1` 16-world selector, `SCALE-1` player cap controls) plus upcoming `LOAD-2` live boot streaming require a unified Chromium UI signoff before packaging, and any `v0.9.0-alpha` SFX installer must be gated behind Claude's final `coopBuildVersion` / protocol bump (`MOUNT-2` + `FORMS-4`) and a green `CHAOS-1` Phase B soak so players are never handed mismatched binaries or stale swoop-mount/MMO copy.

## Scope & Target Functions

- `kotor-coop/kotor_player2/launcher_ui.html` & `kotor-coop/kotor_player2/launcher_app.py`: audit & polish copy (removing any remaining stale `MMO` phrasing or retired outdoor swoop mount claims) and run end-to-end Chromium UI inspection
- `kotor-coop/tools/package.py`: build `KotOR-Unscripted-Setup-v0.9.0.exe` (or version-tagged SFX archive) from clean, verified `main` staging (`play/fork/engine.exe` + `kotor_player2/`)
- `kotor-coop/tools/publish_release.py` (only upon explicit release authorization and green gates): verify checksum manifest and release assets
- `kotor-coop/validation/YYYY-MM-DD-rel-090-signoff.json`: share-safe UI, packaging, and SHA-256 verification record

## Design & Contracts

- **Owner:** Antigravity (coordinates via the protocol contract, issue #156 on the agent board, with Claude on final `coopBuildVersion` and `MOUNT-2` player-facing text removal before packaging).
- **Strict Release Gate Sequence:**
  1. **UI Signoff:** Inspect every interactive Launcher view in a live Chromium session (`browser` subagent, `Model="flash"`, verified against `BROWSER_HOST_FACTS`) covering `KJK-T2-6` join codes, `BRAND-1` Persistent Galaxy copy (zero stale MMO or outdoor swoop mount copy), `START-1` 16-world selector, `SCALE-1` player cap controls, and `LOAD-2` Live Boot Stream under both healthy boot and injected fatal error.
  2. **Engine Convergence:** Wait for Claude's `MOUNT-2`, `FORMS-2..4`, and `HOTBAR-2` merges onto `main`, confirm one consistent `coopBuildVersion` + `FORMS-4` wire byte layout, and confirm `CHAOS-1` Phase B, `tools/smoke_reone.py` (`free` & `story`), and `tools/friend_seat_bot_check.py` all pass on that exact commit.
  3. **Packaging & Isolated SFX Verification:** Build SFX installer via `tools/package.py` and verify silent unpacking into an isolated temp directory using PowerShell `Start-Process -FilePath ... -ArgumentList ... -Wait -PassThru` (never detached `& .\dist\...exe`) and validate SHA-256 parity on unpacked binaries/scripts.
- **Safety Boundaries:** Never modify `H:\Games\KoToR Unscripted\`, `Play-KotOR-Coop.cmd`, or `play/host` / `play/join` (pinned upstream v0.5.2 friend co-op stays intact). Never push secrets, binaries, saves, or raw machine paths into Git commits.

## Acceptance Criteria

- Live Chromium `browser` subagent verification passes across all listed Launcher panels with zero console errors, zero clipped dropdowns/layouts, and zero stale outdoor-mount or MMO branding.
- SFX installer unpacks cleanly via `Start-Process -Wait -PassThru` in an isolated directory, matches SHA-256 manifests, and passes a post-unpack dry-run sanity check.

## Negative & Edge-Case Checks

- Packaging is blocked (`BLOCKED`) if `CHAOS-1` Phase B is not green on `HEAD`, if `MOUNT-2` / `FORMS-4` `coopBuildVersion` mismatches exist between staged `engine.exe` and `main`, or if stale local dirty build artifacts exist.
- Detached PowerShell SFX execution hazard is explicitly avoided (`ExitCode == 0` checked synchronously via `Start-Process -Wait -PassThru` before inspecting unpacked files).

## Validation

- `NO_PROXY=127.0.0.1,localhost python -m pytest tests/test_launcher_*.py`
- `browser` subagent (`Model="flash"`) live Chromium verification across Launcher UI panels confirmed via `BROWSER_HOST_FACTS`.
- `Start-Process -Wait -PassThru` isolated installer unpack test + `tools/smoke_reone.py` (`free` & `story`) + `tools/friend_seat_bot_check.py` on the exact packaged SHA-256 build.
