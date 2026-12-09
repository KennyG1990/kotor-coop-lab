---
id: REVIVE-1
title: Channeled Hold-Use (E) Downed Co-Op Ally Revive Under Raid Telegraphs
repo: kotor-unscripted
milestone: v0.9.0-coop-combat
status: Done
labels: enhancement, co-op, raid, ui, spec-sheet, repo:kotor-unscripted
source_ref: kotor-coop/engine/{include/reone/{net/protocol.h,game/{cooprevive.h,coopsession.h,object/creature.h}},src/libs/game/{cooprevive.cpp,coopsession.cpp,coopreplication.cpp,coopcommand.cpp,coopfree.cpp,coopcontrol.cpp,coopflows.cpp,combat.cpp,object/creature.cpp,gamekeys.cpp,gui/hudcoop.cpp}} + kotor_player2/mmo_director.py
commits: Wave 3 (`HOTBAR-1` + `REVIVE-1`) implemented and verified
validation: Full GTest suite (4204 passed, 13 pre-existing skips, 0 failed; C10Wave3Revive.* + NetProtocol/NetCoverage green), test_sandbox_server.py field-revive suite green, and live 2-client 1280x720 OpenGL verification + wave3-revive-under-telegraph.png visual audit passed.
---

# [REVIVE-1] Channeled Hold-Use (E) Downed Co-Op Ally Revive Under Raid Telegraphs

## Problem

In persistent zones and raid boss fights, fallen teammates currently have no tense physical field-revive mechanic integrated with ground telegraphs (`REVIVE-1`): allies either wait passively for fight-end auto-getup or rely on chat commands instead of risky positional rescue.

## Scope & Target Functions

- `engine/include/reone/net/protocol.h`: use existing `kProgressDowned` (`1 << 2`) replication bit + revive-channel state packet
- `engine/src/libs/game/coopflows.cpp`, `coopfree.cpp`, `object/creature.cpp`: host-authoritative `3.0s` hold-use (`E`) revive channel within `2.6m`, cancelled on movement, incapacitation, or heavy knockback (`PHYS-3`)
- `engine/src/libs/game/gui/hud.cpp`: screen-projected downed indicator (`HOLD [E] REVIVE`) + live revive progress bar visible to nearby squadmates

## Design & Contracts

- Host validates distance (`<= 2.6m`), line-of-sight, living rescuer, and uninterrupted `3.0s` channel before calling `Creature::resurrect(35)` (`35%` HP) with brief `1.5s` spawn grace + SFX/VFX.
- Interrupting the channel (e.g. dodging out of a red boss cone or getting knocked back by `PHYS-3`) aborts cleanly with zero stuck channel state.

## Acceptance Criteria

- Rescuer holds `E` over a downed co-op ally (`kProgressDowned`), sees a synchronized `3.0s` progress ring/bar on both clients, and restores the ally cleanly while danger telegraphs remain hazardous.

## Negative & Edge-Case Checks

- Dead NPCs without co-op downed state and hostile creatures can never be revived.
- Simultaneous two-player revive attempts on one downed ally never double-trigger `resurrect` or corrupt HP.

## Validation

- Pending Wave 3 C++ GTests + live 2-client OpenGL downed-revive screenshot verification.
