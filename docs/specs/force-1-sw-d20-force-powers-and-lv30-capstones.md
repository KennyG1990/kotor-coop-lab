---
id: FORCE-1
title: Star Wars d20 Force Powers (Tutaminis, Force Pull, Force Repulse, Force Step, Battle Strike) & Lv 25-50 Capstones
repo: kotor-unscripted
milestone: v0.9.0-physics-combat
status: Todo
labels: enhancement, combat, force-powers, lv50, spec-sheet, repo:kotor-unscripted
source_ref: kotor-coop/engine/src/libs/{resource/k2merge.cpp,game/{action/castspellatobject.cpp,object/creature.cpp,d20/spells.cpp}}
commits: Pending implementation
validation: Pending Wave 2 C++ GTests and live multi-client Force combat verification
---

# [FORCE-1] Star Wars d20 Force Powers (Tutaminis, Force Pull, Force Repulse, Force Step, Battle Strike) & Lv 25-50 Capstones

## Problem

KotOR I+II share a flat sub-Lv-20 Force power list (`spells.2da`) with zero signature endgame unlocks between Lv 25 and the merged Lv 50 cap and no reactive defense/positioning powers like tabletop *Tutaminis*, *Move Object / Pull*, or *Force Phase*.

## Scope & Target Functions

- `engine/src/libs/resource/k2merge.cpp` & `k2merge.h`: inject runtime `spells.2da` rows + talk-table strings for **Tutaminis (Negate Energy)**, **Force Pull**, **Force Repulse**, **Force Step**, **Battle Strike**, and Lv 25-50 capstones (**Force Lightsabers** orbiting blades, **Dark Regenerate**, **Void Drain**)
- `engine/src/libs/game/object/creature.cpp`, `attack.cpp`, `castspellatobject.cpp`: host-authoritative execution, FP spending, cooldown tracking, Tutaminis absorption-to-FP refund, Pull/Repulse integration with `PHYS-3` knockback/wall-slam, walkmesh-safe `7m` Force Step dash, and orbiting Force Lightsabers visual/combat ticks

## Design & Contracts

- Force Pull pulls non-boss foes toward the caster along valid walkmesh triangles; raid bosses resist relocation and instead take threat + brief stagger.
- `Tutaminis` mitigates incoming Energy/Force hits for `4s` and restores a bounded share of absorbed damage into Force Points (`max 1x pool cap`, zero infinite self-heal loops).
- Lv 25-50 capstones (`Force Lightsabers` at Lv 30, `Dark Regenerate` at Lv 38 dark, `Void Drain` at Lv 45) gate behind actual merged Lv 25+ Force progression.

## Acceptance Criteria

- Characters unlock and cast the curated SW d20 Force powers and Lv 25-50 capstones in both K1 and merged K1+K2 Free Mode with replicated VFX, combat log attribution, and balanced boss behavior.

## Negative & Edge-Case Checks

- `Force Pull` and `Force Step` strictly refuse targets behind closed doors or off walkmesh triangles.
- `Force Lightsabers` terminate cleanly on caster death, stun, or module change and cap active orbiting blades per caster (`<= 3`).

## Validation

- Pending Wave 2 C++ GTests + live OpenGL combat/Lv-50 capstone capture inspected via `read_file`.
