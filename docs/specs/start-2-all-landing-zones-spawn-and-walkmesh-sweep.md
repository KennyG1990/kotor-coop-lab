---
id: START-2
title: Live Hidden-Engine Starting Spawn & Landing-Pad Sweep Across All 16 K1+K2 Worlds
repo: kotor-coop-lab
milestone: v0.9.0-alpha-hardening
status: Todo
labels: qa, world, testing, spec-sheet, repo:kotor-coop-lab
source_ref: kotor-coop/tools/mmo_all_39_zones_sweep.py & sandbox_server.py landing anchors
commits: Pending implementation
validation: Pending `tools/mmo_all_starting_landing_zones_sweep.py` report & contact-sheet PNG inspection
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
- Fresh-start arrival into Peragus (`101per`) or Taris (`tar_m02aa`) does NOT trigger prologue Endar Spire / kolto tank cutscenes.

## Validation

- Execute `python tools/mmo_all_starting_landing_zones_sweep.py` writing sanitized report `kotor-coop/validation/YYYY-MM-DD-all-16-landing-zones-sweep.json`.
- Visually inspect a combined 16-zone contact-sheet PNG (or per-planet captures) using `read_file`.
