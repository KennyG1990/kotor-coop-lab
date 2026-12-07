---
id: FACTION-3
title: Faction Career Lifecycle, 6 Doctrine Loops, Officer Authority & Censure
repo: kotor-unscripted
milestone: v0.10.0-conquest-and-ailive
status: Done
labels: enhancement, factions, gameplay, quests, spec-sheet, repo:kotor-unscripted
source_ref: kotor-coop/kotor_player2/factions.py, kotor-coop/kotor_player2/dynamic_quests.py, kotor-coop/kotor_player2/conquest.py
commits: Implemented on main (DIEGETIC-1 + CONQUEST-2/3 + FACTION-3 wave)
validation: tests/test_factions.py + pytest tests (2105/2105) + tools/mmo_conquest_full_e2e_harness.py (7/7, conquest-beacon-officer-warrant.png 1920x1080 verified, validation/2026-12-07-conquest-2-3-faction-3-diegetic-e2e.json)
---

# [FACTION-3] Faction Career Lifecycle, 6 Doctrine Loops, Officer Authority & Censure

## Problem

Joining a faction through lore induction (`FACTION-2`) currently dead-ends once a player reaches maximum numerical rank: all 12 joinable factions lack a structured multi-stage career progression, canonical doctrine-specific gameplay loops that differentiate a Jedi Padawan from an Exchange Syndic or Sand People Nomad, repeatable endgame prestige/patronage responsibilities, and disciplinary censure/expulsion consequences when a member betrays faction tenets. Without asymmetric career mechanics, faction membership risks collapsing into interchangeable kill-counter grinding across identical skins.

## Scope & Target Functions

- `kotor-coop/kotor_player2/factions.py`: define `FactionCareerStage`, `FactionDoctrineSpec` (6 canonical doctrines mapped across all 12 factions), `FactionTenureProfile`, officer warrant permissions, betrayal/censure strike ledger, and repeatable `Prestige Chapter` progression past max rank
- `kotor-coop/kotor_player2/dynamic_quests.py`: bind deterministic quest archetype weights, non-combat resolutions (negotiation, trade ledger, hunt-the-mark, stealth extraction, Trial adjudication, clan rite), and Player2/OpenRouter voiced briefings to each member's current career stage and faction doctrine
- `kotor-coop/kotor_player2/conquest.py` & `sandbox_cluster.py`: award cross-planet conquest duty multipliers, Officer rally/fortify authorizations, and cross-shard tenure/censure persistence in `players.json` and `conquest.json`

## Design & Contracts

- **5-Stage Faction Career Lifecycle (Infinite Endgame Loop Without Max-Rank Cliff):**
  - `Stage 1 — Aspirant`: Pre-induction probation under HQ Lead supervision via lore trial (`FACTION-2`).
  - `Stage 2 — Initiate`: Active member receiving Doctrine-specific field dispatches, starter quartermaster access, and HQ fast-travel sanctuary binding.
  - `Stage 3 — Operative`: Unlocks cross-planet Conquest beacon operation (`CONQUEST-1`), faction signature perks, and dual-objective operational chains.
  - `Stage 4 — Officer / Master`: Unlocks Field Warrants (sponsoring Aspirant trials, declaring Beacon Rally Windows, authorizing Supply Drops, and filing formal Censure Petitions).
  - `Stage 5 — Exemplar / Elder (Infinite Prestige Chapters)`: Beyond Rank 5, reputation rolls into infinite numbered Prestige Chapters (e.g., *Grandmaster Circle III*, *Mandalore Chosen IV*) granting rotating War Council seat voting (`CONQUEST-2`), Apprentice/Retainer mentorship bonuses, and cosmetic banners/titles—never unbounded PvP combat stat inflation.
- **6 Canonical Doctrine Loops Across All 12 Joinable Factions:**
  - `doctrine_order_stewardship` (`jedi_order`, `republic_fleet`): diplomacy mediation, prisoner escort, plague/pirate relief, Code restraint bonuses for non-lethal/defensive resolutions.
  - `doctrine_sith_supremacy` (`sith_academy`): ruthless Trial duels, holocron extraction, rival suppression, betrayal/ambition politics inside Korriban & warfronts.
  - `doctrine_underworld_racket` (`the_exchange`, `black_vulkars`, `hidden_beks`): swoop turf protection, smuggling escrow runs, turf extortion vs neighborhood defense contracts.
  - `doctrine_corporate_cartel` (`czerka_corp`): resource extraction claims, hostile-wilds surveyor escorts, tariff enforcement, high-margin cargo manifests.
  - `doctrine_apex_hunt_clan` (`mandalorians`, `hunters_lodge`): high-value bounty marks, honorable single-target quarry trophies, war-beast culling (`Terentatek`, `Krayt`), trophy wall turn-ins.
  - `doctrine_homeland_mysticism` (`sand_people`, `wookiee_resistance`, `genoharadan`): ancestral relic recovery, sacred-ground poacher eviction, covert shadow-cell elimination, and elder riddle trials.
- **Treachery, Censure & Excommunication (`betrayal_strikes`):**
  - Attacking allied faction members in sanctuary/shared duty, sabotaging own-faction Control Beacons, or failing oath-bound Doctrine constraints increments deterministic `censure_strikes`.
  - Reaching censure threshold strips Officer warrants (`Probation`), routes atonement penance tasks through HQ Elders/Masters, or triggers formal **Excommunication** (cooldown before re-induction trial).

## Acceptance Criteria

- Every one of the 12 joinable factions maps deterministically to a canonical Doctrine Loop and 5-stage career progression table exposed in `factions.py` and the Comlink Career view.
- Reaching Rank 5 transitions cleanly into numbered repeatable `Prestige Chapter` progression with zero rank-cap dead ends and zero unbounded combat stat scaling.
- `dynamic_quests.py` tailors contract templates, constraints, and LLM briefing context by `(faction_id, career_stage, doctrine_id, held_territories)` so different factions receive distinct lore-faithful missions without LLM hallucination of rewards.
- Officer warrants and Censure/Excommunication state persist atomically in `players.json` across shard hops and restarts.

## Negative & Edge-Case Checks

- Direct `!join <faction>` chat shortcuts remain disabled; entering Stage 2 requires passing the faction's `FactionInductionSpec` lore trial (`FACTION-2`).
- Players under active `Probation` or `Excommunicated` censure cannot invoke Officer Rally Warrants, sponsor Aspirants, or flip faction Control Beacons until completing penance or cooldown expiry.
- Zero-combat doctrine options (`diplomacy`, `smuggling_escrow`, `survey_escort`) validate non-kill completion criteria deterministically without awarding duplicate XP/rep exploits.

## Validation

- Unit & simulation suite (`tests/test_factions.py`, `tests/test_dynamic_quests.py`) covering all 12 factions x 5 career stages, Prestige Chapter rollover, 6 doctrine quest weights, Officer warrant gating, and Censure/Excommunication recovery.
- Live headless Player2 verification proving two contrasting factions (e.g., `jedi_order` vs `the_exchange`) receive distinct voiced doctrine contracts in the same contested zone with strict server-authoritative reward/state parity.
