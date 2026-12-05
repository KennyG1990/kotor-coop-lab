---
id: KJK-T2-2A
title: Procedural Slope & Stair Foot-Planting IK
repo: kotor-coop-player2
milestone: kjk-tier2
status: Todo
labels: enhancement, animation, spec-sheet, repo:kotor-coop-player2
source_ref: kjk-engine/kjk crates/game/src/foot_plant.rs (MIT)
commits: Pending implementation (ModelSceneNode::_lookAt already present)
validation: Pending C++ IK solver tests + hidden-engine ramp/stair PNG inspection
---

# [KJK-T2-2A] Procedural Slope & Stair Foot-Planting IK

## Problem

Humanoid characters walking or idling on ramps and stairs keep both feet locked to a flat horizontal animation plane, leaving the uphill foot buried inside geometry and the downhill foot hovering in mid-air.

## Scope & Target Functions

- `kotor-coop-player2/src/libs/scene/node/model.cpp`: post-animation leg/pelvis IK solver using left/right foot rays (`walkableElevationsAt` / walkmesh raycast)
- Guarded to bipedal skeletons only (excluding hovering droids/turrets/quadrupeds lacking standard thigh/calf/foot hierarchy)

## Design & Contracts

- Sample ground elevation under left and right foot world positions each frame.
- Lower pelvis smoothly to match the lower foot contact so knees bend instead of hyper-extending, and apply smoothed two-bone analytical leg IK toward each clamped ground height.

## Acceptance Criteria

- Bipedal party members idling on ramps (`tar_m02aa` / `danm13` stairs) plant both boots on the actual sloped surface without floating or burying past ankle height.

## Negative & Edge-Case Checks

- Non-bipedal rigs, seated/cutscene poses, and off-walkmesh anomalies disable foot-plant offset smoothly (`lerp -> 0`).

## Validation

- Planned: C++ 2-bone IK math & non-biped bypass unit tests + hidden-engine ramp screenshot verification.
