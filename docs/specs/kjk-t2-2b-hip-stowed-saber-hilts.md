---
id: KJK-T2-2B
title: Procedural Hip-Stowed Lightsaber Hilts (Robe Skirt Safe)
repo: kotor-coop-player2
milestone: kjk-tier2
status: Todo
labels: enhancement, animation, models, spec-sheet, repo:kotor-coop-player2
source_ref: kjk-engine/kjk crates/game/src/hilt_stow.rs (MIT)
commits: Pending implementation
validation: Pending C++ bone-bounds unit test + hidden-engine K2 robe holster PNG inspection
---

# [KJK-T2-2B] Procedural Hip-Stowed Lightsaber Hilts (Robe Skirt Safe)

## Problem

Sheathed lightsabers in KotOR vanish completely into thin air or clip awkwardly through bulky KotOR II Jedi robe skirts when attached naively at fixed pelvis offsets.

## Scope & Target Functions

- `kotor-coop-player2/src/libs/game/object/creature.cpp` & `src/libs/scene/node/model.cpp`: hilt stow attachment transform computation & equipped sheath toggle

## Design & Contracts

- When combat stance is deactivated and weapon type is lightsaber/double-bladed saber, render only the unignited hilt attached to hip space.
- Measure hip lateral mesh bounds at runtime while explicitly excluding K2 robe skirt bones (`pmbnm`, `pfbnm`, etc.) so hilts sit flush along the hip line outside armor without disappearing into skirt cloth.

## Acceptance Criteria

- Out-of-combat characters visibly wear their equipped lightsaber hilt(s) at the hip across both standard armor and K2 flowing Jedi robes without gross clipping.

## Negative & Edge-Case Checks

- Entering combat or unequipping the saber immediately detaches the stowed hip hilt (zero double-saber phantom render).

## Validation

- Planned: C++ hip-bounds exclusion unit tests + hidden-engine visual inspection wearing both `g_a_clothes01` and K2 Jedi Master robes.
