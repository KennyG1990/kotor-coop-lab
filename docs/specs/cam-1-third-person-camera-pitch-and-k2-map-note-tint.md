---
id: CAM-1
title: ThirdPersonCamera Authored Pitch Orientation and K2 HUD Map Note Tinting
repo: kotor-coop-player2
milestone: v0.8.0-mmo-hardening
status: Done
labels: bug, camera, ui
source_ref: kotor-coop-player2/src/libs/game/object/camera/thirdperson.cpp, kotor-coop-player2/src/libs/game/gui/map.cpp, kotor-coop-player2/test/game/object.cpp
commits: kotor-coop-player2@uncommitted
validation: VERIFIED (4113 C++ tests passed across 605 test suites including ThirdPersonCameraPitch tests; visually verified in live 4-client Combined K1+K2 manm26aa captures mmo-4client-cam-pitch.png and mmo-k2-map-notes-tint.png).
---

# [CAM-1] ThirdPersonCamera Authored Pitch Orientation and K2 HUD Map Note Tinting

## Problem

`[REPRODUCED]` Auditing `J0-o/K1Plus2` against our Combined K1+K2 engine exposed two presentation gaps:

1. `ThirdPersonCamera::updateSceneNode()` in `kotor-coop-player2/src/libs/game/object/camera/thirdperson.cpp` computed camera orientation with `glm::quatLookAt` along the eye-to-target vector, ignoring `camerastyle.2da` `_style.pitch` (Odyssey pitch convention where `90` degrees is horizontal, `83` is DEFAULT 7 degrees down, and `60` is Manaan 30 degrees down).
2. `Map::renderNotes()` in `kotor-coop-player2/src/libs/game/gui/map.cpp` checked `_game.isTSL()` instead of `_game.hudPresentation().isTSL()` when tinting map notes, rendering K1 blue note highlights on K2-styled HUD overlays in Combined K1+K2 mode.

## Scope & Target Functions

- `kotor-coop-player2/src/libs/game/object/camera/thirdperson.cpp`: `ThirdPersonCamera::updateSceneNode`
- `kotor-coop-player2/src/libs/game/gui/map.cpp`: `Map::renderNotes`
- `kotor-coop-player2/test/game/object.cpp`: `ThirdPersonCameraPitch.applies_authored_camera_style_pitch_across_styles_and_facings`, `ThirdPersonCameraPitch.falls_back_to_lookat_when_pitch_is_unset_or_invalid`

## Design & Contracts

- When `std::isfinite(_style.pitch) && _style.pitch > 1.0f && _style.pitch < 179.0f`, `ThirdPersonCamera::updateSceneNode()` sets orientation from `glm::angleAxis(_facing, glm::vec3(0.0f, 0.0f, 1.0f)) * glm::angleAxis(glm::radians(_style.pitch), glm::vec3(1.0f, 0.0f, 0.0f))`, preserving `_facing` yaw while applying the exact authored downward pitch from `camerastyle.2da`.
- Outside `(1.0f, 179.0f)` or for non-finite values, `ThirdPersonCamera::updateSceneNode()` preserves the existing `glm::quatLookAt` fallback safely.
- `Map::renderNotes()` switches map note selected/unselected color tint selection to `_game.hudPresentation().isTSL()`, while map coordinate width remains keyed to the module's `_game.isTSL()`.

## Acceptance Criteria

- Authored camera styles (`DEFAULT`, `EbonHawk`, `Combat`, `Manaan`) apply their `camerastyle.2da` pitch across arbitrary `_facing` angles without gimbal collapse or inverted tilt.
- Combined K1+K2 sessions running K2 HUD presentation on K1 modules (`manm26aa`) render K2 emerald/teal map note highlights and base note icons in the in-game Map screen.

## Negative & Edge-Case Checks

- Unset (`0.0f`), negative, `>= 179.0f`, or `NaN` `_style.pitch` values cleanly trigger the safe `glm::quatLookAt` fallback without NaN quaternions.
- K1 map width geometry (`kKotorMapWidth`) remains unaffected by HUD skin epoch so map pins align accurately over K1 module areas.

## Validation

- `kotor-coop-player2/build/bin/tests.exe --gmock_verbose=error`: `4113 passed, 13 skipped, 0 failed` across `605` suites (including `ThirdPersonCameraPitch.applies_authored_camera_style_pitch_across_styles_and_facings` and `ThirdPersonCameraPitch.falls_back_to_lookat_when_pitch_is_unset_or_invalid`).
- Live 4-client Combined K1+K2 `--single-port-mux` run on `manm26aa` (`tools/mmo_multi_client_sync_probe.py`) captured and visually verified `mmo-4client-cam-pitch.png` (crisp downward 3rd-person plaza framing) and `mmo-k2-map-notes-tint.png` (K2 emerald map notes on K1 Manaan map).
