---
id: RC10-4
title: Deduct 200 Credits on Kolto Supply Crate Purchases
repo: kotor-coop-lab
milestone: v0.6.0-rc10
status: Done
labels: bug, mmo-economy, spec-sheet, repo:kotor-coop-lab
source_ref: MMO Kolto supply crate exploit fix
commits: kotor-coop@2bd1d8f
validation: validation/2026-12-04-rc10-stability-and-packaged-updater.json
---

# [RC10-4] Deduct 200 Credits on Kolto Supply Crate Purchases

## Problem

`_buy_kolto_crystal` announced a 200-credit cost for Kolto Supply Crates/Crystals without actually deducting credits from the player.

## Scope & Target Functions

- `kotor-coop/tools/sandbox_server.py`: `_buy_kolto_crystal` credit deduction + fail-closed error handling

## Design & Contracts

- Issue engine `grant <player> -200` before granting the Kolto supply item.
- Fail closed when player credits are `< 200` or engine deduction fails, aborting item grant.

## Acceptance Criteria

- Purchasing a Kolto Supply Crate deducts exactly `200` credits and grants the item only when deduction succeeds.

## Negative & Edge-Case Checks

- Players with `< 200` credits receive an insufficient-credits message and zero item grant.
- Engine rejection during deduction aborts item delivery with zero free-item leak.

## Validation

- Verified in `kotor-coop@2bd1d8f`, `pytest tests/`, and `validation/2026-12-04-rc10-stability-and-packaged-updater.json`.
