---
id: CFG-1
title: Conan-Style MMO Server Configuration, Presets, and Live RCON Config Tuning
repo: kotor-coop
milestone: v0.8.0-mmo-hardening
status: Done
labels: enhancement, dedicated-server, config
source_ref: kotor-coop/kotor_player2/{sandbox_server.py,sandbox_cluster.py,mmo_economy.py}, kotor-coop/tools/{sandbox_server.py,vps/server-config.example.json}
commits: kotor-coop Wave 21
validation: VERIFIED (50 passed across 6 coupled pytest suites; live 2-client mux run confirmed preset + CLI overrides --enemy-scaling 0.5 --enemy-hp-mult 1.5 --credit-mult 2.0 --motd via dev_harness.py).
---

# [CFG-1] Conan-Style MMO Server Configuration, Presets, and Live RCON Config Tuning

## Problem

`[REPRODUCED]` Operators running dedicated KotOR: Unscripted MMO shards lack Conan Exiles-style gameplay knobs (`enemy_scaling_per_player` was hardcoded `0.0` in `build_dedicated_args`), enemy HP/damage/credit/loot/vendor multipliers, starting level/credits, death penalty toggle, PvP toggle, MOTD, named difficulty presets, and live RCON inspection/adjustment (`config` / `set`).

## Scope & Target Functions

- `kotor-coop/kotor_player2/sandbox_server.py`: `SandboxServerConfig`, `SERVER_PRESETS`, `apply_server_preset`, `SandboxServerDaemon._tune_npc_combat_ai`, `_grant_xp_and_credits`, arrival MOTD, vendor pricing
- `kotor-coop/kotor_player2/sandbox_cluster.py`: `build_dedicated_args`, `SandboxClusterCoordinator.execute_rcon` (`config`, `set`)
- `kotor-coop/tools/sandbox_server.py`: CLI `--preset`, `--enemy-scaling`, `--enemy-hp-mult`, `--enemy-dmg-mult`, `--credit-mult`, `--loot-mult`, `--vendor-mult`, `--pvp`, `--motd`, `--rcon-port`
- `kotor-coop/tools/vps/server-config.example.json`

## Design & Contracts

- Preserve 100% backwards-compatible default values (`enemy_scaling_per_player=0.0`, all multipliers `1.0`, `starting_level=1`, `starting_credits=500`, `death_credit_penalty_pct=0`, `pvp_enabled=False`, `motd=''`, `rcon_port=0`) and clamp every field cleanly in `SandboxServerConfig.clean()`.
- Provide `SERVER_PRESETS` (`standard`, `hardcore`, `fast-progression`, `raid-night`) applied before individual CLI overrides.
- Wire `enemy_scaling_per_player` into `--coop-enemy-scaling` in `build_dedicated_args`, apply `enemy_hp_multiplier` to mobs/champions, `credit_multiplier` to credit grants, `vendor_price_multiplier` to vendor purchases when `!= 1.0`, and deliver `[MOTD]` on arrival when configured.
- Expose RCON `config` (scrubbed, omitting `password`) and RCON `set <key> <value>` over an explicit allowlist of runtime-safe keys.

## Acceptance Criteria

- All new config fields clamp cleanly, presets apply cleanly, and `server-config.example.json` validates into `SandboxServerConfig`.
- RCON `config` and `set` inspect and update allowed settings live across active shards without leaking passwords.

## Negative & Edge-Case Checks

- `apply_server_preset()` raises `ValueError` for unknown preset names.
- RCON `set` rejects security-sensitive keys (`password`, `port`, `rcon_port`, `github_remote_url`) with `ValueError`.

## Validation

- `pytest tests/test_mmo_config_and_dev_harness.py tests/test_vps_portability_and_deploy.py tests/test_spec_sheets.py tests/test_sandbox_server.py tests/test_diagnostics_and_crash_reporter.py tests/test_qa_launcher_and_udp_mux.py -q`: `50 passed in 29.28s`.
- Live 2-client Combined K1+K2 check (`tools/mmo_two_client_anim_sync_check.py`): RCON `config` returned `enemy_scaling_per_player=0.5`, `enemy_hp_multiplier=1.5`, `credit_multiplier=2.0`, `motd="Dev Harness Live Check"`.
