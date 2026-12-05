---
id: KJK-T2-4B
title: GPU Room AABB Hardware Occlusion Queries With 15-Frame Hysteresis
repo: kotor-coop-player2
milestone: kjk-tier2
status: Todo
labels: performance, graphics, spec-sheet, repo:kotor-coop-player2
source_ref: kjk-engine/kjk crates/game/src/room_queries.rs (MIT)
commits: Pending implementation
validation: Pending C++ state-machine test + headless/GPU visibility check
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

- Planned: C++ 15-frame hysteresis state-machine unit tests + live frame/drawcall comparison in multi-room `tar_m03ae`.
