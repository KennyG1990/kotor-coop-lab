---
id: V070-5
title: Automated Adversarial Sweep Across All 39 Live K1+K2 Zones
repo: kotor-coop-lab
milestone: v0.7.0
status: Done
labels: qa, stability, spec-sheet, repo:kotor-coop-lab
source_ref: Automated pre-release geometry, blueprint & script audit
commits: kotor-coop@d35787e
validation: validation/2026-12-04-wave2-all-39-zones-sweep.json
---

# [V070-5] Automated Adversarial Sweep Across All 39 Live K1+K2 Zones

## Problem

Large multi-zone MMO worlds easily hide broken UTI/UTC blueprints, missing hub terminals, bad warp coordinates, or broken evac loops until a player walks into them.

## Scope & Target Functions

- `kotor-coop/tools/sandbox_server.py` & `kotor_player2/mmo_world.py`: fixed 16 missing blueprints + `402dxn` hub terminals
- Automated headless sweep covering all 30 K1 + 9 K2 zones

## Design & Contracts

- Spawn headless client across every K1 and K2 zone, validate walkmesh containment, local transit loops, enemy camp pulls, death/evac recovery, and Kolto terminals.

## Acceptance Criteria

- 39/39 zones load and pass automated transit, combat camp, Kolto, and evac checks with zero missing blueprints.

## Negative & Edge-Case Checks

- Static asset checker catches any non-existent UTI/UTC/UTP resref referenced by zone catalogs before runtime.

## Validation

- Verified `39/39 PASS` (`0` static issues) in `validation/2026-12-04-wave2-all-39-zones-sweep.json` (`qa-v070-wave2-501ond.png`).
