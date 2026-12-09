---
id: COMBAT-1
title: Star Wars d20 / SW5e Tactical Combat Actions (Tactical Roll, Suppressing Fire, Sundering Strike & Taunt/Rally)
repo: kotor-unscripted
milestone: v0.9.0-physics-combat
status: Done
labels: enhancement, combat, d20, co-op, spec-sheet, repo:kotor-unscripted
source_ref: kotor-coop/engine/{include/reone/game/{d20/tacticalabilities.h,keymap.h,object/creature.h,tacticalbrain.h},src/libs/{game/{d20/tacticalabilities.cpp,action/castspellatobject.cpp,coopfree.cpp,coopprogress.cpp,gamekeys.cpp,keymap.cpp,object/creature.cpp,tacticalbrain.cpp,gui/chargen.cpp},resource/k2merge.cpp},test/game/{c10movement.cpp,k2prestige.cpp,tacticalbrain.cpp}}
commits: Wave 2 (COMBAT-1 + FORCE-1) on main
validation: Full GTest 4198 passed / 13 pre-existing skipped / 0 failed (622 suites, 50656 ms); focused 65/65 passed (6 ms); 7/7 live hidden-engine 2-client OpenGL checks green (orphan_engine_count=0); wave2-force-repulse-tactical.png inspected cleanly.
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

- Full C++ GTest suite on final staged build (`da378d9c285fecff968d4d86270d4b8b9719a984a58c7698c35fd7659284c952`): `4211` tests ran across `622` suites -> `4198 PASSED`, `13` pre-existing skipped, `0 FAILED` (`50656 ms`).
- Focused Wave 2 GTest suite (`K2Forms.*:Wave2Abilities.*:C10Wave2Physics.*:TacticalBrain.*:NetProtocol.*:CoopNet.*:NetCoverage*`): `65 PASSED`, `0 FAILED` (`6 ms`), including `Tactical Roll` default `LeftAlt` keymap/remap + walkmesh collision checks, non-stacking `-4` `Sundering Strike` Defense cap, and boss diminishing taunt durations (`4s -> 2s -> 0s` + `TacticalBrain` forced taunt override).
- Live 2-client hidden-engine `1280x720` OpenGL verification (`orphan_engine_count: 0`, `tar_m03aa`):
  - `tactical_roll_and_force_step`: `LeftAlt` executed `3.5m` `Tactical Roll` cleanly onto valid walkmesh (`roll_on_walkmesh: true`).
  - `combat_maneuvers_and_sunder_cap`: `Suppressing Fire` damaged Sith Trooper (`600 -> 569`), and stacked host + peer `Sundering Strike` capped strictly at `-4` Defense (`19 -> 15`, `sunder_penalty: 4`).
  - `taunt_boss_dr_and_force_pull`: `Taunt & Rallying Cry` enforced boss diminishing returns (`230 -> 238 -> 0`) with zero false movement (`boss_moved: 0.0`).
- Recorded sanitized evidence in `validation/2026-12-09-wave2-combat1-force1.json`.
