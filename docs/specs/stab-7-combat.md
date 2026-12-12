---
id: STAB-7
title: Verify diminishing returns by measuring movement and real effects
repo: kotor-unscripted
milestone: v0.9.0-stabilization
status: Todo
labels: spec-sheet, repo:kotor-unscripted
source_ref: engine/src/libs/game/object/creature.cpp, engine/src/libs/game/object.cpp, tools/cond1_cc_diminishing_hidden_check.py
commits: pending
validation: Pending
---

# [STAB-7] Verify diminishing returns by measuring movement and real effects

## Problem

The local #190 slice 2 draft uses the last hostile actor, groups linked effects together and checks root immunity by level. At base speed Slowed 3 still stops movement.

## Scope & Target Functions

P1 · #279 · Codex · engine/src/libs/game/object/creature.cpp, engine/src/libs/game/object.cpp, tools/cond1_cc_diminishing_hidden_check.py.

## Design & Contracts

Coordinate with #190 before touching its draft. Keep independent categories, attribute the real source, preserve unrelated linked effects and reconcile the level-three rule with actual movement.

## Acceptance Criteria

Measure position and duration in real combat with alternating attackers. Full, half and immune reset 18 seconds after a landed effect. Both clients see accurate feedback.

## Negative & Edge-Case Checks

Repeat roots before expiry, use mixed links and resisted hits, verify ordinary enemies, story, free and friend play. Record any gameplay rule conflict for Ken.

## Validation

Engine tests, two hidden clients with inspected frame and distance measurements, free/story smoke and friend-seat checks on the same digest.

Workflow v4, contract 1. Start from a12e5ea or reconcile the current base. Use isolated fixtures, hidden clients only and no paid calls. Retain sanitized evidence on the owning issue. Revert the isolated change on regression. Independent review and protected verification remain separate from builder checks.
