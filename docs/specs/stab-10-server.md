---
id: STAB-10
title: Isolate server responsibilities behind small interfaces
repo: kotor-unscripted
milestone: v0.9.0-stabilization
status: In Progress
labels: spec-sheet, repo:kotor-unscripted
source_ref: mmo_server/daemon.py, sandbox_cluster.py
commits: db96c28, c3905aa
validation: Partial, see #289
---

# [STAB-10] Isolate server responsibilities behind small interfaces

## Problem

The daemon exposes 241 methods across 27 classes. Shared state makes changes hard to isolate.

## Scope & Target Functions

P2 · #279 · Codex · mmo_server/daemon.py, sandbox_cluster.py.

## Design & Contracts

Start at the transfer boundary. Give each extracted responsibility an explicit input, result and owner. Keep the public daemon and coordinator interfaces stable.

## Acceptance Criteria

A transfer can be tested without constructing a full galaxy. All remaining server and travel callers work.

## Negative & Edge-Case Checks

Delayed callbacks, shutdown, failed remote calls and interleaved requests must preserve unrelated sessions.

## Validation

Run transfer, cluster store, sandbox server and multizone suites before and after each extraction.

## Candidate evidence

Character handoff and operator checkpoints now live in mmo_server/handoff.py and mmo_server/checkpoint.py. The coordinator retains orchestration. See #280 for travel and #284 for checkpoint rejection and recovery. The next boundary is interleaved transfer and shutdown handling. The complete daemon has not been separated.

Workflow v4, contract 1. Start from a12e5ea or reconcile the current base. Use isolated fixtures, hidden clients only and no paid calls. Retain sanitized evidence on the owning issue. Revert the isolated change on regression. Independent review and protected verification remain separate from builder checks.
