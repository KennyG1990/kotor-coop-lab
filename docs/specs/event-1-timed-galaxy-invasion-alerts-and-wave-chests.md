---
id: EVENT-1
title: Timed Galaxy Invasion Alerts, Multi-Wave Defense Events, and Shared Reward Chests
repo: kotor-coop
milestone: v0.9.0-mmo-pillars
status: Todo
labels: enhancement, world, multiplayer
source_ref: kotor-coop/kotor_player2/{sandbox_cluster.py,sandbox_server.py,flashpoint.py}
commits: pending
validation: pending (Todo spec sheet; implementation not started)
---

# [EVENT-1] Timed Galaxy Invasion Alerts, Multi-Wave Defense Events, and Shared Reward Chests

## Problem

Wilds and frontier camps (`CAMP_BLUEPRINTS_BY_ZONE` in [sandbox_server.py](file:///g:/DEV_ENV/projects/SwToR_Co-Op_Player2/kotor-coop/kotor_player2/sandbox_server.py#L211)) sit passively until players walk into tether radius. Without scheduled realm-wide public events, casual solo grinders rarely cross paths or experience spontaneous co-op group defense moments outside scheduled raids.

## Scope & Target Functions

- `kotor-coop/kotor_player2/sandbox_cluster.py`: schedule periodic `[ALERT]` invasions every `event_interval_sec` (default `2700s` / `45m`, configurable in `SandboxServerConfig` + RCON `trigger_event [zone]`) across active populated shards (`manm26aa` -> `manm27aa` / `danm14aa` / `tat_m18aa` / `korr_m36aa` / `303nar` / `401dxn`).
- `kotor-coop/kotor_player2/sandbox_server.py`: implement `InvasionEventState` driving `2m` countdown announcement -> `2–3` lieutenant waves scaled to active shard player count (up to cap) -> Event Commander + shared timed reward cache (`PLC_METAL_CASE`, dropping `CRAFT-1` Salvage Cores, credits, and faction standing).

## Design & Contracts

- **Safe-Zone & Story-Off Isolation:** Invasions spawn **only** inside non-sanctuary outdoor frontier/contested coordinates (never inside spaceport interior spawn pads or player strongholds/ships), keeping newly arriving or AFK guests safe (`hero` arrival clearance `>= 25m` from spawn point).
- **Participation Eligibility Without Kill-Stealing:** Any player dealing damage, healing an engaged ally, or soaking boss/commander abilities inside the event radius during waves unlocks the shared timed victory cache (`180s` claim window) and XP/rep reward—eliminating ninja-looting and encouraging pickup teamwork.
- RCON exposes `event status` and `event start <zone>` so server admins/harnesses can trigger events deterministically during testing.

## Acceptance Criteria

- Scheduled or RCON-triggered Galaxy Invasion broadcasts cross-shard countdown `[ALERT]`, spawns multi-wave hostiles at verified frontier walkmesh coordinates, scales wave HP by `enemy_hp_multiplier`, and awards shared Salvage Cores + rep on Commander defeat.
- Unresolved invasions expire cleanly after `600s` and despawn leftover event mobs/props so shards never accumulate orphaned NPCs.

## Negative & Edge-Case Checks

- Multiple invasion timers never stack overlapping waves on the same shard simultaneously (`active_event` lock).
- Players standing AFK in a distant cantina or hub spawn never draw event aggro or loot rewards without participation.
- Server restart or zero-player shard idle cleanup clears event props cleanly.

## Validation

- Pending unit + state-machine tests in `tests/test_galaxy_invasions.py` + live hidden-game RCON `event start` verification confirming wave spawn, Commander defeat, chest claim, and timeout cleanup with `ORPHAN_ENGINE_COUNT=0`.
