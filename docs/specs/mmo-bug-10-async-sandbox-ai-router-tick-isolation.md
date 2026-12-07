---
id: MMO-BUG-10
title: Async Worker Queue for SandboxAiRouter Calls to Prevent Main Tick Freeze Across Shards
repo: kotor-unscripted
milestone: v0.9.0-alpha-hardening
status: Done
labels: bug, performance, llm, sandbox, spec-sheet, repo:kotor-unscripted
source_ref: kotor_player2/sandbox_server.py, kotor_player2/sandbox_cluster.py, kotor_player2/mmo_chat_commands.py, kotor_player2/story_director.py
commits: main (2026-12-07)
validation: tests/test_story_director.py (4/4), validation/2026-12-07-dynamic-quests-story-lore-factions-e2e.json (20/20, max_server_step_sec_during_ai=0.25s)
---

# [MMO-BUG-10] Async Worker Queue for SandboxAiRouter Calls to Prevent Main Tick Freeze Across Shards

## Problem

`[REPRODUCED]` `SandboxAiRouter._call_structured(..., wait=15)` runs synchronously on the main server loop inside `SandboxServerDaemon.step()` (triggered by natural quest inquiries, `!ask`, `!jobs`, and suspect interrogations). Because `SandboxClusterCoordinator.step_all()` steps every shard sequentially in one Python thread, a single OpenRouter/Player2 fallback timeout stalls the entire MMO cluster for 15-45s, freezing combat ticks, medbay evacuations, telegraph hazards, and boss enrages for all players across all planets.

## Scope & Target Functions

- `kotor_player2/sandbox_server.py`: `SandboxAiRouter`, `SandboxServerDaemon.step`, async job dispatcher
- `kotor_player2/sandbox_cluster.py`: `SandboxClusterCoordinator` worker pool & per-player rate limiter
- `kotor_player2/mmo_chat_commands.py` & `kotor_player2/mmo_progression.py`: non-blocking callback dispatch

## Design & Contracts

- Offload live LLM HTTP calls onto a bounded background `ThreadPoolExecutor(max_workers=4)` inside `SandboxAiRouter` (`submit_async`, `drain_completed`, `inflight_count`, `shutdown`) keyed by `(player_name, request_kind)`, shared safely across shards via `SandboxClusterCoordinator.ai_router`.
- Enforce per-player inquiry cooldown (`ai_cooldown_sec=3.5`) and in-flight deduplication so spamming chat cannot queue unbounded API calls or bypass `usd_hour_cap`.
- Drain completed AI futures at the start of `SandboxServerDaemon.step()` (`drain_completed(now=now)`), applying `validate_and_apply_pdva` strictly on the main server thread and falling back deterministically (`build_offline_npc_pdva`) if a future exceeds deadline (`timeout_sec`) or no live backend is available.

## Acceptance Criteria

- `SandboxServerDaemon.step()` stays unblocked (`< 80ms` in `AsyncAiRouterTickIsolationTests`; `max_server_step_sec_during_ai = 0.25s` measured across live cluster soak) even while OpenRouter/Player2 LLM NPC queries are pending or hanging.
- All completed replies, induction dispatches, and barks materialize safely on the main server thread without worker-thread player dict mutations.

## Negative & Edge-Case Checks

- Simulated 2.0s-3.0s LLM hang in `AsyncAiRouterTickIsolationTests` does NOT stall `daemon.step()`, and exceeding `timeout_sec=0.05` triggers deterministic fallback callback.
- Player firing natural dialogue + duplicate `!ask` spam triggers at most 1 active worker job (`inflight_count() == 1`, `call_count <= 1`) until cooldown clears.

## Validation

- Unit & concurrency tests in `tests/test_story_director.py::AsyncAiRouterTickIsolationTests` (`daemon.step()` `< 0.08s`, cooldown dedup, timeout fallback).
- Live multi-shard E2E verification in `tools/mmo_dynamic_quests_e2e_harness.py` (`validation/2026-12-07-dynamic-quests-story-lore-factions-e2e.json`, `max_server_step_sec_during_ai = 0.25s`).
