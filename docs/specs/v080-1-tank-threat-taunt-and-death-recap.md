---
id: V080-1
title: Tank Threat/Aggro Table, !taunt, Boss Target HUD & Death Recap
repo: Both
milestone: v0.8.0
status: Done
labels: enhancement, combat, spec-sheet, repo:Both
source_ref: Group raid combat roles & telemetry
commits: kotor-coop-player2@7f15715, kotor-coop@152d07b
validation: validation/2026-12-04-v070-wave3-social-combat-and-package.json
---

# [V080-1] Tank Threat/Aggro Table, !taunt, Boss Target HUD & Death Recap

## Problem

Tanks had no explicit threat pull command during boss fights, group members could not see who the boss currently targeted, and deaths lacked breakdown feedback.

## Scope & Target Functions

- `kotor-coop-player2/src/libs/game/coopsandbox.cpp`: `coopsandbox taunt`
- `kotor-coop/tools/sandbox_server.py`: `!taunt`, Boss -> Target indicator in `mmo_hud_to`, PvE `[DEATH RECAP]` + `!recap`

## Design & Contracts

- `!taunt` calls engine `coopsandbox taunt` to bias boss/add target selection toward the tank.
- Server HUD emitter shows current Boss -> Target name and stores recent damage events per player for `!recap`.

## Acceptance Criteria

- Tanks can force target focus via `!taunt`, all shard clients see current boss target in HUD, and fallen players inspect lethal damage via `!recap`.

## Negative & Edge-Case Checks

- `!taunt` outside active boss range or on non-combatants returns clean feedback without crash.

## Validation

- Verified in `kotor-coop@152d07b` and `validation/2026-12-04-v070-wave3-social-combat-and-package.json`.
