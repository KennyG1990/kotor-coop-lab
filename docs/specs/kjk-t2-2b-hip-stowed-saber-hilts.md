---
id: KJK-T2-2B
title: Procedural Hip-Stowed Lightsaber Hilts (Robe Skirt Safe)
repo: kotor-unscripted
milestone: kjk-tier2
status: Done
labels: enhancement, animation, models, spec-sheet, repo:kotor-unscripted
source_ref: kotor-coop/engine/{include/reone/scene/{hiltstow.h,node/model.h},include/reone/game/object/creature.h,src/libs/scene/{hiltstow.cpp,node/model.cpp,CMakeLists.txt},src/libs/game/{coopgame.cpp,object/creature.cpp},test/{CMakeLists.txt,scene/hiltstow.cpp}}
commits: Pending commit
validation: validation/2026-12-08-wave2-saber-hilts-scorches-clash.json (3/3 HiltStowTest + 60/61 focused + 4,174/4,187 full GTests pass + 13 pre-existing skip; K2 601dan FBO verified clothes/a_robe_15/drawn PNGs, 0 orphans)
---

# [KJK-T2-2B] Procedural Hip-Stowed Lightsaber Hilts (Robe Skirt Safe)

## Problem

Sheathed lightsabers in KotOR vanish completely into thin air or clip awkwardly through bulky KotOR II Jedi robe skirts when attached naively at fixed pelvis offsets.

## Scope & Target Functions

- `kotor-coop-player2/src/libs/game/object/creature.cpp` & `src/libs/scene/node/model.cpp`: hilt stow attachment transform computation & equipped sheath toggle

## Design & Contracts

- When combat stance is deactivated and weapon type is lightsaber/double-bladed saber, render only the unignited hilt attached to hip space.
- Measure hip lateral mesh bounds at runtime while explicitly excluding K2 robe skirt bones (`pmbnm`, `pfbnm`, etc.) so hilts sit flush along the hip line outside armor without disappearing into skirt cloth.

## Acceptance Criteria

- Out-of-combat characters visibly wear their equipped lightsaber hilt(s) at the hip across both standard armor and K2 flowing Jedi robes without gross clipping.

## Negative & Edge-Case Checks

- Entering combat or unequipping the saber immediately detaches the stowed hip hilt (zero double-saber phantom render).

## Validation

- Evidence JSON: `validation/2026-12-08-wave2-saber-hilts-scorches-clash.json`
- C++ GTests (`VERIFIED`): `HiltStowTest` (`3/3` passed); focused (`*HiltStow*:*SaberMarks*:*SaberClash*:*LightsaberAnimation*:*Determinism*:*P2Combat*:*ObjectLights*:*Model*`) `60` passed, `1` skipped (`per_tick_hashes_can_be_dumped`), `0` failed; full suite `4,187` ran -> `4,174` passed, `13` pre-existing skipped, `0` failed (`54,442 ms`).
- Fork Staging (`VERIFIED`): `play/fork/{,host,join}/engine.exe` (`sha256: 4e395a93f3d944bd6aac27adbe2e9c5877fd4edbbdb9ee4ebf9b95d14bf0bd9b`), `3` verified copies.
- Live K2 `601dan` `1280x720` OpenGL FBO Inspection (`VERIFIED`, `0` orphans):
  - `g_a_clothes01`: `stowed_right=true`, `hip_offset_x=0.19498`, visually confirmed chrome hilt hanging naturally downward on right belt hip.
  - `a_robe_15` (K2 Jedi Master robe): `stowed_right=true`, `hip_offset_x=0.18890`, visually confirmed clear of robe skirt & sleeve without clipping.
  - Negative check (ignited/drawn): `saber_powered=true`, `stowed_right=false`, zero duplicate hip hilt.
