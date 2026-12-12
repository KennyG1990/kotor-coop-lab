---
id: STAB-12
title: Resume feature delivery against a tested integration candidate
repo: kotor-unscripted
milestone: v0.9.0-stabilization
status: Todo
labels: spec-sheet, repo:kotor-unscripted
source_ref: docs/specs/cond-1*, docs/specs/house-2*, #190, #278, #151
commits: pending
validation: Pending
---

# [STAB-12] Resume feature delivery against a tested integration candidate

## Problem

Features that depend on character continuity and ownership inherit unresolved failures.

## Scope & Target Functions

P3 · #279 · Codex · docs/specs/cond-1*, docs/specs/house-2*, #190, #278, #151.

## Design & Contracts

Resume the existing COND-1 slice with its owner after stabilization. Preserve separate approvals for housing and existing feature scopes. This is a readiness check, not a release authorization.

## Acceptance Criteria

Report accepted milestones separately from failed, stale and missing candidate checks. Link the safe next feature to its original issue.

## Negative & Edge-Case Checks

A failed persistence scenario blocks dependent integration. No assumed housing choices, reopened retired commands or public release.

## Validation

Review #279 evidence, existing release checks, independent verdicts and candidate hashes. Recheck any affected paths after integration.

Workflow v4, contract 1. Start from a12e5ea or reconcile the current base. Use isolated fixtures, hidden clients only and no paid calls. Retain sanitized evidence on the owning issue. Revert the isolated change on regression. Independent review and protected verification remain separate from builder checks.
