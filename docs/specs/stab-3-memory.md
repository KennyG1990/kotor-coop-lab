---
id: STAB-3
title: Restore companion state precisely across historical cleanup
repo: kotor-unscripted
milestone: v0.9.0-stabilization
status: In Progress
labels: spec-sheet, repo:kotor-unscripted
source_ref: timeline.py, controller.py, profile.py
commits: 062aecd
validation: Partial, see #283 and #296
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

Run tests/test_timeline.py, tests/test_timeline_retention.py and tests/test_memory.py. Check the 200-change threshold, a reopened fixture and a hidden campaign reload.

## Candidate evidence

Commit 062aecd retains each distinct changed second as a compressed state. Clock-only changes still deduplicate. Older stores open without migration. Already discarded states cannot be reconstructed. Storage now grows with distinct changed seconds.

Three new checks failed on db96c28 and passed after the change. Controller trust restored to 31. The isolated campaign at 20261212T143647Z passed 18 of 18 checks including a crash and reload. See #296 for the old sampling expectation and #298 for two saves with the same branch and second. Independent acceptance is pending.

Workflow v4, contract 1. Start from a12e5ea or reconcile the current base. Use isolated fixtures, hidden clients only and no paid calls. Retain sanitized evidence on the owning issue. Revert the isolated change on regression. Independent review and protected verification remain separate from builder checks.
