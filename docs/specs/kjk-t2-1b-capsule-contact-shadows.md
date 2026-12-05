---
id: KJK-T2-1B
title: Soft Capsule Contact Shadows Against Nearby Geometry
repo: kotor-coop-player2
milestone: kjk-tier2
status: Done
labels: enhancement, graphics, spec-sheet, repo:kotor-coop-player2
source_ref: kjk-engine/kjk crates/game/src/shadows.rs, odyssey.wgsl (MIT)
commits: kotor-coop-player2@7a6f369
validation: validation/2026-12-05-kjk-t2-1-probes-contact-shadows-and-mmo-bughunt.json
---

# [KJK-T2-1B] Soft Capsule Contact Shadows Against Nearby Geometry

## Problem

Even with directional shadows or blob shadows, characters and NPCs appear to float slightly above lightmapped floors and beside walls because close-range ambient occlusion contact darkening is absent.

## Scope & Target Functions

- `kotor-coop-player2/include/reone/graphics/{options.h,uniforms.h}`, `src/libs/graphics/preset.cpp`, `src/libs/game/usersettings.cpp`: `contactShadows` (`CB_CONTACTSHADOWS`, Enhanced=true, Retail=false), `kMaxContactShadowCapsules = 24`, `ContactShadowCapsule`, `uContactShadowParams`, `uContactShadowCapsules[24]`
- `kotor-coop-player2/include/reone/scene/lightprobes.h` & `src/libs/scene/lightprobes.cpp`: `buildContactShadowCapsule`
- `kotor-coop-player2/src/libs/scene/graph.cpp`: `SceneGraph::updateContactShadows` sorting enabled visible `Creature` AABBs by camera proximity
- `kotor-coop-player2/glsl/{u_globals.glsl,f_rtr_opaqmodel.glsl}`: `evalContactShadow(fragPosWorld.xyz, geomNormal)`
- `kotor-coop-player2/test/scene/lightprobes.cpp`: `ContactShadowsTest.*`

## Design & Contracts

- Pack up to `24` closest visible creature world bounding capsules `(baseRadius, topStrength)` into `GlobalUniforms` each frame.
- Compute analytic shortest distance from room surface points to nearby capsule segments within `CONTACT_REACH = 0.35 m`, gated by surface normal facing (`smoothstep(-0.12, 0.45, dot(geomN, toCap))`) so ceilings and back-faces are never darkened.
- Multiply room `litSum` smoothly up to `maxDarken = 0.65` modulated by `(1 - shadow * 0.45)`.

## Acceptance Criteria

- Standing characters and companions visibly ground against floor tiles and adjacent walls with soft, flicker-free contact darkening.

## Negative & Edge-Case Checks

- Degenerate flat AABBs, zero-opacity/faded creatures, Force Sight mode, and zero-actor scenes disable contact attenuation cleanly without darkening rooms.

## Validation

- Verified via `tests.exe` (`ContactShadowsTest.*`, `4102 passed, 0 failed`), live hidden-engine `tar_m03ae` A/B capture (`qa-kjk-t2-1-probes-only.png` vs `qa-kjk-t2-1-probes-and-contact.png`, `mean_abs_diff = 0.4532`, `max_diff = 196`, visually inspected), and `validation/2026-12-05-kjk-t2-1-probes-contact-shadows-and-mmo-bughunt.json`.
