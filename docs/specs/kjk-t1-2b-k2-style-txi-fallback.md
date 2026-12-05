---
id: KJK-T1-2B
title: K2-Style Stock TPC TXI Fallback for Loose Override TGA Textures
repo: kotor-coop-player2
milestone: kjk-tier1
status: Done
labels: bug, graphics, spec-sheet, repo:kotor-coop-player2
source_ref: kjk-engine/kjk docs/MODEL-FX.md (MIT)
commits: kotor-coop-player2@8d49e72, kotor-coop@fd2e166
validation: validation/2026-12-04-kjk-tier1-fixes-and-f12-report.json
---

# [KJK-T1-2B] K2-Style Stock TPC TXI Fallback for Loose Override TGA Textures

## Problem

Modded loose `.tga` textures in `Override/` without an accompanying loose `.txi` lost the stock `.tpc` TXI header (such as `envmaptexture`), making modded armor and blasters turn semi-transparent when alpha encoded shine masks.

## Scope & Target Functions

- `kotor-coop-player2/src/libs/graphics/textures.cpp`: `Textures::doGet` stock `.tpc` TXI fallback lookup

## Design & Contracts

- When loading a loose `.tga` with no loose `.txi`, probe `ResourceId(resRef, ResType::Tpc)` and extract its embedded TXI string.
- Preserve explicit opt-out: if an explicit (even empty) loose `.txi` exists alongside the `.tga`, skip `.tpc` TXI inheritance.

## Acceptance Criteria

- Loose Override `.tga` textures inherit stock `.tpc` envmap/blending TXI metadata automatically unless overridden by a loose `.txi`.

## Negative & Edge-Case Checks

- Explicit empty loose `.txi` suppresses fallback.
- Missing stock `.tpc` degrades cleanly with empty TXI.

## Validation

- Verified via C++ texture fallback unit test and `validation/2026-12-04-kjk-tier1-fixes-and-f12-report.json`.
