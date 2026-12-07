---
id: NOSTORY-1
title: Seal Remaining Vanilla Story Leaks Under --coop-no-story (Videos, Traps, Events, Locks)
repo: kotor-unscripted
milestone: v0.9.0-alpha-hardening
status: Done
labels: bug, sandbox, engine, spec-sheet, repo:kotor-unscripted
source_ref: engine/src/libs/game/script/runner.cpp, engine/src/libs/game/object/area.cpp, engine/src/libs/game/object/door.cpp, engine/src/libs/game/object/trigger.cpp, engine/src/libs/game/object/encounter.cpp, engine/src/libs/game/scripteventqueue.cpp, engine/src/libs/game/coopsession.cpp, engine/src/libs/game/coopdedicated.cpp, kotor_player2/engine.py, tools/sandbox_runner.py
commits: 3710aae
validation: C++ `NoStoryTest.*` + regression/determinism GTest (`316 passed, 1 skipped, 0 failed`), `pytest` (`38 passed`), live `tools/mmo_telegraph_nopause_nostory_harness.py` (`6/6 passed`), live Solo Sandbox probe (`tar_m02aa`, `danm14aa`, `tar_m03aa`, `ORPHAN_ENGINE_COUNT=0`), `validation/2026-12-07-nostory-1-loadtime-and-vm-chokepoint.json`
---

# [NOSTORY-1] Seal Remaining Vanilla Story Leaks Under --coop-no-story (Videos, Traps, Events, Locks)

## Problem

`[REPRODUCED]` Direct line-by-line audit of `engine` and `tools/sandbox_runner.py` showed that vanilla story scripts, cutscene triggers, encounters, traps, videos, and plot-locked doors still leaked under sandbox modes for 6 root causes:
1. Quick Local Solo (`tools/sandbox_runner.py` -> `kotor_player2/engine.py` `GameBridge` / `start_engine`) did not pass `--coop-no-story`.
2. Non-transition vanilla triggers and `Encounter` spawn polygons remained live in loaded areas, and `Encounter::checkTrigger`, `Trigger::fireTrap`, `Trigger::disarmTrap`, `Trigger::onExit`, and `Area::refuseTransitionWhilePartyIsDown` (`kTransitionFailScript`) executed unguarded.
3. `ScriptEventQueue::dispatch` executed `EventKind::SpellCastAt` target scripts prior to its `sandboxNoStory()` guard.
4. `Game::playVideo` and script routine `PlayMovie` bypassed movie suppression.
5. `CoopSession::hostDriverConversation` set `client.terminalControl` and sent `NoticeKind::TerminalControl: on` even though `startDialog()` suppressed the dialog under `sandboxNoStory()`, wedging client interaction.
6. Client `CoopSession::sandboxNoStory()` ignored `_clientNoStory` synced via `NoticeKind::SessionFlags`, and non-transition plot/key doors stayed sealed while `ScriptRunner` had no central mechanics-vs-story policy or continuation origin tracking.

## Scope & Target Functions

- `engine/include/reone/game/script/runner.h`, `engine/src/libs/game/script/runner.cpp`: `ScriptRunPolicy`, `ScriptRunner::MechanicsScope`, `setNoStoryMode`, `isAllowedNestedMechanicsScript`, `suppressedStoryEvents`
- `engine/include/reone/game/script/savedsituation.h`, `engine/src/libs/game/script/savedsituation.cpp`, `engine/include/reone/game/action/docommand.h`, `engine/src/libs/game/action/docommand.cpp`: `_mechanicsOrigin` capture & enforcement for deferred `DoCommandAction` and `SavedScriptContinuation`
- `engine/src/libs/game/action/castspellatobject.cpp`, `engine/src/libs/game/script/routine/impl/main.cpp`, `engine/src/libs/game/game.cpp`, `engine/src/libs/game/gamescreens.cpp`: `ScriptRunPolicy::Mechanics` tags, nested `ExecuteScript` allowlist, `Game::playVideo`, `PlayMovie`, `startDialog`, `queueMovie`
- `engine/include/reone/game/object/area.h`, `engine/src/libs/game/object/area.cpp`, `door.{h,cpp}`, `trigger.{h,cpp}`, `encounter.cpp`: in-memory load-time GIT/ARE filtering (`loadScripts`, `loadTriggers`, `loadEncounters`, `loadDoors`, `purgeSandboxStoryObjects`), `Trigger::stripStoryScriptsForSandbox`, `Door::unsealPlotLockForSandbox`, `Encounter::checkTrigger`, `refuseTransitionWhilePartyIsDown`
- `engine/include/reone/game/coopsession.h`, `coopsession.cpp`, `coopflows.cpp`, `coopfree.cpp`, `coopdedicated.cpp`, `scripteventqueue.cpp`: `sandboxNoStory()` client fix, `syncNoStoryState`, `appendNoStoryTelemetry`, `hostDriverConversation`, top-level `ScriptEventQueue::dispatch` guard
- `kotor_player2/engine.py`, `tools/sandbox_runner.py`: `no_story` parameter wiring `--coop-no-story`
- `engine/test/game/nostory.cpp`, `engine/test/CMakeLists.txt`, `tests/test_zero_pause_story_off_and_raids.py`: automated C++ and Python coverage

## Design & Contracts

- **Central VM Choke Point (`ScriptRunner`):** When `noStoryMode` is active, `ScriptRunner::run` and continuation execution block `ScriptRunPolicy::Story` scripts and count them in `suppressedStoryEvents()`. Combat/mechanics callers (`castspellatobject.cpp` spell impacts, `statescripts.2da`, console `runscript`, and nested `ExecuteScript` matching prefixes `k_sp`, `k_sup_`, `k_inc_`, `k_ai_`, `k_def_`, `k_act_` after `k2:` normalization while inside `MechanicsScope`) run under `ScriptRunPolicy::Mechanics`. Deferred `DoCommandAction` and `SavedScriptContinuation` capture `_mechanicsOrigin` at creation time and follow the same rule.
- **In-Memory Load-Time Filtering:** Under `sandboxNoStory()`, `Area::loadScripts` clears ARE scripts; `Area::loadTriggers` skips non-transition triggers (preserving `LinkedToModule` transitions and `ebn12_ebonexit` while stripping their scripts and traps via `Trigger::stripStoryScriptsForSandbox`) without mutating retail game archives; `Area::loadEncounters` skips encounters; `Area::loadDoors` unseals non-static non-transition plot/key doors (`Door::unsealPlotLockForSandbox`) while preserving static locked doors; `Area::purgeSandboxStoryObjects()` provides idempotent cleanup when `noStory` activates post-load.
- **Runtime Seals & Telemetry:** Guard `Game::playVideo`, `PlayMovie`, `Trigger::fireTrap`, `Trigger::disarmTrap`, `Trigger::onExit`, `Encounter::checkTrigger`, `Area::refuseTransitionWhilePartyIsDown`, top-level `ScriptEventQueue::dispatch`, and `CoopSession::hostDriverConversation` (without setting `client.terminalControl` or sending `NoticeKind::TerminalControl`). Client `CoopSession::sandboxNoStory()` honors `_clientNoStory` pushed via `NoticeKind::SessionFlags`, syncs `ScriptRunner::setNoStoryMode`, and reports `noStoryMode`, `suppressedStoryEvents`, `sandboxFilteredTriggers`, `sandboxFilteredEncounters`, and `sandboxUnsealedDoors` in `statusJson()` and `dumpJson()` (preserving non-client `dumpJson()` determinism).
- **Solo Sandbox Wiring:** `GameBridge` and `start_engine` accept `no_story=False`; `tools/sandbox_runner.py` sets `no_story=True` so Quick Local Solo launches with `--coop-no-story`.

## Acceptance Criteria

- Entering vanilla story areas (`tar_m02aa`, `tar_m03aa`, `danm14aa`, `501ond`, `711kor`), walking over triggers/encounters/traps, clicking vanilla NPCs, or firing deferred story scripts under `--coop-no-story` produces zero vanilla dialogs, zero movies, zero wedged `terminalControl` locks, nonzero filtered triggers/encounters/unsealed doors on retail modules, and `noStoryMode == true` across host and client.
- Force/spell impact scripts, nested mechanics scripts, console commands, 3D telegraphs, dynamic `ModMenuScreen`/`p2talk` menus, and area transitions (`LinkedToModule`, `ebn12_ebonexit`) remain 100% operational.
- Quick Local Solo launches with `--coop-no-story` automatically.

## Negative & Edge-Case Checks

- Story mode (`noStory=false`, non-dedicated) preserves all triggers, encounters, trap scripts, plot door locks, movies, and `ScriptRunner` execution untouched.
- Static plot-flagged doors stay locked in sandbox mode; repeated `purgeSandboxStoryObjects()` calls are idempotent; clicking a vanilla NPC 5 times rapidly returns `CommandReject::None` without emitting `NoticeKind::TerminalControl` or wedging `client.terminalControl`.

## Validation

- C++ GTests (`engine/test/game/nostory.cpp` + regression & `Determinism*`): `tests.exe --gtest_brief=1 --gtest_filter="NoStoryTest.*:Area.*:CraftForgeTest.*:Dedicated.*:Coop*:Determinism*"` -> `316 passed, 1 skipped, 0 failed` (`3082 ms`).
- Python tests: `pytest tests/test_zero_pause_story_off_and_raids.py tests/test_local_host.py tests/test_sandbox_server.py tests/test_qa_launcher_and_udp_mux.py -q` -> `38 passed`.
- Live hidden-game checks: `python tools/mmo_telegraph_nopause_nostory_harness.py` (`6/6 passed`, `tar_m02aa`/`501ond`/`711kor`) and isolated Solo Sandbox live probe (`tar_m02aa`/`danm14aa`/`tar_m03aa`, `ORPHAN_ENGINE_COUNT=0`), recorded in `validation/2026-12-07-nostory-1-loadtime-and-vm-chokepoint.json`.
