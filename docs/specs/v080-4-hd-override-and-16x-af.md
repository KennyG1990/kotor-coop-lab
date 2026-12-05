---
id: V080-4
title: HD override/ Character Mod-Pack Compatibility & 16x Anisotropic Filtering
repo: Both
milestone: v0.8.0
status: Done
labels: enhancement, graphics, spec-sheet, repo:Both
source_ref: HD Override compatibility + anisotropic texture clarity
commits: kotor-coop@152d07b
validation: validation/2026-12-04-v070-wave3-social-combat-and-package.json
---

# [V080-4] HD override/ Character Mod-Pack Compatibility & 16x Anisotropic Filtering

## Problem

HD character texture packs in `Override/` looked blurry at oblique angles without anisotropic filtering, and users lacked clear documentation on compatible vs unsupported mod formats.

## Scope & Target Functions

- `kotor-coop/kotor_player2/engine.py` & Launcher enhanced preset: `--anisofilter 4` (`16x` AF)
- `kotor-coop/docs/wiki/HD-Mod-Packs-and-Override.md` documenting `hashedAlphaTest`, `normalMaps`, and safe Override structure

## Design & Contracts

- Pass `--anisofilter 4` automatically on enhanced graphics launches alongside `hashedAlphaTest` and `normalMaps`.

## Acceptance Criteria

- Enhanced clients launch with 16x AF enabled and documented HD Override guidance in wiki.

## Negative & Edge-Case Checks

- Retail mode keeps user-selected settings without forcing enhanced overrides.

## Validation

- Verified in `kotor-coop@152d07b` and `validation/2026-12-04-v070-wave3-social-combat-and-package.json`.
