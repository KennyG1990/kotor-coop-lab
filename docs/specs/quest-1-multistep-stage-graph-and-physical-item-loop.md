---
id: QUEST-1
title: Multi-Step Quest Stage Graph & Physical Stolen-Item Spawn, Pickup & Turn-In Loop
repo: kotor-unscripted
milestone: v0.9.0-dynamic-quests
status: Done
labels: enhancement, quests, gameplay, spec-sheet, repo:kotor-unscripted
source_ref: kotor-coop/kotor_player2/dynamic_quests.py, kotor-coop/kotor_player2/mmo_progression.py, kotor-coop/kotor_player2/mmo_chat_commands.py, kotor-coop/kotor_player2/mmo_director.py
commits: main (2026-12-07)
validation: tests/test_dynamic_quests.py, validation/2026-12-07-dynamic-quests-story-lore-factions-e2e.json (20/20)
---

# [QUEST-1] Multi-Step Quest Stage Graph & Physical Stolen-Item Spawn, Pickup & Turn-In Loop

## Problem

`[REPRODUCED]` Current dynamic quests (`kotor_player2/dynamic_quests.py`, `sandbox_server.py:4479-4714,5878-5943`) are single-step click/kill counters (`salvage_recovery` marks `completed=True` on the first placeable click without giving the player any real inventory item or requiring return to the quest-giver). There is no multi-step state machine supporting chains like *"This guy stole my robe -> thief spawns -> player defeats/confronts thief -> robe spawns/drops -> player picks it up into real engine inventory -> player returns to quest-giver -> server verifies & removes item -> pays rewards & completes quest."*

## Scope & Target Functions

- `kotor-coop/kotor_player2/dynamic_quests.py`: stage graph model (`stages`, `stage_index`, `required_item_tpl`, `quest_item_tag`, `current_stage`, `advance_stage`, `quest_requires_item`, `format_dynamic_quest_journal`), `_reward_item_for(..., exclude=...)` collision guard
- `kotor-coop/kotor_player2/mmo_progression.py`, `mmo_chat_commands.py`, `mmo_director.py`: `_materialize_player_quests_for_zone`, `_advance_dynamic_quest_stage`, `_handle_dynamic_quest_turnin`, `_check_quest_inventory_item` (excluding equipped items so `take_item` matches), `_consume_quest_inventory_item`, `_despawn_dynamic_quest_props`
- `kotor-coop/tests/test_dynamic_quests.py`: unit & daemon stage-transition suite for item gating, collision exclusion, and zero-orphan cleanup

## Design & Contracts

- Represent every dynamic contract as an ordered stage list (`stages[]`, `stage_index`, current `kind` in `talk_npc | defeat_or_confront | loot_pickup | interact_prop | escort | deliver_item | return_turnin`).
- Implement **`stolen_heirloom_recovery`** end-to-end as the reference multi-step item contract:
  - Stage 0 (`defeat_or_confront`): Named thief NPC (`dq_thief_<qid>`) spawns at verified walkable coordinates; player defeats thief in combat OR resolves via Persuade/Credits/Threaten `ModMenuScreen`.
  - Stage 1 (`loot_pickup`): Resolving the thief drops a physical lootable container (`dq_drop_<qid>`) holding the verified non-unique item template (`g_a_clothes05`, etc.); clicking/looting grants the real item into engine inventory (verified via `inventory` query).
  - Stage 2 (`return_turnin`): Player returns and clicks Patron/Broker NPC (or uses `!turnin`); server verifies unequipped possession via `_check_quest_inventory_item`, atomically consumes 1 stack unit via `take_item`, updates native KotOR `journal.gui` (`state=100, completed=True`), despawns temporary thief/container props, and grants XP/Credits/Gear/Reputation/Influence/Alignment. Also exclude `required_item_tpl` from `_reward_item_for` so completion never hands back an identical proof template.

## Acceptance Criteria

- A player can complete `"stolen_heirloom_recovery"` cleanly end-to-end without dev shortcuts: click Quest Broker -> confront/defeat Thief -> pick up real stolen item into C++ inventory -> attempt & pass Patron turn-in -> view Completed Native KotOR Journal (`BTN_SWAPTEXT`) with all `[Done]` stages.

## Negative & Edge-Case Checks

- Attempting turn-in BEFORE looting the stolen item (or while unequipped item is missing) is rejected cleanly without consuming or completing the contract.
- `_check_quest_inventory_item` filters out equipped gear (`not it.get('equipped')`) so `take_item` removal cannot fail on equipped armor/weapons.
- Abandoning (`!abandon`) cleanly removes spawned thief + drop container via `remove_object`, leaving zero orphan objects in live `dumpstate`.

## Validation

- Unit tests in `tests/test_dynamic_quests.py` covering stage state transitions, unequipped inventory checks, bonus-reward vs proof-item non-collision, and zero-orphan `!abandon`.
- Full zero-cheat live hidden-engine verification in `QUEST-3` (`validation/2026-12-07-dynamic-quests-story-lore-factions-e2e.json`, 20/20 passed).
