---
id: EPOCH-PORTRAIT-1
title: Fallback Mapping for K1-Only Portraits After Combined-Galaxy Epoch Switch to KotOR II
repo: kotor-coop-player2
milestone: v0.9.0-alpha-hardening
status: Done
labels: bug, engine, ui, spec-sheet, repo:kotor-coop-player2
source_ref: engine/src/libs/game/portraits.cpp & object/creature.cpp
commits: Pending commit (verified in local build + full C++ suite + live 901mal sweep + validation/2026-12-08-kjk-t1-2d-and-epoch-portrait-1.json)
validation: Focused GTest 164/164 passed; full GTest 4159/4172 passed (13 pre-existing skipped, 0 failed); live korr_m33aa,901mal sweep 2/2 PASS (orphans=0) with verified non-teal face portrait; pytest 19/19 passed
---

# [EPOCH-PORTRAIT-1] Fallback Mapping for K1-Only Portraits After Combined-Galaxy Epoch Switch to KotOR II

## Problem

`[REPRODUCED]` During the `START-2` 16-world live sweep (`validation/2026-12-08-start2-all-16-worlds-live-sweep.json`), `Hero_901mal` created their character on the Combined-Galaxy K1 gateway (`tar_m02aa`), received a K1 portrait (`po_pfhc4`), and transitioned in-window via `Engine::performEpochSwitch` onto KotOR II `901mal`. Because K2 `chitin.key` does not include all K1 player portrait textures (`Texture not found: po_pfhc4`), the bottom-right HUD portrait box rendered as a solid teal rectangle while the player had no facial portrait texture.

## Scope & Target Functions

- `engine/src/libs/game/portraits.cpp`: `findFallbackPcPortrait` (`lines 38-65`), `Portraits::getTextureByIndex` (`lines 103-121`), and `Portraits::getTextureByAppearance` (`lines 127-147`)
- `engine/src/libs/game/object/creature.cpp`: `resolveCreaturePortrait` (`lines 172-198`) wired into `Creature::loadAppearanceProperties` (`1089`) and `Creature::refreshSpeciesAndDarkSideVisuals` (`2160`)
- `engine/test/game/c12audiocine.cpp`: `EpochPortraitFallback.missing_cross_epoch_portrait_falls_back_to_sex_matched_pc_portrait` (`lines 668-712`)

## Design & Contracts

- When `Portraits::getTextureByIndex` or `Portraits::getTextureByAppearance` resolves a non-`po_no` `portraits.2da` entry whose texture cannot be found in active resources, `findFallbackPcPortrait` selects a loadable `forPC` portrait texture, preferring matching `sex` first and falling through to any loadable `forPC` entry (`abs(seed) % pool.size()` rotation).
- When `Creature` carries a `portraitId > 0` whose index is out of range for the active game's `portraits.2da` (or whose real non-`po_no` lookup returns null), `resolveCreaturePortrait` checks `dynamic_cast<const Portraits *>(&portraits)` and falls back to `getTextureByAppearance(effectiveApp, dsStage)` without invoking `MockPortraits::portraits()` in unit tests.
- Existing `po_*` textures, `po_no`, unmatched appearances, and out-of-range mock lookups preserve their exact previous return values (`nullptr` for missing `po_no`/unmatched/out-of-range).

## Acceptance Criteria

- K1-created guests transitioning into KotOR II zones render a valid human/alien face portrait in the HUD instead of a blank/solid teal box.
- C++ unit test covers missing-texture sex-matched fallback resolution, valid-texture preservation, `po_no`, unmatched appearance, and out-of-range index negative paths.

## Negative & Edge-Case Checks

- Valid K2 and K1 portraits present in `portraits.2da` / `textures` (`po_pmha01`) remain untouched.
- `po_no`, unmatched appearance (`9999`), and out-of-range index (`999`) return `nullptr` without false fallback.

## Validation

- C++ GTest `EpochPortraitFallback.missing_cross_epoch_portrait_falls_back_to_sex_matched_pc_portrait` passed (`tests.exe`, `164/164` focused, `4,159/4,172` full suite with `13` pre-existing skips and `0` failures).
- Rebuilt and staged `engine.exe` across `play/fork/{,host,join}/engine.exe` (`sha256: 6d736e2f5f9f98ec7e780357497248255a81ed17ebac96d80f91a5b3f7915185`).
- Live hidden-engine sweep (`tools/mmo_all_starting_landing_zones_sweep.py --zones korr_m33aa,901mal`): `2/2` PASS, `orphans=0`, visual inspection of `901mal.png` confirmed a real female face portrait rendered cleanly in the bottom-right HUD slot (`mean_rgb=[21.6, 27.0, 20.8]`).
- Targeted Python suite: `19 passed in 8.51s` (`validation/2026-12-08-kjk-t1-2d-and-epoch-portrait-1.json`).
