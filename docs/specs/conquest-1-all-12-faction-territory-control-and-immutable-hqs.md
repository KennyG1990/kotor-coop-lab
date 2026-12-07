---
id: CONQUEST-1
title: 12-Faction Open-Galaxy Territory Control, Control Beacons & Immutable Faction HQs
repo: kotor-unscripted
milestone: v0.10.0-conquest-and-ailive
status: Done
labels: enhancement, conquest, factions, world, spec-sheet, repo:kotor-unscripted
source_ref: kotor-coop/kotor_player2/conquest.py, kotor-coop/kotor_player2/factions.py, kotor-coop/kotor_player2/sandbox.py, kotor-coop/kotor_player2/sandbox_cluster.py, kotor-coop/kotor_player2/sandbox_server.py, kotor-coop/kotor_player2/mmo_director.py, kotor-coop/kotor_player2/mmo_chat_commands.py, kotor-coop/kotor_player2/mmo_comlink.py
commits: Implemented on main (CONQUEST-1 + FACTION-3 spec)
validation: tests/test_conquest.py + tests/test_sandbox_server.py + tools/mmo_conquest_headless_harness.py (10/10 PASS, 1920x1080 UI PNGs verified, validation/2026-12-07-conquest-1-headless-e2e.json)
---

# [CONQUEST-1] 12-Faction Open-Galaxy Territory Control, Control Beacons & Immutable Faction HQs

## Problem

Planetary and zone sovereignty does not yet exist across KotOR Unscripted's shared galaxy shards: planets never change hands, players cannot spread their faction's banner and reputation onto other worlds, and capping conquest to a 3-superpower subset would lock 9 of the 12 joinable factions out of galactic competition—while naive unrestricted capture could let dominant groups wipe out another player's home HQ or trigger permanent combat-stat snowballs on small 4-32 player servers.

## Scope & Target Functions

- `kotor-coop/kotor_player2/conquest.py` (new module): `ConquestManager`, `ImmutableHqSpec`, `TerritoryState`, Control Beacon tug-of-war state machine, anti-overextension upkeep formula, Last-Stand Underdog Surge
- `kotor-coop/kotor_player2/factions.py` & `sandbox.py`: expose all 12 joinable `FACTIONS` as valid territory contenders + register every faction's immutable sanctuary HQ
- `kotor-coop/kotor_player2/sandbox_cluster.py`: cluster-wide atomic persistence in `conquest.json` alongside `players.json`
- `kotor-coop/kotor_player2/mmo_director.py` & `mmo_chat_commands.py`: physical Control Beacon spawning (`interact_register`), beacon click contestation, and kill/escort/sabotage war-score attribution

## Design & Contracts

- **All 12 Joinable Factions Contest Territory Anywhere:** Any of the 12 joinable factions in `factions.py` (`jedi_order`, `sith_academy`, `hidden_beks`, `black_vulkars`, `the_exchange`, `hunters_lodge`, `czerka_corp`, `sand_people`, `wookiee_resistance`, `genoharadan`, `republic_fleet`, `mandalorians`) can push influence and capture contested hunting/frontier zones on **any planet** across K1+K2 (`Taris`, `Dantooine`, `Tatooine`, `Kashyyyk`, `Manaan`, `Korriban`, `Lehon`, `Dxun`, `Onderon`, `Telos`, `Nar Shaddaa`, etc.) to spread their faction's name and reputation galaxy-wide.
- **All 12 Faction HQs Are Permanently Immutable Sanctuaries:** Every joinable faction's HQ (`danm13` Jedi Order, `korr_m35aa` Sith Academy, `tar_m11aa` Hidden Beks, `tar_m10aa` Black Vulkars, `tar_m08aa` The Exchange, `tat_m17ad`/`301nar` Hunters' Lodge, `tat_m17ag` Czerka Corp, `tat_m20aa` Sand People, `kas_m23aa` Wookiee Resistance, `manm26ab` GenoHaradan, `manm26ae` Republic Fleet, `liv_m99aa`/`402dxn` Mandalorians) can NEVER be captured or eliminated, guaranteeing zero player-faction lockout for Trials, Inductions, trainers, or safe loops.
- **Anti-Deadlock 2-Slot Beacon Tug-of-War (`20-30 min` Skirmish + `2h` Stabilization Lock):** Each contested zone spawns clickable Control Beacons operating a **Holder vs. Active Leading Challenger** tug-of-war (any of the 12 factions can claim Challenger status by contributing top beacon pressure), flipping sovereignty once capture reaches `100%` (~20-30 min tactical window) and engaging a 2-hour Post-Capture Stabilization Lock to prevent constant whiplash.
- **Zero Combat-Stat Snowball + Anti-Overextension Upkeep:** Holding more territory grants zero global combat HP/DMG buffs; instead, holding `>= 3` territories scales garrison decay/vulnerability steeply, while any faction at `0` held territories receives an automatic **Last Stand Underdog Surge** (faster beacon capture rate, bonus XP/War Bonds, and priority Strategic Council counter-offensives).

## Acceptance Criteria

- Any of the 12 factions can contest, capture, and lose non-HQ territories on any planet (cross-planet spread, e.g., Hidden Beks claiming Tatooine Dune Sea or Mandalorian Clans claiming Manaan Rift), persisted cleanly across cluster restarts in `conquest.json`.
- Zero joinable faction can ever lose its immutable HQ sanctuary or become unjoinable/eliminated.
- Beacons prevent 12-way fractional stagnation via Holder-vs-Challenger pressure and apply Underdog Surge + overextension vulnerability deterministically without granting raw PvP combat stat buffs.

## Negative & Edge-Case Checks

- Direct API or beacon capture attempts targeting any of the 12 `hq_zone` maps (in either `k1` or `combined` mode) are rejected deterministically (`hq_immutable_sanctuary`).
- Beacon progress during an active 2-hour Stabilization Lock is blocked cleanly with remaining lock duration surfaced.
- Unaligned/no-faction clicks on a Control Beacon prompt players to complete a Faction HQ Lore Induction (`FACTION-2`) rather than assigning `freelancer` ownership.

## Validation

- Unit, concurrency, and integration suite (`tests/test_conquest.py`, `tests/test_factions.py`, `tests/test_sandbox_server.py`) verified all 12 factions contesting cross-planet zones across K1+K2, HQ immutability under `k1` and `combined` modes, 12-way Holder-vs-Leading-Challenger anti-deadlock pressure resolution, non-reentrant `threading.Lock()` / 12-thread stress safety, `ModMenuSpec` validation, and crash-safe `.bak` recovery.
- Live multi-shard hidden-engine headless E2E harness (`tools/mmo_conquest_headless_harness.py`, `validation/2026-12-07-conquest-1-headless-e2e.json`) verified 10/10 checks across `tar_m02aa`, `tar_m11aa`, and `tar_m03aa` with two concurrent 1920x1080 clients (`ORPHAN_ENGINE_COUNT=0`) and visually inspected 1080p renders (`conquest-beacon-unaligned.png`, `conquest-galaxy-warmap.png`, `conquest-beacon-captured.png`).
