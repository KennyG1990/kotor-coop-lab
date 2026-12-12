---
id: STAB-6
title: Make consequential server errors visible and recoverable
repo: kotor-unscripted
milestone: v0.9.0-stabilization
status: Todo
labels: spec-sheet, repo:kotor-unscripted
source_ref: mmo_server/daemon_core.py, sandbox_cluster.py, flashpoint.py
commits: pending
validation: Pending
---

# [STAB-6] Make consequential server errors visible and recoverable

## Problem

Broad exception handlers can hide operations that failed after changing state. Optional visual cleanup has different consequences.

## Scope & Target Functions

P1 · #279 · Codex · mmo_server/daemon_core.py, sandbox_cluster.py, flashpoint.py.

## Design & Contracts

Classify by player impact. Return explicit failures for state writes, preserve recovery data, and record bounded operator diagnostics with no private values.

## Acceptance Criteria

A failed save or dispatch produces a visible outcome and one useful operator record. Cosmetic faults remain isolated.

## Negative & Edge-Case Checks

Exercise repeated failures, unavailable logs, retries and stale input. Do not print player records or secrets.

## Validation

Inject faults into representative operations and assert player state, operator output and successful retry.

Workflow v4, contract 1. Start from a12e5ea or reconcile the current base. Use isolated fixtures, hidden clients only and no paid calls. Retain sanitized evidence on the owning issue. Revert the isolated change on regression. Independent review and protected verification remain separate from builder checks.
