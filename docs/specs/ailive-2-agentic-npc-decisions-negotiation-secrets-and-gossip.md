---
id: AILIVE-2
title: Agentic NPC Decisions, D&D Negotiation Tables, Need-to-Know Secrets & Hierarchical Gossip (x4_AiLive Architecture)
repo: kotor-unscripted
milestone: v0.10.0-conquest-and-ailive
status: Done
labels: enhancement, llm, ai, gameplay, spec-sheet, repo:kotor-unscripted
source_ref: kotor-coop/kotor_player2/ailive_decisions.py, kotor-coop/kotor_player2/ailive_negotiate.py, kotor-coop/kotor_player2/ailive_gossip.py, kotor-coop/kotor_player2/story_director.py, kotor-coop/kotor_player2/mmo_progression.py, kotor-coop/kotor_player2/mmo_comlink.py
commits: main (AILIVE-1/2/3 wave)
validation: tests/test_ailive_decisions.py + pytest tests (2129 passed) + tools/mmo_ailive_e2e_harness.py (5/5 passed, ailive-negotiation-table.png 1920x1080 inspected, validation/2026-12-07-ailive-1-2-3-e2e.json)
---

# [AILIVE-2] Agentic NPC Decisions, D&D Negotiation Tables, Need-to-Know Secrets & Hierarchical Gossip (x4_AiLive Architecture)

## Problem

Reducing MMO NPCs to passive "script voicers" removes meaningful RPG agency, while letting raw LLMs invent fake rewards or silently rewrite choices breaks server integrity. KotOR Unscripted needs `KennyG1990/x4_AiLive`'s core law—**LLM decides WHAT inside deterministic reality/dice bands, validators enforce WHETHER with visible receipts**—covering agentic NPC choices, multi-round negotiations, compartmentalized secrets, and faction-hierarchy gossip.

## Scope & Target Functions

- `kotor-coop/kotor_player2/ailive_decisions.py` (new module, ported from `KennyG1990/x4_AiLive` `SPEC-416-v2`, `aic_temper.lua`): `read_player_tone`, `compute_dnd_band`, `validate_npc_decision` (rejects invalid choices visibly with receipts; never silently swaps unpopular valid choices)
- `kotor-coop/kotor_player2/ailive_negotiate.py` (new module, ported from `x4_AiLive` `aic_negotiate.lua`): `evaluate_offer_for_npc`, `compute_npc_tolerance`, `render_negotiation_modmenu` (`ModMenuScreen` 2,000-char UI)
- `kotor-coop/kotor_player2/ailive_gossip.py` (new module, ported from `x4_AiLive` `aic_knowledge.lua`, `aic_gossip.lua`, `aic_people.lua`): `mint_secret` (`routine < operational < strategic < crown`), `propagate_mess_talk` (with OPSEC check & `GossipLooseLips`), `resolve_known_intel`

## Design & Contracts

- **"LLM Decides WHAT, Dice & Validators Decide WHETHER":** Given deterministic engine facts (`CONQUEST-1` state, D&D trait checks, `ToneRead` insult/threat/respect classifier, `compute_npc_tolerance` floor), an interacting LLM NPC genuinely chooses among its legal affordances: accept/counter-offer terms, dispatch a validated `QUEST-1`/`QUEST-2` contract, raise/lower a temporary local tariff, leak or guard faction intel, issue a local bounty, call nearby guards, or decide what to repeat via `tell_others`.
- **Visible Rejection Receipts (No Silent Substitution):** If an LLM proposes an illegal transition (e.g., offering an item/contract it lacks authority over or accepting below its `min_tolerance` floor), the validator rejects the transition cleanly with an explicit reason logged into the NPC's Card memory/receipt for follow-up turns rather than faking a silent rewrite.
- **KotOR-Adapted Negotiation UI:** Multi-round negotiations (truce terms, mercenary fees, contraband tariffs, informant bribes) render both sides' values, fairness balance, and remaining patience inside KotOR `ModMenuScreen` (2,000 chars, 5 rows) while spoken replies stay `<= 176` ASCII chars (`STORY-2`).
- **Need-to-Know Knowledge Ledgers & Hierarchical Mess-Talk Gossip (`$0` Extra LLM Calls):** Real events mint bounded secrets (`max 12` per knower Card) ONLY onto witnesses/superiors (`KnowMint`). After conversations, NPC `tell_others` choices (plus a deterministic threat/insult floor) propagate up to faction superiors and across to peers (never downward) at **zero extra LLM cost**, shifting hearers' `trust` at fractional weight (`HEARD`), while OPSEC suppresses covert secret leaks unless an NPC rolls `GossipLooseLips` (`duty <= 3 and suspicion <= 4`).

## Acceptance Criteria

- Threatening or insulting one faction officer causes that officer's superior and peer officers in the same faction tree to remember the rumor and start wary (`trust < 0`) without any extra LLM call, while uninvolved rival or subordinate NPCs remain unaware unless exposed.
- Multi-round negotiations respect `compute_npc_tolerance` floors, validate offered items/credits against real C++ inventory/treasury, and enforce OPSEC on covert NPCs.

## Negative & Edge-Case Checks

- LLM proposing a reward item not in the validated catalog, a negative/impossible credit transfer, or an unauthorized HQ induction is visibly rejected (`ok=False, reason=...`) with zero state mutation.
- Covert/OPSEC NPC (`duty >= 7`) blocks gossip leakage of secret/sabotage missions even when provoked unless `GossipLooseLips` holds.
- Patience reaching `0` terminates negotiation gracefully and records resentment onto the player's relation entry.

## Validation

- Unit test suite (`tests/test_ailive_decisions.py`) verifying deterministic `ToneRead`, `NegItemValue` tolerance floors, visible validator rejections, secret minting/compartmentalization, and OPSEC vs. `GossipLooseLips` gossip spread across NPC trees.
- Live Player2 + `ModMenuScreen` interactive negotiation test proving multi-round counter-offer, refusal, and state persistence.
