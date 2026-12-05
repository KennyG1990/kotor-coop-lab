---
id: MMO-BUG-2
title: Roll Back Partial take_item Removals in sell_item & bank_deposit
repo: kotor-coop-lab
milestone: v0.8.0
status: Done
labels: bug, mmo-economy, spec-sheet, repo:kotor-coop-lab
source_ref: MMO server/client live bug hunt
commits: kotor-coop@self-directed-build
validation: validation/2026-12-05-kjk-t2-1-probes-contact-shadows-and-mmo-bughunt.json
---

# [MMO-BUG-2] Roll Back Partial take_item Removals in sell_item & bank_deposit

## Problem

When `sell_item` or `bank_deposit` requested `take_item` for `count > 1` items and the engine returned `0 < removed < count`, both functions aborted without returning the `removed` items back to the player's inventory, permanently destroying those items.

## Scope & Target Functions

- `kotor-coop/kotor_player2/mmo_economy.py`: `sell_item`, `bank_deposit`

## Design & Contracts

- Capture `removed = int((tres or {}).get('removed') or 0)`.
- Whenever `removed != int(count)`: if `removed > 0`, immediately grant `removed` copies of `resref` back to `tref` before returning `(False, ...)`.

## Acceptance Criteria

- Partial `take_item` mismatches leave the player's inventory, wallet, and vault unchanged with zero lost items.

## Negative & Edge-Case Checks

- Verified via injected partial-removal `1/2` response in both `sell_item` and `bank_deposit` with assert on restored bag count, unchanged wallet, and empty `bank_items`.

## Validation

- Verified by `tests/test_mmo_bugfixes.py::test_mmo_bug_2_partial_take_item_rolls_back_in_sell_and_bank` and `tests/test_mmo_economy_and_comlink.py`.
