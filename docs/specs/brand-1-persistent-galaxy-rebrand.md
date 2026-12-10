---
id: BRAND-1
title: Rebrand Player-Facing MMO Copy to Persistent Galaxy
repo: kotor-unscripted
milestone: v0.9.0-alpha-hardening
status: Done
labels: enhancement, ux, docs, spec-sheet, repo:kotor-unscripted
source_ref: kotor-coop/{README.md,kotor_player2/{launcher_ui.html,launcher_app.py,sandbox_server.py,mmo_directory.py,dynamic_quests.py,network_access.py},engine/src/libs/game/{coopgame.cpp,coopsession.cpp}}
commits: See validation/2026-12-10-load1-load2-launcher-ui-signoff.json & Project #9
validation: VERIFIED (validation/2026-12-08-brand1-scale1-persistent-galaxy-32p.json + validation/2026-12-10-load1-load2-launcher-ui-signoff.json): pytest + C++ GTests + live Chromium Persistent Galaxy branding signoff (0 console errors)
---

# [BRAND-1] Rebrand Player-Facing MMO Copy to Persistent Galaxy

## Problem

Calling a self-hosted 16-to-64-player KotOR server an `"MMO"` triggers unfair comparisons to 10,000-player theme-park MMOs (`SWTOR` / `WoW`) during public advertising, even though the architecture is actually a BioWare Neverwinter Nights–style **Persistent World / Persistent Galaxy** server with sharded planets, AI-driven companions/NPCs, crafting, conquest, and cooperative raids.

## Scope & Target Functions

- Player-facing UI & docs: `README.md`, `kotor_player2/launcher_ui.html`, `kotor_player2/sandbox_server.py` (default `server_name` & NPC system prompt), `kotor_player2/dynamic_quests.py` (LLM prompts), `kotor_player2/network_access.py` (UFW rule comment), and C++ console help/info strings (`engine/src/libs/game/coopgame.cpp`, `engine/src/libs/game/coopsession.cpp`).
- Explicitly out of scope (preserve zero-churn backwards compatibility): internal module/file names (`mmo_*.py`), CSS/DOM IDs, `<option value="standard">`, and wire protocol commands (`coopsandbox:mmo_hud_to`).

## Design & Contracts

- Replace all player-visible `"MMO"` labels in Launcher UI (`Server Browser`, `Sandbox` modal, `Preset`, `XP`, `Jedi Unlock`, connect banner), `README.md` (`Persistent Galaxy` badge, table & FAQ), LLM server prompts, and C++ console strings with **Persistent Galaxy** framing.
- Preserve `"standard"` preset value and `"0.5"` / `"8"` `<option value="...">` values so saved server configs migrate seamlessly.

## Acceptance Criteria

- Zero player-facing `"Standard MMO"`, `"MMO Slow Burn"`, `"MMO galaxies"`, `"KotOR Unscripted MMO"`, or `"real-time MMO mode"` strings remain in rendered Launcher HTML or `README.md`.
- Existing server config files using preset `"standard"` continue loading cleanly without error.

## Negative & Edge-Case Checks

- `apply_server_preset(cfg, 'standard')` and Launcher preset dropdown selection (`value="standard"`) still apply identical gameplay tuning with the updated display label.
- Tests (`test_launcher_server.py`, `test_vps_portability_and_deploy.py`) fail if legacy `"MMO"` UI labels or UFW comments regress.

## Validation

- Evidence JSON: `validation/2026-12-08-brand1-scale1-persistent-galaxy-32p.json`
- Python & HTTP markup (`VERIFIED`): `pytest tests/test_sandbox_server.py tests/test_server_directory.py tests/test_launcher_server.py tests/test_vps_portability_and_deploy.py tests/test_perf_and_hardening.py tests/test_mmo_ops_groups.py tests/test_mmo_adversarial_stress.py tests/test_spec_sheets.py -q` -> `78 passed in 66.25s`, `0` whole-word `\bMMO\b` matches in `kotor_player2/launcher_ui.html` or `README.md`.
- C++ GTests (`VERIFIED`): `4161 PASSED`, `13` pre-existing `SKIPPED`, `0 FAILED`.
- Rendered Launcher Chrome UI (`VERIFIED`): Live headless Chromium verification (`0` console errors) confirmed `#openSandboxModalBtn` (`Galaxy Sandbox`), modal title (`Persistent Galaxy — Client & Dedicated Server`), `#coopJoinModal` subtitle (`Persistent Galaxy (Dedicated)`), and server preset (`Standard Persistent Galaxy`) contain zero legacy `"MMO"` or outdoor swoop-mount text; recorded in `validation/2026-12-10-load1-load2-launcher-ui-signoff.json`.
