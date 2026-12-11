---
id: GUIDE-4
title: World Events and Banners Become Voices in the World
repo: kotor-unscripted
milestone: v0.9.0-mmo-pillars
status: Todo
labels: enhancement, ux, immersion, world, multiplayer, spec-sheet, repo:kotor-unscripted
source_ref: kotor-coop/kotor_player2/world_director/clock.py, kotor-coop/kotor_player2/world_director/world_events.py, kotor-coop/kotor_player2/mmo_events.py, kotor-coop/kotor_player2/mmo_krayt.py, kotor-coop/kotor_player2/mmo_server/daemon_messages.py; Ken's requests, 2026-12-10 (#207, #246)
commits: (pending)
validation: Pending
---

# [GUIDE-4] World Events and Banners Become Voices in the World

## Problem

Ken (2026-12-10): "There should be world cues that tell you about the bosses, not use commands." Events still reach players as bracketed chat banners: `[WORLD EVENT]`, `[WORLD BOSS]`, `[KRAYT HUNT]`, `[WORLD TIME]`. A banner is the game talking to the player, not the world.

## Scope & Target Functions

- **Announcements:** `world_director/clock.py` (`broadcast_world_event`, `broadcast_world_clock`).
- **Event sources:** world bosses and rifts (`world_director/world_events.py`), galaxy events (`mmo_events.py`), the krayt hunt (`mmo_krayt.py`).
- **Message routing:** `mmo_server/daemon_messages.py`.

## Design & Contracts

Each event gets world cues instead of a banner:
- **Physical cues:** the ground shaking, distant roars, smoke or sirens. Use the engine's existing effects and sounds; anything new to the engine is a do-nothing-unless-called option.
- **NPC talk:** hub NPCs and greeters (GUIDE-2) talk about the event, worded by the model from facts code supplies (what, where, how long).
- **Comlink calls:** a contact calls the player about an event in their region (GUIDE-3).
- **The boss health bar** appears when a player is near the boss.

Server admins still see the raw event lines through RCON.

## Acceptance Criteria

1. No bracketed event banner reaches players. Each event is carried by at least one physical cue and NPC talk.
2. The krayt hunt is noticeable before it surfaces, through tremors and NPC talk in Anchorhead and the Sand People camps.
3. **Fresh Player2 testers** notice a world boss and find it from world cues alone. Success counts and times are recorded.

## Negative & Edge-Case Checks

- Cues are local: a player on another planet isn't shaken by Tatooine's krayt.
- NPC talk about an event stops when the event ends.
- Overlapping events don't drown each other out: the cues are prioritised.
- With no model available, NPCs use written fallback lines.

## Validation

- `pytest` for event-to-cue routing.
- A hidden-game run with Player2 testers, with frames captured of each cue.
