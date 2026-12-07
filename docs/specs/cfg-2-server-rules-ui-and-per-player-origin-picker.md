---
id: CFG-2
title: Dedicated Server Gameplay Rules UI (CFG-1) and Per-Player Character Origin Planet Selection
repo: kotor-coop
milestone: v0.8.0-release-readiness
status: Done
labels: enhancement, launcher, config, ux
source_ref: kotor-coop/kotor_player2/{launcher_app.py,launcher_ui.html,sandbox_server.py}
commits: 857d335 (main)
validation: 30 passed (test_launcher_server + test_sandbox + test_sandbox_server), browser live UI (final_step_8.png)
---

# [CFG-2] Dedicated Server Gameplay Rules UI (CFG-1) and Per-Player Character Origin Planet Selection

## Problem

1. The Dedicated Server (Host / VPS) UI (`#sandboxServerPane` in `launcher_ui.html`) exposed a `Starting Planet / Zone` dropdown (`#sbxSrvZone`) and `--zone` in CLI preview, misleading hosts into thinking the server dictates a global starting planet for all connecting players instead of each player picking their own starting world individually upon character creation / first login.
2. Meanwhile, real server-wide gameplay knobs (`SERVER_PRESETS`, `pvp_enabled`, `enemy_hp_multiplier`, `boss_hp_multiplier`, `credit_multiplier`, `loot_drop_multiplier`, `death_credit_penalty_pct`, `starting_credits`, `enforce_raid_attunement`) existed in `SandboxServerConfig` (`CFG-1`) but were missing from the Dedicated Server UI and `launcher_app.py:start_sandbox_server()`.
3. Connecting clients defaulted `sbxClientStartZone` to `manm26aa` instead of `choose`, and `sandbox_server._open_starting_world_menu` only paginated 2 pages (8 worlds), locking out Page 3 (`Dxun 401dxn`) in `combined` mode (9 starting worlds) while allowing empty-arg `!origin` to reopen selection after `origin_chosen=True`.

## Scope & Target Functions

- `kotor-coop/kotor_player2/launcher_app.py`: update `sandbox_server_snapshot()` (remove `--zone` from `cli_preview`, expose `presets=SERVER_PRESETS`, append `--pvp` when enabled) and `start_sandbox_server()` (apply `preset` if non-`custom`, accept full `CFG-1` rule overrides, auto-derive gateway `zone_id` from `galaxy_mode` when omitted).
- `kotor-coop/kotor_player2/launcher_ui.html`: remove `#sbxSrvZone`, add per-player clarification copy, expose `#sbxSrvPreset` + 8 gameplay/combat rule controls, and default `#sbxClientStartZone` to `choose` (`Choose In-Game After Character Creation`).
- `kotor-coop/kotor_player2/sandbox_server.py`: fix general `4`-per-page cyclic pagination in `_open_starting_world_menu()`, pass `allow_already_chosen=False`, use dynamic `Stay (<planet>)` back label, and guard `!origin` whenever `origin_chosen` is already set.

## Design & Contracts

- Starting world selection lives strictly per-player via Launcher Connect Client (`#sbxClientStartZone`) or the automatic in-game `ModMenuScreen` origin chooser (`--coop-start-zone choose` -> `_open_starting_world_menu`), while Dedicated Servers spin up `manm26aa` (K1/Combined) or `301nar` (K2) automatically as internal gateway hub and route additional planet shards on demand.
- Applying a named preset in `start_sandbox_server()` applies `SERVER_PRESETS[preset]` first, then lets explicit field overrides in the same payload take precedence, rejecting unknown presets cleanly (`ValueError`).

## Acceptance Criteria

- Dedicated Server UI has zero global `Starting Planet / Zone` selector, previews CLI without `--zone`, renders `#sbxSrvPreset` and all 8 `CFG-1` gameplay rules cleanly, and Connect Client defaults to `choose` (`Choose In-Game After Character Creation`).
- `start_sandbox_server` applies presets + overrides without requiring `zone_id`, auto-selecting `manm26aa` vs `301nar` cleanly.
- In `combined` galaxy mode (9 worlds), `_open_starting_world_menu` paginates Pages 1 -> 2 -> 3 (`Dxun 401dxn`) within `ModMenuModel` bounds (`<= 5` rows) and blocks `!origin` once chosen.

## Negative & Edge-Case Checks

- Passing an unknown `preset` to `/api/sandbox/start-server` raises `ValueError` / returns HTTP `400` without mutating config.
- Once `origin_chosen=True`, typing `!origin` with no argument or `!_startzone <zone>` refuses relocation rather than giving players free cross-galaxy teleportation.

## Validation

- Unit + API tests in `tests/test_dynamic_quests_and_origins.py` and `tests/test_launcher_server.py` + `tests/test_spec_sheets.py`.
- Live rendered `browser` subagent verification inspecting both Dedicated Server (`preset` auto-fill, zero `--zone`) and Connect Client (`choose` default) tabs.
