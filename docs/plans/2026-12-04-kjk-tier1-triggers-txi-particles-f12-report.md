# Plan: Bounded `kjk` Tier 1 Implementation + GitHub Project Spec Sheets (Tier 1–3)

Task: Implement `kjk` Tier 1 Fixes (`Q-0023`/`Q-0024` Triggers, TXI Fallback, `AlignedToParticleDir`, `F12` Bug-Report Zip Bundle) + GitHub Project Spec Sheets
Lane: FULL | Status: SPECIFIED -> VERIFIED

## BASELINE
- `kotor-coop-player2` (`self-directed-levelup`): `7f15715` (clean)
- `kotor-coop` (`self-directed-build`): `3f11aa0` (pre-existing dirty `validation/2026-12-03-dedicated-host-stealth-cross-epoch-mux-and-packaging.json` preserved untouched)
- Running `engine.exe`: `0`

## RECONCILE
- `kotor-coop-player2/src/libs/scene/node/trigger.cpp`: Uses centroid triangle fan (`initGeometry` + `glm::intersectRayTriangle`), 2D `(x, y)` only — confirms `Q-0023`/`Q-0024`.
- `kotor-coop-player2/src/libs/resource/provider/textures.cpp`: `doGet` loads loose `.txi` and `.tga` separately without falling back to stock `.tpc` embedded TXI when loose `.txi` is absent.
- `kotor-coop-player2/src/libs/scene/node/emitter.cpp` + `include/reone/scene/node/particle.h`: `AlignedToParticleDir` uses live `emitterRight`/`emitterForward` instead of particle birth heading.
- `kotor-coop-player2/src/libs/game/game.cpp` + `src/apps/engine/engine.cpp`: `F4` quick save and `_captureRequest` exist; no `F12` hotkey or `bugreport` capture/breadcrumb JSON yet.
- `kotor-coop/kotor_player2/diagnostics.py` + `launcher_app.py` + `launcher_ui.html`: Existing scrubbed diagnostic reporter & GitHub Issue flow; lacks client F12 discovery and `.zip` bundle export.

## PLAN
1. Author `docs/specs/2026-12-04-kjk-cherry-pick-spec-sheets.md`, update `docs/ROADMAP-PROJECTS.md` Milestone 4, and update `tools/sync_github_projects.ps1` with `KJK-T1-1..3` & `KJK-T2-1..7`.
2. Port `Q-0023`/`Q-0024` exact 2D even-odd polygon + stacked-floor Z filtering in `TriggerSceneNode`, `SceneGraph::walkableElevationsAt`, `Trigger::isIn(glm::vec3)`, `Area::checkTriggersIntersection`, and `CoopSession::updateExitTriggers`.
3. Port K2-style loose TGA -> stock TPC TXI fallback in `Textures::doGet` (respecting empty loose `.txi`) and `AlignedToParticleDir` birth-heading basis in `ParticleSceneNode` / `EmitterSceneNode`.
4. Add `F12` hotkey + `bugreport` console command + `_pendingBugReportCapture` screenshot/breadcrumbs in `Game` & `Engine`.
5. Add C++ unit tests (`trigger`, `textures_txi_fallback`, `emitterbehaviour`), build (`--parallel 8`), run `tests.exe`, commit `kotor-coop-player2`, and stage `engine.exe` + `engine.json` into `kotor-coop/play/fork/`.
6. Add `find_latest_f12_reports` and `export_bug_report_zip` in `diagnostics.py`, wire `/api/sandbox/report-issue` `mode='export_zip'` in `launcher_app.py` + `launcher_ui.html`, and add unit/negative scrubbing tests.
7. Run live hidden-engine F12 verification (`visible=False`), visually inspect captured screenshot PNG & Launcher UI via `browser` (`Model="flash"`), run full `pytest` & `sync_github_projects.ps1 -DryRun`, write validation JSON, update this plan record, and commit.

## IMPLEMENT
- `kotor-coop-player2` (`8d49e72a`, 21 files):
  - **Q-0023/Q-0024 Triggers:** Replaced centroid fan intersection with exact 2D even-odd polygon check in `TriggerSceneNode::isIn` (+ empty geometry guards & `worldMeanZ`/`worldZRange`); added `ISceneGraph::walkableElevationsAt` (`SceneGraph` raycast loop + `MockSceneGraph` override); added `Trigger::isIn(glm::vec3)` separating stacked walkable floors (±0.5 m) while preserving single-floor floating outlines (Dantooine Star Map) and ±2.0 m off-mesh window; updated `Trigger::update`, `Area::checkTriggersIntersection`, and `CoopSession::updateExitTriggers`.
  - **K2-Style TXI Fallback:** `Textures::doGet` reads embedded TXI metadata from fallback stock `.tpc` when loose `.tga` has no loose `.txi`, while empty loose `.txi` still suppresses fallback.
  - **`AlignedToParticleDir` Birth-Heading:** Added `ParticleSceneNode::_birthDir` / `_birthRight` (`setBirthBasis`, rotated in `transformBy`), captured spawn basis in `EmitterSceneNode::doSpawnParticle`, and bound `renderLeafs` to particle birth axes instead of live emitter orientation.
  - **One-Click `F12` / `bugreport` Capture:** Added `Game::triggerBugReport`, `Game::consoleBugReport`, `KeyCode::F12` hotkey across all screens, and `Engine::run` `_pendingBugReportCapture` wiring (`KOTOR_BUGREPORT_DIR` or `./bug-reports`).
  - **C++ Unit Tests:** Added `test/scene/trigger.cpp`, `test/resource/textures_txi_fallback.cpp`, and `EmitterBehaviour.aligned_to_particle_dir_*` in `test/scene/emitterbehaviour.cpp`.
- `kotor-coop`:
  - Spec sheets in `docs/specs/2026-12-04-kjk-cherry-pick-spec-sheets.md` (`KJK-T1-1..3`, `KJK-T2-1..7`, Tier 3 non-goals), updated `docs/ROADMAP-PROJECTS.md` & `tools/sync_github_projects.ps1`.
  - Staged built `engine.exe` into `play/fork/host/` & `join/` (`sha256: 259564f6...`) and updated `play/fork/engine.json`.
  - Added `find_latest_f12_reports` & `export_bug_report_zip` (scrubbing secrets/paths/WAN IPs, TGA->PNG conversion, 20 MB cap, retention pruning) in `kotor_player2/diagnostics.py`, wired `mode='export_zip'` in `launcher_app.py` (`report_sandbox_issue`) + `"📦 Export Bug Report (.zip)"` button in `launcher_ui.html`, and added positive + negative scrubbing tests in `tests/test_diagnostics_and_crash_reporter.py`.

## VALIDATE
- C++ build (`cmake --build ... --target engine tests --parallel 8`): exited `0`.
- Full C++ suite (`tests.exe --gmock_verbose=error`): `4089 passed, 13 skipped (pre-existing), 0 failed` across `597` suites (`44.2s`).
- Live hidden-game F12 check (`visible=False`, UDP `57115`, `REONE_COOP_LOOPBACK=1`, `end_m01aa`): verified both `bugreport` console command and `key F12` hotkey, non-black `1024x768` PNG visually verified (`qa-tier1-f12-capture.png`), scrubbed 4-member `.zip` with zero leaks, `ORPHAN_ENGINE_COUNT = 0`.
- Launcher Browser UI gate (`browser` `Model="flash"`, host-verified `http://127.0.0.1:56538/?modal=sandbox&tab=server`, `final_step_69.png`): `#sbxExportZipDiagBtn` aligned cleanly with zero overlap/clipping, click triggered `POST /api/sandbox/report-issue` HTTP `200`, exported 4-member `.zip`, zero console/HTTP errors.
- Python diagnostics tests (`pytest tests/test_diagnostics_and_crash_reporter.py -v`): `7/7 passed`.
- Full Python suite (`pytest tests/ -q` from `kotor-coop` with `PYTHONPATH=.` and `NO_PROXY=127.0.0.1,localhost`): `1990 passed, 2 pre-existing unrelated failed` (`test_install.py::test_nothing_found_asks_and_enter_stops`, `test_dynamic_quests_and_origins.py::test_npc_grounded_quest_inquiry_cites_live_board_without_hallucinating`).
- `tools/sync_github_projects.ps1 -DryRun`: exited `0` (17 roadmap items).
- Sanitized telemetry record written to `validation/2026-12-04-kjk-tier1-fixes-and-f12-report.json`.

## REVIEW
- Spec sheets + roadmap (`KJK-T1-1..3`, `KJK-T2-1..7`, Tier 3 non-goals): `done (evidenced)`
- `Q-0023`/`Q-0024` trigger geometry & stacked-floor separation: `done (evidenced)`
- K2-style TXI fallback + empty-TXI suppression: `done (evidenced)`
- `AlignedToParticleDir` birth-heading basis preservation: `done (evidenced)`
- `F12` / `bugreport` capture + Python `.zip` exporter + Launcher UI button: `done (evidenced)`
- Remaining `kjk` follow-up quirks (`Q-0133`, `Q-0136`, `Q-0141`, `Q-0230`, `Q-0764`, MDL clip binding by node index): `out of scope (logged in KJK-T1-2 spec backlog)`
- `KJK-T1-1` lighting TOMLs & `KJK-T2-1..7`: `out of scope (Spec Ready in docs/specs/2026-12-04-kjk-cherry-pick-spec-sheets.md)`

## CLOSE
- **Pre-existing unrelated Python backlog items observed during full suite:**
  - `tests/test_install.py::TheSetupTool::test_nothing_found_asks_and_enter_stops` (`AttributeError: module 'setup_game' has no attribute 'find_install'`)
  - `tests/test_dynamic_quests_and_origins.py::DynamicQuestsAndOriginsTests::test_npc_grounded_quest_inquiry_cites_live_board_without_hallucinating` (`AssertionError` on board offer title / `!jobs`)
- **Pre-existing dirty file preserved untouched:** `validation/2026-12-03-dedicated-host-stealth-cross-epoch-mux-and-packaging.json`.
- **Suggested commits:** `kjk Tier 1: concave/floor-aware triggers, TXI fallback, birth-heading particles & F12 bugreport` (`kotor-coop-player2`) and `docs/diag: kjk Tier 1-3 spec sheets, F12 bug-report zip exporter, validation & fork bump` (`kotor-coop`).

## AAR
- **Triggers:** Build/test compile iterations (`Most Vexing Parse` in `emitter.cpp`, missing `<glad/gl.h>` & `markMainThread()` in standalone C++ unit tests, RFC 5737 TEST-NET IP `is_global=False` in Python secret-scrubbing test, 2 pre-existing unrelated Python test failures).
- **Sustain:** Reusing existing `dumpStateJson` + `_captureRequest` + `diagnostics.scrub_sensitive_text` avoided parallel infrastructure and produced clean, minimal diffs across both repos; live headless F12 + `browser` UI checks caught UX/visual details immediately.
- **Improve Approach:** When testing GL-calling classes (`Textures`, `WalkmeshSceneNode`) in OpenGL-free `tests.exe`, always pair `reone::markMainThread()` with `<glad/gl.h>` `GLAD_API_PTR` stubs (or avoid `newWalkmesh->init()`), and use global IPv4 ranges rather than RFC 5737 TEST-NET ranges when testing `ipaddress.is_global` scrubbing.
- **Improve Tools:** Keep `PYTHONPATH=.` explicit when running `pytest` inside multi-repo parent directories.
- **Highest-Risk Evidenced Weakness:** Pre-existing regressions in `tests/test_install.py` and `tests/test_dynamic_quests_and_origins.py` mean `pytest tests/` exits non-zero until those two unrelated suites are reconciled in a dedicated follow-up fix.
- **Lessons Banked:** Verified `Textures` GL-stubbing pattern (`glad/gl.h` + `markMainThread()`) and `Game::triggerBugReport` + `KOTOR_BUGREPORT_DIR` seam.
