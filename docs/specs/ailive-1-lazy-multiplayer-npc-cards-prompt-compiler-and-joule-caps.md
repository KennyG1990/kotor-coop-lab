---
id: AILIVE-1
title: Lazy Multi-Player NPC Cards, Role-Aware Precondition Prompt Compiler & Server Joule Caps (x4_AiLive Architecture)
repo: kotor-unscripted
milestone: v0.10.0-conquest-and-ailive
status: Done
labels: enhancement, llm, ai, architecture, spec-sheet, repo:kotor-unscripted
source_ref: kotor-coop/kotor_player2/ailive_cards.py, kotor-coop/kotor_player2/ailive_compiler.py, kotor-coop/kotor_player2/story_director.py, kotor-coop/kotor_player2/sandbox_server.py, kotor-coop/kotor_player2/sandbox_cluster.py, kotor-coop/kotor_player2/mmo_progression.py
commits: main (AILIVE-1/2/3 wave)
validation: tests/test_ailive_mmo.py + pytest tests (2129 passed) + tools/mmo_ailive_e2e_harness.py (5/5 passed, validation/2026-12-07-ailive-1-2-3-e2e.json)
---

# [AILIVE-1] Lazy Multi-Player NPC Cards, Role-Aware Precondition Prompt Compiler & Server Joule Caps (x4_AiLive Architecture)

## Problem

Single-player KotOR Co-Op companion architecture (`controller.py` / `witness.py` / `life.py`) runs an always-on memory/observation loop tailored for 1-2 personal party followers and cannot scale to hundreds of shared MMO world NPCs without exhausting Player2 Joules (`200 J/day` regen on free accounts) and stalling shard loops. Meanwhile, monolithic prompts hand irrelevant capabilities (e.g., tariff control, HQ inductions, fleet commands) to street merchants or informants who lack that authority, inviting LLM hallucinations.

## Scope & Target Functions

- `kotor-coop/kotor_player2/ailive_cards.py` (new module, ported from `KennyG1990/x4_AiLive` `aic_uix.lua`, `aic_memory.lua`, `aic_cardcodec.lua`): `NpcCardStore`, `load_or_mint_card`, `append_prose_memory`, `fade_memories`, `update_player_relation`, `NpcRoleRag`
- `kotor-coop/kotor_player2/ailive_compiler.py` (new module, ported from `x4_AiLive` `SPEC-350` & `SPEC-416-v2`): precondition-gated `PromptBlock(need, build)` registry, token/char budget trimmer, and observability telemetry (`included_blocks`, `skipped_reasons`)
- `kotor-coop/kotor_player2/sandbox_server.py` & `sandbox_cluster.py`: shared `_npcCalls` counter, `max_llm_calls_per_hour` / Joule-cap limiter (`SPEC-409 §1b`), and async `SandboxAiRouter` integration (`MMO-BUG-10`)

## Design & Contracts

- **Architectural Reference (`KennyG1990/x4_AiLive`, NOT Co-Op Companion):** Replaces companion polling with on-demand lazy **NPC Cards (`<= 12 KB` JSON in `npc_cards/<npc_key>.json`)** instantiated only when a real player interacts with an NPC.
- **Multi-Player Card Split:** Each Card partitions into **shared NPC state** (`npc_id`, `faction_id`, `role`, D&D traits `{duty, suspicion, greed, nerve}`, world-flip memories, bounded `MemProse` natural-prose fading memories, `ledger` secrets) and an **LRU-capped per-player relation table** (`relations[player_name] = {trust, fear, debt, deeds[:3]}`, capped at 32 recent players so Card serialization never exceeds `12 KB`).
- **Precondition-Gated Role-Aware Prompt Compiler (`SPEC-350`):** Every prompt block declares a deterministic `need(ctx)` predicate (e.g., `can_induct`, `can_adjust_tariff`, `holds_secrets`, `is_frontier_commander`, `has_active_contract`). Blocks an NPC cannot execute are omitted structurally (cutting prompt length 40-60% and eliminating structural lies), while honesty/grounding rules stay mandatory on every prompt. On-demand Player2 embeddings (`RoleRAG`) retrieve only the top matching memories when spoken to.
- **Zero-Idle Joule Discipline (`SPEC-409 §1b`):** Idle shards with zero player interactions spend `0` LLM calls/hour. Generic street guards/patrols without named Cards run deterministic ownership-swapped chatter (`$0` API cost); named Patrons, Brokers, Quartermasters, and Commanders enforce configurable hourly caps (`max_llm_calls_per_hour`), per-player cooldowns, and clean deterministic fallback when capped.

## Acceptance Criteria

- Creating and conversing with 200+ distinct MMO NPCs incurs `0` background LLM calls when idle, bounds every serialized Card strictly to `<= 12 KB`, and isolates distinct trust/memory histories per interacting player.
- Non-authoritative NPCs (e.g., a generic vendor vs. an HQ Leader) receive >= 40% smaller compiled prompts lacking unauthorized action blocks (`sim_ctx`-style inspection log verifies `skipped_reasons`).

## Negative & Edge-Case Checks

- Corrupted or oversized (`> 12 KB`) NPC Card gracefully prunes oldest low-importance/faded memories before saving without dropping core D&D traits or player relations.
- Exceeding `max_llm_calls_per_hour` or losing Player2 connectivity switches cleanly to deterministic fallback responses while incrementing `_npcCalls` skip telemetry (`0` unhandled exceptions).
- Never falls back to restoring a monolithic full prompt when confidence is low.

## Validation

- Unit & benchmark tests (`tests/test_ailive_mmo.py`) verifying 200+ lazy NPC cards, `<= 12 KB` invariant under heavy multi-player churn, `0` idle calls/hour, and precondition omission proofs per NPC role.
- Live Player2 telemetry verification confirming `RoleRAG` retrieval + compiled prompt reduction.
