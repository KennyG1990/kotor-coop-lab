---
id: DIEGETIC-1
title: Zero Player Chat Commands & Physical Ebon Hawk / World Prop Interaction
repo: kotor-unscripted
milestone: v0.10.0-conquest-and-ailive
status: Done
labels: enhancement, ux, immersion, multiplayer, spec-sheet, repo:kotor-unscripted
source_ref: kotor-coop/kotor_player2/sandbox_server.py, kotor-coop/kotor_player2/mmo_chat_commands.py, kotor-coop/kotor_player2/mmo_transit.py, kotor-coop/kotor_player2/mmo_comlink.py
commits: Implemented on main (DIEGETIC-1 + CONQUEST-2/3 + FACTION-3 wave)
validation: tests/test_diegetic.py (4/4) + pytest tests (2105/2105) + tools/mmo_conquest_full_e2e_harness.py (7/7, diegetic-ebon-hawk-warmap.png 1920x1080 verified)
---

# [DIEGETIC-1] Zero Player Chat Commands & Physical Ebon Hawk / World Prop Interaction

## Problem

Exposing ~60 `!command` chat shortcuts (`!travel`, `!shop`, `!bank`, `!craft`, `!conquest`, `!settime`, `!spawn`) turns the KotOR galaxy into a menu-less arcade chat prompt instead of a physical world where players board their Ebon Hawk, click spaceport terminals, talk to NPCs, and inspect sector War Tables—while leaving powerful server-admin verbs unguarded in regular chat.

## Scope & Target Functions

- `kotor-coop/kotor_player2/sandbox_server.py`: add `allow_player_chat_commands: bool = False` (strict production default) and `admin_players: list` allowlist on `SandboxServerConfig`
- `kotor-coop/kotor_player2/mmo_chat_commands.py`: add `_is_admin_player(speaker)` and diegetic rejection routing in `_process_chat_and_clicks` blocking all non-admin `!command` magic while preserving internal GUI protocol verbs (`!_menu`, `!_startzone`) and social chat relays (`/w`, `!g`, `!o`, `!r`)
- `kotor-coop/kotor_player2/mmo_transit.py` & `mmo_comlink.py`: expose the Galaxy War Map directly on the Ebon Hawk Cockpit `galaxy_map` menu, `ops_board`, and `conquest_beacon`, and keep Emergency Unstuck accessible via `ModMenuScreen`

## Design & Contracts

- **Physical World Over Chat Magic (`allow_player_chat_commands=False` Default):** Regular players must board the Ebon Hawk (`ebon_board` -> `galaxy_map` -> `ebon_ramp`) for off-world travel, use `local_transit` / module exits on-planet, inspect War Maps at Beacons / Ebon Hawk / Ops Boards, trade at physical Vendors / Vaults, craft at Master Workbenches / Veins, and engage factions via HQ Leaders/Officers.
- **Strict Admin & RCON Separation:** `!settime` and `!spawn` (plus administrative `!` overrides when enabled) are restricted exclusively to configured `admin_players` and authenticated RCON (`execute_rcon`).
- **Actionable Diegetic Redirects:** Blocked player `!` messages never mutate game state; instead they emit a concise world pointer directing the player to the exact physical terminal, Ebon Hawk cockpit prop, NPC, or ModMenu option.

## Acceptance Criteria

- With default `SandboxServerConfig(allow_player_chat_commands=False)`, player attempts to execute `!travel`, `!shop`, `!bank`, `!craft`, `!conquest`, `!warmap`, `!join`, `!settime`, or `!spawn` fail closed with diegetic world guidance and zero world mutation.
- Players can open the Galaxy War Map from the Ebon Hawk `galaxy_map` menu, travel between worlds solely via physical `ebon_board` -> `galaxy_map` -> `ebon_ramp` and `local_transit`, and admins listed in `admin_players` retain gated admin verbs.

## Negative & Edge-Case Checks

- Non-admin `!settime` and `!spawn` are rejected deterministically even if legacy `allow_player_chat_commands=True` is enabled on a test server.
- Internal GUI transport callbacks (`!_menu`, `!_startzone`) and party/guild/whisper social relays remain operational when `allow_player_chat_commands=False`.

## Validation

- Dedicated unit/UI test suite (`tests/test_diegetic.py`) verifying blocked player `!commands`, admin allowlist enforcement, internal GUI hooks, and Ebon Hawk Cockpit War Map access.
- Live headless hidden-engine E2E harness (`tools/mmo_conquest_full_e2e_harness.py`) booting with `allow_player_chat_commands=False` and completing Ebon Hawk travel + War Map UI inspection with zero `!travel` / `!warmap` shortcuts.
