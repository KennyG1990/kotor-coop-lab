---
id: MP-1
title: Delete Game Pause Function & Hide Client Single-Player Save/Load/Auto-Pause
repo: kotor-coop-player2
milestone: v0.9.0-alpha-hardening
status: Done
labels: enhancement, multiplayer, ux, engine, spec-sheet, repo:kotor-coop-player2
source_ref: kotor-coop-player2/src/libs/game/game.cpp, gamekeys.cpp, hud.cpp, options.cpp, coopsession.cpp, coopflows.cpp
commits: kotor-coop-player2@36d1979
validation: validation/2026-12-06-mp1-pause-removed-and-sp-options-purged.json
---

# [MP-1] Delete Game Pause Function & Hide Client Single-Player Save/Load/Auto-Pause

## Problem

`[REPRODUCED]` KotOR is fundamentally designed for single-player tactical pause (`Spacebar` pause, `TB_PAUSE` HUD toggle, `Options -> Auto-Pause`, `pauseInMenus`, `PauseGame` NSS scripts, and `CommandType::Pause`). Even with `--coop-no-pause`, retaining `Game::setPaused`, `Game::togglePauseAsKey`, `Game::_paused`, and visible single-player `TB_PAUSE` / `BTN_AUTOPAUSE` / client `BTN_SAVEGAME` / `BTN_LOADGAME` / `F4 QuickSave` controls leaves dead single-player clutter in a real-time multiplayer client and risks accidental pause states or failed single-player save attempts by connected players.

## Scope & Target Functions

- `kotor-coop-player2/include/reone/game/game.h`: delete `setPaused`, `togglePauseAsKey`, `_paused`; make `isPaused()` return `constexpr false`
- `kotor-coop-player2/src/libs/game/game.cpp`: remove `setPaused`, `_paused` guards (`updModule`, `updateVisualEffects`, `updateDrawDebug`, `setUpdateRoots`), `pauseInMenus` branching in `worldRunsOnScreen()`, and gate `F4` quicksave against multiplayer clients
- `kotor-coop-player2/src/libs/game/gamekeys.cpp` & `src/libs/game/object/module.cpp`: delete `togglePauseAsKey` and `KeyCode::Space` pause handling
- `kotor-coop-player2/src/libs/game/gui/hud.cpp`: hide & disable `TB_PAUSE` unconditionally while keeping `addK1StealthToggle()` alignment intact
- `kotor-coop-player2/src/libs/game/gui/ingame/options.cpp` & `include/reone/game/gui/ingame/options.h`: remove `BTN_AUTOPAUSE` page, hide & disable `BTN_AUTOPAUSE` unconditionally, and hide/disable `BTN_SAVEGAME` & `BTN_LOADGAME` for multiplayer clients (`_game.coop()->isClient()`)
- `kotor-coop-player2/include/reone/game/coopsession.h`, `coopflows.cpp`, `coopsession.cpp`, `coopgame.cpp`, `coopfree.cpp`, `script/routine/impl/main.cpp`: force `pauseDisabled() == true`, reject `CommandType::Pause` with `CommandReject::PauseDisabled`, convert `PauseGame` NSS & `cooppause` into safe no-ops, and force `world.paused = false` on the wire
- `kotor-coop-player2/src/libs/game/statedump.cpp`: emit `isPaused()` (`false`) in `dumpstate` JSON
- `kotor-coop-player2/test/game/{coopnet,k1hud,talents,globalfade}.cpp`: update pause tests to assert permanent pause rejection & hidden `TB_PAUSE`

## Design & Contracts

- Delete the simulation pause state (`_paused`, `setPaused`, `togglePauseAsKey`) rather than adding yet another toggle flag, while keeping `world.paused = false` on the binary `net::Snapshot` wire struct so existing protocol framing stays clean and `Conversation::_paused` (which belongs solely to dialogue line pacing, not world simulation freeze) remains undisturbed.
- Keep `BTN_SAVEGAME` / `BTN_LOADGAME` available for host/local standalone sessions, but hide & disable both in `OptionsMenu` and ignore `F4` when `_game.coop()->isClient()` is true.
- Keep `ModMenuScreen` (`optionsmain` layout in `BTN_MODMENU`) completely unaffected when `OptionsMenu` hides `BTN_AUTOPAUSE`.

## Acceptance Criteria

- Pressing `Space`, clicking where `TB_PAUSE` was, invoking console `cooppause 1`, running NSS `PauseGame(1)`, or sending `CommandType::Pause` over UDP NEVER pauses the world or freezes animations/combat/floating text.
- HUD shows `TB_PAUSE` hidden (`visible=0`) while `TB_SOLO` and `TB_STEALTH` remain intact.
- Multiplayer client `Options` hides `BTN_AUTOPAUSE`, `BTN_SAVEGAME`, and `BTN_LOADGAME` cleanly (`visible=0`) while `BTN_MODMENU` (Galactic Comlink `!menu`) renders cleanly with all 5 rows.

## Negative & Edge-Case Checks

- Sending `net::CommandType::Pause` from an accepted or unaccepted client returns `CommandResult::accepted == false` with `CommandReject::PauseDisabled` (or `NoSlot` before admission) and never stalls `tick()`.
- Pressing `F4` as a multiplayer client never creates a save file or pauses simulation.
- `Conversation::_paused` dialogue timing continues working without regression.

## Validation

- `cmake --build ... --target engine tests --parallel 8`
- `tests.exe --gmock_verbose=error` (`0` failed)
- `NO_PROXY=127.0.0.1,localhost python -m pytest tests/test_spec_sheets.py tests/test_zero_pause_story_off_and_raids.py tests/test_mod_settings.py -q`
- Live hidden-engine `1920x1080` inspection verifying `Space`/`F4`/`cooppause 1`, `guidump TB_PAUSE/BTN_AUTOPAUSE/BTN_SAVEGAME/BTN_LOADGAME`, and `read_file` PNG checks of HUD, Options, and Galactic Comlink.
