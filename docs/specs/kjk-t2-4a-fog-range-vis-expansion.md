---
id: KJK-T2-4A
title: Fog-Range VIS Room Expansion (Q-0305 Anti-Pop-In)
repo: kotor-coop-player2
milestone: kjk-tier2
status: Done
labels: bug, performance, graphics, spec-sheet, repo:kotor-coop-player2
source_ref: kjk-engine/kjk QUIRKS.md Q-0305 (MIT)
commits: kotor-coop-player2@29eaea7, kotor-coop@8867b3c
validation: validation/2026-12-05-kjk-t2-4a-fog-vis-and-t2-5-weather.json
---

# [KJK-T2-4A] Fog-Range VIS Room Expansion (Q-0305 Anti-Pop-In)

## Problem

Some KotOR modules (such as cantina archways and long corridors) omit valid adjacent room pairs from static `.vis` tables, causing destination rooms within visible `SunFogFar` sightlines to pop out completely.

## Scope & Target Functions

- `kotor-coop-player2/include/reone/game/object/area.h`: `isRoomWithinFogRange` helper
- `kotor-coop-player2/src/libs/game/object/area.cpp`: `Area::updateRoomVisibility()` fog-range union
- `kotor-coop-player2/test/game/area_vis.cpp`

## Design & Contracts

- Keep static `.vis` adjacency active, and additionally mark any room whose world-space AABB distance to the camera is `<= max(_fogFar, MIN_RANGE)` as visible so fogged rooms inside draw distance never vanish behind open doorways.

## Acceptance Criteria

- Adjacent rooms inside `_fogFar` remain rendered across open archways (verified in `tar_m03ae` cantina).

## Negative & Edge-Case Checks

- Far rooms beyond `SunFogFar` outside `.vis` stay culled.
- Degenerate/uninitialized room AABBs are skipped safely.

## Validation

- Verified via `tests.exe` (`4097 passed, 0 failed`) and live `tar_m03ae` render (`qa-kjk-t2-cantina-fogvis.png`) in `validation/2026-12-05-kjk-t2-4a-fog-vis-and-t2-5-weather.json`.
