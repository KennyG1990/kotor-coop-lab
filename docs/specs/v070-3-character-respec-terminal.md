---
id: V070-3
title: Credit-Funded Character !respec Terminal (Engine + Server)
repo: Both
milestone: v0.7.0
status: Done
labels: enhancement, rpg-systems, spec-sheet, repo:Both
source_ref: MMO character build recovery Wave 1
commits: kotor-coop-player2@7f15715, kotor-coop@9118442
validation: validation/2026-12-04-v070-economy-and-comlink.json
---

# [V070-3] Credit-Funded Character !respec Terminal (Engine + Server)

## Problem

Players who misallocated feats, Force powers, or skills while leveling had no way to rebuild without restarting.

## Scope & Target Functions

- `kotor-coop-player2/src/libs/game/coopsandbox.cpp`: `coopsandbox respec` C++ handler
- `kotor-coop/kotor_player2/mmo_economy.py` & `tools/sandbox_server.py`: `!respec` quote + `!respec confirm` credit sink

## Design & Contracts

- Require explicit two-step `!respec` -> `!respec confirm` with scaled credit fee.
- C++ `coopsandbox respec` resets level-earned feats/powers/skills back to base level 1 while keeping XP total and equipped/inventory gear intact for re-leveling.

## Acceptance Criteria

- Confirming `!respec` deducts credits, invokes `coopsandbox respec`, preserves XP & inventory, and allows immediate re-leveling.

## Negative & Edge-Case Checks

- Unconfirmed `!respec` mutates nothing.
- Insufficient credits rejects before calling `coopsandbox respec`.

## Validation

- Verified in `kotor-coop-player2@7f15715`, `kotor-coop@9118442`, and `validation/2026-12-04-v070-economy-and-comlink.json`.
