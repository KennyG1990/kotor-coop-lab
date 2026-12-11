---
id: GUIDE-3
title: Leads That Come to You (Recruiters, Couriers, Comlink Calls, Datapads, Bounty Notices)
repo: kotor-unscripted
milestone: v0.9.0-mmo-pillars
status: Todo
labels: enhancement, ux, immersion, quests, multiplayer, spec-sheet, repo:kotor-unscripted
source_ref: kotor-coop/kotor_player2/factions.py, kotor-coop/kotor_player2/dynamic_quests.py, kotor-coop/kotor_player2/story_director.py, kotor-coop/kotor_player2/mmo_comlink.py, kotor-coop/kotor_player2/mmo_progression.py; Ken's requests, 2026-12-10 (#246)
commits: (pending)
validation: Pending
---

# [GUIDE-3] Leads That Come to You

## Problem

Ken (2026-12-10): "things in the galaxy should hint you toward your journey." Today the next step of a player's journey mostly lives in menus: the Comlink's 28 screens and its faction-leads list. The galaxy itself rarely reaches out to the player.

## Scope & Target Functions

- **Faction reputation and level milestones** (`factions.py`, `mmo_progression.py`): recruiters seek the player out.
- **Quests and story** (`dynamic_quests.py`, `story_director.py`): leads arrive as couriers, datapads and bounty notices.
- **The Comlink** (`mmo_comlink.py`): becomes a device that receives calls from contacts, not a menu of every system.

## Design & Contracts

A lead is something in the world that points somewhere physical:
- **A recruiter or emissary approaches** the player when they reach a reputation or level threshold, and names where to meet.
- **A courier NPC finds the player** with a message from a contact.
- **A comlink call** from a known contact: a faction officer, a quest giver met earlier, a crew member.
- **A datapad** dropped by an enemy, naming a place or a person.
- **A bounty notice** on the operations board, with a location.

Rules:
- Code decides when a lead fires and where it points. The model, through Player2 or OpenRouter, words it in character.
- Each lead is recorded, so it fires once and can be followed up.
- Leads vary between players and playthroughs, born from what the player did (deeds, faction, places visited).

## Acceptance Criteria

1. Crossing a faction milestone brings a recruiter or a call, naming a real place, without the player opening a menu.
2. Each lead points to a real NPC or place in the galaxy, and following it advances the journey.
3. **Fresh Player2 testers with no instructions** reach a faction and a first quest by following leads. Times and success counts are recorded.

## Negative & Edge-Case Checks

- No lead points to a zone the player can't reach at their level.
- Leads don't stack into spam: a cap applies per hour and per player.
- A lead whose target NPC is dead or gone is re-pointed or withdrawn.
- No lead ever uses a command name or UI instruction.

## Validation

- `pytest` for lead triggers, records and caps.
- A hidden-game run with fresh Player2 testers.
