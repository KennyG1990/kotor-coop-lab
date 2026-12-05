---
id: KJK-T2-1A
title: 6-Directional Per-Model Light Probes From Room Lightmaps
repo: kotor-coop-player2
milestone: kjk-tier2
status: Todo
labels: enhancement, graphics, spec-sheet, repo:kotor-coop-player2
source_ref: kjk-engine/kjk crates/game/src/light_probes.rs, odyssey.wgsl (MIT)
commits: Pending implementation (CPU lightmap pixels & UV2 verified already retained)
validation: Pending C++ unit test + hidden-engine A/B lightmap room PNG inspection
---

# [KJK-T2-1A] 6-Directional Per-Model Light Probes From Room Lightmaps

## Problem

Dynamic characters and creatures currently receive uniform room ambient plus closest point lights, looking flat and ungrounded compared to rich directional color bounce baked into surrounding room lightmaps.

## Scope & Target Functions

- `kotor-coop-player2/include/reone/scene/` & `src/libs/scene/`: lightmap irradiance probe baker & spatial lookup
- `kotor-coop-player2/src/libs/scene/node/model.cpp`: per-model 6-axis (`+-X/+-Y/+-Z`) probe sampling
- `kotor-coop-player2/src/libs/graphics/shader/` & `glsl/f_model.glsl`: 6-dir ambient probe uniform evaluation

## Design & Contracts

- Reuse already-retained CPU `_layers[0].pixels` on lightmap `Texture`s and CPU vertices/UV2 on room `Mesh`es.
- On room/area load, project static lightmap triangles into spatial 6-direction irradiance probes over room geometry.
- Each frame, interpolate nearest probe(s) at dynamic `ModelSceneNode` world origin and blend directional probe ambient in `f_model.glsl`.

## Acceptance Criteria

- Characters standing near colored lightmapped floors/walls pick up subtle directional RGB bounce corresponding to nearby lightmaps without darkening flatly to black.

## Negative & Edge-Case Checks

- Rooms lacking lightmap textures or outside probe bounds fall back smoothly to existing room ambient color with zero NaN.

## Validation

- Planned: C++ probe-sampling unit tests + hidden-engine A/B rendered PNG capture in contrasted colored-lightmap room (`tar_m03aa` / `korr_m36aa`).
