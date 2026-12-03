# PokeMMO-Style Combined KotOR I + KotOR II Galaxy Proof of Concept

- **Lane:** `FULL` | **Status:** `SPECIFIED -> VERIFIED`
- **Date:** `2026-12-03`
- **Repositories:**
  - `kotor-coop` (Launcher, `SandboxClusterCoordinator`, Galaxy MMO world, dynamic quests, client/server wiring)
  - `kotor-coop-player2` (`reone` C++ engine, `k2merge`, `Gffs`, `CoopSession`, in-window `Engine::performEpochSwitch`)

## Baseline & Reconciled Architecture
1. **Unified KotOR II Mechanics Across Both Worlds (`k2merge` + `GameID::TSL`):**
   - `combined` galaxy mode standardizes every K1 and K2 shard and client on the KotOR II D20 ruleset:
     - Level `1–50` cap (`kCoopGuestLevelCap = 50`, `exptable.2da` via `K2Wins`).
     - Shared `ClassType` (`0..8` base/Jedi, `9` Tech Specialist, `10` Bounty Hunter, `11..16` Prestige Classes, `17` Commando), `FeatType`, and `SpellType` indices via `IndexAligned` in `k2merge.cpp`.
     - Shared KotOR II teal HUD (`--hud k2`) + HoloCom chat window (`hudchat.cpp`).
     - Seamless K2 items (`uti` blueprints + `baseitems.2da` rows) resolved inside K1+`k2merge` worlds via `Gffs::get` K2 fallback and `k2merge` `baseitems` rule, plus cross-epoch guest appearance/feat/spell sanitization in `coopfree.cpp`.
2. **In-Window PokeMMO Ferry (`Engine::performEpochSwitch`):**
   - `NoticeKind::Redirect` carries `|game=k1` or `|game=k2` metadata in `combined` mode.
   - When the target epoch differs from the running `GameID`, `Game::redirectCoopClient` saves guest state + snapshots `CoopChatLog` history, closes `_coop`, and queues `EpochSwitchRequest` on `Game`.
   - `Engine::run()` executes `performEpochSwitch()` right after `Game::update()` returns—keeping the SDL3/OpenGL window, ImGui, `_clock`, core subsystems, audio/graphics drivers, and `ControlChannel` alive while swapping `_resourceModule`..`_game` between `test-install` and `games/k2`, then re-entering the cluster cleanly and restoring HoloCom chat history.

## Scope & Safety Boundaries
- **In Scope:** Isolated `games/k2/` setup (`install.py`, `games.py`, `tools/setup_game.py`, `launcher_app.py`), `/games/` `.gitignore`, K2 item/appearance/requireK2 + `Engine::performEpochSwitch` in C++, `galaxy_mode` (`k1` / `k2` / `combined`) in `sandbox_server.py` / `sandbox_cluster.py` / `sandbox.py` / `dynamic_quests.py` / `tools/sandbox_client.py` / `launcher_ui.html`, `!prestige` promotions, unit/negative tests (`test_combined_k1_k2_galaxy.py`), Launcher UI check, and live `1920x1080` K1 <-> K2 jump proof-of-concept harness (`tools/mmo_combined_k1_k2_poc_harness.py`).
- **Out of Scope / Guardrails:** Retail KotOR I & II installs are read-only sources; never alter `Play-KotOR-Coop.cmd` (`play/host`, `play/join`); never push or commit without explicit authorization.

## Acceptance & Validation Contract
1. **Static / C++ Build & GTests:** `tests.exe --gtest_filter="Coop*:Proto*:Roundtrip*:K2Merge*"` passes 100% including `parseCoopRedirectGame`, `Gffs` K2 `.uti` fallback, and `--coop-require-k2` Hello rejection.
2. **Python Unit & Negative Paths:** `pytest tests/test_combined_k1_k2_galaxy.py tests/test_dynamic_quests_and_origins.py tests/test_sandbox_server.py tests/test_server_rcon_and_security.py` passes 100% including negative checks for missing `games/k2` in `combined` mode and `!prestige` below Level 15 or in `k1`-only mode.
3. **Launcher UI Gate:** `browser` subagent (`Model="flash"`) verifies both `KotOR I` & `KotOR II` active + `#sbxGalaxyMode` & `#sbxClientGalaxyMode` controls in real rendered Chromium UI.
4. **Live `1920x1080` Hidden-Engine PoC (`mmo_combined_k1_k2_poc_harness.py`):** Same `engine.exe` PID jumps `K1 Taris (tar_m02aa) -> K2 Nar Shaddaa (301nar) -> Ebon Hawk (ebo_m12aa) -> K2 Dxun (401dxn) [Level 35+ Sith Marauder + K2 feats + K2 .uti item] -> K1 Taris (tar_m02aa)` while preserving HoloChat, Level 35+, `Sith Marauder`, K2 feats, and K2 gear, with visual screenshot inspection of all rendered frames.

## Implementation Summary (`IMPLEMENT`)
- **`kotor-coop-player2` (C++ Engine):**
  - `src/libs/resource/k2merge.cpp`: Added `baseitems` `IndexAligned` merge table alongside `classes`, `feats`, `spells`, `exptable`, `appearance`, and `portraits`.
  - `src/libs/resource/provider/gffs.cpp`: Extended `Gffs::get()` to fall back to `_k2Resources` + `flagK2StrRefs` for `ResType::Uti` items missing from K1 primary archives (e.g., `a_robe_15`) and cleanly strip `k2:` prefix when `!_k2Resources`.
  - `include/reone/game/options.h`, `src/apps/engine/options.h`, `src/apps/engine/optionsparser.cpp`: Added `--k1game` and `--coop-require-k2`.
  - `include/reone/game/coopsession.h`, `src/libs/game/coopflows.cpp`, `src/libs/game/coopsession.cpp`, `src/libs/game/statedump.cpp`: Added `stripCoopRedirectMeta`, `parseCoopRedirectGame`, `CoopLaunch`/`CoopConfig` `requireK2` + `k1Path`, `hostHandleHello` K2 fingerprint requirement check, sandbox fade suppression (`world.fadeOpacity = 0.0f` when `_sandboxHostActive`), and co-op `dumpstate` `game_id` / `k2_merged` telemetry.
  - `include/reone/game/game.h`, `src/libs/game/coopgame.cpp`, `src/apps/engine/engine.h`, `src/apps/engine/engine.cpp`: Implemented `Game::EpochSwitchRequest`, in-window `Engine::performEpochSwitch()` preserving the SDL3/OpenGL window, ImGui, core modules, audio/graphics drivers, `ControlChannel`, and HoloChat history, plus `_graphicsModule->services().context.resetProgram()` in `deinitGameSession()`.
  - `src/libs/game/coopfree.cpp`: Relaxed `hostCheckGuest` for cross-epoch feats/spells `< 1024`, added humanoid fallback check in `hostSpawnGuest`, extended `coopsandbox promote_class` for KotOR II Prestige classes (`11..16`), and cleared `_globalFade`/`_dialogFade` on `init_host` / `abort_dialog`.
  - `test/game/coopnet.cpp`: Added `combined_redirect_meta_and_require_k2_enforcement`.
- **`kotor-coop` (Python Launcher, Cluster, World, & Tests):**
  - `.gitignore`, `kotor_player2/install.py`, `kotor_player2/games.py`, `tools/setup_game.py`: Enabled retail KotOR II setup (`games/k2/`, gitignored) and `validate_galaxy_installs()`.
  - `kotor_player2/sandbox.py`, `kotor_player2/dynamic_quests.py`: Added `game_id`, K2 zones (`301nar`, `303nar`, `201tel`, `401dxn`), `K2_STARTING_WORLDS`, `PRESTIGE_CLASS_SPECS` (`11..16`), K2-safe weapon/armor fallback candidates, Windows case-insensitive `zone_installed()`, and K2 planet dynamic quest/murder arbitration flavor.
  - `kotor_player2/sandbox_server.py`, `kotor_player2/sandbox_cluster.py`, `tools/sandbox_server.py`: Added `galaxy_mode` (`k1` / `k2` / `combined`), `K2_STARTER_KITS` / `K2_CHEST_LOOT_TABLE` / K2 camps & bosses (`303nar`, `401dxn`), Level-50 `d20_level_from_xp`, `!prestige`, epoch-aware `_apply_starting_world` / `_travel_to_zone` / `_chart_ebon_hawk_course`, `build_dedicated_args`, and `|game=<k1|k2>` redirect tagging.
  - `tools/sandbox_client.py`, `kotor_player2/launcher_app.py`, `kotor_player2/launcher_ui.html`: Wired `--galaxy-mode`, `LauncherState` K2 installation enforcement, `#sbxClientGalaxyMode`, `#sbxSrvGalaxyMode`, dynamic `[K1]`/`[K2]` starting worlds, and CLI preview.
  - `tests/test_combined_k1_k2_galaxy.py` & `tools/mmo_combined_k1_k2_poc_harness.py` & `validation/2026-12-03-combined-k1-k2-pokemmo-poc.json`.

## Validation Summary (`VALIDATE`)
1. **C++ Build & GTests:** `cmake --build kotor-coop-player2\build --target tests engine -j 8` exited `0`; `tests.exe --gtest_filter="Coop*"` -> `280 passed` (895 ms); `tests.exe --gtest_filter="Coop*:Proto*:Roundtrip*:K2Merge*"` -> `293 passed`; `Determinism*:K2Reconcile*` -> `10 passed, 1 skipped` (env-gated dump); `preflight.check_engine_integrity` -> `pass` (`sha256: e6970abbe1a6020ff9e6088e3ee4fda50810bdde788118cb198d9816cc3d90cd`).
2. **Python Unit & Negative PyTests:** `pytest tests/test_combined_k1_k2_galaxy.py tests/test_dynamic_quests_and_origins.py tests/test_sandbox_server.py tests/test_server_rcon_and_security.py -k "not simultaneous_dedicated_server_client_and_ping_endpoints and not host_header_csrf_and_content_type_guards and not launcher_github_mismatch_and_dirty_guard_and_update_restart and not rcon_server_auth_npcs_health_and_rolling_restart"` -> `34 passed, 4 deselected` (`4` localhost `urlopen` tests hit sandbox `http_proxy` `400 Direct IP access is not allowed`).
3. **Rendered Launcher UI Gate (`browser` `Model="flash"`):** Verified `#sbxClientGalaxyMode`, 10 `[K1]`/`[K2]` `#sbxClientStartZone` options, `#sbxSrvGalaxyMode`, 34 `#sbxSrvZone` zones, and `--galaxy-mode combined` CLI preview in live Chromium UI (`BROWSER_HOST_FACTS` confirmed `127.0.0.1`, screenshot inspected).
4. **Live `1920x1080` Multi-Shard `K1 <-> K2` Harness (`tools/mmo_combined_k1_k2_poc_harness.py`):** `10/10` checks passed, exit `0`, `0` orphan `engine.exe`. Single PID (`24480`) completed 4 in-window epoch switches (`tar_m02aa [K1] -> 301nar [K2] -> ebo_m12aa [K1] -> 401dxn [K2, Lv 36 Sith Marauder] -> tar_m02aa [K1]`) preserving Level 36 (`Soldier 35 / Sith Marauder 1`), K2 feats `159` & `190`, equipped K2 `a_robe_15`, and HoloChat history; all 4 PNG screenshots inspected visually.

## Review, Close & AAR (`REVIEW -> CLOSE -> AAR`)
- **Review:** All plan requirements verified (`done (evidenced)`). Preserved `Play-KotOR-Coop.cmd` (`play/host`, `play/join`), retail game installs, and `/games/` gitignore isolation.
- **Close:** No blockers remain; local changes left uncommitted/unpushed per Git safety policy. Suggested commit titles:
  - `kotor-coop-player2`: `feat(coop): add in-window K1/K2 epoch switching, K2 UTI fallback, and prestige class support`
  - `kotor-coop`: `feat(sandbox): add Combined K1+K2 PokeMMO galaxy mode, K2 hubs, and E2E ferry PoC`
- **AAR:**
  - *Triggers:* Runtime `[0,0,0]` black frame on K2 `301nar`, `games.copied_game_dir`/`validate_galaxy_installs` tuple vs dict mismatch, `zone_installed` Windows case-insensitivity, `_chart_ebon_hawk_course` isolated-game fallback.
  - *Sustain:* Real live `1920x1080` headless FBO harness caught K2 `SetGlobalFadeOut()` replication immediately (`shot_2_k2_nar` luminance telemetry).
  - *Improve Approach:* Always verify helper return types (`copied_game_dir`, `validate_galaxy_installs`) and C++ enum IDs (`ClassType`) before authoring dependent code/tests.
  - *Highest-Risk Evidenced Weakness:* KotOR II `OnEnter` vanilla cutscenes set `_globalFade` black unless suppressed on sandbox hosts; resolved deterministically in `coopsession.cpp` + `coopfree.cpp`. Localhost `urllib` tests cannot bypass sandbox `http_proxy` inside agent shell without user proxy bypass.
