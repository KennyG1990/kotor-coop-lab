---
id: STAB-5
title: Make automated checks representative on Windows and Linux
repo: kotor-unscripted
milestone: v0.9.0-stabilization
status: Todo
labels: spec-sheet, repo:kotor-unscripted
source_ref: .github/workflows/ci.yml, tests/test_diagnostics_and_crash_reporter.py
commits: pending
validation: Pending
---

# [STAB-5] Make automated checks representative on Windows and Linux

## Problem

Run 48958105687 passed engine checks but failed five Python tests on Linux. Nine selected files omit important player journeys.

## Scope & Target Functions

P1 · #279 · Codex · .github/workflows/ci.yml, tests/test_diagnostics_and_crash_reporter.py.

## Design & Contracts

Distinguish platform-specific fixtures from common rules. Run common checks on both supported platforms, including undefined names and critical handoffs. Preserve diagnostic privacy assertions.

## Acceptance Criteria

Both platforms exercise relevant paths and publish individual results. A broken launch, bad transfer or synthetic redaction regression fails the corresponding check.

## Negative & Edge-Case Checks

Use disposable fixtures without credentials, live APIs, local game data or network services. Document each justified platform exclusion.

## Validation

Compare the original five failures with fresh GitHub Actions results on the candidate. Include tests/test_spec_sheets.py.

Workflow v4, contract 1. Start from a12e5ea or reconcile the current base. Use isolated fixtures, hidden clients only and no paid calls. Retain sanitized evidence on the owning issue. Revert the isolated change on regression. Independent review and protected verification remain separate from builder checks.
