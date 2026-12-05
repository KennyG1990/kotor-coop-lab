---
id: V070-6
title: Run Full KotOR II Spells, Feats & UI Across KotOR I by Default in MMO
repo: kotor-coop-lab
milestone: v0.7.0
status: Done
labels: enhancement, cross-epoch, ux, spec-sheet, repo:kotor-coop-lab
source_ref: User requirement: full K2 RPG systems & UI in K1 MMO (not just green HUD)
commits: kotor-coop@b172ef9
validation: validation/2026-12-04-mmo-full-k2-overlay-in-k1.json
---

# [V070-6] Run Full KotOR II Spells, Feats & UI Across KotOR I by Default in MMO

## Problem

MMO mode previously defaulted KotOR I shards to K1 UI and K1-only spells/feats unless users manually configured advanced flags, depriving K1 shards of K2 classes, feats, Force powers, and green K2 UI.

## Scope & Target Functions

- `kotor-coop/kotor_player2/games.py`: `is_valid_k2_install`, `default_mmo_galaxy_mode`
- `kotor-coop/kotor_player2/{sandbox_server,sandbox_cluster,engine,launcher_app,launcher_ui.html}` & `tools/{sandbox_client,sandbox_runner}.py`

## Design & Contracts

- Default MMO galaxy mode to `combined` whenever `is_valid_k2_install(k2_dir)` succeeds, passing `--hud k2 --k2game <k2_dir> --k2merge 1` to K1 MMO shards.
- Leave Co-Op Companion (`tools/companion.py`) strictly untouched.
- Fall back cleanly to `--hud k1` when no valid KotOR II install is present.

## Acceptance Criteria

- Launching MMO in K1 (`tar_m02aa`) activates `k2_merged: true`, green K2 HUD + Character UI, and grants real K2 feats (`193`, `240`) and K2 Force powers (`138`, `176`, `177`).

## Negative & Edge-Case Checks

- Absent KotOR II install (`k2_dir=None` / invalid path) degrades gracefully to `k1` mode without startup failure.

## Validation

- Verified `1993 passed, 0 failed` (`pytest`), live `tar_m02aa` headless screenshots (`qa-mmo-k2-in-k1-hud.png`, `qa-mmo-k2-in-k1-ui.png`), and Launcher Web UI via `browser` subagent in `validation/2026-12-04-mmo-full-k2-overlay-in-k1.json`.
