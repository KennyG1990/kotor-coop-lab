---
id: RC10-5
title: Align Raid Boss Chat HP Announcements With Engine HUD HP
repo: kotor-coop-lab
milestone: v0.6.0-rc10
status: Done
labels: bug, combat, spec-sheet, repo:kotor-coop-lab
source_ref: int16_t roster protocol HP ceiling parity
commits: kotor-coop@2bd1d8f
validation: validation/2026-12-04-rc10-stability-and-packaged-updater.json
---

# [RC10-5] Align Raid Boss Chat HP Announcements With Engine HUD HP

## Problem

Server chat announcements reported uncapped boss HP values above the `int16_t` (`30000`) ceiling actually applied on the engine HUD HP bar, causing confusing discrepancies during raids.

## Scope & Target Functions

- `kotor-coop/tools/sandbox_server.py`: raid boss spawn HP clamp (`<= 30000`) & chat broadcast formatting

## Design & Contracts

- Cap tuned boss HP sent to `tune_npc` at `30000` (`int16_t` protocol-safe ceiling) and compute chat HP announcements from that exact clamped value.

## Acceptance Criteria

- Announced boss HP in MMO chat equals the HUD bar max HP reported by the C++ engine.

## Negative & Edge-Case Checks

- Boss templates configured with `> 30000` nominal HP never wrap negative on `int16_t` roster sync.

## Validation

- Verified in `kotor-coop@2bd1d8f` and `validation/2026-12-04-rc10-stability-and-packaged-updater.json`.
