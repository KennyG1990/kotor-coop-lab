---
id: NOSTORY-1
title: Seal Remaining Vanilla Story Leaks Under --coop-no-story (Videos, Traps, Events, Locks)
repo: kotor-coop-player2
milestone: v0.9.0-alpha-hardening
status: Todo
labels: bug, sandbox, engine, spec-sheet, repo:kotor-coop-player2
source_ref: kotor-coop-player2/src/libs/game/game.cpp:3217, trigger.cpp:542-557, area.cpp:2390, scripteventqueue.cpp:164-200, coopdedicated.cpp:48
commits: Pending implementation
validation: Pending C++ `test/game/dedicated.cpp`, `tests/test_zero_pause_story_off_and_raids.py`, and `START-2` 16-zone sweep
---

# [NOSTORY-1] Seal Remaining Vanilla Story Leaks Under --coop-no-story (Videos, Traps, Events, Locks)

## Problem

`[REPRODUCED]` Direct line-by-line C++ audit shows that while `--coop-no-story` suppresses `Area::runOnEnterScript`, `Trigger::addTenant` `_onEnter`/`_onExit`/`_onClick`, `Door`/`Placeable` scripts, `Game::startDialog`, and `Game::queueMovie`, 6 story-trigger paths still leak when `sandboxNoStory()` is active:
1. `Game::playVideo` (`src/libs/game/game.cpp:3217`) and script routine `PlayMovie` (`src/libs/game/script/routine/impl/main.cpp:7408`) are unguarded.
2. `Trigger::fireTrap` (`trigger.cpp:542`) and `Trigger::disarmTrap` (`trigger.cpp:557`) run vanilla trap/story scripts unguarded.
3. `Area::refuseTransitionWhilePartyIsDown` (`area.cpp:2390`) runs `kTransitionFailScript` unguarded.
4. `ScriptEventQueue` (`scripteventqueue.cpp:164,178`) dispatches `onDialogue` and queued user-defined events prior to line 200's `sandboxNoStory()` check.
5. `CoopSession::hostDriverConversation` (`coopdedicated.cpp:48`) sets `client.terminalControl` and sends `NoticeKind::TerminalControl: on` even though `startDialog()` immediately returns in `noStory`, leaving client terminal state wedged.
6. Plot-locked vanilla doors remain permanently sealed when quest scripts are suppressed.

## Scope & Target Functions

- `kotor-coop-player2/src/libs/game/game.cpp`: `Game::playVideo`
- `kotor-coop-player2/src/libs/game/script/routine/impl/main.cpp`: `PlayMovie`, `StartMovie` / dialog routines
- `kotor-coop-player2/src/libs/game/object/trigger.cpp`: `Trigger::fireTrap`, `Trigger::disarmTrap`
- `kotor-coop-player2/src/libs/game/object/area.cpp`: `Area::refuseTransitionWhilePartyIsDown`
- `kotor-coop-player2/src/libs/game/scripteventqueue.cpp`: `dispatch` top-level `sandboxNoStory()` gate
- `kotor-coop-player2/src/libs/game/coopdedicated.cpp`: `CoopSession::hostDriverConversation`
- `kotor-coop-player2/src/libs/game/object/door.cpp` & `statedump.cpp`: non-story plot door unlock policy + `suppressedStoryEvents` counter

## Design & Contracts

- Guard all 5 unguarded story execution paths (`playVideo`, `PlayMovie`, trap scripts, `kTransitionFailScript`, `ScriptEventQueue` top-level dispatch) when `coop->sandboxNoStory()` is true.
- In `CoopSession::hostDriverConversation`, when `sandboxNoStory()` is active, do NOT start vanilla dialog or set `client.terminalControl` / `NoticeKind::TerminalControl: on`; allow server-owned `ModMenuScreen` / `p2talk` interact dispatch to answer cleanly instead.
- Increment an atomic `suppressedStoryEvents` telemetry counter exposed in `dumpstate` (`Sandbox` / `Coop` section) whenever a vanilla script/video/dialog is blocked.
- Unseal vanilla plot-locked non-transition doors safely when `sandboxNoStory()` is enabled so exploration across K1+K2 sandbox worlds never hits dead-end sealed quest rooms.
- Preserve spell impact scripts (`castspellatobject.cpp:75`), sandbox console commands, `p2talk`, and `ModMenuScreen` UI completely intact.

## Acceptance Criteria

- Walking over cutscene triggers, clicking vanilla NPCs, activating story terminals, or triggering movies under `--coop-no-story` produces zero vanilla dialogs, zero movies, zero wedged `terminalControl` locks, and nonzero `suppressedStoryEvents` when story triggers attempt to fire.
- Force powers, combat hit visuals, dynamic quest NPCs (`ModMenuScreen`/`p2talk`), and zone transitions remain 100% operational.

## Negative & Edge-Case Checks

- Story co-op mode (`--coop-mode story` without `--coop-no-story`) runs every vanilla dialog, movie, trap script, and plot lock completely unchanged.
- Clicking a vanilla NPC 5 times rapidly under `--coop-no-story` does NOT wedge `terminalControl`, allowing immediate interaction with sandbox dynamic quest brokers afterwards.

## Validation

- C++ unit tests in `kotor-coop-player2/test/game/dedicated.cpp`.
- `NO_PROXY=127.0.0.1,localhost python -m pytest tests/test_zero_pause_story_off_and_raids.py`
- `python tools/mmo_telegraph_nopause_nostory_harness.py` + `START-2` 16-zone landing sweep.
