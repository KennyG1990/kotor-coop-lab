---
id: V080-3
title: Decompose tools/sandbox_server.py Monolith Into Focused Modules
repo: kotor-coop-lab
milestone: v0.8.0
status: Done
labels: tech-debt, refactor, spec-sheet, repo:kotor-coop-lab
source_ref: Server maintainability audit
commits: kotor-coop@9118442, kotor-coop@152d07b, kotor-coop@0372fb1
validation: validation/2026-12-06-v080-refactor-directory-and-release.json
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

- `kotor_player2/mmo_director.py` (2,404L), `kotor_player2/mmo_progression.py` (1,263L), `kotor_player2/mmo_transit.py` (766L), and `kotor_player2/mmo_chat_commands.py` (1,789L) extracted in cycle-free DAG mixin inheritance with `kotor_player2/sandbox_server.py` shrunk from 7,498 to 1,403 lines (`133/133` daemon method parity, backwards-compatible re-exports preserved).
- Verified `2073 passed` in full `pytest tests/` suite and `77 passed` in focused server/MMO suite.
