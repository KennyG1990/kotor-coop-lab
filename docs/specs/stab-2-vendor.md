---
id: STAB-2
title: Keep buyer, listing and seller consistent on settlement failure
repo: kotor-unscripted
milestone: v0.9.0-stabilization
status: Todo
labels: spec-sheet, repo:kotor-unscripted
source_ref: mmo_vendors.py, cluster_store.py
commits: pending
validation: Pending
---

# [STAB-2] Keep buyer, listing and seller consistent on settlement failure

## Problem

A simulated failed save after a 400 credit purchase left the item listed, buyer charged and seller unpaid. See MARKET-1 and MARKET-2.

## Scope & Target Functions

P0 · #279 · Codex · mmo_vendors.py, cluster_store.py.

## Design & Contracts

Track a unique purchase and its outcome durably. Reconcile engine effects and the ledger on retry or restart. Never report a refund until confirmed.

## Acceptance Criteria

Exactly one item changes hands, the buyer pays once and the seller receives the net amount once, or everyone returns to their original state.

## Negative & Edge-Case Checks

Inject faults before and after debit, delivery and ledger save. Retry after reopening, race two buyers and include a crafted item.

## Validation

tests/test_mmo_vendors.py plus a two-client hidden purchase with disposable wallets and reopened storage.

Workflow v4, contract 1. Start from a12e5ea or reconcile the current base. Use isolated fixtures, hidden clients only and no paid calls. Retain sanitized evidence on the owning issue. Revert the isolated change on regression. Independent review and protected verification remain separate from builder checks.
