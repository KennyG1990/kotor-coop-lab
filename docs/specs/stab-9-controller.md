---
id: STAB-9
title: Separate companion memory, personality and conversation code
repo: kotor-unscripted
milestone: v0.9.0-stabilization
status: Todo
labels: spec-sheet, repo:kotor-unscripted
source_ref: controller.py, timeline.py, persona.py, talk.py
commits: pending
validation: Pending
---

# [STAB-9] Separate companion memory, personality and conversation code

## Problem

The 5998-line controller mixes orchestration, decisions, character history and conversations.

## Scope & Target Functions

P2 · #279 · Codex · controller.py, timeline.py, persona.py, talk.py.

## Design & Contracts

Move cohesive functions into focused modules. Keep one owner for runtime state, explicit dependencies and the existing Controller API. No changes to prompt wording or timing.

## Acceptance Criteria

Save, reload, personality and dialogue tests retain behaviour. The controller owns scheduling. Each extracted area can be tested in isolation.

## Negative & Edge-Case Checks

Check two companions, late responses after reload, a failed recall and no live AI. Avoid circular imports and hidden duplicate state.

## Validation

Compare controller method signatures and run tests/test_timeline.py, tests/test_memory.py, tests/test_character_sheet.py and offline conversation and intent tests.

Workflow v4, contract 1. Start from a12e5ea or reconcile the current base. Use isolated fixtures, hidden clients only and no paid calls. Retain sanitized evidence on the owning issue. Revert the isolated change on regression. Independent review and protected verification remain separate from builder checks.
