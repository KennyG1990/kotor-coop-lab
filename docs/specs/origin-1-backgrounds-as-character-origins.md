---
id: ORIGIN-1
title: Character Backgrounds at the Persistent Galaxy Origin Step (SW5e Backgrounds)
repo: kotor-unscripted
milestone: v0.9.0-mmo-pillars
status: In Progress
labels: enhancement, character, progression, factions, story, spec-sheet, repo:kotor-unscripted
source_ref: kotor-coop/kotor_player2/{origins.py,mmo_progression.py,sandbox_server.py,story_director.py,mmo_economy.py}; kotor-coop/engine/{src/libs/game/coopfree.cpp,src/libs/game/object/creature.cpp,src/libs/game/coopprogress.cpp}; SW5e (sw5e.com), Backgrounds, as inspiration
commits: -
validation: Phase 1 (Python backgrounds table, +25/+1 standing/trait seeding, !respec, !story, ModMenu origin prompt) VERIFIED (validation/2026-12-10-origin1-phase1-backgrounds-verification.json); Phase 2 C++ set_origin awaits COMBAT-2 / #155
---

# [ORIGIN-1] Character Backgrounds at the Persistent Galaxy Origin Step (SW5e Backgrounds)

> **Approved by Ken, 2026-12-10** ([#182](https://github.com/KennyG1990/kotor-unscripted/issues/182)): greenlit as drafted. Each "Flag for Ken" and Open Decision below is settled as listed in #182's ruling comment: the drafted or recommended option, or SW5e's rule as written where none was drafted.

## Problem

A new Persistent Galaxy character picks a class (vanilla chargen), a species (RACE-2) and a starting world (CFG-2), but not who they were before the story starts. Factions, story traits and skills all begin at zero for everyone. SW5e backgrounds (Soldier, Smuggler, Noble and so on) give each character two skill proficiencies and a social standing. The mod already has the systems to express that; it only lacks the choice.

## Reconciliation

- **Companion side exists, not repeated:** the Player2 companion already gets a background from `persona.BACKGROUNDS` (soldier, scout, scoundrel, ten each) through `roll_sparks` with `UNREPEATED`, plus `HOMEWORLDS`. ORIGIN-1 is for player characters only.
- **Exists, reused:** the origin step of CFG-2 (`mmo_progression._open_starting_world_menu`, `_apply_starting_world`, the `origin_chosen` flag set in `sandbox_server._ensure_player`); faction standing through `factions.apply_reputation_delta` (rivals lose half of any gain automatically) and the Rank 1 threshold of 100 used by `can_access_faction_feature`; story traits in `story_director.DEFAULT_TRAITS` via `ensure_chronicle`; the remote menu (`send_remote_menu`) already used for the world pick; the per-character engine op pattern of `coopsandbox set_species`; skill values in `Creature::getSkillValue`.
- **Not duplicated:** no new faction, trait or menu system; no new equipment kits (starter kits stay by class); the proficiency table is COMBAT-2's (`d20/sw5erules`), shared with RACE-5.

## Scope & Target Functions

- `kotor_player2/origins.py` (new, pure): the background table and `apply_background(prec, background_id)` that calls `apply_reputation_delta` and adds the trait seed to the chronicle.
- `mmo_progression.py`: a background page after the world pick in the same origin flow, before `origin_chosen` is set; `sandbox_server._ensure_player`: default `background=''` for old records.
- Engine: `coopsandbox set_origin <who> <background_id>` beside `set_species` (`coopfree.cpp`); the id is stored on the creature, sent in `coopCharacterSheet` (`coopprogress.cpp`), and read by `Creature::getSkillValue` for the two proficiencies. With no call, nothing changes.

## Design & Contracts

- **Skill proficiency:** COMBAT-2's proficiency bonus (SW5e's +2 at level 1 to +6 at 17, kept at +6 above 20) on two KotOR skills. Mapping as RACE-5: Perception to Awareness, Stealth to Stealth, Persuasion / Deception / Intimidation to Persuade, Medicine to Treat Injury, Technology to Computer Use. When fewer than two of a background's SW5e skills map, the missing one is any KotOR skill the player picks (conversion: KotOR has eight skills, SW5e eighteen). A proficiency from species (RACE-5) and background on the same skill does not stack; the second becomes a free pick.
- **Standing:** +25 with one faction, a quarter of Rank 1, so no FACTION-2 induction or faction feature is skipped. Rivals react through `apply_reputation_delta` as usual.
- **Story seed:** +1 in one `DEFAULT_TRAITS` trait, which STORY-1 storylets already read.
- **Feature:** SW5e's background feature name is the label; its social effect becomes the standing above. SW5e's background feats and equipment are left out (skills already cover the feats; kits stay by class).

| Background | KotOR skills | Faction +25 | Trait |
|---|---|---|---|
| Soldier (Military Rank) | Persuade + pick | republic_fleet | honorable |
| Mandalorian (Child of Mandalore) | Persuade + pick | mandalorians | hunter |
| Bounty Hunter (Ear to the Ground) | Stealth, Persuade | hunters_lodge | hunter |
| Criminal (Criminal Contact) | Stealth, Persuade | black_vulkars | corrupt |
| Urchin (City of Secrets) | Stealth, Persuade | hidden_beks | ruthless |
| Smuggler (Careful Selection) | Stealth, Persuade | the_exchange | corrupt |
| Noble (Position of Privilege) | Persuade + pick | none (extra starting credits, Open Decision 2) | diplomat |
| Scientist (Scientific Method) | Treat Injury, Computer Use | czerka_corp | scholar |
| Spacer (Well-Traveled) | Computer Use + pick | none | diplomat |
| Insurgent (Rebel Kinship) | two of Persuade, Stealth, Computer Use | wookiee_resistance | defector |
| Force Adept (Guided by the Force) | Awareness, Persuade | none | merciful |
| Jedi (Shelter of the Faithful) | Persuade + pick | jedi_order | merciful |
| Sith (Feared) | Persuade + pick | sith_academy | ruthless |

- **Force backgrounds are flavour only:** Jedi, Sith and Force Adept grant no Force power, no Force sensitivity and no induction step. The Force still comes through play (North Star; `jedi.py` for the companion, faction inductions for players).
- **Galaxy mode only:** server modes K1, K2 and combined all offer the page; the background is chosen once, like the world, and is shown in `!story`.

## Open Decisions (Ken)

1. Local co-op and single-player story mode: no background (vanilla chargen has no page for it), or a remote-menu step there too.
2. Noble's head start: extra credits (how many), or nothing beyond skills.
3. Whether a respec (`!respec`, V070-3) may change the background.

## Acceptance Criteria

- A new Galaxy character picks a background once after the world; old characters without one keep playing and are offered the page once.
- The two proficiencies show in skill values on host and guest; standing and trait seed appear in the faction and chronicle records.
- No background skips an induction, grants a Force power, or changes companion backgrounds.

## Negative & Edge-Case Checks

- A guest cannot set or change its own background; the server and host reject it.
- Unknown background ids are refused; `set_origin` on an unknown player does nothing.
- Picking the page twice (reconnect mid-menu) applies standing and trait only once.
- Species plus background on the same skill never gives more than one proficiency bonus.

## Validation

- pytest: `origins.py` table, `apply_background` idempotence, rival deductions, menu flow and old-record migration (**Phase 1 VERIFIED** via `tests/test_origins.py`, `validation/2026-12-10-origin1-phase1-backgrounds-verification.json`).
- **Phase 2 (C++ `coopsandbox set_origin` & proficiency skill bonuses):** Remains pending `COMBAT-2` proficiency bonus wiring in `#155` `engine/` lane.
- GTests: `set_origin` storage, character-sheet round-trip, skill proficiency by level. After the engine change: `tools/smoke_reone.py` (free and story) and `tools/friend_seat_bot_check.py`; one live Galaxy origin flow in a hidden game.
