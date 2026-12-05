---
id: V070-2A
title: Atomic Player-to-Player !trade Protocol
repo: kotor-coop-lab
milestone: v0.7.0
status: Done
labels: enhancement, mmo-economy, spec-sheet, repo:kotor-coop-lab
source_ref: MMO direct player trading Wave 1
commits: kotor-coop@9118442
validation: validation/2026-12-04-v070-economy-and-comlink.json
---

# [V070-2A] Atomic Player-to-Player !trade Protocol

## Problem

Group players had no safe chat/server-mediated way to exchange items or credits without item-dupe risks.

## Scope & Target Functions

- `kotor-coop/kotor_player2/mmo_economy.py`: `TradeSession` state machine (`!trade`, offer/credit stage, `!trade confirm`, `!trade cancel`)

## Design & Contracts

- Any edit to either participant's offer clears both sides' confirmation flags.
- Commit swaps sequentially with inverse rollback compensation if either transfer fails mid-commit.

## Acceptance Criteria

- Two players can offer items/credits, confirm independently, and complete atomic exchange.

## Negative & Edge-Case Checks

- Editing an offer invalidates prior confirmation immediately.
- Disconnect, cancel, or engine item-take failure restores original items/credits to both players.

## Validation

- Verified in `kotor-coop@9118442` (`tests/test_mmo_economy.py` + `validation/2026-12-04-v070-economy-and-comlink.json`).
