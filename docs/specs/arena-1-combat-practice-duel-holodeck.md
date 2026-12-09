---
id: ARENA-1
title: Solo & Squad Combat Practice / Boss Duel Holodeck Terminal
repo: kotor-unscripted
milestone: v0.9.0-retention
status: Done
labels: enhancement, pve, solo-friendly, retention, spec-sheet, repo:kotor-unscripted
source_ref: kotor-coop/kotor_player2/{mmo_comlink.py,mmo_raids.py,mmo_director.py,mmo_chat_commands.py,mmo_transit.py,sandbox_server.py}
commits: Verified in main (ARENA-1 Holodeck + C++ practice actor & combat parse stats)
validation: validation/2026-12-09-wave4-arena1-mount1.json
---

# [ARENA-1] Solo & Squad Combat Practice / Boss Duel Holodeck Terminal

## Problem

Solo testers and off-peak players struggle to parse crafted Corrupted weapons, practice Raid Boss telegraphs (`Darth Revan`, `Darth Malak`), or test new lightsaber forms on demand without organizing a full party or hunting rare open-world spawns.

## Scope & Target Functions

- `kotor-coop/kotor_player2/sandbox_server.py` & `mmo_comlink.py`: add non-story **Combat Holodeck Terminal** interactable (on main hubs / near Ebon Hawk workbenches) with `ModMenuScreen` opponent/tier selector
- `kotor-coop/kotor_player2/mmo_raids.py`: spawn simulated practice duelists / boss projections (`zero XP, zero credit exploit, zero quest loot`), live DPS/mitigation/deflect parse summary on end, and clean automatic arena despawn on reset/leave

## Design & Contracts

- Practice encounters grant **0 credits, 0 XP, 0 drops, and 0 bounty/attunement credit**, strictly isolated behind a `practice=True` flag.
- Deaths inside practice reset participants to `100%` HP at the Holodeck terminal with zero repair durability loss or galaxy conquest impact, and report clean DPS/mitigation telemetry.

## Acceptance Criteria

- A solo player or small squad can walk to the hub Holodeck terminal, pick any practice archetype or Raid Boss projection, fight live mechanics + telegraphs, and view a post-bout combat parse without earning rewards or polluting the zone.

## Negative & Edge-Case Checks

- Practice kills strictly grant zero XP/loot/quest/conquest progress; practice instances enforce one active session per terminal (`<= 8` simulated mobs) and despawn cleanly when players warp out.

## Validation

- Pending Wave 4 Python unit/integration tests + live OpenGL Holodeck capture verified via `read_file`.
