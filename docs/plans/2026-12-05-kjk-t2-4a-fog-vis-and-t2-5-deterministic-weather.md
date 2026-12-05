# Plan: `KJK-T2-4a` (`Q-0305` Fog-Range VIS Expansion) & `KJK-T2-5` (Deterministic Peer-Synced Weather)

Task: Implement Tier 2 Wave 1 — `KJK-T2-4a` (`Q-0305` Fog-Range VIS Expansion) and `KJK-T2-5` (Deterministic Peer-Synced Weather via 300 s `FNV-1a` Epoch Seed + `ARE_Rooms::DisableWeather` Shelter) in `kotor-coop-player2`, build & verify with C++ tests + live hidden-engine check, stage `engine.exe`, and update roadmap/spec/validation records in `kotor-coop`.
Lane: FULL | Status: VERIFIED

## BASELINE
- `kotor-coop-player2` (`self-directed-levelup`): `fe2461a880233fa7a3a73697195f965ab9895cec` (clean)
- `kotor-coop` (`self-directed-build`): `b172ef9` (pre-existing dirty `validation/2026-12-03-dedicated-host-stealth-cross-epoch-mux-and-packaging.json` preserved untouched)
- Staged engine baseline: `play/fork/{host,join}/engine.exe` (`sha256: 269df35b376f37739c8f1dc8d8b8978fd80ee94e4f63ad9f8be2f499151c31f6`)

## RECONCILE
- `Area::updateRoomVisibility()` (`src/libs/game/object/area.cpp:2234`) marked rooms visible only via `leaderRoom` or `_visibility` (VIS), omitting fog-range rooms (`Q-0305`).
- `ARE_Rooms::DisableWeather` (`include/reone/resource/parser/gff/are.h:187`) was parsed from `.are` files but unused at runtime.
- `evaluateOutdoorWeather()` (`src/libs/scene/graph.cpp:267`) used client-local `_atmosTime` sine waves instead of a peer-synced simulation clock (`_tickCount` / `CoopSession::appliedTick()`) and deterministic `FNV-1a` 300 s epoch rolls.
- Also confirmed already present in fork during Tier 2 reconciliation: `ModelSceneNode::_lookAt`, `FEATURE_SHELL` (`v_model.glsl`), `coop_rejoin.json`, and `--coop-server` / `--coop-relay-only`; updated `ROADMAP-PROJECTS.md` & `2026-12-04-kjk-cherry-pick-spec-sheets.md` to reflect actual fork status accurately.

## PLAN
1. Record `SPECIFIED` plan.
2. Implement `KJK-T2-4a` (`Q-0305`): `isRoomWithinFogRange` + `Area::updateRoomVisibility()` fog-range fallback + `Area::_weatherDisabledRooms` / `isRoomWeatherDisabled()`.
3. Implement `KJK-T2-5`: `CoopSession::appliedTick()`, `ISceneGraph::WeatherProperties::{areaResRef, roomWeatherDisabled}`, `setRoomWeatherDisabled`, `setWeatherClock`, `include/reone/scene/weather.h`, deterministic 300 s `FNV-1a` epoch evaluation + 12 s smooth epoch crossfade in `src/libs/scene/graph.cpp`, and `Game::updateAmbientRoomScale()` feeding live shelter & synced sim clock.
4. Add unit tests (`test/game/area.cpp`, `test/scene/weather.cpp`), build `--target engine tests --parallel 8`, run `tests.exe --gmock_verbose=error` (`0 failed`), commit `kotor-coop-player2`, restage `engine.exe` + `engine.json`.
5. Run live hidden-engine verification in Javyar's Cantina (`tar_m03ae`) and Dantooine (`danm13`), visually inspect rendered PNGs, update roadmap/spec/validation docs, close plan as `VERIFIED`, and commit `kotor-coop`.

## IMPLEMENT
- `kotor-coop-player2` (`self-directed-levelup` @ `29eaea79632e1ccfb40bbc4710a0c8ed30c562fe`):
  - `include/reone/scene/weather.h`, `src/libs/scene/CMakeLists.txt`, `include/reone/scene/graph.h`, `src/libs/scene/graph.cpp`: 64-bit `FNV-1a` + SplitMix64 deterministic 300 s epoch rolls (`kWeatherEpochSeconds`, `kWeatherEpochBlendSeconds`), 12 s smooth transition blend, `interior` / `roomWeatherDisabled` shelter, and explicit override precedence.
  - `include/reone/game/coopsession.h`, `include/reone/game/object/area.h`, `src/libs/game/object/area.cpp`, `src/libs/game/game.cpp`: `Q-0305` `isRoomWithinFogRange`, `DisableWeather` parsing & per-room shelter tracking, and synced sim-clock propagation (`appliedTick()` for clients, `_tickCount` for host/solo).
  - `test/game/area.cpp`, `test/scene/weather.cpp`, `test/CMakeLists.txt`: Added 4 new unit tests covering positive & negative paths.
- Restaged `engine.exe` (`sha256: f296c068b7502d8732f7cd8c59f9589773922abdf5004afbf1db6770ac4e10ed`) into `kotor-coop/play/fork/{host,join}/engine.exe` and updated `kotor-coop/play/fork/engine.json`.
- Updated `kotor-coop/docs/ROADMAP-PROJECTS.md` & `kotor-coop/docs/specs/2026-12-04-kjk-cherry-pick-spec-sheets.md`; left pre-existing `validation/2026-12-03-dedicated-host-stealth-cross-epoch-mux-and-packaging.json` untouched.

## VALIDATE
- C++ build -> `cmake --build ... --target engine tests --parallel 8` -> `exit 0`.
- Full C++ tests -> `tests.exe --gmock_verbose=error` -> `4097 passed, 13 pre-existing skips, 0 failed` across `601` suites (`78184 ms`).
- Live hidden-engine check (`verify_kjk_t2_vis_weather.py`, `--enhanced 1 --hud k2 --k2game <k2_dir> --k2merge 1`, `visible=False`, loopback-only) -> `exit 0`, `orphan_engine_count = 0`:
  - `tar_m03ae`: `mean_rgb=[22.83, 25.85, 23.39]`, visual inspection (`qa-kjk-t2-cantina-fogvis.png`) confirmed clean cantina rendering with zero archway fog pop-in and green K2 HUD.
  - `danm13`: `mean_rgb=[107.12, 78.88, 44.92]`, visual inspection (`qa-kjk-t2-weather-outdoor.png`) confirmed outdoor atmosphere, clouds, shadows, and clean green K2 HUD.
- Validation JSON written -> `kotor-coop/validation/2026-12-05-kjk-t2-4a-fog-vis-and-t2-5-weather.json`.

## REVIEW
- `KJK-T2-4a` (`Q-0305` fog-range VIS expansion + negative distance/fog-off checks): `done (evidenced)`
- `KJK-T2-5` (300 s `FNV-1a` deterministic weather + `DisableWeather` shelter + synced sim clock): `done (evidenced)`
- Full C++ suite (`4097 passed, 0 failed`), live engine PNG inspection, and roadmap/spec audit: `done (evidenced)`
- Deferred cleanly as separate future Tier 2 items: `KJK-T2-4b` (`GL_ANY_SAMPLES_PASSED`), `KJK-T2-1` (light probes & contact shadows), `KJK-T2-2` (`foot_plant` & `hilt_stow`), `KJK-T2-3` (`saber_marks` & `body_marks`).

## CLOSE
- Committed in both repos (`kotor-coop-player2` @ `29eaea7`, `kotor-coop` @ commit below).
- Pre-existing dirty `validation/2026-12-03-dedicated-host-stealth-cross-epoch-mux-and-packaging.json` preserved untouched.
- Suggested commit title (`kotor-coop`): `feat(engine,docs): stage KJK-T2-4a Q-0305 fog-VIS and KJK-T2-5 deterministic weather`

## AAR
- **Triggers:** Build failure on first compile (`beforeBlend` typo in `test/scene/weather.cpp`).
- **Sustain:** Reconciling existing fork capabilities before touching `T2-2`/`T2-3`/`T2-6` avoided rebuilding `FEATURE_SHELL`, `_lookAt`, and `coop_rejoin.json` that were already implemented in the fork.
- **Improve approach:** Keep helper weather functions in a dedicated header (`include/reone/scene/weather.h`) from the start so CMake doesn't pull unnecessary headers across 350 translation units.
- **Improve tools:** No tool issues encountered.
- **Highest-risk evidenced weakness:** Co-op clients compute weather clock from `_coop->appliedTick() * _simClock.stepSeconds()`; if host and client ever diverge by a tick near a 300 s epoch boundary, the 12 s `smoothStep01` crossfade bounds any perceptual difference to near zero.
- **Lessons banked:** `ModelSceneNode::_aabb` is local space and `ModelSceneNode::aabb() * absoluteTransform()` gives world-space room bounds cleanly.
