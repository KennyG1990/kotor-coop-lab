---
id: MMO-BUG-7
title: Wire Dead Server Config Knobs, Open-World PvP Toggle & Safe Bystander Kill Attribution
repo: kotor-unscripted
milestone: v0.9.0-alpha-hardening
status: Done
labels: bug, sandbox, pvp, config, spec-sheet, repo:kotor-unscripted
source_ref: kotor_player2/{sandbox_server.py,mmo_chat_commands.py,mmo_director.py}
commits: main (Wave 13 headless bug hunt)
validation: PASS — `pytest tests` (2078 passed) & live 2-client `tools/mmo_bughunt_config_pvp_dq_live_check.py` (9/9 PASS, `ORPHAN_ENGINE_COUNT=0`)
---

# [MMO-BUG-7] Wire Dead Server Config Knobs, Open-World PvP Toggle & Safe Bystander Kill Attribution

## Problem

`[REPRODUCED]` Auditing `SandboxServerConfig` fields against `SandboxServerDaemon` revealed 6 live-exposed server knobs (`pvp_enabled`, `starting_credits`, `starting_level`, `death_credit_penalty_pct`, `loot_drop_multiplier`, `enemy_scaling_per_player`) were parsed, clamped, displayed in Launcher/RCON presets, and advertised in directory listings without being read in gameplay loops. Additionally, Player Social menu row 2 hardcoded `'on'` instead of toggling `pvp_ffa`, and `_update_combat_and_spawns` attributed PvP outlaw bounties to innocent non-PvP bystanders whose client `target` pointed near a dying player.

## Scope & Target Functions

- `kotor_player2/mmo_chat_commands.py`: `_is_pvp_pair_hostile`, `_sync_guest_party_and_pvp`, `_handle_pvp_command`, `_poll_interactions` (`role == 'player'`)
- `kotor_player2/sandbox_server.py`: `_grant_starter_kit`
- `kotor_player2/mmo_director.py`: `_tune_npc_combat_ai`, `_on_mob_killed`, `_update_combat_and_spawns`
- `tests/test_mmo_bughunt_wave13.py`: unit & negative checks

## Design & Contracts

- `_is_pvp_pair_hostile` and `_sync_guest_party_and_pvp` honor `self.config.pvp_enabled` dynamically outside sanctuaries and parties (`open_world_pvp` / C++ `coopsandbox pvp ffa`), keeping live RCON flips effective immediately without restarting shards.
- Player Social menu toggles `!pvp off` when `pvp_ffa` is active instead of passing `'on'` unconditionally.
- `_update_combat_and_spawns` requires `pvp_hostile == True` before attributing a PvP kill or outlaw bounty; `ktarget` acts only as priority tiebreaker among genuinely hostile attackers.
- `_grant_starter_kit` issues a one-time `starting_credits` / `starting_level` stipend gated by `prec['starter_stipend_granted']` so shard transfers never double-grant credits.
- `_update_combat_and_spawns` Medbay evacuation applies `death_credit_penalty_pct` (0..50%) against live wallet credits; `_on_mob_killed` scales drop rolls with `loot_drop_multiplier` (capped at 3 items); `_tune_npc_combat_ai` applies `enemy_scaling_per_player` cleanly across mobs, champions, and raid bosses.

## Acceptance Criteria

- Setting `pvp_enabled=True` enforces open-world PvP in wilds/frontier zones while preserving Landing Zone sanctuaries and Strike Party immunity.
- Starting credits/level, death fee %, loot multiplier, and per-player scaling visibly take effect in live client -> server play without breaking existing presets or epoch transfers.

## Negative & Edge-Case Checks

- Toggling `pvp_enabled=False` disarms `open_world_pvp` and pushes `pvp ffa 0` to C++ clients.
- Re-entering a zone or crossing K1 <-> K2 epochs does NOT double-grant `starting_credits`.
- An unflagged PvE bystander simply targeting an injured player outside sanctuary receives 0 PvP kills and 0 outlaw bounty.

## Validation

- `$env:NO_PROXY = '127.0.0.1,localhost'; python -m pytest tests/test_mmo_bughunt_wave13.py -q`
- Live 2-client headless E2E `tools/mmo_bughunt_config_pvp_dq_live_check.py` with `ORPHAN_ENGINE_COUNT=0`.
