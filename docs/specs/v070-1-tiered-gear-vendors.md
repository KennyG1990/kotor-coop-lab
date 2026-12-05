---
id: V070-1
title: Tiered Gear, Crystal & Mod Vendors (Credit Sink)
repo: kotor-coop-lab
milestone: v0.7.0
status: Done
labels: enhancement, mmo-economy, spec-sheet, repo:kotor-coop-lab
source_ref: MMO progression economy Wave 1
commits: kotor-coop@9118442
validation: validation/2026-12-04-v070-economy-and-comlink.json
---

# [V070-1] Tiered Gear, Crystal & Mod Vendors (Credit Sink)

## Problem

Players accumulated MMO credits with no structured K1/K2 vendor progression loop or safe sellback sink.

## Scope & Target Functions

- `kotor-coop/kotor_player2/mmo_economy.py`: 5-tier vendor catalog, `!shop`, `!buy`, `!sell`, equipped-item sell guard, atomic rollback
- `kotor-coop/tools/sandbox_server.py`: command routing + engine `grant` / `take_item` calls

## Design & Contracts

- Define 5 tier brackets covering K1 and K2 weapons, armor, robes, crystals, and implants.
- Verify affordability and item presence before mutating state; execute inverse rollback if engine grant/take fails.

## Acceptance Criteria

- `!shop [tier]`, `!buy <id>`, and `!sell <item>` work cleanly across K1 and K2 hubs with atomic credit/item parity.

## Negative & Edge-Case Checks

- Selling currently equipped items is rejected.
- Insufficient credits or failed engine `take_item` rolls back cleanly with zero duplication.

## Validation

- Verified in `kotor-coop@9118442` and `validation/2026-12-04-v070-economy-and-comlink.json`.
