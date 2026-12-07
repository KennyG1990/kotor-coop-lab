---
id: FACTION-2
title: Retire Instant Chat Faction Joins & Replace With Multi-Step Lore Induction Quests at HQ Leaders
repo: kotor-unscripted
milestone: v0.9.0-mmo-pillars
status: Done
labels: enhancement, factions, lore, quests, spec-sheet, repo:kotor-unscripted
source_ref: kotor-coop/kotor_player2/factions.py, kotor-coop/kotor_player2/dynamic_quests.py, kotor-coop/kotor_player2/mmo_progression.py, kotor-coop/kotor_player2/mmo_comlink.py, kotor-coop/kotor_player2/mmo_chat_commands.py
commits: main (2026-12-07)
validation: tests/test_factions.py, tests/test_dynamic_quests.py, tools/mmo_factions_harness.py (5/5), validation/2026-12-07-dynamic-quests-story-lore-factions-e2e.json (20/20)
---

# [FACTION-2] Retire Instant Chat Faction Joins & Replace With Multi-Step Lore Induction Quests at HQ Leaders

## Problem

Instant chat commands (`!join mandalorians`, `!jedi`, `!sith`) previously inducted players directly into galaxy factions from anywhere in the universe without travelling to a faction HQ, speaking to lore leadership, or completing any initiation trial or code challenge—breaking Star Wars KotOR roleplay immersion and bypassing `FACTION-1` reputation commitment.

## Scope & Target Functions

- `kotor-coop/kotor_player2/factions.py`: `FactionInductionSpec`, `FACTION_INDUCTIONS` across all 12 factions (including Jedi Order & Sith Academy `requires_code_trial=True` plus K1/K2 challenger templates & proof item templates), `induction_for_faction`, `format_faction_lore_lead`
- `kotor-coop/kotor_player2/dynamic_quests.py`: `build_faction_induction_quest` integrating with the `QUEST-1` multi-step stage graph (`defeat_or_confront` challenger -> `loot_pickup` physical proof item -> `return_turnin` to HQ Leader)
- `kotor-coop/kotor_player2/mmo_progression.py`: enforce `[LORE GATE]` in `_join_faction(..., via_hq_leader=False)`, wire clickable HQ Leader `ModMenuScreen` initiation & proof turn-in, and forge Nemeses upon `!leave`
- `kotor-coop/kotor_player2/mmo_comlink.py` & `mmo_chat_commands.py`: replace instant `!join` tips with paginated Faction HQ Lore Leads (`open_faction_leads_menu`), active induction progress, and exact `hqnpc_` click dispatch

## Design & Contracts

- Calling `!join`, `!jedi`, or `!sith` NEVER grants membership directly; it emits a `[LORE GATE]` message pointing to the exact HQ planet, zone, and Leader NPC (or active trial hint).
- Visiting the faction's HQ shard (`via_hq_leader=True` only) and speaking with / clicking the HQ Leader opens a clickable KotOR `ModMenuScreen` offering initiation (and for Force orders, Jedi Code / Sith Code lore-trial questions) which starts a real `faction_induction` multi-step quest.
- Defeating the spawned faction challenger drops a physical proof token into world loot; picking it up into C++ inventory and returning to the HQ Leader consumes 1 proof unit (`take_item`), grants affiliation + starting reputation + first rank perk, and records the induction deed in `StoryDirector`.

## Acceptance Criteria

- All 12 `FACTIONS` have valid `FactionInductionSpec` definitions with real K1/K2 templates, non-colliding bonus rewards, and lore-consistent HQ Leaders.
- Hidden-engine client clicks Gadon Thek in Hidden Bek Base (`tar_m11aa`), defeats Redros / collects swoop transponder proof into live C++ inventory, completes turn-in via Leader menu, and receives `hidden_beks` affiliation + `205` reputation + Rank 1 perk.

## Negative & Edge-Case Checks

- Direct `!join sith`, `!join mandalorians`, `!jedi`, and `!sith` fail with `[LORE GATE]` and zero affiliation mutation.
- Non-leader HQ NPCs (`quartermaster`, `vendor`) cannot authorize `start_induction` even if an LLM proposes it (`PDVA` rejection).
- Attempting proof turn-in without holding the unequipped proof item fails cleanly without granting affiliation.

## Validation

- `tests/test_factions.py` & `tests/test_dynamic_quests.py`: all 12 induction specs, lore-gate refusal, Force Code trial, and proof-item exclusion verified.
- Live E2E (`tools/mmo_factions_harness.py` 5/5 across `danm13`/`tar_m11aa`/`korr_m35aa` + `tools/mmo_dynamic_quests_e2e_harness.py` 20/20 `hidden_beks` proof stack `1 -> 2 -> 1`).
