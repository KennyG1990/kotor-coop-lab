---
id: KJK-T2-4B
title: GPU Room AABB Hardware Occlusion Queries With 15-Frame Hysteresis
repo: kotor-unscripted
milestone: kjk-tier2
status: Done
labels: performance, graphics, spec-sheet, repo:kotor-unscripted
source_ref: kotor-coop/engine/{include/reone/scene/{graph.h,roomocclusion.h},src/libs/scene/{graph.cpp,roomocclusion.cpp,CMakeLists.txt},src/apps/engine/engine.cpp,test/{CMakeLists.txt,scene/roomocclusion.cpp}}
commits: Pending commit
validation: validation/2026-12-08-kjk-t2-4b-gpu-room-occlusion.json (4,165/4,178 GTests pass + 13 pre-existing skip, --nullrhi guard verified, tar_m03ae & tar_m09aa 1280x720 FBO verified -16 draw calls / 0.25 mean abs RGB diff, 0 orphans)
---

# [KJK-T2-4B] GPU Room AABB Hardware Occlusion Queries With 15-Frame Hysteresis

## Problem

Fog-range VIS expansion (`KJK-T2-4A`) prevents missing archway pop-in, but can pull hidden adjacent rooms behind solid walls into full draw submission without hardware occlusion culling.

## Scope & Target Functions

- `kotor-coop-player2/src/libs/scene/graph.cpp` & `src/libs/graphics/`: per-room `GL_ANY_SAMPLES_PASSED` AABB query pool with 15-frame hysteresis

## Design & Contracts

- Issue async depth-tested AABB occlusion queries (read back 1-2 frames later with zero pipeline stall) for non-camera rooms inside the VIS/fog set.
- Require `15` consecutive occluded frames before hiding a room, while marking newly visible rooms active immediately on the first passed sample or camera entry.

## Acceptance Criteria

- Hidden rooms behind solid interior bulkheads cull after 15 occluded frames, reducing draw calls with zero flickering or corner pop-in.

## Negative & Edge-Case Checks

- Camera's current room and rooms intersecting camera near-plane are never occlusion-culled.
- OpenGL environments lacking query support degrade cleanly to always-visible.

## Validation

- Evidence JSON: `validation/2026-12-08-kjk-t2-4b-gpu-room-occlusion.json`
- C++ GTests (`VERIFIED`): focused (`*RoomOcclusion*:*LightProbes*:*ObjectLights*:*P1Render*`) `20/20` passed (`1 ms`); full suite `4,178` ran -> `4,165` passed, `13` pre-existing skipped, `0` failed (`64,838 ms`).
- Fork Staging (`VERIFIED`): `play/fork/{,host,join}/engine.exe` (`sha256: c09d162cd1dea67a2bc46182413d96b146e04ee473924b4e61352d625438d4a0`), `verify_engine` x3 passed.
- Dedicated Null-RHI Guard (`VERIFIED`): `roomocc` returns `supported: false, roomsCulled: 0, queriesIssued: 0`.
- Live Multi-Room `1280x720` OpenGL FBO Verification (`VERIFIED`, `0` orphans):
  - `tar_m03ae`: `roomsTracked=9`, `roomsCulled=1`, `opaqueMeshes` `558 -> 557`, `mean_abs_rgb_diff=0.14`.
  - `tar_m09aa`: `roomsTracked=18`, `roomsCulled=1`, `opaqueMeshes` `205 -> 189` (`-16`), `drawCalls` `368 -> 352` (`-16`), `mean_abs_rgb_diff=0.25`.
