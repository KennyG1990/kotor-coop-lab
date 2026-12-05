---
id: KJK-T1-2C
title: Lock AlignedToParticleDir Birth Heading Basis at Spawn Time
repo: kotor-coop-player2
milestone: kjk-tier1
status: Done
labels: bug, graphics, vfx, spec-sheet, repo:kotor-coop-player2
source_ref: kjk-engine/kjk docs/MODEL-FX.md (MIT)
commits: kotor-coop-player2@8d49e72, kotor-coop@fd2e166
validation: validation/2026-12-04-kjk-tier1-fixes-and-f12-report.json
---

# [KJK-T1-2C] Lock AlignedToParticleDir Birth Heading Basis at Spawn Time

## Problem

`AlignedToParticleDir` particles previously sampled live emitter orientation on render instead of locking the particle's birth velocity/heading basis, causing deflected surf/spray planes (e.g. Manaan waves) to stand vertically through walkways.

## Scope & Target Functions

- `kotor-coop-player2/src/libs/scene/node/emitter.cpp` & `particle.cpp`: `_birthRight`, `_birthDir` capture on spawn

## Design & Contracts

- Compute and store `_birthRight` and `_birthDir` from the spread-perturbed spawn heading when emitting each particle.
- Orient `AlignedToParticleDir` quads using the stored birth basis rather than mutable emitter rotation.

## Acceptance Criteria

- Surf, spray, and directional emitter sheets remain aligned along their spawn travel vector instead of flipping vertically.

## Negative & Edge-Case Checks

- Zero-velocity particles fall back safely to normalized emitter forward/right axes without NaN basis vectors.

## Validation

- Verified in `kotor-coop-player2@8d49e72` and `validation/2026-12-04-kjk-tier1-fixes-and-f12-report.json`.
