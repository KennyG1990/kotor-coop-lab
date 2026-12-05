---
id: RC10-2
title: Preserve K1-Only Inventory & Equipped Items Across K2 Shards
repo: kotor-coop-player2
milestone: v0.6.0-rc10
status: Done
labels: bug, persistence, cross-epoch, spec-sheet, repo:kotor-coop-player2
source_ref: Cross-epoch K1<->K2 character vault preservation
commits: kotor-coop-player2@34e991f, kotor-coop-player2@925b016, kotor-coop@2bd1d8f
validation: validation/2026-12-04-rc10-stability-and-packaged-updater.json
---

# [RC10-2] Preserve K1-Only Inventory & Equipped Items Across K2 Shards

## Problem

When a KotOR I character crossed to a KotOR II shard whose resource table lacked a K1-exclusive UTI blueprint, engine spawn dropped the item silently and overwrote the character vault without it.

## Scope & Target Functions

- `kotor-coop-player2/src/libs/game/object/creature.cpp`: `_unloadedGuestItems` container & spawn guard
- `kotor-coop-player2/src/libs/game/coopsandbox.cpp`: UTI blueprint presence check + `vault_export` serializer

## Design & Contracts

- Check UTI blueprint existence before attempting creature item instantiation on cross-epoch guest spawn.
- Store unresolvable K1-only inventory/equipped item entries in `_unloadedGuestItems` on the creature.
- Re-emit `_unloadedGuestItems` intact during `vault_export` so returning to K1 restores every item.

## Acceptance Criteria

- Crossing from K1 to K2 with a K1-unique item keeps it intact in vault JSON and restores it on return to K1.
- Locally native K2 items still spawn and equip normally.

## Negative & Edge-Case Checks

- Missing UTI templates log cleanly without null-pointer dereference or empty dummy item slots.
- `_unloadedGuestItems` does not duplicate items on repeated epoch hops.

## Validation

- Verified in `kotor-coop-player2@925b016` and `validation/2026-12-04-rc10-stability-and-packaged-updater.json`.
