---
id: VIS-1
title: Prevent Wall-Snapped Placeables From Clipping Through Room Geometry
repo: kotor-unscripted
milestone: kjk-tier2
status: Done
labels: bug, visual, rendering, engine, spec-sheet, repo:kotor-unscripted
source_ref: kotor-coop/engine/{src/libs/game/object/area.cpp,test/game/area.cpp}
commits: Pending commit
validation: validation/2026-12-08-vis1-placeable-wall-clip-and-trailer.json (35/35 focused + 4,175/4,175 full GTests + 13 pre-existing skip; Manaan manm26aa FBO verified zero box-in-wall clipping, 0 orphans; 1080p promo trailer mastered & visually audited)
---

# [VIS-1] Prevent Wall-Snapped Placeables From Clipping Through Room Geometry

## Problem

In Manaan (`manm26aa`) and similar sloped-plinth corridors, Persistent Galaxy hub kiosks and supply boxes (`PLC_FOOTLOCKER`) spawned via `coopsandbox spawn_placeable` appeared visibly embedded half inside and half outside corridor walls. Root cause in `Area::snapPlaceableAgainstWall` (`engine/src/libs/game/object/area.cpp`):

1. It applied a fixed `0.45f` standoff regardless of the spawned placeable's horizontal AABB `halfWidth` / `halfDepth` (`PLC_FOOTLOCKER` is `~0.60m x 1.20m`).
2. It probed only ankle height (`z + 0.10f`) against the floor walkmesh rather than testing 3D room wall/plinth geometry (`SceneGraph::testStaticGeometrySegment`), causing wide placeables to protrude into angled corridor wall skirting.
3. It did not verify walkable lateral shoulder width or all 4 bounding-box corners at chest height.

## Scope & Target Functions

- `engine/src/libs/game/object/area.cpp`: `Area::snapPlaceableAgainstWall`
- `engine/test/game/area.cpp`: `WallClipMockSceneGraph`, `walkableDisc`, and `Area.vis1_snap_placeable_clears_sloped_wall_geometry_and_falls_back_on_tight_corners`
- `.cpp`-only implementation (zero header signature changes).

## Design & Contracts

- Measure horizontal `halfWidth` and `halfDepth` from `object.sceneNode()->aabb()` (when loaded) and compute effective standoff `effStandOff = std::max(wallStandOff, halfDepth + 0.35f)`.
- Cast 3D static-geometry rays along wall direction (`testStaticGeometrySegment`) across `kProbeHeights = {0.35f, 0.85f, 1.35f}` so cantilevered or angled upper wall plinths push the anchor forward cleanly into the room.
- Verify walkable lateral shoulders (`±(halfWidth + 0.20f)`), front corridor clearance (`halfDepth + 1.10f`), and all 4 bounding-box corners against `testStaticGeometrySegment` at `kCornerHeights = {0.35f, 0.90f}`; fall back cleanly to `snapObjectToWalkmeshSafe` if any check fails in tight alcoves.

## Acceptance Criteria

- Spawned kiosks and footlockers (`PLC_FOOTLOCKER`, consoles) in Manaan (`manm26aa`) and open plazas rest completely on walkable tiles clear of corridor wall plinths and doorframes with zero mesh interpenetration.
- Both new positive overhang clearance and negative tight-corner fallback assertions pass in `tests.exe`.

## Negative & Edge-Case Checks

- Tight corner alcoves with conflicting lateral/front 3D wall hits reject the wall-hug placement cleanly (`false`) and fall back to `snapObjectToWalkmeshSafe` without placing the object half inside a wall.
- Existing `Area.*` walkmesh and spawning tests remain 100% green.

## Validation

- Evidence JSON: `validation/2026-12-08-vis1-placeable-wall-clip-and-trailer.json`
- C++ Build & GTests (`VERIFIED`): focused (`*Area*:*HiltStow*:*SaberMarks*:*SaberClash*`) `35` passed, `0` failed (`18 ms`, `6/6 Area.*`); full suite `4,188` total -> `4,175` passed, `13` pre-existing skipped, `0` failed.
- Fork Staging (`VERIFIED`): `play/fork/{,host,join}/engine.exe` verified (`3` copies match build).
- Live Manaan `manm26aa` OpenGL FBO (`VERIFIED`): `vis1-manaan-boxes-fixed.png` and `vis1-manaan-kiosk-fixed.png` visually inspected; footlocker (`mmo_ops_board`) and info terminal (`mmo_ebon_board`) sit cleanly on floor tiles clear of wall plinths and doorframes, `0` orphan processes.
