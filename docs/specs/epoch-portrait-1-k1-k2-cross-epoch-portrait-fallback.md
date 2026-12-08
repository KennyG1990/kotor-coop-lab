---
id: EPOCH-PORTRAIT-1
title: Fallback Mapping for K1-Only Portraits After Combined-Galaxy Epoch Switch to KotOR II
repo: kotor-coop-player2
milestone: v0.9.0-alpha-hardening
status: Todo
labels: bug, engine, ui, spec-sheet, repo:kotor-coop-player2
source_ref: kotor-coop/engine/src/libs/game/object/creature.cpp & gui/hud.cpp
commits: Pending implementation
validation: Pending C++ portrait fallback unit test & K1->K2 live epoch-switch screenshot
---

# [EPOCH-PORTRAIT-1] Fallback Mapping for K1-Only Portraits After Combined-Galaxy Epoch Switch to KotOR II

## Problem

`[REPRODUCED]` During the `START-2` 16-world live sweep (`validation/2026-12-08-start2-all-16-worlds-live-sweep.json`), `Hero_901mal` created their character on the Combined-Galaxy K1 gateway (`tar_m02aa`), received a K1 portrait (`po_pfhc4`), and transitioned in-window via `Engine::performEpochSwitch` onto KotOR II `901mal`. Because K2 `chitin.key` does not include all K1 player portrait textures (`cli_901mal/engine.log:112 WARN [main][render] [texture] Texture not found: po_pfhc4`), the bottom-right HUD portrait box rendered as a solid teal rectangle while the player silhouette rendered without a facial portrait texture.

## Scope & Target Functions

- `kotor-coop/engine/src/libs/game/object/creature.cpp`: portrait resolution helper when `isTSL()` (`_game.isTSL()`) loads a guest/character created under KotOR I
- `kotor-coop/engine/src/libs/game/gui/hud.cpp`: HUD portrait rendering fallback when the resolved portrait texture is missing from the active game resource set
- `kotor-coop/engine/tests/`: C++ unit test verifying K1-only portrait resrefs resolve to a valid K2 fallback while valid portraits remain untouched

## Design & Contracts

- Before binding or returning a portrait resref in `Creature::portrait()` / HUD portrait lookup, verify whether `textures().get(resRef, TextureUsage::GUI)` exists in the active installation (`isTSL()` / K2 vs K1).
- If the active game is `TSL` and a K1-only portrait resref (e.g., `po_pfhc4`, `po_pmha*`, `po_pfhc*`, or any missing `po_*`) cannot be found, deterministically map it to an equivalent existing K2 `portraits.2da` resref matched by sex/alignment so `performEpochSwitch` never renders a solid teal fallback quad.
- Preserve exact existing portrait resrefs whenever the texture is present in the active resource provider.

## Acceptance Criteria

- K1-created guests transitioning into KotOR II zones render a valid human/alien face portrait in the HUD instead of a blank/solid teal box and emit zero `Texture not found: po_*` fallback failures for mapped K1 portraits.
- C++ unit test covers both missing-texture fallback resolution and valid-texture preservation.

## Negative & Edge-Case Checks

- Valid K2 and K1 portraits present in `portraits.2da` / `textures` remain completely untouched (zero unintended remapping).
- Empty/unset portrait handles fail safely without null dereference.

## Validation

- Planned: C++ `tests.exe` portrait fallback unit test (`Creature::portrait` / HUD lookup) + live K1 -> K2 epoch-switch screenshot confirming zero solid-teal portrait fallbacks.
