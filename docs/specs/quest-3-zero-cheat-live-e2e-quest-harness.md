---
id: QUEST-3
title: Zero-Cheat Live Hidden-Engine E2E Verification Harness for Dynamic Quests
repo: kotor-unscripted
milestone: v0.9.0-dynamic-quests
status: Done
labels: qa, quests, testing, spec-sheet, repo:kotor-unscripted
source_ref: kotor-coop/tools/mmo_dynamic_quests_e2e_harness.py, kotor-coop/tools/mmo_origins_and_dynamic_quests_harness.py, kotor-coop/tools/mmo_factions_harness.py, kotor-coop/engine/src/libs/game/coopfree.cpp, kotor-coop/engine/src/libs/game/coopsession.cpp
commits: main (2026-12-07)
validation: validation/2026-12-07-dynamic-quests-story-lore-factions-e2e.json (20/20), mmo_origins_and_dynamic_quests_harness.py (6/6), mmo_factions_harness.py (5/5)
---

# [QUEST-3] Zero-Cheat Live Hidden-Engine E2E Verification Harness for Dynamic Quests

## Problem

`[REPRODUCED]` `tools/mmo_origins_and_dynamic_quests_harness.py:156-158` cheats during verification by directly mutating `mq['corpse_examined'] = True` and `mq['evidence_examined'] = True` in Python memory instead of commanding the live game client to walk to and click the spawned 3D props. None of the multi-step item theft, pickup, inventory verification, or turn-in loops are proven end-to-end without shortcuts.

## Scope & Target Functions

- `kotor-coop/tools/mmo_dynamic_quests_e2e_harness.py`: zero-cheat hidden-engine E2E harness (Taris `tar_m02aa` -> Hidden Bek Base `tar_m11aa` cross-shard transfer, Factions Lore Leads UI, clickable Quest Broker & Thief `ModMenuScreen`, negative turn-in gate, real C++ `inventory`/`take_item`, native Active/Completed Journal `BTN_SWAPTEXT`, `!abandon` zero-orphan check, async AI tick latency, `!story` chronicle)
- `kotor-coop/tools/mmo_origins_and_dynamic_quests_harness.py`: removed direct Python dict mutation cheats; clicks real spawned `dq_corpse_*` / `dq_clue_*` 3D objects via client local IDs, verifies wire-safe live Player2 NPC quest inquiry, captures 1080p Journal PNG, and executes `!verdict`
- `kotor-coop/tools/mmo_factions_harness.py`: live HQ NPC presence & click verification across Jedi Enclave (`danm13`), Hidden Bek Base (`tar_m11aa`), and Sith Academy (`korr_m35aa`)
- `kotor-coop/engine/src/libs/game/coopfree.cpp` & `coopsession.cpp`: fixed C++ multiplayer stand-in replication bug caught during zero-cheat testing (`hostRegisterLegend` registering `_standInSource`, `hostFillLook` golden legend nameplates, `outsideParty` HUD filter limited to real `kFlagPlayer` avatars)

## Design & Contracts

- Run isolated headless dedicated shards + `1920x1080` `engine.exe` client (`visible=False`, ephemeral UDP `!= 27015`, `REONE_COOP_LOOPBACK=1`) driving real player interactions via exact `dumpstate['coop']['objects']` host-to-client local ID mapping (`moveto`, `click <local_id> now`, `coopattack <host_id>`, real container loot pickup, real C++ `inventory`, `ModMenuScreen`, `!travel` cross-shard transfer).
- Visually inspect captured 1080p PNGs for Comlink Lore Leads UI, live Thief + drop + clean HUD (`outsideParty` fixed) + golden 3D nameplate, native Active Journal (Korriban murder mystery), Completed Journal (`BTN_SWAPTEXT` showing `[Done]` stages + Chronicle Notes), Jedi Enclave, and Sith Academy.

## Acceptance Criteria

- Live harnesses pass (`mmo_dynamic_quests_e2e_harness.py` 20/20, `mmo_origins_and_dynamic_quests_harness.py` 6/6 with live Player2, `mmo_factions_harness.py` 5/5) solely via real in-game actions, with `ORPHAN_ENGINE_COUNT == 0` and sanitized report saved to `validation/2026-12-07-dynamic-quests-story-lore-factions-e2e.json`.
- Remaining dynamic quest archetypes beyond the live E2E trio (`stolen_heirloom_recovery`, `murder_investigation`, `faction_induction`) are exercised deterministically in `tests/test_dynamic_quests.py`.

## Negative & Edge-Case Checks

- Zero Python `active_dynamic_quests` dict shortcuts permitted in harnesses; attempting Patron turn-in BEFORE looting stolen item fails cleanly; `!abandon` leaves `still_present=[]` in shard `dumpstate`.
- Retire instant `!join` check verifies `[LORE GATE]` rejection and `affiliations == []`.

## Validation

- `validation/2026-12-07-dynamic-quests-story-lore-factions-e2e.json` (`20/20` passed, `max_server_step_sec_during_ai = 0.25s`, 3 x 1080p PNGs verified).
- `tools/mmo_origins_and_dynamic_quests_harness.py` (`6/6` passed including live Player2 Korriban NPC inquiry + zero-cheat `murder_investigation`, 1080p PNG verified).
- `tools/mmo_factions_harness.py` (`5/5` passed across 3 faction HQs, 2 x 1080p PNGs verified).
