---
id: FORMS-4
title: Additional Lightsaber Forms From Star Wars Saga Edition and SW5e (Djem So, Vaapad, Jar'Kai, Sokan, and SW5e Candidates)
repo: kotor-unscripted
milestone: v0.9.0-physics-combat
status: Todo
labels: enhancement, combat, d20, networking, spec-sheet, repo:kotor-unscripted
source_ref: kotor-coop/engine/{src/libs/game/d20/forms.cpp,include/reone/game/d20/forms.h,src/libs/resource/k2merge.cpp,include/reone/net/protocol.h,src/libs/game/gui/actionbar.cpp}; Star Wars Saga Edition, Lightsaber Forms talent tree (Jedi Academy Training Manual); SW5e Player's Handbook, Lightsaber Forms (sw5e.com/characters/customizationOptions/lightsaberForms)
commits: -
validation: Pending
---

# [FORMS-4] Additional Lightsaber Forms From Star Wars Saga Edition and SW5e

## Problem

The mod has KotOR II's seven lightsaber forms (Shii-Cho, Makashi, Soresu, Ataru, Shien, Niman, Juyo) and four Force forms. The Star Wars d20 books and the SW5e rules (the reference Ken named) have more. Ken wants extra forms added, learned through FORMS-3 training. Trakata is excluded by Ken's decision.

## Scope & Target Functions

- `forms.h` / `forms.cpp`: new form IDs, effects, visual specs, short names, requirements, and `chooseEnemyForm` entries. `isForm` / `isSaberForm` currently test one contiguous row range (`kShiiCho..kMastery`), so they must become a table lookup because new rows will not be contiguous.
- `k2merge.cpp` and FORMS-1's standalone injection: append new spells.2da rows (user type 6), icons and strings, in both merged and plain-KotOR modes.
- `protocol.h`: the active form is sent in a 4-bit field (`kProgressFormMask = 0xF0`), and `decodeProgressForm` accepts values 1-11. Phase 1 adds four forms, which uses exactly 15 of the 16 values and leaves no room. Widen the field to a byte in a protocol revision now, and bump `coopBuildVersion`, so later forms do not need another wire change.
- `actionbar.cpp`: new forms list automatically once they are spells the leader knows (FORMS-2).

## Design & Contracts

**Phase 1: Saga Edition forms.** The KotOR versions are adapted to KotOR's round-based d20 combat. Proposals:

- **Djem So** (Form V, attacker's line): once per round, when hit by a melee attack, make a free counter-attack. Requires Shien Adept.
- **Vaapad** (Form VII mastery): threat range +1 while active, without Juyo's defence penalty growing further. Requires Juyo Master, Weapon Focus and Weapon Specialization (Lightsaber), and base attack bonus +12. Canon treats Vaapad as risky to the user; a dark-side pull is optional.
- **Jar'Kai** (two blades): with a lightsaber in each hand, extra defence and doubled blaster-deflection bonus. Requires Niman.
- **Sokan** (mobility): more combat movement speed and defence while moving, plus a dodge against one melee attack per round. Requires Soresu Adept and Dexterity 14 or higher.

**Phase 2: SW5e candidates, for Ken to choose.** Paraphrased from SW5e, to be adapted:

- **Drallig:** reposition (leap away) when an enemy closes in.
- **Ishu:** free movement to stay beside an ally (fits co-op).
- **Vonil:** after you hit, a nearby ally gets an immediate attack on the same target (strong co-op fit).
- **Ysannanite:** shooting a blaster at close range without the usual penalty (saber and blaster hybrid).
- **Twilight:** briefly hidden from one adjacent enemy.
- **Trispzest:** advantage against frightened enemies.
- **Bakuuni Hand:** unarmed strikes and shoves alongside the blade.
- Aqinos is left out because it needs SW5e "tech powers", which KotOR does not have. Trakata is left out by Ken's decision.

**Rules for every new form:** the same Initiate/Adept/Master scaling and training rules as FORMS-3. Rules text from the books is paraphrased, never copied.

## Acceptance Criteria

- Djem So, Vaapad, Jar'Kai and Sokan can be taught, trained and used. Their effects work, appear in the action bar with icons and names, show stance auras, and sync between host and guest.
- The active-form field carries every form ID without loss, and old builds are refused cleanly by the version check.

## Negative & Edge-Case Checks

- Jar'Kai gives nothing unless a lightsaber is in each hand.
- Djem So's counter-attack cannot trigger itself or chain with Shien's Redirect Shot.
- Unknown or out-of-range form IDs from the network decode to "no form" without crashing.
- Plain KotOR (no `--k2game`) gets the new rows through the standalone injection.

## Validation

- GTests: each new form's effect, requirement checks, the widened field's encode/decode round-trip including invalid values, and table-based `isForm`.
- Hidden-game 2-client check: one character in each new form, auras and floating text match on both clients; look at the captured frames before reporting.
- Friend checks after engine changes: `tools/smoke_reone.py` (free and story) and `tools/friend_seat_bot_check.py`.
