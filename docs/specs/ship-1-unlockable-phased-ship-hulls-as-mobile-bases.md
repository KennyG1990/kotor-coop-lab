---
id: SHIP-1
title: Unlockable Phased Starship Hulls as Mobile Guild & Player Bases (Non-Flight)
repo: kotor-coop
milestone: v0.9.0-mmo-pillars
status: Todo
labels: enhancement, strongholds, world
source_ref: kotor-coop/kotor_player2/{sandbox.py,sandbox_server.py,sandbox_cluster.py}, kotor-coop/tools/mmo_instanced_ebon_hawk_harness.py
commits: pending
validation: pending (Todo spec sheet; implementation not started)
---

# [SHIP-1] Unlockable Phased Starship Hulls as Mobile Guild & Player Bases (Non-Flight)

## Problem

Players want multiple unlockable starships (`"fly different ships"`), yet attempting full 6-DoF 3D space dogfighting inside `reone` (an indoor RPG walkmesh engine without space physics, octree asteroid collision, or starfighter netcode) is a multi-month trap. Meanwhile, [mmo_instanced_ebon_hawk_harness.py](file:///g:/DEV_ENV/projects/SwToR_Co-Op_Player2/kotor-coop/tools/mmo_instanced_ebon_hawk_harness.py) already proves `phaseId >= 1_000_000` instancing, collision passthrough, and dynamic guest separation on `ebo_m12aa`.

## Scope & Target Functions

- `kotor-coop/kotor_player2/sandbox.py`: register verified K1/K2 ship/command interior modules as unlockable hull templates (`ship_ebon_hawk` -> `ebo_m12aa`, `ship_corvette` -> `end_m01aa` Endar Spire / Republic deck, `ship_sith_shuttle` -> `lev_m40aa`/`101per` Harbinger/Leviathan bay, `ship_smuggler_yacht` -> K2 yacht/freighter interior).
- `kotor-coop/kotor_player2/sandbox_server.py`: extend `_ship_instance_for()` and `_handle_ship_command()` (`!ship select <hull>`, `!ship invite <player>`, `!ship list`) using deterministic `phaseId >= 1_000_000` allocation per owner/guild plus Galaxy Map (`!travel`), Bank (`!bank`), Workbench (`BenchView`), and docked Companion/Mercenary (`MERC-1`) idle spawns inside the chosen hull.
- **Explicit Out-of-Scope Non-Goal:** 6-DoF manual space flight and multiplayer dogfighting combat remain excluded from `SHIP-1`.

## Design & Contracts

- **Reuses Proven Phase Isolation:** Each unlocked Ship Hull reuses `phaseId >= 1_000_000` + `coopsandbox phase` isolation so 100 players can occupy their own Ebon Hawk, Republic Corvette, or Sith Shuttle concurrently on a single `ebo_m12aa` / hull shard without spawning separate heavy server processes (`MAX_BANK_SLOTS` & RAM friendly).
- Hull unlocks tie cleanly to credits, Faction Rank (`FACTION-1`), or `CRAFT-2` Hyperspace Chassis crafting and persist in `players.json` (`unlocked_ships`, `active_ship_hull`).

## Acceptance Criteria

- Players can unlock multiple verified KotOR I+II ship interiors, switch active flagship via `!ship select <hull>` / Comlink, and board their phased ship seamlessly from any spaceport shuttle or `!ship`.
- Invited `!party` or `!guild` members enter the owner's `phaseId` cleanly while uninvited strangers in adjacent phases stay invisible and non-colliding.
- Ship interiors expose working Galaxy Map travel, Galactic Vault access, Workbench upgrades (`CRAFT-2`), and active companion spawns.

## Negative & Edge-Case Checks

- Boarding an unowned hull fails cleanly with unlock requirement details without granting unauthorized entry.
- Inviting someone who leaves `!party` or `!guild` revokes active phase access cleanly (`phaseId = 0` redirect to spaceport) without leaving trapped guests.
- Missing K2 content (K1-only server mode) filters out K2-only ship hulls automatically via `games_mod` checks (`sandbox.py`).

## Validation

- Pending integration harness extending [mmo_instanced_ebon_hawk_harness.py](file:///g:/DEV_ENV/projects/SwToR_Co-Op_Player2/kotor-coop/tools/mmo_instanced_ebon_hawk_harness.py) across multiple hull templates + unit tests in `tests/test_ship_hulls.py`.
