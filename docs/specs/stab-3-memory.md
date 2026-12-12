---
id: STAB-3
title: Restore companion state precisely across historical cleanup
repo: kotor-unscripted
milestone: v0.9.0-stabilization
status: Todo
labels: spec-sheet, repo:kotor-unscripted
source_ref: timeline.py, controller.py, profile.py
commits: pending
validation: Pending
---

# [STAB-3] Restore companion state precisely across historical cleanup

## Problem

After 201 later changes a controller fixture restored trust 25 instead of 31 at the same save time. Cleanup drops intermediate states.

## Scope & Target Functions

P0 · #279 · Codex · timeline.py, controller.py, profile.py.

## Design & Contracts

Preserve the state visible at each save. Keep branch boundaries and independent player settings. Retain old stores and document which previously discarded data cannot be recovered.

## Acceptance Criteria

An older save restores the same trust, goal, identity, promises and history before and after cleanup, process restart and branching.

## Negative & Edge-Case Checks

Two changes in a minute, same-second saves, crash, old tag and two companions. No future memory or accidental new character.

## Validation

tests/test_timeline.py and tests/test_memory.py with automatic cleanup and a reopened fixture. Check a hidden campaign reload.

Workflow v4, contract 1. Start from a12e5ea or reconcile the current base. Use isolated fixtures, hidden clients only and no paid calls. Retain sanitized evidence on the owning issue. Revert the isolated change on regression. Independent review and protected verification remain separate from builder checks.
