# Plan: `KJK-T1-1` Emissive Light-Fitting Tables + 100% Green Python Test Suite

Task: Fix 2 pre-existing Python test failures (`test_install.py`, `test_dynamic_quests_and_origins.py`) + Implement `KJK-T1-1` Curated K1 & TSL Emissive Light-Fitting Tables (`kjk-engine/kjk` MIT)
Lane: FULL | Status: VERIFIED

## BASELINE
- `kotor-coop-player2` (`self-directed-levelup`): `8d49e72a7f101f102dced963527ea8827238331a` (clean)
- `kotor-coop` (`self-directed-build`): `fd2e166ae7d625c0d0a5c936f4bd62b0fc7c46ae` (pre-existing dirty `validation/2026-12-03-dedicated-host-stealth-cross-epoch-mux-and-packaging.json` preserved untouched)
- Running `engine.exe`: `0`
- Pre-existing failing Python tests reproduced:
  - `tests/test_install.py::TheSetupTool::test_nothing_found_asks_and_enter_stops` (`AttributeError: module 'setup_game' has no attribute 'find_install'`)
  - `tests/test_dynamic_quests_and_origins.py::DynamicQuestsAndOriginsTests::test_npc_grounded_quest_inquiry_cites_live_board_without_hallucinating` (`AssertionError` due to live LLM call clipping mid-word and omitting `!jobs` + title)

## RECONCILE
- `kotor-coop/tools/setup_game.py`: Called `games.find_retail_install(game_id)` directly instead of `find_install` expected by `tests/test_install.py`.
- `kotor-coop/kotor_player2/dynamic_quests.py`: `_clip` sliced raw chars (`[:220]`), and `answer_npc_with_quest_board` did not guarantee `'!jobs'` / offer title fits inside `sandbox_server._say` (`[:180]`).
- `kotor-coop-player2`:
  - `include/reone/graphics/options.h`, `src/libs/graphics/preset.cpp`, `src/apps/engine/optionsparser.cpp`, `src/libs/game/usersettings.cpp`: `graphicsFeatureToggles()` wires CLI/config/Advanced UI checkboxes (`test/game/startupsettings.cpp` enforces `optgraphicsadv.<settingTag>` in `UserSettings::builtinDefaults()`).
  - `include/reone/scene/graph.h`, `src/libs/scene/graph.cpp`, `src/libs/game/game.cpp`, `include/reone/scene/node/model.h`, `src/libs/scene/node/model.cpp`: `ModelSceneNode::init()` constructs `LightSceneNode` children collected by `SceneGraph::computeClosestLights()` (`kMaxLights = 32`) and `selectObjectLights()`. No curated emissive light-fitting table existed yet; no capability-map delta outside `KJK-T1-1` spec/roadmap rows.

## PLAN
1. Record `SPECIFIED` plan.
2. Fix `setup_game.py` (`find_install`), `dynamic_quests.py` (`_clip` word-boundary clip + 145-char cap + grounded `!jobs` suffix), and `tests/test_dynamic_quests_and_origins.py` (deterministic `_OfflineAiRouter`).
3. Ingest MIT-attributed `kjk` `data/lights/k1.toml` (`185` entries) + `tsl.toml` (`197` entries) + `LICENSE-kjk.txt` + embedded C++ header `src/libs/scene/lightfittings_data.h`, add `GraphicsOptions::emissiveFittings` + `graphicsFeatureToggles()` entry (`emissivefittings` / `CB_EMISSIVE`, `Enhanced=true`) + `UserSettings::builtinDefaults()["optgraphicsadv.CB_EMISSIVE"] = "1"`, implement `LightFittingsTable`, and spawn bounded synthetic `LightSceneNode`s in `ModelSceneNode::init()` for `Room`/`Placeable` models while protecting native MDL lights from priority eviction (`priority = 100` + `SceneGraph::computeClosestLights()` native-first sort).
4. Add `test/scene/lightfittings.cpp`, build `--target engine tests --parallel 8`, run `tests.exe --gmock_verbose=error` (`0 failed`), commit `kotor-coop-player2`, and stage `engine.exe` + `engine.json` in `kotor-coop/play/fork/`.
5. Run live hidden-game A/B visual capture (`--enhanced 1 --emissivefittings 0` vs `1`) + `read_file` PNG inspection, run full `pytest tests/ -q` (`0 failed`), write sanitized validation JSON, update roadmap/spec/plan docs, and commit `kotor-coop`.

## IMPLEMENT
- `kotor-coop/tools/setup_game.py`: Added `find_install(game_id='k1')` and routed `_setup_one` through it.
- `kotor-coop/kotor_player2/dynamic_quests.py` & `tests/test_dynamic_quests_and_origins.py`: Word-boundary `_clip`, `145`-char `answer_npc_with_quest_board` cap with `' Use !jobs.'` fallback, deterministic `_OfflineAiRouter`.
- `kotor-coop-player2`:
  - Commit `48f148cb10f0042b9f611b255d862afffc67ecf6`: `data/lights/{k1.toml,tsl.toml,LICENSE-kjk.txt}`, `include/reone/scene/lightfittings.h`, `src/libs/scene/{lightfittings.cpp,lightfittings_data.h,CMakeLists.txt}`, `include/reone/graphics/options.h`, `src/libs/graphics/preset.cpp`, `src/libs/game/usersettings.cpp`, `include/reone/scene/graph.h`, `src/libs/scene/graph.cpp`, `src/libs/game/game.cpp`, `include/reone/scene/node/model.h`, `src/libs/scene/node/model.cpp`, `test/scene/lightfittings.cpp`, `test/CMakeLists.txt`.
  - Commit `fe2461a880233fa7a3a73697195f965ab9895cec`: Changed synthetic emissive lights to `priority = 100`, room cap `<= 6`, strength scale `0.85f`, and native-before-synthetic tiebreaker in `SceneGraph::computeClosestLights()` + added priority-preservation assertion in `test/scene/lightfittings.cpp`.
- Staged built `engine.exe` (`sha256: 269df35b376f37739c8f1dc8d8b8978fd80ee94e4f63ad9f8be2f499151c31f6`) into `kotor-coop/play/fork/{host,join}/engine.exe` & updated `kotor-coop/play/fork/engine.json`.
- Deliberately unchanged: `kotor-coop/validation/2026-12-03-dedicated-host-stealth-cross-epoch-mux-and-packaging.json`, upstream `play/{host,join}/` v0.5.2 binaries.

## VALIDATE
- Focused Python tests -> `python -m pytest tests/test_install.py tests/test_dynamic_quests_and_origins.py -v` -> `18 passed, 0 failed` (`6.15s`).
- C++ build -> `cmake --build ... --target engine tests --parallel 8` -> `exit 0`.
- Full C++ tests -> `tests.exe --gmock_verbose=error` -> `4093 passed, 13 pre-existing skips, 0 failed` across `600` suites (`56758 ms`).
- Live hidden-engine A/B check (`verify_kjk_t1_1_lights.py`, `--enhanced 1 --emissivefittings 0` vs `1`, `visible=False`, loopback-only) -> `exit 0`, `orphan_engine_count = 0`:
  - `end_m01aa`: `mean_rgb_off=[43.598, 59.457, 84.126]` -> `mean_rgb_on=[43.912, 59.784, 84.439]` (`mean_abs_diff = 1.2936`, `9.845%` changed pixels).
  - `tar_m03aa`: `mean_rgb_off=[17.172, 19.787, 24.88]` -> `mean_rgb_on=[23.109, 25.224, 29.803]` (`mean_abs_diff = 5.7768`, `95.373%` changed pixels).
  - Visual PNG inspection via `read_file` confirmed clean cyan/cool fill illumination on Taris archway and wall panels with native lights intact and zero washout/clipping.
- Full Python regression suite -> `python -m pytest tests/ -q` -> `1992 passed, 0 failed` (`256.84s`, `1` pre-existing `test_loot.py` return-value warning).
- Validation ledger written -> `kotor-coop/validation/2026-12-04-kjk-t1-1-emissive-fittings-and-pytest-green.json`.

## REVIEW
- `setup_game.find_install` compatibility: `done (evidenced)`
- `dynamic_quests` offline test determinism + word-boundary clipping: `done (evidenced)`
- `KJK-T1-1` MIT TOML ingestion, preset/CLI/defaults wiring, bounded synthetic lights + native priority preservation: `done (evidenced)`
- Full C++ & Python suites `0 failed` + live rendered A/B visual inspection: `done (evidenced)`
- Outbound GitHub push / project sync from sandbox: `blocked (external sandbox TLS + expired gh keyring; exact host commands provided)`

## CLOSE
- Both repos committed locally (`kotor-coop-player2` @ `fe2461a`, `kotor-coop` @ commit below).
- Pre-existing `validation/2026-12-03-dedicated-host-stealth-cross-epoch-mux-and-packaging.json` left untouched.
- Remaining action on host: authenticate `gh` and push `self-directed-levelup`, `self-directed-build`, and run `sync_github_projects.ps1`.
- Suggested commit title (`kotor-coop`): `feat: KJK-T1-1 emissive light fittings & 100% green pytest suite (1992 passed)`

## AAR
- **Triggers:** Build/compile fixes (`graph.h` forward decl, `AABB::center`), early engine exit (`rc=3` missing `copy_runtime` in scratch harness), live visual QA caught synthetic `priority = 5` lights evicting native MDL room lights in `tar_m03aa`.
- **Sustain:** Visually inspecting live `emissivefittings 0` vs `1` PNGs immediately caught the `priority = 5` eviction bug even after unit tests passed — proves rendered A/B inspection is essential alongside unit tests.
- **Improve approach:** Always run `copy_runtime(...)` (never raw `engine.exe` in an empty cwd) in headless harness scripts so `shaderpack.erf` / DLLs are present, and always verify global brightness & native-priority preservation for additive lighting passes.
- **Improve tools:** Consider adding a small `lights` console diagnostic counter (`native` vs `synthetic` active slots) if tuning Tier 2 `KJK-T2-1` probes later.
- **Highest-risk evidenced weakness:** `kMaxLights = 32` is shared between native MDL lights and synthetic emissive lights; mitigated cleanly by giving synthetic lights `priority = 100` and sorting native lights ahead of synthetic lights in `SceneGraph::computeClosestLights()`.
- **Lessons banked:** Native-first sorting in `kMaxLights` budget + headless harness `copy_runtime` requirement recorded here.
