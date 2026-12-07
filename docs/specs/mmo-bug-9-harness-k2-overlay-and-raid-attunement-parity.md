---
id: MMO-BUG-9
title: Fix Live Harness K2-Overlay Defaults, Screenshot Parent Dirs & Endgame Raid Attunement Parity
repo: kotor-unscripted
milestone: v0.9.0-alpha-hardening
status: Done
labels: bug, testing, harness, spec-sheet, repo:kotor-unscripted
source_ref: tools/{mmo_systematic_overhaul_harness.py,mmo_adversarial_qol_harness.py,mmo_factions_harness.py,mmo_endgame_raids_live_check.py,mmo_hub_kiosk_and_safezone_harness.py,mmo_bughunt_config_pvp_dq_live_check.py}
commits: main (Wave 13 headless bug hunt)
validation: PASS — All 9 live headless harnesses PASS (`ORPHAN_ENGINE_COUNT=0`) & full `pytest tests` (2078 passed)
---

# [MMO-BUG-9] Fix Live Harness K2-Overlay Defaults, Screenshot Parent Dirs & Endgame Raid Attunement Parity

## Problem

`[REPRODUCED]` Running existing live client -> server harnesses (`mmo_origins_and_dynamic_quests_harness.py`, `mmo_v070_economy_live_check.py`, `mmo_endgame_raids_live_check.py`) revealed three systemic harness parity breakages after Combined K1+K2 defaults and `RAID-1` attunement shipped:
1. `_launch_client_with_retry` (`mmo_systematic_overhaul_harness.py`), `mmo_adversarial_qol_harness.py`, and `mmo_factions_harness.py` omitted `k1_dir` / `k2_dir` / `galaxy_mode` when calling `build_client_args(...)`, causing K1-only clients to stall/reject against `--coop-require-k2` servers when `games/k2` is present.
2. `_capture_png` (and harness-local PNG savers) called `save(out_png)` without `out_png.parent.mkdir(parents=True, exist_ok=True)`, crashing when `KOTOR_ARTIFACT_DIR` pointed to a fresh isolated scratch folder.
3. `mmo_endgame_raids_live_check.py` disabled `enforce_raid_level_gate=False` but omitted `enforce_raid_attunement=False`, stalling on `ebo_m12aa` instead of entering `raid_star_forge`.

## Scope & Target Functions

- `tools/mmo_systematic_overhaul_harness.py`: `_launch_client_with_retry`, `_capture_png`
- `tools/mmo_adversarial_qol_harness.py`: client launch + screenshot saver
- `tools/mmo_factions_harness.py`: client launch + screenshot saver
- `tools/mmo_endgame_raids_live_check.py`: `SandboxServerConfig` (`enforce_raid_attunement=False`)
- `tools/mmo_hub_kiosk_and_safezone_harness.py`: update `tar_roles` check for `CRAFT-1` `craft_bench` alongside `ebon_board`/`kolto_tank`/`ops_board`
- `tools/mmo_factions_harness.py` & `tools/mmo_adversarial_qol_harness.py`: update cross-planet jumps to route through Spaceport -> `!board` (`ebo_m12aa`) -> destination Spaceport per `validate_travel_route`, route `mmo_factions_harness.py` camp hunts through `danm14aa` / `tar_m03aa`, and align `mmo_adversarial_qol_harness.py` Check 4 `!rest` assertions with Safe City Hub (`danm13` `[REST]` / hostile `danm14aa` refusal) parity
- `tools/mmo_bughunt_config_pvp_dq_live_check.py`: new live 2-client verification harness

## Design & Contracts

- Pass `galaxy_mode`, `k1_dir`, and `k2_dir` consistently from coordinator defaults into `build_client_args(...)`.
- Ensure parent directories exist before writing PNG frame captures into custom `KOTOR_ARTIFACT_DIR` paths.
- Keep `mmo_endgame_raids_live_check.py` focused on boss mechanics/wipe resets while `mmo_progression_live_probe.py` validates `RAID-1` attunement.

## Acceptance Criteria

- `mmo_origins_and_dynamic_quests_harness.py`, `mmo_hub_kiosk_and_safezone_harness.py`, `mmo_endgame_raids_live_check.py`, `mmo_factions_harness.py`, `mmo_adversarial_qol_harness.py`, and `mmo_bughunt_config_pvp_dq_live_check.py` execute end-to-end against headless `engine.exe` with `ORPHAN_ENGINE_COUNT=0`.

## Negative & Edge-Case Checks

- Fresh non-existent `KOTOR_ARTIFACT_DIR` subtrees receive rendered PNG screenshots without `FileNotFoundError`.
- Existing `RAID-1` attunement enforcement tests in `mmo_progression_live_probe.py` remain strict.

## Validation

- Re-run all 6 headless client -> server harnesses cleanly with `ORPHAN_ENGINE_COUNT=0`.
