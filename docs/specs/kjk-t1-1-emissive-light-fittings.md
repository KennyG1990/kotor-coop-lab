---
id: KJK-T1-1
title: Curated K1 & TSL Emissive Light-Fitting Tables
repo: kotor-coop-player2
milestone: kjk-tier1
status: Done
labels: enhancement, graphics, spec-sheet, repo:kotor-coop-player2
source_ref: kjk-engine/kjk data/lights/{fittings.toml,k1.toml,tsl.toml} (MIT)
commits: kotor-coop-player2@48f148c, kotor-coop-player2@fe2461a, kotor-coop@7709d2d
validation: validation/2026-12-04-kjk-t1-1-emissive-fittings-and-pytest-green.json
---

# [KJK-T1-1] Curated K1 & TSL Emissive Light-Fitting Tables

## Problem

Vanilla KotOR room lightmaps leave glowing consoles (`plc_comppnl`), firepits (`plc_firepit2`), force cages (`plc_frcdist01`), and neon wall strips flatly unlit dynamically, while naive self-illumination heuristics falsely light beer glasses (`plc_beer`), crates, and wall trim (`lda_trim03`).

## Scope & Target Functions

- `kotor-coop-player2/data/lights/{k1.toml,tsl.toml,LICENSE-kjk.txt}`
- `kotor-coop-player2/include/reone/scene/lightfittings.h` & `src/libs/scene/lightfittings.cpp`: `LightFittingsTable`
- `kotor-coop-player2/src/libs/scene/node/model.cpp`: `ModelSceneNode::spawnEmissiveFittingLights`
- `kotor-coop-player2/src/libs/scene/graph.cpp`: `SceneGraph::computeClosestLights` tiebreaker & `emissiveFittingsEnabled`
- `kotor-coop-player2/src/libs/graphics/options.cpp`: `emissiveFittings` / `CB_EMISSIVE`
- `kotor-coop-player2/test/scene/lightfittings.cpp`

## Design & Contracts

- Parse MIT-attributed `k1.toml` (`185` entries) and `tsl.toml` (`197` entries) embedded via `lightfittings_data.h`.
- Respect `lamp = false` exclusions strictly; spawn synthetic `LightSceneNode`s capped at `<= 6` per Room and `<= 2` per Placeable, deduplicated within `1.0f` m of native MDL lights.
- Assign synthetic lights priority `100` and sort native MDL lights ahead of synthetic lights in `SceneGraph::computeClosestLights()` so native lighting is never evicted.

## Acceptance Criteria

- Glowing K1/K2 consoles, firepits, and strips add localized fill lighting (`emissivefittings=true` in Enhanced, `false` in Retail) without dimming native room lights.

## Negative & Edge-Case Checks

- `lamp = false` textures (`plc_beer`, `lda_trim03`) spawn zero lights.
- Malformed TOML rows are rejected gracefully without crash.
- Native MDL lights are never evicted by synthetic lights (`tar_m03aa` A/B check verified brightening `[17.17,19.79,24.88]` -> `[23.11,25.22,29.80]`).

## Validation

- Verified via C++ `test/scene/lightfittings.cpp`, full `tests.exe`, and live hidden-engine A/B PNG inspection (`qa-kjk-t1-1-emissive-off.png` vs `qa-kjk-t1-1-emissive-on.png`) in `validation/2026-12-04-kjk-t1-1-emissive-fittings-and-pytest-green.json`.
