---
id: KJK-T2-3B
title: Creature Body Hit Scorch Marks With Cooling Fade
repo: kotor-coop-player2
milestone: kjk-tier2
status: Todo
labels: enhancement, graphics, combat, spec-sheet, repo:kotor-coop-player2
source_ref: kjk-engine/kjk crates/game/src/body_marks.rs (MIT)
commits: Pending implementation (FEATURE_SHELL already present in glsl/v_model.glsl)
validation: Pending C++ mark-pool test + hidden-engine combat hit PNG inspection
---

# [KJK-T2-3B] Creature Body Hit Scorch Marks With Cooling Fade

## Problem

Saber and blaster hits against creatures produce only momentary sparks with no lingering seared wound glow on the target.

## Scope & Target Functions

- `kotor-coop-player2/src/libs/scene/node/model.cpp` & `glsl/f_model.glsl`: bone-local hit mark slots + orange->char emissive cooling mask

## Design & Contracts

- Record impact point/normal in the hit creature's torso/limb bone space (capped at e.g. `4` active marks per creature).
- Evaluate localized molten-to-char shader tint in `f_model.glsl` decaying smoothly over time without altering hitboxes or gameplay damage.

## Acceptance Criteria

- Melee saber and blaster strikes briefly leave glowing seared marks anchored to the struck creature bone that cool and fade cleanly.

## Negative & Edge-Case Checks

- `4`-mark per-creature cap rotates cleanly under rapid flurry/multi-target fire; stealth/transparent effects do not leak opaque orange blobs.

## Validation

- Planned: C++ mark slot rotation test + hidden-engine combat hit capture.
