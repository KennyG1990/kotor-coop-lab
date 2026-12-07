---
id: MMO-BUG-10
title: Async Worker Queue for SandboxAiRouter Calls to Prevent Main Tick Freeze Across Shards
repo: kotor-unscripted
milestone: v0.9.0-alpha-hardening
status: Todo
labels: bug, performance, llm, sandbox, spec-sheet, repo:kotor-unscripted
source_ref: kotor_player2/sandbox_server.py:432-555, kotor_player2/mmo_chat_commands.py:806-826, kotor_player2/dynamic_quests.py:538-735
commits: Pending implementation
validation: Pending bounded async latency harness & offline timeout tests
---

# [MMO-BUG-10] Async Worker Queue for SandboxAiRouter Calls to Prevent Main Tick Freeze Across Shards

## Problem

`[REPRODUCED]` `SandboxAiRouter._call_structured(..., wait=15)` runs synchronously on the main server loop inside `SandboxServerDaemon.step()` (triggered by natural quest inquiries, `!ask`, `!jobs`, and suspect interrogations). Because `SandboxClusterCoordinator.step_all()` steps every shard sequentially in one Python thread, a single OpenRouter/Player2 fallback timeout stalls the entire MMO cluster for 15-45s, freezing combat ticks, medbay evacuations, telegraph hazards, and boss enrages for all players across all planets.

## Scope & Target Functions

- `kotor_player2/sandbox_server.py`: `SandboxAiRouter`, `SandboxServerDaemon.step`, async job dispatcher
- `kotor_player2/sandbox_cluster.py`: `SandboxClusterCoordinator` worker pool & per-player rate limiter
- `kotor_player2/mmo_chat_commands.py` & `kotor_player2/mmo_progression.py`: non-blocking callback dispatch

## Design & Contracts

- Offload live LLM HTTP calls onto a bounded background `ThreadPoolExecutor(max_workers=4)` keyed by `(player_name, request_kind)`.
- Enforce per-player inquiry cooldown (`>= 4s`) and in-flight deduplication so spamming chat cannot queue unbounded API calls or bypass `usd_hour_cap`.
- Drain completed AI responses at the start of `SandboxServerDaemon.step()` (`< 2ms` tick budget) and fall back deterministically if a future exceeds deadline.

## Acceptance Criteria

- `SandboxServerDaemon.step()` tick duration stays `< 25ms` even while 4 concurrent OpenRouter/Player2 LLM NPC queries are pending or timing out.
- All completed replies and dynamic quests still materialize safely on the main server thread without thread-unsafe player dict mutations.

## Negative & Edge-Case Checks

- Simulated 20s LLM hang does NOT stall camp respawns, boss telegraphs, or Medbay evacuations for other players on any shard.
- Player spamming 10 rapid questions triggers at most 1 active worker job until cooldown clears.

## Validation

- Unit tests with artificial slow/hanging mock `Player2Client` proving main `step()` completes in `< 50ms`.
- Live multi-client headless tick-latency probe.
