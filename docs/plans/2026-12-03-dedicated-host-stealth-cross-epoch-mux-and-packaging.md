# Dedicated-Host Dummy Stealth, Cross-Epoch Mux QA & Release Tag Automation (`v0.6.0-rc6`)

- **Date:** 2026-12-03
- **Repos:** `kotor-coop-player2` (`self-directed-levelup` @ `6247916`) & `kotor-coop` (`self-directed-build`)
- **Lane:** Full
- **Status:** VERIFIED

## 1. Baseline & Rollback Targets
- `kotor-coop-player2`: clean at `810e43757e11b57d9d5a58068203d51a3475b2fe`.
- `kotor-coop`: clean at `ac15b9c0c1c46a9402fe3dee8168f112af9dcfba` (`v0.6.0-rc5`).
- Running `engine.exe` processes: `0`.

## 2. Scope & Fixes
1. **Hide Dedicated Host Dummy & Phantom Portrait (`kotor-coop-player2`):**
   - Transmit `dedicated=1` in `NoticeKind::SessionFlags` (`hostSessionFlagsPayload` / `clientHandleSessionFlags`), add `CoopSession::isDedicatedHostDummy(const Object &)` (`include/reone/game/coopsession.h`, `src/libs/game/coopsession.cpp`, `src/libs/game/coopflows.cpp`).
   - Hide the dedicated host's `actualPlayer()` (`pc->setVisible(false)` in `coopdedicated.cpp`), skip `kFlagPlayer` on the dedicated dummy in `hostCaptureEntities`, suppress `"You lead the story"` when `sandboxNoStory()` is active, hide the dummy on dedicated clients inside `clientMirrorParty()`, block selection on invisible creatures in `Creature::isSelectable()`, ignore creature collision against dedicated dummies in `Area::ignoresCreatureCollision()`, and skip dedicated dummies in `HUD::updatePartyPresentation()` so no naked NPC or phantom second portrait shows.
   - Add GTest `dedicated_host_hides_dummy_avatar_and_transmits_dedicated_session_flag` (`test/game/coopnet.cpp`), build `--target engine tests --parallel 8`, verify all GTests pass, and stage into `kotor-coop/play/fork/`.
2. **Package Tag Auto-Resolution (`kotor-coop/tools/package.py` + `tests/test_package.py`):**
   - Auto-resolve `release_tag` via `git describe --tags --abbrev=0` when `--release-tag` is omitted (fallback `'v0.6.0-rc1'`), stamping `v0.6.0-rc6` automatically into `build-version.json`.
3. **Expanded 9-Check 2-Player Live QA Harness (`kotor-coop/tools/mmo_full_qa_harness.py`):**
   - Add `dedicated_host_dummy_hidden_and_unselectable` (`selectable == False` / hidden on dummy).
   - Add `cross_epoch_k1_to_k2_ferry_under_single_port_mux` (`QAA` ferries K1 `korr_m33aa` -> K2 `301nar` in the **exact same OS PID** over `single_port_mux=True` while `QAB` remains untouched on K1 `tar_m02aa`), plus visual inspection of `qa-playera-korriban.png`, `qa-playerb-taris.png`, and `qa-playera-narshaddaa-k2.png`.
4. **Live Launcher Web UI Retry & Clean Packaging (`v0.6.0-rc6`):**
   - Retry Chrome DevTools inspection of `launcher_ui.html`, run pytest regressions, commit explicit allowlists, tag `v0.6.0-rc6`, build & unpack-verify installer.

## 3. Acceptance Criteria & Validation Ledger
- **C++ Build & GTests (`kotor-coop-player2` @ `6247916`):**
  - Incremental build `--target engine tests --parallel 8` -> `[7/7]` clean (`exit 0`).
  - `tests.exe --gtest_filter='Coop*' --gmock_verbose=error --gtest_brief=1` -> **`282/282` PASSED** (`560 ms`, including `dedicated_host_hides_dummy_avatar_and_transmits_dedicated_session_flag` asserting `_player->setVisible(true)` cannot unhide dummy).
  - Full `tests.exe --gmock_verbose=error --gtest_brief=1` prior to final `object.cpp` edit (`bb471b5`): `4080` passed, `13` skipped, `1` pre-existing failure unrelated to co-op (`StartupSettingsTest.graphics_defaults_apply_at_startup`: `optgraphicsadv.CB_ATMOSPHERE`).
  - Staged `play/fork/engine.exe` (`sha256: acefacb3a3f2d2f8852f2c8e95476cab97c66d5c575f09b928877b24880cd95f`); `preflight.check_engine_integrity` -> `pass`.
- **Python Unit & Regression Suite:**
  - `pytest tests/test_qa_launcher_and_udp_mux.py tests/test_server_rcon_and_security.py tests/test_launcher_server.py tests/test_sandbox_server.py tests/test_zero_pause_story_off_and_raids.py tests/test_revan_summon_events.py tests/test_package.py -q` -> **`49 passed in 26.25s`** (`exit 0`).
- **Expanded Live 2-Player E2E QA Harness (`tools/mmo_full_qa_harness.py`):**
  - Passed **`9/9`** (`exit 0`, sanitized ledger `validation/2026-12-03-dedicated-host-stealth-cross-epoch-mux-and-packaging.json`):
    - `launcher_boots_real_single_port_mux_server` (`single_port_mux=True`, RCON `status`/`health` OK)
    - `two_clients_join_single_port_mux_same_ip` (`QAA`, `QAB` on `tar_m02aa`, starter gear equipped)
    - `dedicated_host_dummy_hidden_and_unselectable` (`id: 2`, `selectable: false` on both `QAA` & `QAB`)
    - `zero_pause_enforced_across_clients` (`paused: false`, `QAB` walked `4.141m` while `QAA` spammed `Space` + `cooppause 1`)
    - `independent_planet_travel_zero_tether_under_single_port_mux` (`QAA` -> `ebo_m12aa` -> `korr_m33aa`, `QAB` drift `0.0m` on `tar_m02aa`, zero cutscenes/dialogs)
    - `cross_epoch_k1_to_k2_ferry_under_single_port_mux` (`QAA` PID `70808` unchanged across K1 `korr_m33aa` -> K2 `301nar`, `QAB` drift `0.0m` on K1 `tar_m02aa`)
    - `qol_commands_and_negative_invalid_travel` + `disconnect_and_reconnect_no_ghost_duplicate` + `launcher_clean_shutdown_zero_orphans` (`0` orphan `engine.exe`).
  - Visually inspected all 3 `1280x720` OpenGL PNG captures (`qa-playera-korriban.png`, `qa-playerb-taris.png`, `qa-playera-narshaddaa-k2.png`): **zero naked dummy NPC at spawn and single portrait in bottom-right HUD**.
- **Live Launcher Web UI (`browser` subagent, `http://127.0.0.1:51474/`):**
  - Verified against `BROWSER_HOST_FACTS` (`visited_origins: http://127.0.0.1:51474`, `blocked_origins: none`, `final_step_18.png` inspected): `0` JS console errors, `0` overlaps/clipping, `#sbxSrvSingleMux` (`checked: true`), `#sbxHealthBadge` (`OFFLINE`), `#startSandboxServerBtn` (`▶ LAUNCH DEDICATED SERVER`). Minor visual polish noted: inactive tab button text contrast in `#sandboxModal` is dim.
- **Packaged Installer (`tools/package.py` + `v0.6.0-rc6`):**
  - Unpack-verified via `Start-Process ... --unpack-to ... --no-launch -Wait -PassThru` (`ExitCode == 0`, `build-version.json` stamps `"release_tag": "v0.6.0-rc6"`, `"engine_commit": "624791667c1e03b324f76490d7af9b5f8d8919cf"`).

## 4. AAR Summary
- **Sustain:** Visual inspection of captured PNGs caught the naked dummy avatar immediately; inspecting `room.cpp` exposed `Room::addTenant`/`Room::setVisible` overriding `setVisible`, leading directly to the invariant chokepoint fix in `Object::setVisible`.
- **Improve Approach / Tools:** Pass `--gmock_verbose=error --gtest_brief=1` when running `tests.exe` so `LoadTransactionFixture` doesn't flood 1.6M warning lines over stdout.
- **Highest-Risk Evidenced Weakness:** Pre-existing `StartupSettingsTest.graphics_defaults_apply_at_startup` fails on `optgraphicsadv.CB_ATMOSPHERE` (unrelated to co-op, queued separately); inactive modal tab text contrast in `launcher_ui.html` is low (cosmetic polish).

