---
id: PHYS-3
title: Velocity-Damped Force/Melee Knockback, Wall-Slam Impact & Procedural Hit Recoil
repo: kotor-coop-player2
milestone: v0.9.0-physics-combat
status: Todo
labels: enhancement, combat, physics, animation, spec-sheet, repo:kotor-coop-player2
source_ref: kotor-coop-player2/src/libs/game/object/creature.cpp:1272-1330 (`startKnockback`, `updateKnockdown`)
commits: Pending implementation
validation: Pending C++ walkmesh-clamp/spring tests (`test/game/c10movement.cpp`) and Force Wave live PNG check
---

# [PHYS-3] Velocity-Damped Force/Melee Knockback, Wall-Slam Impact & Procedural Hit Recoil

## Problem

`[REPRODUCED]` `Creature::startKnockback` (`src/libs/game/object/creature.cpp:1272-1330`) translates knocked-back targets at a flat constant velocity (`kKnockbackSpeed * dt`) with no deceleration curve and no wall-impact feedback, while ordinary melee/lightsaber/blaster hits produce zero directional upper-body hit stagger. Full rigid-body JoltPhysics (`KJK-T2-7`) remains deferred because it threatens Odyssey walkmesh/multiplayer determinism; velocity-damped knockback plus procedural torso hit recoil delivers high-impact physicality safely inside Odyssey's walkmesh and d20 sync contract.

## Scope & Target Functions

- `kotor-coop-player2/include/reone/game/hitphysics.h` & `src/libs/game/hitphysics.cpp`: deterministic knockback velocity integrator + view-side torso recoil spring
- `kotor-coop-player2/src/libs/game/object/creature.cpp`: `startKnockback`, `updateKnockdown`, hit reaction impulse trigger
- `kotor-coop-player2/src/libs/scene/node/model.cpp`: additive `torso_g` / `head_g` hit-recoil spring offset
- `kotor-coop-player2/test/game/c10movement.cpp`

## Design & Contracts

- Replace flat linear knockback slide with deterministic velocity-damped integration (`v(t)` decelerating smoothly along walkmesh normals over Force Push / Force Wave / heavy knockback arcs).
- Detect high-velocity walkmesh boundary or closed-door collision during active knockback to emit wall-slam thud SFX (`playFoleyEvent("snd_hitground")`), stone/metal impact dust VFX, and optional local camera micro-impulse.
- Trigger a view-side `150ms` damped spring recoil on `torso_g` / `head_g` away from incoming hit direction whenever a strike lands (while keeping sim positions bit-exact across peers).

## Acceptance Criteria

- Force Push / Force Wave launches targets with crisp easing deceleration and audible/visual wall impacts, and saber/blaster hits visibly rock targets' upper bodies away from strike vectors while preserving multiplayer position parity.

## Negative & Edge-Case Checks

- Knockback NEVER clips creatures outside valid walkmesh triangles or pushes them through closed/locked doors.
- Rapid multi-hit barrages (e.g. Force Storm + Juyo 5-hit rounds) strictly clamp cumulative recoil angle (`<= 22 deg`) so torsos never invert backwards.
- Host and remote peers arrive at identical deterministic end-of-knockback world coordinates.

## Validation

- C++ unit tests in `test/game/c10movement.cpp` verifying walkmesh wall clamping, zero door penetration, damped spring angle caps, and deterministic final positions.
- Live hidden-engine Force Wave + melee combat capture inspected via `read_file`.
