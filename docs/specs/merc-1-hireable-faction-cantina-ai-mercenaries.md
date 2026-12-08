---
id: MERC-1
title: Hireable Faction & Cantina AI Mercenaries With Guild Wars 4-Slot Human-Priority Cap
repo: kotor-unscripted
milestone: v0.9.0-mmo-pillars
status: Done
labels: enhancement, companions, balance, spec-sheet, repo:kotor-unscripted
source_ref: kotor-coop/kotor_player2/{mmo_mercenaries.py,mmo_chat_commands.py,mmo_comlink.py,mmo_director.py,mmo_transit.py,sandbox_server.py}, kotor-coop/tests/test_mercenary_squads.py
commits: main (Wave 2: ARCH-2, NET-5, MERC-1, EVENT-1, BOUNTY-1 & AAR Bug Sweep)
validation: validation/2026-12-08-arch2-net5-merc1-event1-bounty1-e2e.json (all_passed=True, orphans=0; live E2E merc1_live healed_ok=True, auto_evict_to_2_on_party_accept=True, clean_dismiss=True), pytest tests/test_mercenary_squads.py + full pytest (2161 passed, 0 warnings)
---

# [MERC-1] Hireable Faction & Cantina AI Mercenaries With Guild Wars 4-Slot Human-Priority Cap

## Problem

On low-population shards or off-hours, solo and duo players cannot clear 4-player Flashpoints (`fp_enclave`) or World Bosses and log off. Conversely, letting one Sith Lord stack 6 extra NPC companions plus real friends breaks PvP fairness, spikes shard tick times (`kDedicatedMaxPlayers = 16`), and bloats combat queues (`kMaxPartyEntries = 16`).

## Scope & Target Functions

- `kotor-coop/kotor_player2/sandbox_server.py` & `factions.py`: add `!hire <role|faction_npc>` / `!dismiss [slot|all]` and Comlink Squad Roster (`coopsandbox spawn` / `party set`), enforcing strict **4-Slot Shared Party Cap** (`Human Members + Active Hired AI <= 4`) and hourly credit contract upkeep.
- `kotor-coop-player2/src/libs/game/coopgame.cpp` (`cooplegend` / deterministic C++ KotOR2 combat scripts): spawn role-typed followers (`Tank`, `Healer`, `Ranged DPS`, `Sith Acolyte`, `Jedi Sentinel`, `Czerka Heavy`, `Mandalorian Vindicator`, `Ithorian Medic`) with prerequisite-legal `quickCharacterForAutomation` templates (`g_a_class4001..6001` / `g_w_*`).
- **0-Joule Combat Rule:** Hired mercenaries run 100% on deterministic C++ combat AI (`0 ms` LLM latency, `0` Player2/OpenRouter budget cost).

## Design & Contracts

- **Guild Wars 1-Style Human Slot Priority:** Solo player = up to `3` AI mercenaries (`1 + 3 = 4`); 2-player party = up to `2` AI mercenaries (`2 + 2 = 4`); 4-player party = `0` mercenaries. Whenever a human joins `!party accept` or Ops group size exceeds `4`, the newest hired AI mercenary automatically steps down slot-for-slot.
- **Faction & Alignment Gating (`FACTION-1`):** Faction specialists require Rank 1–2 (`>= 100` standing in `korr_m35aa` Sith Academy, `manm26ae` Republic Fleet, `danm13` Jedi Enclave, `tat_m17ad` Bounty Guild, etc.) and respect `FactionSpec.rivals` exclusions, while generic cantina mercs cost credits without faction standing.
- Mercenaries dismiss cleanly on contract timer expiration without credit auto-pay, on party leader logout, or when zone cap approaches `kDedicatedMaxPlayers`.

## Acceptance Criteria

- Solo players can hire up to 3 role-balanced mercenaries from cantinas or allied faction HQs, enter `fp_enclave` / hunting zones, and have Tank/Healer AI engage/heal alongside them cleanly at `0` LLM cost.
- Joining a 2nd/3rd/4th real human player to `!party` automatically despawns excess AI mercenaries slot-for-slot so human teams never stack extra bodies above 4.
- Mercenaries require ongoing credit upkeep and desert/dismiss cleanly if wallet/vault runs dry or opposite-faction rivals conflict (`FACTION-1`).

## Negative & Edge-Case Checks

- Attempting `!hire` when `Humans + AI == 4`, inside a PvP-locked arena if capped, with insufficient credits, or from an enemy faction (`FACTION-1`) fails cleanly with reason text.
- Unhandled AI disconnects or server shard shutdowns never orphan persistent ghost followers (`coopsandbox despawn` on owner disconnect/eviction).

## Validation

- **Unit & Regression Tests:** Covered in `tests/test_mercenary_squads.py` and full suite (`2161 passed, 0 failed, 0 warnings`).
- **Live Hidden-Engine E2E (`validation/2026-12-08-arch2-net5-merc1-event1-bounty1-e2e.json`):** `merc1_live` hired 3 mercenaries (`tank`, `healer`, `ranged`) live, verified deterministic `sethp` healer triage pulse after wounding leader to `20 HP`, verified automatic human-priority eviction from `3` down to `2` mercs when a 2nd human (`WingMate`) accepted `!party`, and confirmed clean `!dismiss all` despawn (`orphan_engine_count = 0`).
