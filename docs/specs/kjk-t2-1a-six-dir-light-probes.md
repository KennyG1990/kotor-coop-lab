---
id: KJK-T2-1A
title: 6-Directional Per-Model Light Probes From Room Lightmaps
repo: kotor-coop-player2
milestone: kjk-tier2
status: Done
labels: enhancement, graphics, spec-sheet, repo:kotor-coop-player2
source_ref: kjk-engine/kjk crates/game/src/light_probes.rs, odyssey.wgsl (MIT)
commits: kotor-coop-player2@7a6f369
validation: validation/2026-12-05-kjk-t2-1-probes-contact-shadows-and-mmo-bughunt.json
---

# [KJK-T2-1A] 6-Directional Per-Model Light Probes From Room Lightmaps

## Problem

Dynamic characters and creatures currently receive uniform room ambient plus closest point lights, looking flat and ungrounded compared to rich directional color bounce baked into surrounding room lightmaps.

## Scope & Target Functions

- `kotor-coop-player2/include/reone/graphics/{options.h,uniforms.h,material.h}`, `src/libs/graphics/preset.cpp`, `src/libs/game/usersettings.cpp`: `lightProbes` (`CB_LIGHTPROBES`, Enhanced=true, Retail=false), `FEATURE_LIGHTPROBES` (`1 << 22`), and `uLightProbe[6]` (`offset 464`)
- `kotor-coop-player2/include/reone/scene/lightprobes.h` & `src/libs/scene/lightprobes.cpp`: `decodeTextureRGB` (DXT1/DXT5/RGB/RGBA), `LightProbeGrid::build`, `LightProbeGrid::sample`, `generateProbePositionsFromWalkmeshes`
- `kotor-coop-player2/src/libs/scene/node/model.cpp` & `graph.cpp`: lazy room probe bake (`SceneGraph::updateLightProbes`), `ModelSceneNode::updateLightProbe` (`0.25s` ease)
- `kotor-coop-player2/src/libs/scene/node/mesh.cpp`, `render/pass/retro.cpp`, `glsl/u_locals.glsl`, `glsl/f_rtr_opaqmodel.glsl`: `evalLightProbe(normal)` + indoor IBL tinting
- `kotor-coop-player2/test/scene/lightprobes.cpp`

## Design & Contracts

- Reuse retained CPU `_layers[0].pixels` on lightmap/diffuse `Texture`s and CPU vertices/UV2 on room `Mesh`es.
- Build voxelized ray grid over lightmapped room surfaces on area load; cast 5-ray cones per `+-X/+-Y/+-Z` axis from walkmesh points (`2.0m` spacing, `+1.0m` height) and sample bilinearly across up to `3.2m` XY / `1.6m` Z.
- Evaluate weighted `n*n` directional irradiance in `evalLightProbe` inside `f_rtr_opaqmodel.glsl` without evicting combat/point lights.

## Acceptance Criteria

- Characters standing near colored lightmapped floors/walls pick up subtle directional RGB bounce corresponding to nearby lightmaps without darkening flatly to black or blowing out highlights.

## Negative & Edge-Case Checks

- Rooms lacking lightmap textures, empty rooms, GUI preview models, and out-of-range coordinates return `false` cleanly and fall back to existing room ambient with zero NaN.

## Validation

- Verified via `tests.exe` (`LightProbesTest.*`, `4102 passed, 0 failed`), live hidden-engine `tar_m03ae` A/B capture (`qa-kjk-t2-1-baseline.png` vs `qa-kjk-t2-1-probes-only.png`, `mean_abs_diff = 0.8476`, `max_diff = 227`, visually inspected), and `validation/2026-12-05-kjk-t2-1-probes-contact-shadows-and-mmo-bughunt.json`.
