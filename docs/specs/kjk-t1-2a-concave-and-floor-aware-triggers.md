---
id: KJK-T1-2A
title: Concave Polygon & Stacked-Floor Trigger Geometry (Q-0023 / Q-0024)
repo: kotor-coop-player2
milestone: kjk-tier1
status: Done
labels: bug, engine, spec-sheet, repo:kotor-coop-player2
source_ref: kjk-engine/kjk QUIRKS.md Q-0023, Q-0024 (MIT)
commits: kotor-coop-player2@8d49e72, kotor-coop@fd2e166
validation: validation/2026-12-04-kjk-tier1-fixes-and-f12-report.json
---

# [KJK-T1-2A] Concave Polygon & Stacked-Floor Trigger Geometry (Q-0023 / Q-0024)

## Problem

`TriggerSceneNode::isIn` triangulated triggers as a centroid fan (misfiring on 44 K1 and 20 TSL concave polygons such as Tatooine dunes and Endar Spire reinforcements) and checked 2D `(x, y)` only (firing across stacked floors).

## Scope & Target Functions

- `kotor-coop-player2/src/libs/scene/node/trigger.cpp`: `TriggerSceneNode::isIn` even-odd point-in-polygon
- `kotor-coop-player2/include/reone/scene/graph.h` & `src/libs/scene/graph.cpp`: `ISceneGraph::walkableElevationsAt`
- `kotor-coop-player2/src/libs/game/object/trigger.cpp`: `Trigger::isIn(const glm::vec3 &)` floor disambiguation

## Design & Contracts

- Replace centroid triangle fan with exact 2D even-odd ray-crossing polygon containment over `_geometry`.
- Query `walkableElevationsAt(x, y)`: when stacked floors exist at `(x, y)`, match entity Z against the trigger elevation within `+-0.5 m` while preserving floating single-floor triggers (e.g. Dantooine Star Map at `+7.5 m`) and off-mesh `+-2.0 m` fallback.

## Acceptance Criteria

- Concave L/U-shaped triggers fire only inside true polygon bounds and stacked bridges/catwalks no longer fire triggers from floors above or below.

## Negative & Edge-Case Checks

- Degenerate `< 3` vertex triggers return `false` safely.
- Single-floor floating triggers remain reachable across valid walkmesh heights.

## Validation

- Verified via C++ trigger unit tests and live runtime in `validation/2026-12-04-kjk-tier1-fixes-and-f12-report.json`.
