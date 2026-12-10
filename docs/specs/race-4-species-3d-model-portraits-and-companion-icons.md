---
id: RACE-4
title: Species 3D-Model Studio Portraits and Native Companion Icon Wiring
repo: kotor-unscripted
milestone: v0.9.0-mmo-pillars
status: Done
labels: enhancement, character, ui
source_ref: engine/include/reone/game/darksidecorrupt.h, engine/src/libs/game/{darksidecorrupt.cpp,object/creature.cpp,gui/chargen/portraitselect.cpp}, engine/test/game/species.cpp
validation: validation/2026-12-10-race4-species-3d-model-portraits.json
---

# [RACE-4] Species 3D-Model Studio Portraits and Native Companion Icon Wiring

## Problem

Retail `swpc_tex_gui.erf` only provides `po_*` small portrait textures for human PC heads (`po_pfh*` / `po_pmh*`) and companion NPCs, leaving 14 of the 23 playable species (plus Female Wookiee) with zero native `po_*` icons and 5 additional species/genders (`zabrak`, `cathar`, `miraluka`, `echani` Female, `wookiee` Male) unwired from their genuine BioWare/Obsidian companion portraits (`po_pbaodur`, `po_pjuhani`, `po_pvisas`, `po_phandm`, `po_pzaalbar` / `po_phanharr`). Whenever `Portraits::getTextureByAppearance()` failed to match a non-human appearance (`47`, `48`, or Tier 2), CharGen and in-game HUD portrait slots fell back to a palette-tinted human portrait (such as a teal flattop human soldier next to a Twi'lek 3D bust). Additionally, `PortraitSelection::getCharacterModel()` framed the CharGen 3D preview via `camerahook` rather than `head_g`, shifting Tier 2 heads (`n_gran`, `n_sullustan`, `n_duros`, `n_wookiem`) vertically by 11–15 cm.

## Scope & Target Functions

- `engine/include/reone/game/darksidecorrupt.h`: declare `SpeciesPortraitMode` (`NativePcHuman`, `NativeCompanion`, `ModelRendered`), `SpeciesPortraitResolution`, `resolveSpeciesPortraitPolicy()`, `compositePortraitPixelsRgb8()`, and `compositeRenderedPortraitToTexture()`.
- `engine/src/libs/game/darksidecorrupt.cpp`: implement the 23-species portrait routing policy and pure-CPU 2x-supersampled portrait compositor supporting premultiplied hardware alpha and top/left/right border-seeded BFS black-void removal (`< 0.006f`) over KotOR's cool-slate radial backdrop, handling both `RGBA8` and `GL_FLOAT` `RGBA16F`/`RGBA32F` GPU readbacks.
- `engine/src/libs/game/object/creature.cpp`: implement `renderSpeciesModelPortrait()`, `resolveNativePcHumanOverride()`, and non-throwing `resolveAndSynthesizeSpeciesPortrait()`, rendering offscreen `256x256 -> 128x128` 3D bust icons using `cghead_light` (activated via two-pass `sg.update(0.5f)`), unparented `glm::lookAt` centered toward posed `head_g`, and `weak_ptr` caching keyed by rendering context and look attributes; wire both `Creature::loadAppearanceProperties()` and `Creature::refreshSpeciesAndDarkSideVisuals()` (the single upstream source for all 8 portrait UI consumers).
- `engine/src/libs/game/gui/chargen/portraitselect.cpp`: guard `loadCurrentPortrait()` from overwriting non-`NativePcHuman` icons on `<`/`>` clicks, and upgrade `getCharacterModel()` vertical framing to prefer attached head `head_g` before `camerahook`.
- `engine/test/game/species.cpp`: add `SpeciesPortraitPolicy` (all 23 species x both genders) and `SpeciesPortraitCompositor` (alpha, SSR opaque-black BFS interior preservation, and HDR `RGBA16F` compositing) GTests.

## Design & Contracts

- **Unified Portrait Chokepoint Contract:** Populating `Creature::_portrait` via `resolveAndSynthesizeSpeciesPortrait()` updates CharGen `PortraitSelection`, main HUD, co-op party HUD, InGameMenu, PartySelect, Character, Abilities, and ItemBacking uniformly with zero static binary `.tga` bloat in git.
- **3D Studio Renderer Framing & Lighting Contract:** Offscreen capture executes in dedicated scratch scene `"__species_portrait"` guarded by `thread_local` recursion prevention, `isNoGpuMode()`, and real `SceneGraphs`/`Context` checks; aims `glm::lookAt` horizontally toward `mix(baseXY, headXY, 0.35f)` from `camerahookm`/`camerahookf` so wide/forward skulls (e.g. Rakata crests, Gran eyestalks) stay unclipped inside `1:1` ortho bounds (`scale` in `[0.175, 0.295]`), and calls `sg.update(0.5f)` twice to fade `cghead_light` lights to full `1.0` strength before restoring draw/read framebuffers.
- **K1-Only Graceful Fallback Contract:** When K2 companion textures (`po_pbaodur`, `po_pvisas`, `po_phandm`) are absent, `resolveAndSynthesizeSpeciesPortrait()` automatically falls through to `renderSpeciesModelPortrait()` cleanly.

## Acceptance Criteria

- All 23 playable species (both genders, all skin palettes, and Dark Side stages `0..4`) display species-authentic 2D icons across CharGen and all in-game HUD/menu surfaces.
- Alien species without native icons render crisp upright `128x128` 3D bust icons matching exact chosen skin color, head variant, and Sith eye progression over KotOR's cool-slate studio gradient, with zero clipped horns, lekku, eyestalks, craniums, or chest-crease holes.
- Species with native companion icons (`zabrak`, `cathar`, `miraluka`, Female `echani`, Male `wookiee`) use their genuine BioWare/Obsidian portraits (including `po_phanharr` for Male Wookiee obsidian variant `4` and `d1`/`d2` Dark Side portraits where available).
- Clicking `<`/`>` face arrows in CharGen never overwrites an alien species icon with a human face.

## Negative & Edge-Case Checks

- `isNoGpuMode()`, `TestEngine` mocks, recursive `"__species_portrait"` loads, and missing `appearance.2da` skip offscreen rendering safely without crashes or GL errors.
- SSR-opaque backgrounds (`a = 1.0`) flood-fill ONLY from top, left, and right borders (`< 0.006f`), keeping bottom-edge dark armor/leather creases and interior pupils/hair untouched.
- Non-finite HDR float channels (`NaN`/`Inf` and values `> 1.0`) sanitize deterministically to valid `[0, 255]` `RGB8` pixels.

## Validation

- Incremental build (`--parallel 8`) of `engine.exe` + `tests.exe` staged (`sha256: 35726883b428583172ea8bfe43b39a76637cec5e18f739fed7c9a66fc2819758`).
- Focused `*Species*` GTests: `11/11 PASSED`; full C++ GTest suite and `pytest tests/test_spec_sheets.py` passed (`0` failures).
- Headless Enhanced OpenGL CharGen + `manm26aa` HUD inspection verified Male Twi'lek Teal Dark IV, all 28 species/gender/variant contact-sheet tiles (no clipped Rakata crest, Gran/Rakata eyestalks, or dark vest cutouts), live HUD party icon, and 2-client `--single-port-mux` probe (`tools/race2_multiplayer_species_probe.py`) with `ORPHAN_ENGINE_COUNT=0` (`validation/2026-12-10-race4-species-3d-model-portraits.json`).
