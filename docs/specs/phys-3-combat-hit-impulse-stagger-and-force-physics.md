---
id: PHYS-3
title: Velocity-Damped Force/Melee Knockback, Wall-Slam Impact & Procedural Hit Recoil
repo: kotor-unscripted
milestone: v0.9.0-physics-combat
status: Done
labels: enhancement, combat, physics, animation, spec-sheet, repo:kotor-unscripted
source_ref: kotor-coop/engine/{include/reone/game/hitphysics.h,include/reone/scene/node/model.h,src/libs/game/{hitphysics.cpp,attack.cpp,object/creature.cpp,coopsession.cpp,coopgame.cpp,saberclash.cpp,CMakeLists.txt},src/libs/scene/node/model.cpp,test/game/{c08effects.cpp,c10movement.cpp}}
commits: Wave 1 (FORMS-1 + PHYS-3) on main
validation: Full GTest 4183 passed / 13 pre-existing skipped / 0 failed (620 suites, 60749 ms); focused C10HitPhysics.* + calibrated C08Test.force_pushed_throws_5_m_with_velocity_damping passed; live Force Push corridor wall-slam green (wall_slam_count 0->1, HP 400->355, target_on_walkmesh=true, wave1-phys3-wall-slam.png).
---

# [PHYS-3] Velocity-Damped Force/Melee Knockback, Wall-Slam Impact & Procedural Hit Recoil

## Problem

`[REPRODUCED]` `Creature::startKnockback` (`src/libs/game/object/creature.cpp:1272-1330`) translates knocked-back targets at a flat constant velocity (`kKnockbackSpeed * dt`) with no deceleration curve and no wall-impact feedback, while ordinary melee/lightsaber/blaster hits produce zero directional upper-body hit stagger. Full rigid-body JoltPhysics (`KJK-T2-7`) remains deferred because it threatens Odyssey walkmesh/multiplayer determinism; velocity-damped knockback plus procedural torso hit recoil delivers high-impact physicality safely inside Odyssey's walkmesh and d20 sync contract.

## Scope & Target Functions

- `engine/include/reone/game/hitphysics.h` & `engine/src/libs/game/hitphysics.cpp`: deterministic knockback velocity integrator, wall-slam detection/damage, and bounded torso recoil spring
- `engine/src/libs/game/object/creature.cpp`: `startKnockback`, `updateKnockdown`, wall-slam damage/SFX/VFX/floating callout
- `engine/include/reone/scene/node/model.h` & `engine/src/libs/scene/node/model.cpp`: directional `torso_g` / `head_g` hit-recoil spring offset (`triggerHitRecoil`)
- `engine/src/libs/game/attack.cpp`: trigger directional recoil on landed strikes
- `engine/test/game/c10movement.cpp`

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

- Full C++ GTest suite on final staged build (`eab434f0fd2317de5f08320c9b4bbb6e50243023b9f3e4bb0f624c0cedc20ab9`): `4196` tests ran across `620` suites -> `4183 PASSED`, `13` pre-existing skipped, `0 FAILED` (`60749 ms`).
- Focused `C10HitPhysics.*` + `C08Test.*` (`119/119` focused GTests passed in `125 ms`): verified velocity-damped knockback decay (`25.0 -> 6.5 m/s`), calibrated `C08Test.force_pushed_throws_5_m_with_velocity_damping` (`> 1.8 m` and `< 2.5 m` at `100 ms`, exact `5.0 m` by `450 ms`), walkmesh boundary wall clamping with zero door penetration, bounded `wallSlamDamage` (`6..24`), and `HitRecoilSpring` angle capping (`<= 22 deg`).
- Live hidden-engine `1280x720` OpenGL verification (`orphan_engine_count: 0`):
  - `phys3_wall_slam`: single-target Force Push (`23`) slammed Sith Trooper into Taris Upper City curved corridor wall (`wall_slam_count: 0 -> 1`, target HP `400 -> 355`, `target_on_walkmesh: true`, `wall_clearance_probe: 0.6`), visually confirmed via `wave1-phys3-wall-slam.png` showing airborne wall impact particles and centered amber Shien stance aura.
- Recorded sanitized evidence in `validation/2026-12-09-wave1-forms1-phys3.json`.
