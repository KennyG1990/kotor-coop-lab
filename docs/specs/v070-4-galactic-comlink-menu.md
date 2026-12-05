---
id: V070-4
title: Unified Diegetic Galactic Comlink ModMenuScreen UI
repo: kotor-coop-lab
milestone: v0.7.0
status: Done
labels: ux, spec-sheet, repo:kotor-coop-lab
source_ref: Diegetic in-game MMO menu replacing 23 chat commands
commits: kotor-coop@9118442
validation: validation/2026-12-04-v070-economy-and-comlink.json
---

# [V070-4] Unified Diegetic Galactic Comlink ModMenuScreen UI

## Problem

Expecting players to memorize two dozen `!command` chat invocations created high friction in-game.

## Scope & Target Functions

- `kotor-coop/kotor_player2/mmo_comlink.py`: paginated `ModMenuScreen` payload generator (`ops_board`, `!menu`, `!comlink`)
- Enforces `ModMenuModel::parse` bounds (`<=5` rows, `<=40` title, `<=64` row, `44`-char `LB_DESC` wrap)

## Design & Contracts

- Organize MMO systems into paginated `ModMenuScreen` submenus: Shop, Bank, Respec/Class, Travel/Boss/`!taunt`, Party/Jobs/Factions.
- Wrap every description line cleanly to `44` chars so text never clips `optionsmain.gui` `LB_DESC`.

## Acceptance Criteria

- Activating `ops_board` or `!comlink` opens the diegetic menu covering Shop, Bank, Respec, Travel, Taunt, and Social actions with readable wrapped descriptions.

## Negative & Edge-Case Checks

- Spec validator rejects any generated menu page exceeding `5` rows or `ModMenuModel::parse` string limits.

## Validation

- Verified with unit tests + live hidden-engine render (`qa-v070-comlink.png`) in `validation/2026-12-04-v070-economy-and-comlink.json`.
