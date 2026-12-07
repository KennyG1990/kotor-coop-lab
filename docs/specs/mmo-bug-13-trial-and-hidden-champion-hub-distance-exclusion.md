---
id: MMO-BUG-13
title: Exempt Personal Trial & Hidden Quest Champions from 16m Hub Distance Exclusion
repo: kotor-unscripted
milestone: v0.9.0-alpha-hardening
status: Done
labels: bug, sandbox, factions, spec-sheet, repo:kotor-unscripted
source_ref: kotor_player2/{mmo_director.py,mmo_progression.py}
commits: main (Wave 13 headless bug hunt)
validation: PASS — `pytest tests/test_mmo_bughunt_wave13.py` & live `tools/mmo_factions_harness.py` (5/5 PASS across `danm13`/`danm14aa`/`tar_m11aa`/`tar_m03aa`/`korr_m35aa`)
---

# [MMO-BUG-13] Exempt Personal Trial & Hidden Quest Champions from 16m Hub Distance Exclusion

## Problem

`[REPRODUCED]` Running `tools/mmo_factions_harness.py` failed Check 2 (`!join jedi`) with `Trial grounds are unsettled`. Players in Sanctuary HQs (`danm13`, `korr_m35aa`, `tar_m11aa`) or `frontier_camp` (`3.5m..9.5m` from `hub_plaza`) spawn Trial Champions and Hidden Quest Champions at `gpos + (4.2..4.5, 2.0)` inside `16.0m` of `hub_plaza`. `_spawn_hostile_creature` (`mmo_director.py:601-607`) unconditionally deleted every non-flashpoint/raid NPC within `16.0m` of `hub_plaza`, breaking `!join jedi`, `!join sith`, and `!hidden <faction>` even though `mmo_director.py:1992-1997` already explicitly exempts `self.trials` and `self.hidden_spawns` from safe-zone pacification.

## Scope & Target Functions

- `kotor_player2/mmo_director.py`: `SandboxServerDaemon._spawn_hostile_creature`, `_update_combat_and_spawns`
- `kotor_player2/mmo_progression.py`: `_handle_trial_request`, `_handle_hidden_quest`
- `tests/test_mmo_bughunt_wave13.py`: unit & negative checks

## Design & Contracts

- Add `allow_near_hub: bool = False` keyword parameter to `_spawn_hostile_creature`.
- Keep the `< 16.0m` `hub_plaza` exclusion enforced for all default ambient spawns (camps, patrols, bosses).
- Pass `allow_near_hub=True` strictly from `_handle_trial_request` and `_handle_hidden_quest` so personal duel champions spawn cleanly beside players in Sanctuary HQs and nearby districts.

## Acceptance Criteria

- `!join jedi`, `!join sith`, and `!hidden <faction>` spawn their personal champions cleanly even when triggered inside `hub_plaza` or `frontier_camp`.
- Ambient camp, patrol, and boss spawns within `16.0m` of `hub_plaza` remain blocked.

## Negative & Edge-Case Checks

- Calling `_spawn_hostile_creature(..., tier='mob')` without `allow_near_hub=True` inside `16.0m` of `hub_plaza` continues to remove the object and return `None`.

## Validation

- `$env:NO_PROXY = '127.0.0.1,localhost'; python -m pytest tests/test_mmo_bughunt_wave13.py -q`
- Live multi-shard `tools/mmo_factions_harness.py` (`ORPHAN_ENGINE_COUNT=0`).
