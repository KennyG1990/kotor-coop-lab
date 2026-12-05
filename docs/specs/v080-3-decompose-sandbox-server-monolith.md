---
id: V080-3
title: Decompose tools/sandbox_server.py Monolith Into Focused Modules
repo: kotor-coop-lab
milestone: v0.8.0
status: In Progress
labels: tech-debt, refactor, spec-sheet, repo:kotor-coop-lab
source_ref: Server maintainability audit
commits: kotor-coop@9118442, kotor-coop@152d07b
validation: validation/2026-12-04-v070-wave3-social-combat-and-package.json
---

# [V080-3] Decompose tools/sandbox_server.py Monolith Into Focused Modules

## Problem

`tools/sandbox_server.py` grew past 6,800 lines mixing network loop, raid boss state machines, transit, economy, UI menus, and social chat.

## Scope & Target Functions

- Already extracted: `kotor_player2/mmo_economy.py`, `kotor_player2/mmo_comlink.py`, `kotor_player2/mmo_social.py`
- Remaining in `tools/sandbox_server.py`: raid encounters, world/zone spawn director, ferry/transit, RCON/diagnostics handlers

## Design & Contracts

- Extract coherent vertical modules (`mmo_raids.py`, `mmo_transit.py`, `mmo_director.py`) while preserving all existing public symbols/CLI flags imported by tests.

## Acceptance Criteria

- `tools/sandbox_server.py` shrinks below 2,500 lines acting as orchestrator/wiring with full `pytest tests/` parity.

## Negative & Edge-Case Checks

- Backwards-compatibility re-exports prevent test or launcher import regressions during extraction.

## Validation

- Partial verified (`mmo_economy`, `mmo_comlink`, `mmo_social` green in full `pytest` suite); remaining extractions tracked here.
