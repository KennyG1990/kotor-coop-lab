---
id: KJK-T2-1B
title: Soft Capsule Contact Shadows Against Nearby Geometry
repo: kotor-coop-player2
milestone: kjk-tier2
status: Todo
labels: enhancement, graphics, spec-sheet, repo:kotor-coop-player2
source_ref: kjk-engine/kjk crates/game/src/shadows.rs, odyssey.wgsl (MIT)
commits: Pending implementation
validation: Pending C++ math test + hidden-engine floor/wall contact PNG inspection
---

# [KJK-T2-1B] Soft Capsule Contact Shadows Against Nearby Geometry

## Problem

Even with directional shadows or blob shadows, characters and NPCs appear to float slightly above lightmapped floors and beside walls because close-range ambient occlusion contact darkening is absent.

## Scope & Target Functions

- `kotor-coop-player2/src/libs/scene/graph.cpp` & `src/libs/graphics/shader/`: upload nearest active character/creature shadow capsules (`<= N` closest actors)
- `kotor-coop-player2/glsl/f_model.glsl`: analytic capsule-segment distance darkening within `CONTACT_REACH = 0.35 m`

## Design & Contracts

- Pack active nearby creature bounding capsules `(a, b, radius)` sorted by camera/room proximity into a bounded uniform array.
- Evaluate shortest segment-to-surface distance clamped to `CONTACT_REACH = 0.35 m` on walkable/room surfaces to apply smooth soft contact AO.

## Acceptance Criteria

- Standing characters and companions visibly ground against floor tiles and adjacent walls with soft, flicker-free contact darkening.

## Negative & Edge-Case Checks

- Zero actors in room or zero capsule radius disables attenuation cleanly without darkening the room.

## Validation

- Planned: C++ capsule packing/bounds unit tests + hidden-engine A/B screenshot comparison showing character feet grounded cleanly.
