---
id: STAB-6
title: Make consequential server errors visible and recoverable
repo: kotor-unscripted
milestone: v0.9.0-stabilization
status: In Progress
labels: spec-sheet, repo:kotor-unscripted
source_ref: mmo_server/daemon_core.py, sandbox_cluster.py, flashpoint.py
commits: c3905aa
validation: Partial, see #284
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

## Candidate evidence

Manual save and rolling restart now share a checkpoint. An unknown roster blocks authoritative writes. A stale area cannot flush a cached profile over a known active owner. Final readback checks the character vault. Eight baseline rejection cases reported success incorrectly. The expanded set passed 89 checks, including rejection and retry, on disposable storage. The native response confirms a queued request only. Durable completion is tracked in #303. Other dispatch and encounter paths remain open.

Workflow v4, contract 1. Start from a12e5ea or reconcile the current base. Use isolated fixtures, hidden clients only and no paid calls. Retain sanitized evidence on the owning issue. Revert the isolated change on regression. Independent review and protected verification remain separate from builder checks.
