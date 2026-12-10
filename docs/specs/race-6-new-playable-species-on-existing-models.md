---
id: RACE-6
title: New Playable Species on Existing Game Models (Selkath, Ithorian, Jawa, Gamorrean; Droids Researched)
repo: kotor-unscripted
milestone: v0.9.0-mmo-pillars
status: Todo
labels: enhancement, character, graphics, networking, spec-sheet, repo:kotor-unscripted
source_ref: kotor-coop/engine/{include/reone/game/species.h,src/libs/game/species.cpp,src/libs/game/object/creature.cpp,src/libs/game/gui/chargen.cpp,include/reone/net/protocol.h}; KotOR and KotOR II appearance.2da (modeltype column); SW5e (sw5e.com), Species (Selkath, Ithorian, Jawa, Gamorrean, Droid classes), as inspiration
commits: -
validation: Pending
---

# [RACE-6] New Playable Species on Existing Game Models (Selkath, Ithorian, Jawa, Gamorrean; Droids Researched)

> **Approved by Ken, 2026-12-10** ([#182](https://github.com/KennyG1990/kotor-unscripted/issues/182)): greenlit as drafted. Each "Flag for Ken" and Open Decision below is settled as listed in #182's ruling comment: the drafted or recommended option, or SW5e's rule as written where none was drafted.

## Problem

SW5e lists many species KotOR's world already shows as NPCs: Selkath on Manaan, Ithorians, Jawas, Gamorreans, and droids. Players ask for them, but the RACE-1 registry only knows two kinds of body: Tier 1 (full armour, head swap) and Tier 2 (fixed attire with full animations). These NPC models are a third kind, and whether they can carry weapons and play the player's animations is unknown. This spec is mostly a feasibility gate; it should be scheduled after RACE-5.

## Reconciliation

- **Exists, reused:** the species registry (`SpeciesSpec`, `allPlayableSpecies`, `findPlayableSpecies`), `SpeciesLook` replication (RACE-2), the chargen species picker (`gui/chargen.cpp`), `coopsandbox set_species`, RACE-4 portraits, RACE-3's eyes-only rule for aliens, and RACE-5's trait table (new species add rows there, not a new trait system).
- **Checked in the game data (appearance.2da):** Selkath `N_Selkath` (rows 40, 259, 260, 323, 335, 336), modeltype L; Ithorian `C_Ithorian` (72, 243, 244), S; Jawa `C_Jawa` (73), S; Gamorrean `C_Gammorean` (68, 240-242, 337), S. Droids: protocol `C_DrdProt`, assassin `C_DrdAssassin`, war `C_DrdWar` (L); astromech `C_DrdAstro` (F). No Bothan model exists in KotOR or KotOR II, so Bothan is out of scope. The existing Tier 2 species (Bith, Duros, Rodian, Wookiee) are F and Twi'lek is B.
- **Engine fact:** `Creature::parseModelType` maps S and L to `ModelType::Creature`, F to `ModelType::Droid` and B to `ModelType::Character`. Every candidate except the astromech goes down the creature path, which neither RACE-1 tier uses.
- **Not duplicated:** no second registry, picker, replication field or portrait pipeline; one new tier value in `SpeciesTier`.

## Scope & Target Functions

- Phase 0 (gate): in a hidden game, spawn each candidate as the player via a test-only appearance swap and record: weapon attachment (melee, blaster, lightsaber), combat and Force animations, run and walk, armour-slot visuals, head and dialogue camera framing. Results decide which species go to Phase 1.
- Phase 1: `species.h` `SpeciesTier::Tier3CreatureModel` and registry rows for the species that passed; `creature.cpp` appearance selection for the new tier (whole-body appearance row, no head swap, attire fixed like Tier 2); `chargen.cpp` picker entries; RACE-4 portraits; RACE-5 trait rows.
- `protocol.h` / `coopBuildVersion`: new species ids must be refused by old builds.

## Design & Contracts

- **Body:** Tier 3 behaves like Tier 2 for equipment (armour gives its stats but does not change the body model) and like Tier 1 for the dark side only where a head texture exists; otherwise the RACE-3 eyes-only rule or no corruption visual.
- **Size:** Jawa is small (KotOR size affects unarmed die in `getUnarmedDamageDie`); the others are medium.
- **Traits (via RACE-5's table and COMBAT-2's conversions):** Selkath claws 1d4 unarmed with finesse, plus a poisoning claw strike (Fortitude save at COMBAT-2's DC, once per short rest); Gamorrean +1 HP per level, advantage on Fortitude saves (SW5e's Constitution saves), Savage Attacks, melee proficiency; Ithorian Sonic Scream (4.5 m cone, Will save, 2d6 sonic rising to 4d6 at level 5, 6d6 at 11, 8d6 at 17, uses = proficiency bonus per long rest) and Call for Peace (enemies within 3 m have disadvantage on attacks against your allies for 6 s, once per short rest); Jawa Grovel, Cower and Beg (allies have advantage on attacks against enemies within 3 m of you for 6 s, once per short rest) and the Undersized drawback (no two-handed martial weapons). Tech-power traits (Selkath, Jawa) are dropped: KotOR has no tech powers.
- **Droids:** SW5e droids are full species with their own rules (no Force, repair instead of healing). KotOR already separates droid classes (`ClassType::CombatDroid`, `ExpertDroid`). Playable droids are researched in Phase 0 only and need their own spec if they pass; that spec would reuse DROID-1's droid protocols (drafted for droid mercenaries in the same SW5e pass), not build a second set.
- **Lore:** a player Selkath, Jawa or Gamorrean is plausible on any world the Persistent Galaxy offers; a Force-sensitive one follows the normal Force-through-play rules.

## Open Decisions (Ken)

1. Which species to pursue after Phase 0 (survey question 13 on new species art).
2. Whether to accept species without lightsaber animations as non-Force only, or drop them.
3. Playable droids: a separate spec, or out of scope.

## Acceptance Criteria

- Phase 0 produces, per candidate, a short findings note with captured frames from a hidden game and a pass or fail for weapons, animations and camera.
- Each species that passed is pickable in chargen and by `set_species`, renders the same on host and guest, has a portrait, and gets its RACE-5 traits when that option is on.

## Negative & Edge-Case Checks

- A failed candidate never appears in the picker or in `findPlayableSpecies`.
- Old builds joining a host with a Tier 3 player are refused by the version check, not shown a broken model.
- Equipping armour on a Tier 3 species never swaps the body model or hides it.
- Dialogue cameras that assume a humanoid head height are checked for the Jawa and the Gamorrean.

## Validation

- Phase 0: hidden-game captures per candidate, kept as evidence on the issue.
- Phase 1: GTests for registry rows and tier selection, `SpeciesLook` round-trip with new ids; after the engine change, `tools/smoke_reone.py` (free and story) and `tools/friend_seat_bot_check.py`.
