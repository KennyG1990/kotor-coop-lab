---
id: STORY-1
title: Per-Character Emergent Story Director, Chronicle Acts & PDVA LLM NPC Gamestate Sync
repo: kotor-unscripted
milestone: v0.9.0-dynamic-quests
status: Done
labels: enhancement, story, llm, quests, spec-sheet, repo:kotor-unscripted
source_ref: kotor-coop/kotor_player2/story_director.py, kotor-coop/kotor_player2/mmo_chat_commands.py, kotor-coop/kotor_player2/sandbox_server.py
commits: main (2026-12-07)
validation: tests/test_story_director.py (4/4), tests/test_dynamic_quests_and_origins.py, validation/2026-12-07-dynamic-quests-story-lore-factions-e2e.json (20/20), tools/mmo_origins_and_dynamic_quests_harness.py (6/6 live Player2)
---

# [STORY-1] Per-Character Emergent Story Director, Chronicle Acts & PDVA LLM NPC Gamestate Sync

## Problem

Static board offers ignored character alignment, Force awakening, traits, origin world, faction rivalries, and past choices, while LLM-driven NPC chat risked hallucinating quest grants, fake inventory turn-ins, or unearned faction promotions without checking live server state.

## Scope & Target Functions

- `kotor-coop/kotor_player2/story_director.py`: 16 Act I-IV `STORYLETS`, `ensure_chronicle`, `recompute_act`, `maybe_forge_nemesis`, `record_deed`, `StoryDirector.compose_offers_for_player`, `build_npc_ground_truth_dossier`, `build_offline_npc_pdva`, `_clip_chat`, `_append_chat_tag`, `validate_and_apply_pdva`, `format_story_chronicle`
- `kotor-coop/kotor_player2/mmo_chat_commands.py`: `!story` / `!chronicle`, natural-language NPC addressee matching + `!ask`, routing through async `SandboxAiRouter` -> `validate_and_apply_pdva`
- `kotor-coop/kotor_player2/mmo_progression.py`: chronicle deed recording on quest resolution, induction completion, and `!leave` Nemesis creation

## Design & Contracts

- Synthesizes four narrative architectures over validated `QUEST-1`/`QUEST-2` stage graphs:
  1. **Storylets / QBN:** 16 storylets gated by Act I-IV, alignment band, Force awakening, traits, affiliation, and active Nemeses.
  2. **Wildermyth Pacing:** weaves `personal_arc` / `meaningful` contracts alongside grounded `trivial` local errands.
  3. **Skyrim Radiant Casting:** casts `{player}`, `{planet}`, `{origin}`, `{faction}`, `{rival_faction}`, and `{nemesis}` into live zone templates.
  4. **Shadow of Mordor Nemesis + PDVA:** corrupt verdicts, rivalries, or `!leave` defections forge persistent Nemeses until defeated; Player2 / OpenRouter NPCs receive a `build_npc_ground_truth_dossier` snapshot (inventory item counts, HQ eligibility, board offers, deeds) and return structured intent JSON (`reply`, `npc_bark`, `proposed_action`, `offer_index`, `mood`) that MUST pass `validate_and_apply_pdva` before mutating state.
- Chat Wire-Budget Grounding: `_clip_chat` & `_append_chat_tag` bound outbound `f"[{npc_name}] {reply}"` to `<= 176` chars / `<= 196` UTF-8 bytes so neither `_say` (`180` chars) nor C++ `kMaxChatBytes` (`200` bytes) chops grounded `!jobs` / offer hints mid-sentence.

## Acceptance Criteria

- Distinct characters (e.g., Light Jedi Consular vs Dark Scoundrel Defector with an active Nemesis) receive tailored Act-appropriate Storylet boards.
- Natural chat and `!ask` queries spoken near quest brokers / HQ NPCs invoke live Player2 / OpenRouter asynchronously (or deterministic `build_offline_npc_pdva` offline fallback), keep NPC memory synced (`npc_memory`), and surface `!story` chronicles in-game.

## Negative & Edge-Case Checks

- LLM hallucinating `start_induction` on a Quartermaster or `complete_induction` without the physical proof item in live C++ inventory is rejected, the hallucinated reply/bark is overwritten with deterministic server rejection text, and zero affiliations mutate.
- Verbose 240+ character LLM replies on `offer_storylet` or quest inquiries never lose grounded `!jobs` / offer title hints under `_say` (`180` char) & C++ `kMaxChatBytes` (`200` byte) truncation.

## Validation

- `tests/test_story_director.py`: Storylet QBN diversity, Act & Nemesis lifecycle, PDVA hallucination rejection, and chat wire-budget preservation tests (4/4 passed).
- Live Player2 Korriban NPC inquiry + `murder_investigation` (`tools/mmo_origins_and_dynamic_quests_harness.py` 6/6) and Taris chronicle/story E2E (`validation/2026-12-07-dynamic-quests-story-lore-factions-e2e.json` 20/20).
