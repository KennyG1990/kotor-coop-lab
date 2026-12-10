---
id: START-1
title: Universal KotOR I + II Planet Landing Zone Catalog & Starting World Picker
repo: kotor-unscripted
milestone: v0.9.0-alpha-hardening
status: Done
labels: enhancement, world, ui, spec-sheet, repo:kotor-unscripted
source_ref: kotor-coop/kotor_player2/{sandbox.py,mmo_director.py,mmo_progression.py,launcher_app.py,launcher_ui.html}
commits: See validation/2026-12-10-load1-load2-launcher-ui-signoff.json & Project #9
validation: VERIFIED (validation/2026-12-10-load1-load2-launcher-ui-signoff.json): pytest (54 passed) + live Chromium #sbxClientStartZone 16 K1+K2 worlds inspection (0 console errors)
---

# [START-1] Universal KotOR I + II Planet Landing Zone Catalog & Starting World Picker

## Problem

`[REPRODUCED]` `STARTING_WORLDS` (`kotor_player2/sandbox.py:612-644`) only lists 6 of 8 K1 worlds (omitting `Lehon unk_m41aa` and `Yavin/Mandalore liv_m99aa`) and `K2_STARTING_WORLDS` only lists 3 of 8 K2 worlds (`301nar`, `201tel`, `401dxn`), missing `Peragus (101per)`, `Onderon Iziz (501ond)`, `Dantooine K2 Khoonda (601dan)`, `Korriban K2 Valley (701kor)`, and `Malachor V Surface (901mal)` even though all 5 `.rim` modules exist in `games/k2/Modules/`. Additionally, `launcher_ui.html:1204-1212` hardcodes only 6 K1 options before JS runs.

## Scope & Target Functions

- `kotor-coop/kotor_player2/sandbox.py`: `SANDBOX_ZONES`, `STARTING_WORLDS`, `K2_STARTING_WORLDS`, `ALL_STARTING_WORLDS`, `PLANET_SPACEPORT`, `PLANET_HUNTING_ZONE`, `resolve_starting_zone`, `starting_worlds_for_mode`
- `kotor-coop/kotor_player2/dynamic_quests.py`: `PLANET_PATRON_FACTION`, `PLANET_FLAVOR`
- `kotor-coop/kotor_player2/sandbox_server.py`: paginated in-game origin picker (`_open_origin_picker_menu`, `_handle_startzone`) respecting `ModMenuScreen` 5-row hard cap
- `kotor-coop/kotor_player2/launcher_app.py` & `launcher_ui.html`: grouped `<optgroup label="KotOR I">` / `<optgroup label="KotOR II">` dropdowns + `--coop-start-zone` wiring

## Design & Contracts

- Register all 16 playable K1 + K2 planet landing zones with verified safe landing-pad coordinates, hunting-zone pairings, and non-story spawn safety:
  - K1 (8): Taris (`tar_m02aa`), Dantooine (`danm13`), Tatooine (`tat_m17aa`), Kashyyyk (`kas_m22aa`), Manaan (`manm26aa`), Korriban (`korr_m33aa`), Yavin/Mandalore (`liv_m99aa`), Lehon (`unk_m41aa`).
  - K2 (8): Peragus (`101per`), Telos Citadel (`201tel`), Nar Shaddaa (`301nar`), Dxun (`401dxn`), Onderon Iziz (`501ond`), Dantooine Khoonda (`601dan`), Korriban Valley (`701kor`), Malachor V (`901mal`).
- Update Launcher `Starting World` selector and client `--start-zone` resolver so players can pick ANY of the 16 landing zones directly and spawn straight at that planet's landing zone pad (never routed through Endar Spire or Peragus prologue).
- Paginate the in-game `ModMenuScreen` origin chooser strictly inside `<= 5` rows per page (`settings_page._validate_spec` enforced).

## Acceptance Criteria

- Every installed KotOR I and KotOR II planet landing zone (all 16 worlds) is selectable in Launcher UI, CLI `--start-zone`, and paginated in-game `choose` menu, and routes fresh players directly onto that planet's landing pad.

## Negative & Edge-Case Checks

- Selecting a K2 landing zone when KotOR II is not installed disables or clearly warns in UI and fails validation cleanly before launch with an actionable message.
- Supplying an unknown zone ID to `--start-zone` or `!_startzone` is rejected cleanly without crashing gateway redirect or corrupting player state.
- `ModMenuScreen` row count never exceeds `5` rows on any origin-picker page.

## Validation

- `NO_PROXY=127.0.0.1,localhost python -m pytest tests/test_sandbox_server.py tests/test_combined_k1_k2_galaxy.py tests/test_launcher_server.py -q`
- Rendered Chromium UI (`VERIFIED`): Inspected `#sbxClientStartZone` in live Chromium (`0` console errors, crisp single-line `<select>`): confirmed all `17` options (`1` default + `8` options in `KotOR I (8 Worlds)` + `8` options in `KotOR II: TSL (8 Worlds)`); recorded in `validation/2026-12-10-load1-load2-launcher-ui-signoff.json`.
