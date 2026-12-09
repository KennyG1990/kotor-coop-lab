---
id: COMBAT-1
title: Star Wars d20 / SW5e Tactical Combat Actions (Tactical Roll, Suppressing Fire, Sundering Strike & Taunt/Rally)
repo: kotor-unscripted
milestone: v0.9.0-physics-combat
status: Todo
labels: enhancement, combat, d20, co-op, spec-sheet, repo:kotor-unscripted
source_ref: kotor-coop/engine/src/libs/game/{attack.cpp,combat.cpp,object/creature.cpp,gui/actionbar.cpp}
commits: Pending implementation
validation: Pending Wave 2 C++ GTests and live multi-client combat verification
---

# [COMBAT-1] Star Wars d20 / SW5e Tactical Combat Actions (Tactical Roll, Suppressing Fire, Sundering Strike & Taunt/Rally)

## Problem

In real-time Persistent Galaxy co-op, non-Force archetypes (Soldiers, Scouts, Scoundrels, Mandalorians) lack active defensive mobility to evade raid ground telegraphs and lack tactical group utility (threat taunts, armor sundering, suppressive lane fire), making Force casters disproportionately dominant in Lv 20-50 flashpoints and world bosses.

## Scope & Target Functions

- `engine/include/reone/resource/k2merge.h` & `engine/src/libs/resource/k2merge.cpp`: runtime custom action/feat/spell rows injected via `k2MergeOwnRows` without retail edits
- `engine/src/libs/game/object/creature.cpp` & `engine/src/libs/game/action/`: execute **Tactical Roll** (all classes, walkmesh-safe `3.5m` directional evade + brief Reflex bonus on `6s` CD), **Suppressing Fire** (ranged cone `-50%` move speed & `-3` attack), **Sundering Strike** (`-4` Defense debuff for `8s`), and **Taunt & Rallying Cry** (host threat override + squad temporary HP/save bolster)
- `engine/src/libs/game/gui/hud.cpp`: bind active maneuver triggers cleanly without breaking existing movement/combat keys

## Design & Contracts

- All maneuvers validate cooldowns, walkmesh elevation/collision boundaries, and line-of-sight authoritatively on the host before updating creature transforms or effects.
- Non-Force combatants gain `Taunt & Rallying Cry`, `Suppressing Fire`, and `Sundering Strike` naturally by archetype/level so ranged and melee builds anchor 8-32 player raids alongside Jedi.

## Acceptance Criteria

- All 4 tactical maneuvers execute cleanly in live Free Mode co-op, sync cooldowns/visuals/effects across ENet peers, keep positions walkmesh-legal, and improve ranged/martial raid survivability against ground telegraphs.

## Negative & Edge-Case Checks

- `Tactical Roll` never blinks a creature through locked doors, walls, or off walkmesh bounds.
- Bosses enforce diminishing/capped threat & debuff stacking (`<= -4` Defense) so squads cannot stack `Sundering Strike` to zero out boss Defense.

## Validation

- Pending Wave 2 C++ GTests (walkmesh roll safety, debuff stack cap, cooldown enforcement) + live 2-client OpenGL capture.
