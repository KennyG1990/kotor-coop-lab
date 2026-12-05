---
id: KJK-T2-3A
title: Projected Cooling Lightsaber Scorch Decals on Static Geometry
repo: kotor-coop-player2
milestone: kjk-tier2
status: Todo
labels: enhancement, graphics, vfx, spec-sheet, repo:kotor-coop-player2
source_ref: kjk-engine/kjk crates/game/src/saber_marks.rs (MIT)
commits: Pending implementation
validation: Pending C++ decal ring-buffer test + hidden-engine saber wall contact PNG inspection
---

# [KJK-T2-3A] Projected Cooling Lightsaber Scorch Decals on Static Geometry

## Problem

Swinging an ignited lightsaber past walls, bulkheads, or crates leaves zero molten surface glow or cooling scorch trail.

## Scope & Target Functions

- `kotor-coop-player2/include/reone/scene/` & `src/libs/scene/`: bounded scorch decal ring-buffer + segment projection against static room/placeable geometry

## Design & Contracts

- Intersect ignited saber blade segments against nearby static room/placeable collision geometry during swings.
- Emit oriented molten quad/capsule decals biased slightly along hit normal (`z`-offset) that cool from bright orange-white plasma glow to dark char over ~6 seconds and fade cleanly via FIFO ring buffer (`max <= 64`).

## Acceptance Criteria

- Saber swings brushing walls/pillars produce glowing orange slashes that cool and fade cleanly without z-fighting.

## Negative & Edge-Case Checks

- Unignited or holstered hilts emit zero marks; ring-buffer overflow recycles oldest mark cleanly with bounded GPU memory.

## Validation

- Planned: C++ ring-buffer & hit-projection unit tests + hidden-engine saber swing capture.
