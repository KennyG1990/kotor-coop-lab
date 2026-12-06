---
id: RACE-1
title: Playable Tier 1 & Tier 2 Species Registry and Dark Side Corruption Pipeline
repo: kotor-coop-player2
milestone: v0.8.0-mmo-hardening
status: Done
labels: enhancement, character, graphics
source_ref: kotor-coop-player2/include/reone/game/{species.h,darksidecorrupt.h,portrait.h,portraits.h,object/creature.h}, kotor-coop-player2/src/libs/game/{species.cpp,darksidecorrupt.cpp,portraits.cpp,coopgame.cpp,coopreplication.cpp,object/creature.cpp}, kotor-coop-player2/test/game/species.cpp, kotor-coop/tools/species_darkside_showcase.py
commits: kotor-coop@uncommitted, kotor-coop-player2@uncommitted
validation: VERIFIED (4119 passed, 13 skipped, 0 failed across 608 C++ test suites including all 6 SpeciesRegistry/SpeciesDarkSide/SpeciesCreatureAlignment tests; live Combined K1+K2 OpenGL manm26aa showcase verified all 23 listed species and Neutral 50 vs Dark Side 0 across 7 T1+T2 representatives with ORPHAN_ENGINE_COUNT=0).
---

# [RACE-1] Playable Tier 1 & Tier 2 Species Registry and Dark Side Corruption Pipeline

## Problem

`[REPRODUCED]` Vanilla KotOR restricts player creation to Human heads and omits playable alien options, while pre-RACE-1 `reone` (`creature.cpp`, `portraits.cpp`) never queried `heads.2da` `headtexe..headtexvvve` or `portraits.2da` `baseresrefe..baseresrefvvve` columns — meaning even standard Humans showed zero Dark Side skin/eye corruption in-game. Translating Dark Side corruption cleanly across heterogeneous alien anatomy requires studying BioWare's (`PFHA01D1..D`) and Obsidian's (`P_Bao_DurHD1..2`, `P_VisasHD01..02`, `P_HandmaidenHD1..2`) authored corruption art first so skin chroma drains cleanly, fur/pelts darken rather than bleach white, crimson Chiss/Duros eyes and metallic headbands/clothing stay intact, and Tier 2 bipedal aliens keep full lightsaber/blaster/Force locomotion (`ModelType::Droid` -> `S_Male02`/`S_Female02`).

## Scope & Target Functions

- `kotor-coop-player2/include/reone/game/{portrait.h,portraits.h}` & `src/libs/game/portraits.cpp`: `Portrait::resRefE..resRefVVVE`, 2-arg `IPortraits::getTextureByIndex(..., darkSideStage)` and `getTextureByAppearance(..., darkSideStage)`
- `kotor-coop-player2/include/reone/game/species.h` & `src/libs/game/species.cpp`: `SpeciesTier`, `DarkSideMode`, `SpeciesPalette`, `SpeciesSpec`, `SpeciesLook`, `allPlayableSpecies()`, `findPlayableSpecies()`, `darkSideStageFromGoodEvil()`, `resolveAuthoredHeadDarkCandidates()`, `resolveAuthoredHeadDarkTexture()`
- `kotor-coop-player2/include/reone/game/darksidecorrupt.h` & `src/libs/game/darksidecorrupt.cpp`: `CorruptionRegion`, `transformSpeciesAndDarkSideRgba()`, `synthesizeSpeciesTexture()` (built-in DXT1/DXT5/RGB/BGR/RGBA/BGRA decode, `"__species:"` cache-bypass naming)
- `kotor-coop-player2/include/reone/game/object/creature.h` & `src/libs/game/object/creature.cpp`: `_alignmentVisualsEnabled`, `_speciesLook`, `darkSideStage()`, `setGoodEvil()` / `adjustGoodEvil()` live refresh, `setSpeciesLook()`, `clearSpeciesLook()`, `refreshSpeciesAndDarkSideVisuals()`, `applySpeciesAndDarkSideTextures()`, `resolveSpeciesFemaleBody()`, Tier 1/Tier 2 resolution in `loadAppearanceProperties()`, `getBodyModelName()`, `getBodyTextureName()`, `getHeadModelName()`
- `kotor-coop-player2/src/libs/game/coopgame.cpp` (`specieslist`, `setspecies` targeting `_party.getLeader() ? _party.getLeader() : _party.player()`), `coopreplication.cpp` (`if (creature.speciesLook().empty())` guard), `test/game/species.cpp` (6 unit tests)
- `kotor-coop/tools/species_darkside_showcase.py` & `validation/2026-12-06-race1-species-darkside-showcase.json`: live Combined K1+K2 OpenGL verification harness

## Design & Contracts

- **Measured Authored Dark Side Rules (`PFHA01D1..D`, `P_Bao_DurHD1..2`, `P_VisasHD01..02`, `P_HandmaidenHD1..2`):** Stage thresholds follow KotOR's 0..4 progression (`>40 -> 0`, `<=40 -> 1`, `<=30 -> 2`, `<=20 -> 3`, `<=10 -> 4`). Authored Human progression exhibits a `-69.3%` chroma drain (`Sat 0.528 -> 0.163`), cold ash lift (`Lum 0.439 -> 0.589`), darkened charcoal eyelids, sulfur-amber/crimson irises, and branching micro-capillaries while preserving hair, teeth, and neckwear.
- **Canonical 23-Species Registry (`allPlayableSpecies()`):**
  - *Tier 1 Full-Armor (`10` species, `ModelType::Character` with full armor & robes):* `human`, `twilek`, `chiss`, `mirialan`, `echani`, `rattataki`, `zabrak` (`p_baodurh` -> male body `137`), `cathar` (`p_juhanih`), `miraluka` (`p_visash`), `devaronian` (`n_devh`, `supportsFemale=false`).
  - *Tier 2 Fixed-Attire Full-Anim (`13` species, `ModelType::Droid` using `S_Male02`/`S_Female02` supermodels & empty `fixedMaleBodyTex`/`fixedFemaleBodyTex` so multi-material MDLs such as `n_weeq` and `n_quarren` keep native per-mesh maps):* `wookiee`, `rodian`, `duros`, `trandoshan`, `tusken`, `rakata`, `aqualish`, `weequay`, `bith`, `quarren`, `gand`, `gran`, `sullustan`.
- **4-Mode Species Translator (`darksidecorrupt.cpp`) & Submesh Isolation (`creature.cpp`):**
  - `AuthoredBaseTint`: loads `heads.2da` / K1+K2 authored dark textures directly for vanilla humans and layers subtle/procedural veining on heavy chromatic palettes.
  - `ProceduralSkin`: HSV hue shift (with saturation floor lift for chromatic heavy palettes), stage-scaled chroma drain + cold ash pallor, and 2-octave domain-warped ridged capillary veins on `head*`/`face*`/`tent*`/`_ear_` meshes (`hair` also included exclusively on `twilek` since `twilek_f`/`twilek_m` store lekku in the `hair` mesh).
  - `FurredDarkPelt` (`wookiee`, `cathar`): Hanharr-calibrated monotonic darkening & desaturation (`ns` `-58%`, `nv` `-34%`) including `HairFlaps` rather than pale bleaching.
  - `MaskedWeathering` (`tusken`, `gand`): wrap/carapace weathering (`ns` `-35%`, `nv` `-20%`).
  - `CorruptionRegion::Eyelid` & `Eyeball`: preserves black pupils (`lum < 0.10`), preserves or dim-tints sclera, shifts irises to crimson (`chiss` even at Stage 0) or sulfur-amber/Sith crimson (`Stage >= 2`), and preserves `duros` crimson eye texels baked inside `N_Duros01` (`head` mesh without separate `eyeLA`/`eyeRA`).
- **Handoff to `RACE-2`:** Cross-epoch `protocol.h` wire serialization of `SpeciesLook` across connected peers and in-game CharGen UI species/palette selector + Dark Side alignment preview toggle remain scoped to `RACE-2`.

## Acceptance Criteria

- `allPlayableSpecies()` registers all 23 unique species (`10` T1 + `13` T2) with valid palettes, legal default models, and `specieslist` / `setspecies` console support targeting the active player/leader (`_party.getLeader()`).
- Changing alignment (`setalign` / `setGoodEvil`) or switching species live updates both the 3D rendered head/body/eyes/veins and the HUD portrait without detaching `_sceneNode` or clobbering weapons/masks/jumpsuits.
- Tier 2 aliens load their native multi-submesh MDL textures and share full saber/blaster/Force animations without T-pose locks.

## Negative & Edge-Case Checks

- Uninitialized `Creature` instances default to `_goodEvil == 0` with `_alignmentVisualsEnabled == false`, so `darkSideStage()` stays `0` until explicitly initialized or switched (`uninitialized_creature_zero_goodevil_does_not_corrupt_until_set`).
- `twilek` silver headband chrome (`s < 0.16 && v > 0.28`) and pitch-black hair roots (`12,12,12`) remain bitwise untouched across Stages 0..4 while skin desaturates monotonically.
- Pupils (`lum < 0.10`) remain dark on `Eyeball`, while `coopreplication.cpp` ignores `kFieldLook` head/body overrides when `!creature.speciesLook().empty()`.

## Validation

- `kotor-coop-player2/build/bin/tests.exe --gmock_verbose=error`: `4119 passed, 13 skipped, 0 failed` (`608` suites, `55123 ms`), including all 6 `SpeciesRegistry`, `SpeciesDarkSide`, and `SpeciesCreatureAlignment` tests.
- Staged `engine.exe` (`sha256: 321c4559aa578e62bde3603bc59c7dd8d5f52185e5e06a2261963e2d302ee34f`).
- Live Combined K1+K2 `manm26aa` OpenGL showcase (`tools/species_darkside_showcase.py`, `validation/2026-12-06-race1-species-darkside-showcase.json`): exited `0`, `species_count_listed=23`, `ORPHAN_ENGINE_COUNT=0`; visual inspection confirmed Neutral (`50`) vs Dark Side (`0`) across `Human`, `Twi'lek`, `Chiss`, `Zabrak`, `Cathar`, `Duros`, and `Wookiee` (`Zabrak` `skin=1` noted honestly as restrained warm tan rather than bright Maul-red due to `P_Bao_DurH` low base chroma in `organicMaskWeight`).
