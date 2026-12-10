---
id: FORMS-3
title: Lightsaber and Force Forms Earned Through Training, With Initiate/Adept/Master Mastery
repo: kotor-unscripted
milestone: v0.9.0-physics-combat
status: Todo
labels: enhancement, combat, d20, persistence, multiplayer, spec-sheet, repo:kotor-unscripted
source_ref: kotor-coop/engine/{src/libs/game/{d20/forms.cpp,gui/chargen.cpp,coopprogress.cpp,attack.cpp},include/reone/game/d20/forms.h}; KotOR II form progression (StrategyWiki, "KotOR II/Forms"); Star Wars Saga Edition Lightsaber Forms talent prerequisites; SW5e Lightsaber Forms (sw5e.com)
commits: -
validation: Pending
---

# [FORMS-3] Lightsaber and Force Forms Earned Through Training, With Initiate/Adept/Master Mastery

## Problem

Forms are far too easy to get. `forms::formsDue` (`forms.cpp`) grants them automatically by Force-class level: Shii-Cho and Force Channel at level 1, Soresu at 2, a line form at 4, Makashi at 6, a line form at 8, Niman at 10 and a line form at 12. It is called on level-up from `chargen.cpp:349` and in co-op progression from `coopprogress.cpp:119`. Each form gives its full FORMS-1 effect the moment it is granted. Unmodded KotOR II was already stricter: the first form came at level 11, and the rest came from prestige classes and the Lost Jedi. Ken wants forms to take extensive training to learn and real mastery to use well.

## Scope & Target Functions

- `forms.cpp` / `forms.h`: retire `formsDue` as an automatic grant. Add a per-form record for each character (`unlocked`, `rank`, `trainingPoints`) and the rank-scaling rules.
- `gui/chargen.cpp`, `coopprogress.cpp`: stop granting forms on level-up and use the new unlock path.
- `attack.cpp` and the FORMS-1 effect hooks (deflection modifiers, Redirect Shot, Potency/Mastery multipliers, form defence and attack modifiers): scale by rank.
- Training sources: teachers (Jedi or Sith NPCs, holocrons) and the ARENA-1 Combat Holodeck as a practice ground.
- Persistence: store the per-form records with the character's save and send them to the other player in `coopCharacterSheet`, next to `activeForm`. The quick wheel's per-machine `UserSettings` is not a valid store for this.
- Player2 companion (`kotor_player2/`): the companion learns and ranks up under the same rules, through its own fights and training, so its forms come from what it has lived through.

## Design & Contracts

- **Unlock.** A form becomes usable only after (a) the character meets its requirements and (b) a training source teaches it. Requirements follow the Saga Edition style: base attack bonus, Weapon Focus / Weapon Specialization (Lightsaber), and earlier forms at a given rank (for example Vaapad needs Juyo Master; Jar'Kai needs Niman).
- **Ranks.**
  - Initiate: about half the bonuses (rounded down) and the full penalties.
  - Adept: the full KotOR II bonuses.
  - Master: the full bonuses plus a mastery perk. Proposals: Shien's Redirect Shot moves to Master; Juyo's extra attack moves to Master; Soresu at Master adds +2 deflection.
- **Training points.** Earned only for meaningful use of the active form: hits and deflections against hostiles of challenge level near or above the character's own, kills of such foes, and finished holodeck drills (capped per day so they cannot be farmed). Fights against trivial enemies earn nothing.
- **Rank trials.** Moving to Adept and to Master each needs a trial: a duel at a teacher or a holodeck scenario, so mastery is shown and not just counted.
- **Visibility.** The action-bar tooltip shows rank and progress; floating text announces a rank-up.
- **Enemies.** `chooseEnemyForm` keeps working. Enemies are treated as having a rank set by their level and are not tracked.
- **Co-op.** The host is the authority over ranks and points. Guests receive them in the character sheet; a guest cannot raise its own rank.

## Open Decisions (Ken)

1. Pace: roughly how many real fights from unlock to Adept, and from Adept to Master.
2. Teachers: named NPCs on specific worlds, holocrons, the holodeck, or a mix.
3. Existing characters that already have forms from `formsDue`: keep them at Initiate, keep them at Adept, or remove them so they must be retrained.
4. Whether Force forms (Channel, Potency, Affinity, Mastery) follow the same training rules or stay tied to class and alignment as in KotOR II.

## Acceptance Criteria

- A new Jedi knows no forms until taught. Unlocking, training and passing trials raises a form from Initiate to Adept to Master, and its effects scale accordingly.
- Ranks and points survive save/load and reconnect, and match on host and guest.

## Negative & Edge-Case Checks

- Fights against trivial enemies, or repeated holodeck drills past the daily cap, earn no points.
- A guest cannot raise its own rank or points (the host rejects it).
- Old saves load and are migrated as decided in Open Decision 3.
- An Initiate form never gives more than the KotOR II bonus; penalties are never reduced below KotOR II values.

## Validation

- GTests: requirement checks, rank scaling of every FORMS-1 effect, point rules (trivial foe, daily cap), trials, migration of old saves, and character-sheet round-trip.
- Hidden-game 2-client check: train a form to Adept on the guest; the host agrees, and it survives a reconnect. Use Player2 (not a scripted stand-in) for the companion-training evidence.
- Friend checks after engine changes: `tools/smoke_reone.py` (free and story) and `tools/friend_seat_bot_check.py`.
