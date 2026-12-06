---
id: PHYS-2
title: 3D Lightsaber Blade-Segment Clash Physics, Dynamic Flash, Hitstop & Bolt Ricochet
repo: kotor-coop-player2
milestone: v0.9.0-physics-combat
status: Todo
labels: enhancement, combat, physics, vfx, spec-sheet, repo:kotor-coop-player2
source_ref: kotor-coop-player2/src/libs/game/object/creature.cpp:3062-3072,4715-4719, hitvisuals.cpp
commits: Pending implementation
validation: Pending C++ 3D segment-intersection & determinism tests plus live 2-Jedi saber duel PNG sequence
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

- Add C++ unit tests for 3D closest-segment math (skew, crossing, parallel, clamped endpoints) and simulation determinism.
- Capture a live hidden-engine 2-Jedi saber duel sequence in `Engine` and inspect clash intersection sparks & lighting frames via `read_file`.
