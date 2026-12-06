---
id: PHYS-1
title: Continuous Procedural Head/Torso Gaze Tracking, Turn Banking & Stance Sway
repo: kotor-coop-player2
milestone: v0.9.0-physics-combat
status: Todo
labels: enhancement, animation, physics, spec-sheet, repo:kotor-coop-player2
source_ref: kotor-coop-player2/src/libs/scene/node/model.cpp:890-968 (`beginLookAt`, `applyLookAt`)
commits: Pending implementation
validation: Pending C++ bone-clamp tests (`test/scene/model.cpp`) and hidden-engine visual check
---

# [PHYS-1] Continuous Procedural Head/Torso Gaze Tracking, Turn Banking & Stance Sway

## Problem

`[REPRODUCED]` `ModelSceneNode::beginLookAt/applyLookAt` (`src/libs/scene/node/model.cpp:890-968`) exists, yet nothing continuously drives head/torso gaze or locomotion momentum during free roam and combat. Characters run, turn, idle, and duel with stiff canned playback that ignores turn inertia, targets, and nearby speakers. (Complements `KJK-T2-2A` foot-planting IK and `KJK-T2-2B` hip-stowed saber hilts.)

## Scope & Target Functions

- `kotor-coop-player2/include/reone/game/proceduralbody.h` & `src/libs/game/proceduralbody.cpp`: new view-side kinematic controller
- `kotor-coop-player2/src/libs/game/object/creature.cpp`: feed velocity, angular turn rate, combat/conversation target, and posture state into procedural bone controller
- `kotor-coop-player2/src/libs/scene/node/model.cpp`: additive/blended `torso_g` + `head_g` bone offset application
- `kotor-coop-player2/test/scene/model.cpp`

## Design & Contracts

- Keep 100% view-side with ZERO extra network bandwidth and zero simulation-tick side effects.
- Drive three subtle, responsive procedural layers on humanoid rigs:
  1. Split-weight gaze tracking (`30% torso_g`, `70% head_g`) smoothly orienting toward active combat target, current conversation speaker, or nearest moving player/NPC within `10m`.
  2. Angular-velocity banking (`<= 8 deg` lean into turns) + spring-damped start/stop pitch impulse (`<= 6 deg`) when sprinting/halting.
  3. Subtle combat/idle stance breathing cadence.
- Automatically blend weight to `0.0` during cutscenes, knockdowns, force pushes, or dead poses so scripted keyframes are never overridden.

## Acceptance Criteria

- Humanoid party members, players, and NPCs visibly lean naturally into sprint turns and track their combat foes / dialogue speakers smoothly without stiffening up or snapping.

## Negative & Edge-Case Checks

- Non-humanoid skeletons lacking `head_g` or `torso_g` (droids, gizka, tuk'ata, rancors) safely skip missing bones with zero NaN matrices or crashes.
- Hard angular clamps (`|yaw| <= 65 deg`, `|pitch| <= 35 deg`) guarantee heads and torsos never twist backwards.

## Validation

- C++ unit tests in `test/scene/model.cpp` asserting angular clamps, missing-bone safety, and `weight=0` during knockdown/cutscene states.
- Live hidden-engine before/after capture inspecting turn banking and combat gaze tracking via `read_file`.
