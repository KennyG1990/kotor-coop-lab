---
id: RC10-1
title: Fix tune_npc +<heal> Overwriting Raid Boss Max HP
repo: kotor-coop-player2
milestone: v0.6.0-rc10
status: Done
labels: bug, combat, spec-sheet, repo:kotor-coop-player2
source_ref: Internal RC10 raid soak failure diagnosis
commits: kotor-coop-player2@34e991f, kotor-coop@2bd1d8f
validation: validation/2026-12-04-rc10-stability-and-packaged-updater.json
---

# [RC10-1] Fix tune_npc +<heal> Overwriting Raid Boss Max HP

## Problem

When a raid group failed a soak ring mechanic and the dedicated server issued `tune_npc +<heal>` to restore boss HP, the C++ console handler wrote `<heal>` into max HP as well as current HP, collapsing a 30,000 HP raid boss down to ~1,800 max HP.

## Scope & Target Functions

- `kotor-coop-player2/src/libs/game/game.cpp`: `Game::handleConsoleCommand` (`tune_npc` `+heal` branch)
- `kotor-coop-player2/src/libs/game/object/creature.cpp`: `Creature::setCurrentHitPoints` / `maxHitPoints()` clamping

## Design & Contracts

- Parse leading `+` on the `tune_npc` HP argument as a relative heal delta applied only to `_currentHitPoints`.
- Clamp the resulting `_currentHitPoints` to `[0, maxHitPoints()]` without mutating `_maxHitPoints` or base constitution modifiers.
- Keep explicit positive integer (without `+`) setting both max and current HP as used during initial boss scaling.

## Acceptance Criteria

- Issuing `tune_npc +1800` on a `30000` max-HP boss at `20000` HP raises current HP to `21800` and keeps max HP at `30000`.
- Issuing `tune_npc +50000` clamps current HP at `30000` without overflowing.

## Negative & Edge-Case Checks

- `tune_npc +0` leaves both current and max HP unchanged.
- Non-numeric `tune_npc +abc` fails cleanly without NaN/zeroing max HP.

## Validation

- Verified in `kotor-coop-player2@34e991f` and `validation/2026-12-04-rc10-stability-and-packaged-updater.json` (live raid soak ring check + C++ test suite).
