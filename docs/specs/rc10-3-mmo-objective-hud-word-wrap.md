---
id: RC10-3
title: Word-Wrap MMO Objective Tracker HUD Box Dynamically
repo: kotor-coop-player2
milestone: v0.6.0-rc10
status: Done
labels: ux, hud, spec-sheet, repo:kotor-coop-player2
source_ref: MMO Objective Tracker HUD clipping fix
commits: kotor-coop-player2@34e991f, kotor-coop@2bd1d8f
validation: validation/2026-12-04-rc10-stability-and-packaged-updater.json
---

# [RC10-3] Word-Wrap MMO Objective Tracker HUD Box Dynamically

## Problem

Long MMO raid and dynamic quest objective strings overflowed the right border of the fixed-height Objective Tracker HUD box.

## Scope & Target Functions

- `kotor-coop-player2/src/libs/game/gui/hud.cpp`: MMO objective tracker text layout & background extent

## Design & Contracts

- Measure text line width against the tracker box inner width and wrap at word boundaries into dynamic lines.
- Expand the backing HUD box height proportionally to line count while maintaining screen-edge margins.

## Acceptance Criteria

- Multi-clause raid/quest objectives wrap cleanly inside the HUD box with zero right-edge text clipping.

## Negative & Edge-Case Checks

- Single unbroken tokens longer than box width fall back to character clipping without crashing or infinite loops.
- Empty objective text hides the tracker cleanly.

## Validation

- Verified in `kotor-coop-player2@34e991f` and `validation/2026-12-04-rc10-stability-and-packaged-updater.json`.
