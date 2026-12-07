---
id: AILIVE-3
title: Living Galaxy 4X Strategic Councils, Probabilistic Roll & Comlink Influence Book (x4_AiLive Architecture)
repo: kotor-unscripted
milestone: v0.10.0-conquest-and-ailive
status: Done
labels: enhancement, llm, conquest, ai, spec-sheet, repo:kotor-unscripted
source_ref: kotor-coop/kotor_player2/ailive_councils.py, kotor-coop/kotor_player2/conquest.py, kotor-coop/kotor_player2/sandbox_cluster.py, kotor-coop/kotor_player2/sandbox_server.py, kotor-coop/kotor_player2/mmo_economy.py, kotor-coop/kotor_player2/mmo_comlink.py, kotor-coop/kotor_player2/launcher_app.py, kotor-coop/kotor_player2/launcher_ui.html, kotor-coop/tools/sandbox_server.py
commits: main (AILIVE-1/2/3 wave)
validation: tests/test_ailive_councils.py + pytest tests (2129 passed) + Launcher Chromium UI gate + tools/mmo_ailive_e2e_harness.py (5/5 passed, ailive-influence-book.png 1920x1080 inspected, validation/2026-12-07-ailive-1-2-3-e2e.json)
---

# [AILIVE-3] Living Galaxy 4X Strategic Councils, Probabilistic Roll & Comlink Influence Book (x4_AiLive Architecture)

## Problem

Without autonomous faction-level leadership reacting to territory flips, beacon losses, shortages, and spy exposures, a KotOR MMO galaxy stays passive whenever players are not manually pushing every front—yet polling every faction leader on an LLM timer would violate `SPEC-409 §1b` token limits and still leave players wondering *why* factions made moves.

## Scope & Target Functions

- `kotor-coop/kotor_player2/ailive_councils.py` (new module, ported from `KennyG1990/x4_AiLive` `SPEC-409`, `SPEC-588`, `SPEC-608`, `aic_strategy.lua`, `aic_influence.lua`): `run_zero_llm_census`, `compute_faction_grievances`, `probabilistic_council_roll`, `convene_faction_council`, `stage1_deterministic_scorer` (offline fallback), `validate_council_move`
- `kotor-coop/kotor_player2/sandbox_cluster.py`: cluster-wide `influence_book.json` ledger + periodic census tick (`zero` LLM calls during census) + configurable `SandboxServerConfig` / Launcher / RCON settings (`council_enabled: bool = True`, `council_autonomy_mode: str = 'directives_only'`, `council_cadence_minutes: int = 10`, `council_max_llm_calls_per_hour: int = 12`)
- `kotor-coop/kotor_player2/mmo_comlink.py` & `mmo_progression.py`: Comlink **Influence Book** UI showing each sitting's *casus belli*, candidate legal moves, chosen decree, and world outcome + spawning resulting Council decrees (beacon offensives, resistance contracts, tariffs, covert ops)

## Design & Contracts

- **Server-Configurable World Autonomy (`council_autonomy_mode`):** Server admins pick world reactivity cleanly via Launcher UI / CLI / RCON `set` without code edits (`council_enabled`, `council_cadence_minutes`, `council_max_llm_calls_per_hour`):
  - `'directives_only'` *(default)*: Faction Councils issue strategic directives, dynamic contracts/bounties, and timed defense alerts, while **only players** can shift permanent sector ownership—ensuring the galaxy never plays itself while everyone is offline.
  - `'autonomous_skirmishes'`: Councils can also shift temporary local tariffs/rivalries and dispatch scheduled NPC warband waves without permanently flipping Warfront sovereignty.
  - `'full_autonomous'`: Opt-in background NPC/Warfront conquest pressure pushes still strictly obeying stabilization locks, upkeep rules, and immutable HQ sanctuaries.
  - Capping `council_max_llm_calls_per_hour` (or offline/disabled Player2) falls back deterministically to `SPEC-409` Stage 1 scoring.

- **Stage 1 Zero-LLM 4X Census (`Explore / Expand / Exploit / Exterminate`):** On a periodic cluster cadence (e.g., every 10 minutes), deterministic code reads live `CONQUEST-1` / `CONQUEST-2` / `EVENT-1` telemetry (`held_zones`, `beacon_losses`, `contested_borders`, `harvester_shortages`, `exposed_agents`, `underdog_status`) into plain factual `StratPictureText` dossiers per faction (`0` LLM calls, `0` pre-scored advice).
- **Probabilistic Bannerlord Roll (`RandomInt(100) < pressure`):** Events and player deeds accumulate response `pressure` per faction (`0..100`). Rather than deadlocking below a rigid threshold or spamming on fixed timers, each census tick rolls probabilistically against `pressure` (clearing pressure only when that faction speaks) and caps active sittings per cycle—guaranteeing an idle galaxy with zero conflict spends **`0` LLM calls/hour**.
- **Stage 2 Batched LLM Council Sitting + Legal *Casus Belli*:** When a faction's Council sits, **1 batched async LLM call** reviews its plain factual picture and legal move list (`launch_conquest_push`, `reinforce_frontier`, `post_war_contracts`, `raise_rival_tariff`, `dispatch_sabotage_op`, `propose_ceasefire`), picks a legal move, and states its *casus belli* reason in-character.
- **Stage 3 Validator, Influence Book & `SPEC-409` Offline Fallback:** Every chosen Council move passes deterministic legality checks before mutating cluster state (`conquest.json`, dynamic board contracts, tariffs, or `EVENT-1` waves) and appends a permanent entry to the **Influence Book** (`Comlink -> Faction Councils / !councils`). When Player2/OpenRouter is offline or Joule-capped, `SPEC-409` Stage 1 deterministic scoring picks the top-scoring legal move automatically so the galaxy never stalls.

## Acceptance Criteria

- An idle galaxy with zero hostilities or pressure spends `0` LLM calls/hour; active multi-faction frontier pressure triggers probabilistic Council sittings that enqueue real dynamic contracts, tariffs, or Conquest pushes logged in the Comlink Influence Book.
- Disabling Player2 / OpenRouter seamlessly engages the `SPEC-409` Stage 1 deterministic fallback so factions continue making distinct, pressure-driven strategic moves.

## Negative & Edge-Case Checks

- LLM selecting an illegal target (e.g., targeting an immutable HQ sanctuary for conquest or targeting a non-rival without grievance pressure) is rejected cleanly by Stage 3 validation and logged in the Influence Book without mutating state.
- Rapid back-to-back skirmishes cannot trigger runaway Council loops due to pressure clearing on sit + per-hour Council LLM call cap.

## Validation

- Unit tests (`tests/test_ailive_councils.py`) verifying zero-call idle census, Bannerlord probabilistic roll behavior, 4X *casus belli* generation across all 12 factions, Stage 3 illegal-move rejection, and `SPEC-409` Stage 1 offline fallback.
- Live Player2 end-to-end Council sitting test verifying real Comlink Influence Book entry and spawned Conquest contract generation.
