---
id: MMO-BUG-12
title: Prevent Sandbox Dedicated Shard Hijack on Client Exit Triggers & Transition Doors
repo: kotor-unscripted
milestone: v0.9.0-alpha-hardening
status: Done
labels: bug, engine, cpp, mmo, critical, spec-sheet, repo:kotor-unscripted
source_ref: engine/src/libs/game/coopflows.cpp; engine/test/game/nostory.cpp
commits: main (Wave 13 headless bug hunt)
validation: PASS — C++ GTest `NoStoryTest.*:CoopDedicatedSessionTest.*:CoopReadyCheck.*` (21/21 PASS) & live `tools/mmo_hub_kiosk_and_safezone_harness.py` (6/6 PASS)
---

# [MMO-BUG-12] Prevent Sandbox Dedicated Shard Hijack on Client Exit Triggers & Transition Doors

## Problem

`[REPRODUCED]` Live headless testing of `tools/mmo_hub_kiosk_and_safezone_harness.py` failed on `native_dan13_ebon_ramp_trigger_redirected`. When `Alice` walked across `dan13_tom12aa` (`danm13` Ebon Hawk boarding ramp trigger, whose story `OnClick` script had been stripped by `Trigger::stripStoryScriptsForSandbox()` under `NOSTORY-1`), `CoopSession::afterTick()` -> `hostCheckClientExits()` (`coopflows.cpp:783-829`) and `CoopUse::Transition` (`coopflows.cpp:289-320`) called `hostStartReadyCheck(...)` without checking `isSandboxHost()`. On a 1-client dedicated shard, `_ready.evaluate()` passed on the very first tick and executed `_game.scheduleModuleTransition("ebo_m12aa", ...)`, despawning the live guest (`hostStandInPause() == "transition"`), hijacking the `danm13` shard process into `ebo_m12aa`, and breaking `ShardRedirect` to the guest's isolated Ebon Hawk shard.

## Scope & Target Functions

- `engine/src/libs/game/coopflows.cpp`: `CoopSession::hostUseObject` (`CoopUse::Transition` `arrive` lambda), `CoopSession::hostStartReadyCheck`, `CoopSession::hostCheckClientExits`
- `engine/test/game/nostory.cpp`: `sandbox_host_exit_trigger_and_door_never_hijack_shard`

## Design & Contracts

- On a sandbox host (`isSandboxHost() == true`):
  - `hostCheckClientExits()` routes any guest crossing a linked transition trigger into `interceptTransition(...)` (recording a `module_transition` `SandboxInteraction`) instead of starting a co-op `ReadyCheck` or host module load.
  - `CoopUse::Transition` `arrive` routes linked transition doors through `interceptTransition(...)` and returns early.
  - `hostStartReadyCheck(...)` enforces defense-in-depth by checking `if (isSandboxHost())` at entry: never starts `_ready` or calls `_game.scheduleModuleTransition(...)` on a sandbox shard, while forwarding valid `triggerer` exits to `interceptTransition(...)`.
- Standard story/non-sandbox co-op sessions (`isSandboxHost() == false`) preserve existing `ReadyCheck` and `hostOnlyTransitions` behavior untouched.

## Acceptance Criteria

- Stepping a guest onto `dan13_tom12aa` (or using a linked transition door) on a dedicated sandbox host emits zero `ReadyCheck` packets, keeps `TestGameModule::scheduledTransition` empty, keeps the guest alive in its shard, and records a `module_transition` `SandboxInteraction` for Python cluster `ShardRedirect`.
- `tools/mmo_hub_kiosk_and_safezone_harness.py` redirects `Alice` from `danm13` onto her private `ebo_m12aa` shard cleanly (`6/6 PASS`).

## Negative & Edge-Case Checks

- Both `dan13_tom12aa` (with stripped `OnClick` after `NOSTORY-1`) and an `OpenDoor` `CommandType::OpenDoor` transition on a sandbox host must emit zero `ReadyCheck` frames and zero local module loads.
- Non-sandbox co-op `CoopReadyCheck.*` tests continue to pass without regression.

## Validation

- Incremental CMake build (`--parallel 8`) of `engine` + `tests` and GTest `NoStoryTest.*:CoopDedicatedSessionTest.*:CoopReadyCheck.*`.
- Restage `play/fork/engine.exe` + `play/fork/engine.json` and run `tools/mmo_hub_kiosk_and_safezone_harness.py` (`ORPHAN_ENGINE_COUNT=0`).
