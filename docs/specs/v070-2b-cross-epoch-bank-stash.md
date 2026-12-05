---
id: V070-2B
title: Persistent Cross-Epoch !bank Vault Stash
repo: kotor-coop-lab
milestone: v0.7.0
status: Done
labels: enhancement, mmo-economy, persistence, spec-sheet, repo:kotor-coop-lab
source_ref: MMO personal storage Wave 1
commits: kotor-coop@9118442
validation: validation/2026-12-04-v070-economy-and-comlink.json
---

# [V070-2B] Persistent Cross-Epoch !bank Vault Stash

## Problem

Players crossing between K1 and K2 shards needed persistent personal storage for alternate builds and spare gear.

## Scope & Target Functions

- `kotor-coop/kotor_player2/mmo_economy.py`: `deposit`, `withdraw`, capacity bounds & `players.json` bank persistence

## Design & Contracts

- Store banked item resrefs/stacks and credits under each character record in `players.json`.
- Use engine `take_item` before crediting bank storage and atomic rollback on withdraw failure.

## Acceptance Criteria

- `!bank`, `!bank deposit`, and `!bank withdraw` persist across disconnects, restarts, and K1<->K2 ferry transitions.

## Negative & Edge-Case Checks

- Exceeding bank capacity or withdrawing missing slots rejects cleanly.
- Failed item grant restores bank entry without loss.

## Validation

- Verified in `kotor-coop@9118442` and `validation/2026-12-04-v070-economy-and-comlink.json`.
