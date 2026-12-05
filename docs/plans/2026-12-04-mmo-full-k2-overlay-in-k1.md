# Plan: Full KotOR II Spells, Feats & UI Across KotOR I in MMO Mode

Task: Ensure launching the MMO always runs full KotOR II spells, feats, classes/forms, crafting, level-50 table, and full KotOR II UI across KotOR I zones whenever KotOR II is installed locally (`--hud k2 --k2game <k2_dir> --k2merge 1`), across all MMO entrypoints (Dedicated Server, MMO Client, Solo Sandbox Runner, and Unified Launcher UI), while preserving K1-only fallback when KotOR II is absent and leaving Co-Op Companion mode untouched.
Lane: FULL | Status: VERIFIED

## BASELINE
- `kotor-coop` (`self-directed-build`): `7709d2d` (pre-existing dirty `validation/2026-12-03-dedicated-host-stealth-cross-epoch-mux-and-packaging.json` preserved untouched)
- `kotor-coop-player2` (`self-directed-levelup`): `fe2461a880233fa7a3a73697195f965ab9895cec`
- Engine binaries: `play/fork/{host,join}/engine.exe` (`sha256: 269df35b376f37739c8f1dc8d8b8978fd80ee94e4f63ad9f8be2f499151c31f6`)

## RECONCILE
- C++ engine (`src/apps/engine/engine.cpp`, `src/libs/resource/di/module.cpp`, `src/libs/resource/k2merge.cpp`) already supports full KotOR II UI + merged K2 spells, feats, classes, forms, crafting, and level-50 table inside KotOR I when launched with `--game <k1_dir> --hud k2 --k2game <k2_dir> --k2merge 1`.
- Gap in `kotor-coop` Python MMO stack:
  - `SandboxServerConfig.galaxy_mode` defaulted to `'k1'` in `load_server_config`, `launcher_app._load_sandbox_cfg`, `tools/sandbox_client.py`, and `launcher_ui.html`.
  - In `galaxy_mode='k1'`, `tools/sandbox_client.build_client_args()` passed `--hud k1 --k2merge 0` even when a valid K2 install was present locally, and `sandbox_cluster.build_dedicated_args()` passed `--hud k1` without `--k2game` / `--k2merge 1`.
  - `tools/sandbox_runner.py` (Solo MMO) invoked `GameBridge` without K2 overlay flags (`--hud k1`).
- No capability-map delta outside existing `k2_merge` / Combined Galaxy support; Co-Op Companion (`tools/companion.py`) deliberately kept on `--hud k1`.

## PLAN
1. Add `is_valid_k2_install` and `default_mmo_galaxy_mode` to `kotor_player2/games.py`.
2. Default new/unconfigured MMO configs in `sandbox_server.load_server_config` and `launcher_app._load_sandbox_cfg` to `games.default_mmo_galaxy_mode(root)` (`'combined'` when K2 exists, `'k1'` otherwise).
3. Update `sandbox_cluster.build_dedicated_args` and `tools/sandbox_client.build_client_args`/`main` to activate `--hud k2 --k2game <k2_dir> --k2merge 1` (+ `--coop-require-k2` on host) across K1 shards whenever K2 is installed, falling back cleanly to `--hud k1` with zero `--k2game` when K2 is missing.
4. Add optional `hud`, `k2_dir`, `k2_merge` kwargs to `engine.start_engine` / `GameBridge` and wire `tools/sandbox_runner.py` to enable full K2 overlay when K2 is installed.
5. Update `launcher_ui.html` so `combined` ("Full K2 Spells, Feats & UI across K1 + K2") is first and default when `k2_ready`, with clear `k1` label and JS fallbacks.
6. Update tests, validate live MMO boot in `tar_m02aa`, inspect Launcher UI via `browser` subagent, run full `pytest tests/ -q`, record telemetry JSON, close plan as `VERIFIED`, and commit `kotor-coop`.

## IMPLEMENT
- `kotor-coop/kotor_player2/games.py`: Added `is_valid_k2_install` & `default_mmo_galaxy_mode`.
- `kotor-coop/kotor_player2/sandbox_server.py` & `launcher_app.py`: Routed default `load_server_config(root)` / `_load_sandbox_cfg()` through `games.default_mmo_galaxy_mode`.
- `kotor-coop/kotor_player2/sandbox_cluster.py`: Activated `--hud k2 --k2game <k2_dir> --k2merge 1 --coop-require-k2` on K1 shards when `is_valid_k2_install(k2_dir)` or `combined` mode.
- `kotor-coop/tools/sandbox_client.py`: Activated `--hud k2 --k2game <k2_dir> --k2merge 1` in `build_client_args` whenever K2 is valid (`k1` or `combined`), defaulted `--galaxy-mode` to `default_mmo_galaxy_mode(ROOT)`.
- `kotor-coop/kotor_player2/engine.py` & `tools/sandbox_runner.py`: Added optional `hud`, `k2_dir`, `k2_merge` params (`GameBridge` default stays `--hud k1` for Co-Op Companion; `sandbox_runner.py` enables K2 overlay when K2 is installed).
- `kotor-coop/kotor_player2/launcher_ui.html`: Put `combined` first, added `_defaultMmoGalaxyMode()`, updated fallbacks.
- `kotor-coop/tests/test_combined_k1_k2_galaxy.py` & `tests/test_hardening_rc7.py`: Added positive + negative-path assertions covering all modes, missing K2 fallback, default galaxy selection, and `start_engine` K2 overlay vs Co-Op default.
- Deliberately unchanged: Co-Op Companion (`tools/companion.py`), pre-existing `validation/2026-12-03-dedicated-host-stealth-cross-epoch-mux-and-packaging.json`, and `SandboxServerConfig` dataclass default field `'k1'` (so isolated config unit tests remain backward-compatible).

## VALIDATE
- Focused suite -> `python -m pytest tests/test_combined_k1_k2_galaxy.py tests/test_hardening_rc7.py -v` -> `10 passed, 0 failed` (`9.80s`).
- Live hidden-engine MMO server + client (`verify_mmo_k2_in_k1.py`, `galaxy_mode='k1'` with local K2, `visible=False`, loopback-only) in KotOR I `tar_m02aa`:
  - Confirmed `k2_merged: true`, `--hud k2 --k2game ... --k2merge 1` on both dedicated host and client.
  - Granted K2-only feats (`193`, `240`) and K2-only Force powers (`138`, `176`, `177`) via `coopsandbox perk RevMmoK2 193,240 138,176,177 100` -> `ok: true`.
  - Visually inspected `qa-mmo-k2-in-k1-hud.png` & `qa-mmo-k2-in-k1-ui.png`: confirmed full green KotOR II HUD + gold/green KotOR II Character menu bezel and icons inside KotOR I Upper Taris (`orphan_engine_count: 0`).
- Browser UI gate (`browser` subagent `Model="flash"`, verified against `BROWSER_HOST_FACTS`) on `/?modal=sandbox` and `/?modal=sandbox&tab=server`:
  - Confirmed `#sbxClientGalaxyMode` & `#sbxSrvGalaxyMode` default to `combined` (`Combined Galaxy — KotOR I + II (Full K2 Spells, Feats & UI across K1 + K2)`), `#sandboxVpsCmd` includes `--galaxy-mode combined`, `0` console errors, `0` HTTP 4xx/5xx, `0` overlap/clipping (`final_step_6.png` inspected via `read_file`).
- Full Python regression suite -> `python -m pytest tests/ -q` -> `1993 passed, 0 failed` (`322.03s`, `1` pre-existing `test_loot.py` return-value warning).
- Validation telemetry written -> `kotor-coop/validation/2026-12-04-mmo-full-k2-overlay-in-k1.json`.

## REVIEW
- Full KotOR II HUD + menus across KotOR I in MMO (`combined` and `k1` modes with K2 installed): `done (evidenced)`
- Full KotOR II merged spells (`138`, `176`, `177`) + feats (`193`, `240`) + classes/forms/Lv-50 inside KotOR I MMO: `done (evidenced)`
- Solo MMO (`sandbox_runner.py`), Client (`sandbox_client.py`), Dedicated Cluster (`sandbox_cluster.py`), and Launcher UI (`launcher_app.py` / `launcher_ui.html`) aligned: `done (evidenced)`
- Missing-K2 fallback (`--hud k1`, no `--k2game`) & Co-Op Companion preservation (`--hud k1`): `done (evidenced)`

## CLOSE
- Committed on `self-directed-build` with explicit file allowlist.
- Pre-existing dirty `validation/2026-12-03-dedicated-host-stealth-cross-epoch-mux-and-packaging.json` left untouched.
- Suggested commit title: `feat(mmo): run full KotOR II spells, feats & UI across KotOR I by default`

## AAR
- **Triggers:** `test_build_dedicated_and_client_args_for_all_modes` failed once (`Path('games/k2')` resolved to the real K2 install on disk during an "absent K2" test), and `verify_mmo_k2_in_k1.py` required `create_guest` + `coopsandbox perk` `"feats"`/`"spells"` JSON key alignment.
- **Sustain:** Checking `coopsandbox perk` in `coopfree.cpp` and launching a real Dedicated Shard + MMO Client pair caught the real handshake flow and proved K2-only feats/spells + green K2 UI live inside `tar_m02aa`.
- **Improve approach:** Avoid relative real workspace paths like `Path('games/k2')` in negative unit tests — pass `None` or a nonexistent path under `TemporaryDirectory()` so developer installs never alter negative-path test assertions.
- **Improve tools:** No tool changes required.
- **Highest-risk evidenced weakness:** Existing saved `local/player2/sandbox-server/server-config.json` files that explicitly persisted `"galaxy_mode": "k1"` retain `'k1'` on load (by design so user edits aren't overwritten), yet `build_dedicated_args` / `build_client_args` now still attach `--hud k2 --k2game <k2_dir> --k2merge 1` whenever K2 is installed, eliminating any stale-config risk for spells/feats/UI!
- **Lessons banked:** Relative repo paths (`Path('games/k2')`) can resolve to real local installs in unit tests; negative-path install checks should always use `None` or nonexistent paths inside `TemporaryDirectory()`.
