---
id: QUEST-2
title: Expand Dynamic Quests to 12 Mechanically Distinct Multi-Step Archetypes & All 16 Planets
repo: kotor-unscripted
milestone: v0.9.0-dynamic-quests
status: Done
labels: enhancement, quests, content, spec-sheet, repo:kotor-unscripted
source_ref: kotor-coop/kotor_player2/dynamic_quests.py, kotor-coop/kotor_player2/mmo_progression.py, kotor-coop/kotor_player2/mmo_chat_commands.py
commits: main (2026-12-07)
validation: tests/test_dynamic_quests.py (12x16=192 matrix + runtime progression across all 12 archetypes + anti-repeat rotation), validation/2026-12-07-dynamic-quests-story-lore-factions-e2e.json
---

# [QUEST-2] Expand Dynamic Quests to 12 Mechanically Distinct Multi-Step Archetypes & All 16 Planets

## Problem

`[REPRODUCED]` `dynamic_quests.py` only defines `5` archetypes (`cull_hunt`, `bounty_execution`, `salvage_recovery`, `sabotage_sweep`, `murder_investigation`), `generate_board_offers()` hard-locks 1 murder mystery + 2 of 4 field types on every board, and `PLANET_FLAVOR` only covers `9` worlds—omitting `Lehon`, `Mandalore Sector`, `Onderon`, `Peragus`, `Dantooine K2`, `Korriban K2`, and `Malachor V`. Players experience repetitive loops when grinding planet contracts.

## Scope & Target Functions

- `kotor-coop/kotor_player2/dynamic_quests.py`: `QUEST_ARCHETYPES`, `PLANET_FLAVOR`, `PLANET_PATRON_FACTION`, `build_deterministic_quest`, `generate_board_offers`, `generate_on_spot_quest`
- `kotor-coop/kotor_player2/sandbox_server.py`: materializers & interaction handlers for all 12 archetypes + per-player `recent_archetypes` anti-repeat memory
- `kotor-coop/tests/test_dynamic_quests.py`

## Design & Contracts

- Expand `QUEST_ARCHETYPES` to **12 mechanically distinct multi-step contracts** built on `QUEST-1`'s stage graph:
  1. `stolen_heirloom_recovery` (thief -> item drop/pickup -> return item to patron)
  2. `murder_investigation` (corpse click -> evidence click -> interrogate 2 suspects -> verdict/bribe)
  3. `bounty_execution` (informant lead -> defeat fugitive -> collect bounty proof -> return)
  4. `salvage_recovery` (clear hostiles -> loot cargo item -> deliver to patron)
  5. `sabotage_sweep` (slice 2-3 security relays with defender spawns -> report completion)
  6. `cull_hunt` (eliminate hostile creature pack -> loot trophy items -> turn in)
  7. `vip_escort_extraction` (spawn stranded NPC -> escort across waypoints through ambush to landing zone)
  8. `smuggler_courier_run` (pick up sealed parcel -> travel cross-shard to target planet -> hand off)
  9. `hostage_rescue` (defeat guards or slice cage console -> free captive NPC -> return)
  10. `droid_repair_fetch` (inspect disabled droid -> recover spare parts -> install & reactivate droid)
  11. `faction_diplomacy_mediation` (interview two disputing NPCs -> examine claim evidence -> broker peace or favor one side)
  12. `dark_nexus_purification` (locate Force anomaly -> clear guardian wave -> Light cleanse vs Dark siphon choice -> turn in)
- Add `PLANET_FLAVOR` & `PLANET_PATRON_FACTION` entries for all 16 K1+K2 planets.
- Track `recent_archetypes` (window=4) per player so consecutive job-board refreshes prioritize unseen archetypes instead of repeating the same loop.
- Keep LLM strictly bounded to title/briefing/dialogue polish inside verified JSON schemas over locked engine entities, with 100% deterministic offline fallback.

## Acceptance Criteria

- All 12 archetypes build valid multi-step contracts on every single one of the 16 K1+K2 worlds (`192` valid combinations) using verified non-unique item templates (`is_unique_item == False`).
- Job board generation avoids repeating recent archetypes for a player across consecutive offers.

## Negative & Edge-Case Checks

- Generating 12 consecutive board refreshes for a player never repeats identical archetypes back-to-back.
- LLM timeout, HTTP failure, or invalid schema output seamlessly falls back to deterministic templates without breaking stage bindings or NPC names.
- All reward templates across all 12 archetypes pass retail item non-uniqueness checks.

## Validation

- `tests/test_dynamic_quests.py`: verified all `12 archetypes x 16 K1+K2 planets = 192` contract combinations, retail item non-uniqueness (`is_unique_item == False`), `reward_item != required_item_tpl`, `select_next_archetypes` anti-repeat window (`window=4`), and full daemon runtime stage progression across all 12 archetypes.
- Live E2E execution of `stolen_heirloom_recovery`, `murder_investigation`, and `faction_induction` verified in `QUEST-3`.
