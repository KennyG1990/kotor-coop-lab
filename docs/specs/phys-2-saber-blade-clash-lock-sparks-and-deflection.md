---
id: PHYS-2
title: 3D Lightsaber Blade-Segment Clash Physics, Dynamic Flash, Hitstop & Bolt Ricochet
repo: kotor-unscripted
milestone: v0.9.0-physics-combat
status: Done
labels: enhancement, combat, physics, vfx, spec-sheet, repo:kotor-unscripted
source_ref: kotor-coop/engine/{include/reone/game/{attack.h,saberclash.h,object/creature.h},include/reone/scene/{graph.h,node/model.h},src/libs/game/{attack.cpp,saberclash.cpp,coopgame.cpp,CMakeLists.txt,object/creature.cpp,action/{attackobject.cpp,cutsceneattack.cpp,usefeat.cpp}},src/libs/scene/{graph.cpp,node/model.cpp},test/{CMakeLists.txt,game/saberclash.cpp}}
commits: Pending commit
validation: validation/2026-12-08-wave2-saber-hilts-scorches-clash.json (3/3 SaberClashTest + 60/61 focused + 4,174/4,187 full GTests pass + 13 pre-existing skip; K1 tar_m03ae FBO verified duel clash=1 + ricochet=1 + PNGs, 0 orphans)
---

# [PHYS-2] 3D Lightsaber Blade-Segment Clash Physics, Dynamic Flash, Hitstop & Bolt Ricochet

## Problem

`[REPRODUCED]` `Creature::presentBladeContact()` (`src/libs/game/object/creature.cpp:3062-3072`) currently spawns only a single static `kSparksParry` emitter at one duelist's `lightsaberhook` bone on animation `"contact"` events. Clashing lightsabers never compute their actual 3D world-space blade intersection point, produce no dynamic clash point-light flash, have zero tactile micro-hitstop or recoil spring between blades, and deflected blaster bolts do not visibly ricochet off the blade contact point. (Complements `KJK-T2-3A` wall scorches and `KJK-T2-3B` body hit marks.)

## Scope & Target Functions

- `kotor-coop-player2/include/reone/game/saberclash.h` & `src/libs/game/saberclash.cpp`: real-time 3D line-segment closest-point math, clash point VFX/light trigger, and hitstop state
- `kotor-coop-player2/src/libs/game/object/creature.cpp`: `presentBladeContact`, `onEventSignalled`, `update` (`_saberHitstopTimer`)
- `kotor-coop-player2/src/libs/game/combat.cpp` & `hitvisuals.cpp`
- `kotor-coop-player2/src/libs/scene/objectlights.cpp`

## Design & Contracts

- Derive world-space blade segments `(hiltPos, tipPos)` from active right/left-hand saber hooks and blade length (`~1.05m`, supporting single, dual-wield, and double-bladed sabers).
- Compute exact closest segment-to-segment intersection point between dueling saber combatants on parry/clash events (or proximity `< 0.35m` during active opposing swings, rate-limited per swing to avoid spam).
- At the exact computed 3D blade intersection:
  1. Spawn a directional spark + smoke burst oriented along the cross-product normal of the two blades.
  2. Flash a short (`0.12s`) transient dynamic clash point light whose RGB blends both combatants' blade colors within `objectlights` budget.
  3. Trigger a `45ms` view-only animation hitstop + brief recoil impulse so blades visibly lock/bounce without shifting the authoritative 3.0s d20 combat simulation clock.
  4. On blaster bolt deflection (`BlasterDeflection`), reflect the bolt projectile vector out from the saber blade segment rather than vanishing cleanly or originating from feet.

## Acceptance Criteria

- In a 2-Jedi saber duel, clashes spark and illuminate dynamically right where the glowing blades cross in 3D space with a crisp micro-hitstop, and deflected bolts bounce physically off the blade.

## Negative & Edge-Case Checks

- Parallel blade segments (`|cross| ~ 0`), dual-wield/double-blade combinations, and unarmed-vs-saber melee degrade gracefully with zero divide-by-zero or NaN transforms.
- Hitstop stays strictly view-side: `test/game/determinism.cpp` and `test/game/p2combat.cpp` prove zero d20 tick/damage drift.
- Transient clash lights respect active scene dynamic light pool limits cleanly.

## Validation

- Evidence JSON: `validation/2026-12-08-wave2-saber-hilts-scorches-clash.json`
- C++ GTests (`VERIFIED`): `SaberClashTest` (`3/3` passed); focused (`*HiltStow*:*SaberMarks*:*SaberClash*:*LightsaberAnimation*:*Determinism*:*P2Combat*:*ObjectLights*:*Model*`) `60` passed, `1` skipped (`per_tick_hashes_can_be_dumped`), `0` failed; full suite `4,187` ran -> `4,174` passed, `13` pre-existing skipped, `0` failed (`54,442 ms`).
- Fork Staging (`VERIFIED`): `play/fork/{,host,join}/engine.exe` (`sha256: 4e395a93f3d944bd6aac27adbe2e9c5877fd4edbbdb9ee4ebf9b95d14bf0bd9b`), `3` verified copies.
- Live K1 `tar_m03ae` `1280x720` OpenGL FBO Inspection (`VERIFIED`, `0` orphans):
  - 2-Jedi saber duel (`g_darkjedi01`): `clash_count=1`, visually confirmed crossed blue/red blades, radial sparks, and dynamic clash flash illuminating the Dark Jedi robes.
  - Blaster deflection (`g_sithtroop01` at `6.4m`): `ricochet_count=1`, visually confirmed radial blade deflection sparks, flash lighting, and outward bolt ricochet trajectory.
