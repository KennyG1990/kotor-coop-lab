---
id: STORY-2
title: Parameter-Grounded Unscripted Player2 Quest Beat Voicing Across Multi-Step Quests
repo: kotor-unscripted
milestone: v0.9.0-dynamic-quests
status: Done
labels: enhancement, story, llm, quests, spec-sheet, repo:kotor-unscripted
source_ref: kotor-coop/kotor_player2/story_director.py, kotor-coop/kotor_player2/sandbox_server.py, kotor-coop/kotor_player2/mmo_progression.py, kotor-coop/kotor_player2/mmo_chat_commands.py
commits: main (2026-12-07)
validation: tests/test_story_director.py (6/6), validation/2026-12-07-emulated-player2-quest-voicing.json (15/15 live Player2 beats across 4 multi-step quests, 0 fallbacks)
---

# [STORY-2] Parameter-Grounded Unscripted Player2 Quest Beat Voicing Across Multi-Step Quests

## Problem

Dynamic quests previously emitted hardcoded stock chat lines on key story beats (`[tname] Try taking it from cold hands...`, `[tname] Fine! Keep your life debt...`, `[d_name] Our claim to this charter is legitimate...`, `[leader] <static join_blurb>`), ran murder suspect interrogations synchronously (`dq_mod.interrogate_suspect`), and lacked a clean boundary where Python invents all quest parameters while Player2/OpenRouter voices NPC beats purely in-character without inventing quests or breaking C++ chat limits.

## Scope & Target Functions

- `kotor-coop/kotor_player2/story_director.py`: `_clean_spoken_dialogue` (ASCII KotOR bitmap typography normalization, `*action*` & bracket/quote stripping), `build_quest_beat_packet` (spoiler-free briefing sanitization), `build_offline_beat_voice`, `emit_voiced_quest_beat` (wire-budget clipping `<=176` chars / `<=196` UTF-8 bytes + `_last_voiced_beats` telemetry ring buffer)
- `kotor-coop/kotor_player2/sandbox_server.py`: `SandboxAiRouter.voice_quest_beat` (`wait=25`, strict JSON schema, NPC-POV enforcement, spoiler/culprit isolation, exception telemetry) and `run_grounded_npc_turn` (`wait=25` + first-person brevity guard)
- `kotor-coop/kotor_player2/mmo_progression.py` & `mmo_chat_commands.py`: `_dispatch_quest_beat_voice` (async non-blocking `bypass_cooldown=True`, `timeout_sec=28.0`) wired across `quest_briefing`, `hq_greeting`, `confront_attack`, `confront_persuade`, `confront_buyoff`, `suspect_alibi`, `suspect_confront`, `escort_rally`, `disputant_plea`, and `quest_complete`
- `kotor-coop/tools/mmo_emulated_player2_quests.py` & `tests/test_story_director.py`: unit + live Player2 4-quest emulator suite

## Design & Contracts

- **Engine Invents All State & Parameters:** Archetype, stage graph, target names, stolen/proof item templates, alibis, clues, guilt index, inventory gates, and `take_item` consumption remain 100% deterministic in Python/C++.
- **LLM Voices Without Hardcoded Scripts:** `voice_quest_beat` sends the canonical server beat packet to Player2 (`gpt-oss-120b`) or OpenRouter inside a strict structured JSON schema (`spoken`, `npc_bark`, `mood`), normalizing curly quotes/em-dashes/non-breaking hyphens into KotOR-safe ASCII and capping `f"[{speaker}] {spoken}"` cleanly inside C++ `kMaxChatBytes` (`200` bytes) and `_say` (`180` chars).
- **Non-Blocking MMO Execution:** Every beat runs asynchronously through `SandboxAiRouter.submit_async` (`MMO-BUG-10`) so 4-9s live LLM reasoning calls never stall `SandboxServerDaemon.step()`.

## Acceptance Criteria

- Live Player2 backend voices all beats cleanly (`source == 'player2'`, `fallback_count == 0`) across 4 multi-step quests (`stolen_heirloom_recovery` on Taris, `murder_investigation` on Korriban, `faction_diplomacy_mediation` on Manaan, and Mandalorian `faction_induction` on `402dxn` Dxun Camp) while `max_server_step_sec < 0.15s`.
- All voiced chat lines satisfy ASCII cleanup, `wire_chars <= 180`, `wire_bytes <= 200`, zero `*...*` actions, negative turn-in refusal before loot pickup, and physical `take_item` stack consumption.

## Negative & Edge-Case Checks

- `quest_briefing` packets for `murder_investigation` strip `culprit_index`, `culprit_name`, and `is_guilty` so live prompts never leak the killer before evidence collection.
- Live AI failure or unreachable backend captures error metadata and falls back deterministically to `build_offline_beat_voice` without dropping gameplay progression.
- Pre-pickup turn-in checks block completion cleanly before `dq_drop_*` pickup (`[TURN-IN BLOCKED]` / un-affiliated guard).

## Validation

- Unit tests in `tests/test_story_director.py` (`6/6` passed): ASCII normalization, murder spoiler isolation, wire-budget preservation, and async multi-beat server execution (`daemon.step() < 0.08s`).
- Live Player2 4-quest emulated run (`tools/mmo_emulated_player2_quests.py` -> `validation/2026-12-07-emulated-player2-quest-voicing.json`): `15/15` beats voiced by `gpt-oss-120b`, `0` fallbacks, `max_server_step_sec = 0.093s`.
