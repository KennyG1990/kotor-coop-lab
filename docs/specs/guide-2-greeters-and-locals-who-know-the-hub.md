---
id: GUIDE-2
title: Greeters at Arrival and Locals Who Know the Hub
repo: kotor-unscripted
milestone: v0.9.0-mmo-pillars
status: Todo
labels: enhancement, ux, immersion, npc, ailive, multiplayer, spec-sheet, repo:kotor-unscripted
source_ref: kotor-coop/kotor_player2/world_director/hubs.py, kotor-coop/kotor_player2/world_director/respawns.py, kotor-coop/kotor_player2/mmo_server/ai_router.py, kotor-coop/kotor_player2/ailive_compiler.py; Ken's requests, 2026-12-10 (#246)
commits: (pending)
validation: Pending
---

# [GUIDE-2] Greeters at Arrival and Locals Who Know the Hub

## Problem

Ken (2026-12-10) wants the galaxy, not commands, to guide players. Today a new arrival gets an `[ARRIVAL]` chat banner and nothing else. Nobody meets them, and nothing in the world tells them where the workbench, quartermaster, faction recruiters or holodeck are. The server knows where it placed each of them (`_spawn_hub_terminals`), but no NPC can tell the player.

## Scope & Target Functions

- **Hub set-up** (`world_director/hubs.py`): place one greeter NPC per hub at the arrival point.
- **Arrivals** (`mmo_server/daemon_arrivals.py`): send each new player to their hub's greeter.
- **NPC conversation** (`mmo_server/ai_router.py`, `ailive_compiler.py`): give hub NPCs an area card.
- **Ambient chatter** (`world_director/npc_barks.py`, `respawns.py`): let it mention nearby places and events.

## Design & Contracts

- **The greeter** is a person in the hub: a dock officer, a fixer or a quartermaster's runner, depending on the planet. It meets each new arrival once, in character. Its words come from an area card built from the hub's real placements: where the workbench, vendors, faction recruiters, holodeck and exits are, and what is dangerous nearby.
- **The area card** is a small block of facts made by code from the server's own state. It goes into every hub NPC's conversation (the grounded NPC prompt), so any local can answer "where can I repair this?" The model words the answer; code supplies the facts.
- **Ambient lines** sometimes mention a nearby place or a current event.
- **No meta text:** no bracketed system banners, no command names, no UI instructions.
- Works with Player2 or OpenRouter. Each NPC has a written fallback line for when no model answers.

## Acceptance Criteria

1. Every hub has a greeter at its arrival point, and each new player hears a greeting that names real nearby places.
2. Asked where something is, a hub NPC answers from the area card, and the answer matches the server's placements.
3. **Fresh Player2 testers with no instructions** find a workbench, a vendor and a faction recruiter. Times and success counts are recorded against a run without greeters.

## Negative & Edge-Case Checks

- A returning player is not greeted again on every login.
- An area card never names a place that isn't in that zone.
- The greeter survives zone resets and is never hostile.
- With no model available, the written fallback still names real places.

## Validation

- `pytest` for area-card building and greeter placement.
- A hidden-game run with fresh Player2 testers, with measured times.
