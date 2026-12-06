---
id: QUEST-1
title: Multi-Step Quest Stage Graph & Physical Stolen-Item Spawn, Pickup & Turn-In Loop
repo: kotor-coop-lab
milestone: v0.9.0-dynamic-quests
status: Todo
labels: enhancement, quests, gameplay, spec-sheet, repo:kotor-coop-lab
source_ref: kotor-coop/kotor_player2/dynamic_quests.py & sandbox_server.py:4479-4714,5878-5943
commits: Pending implementation
validation: Pending unit tests in `tests/test_dynamic_quests.py` and zero-cheat E2E run in `QUEST-3`
---

# [QUEST-1] Multi-Step Quest Stage Graph & Physical Stolen-Item Spawn, Pickup & Turn-In Loop

## Problem

`[REPRODUCED]` Current dynamic quests (`kotor_player2/dynamic_quests.py`, `sandbox_server.py:4479-4714,5878-5943`) are single-step click/kill counters (`salvage_recovery` marks `completed=True` on the first placeable click without giving the player any real inventory item or requiring return to the quest-giver). There is no multi-step state machine supporting chains like *"This guy stole my robe -> thief spawns -> player defeats/confronts thief -> robe spawns/drops -> player picks it up into real engine inventory -> player returns to quest-giver -> server verifies & removes item -> pays rewards & completes quest."*

## Scope & Target Functions

- `kotor-coop/kotor_player2/dynamic_quests.py`: stage graph model (`stages`, `stage_index`, `required_item_tpl`, `quest_item_tag`, `format_dynamic_quest_journal`)
- `kotor-coop/kotor_player2/sandbox_server.py`: `_materialize_player_quests_for_zone`, `_advance_dynamic_quest_stage`, `_handle_dynamic_quest_turnin`, `_handle_interact`, `_check_quest_inventory_item`, `_despawn_dynamic_quest_props`
- `kotor-coop/tests/test_dynamic_quests.py`: new unit suite for stage transitions, item gating, and cleanup

## Design & Contracts

- Represent every dynamic contract as an ordered stage list (`stages[]`, `stage_index`, current `stage_kind` in `talk_npc | defeat_or_confront | loot_pickup | interact_prop | escort | deliver_item | return_turnin`).
- Implement **`stolen_heirloom_recovery`** end-to-end as the reference multi-step item contract:
  - Stage 0 (`accept`): Patron NPC (e.g. robbed Jedi/noble/merchant) spawns in landing zone with clickable quest dialog naming the stolen item (e.g. `g_a_jedirobe01`, `g_a_clothes05`, heirloom blade, encrypted datapad).
  - Stage 1 (`defeat_or_confront`): Named thief NPC (`dq_thief_<qid>`) spawns at verified walkable coordinates; player defeats thief in combat OR uses Persuade/Credits option via clickable `ModMenuScreen`.
  - Stage 2 (`loot_pickup`): Resolving the thief spawns/drops the physical lootable container/bag (`dq_drop_<qid>`) containing the retail item template; clicking/looting grants the real item into the player's engine inventory (verified via engine inventory query, never a Python boolean flag).
  - Stage 3 (`return_turnin`): Player returns and clicks the patron NPC; server verifies the exact item exists in the player's live inventory, atomically removes it with `take_item`, updates native KotOR `journal.gui` to `state=100, completed=True`, despawns temporary thief/container props, and awards XP/Credits/Gear/Reputation/Influence/Alignment.

## Acceptance Criteria

- A player can play `"stolen_heirloom_recovery"` cleanly without chat commands or dev shortcuts: talk to NPC -> track & defeat thief -> pick up real robe/item into inventory -> return robe to NPC -> receive rewards and see completed native Journal `[J]`.

## Negative & Edge-Case Checks

- Attempting turn-in with the Patron BEFORE looting the robe (or after banking/selling/dropping it) is rejected cleanly (`"You haven't recovered <item> yet."`) and keeps the quest in Stage 2/3.
- If the thief dies while the player is incapacitated or across a shard reload, `_materialize_player_quests_for_zone` restores Stage 2's lootable container cleanly on re-entry.
- Abandoning (`!abandon`) cleanly removes spawned thief + drop container via `remove_object` with zero orphan props left in the zone.

## Validation

- Unit tests in `tests/test_dynamic_quests.py` covering stage state transitions, inventory verification, turn-in rejection, and cleanup.
- Full live hidden-engine verification via `QUEST-3` (`tools/mmo_dynamic_quests_e2e_harness.py`).
