---
id: MMO-BUG-8
title: Fix Dynamic Quest Op Typo, Placeable Display Names, Patron Factions & Multi-Player Spawn Isolation
repo: kotor-unscripted
milestone: v0.9.0-alpha-hardening
status: Done
labels: bug, quests, multiplayer, llm, spec-sheet, repo:kotor-unscripted
source_ref: kotor_player2/{mmo_progression.py,mmo_chat_commands.py,mmo_director.py,dynamic_quests.py}
commits: main (Wave 13 headless bug hunt)
validation: PASS — `pytest tests` (2078 passed), live `tools/mmo_bughunt_config_pvp_dq_live_check.py` (9/9 PASS) & live `tools/mmo_origins_and_dynamic_quests_harness.py` (6/6 PASS)
---

# [MMO-BUG-8] Fix Dynamic Quest Op Typo, Placeable Display Names, Patron Factions & Multi-Player Spawn Isolation

## Problem

`[REPRODUCED]` Live and unit-level scrutiny of the MMO dynamic quest pipeline uncovered six distinct defects:
1. `_complete_dynamic_quest` (`mmo_progression.py:1022`) called `self._sandbox_op('set_align', ...)` instead of C++ `'set_alignment'`, causing alignment deltas on quest verdicts/bribes to silently raise and drop.
2. `_materialize_player_quests_for_zone` passed an extra `'0'` / `'1'` argument before the display name in all 4 `spawn_placeable` calls, corrupting live KotOR object titles (e.g. `"0 Encrypted Evidence Case"`, `"1 Hostile Relay #1"`).
3. `dynamic_quests.PLANET_PATRON_FACTION` referenced nonexistent `'bounty_guild'` on Tatooine and Nar Shaddaa, causing quest reputation rewards on those planets to be silently skipped (`fid not in FACTION_BY_ID`).
4. `dq_spawns` stored zero owner/party metadata and two players accepting the same `board_offers[i]` collided on `qid`, allowing unpartied strangers to click/complete/despawn another player's quest props and bounties.
5. `looks_like_quest_inquiry` triggered on any chat containing `?`, letting casual player chat (`"ready?"`, `"where are you?"`) fire Quest Broker NPC/LLM replies.
6. `_assign_or_turn_in_bounty` (`mmo_progression.py:1244-1249`) overwrote earned `composed_title` / `rank` strings when finishing a starter bounty.

## Scope & Target Functions

- `kotor_player2/mmo_progression.py`: `_materialize_player_quests_for_zone`, `_accept_dynamic_quest`, `_complete_dynamic_quest`, `_assign_or_turn_in_bounty`
- `kotor_player2/mmo_chat_commands.py`: `_resolve_dq_click_target`, `_poll_interactions`
- `kotor_player2/mmo_director.py`: `_update_combat_and_spawns` (`dq_spawns` bounty kill monitor)
- `kotor_player2/dynamic_quests.py`: `PLANET_PATRON_FACTION`, `_QUESTION_HINTS`, `looks_like_quest_inquiry`, `_default_faction_for_planet`
- `tests/test_mmo_bughunt_wave13.py`

## Design & Contracts

- Replace `'set_align'` with `'set_alignment'` and sync `self._synced_align[pname]`.
- Remove extra `'0'` / `'1'` argument from all 4 `spawn_placeable` calls so KotOR names render cleanly.
- Map Tatooine to `'hunters_lodge'` and Nar Shaddaa to `'the_exchange'` (both valid `FACTION_BY_ID` keys).
- Track `owner` and `party_id` on every `dq_spawns` entry, clone colliding `board_offers` `qid`s via `uuid` while tracking `offer_id`, reject non-party bystander clicks with `[CONTRACT] That objective belongs to <owner>.`, and allow Strike Party members to assist.
- Require explicit quest intent phrases in `looks_like_quest_inquiry` rather than bare `?`.
- Preserve `prec['composed_title']` during starter bounty completion.

## Acceptance Criteria

- Two players on the same shard accept identical board offers cleanly into distinct journals/spawns without hijacking each other's props or bounties.
- Dynamic quest placeables display clean names (`Murdered Courier (Corpse)`, `Hostile Relay #1`), Tatooine/Nar Shaddaa contracts award valid faction rep, and quest bribery updates live C++ guest alignment.

## Negative & Edge-Case Checks

- Unpartied `Bystander` clicking Player A's `dq_corpse_*` receives the ownership warning and does NOT flip `corpse_examined`.
- Casual `"ready?"` and `"where are you?"` messages produce zero NPC spam.
- Repeating `!_accept` on the same active `offer_id` is still rejected cleanly.

## Validation

- `$env:NO_PROXY = '127.0.0.1,localhost'; python -m pytest tests/test_mmo_bughunt_wave13.py tests/test_dynamic_quests_and_origins.py -q`
- Live 2-client headless E2E `tools/mmo_bughunt_config_pvp_dq_live_check.py`.
