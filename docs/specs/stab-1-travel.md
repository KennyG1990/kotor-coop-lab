---
id: STAB-1
title: Require the destination to accept the travelling character
repo: kotor-unscripted
milestone: v0.9.0-stabilization
status: In Progress
labels: spec-sheet, repo:kotor-unscripted
source_ref: sandbox_cluster.py, mmo_server/daemon_players.py, mmo_transit.py
commits: db96c28
validation: Partial, see #280
---

# [STAB-1] Require the destination to accept the travelling character

## Problem

At a12e5ea the Ebon Hawk boarding and exit menus reach _complete_player_transfer. A refused import still redirects in a coordinator fixture. Live loss has not been established.

## Scope & Target Functions

P0 · #279 · Codex · sandbox_cluster.py, mmo_server/daemon_players.py, mmo_transit.py.

## Design & Contracts

Require a fresh named export and explicit acceptance of that snapshot before redirect in authoritative mode. Preserve standalone and non-authoritative travel. Cancel failed reservations, explain refusal privately and allow retry. Do not restore chat commands.

## Acceptance Criteria

A traveller can board, chart, disembark and return with the same level, inventory and credits. No redirect or source eviction on failed handoff.

## Negative & Edge-Case Checks

Exercise missing, stale and refused records, exceptions, delayed boot, ship phase, shared port, failed redirect and successful retry. Check per traveller, including party members.

## Validation

tests/test_combined_k1_k2_galaxy.py, tests/test_vault_import_refusal.py and dedicated transfer fixtures. Inspect a hidden Ebon Hawk round trip, reconnect and compare persisted character fields.

## Candidate evidence

The active Ebon Hawk menu path redirected after a refused import in the baseline fixture. No loss of a real player save was established. The new handoff requires a fresh named character and destination confirmation. The hidden test passed nine checks across two round trips and a client reconnect. The initial inventory comparison remains recorded in #292. Multi-client interruption and independent acceptance remain open.

Workflow v4, contract 1. Start from a12e5ea or reconcile the current base. Use isolated fixtures, hidden clients only and no paid calls. Retain sanitized evidence on the owning issue. Revert the isolated change on regression. Independent review and protected verification remain separate from builder checks.
