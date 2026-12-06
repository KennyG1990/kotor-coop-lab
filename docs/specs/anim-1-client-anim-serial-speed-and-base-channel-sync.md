---
id: ANIM-1
title: Client Animation Serial Restart, Speed Sync, and Base Channel Comparison
repo: kotor-coop-player2
milestone: v0.8.0-mmo-hardening
status: Done
labels: bug, networking, animation
source_ref: kotor-coop-player2/src/libs/game/{coopreplication.cpp,coopsession.cpp}, kotor-coop-player2/include/reone/game/coopreplication.h
commits: kotor-coop-player2@9672a71
validation: VERIFIED (4107 C++ tests passed; live 2-client Combined K1+K2 mux sync check passed with observed animations pause1 -> run, animSerial=22, 0.0m drift, ORPHAN_ENGINE_COUNT=0).
---

# [ANIM-1] Client Animation Serial Restart, Speed Sync, and Base Channel Comparison

## Problem

`[REPRODUCED]` In `kotor-coop-player2/src/libs/game/coopsession.cpp` and `coopreplication.cpp`, the host increments `animSerial` whenever an animation clip restarts on an object, but `clientApplyEntity()` never checks whether `animSerial` changed across `kFieldAnim` deltas, and `CoopReplication::apply()` checks `channels.front()` instead of `replicatedChannel(*model)` and ignores `animSpeed` changes.

## Scope & Target Functions

- `kotor-coop-player2/include/reone/game/coopreplication.h`: `CoopReplication::apply`
- `kotor-coop-player2/src/libs/game/coopreplication.cpp`: `CoopReplication::apply`
- `kotor-coop-player2/src/libs/game/coopsession.cpp`: `CoopSession::clientApplyEntity`, `CoopSession::dumpJson`
- `kotor-coop-player2/test/game/coopnet.cpp`: animation serial, speed, and threshold unit tests

## Design & Contracts

- Add `bool forceAnimRestart = false` to `CoopReplication::apply(Game &game, Object &object, const net::EntityState &state, uint16_t fields, bool forceAnimRestart = false)`.
- Detect base animation clip via `replicatedChannel(*model)` inside `CoopReplication::apply`, restart via `playAnimation()` whenever `forceAnimRestart` is true or `cur->anim->name()`, `flags`, or `animSpeed` (`fabs > 0.01f`) differ, and call `setAnimationTime(state.animTime)`.
- In `clientApplyEntity()`, compute `animRestarted = (record.fields & kFieldAnim) != 0 && !replica.state.anim.empty() && record.state.animSerial != replica.state.animSerial` before merging entity state and pass `animRestarted` to `CoopReplication::apply`.
- Expose `animSerial` and `animSpeed` alongside `anim` inside `CoopSession::dumpJson()` (`coopdump`).

## Acceptance Criteria

- Same-clip animation restarts with incremented `animSerial` restart the clip on remote clients even when `|cur->time - state.animTime| <= 0.18s`.
- Mid-clip `animSpeed` changes (e.g., Force Speed / Slow) update playback speed on remote clients cleanly.
- Talking/overlay channels above the base channel no longer trigger false body clip restarts.

## Negative & Edge-Case Checks

- With unchanged `animSerial`, matching clip/flags/speed, and `|cur->time - state.animTime| <= 0.18f`, client animation playback time is NOT snapped backwards.

## Validation

- `kotor-coop-player2/build/bin/tests.exe --gmock_verbose=error`: `4107 passed, 13 skipped, 0 failed` across `603` test suites (including 3 new `AnimSyncTestCreature` tests for `animSerial`, `animSpeed`, and same-serial drift guard).
- Live 2-client Combined K1+K2 `--single-port-mux` check (`tools/mmo_two_client_anim_sync_check.py`): `SyncA` moved `1.62m` in `manm26aa`, replicated cleanly to `SyncB` (`pos_drift_before_m=0.0`, `pos_drift_after_m=0.0`, `observed_move_anims=["pause1", "run"]`, `replicated_anim="run"`, `replicated_anim_serial=22`, `local_anim="run"`), `vps3-two-client-anim-sync.png` visually inspected crisp, `ORPHAN_ENGINE_COUNT=0`.
