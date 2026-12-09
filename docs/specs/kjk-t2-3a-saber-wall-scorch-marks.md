---
id: KJK-T2-3A
title: Projected Cooling Lightsaber Scorch Decals on Static Geometry
repo: kotor-unscripted
milestone: kjk-tier2
status: Done
labels: enhancement, graphics, vfx, spec-sheet, repo:kotor-unscripted
source_ref: kotor-coop/engine/{include/reone/scene/{sabermarks.h,graph.h},include/reone/game/object/creature.h,src/libs/scene/{sabermarks.cpp,graph.cpp,CMakeLists.txt},src/libs/game/{coopgame.cpp,object/creature.cpp},test/{CMakeLists.txt,scene/sabermarks.cpp}}
commits: Pending commit
validation: validation/2026-12-08-wave2-saber-hilts-scorches-clash.json (3/3 SaberMarksTest + 60/61 focused + 4,174/4,187 full GTests pass + 13 pre-existing skip; K1 tar_m03ae FBO verified peak=2 -> 6.6s cool=0 + PNG inspection, 0 orphans)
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

- Evidence JSON: `validation/2026-12-08-wave2-saber-hilts-scorches-clash.json`
- C++ GTests (`VERIFIED`): `SaberMarksTest` (`3/3` passed); focused (`*HiltStow*:*SaberMarks*:*SaberClash*:*LightsaberAnimation*:*Determinism*:*P2Combat*:*ObjectLights*:*Model*`) `60` passed, `1` skipped (`per_tick_hashes_can_be_dumped`), `0` failed; full suite `4,187` ran -> `4,174` passed, `13` pre-existing skipped, `0` failed (`54,442 ms`).
- Fork Staging (`VERIFIED`): `play/fork/{,host,join}/engine.exe` (`sha256: 4e395a93f3d944bd6aac27adbe2e9c5877fd4edbbdb9ee4ebf9b95d14bf0bd9b`), `3` verified copies.
- Live K1 `tar_m03ae` `1280x720` OpenGL FBO Inspection (`VERIFIED`, `0` orphans):
  - Negative check (unignited): `saber_marks=0`.
  - Wall flourish contact: `saber_marks=2`, glowing molten orange-ember scorch marks visually confirmed cleanly on bulkhead without z-fighting.
  - Cooling expiry: after `6.6s` deactivated wait, `saber_marks=0`.
