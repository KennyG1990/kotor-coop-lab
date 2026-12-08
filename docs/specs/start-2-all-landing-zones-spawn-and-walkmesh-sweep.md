---
id: START-2
title: Live Hidden-Engine Starting Spawn & Landing-Pad Sweep Across All 16 K1+K2 Worlds
repo: kotor-coop-lab
milestone: v0.9.0-alpha-hardening
status: Done
labels: qa, world, testing, spec-sheet, repo:kotor-coop-lab
source_ref: kotor-coop/tools/{mmo_all_starting_landing_zones_sweep.py,sandbox_client.py}, kotor_player2/{mmo_director.py,sandbox_server.py}
commits: Implemented on main (START-1/START-2 16-world catalog, combined K2 boot fix, 901mal overlook)
validation: 16/16 starting worlds PASS live sweep (validation/2026-12-08-start2-all-16-worlds-live-sweep.json, orphans=0); 41 targeted pytest checks PASS
---

# [START-2] Live Hidden-Engine Starting Spawn & Landing-Pad Sweep Across All 16 K1+K2 Worlds

## Problem

`[HYPOTHESIS]` `tools/mmo_all_39_zones_sweep.py` boots shards and warps an existing client, rather than validating fresh-character `--coop-start-zone <zone>` landing-pad arrivals across all 16 KotOR I and II starting planets (especially newly exposed `101per`, `501ond`, `601dan`, `701kor`, `901mal`, `unk_m41aa`, and `liv_m99aa`). Vanilla K2 modules can drop players inside sealed chambers, black script fades, or hostile encounter triggers unless tested end-to-end live.

## Scope & Target Functions

- `kotor-coop/tools/mmo_all_starting_landing_zones_sweep.py`: new live hidden-engine sweep harness across all 16 `ALL_STARTING_WORLDS`
- `kotor-coop/kotor_player2/sandbox_server.py`: verified landing-pad spawn anchor overrides + broker/kiosk placement per world

## Design & Contracts

- Boot an isolated Combined Galaxy gateway (`visible=False`, ephemeral UDP port `!= 27015`, `REONE_COOP_LOOPBACK=1`, isolated state dir) and spawn a fresh `engine.exe` client with `--coop-start-zone <zone_id>` for each of the 16 K1+K2 landing zones.
- Assert on every single landing zone:
  1. Redirect settles onto the exact requested module within timeout.
  2. Player spawns on valid walkable coordinates (`dumpstate` free/playable, zero wall clipping).
  3. Zero active story dialog, zero active movie, zero global black fade, and `paused == False`.
  4. Planetary Quest Broker & Rapid Transit Kiosk exist nearby and respond to interaction.
  5. Captured 1080p OpenGL FBO frame is non-black (`max(mean_rgb) > 12`) and rendered cleanly.

## Acceptance Criteria

- `16 / 16` K1+K2 planet landing zones pass live fresh-character arrival, visual frame check, broker/kiosk proximity, and clean engine teardown with `orphan_engine_count == 0`.

## Negative & Edge-Case Checks

- Any zone yielding a black frame (`max(mean_rgb) <= 12`), stuck movie/conversation, unwalkable spawn position, or missing broker immediately fails the sweep and preserves its failing screenshot + NDJSON load log.

## Validation Results

- **16/16 Worlds Live Sweep (`validation/2026-12-08-start2-all-16-worlds-live-sweep.json`):** `passed=16/16`, `all_passed=True`, `orphan_engine_count=0`, `safe_point_dist=0.0` across all `8 K1 + 8 K2` worlds (`korr_m33aa`, `danm13`, `tar_m02aa`, `tat_m17aa`, `manm26aa`, `kas_m22aa`, `liv_m99aa`, `unk_m41aa`, `101per`, `201tel`, `301nar`, `401dxn`, `501ond`, `601dan`, `701kor`, `901mal`).
- **Fixes Verified:**
  1. Aligned Combined-Galaxy client startup (`tools/sandbox_client.py`) so K2 starting-world clients boot against the K1+K2Merge gateway and transition via `Engine::performEpochSwitch` (`--coop-start-zone` on `101per..901mal`).
  2. Added `ZONE_HUB_SPAWN_OVERRIDES['901mal'] = (21.38, -22.38, 81.16)` (`mmo_director.py`, `sandbox_server.py`) rescuing Malachor V spawns from the unlit vanilla entry cliff (`mean_rgb=[6.4, 8.7, 7.6]`) onto the Ebon Hawk overlook (`mean_rgb=[21.1, 28.0, 21.7]`).
- **Automated Regression Suite:** `41 passed in 46.93s` (`test_combined_k1_k2_galaxy.py`, `test_sandbox.py`, `test_all_39_zones_integrity.py`, `test_dynamic_quests_and_origins.py`, `test_launcher_server.py`, `test_hardening_rc7.py`, `test_spec_sheets.py`).
- Fresh-start arrival into Peragus (`101per`) or Taris (`tar_m02aa`) does NOT trigger prologue Endar Spire / kolto tank cutscenes.

## Validation

- Execute `python tools/mmo_all_starting_landing_zones_sweep.py` writing sanitized report `kotor-coop/validation/YYYY-MM-DD-all-16-landing-zones-sweep.json`.
- Visually inspect a combined 16-zone contact-sheet PNG (or per-planet captures) using `read_file`.
