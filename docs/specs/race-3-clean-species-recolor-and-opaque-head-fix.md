---
id: RACE-3
title: Clean Species Recoloring, Eyes-Only Alien Dark Side, and Opaque RGB8 Head Texture Preservation
repo: kotor-unscripted
milestone: v0.9.0-mmo-pillars
status: Done
labels: bug, character, rendering
source_ref: engine/src/libs/game/{darksidecorrupt.cpp,species.cpp,object/creature.cpp,gui/chargen/portraitselect.cpp}, engine/test/game/species.cpp
validation: validation/2026-12-09-race3-clean-species-recolor-and-opaque-head-fix.json
---

# [RACE-3] Clean Species Recoloring, Eyes-Only Alien Dark Side, and Opaque RGB8 Head Texture Preservation

## Problem

Live CharGen and `manm26aa` OpenGL screenshots of `RACE-1` / `RACE-2` characters exposed five compounding visual defects across recolored species heads:

1. **Procedural UV capillary veins & blotches (`darksidecorrupt.cpp`):** `ridgedCapillaryVeins()` drew synthetic UV cracks (`alpha <= 0.68`) and value-noise blotches onto `ProceduralSkin` faces, looking noisy on Twi'lek and overriding BioWare/Obsidian hand-painted Dark Side artwork on Chiss/Mirialan/Zabrak.
2. **Hue wrap & eyelid mismatch (`darksidecorrupt.cpp`, `creature.cpp`, `portraitselect.cpp`):** Shortest-angle HSV hue interpolation from warm human skin (`22°`) toward Chiss Cobalt Blue (`216°`) wrapped through magenta (`300°`), landing violet (`236°`), while `CorruptionRegion::Eyelid` skipped species palette recoloring and `!heavyPalette` suppressed real BioWare Dark Side head textures (`pmha01d`, `pfha01d`) on heavy palettes.
3. **Uncolored Twi'lek lekku / Rodian crest / Cathar mane (`creature.cpp`):** `classifyMesh()` exempted `twilek` from skipping `hair` early, then fell through to `std::nullopt` instead of returning `CorruptionRegion::Skin`.
4. **Alien mesh Dark Side artifacts:** Procedural skin pallor/cracks on alien models without BioWare/Obsidian authored Dark Side textures (`twilek`, `wookiee`, `devaronian`, `duros`, `cathar`, etc.) degraded character quality; alien meshes should change eyes only across Dark Side stages while human/near-human species (`authoredDarkBase=true`) use genuine BioWare/Obsidian Dark Side textures tinted cleanly.
5. **Opaque DXT1 heads promoted into Weighted-Blended OIT (`darksidecorrupt.cpp:435`):** `synthesizeSpeciesTexture()` uploaded every synthesized texture as `PixelFormat::RGBA8` (`hasAlphaChannel == true`) even when the source TPC (`pmha01`, `pfha01`, `twilek_f01`, `p_juhanih01`, `p_baodurh01`) was opaque `DXT1`. `MeshSceneNode::isTransparent()` routed those head/lid/eye/hair meshes into the non-depth-writing OIT pass (`f_oit_model.glsl`), causing inner `tongue`/`teeth`/neck polygons and Juhani's ponytail to bleed visibly through the front of the face (`]` mouth bracket artifact in both Enhanced and Retail presets).

## Scope & Target Functions

- `engine/src/libs/game/darksidecorrupt.cpp`: remove `hash2d`, `valueNoise`, `ridgedCapillaryVeins`, and `shortestHueBlendDeg`; replace skin tinting with Rec.601 Photoshop `Color`-blend (`lumaOf`, `clipColor`, `setLum`, `recolorSkinPixel`); route `CorruptionRegion::Eyelid` through `recolorSkinPixel`; keep alien `!baseAlreadyDarkAuthored` skin identical across stages `0..4` while preserving `CorruptionRegion::Eyeball` Sith eye progression; preserve opaque `PixelFormat::RGB8` in `synthesizeSpeciesTexture()` when `!graphics::hasAlphaChannel(fmt)` and avoid DXT1 1-bit punchthrough zeroing in `decodeDxtRgba8()`.
- `engine/src/libs/game/object/creature.cpp`: return `CorruptionRegion::Skin` in `classifyMesh()` for `hair` on `twilek`, `rodian`, and `FurredDarkPelt` (`cathar`/`wookiee`); remove `!heavyPalette` gate so Chiss/Mirialan/Zabrak use real BioWare/Obsidian Dark Side textures; widen neutral vanilla human fast-path (`stage == 0 && (!speciesSpec || (speciesSpec->id == "human" && _speciesLook.skinVariant == 0))`).
- `engine/src/libs/game/gui/chargen/portraitselect.cpp`: remove `!heavyPalette` gate so CharGen 2D portrait preview matches live `Creature` dark-base selection.
- `engine/src/libs/game/species.cpp`: update alien-mesh `notes` strings to match eyes-only Dark Side behavior.
- `engine/test/game/species.cpp`: add unit assertions covering zero procedural veins, identical alien skin stages `0..4`, eyelid recoloring, Cobalt Blue Chiss (`B > G >= R`), authored Dark IV Chiss continuity, Zabrak crimson + tattoo protection, and `RGB8` vs `RGBA8` output pixel format preservation.

## Design & Contracts

- **Format Preservation Contract:** `synthesizeSpeciesTexture()` outputs `PixelFormat::RGB8` whenever `!graphics::hasAlphaChannel(source.pixelFormat())` (`DXT1`, `RGB8`, `BGR8`) and `PixelFormat::RGBA8` only when `graphics::hasAlphaChannel(source.pixelFormat())` (`DXT5`, `RGBA8`, `BGRA8`). All KotOR head TPCs have power-of-2 widths `>= 64`, keeping `RGB8` row stride a multiple of 4 bytes and keeping `MeshSceneNode::isTransparent()` `false` so head/eye/lid/hair meshes render in the depth-writing opaque PBR/retro pass.
- **Photoshop Color-Blend Recolor Contract:** `setLum(hsvToRgb(pal.targetHueDeg, sOut, 1.0f), targetY)` preserves original sculpted facial shading luminance while preventing purple/magenta hue wrap on blue/teal/cyan palettes.
- **Alien Eyes-Only Dark Side Contract:** Species without authored BioWare/Obsidian Dark Side head textures (`!baseAlreadyDarkAuthored`) produce byte-identical `Skin` pixels for Dark Side stages `0..4` while shifting irises toward crimson/sulfur-amber via `CorruptionRegion::Eyeball`.

## Acceptance Criteria

- Chiss Cobalt Blue (`pmha01`, `pfha01`) renders in true blue with matching eyelids, genuine BioWare Dark IV head veins, and zero dark mouth bracket or purple cast in both CharGen and live gameplay.
- Twi'lek Teal (`twilek_m`) and Emerald (`twilek_f`) render seamlessly across face, both lekku, ears, and eyelids, changing only eyes at Dark IV, with zero green/crack artifacts or mouth bleed-through.
- Cathar (`p_juhanih`) shows zero ponytail cheek bleed-through, and Zabrak (`p_baodurh`) preserves dark tattoos over crimson skin without OIT polygon seams.
- Neutral vanilla Human binds unmodified retail textures directly at stage `0`.

## Negative & Edge-Case Checks

- `DXT1` and `RGB8` inputs to `synthesizeSpeciesTexture()` strictly return `PixelFormat::RGB8` (`!hasAlphaChannel`), whereas `DXT5` and `RGBA8` preserve `PixelFormat::RGBA8`.
- Alien `Skin` pixels (`twilek`, `wookiee`, `devaronian`) remain identical between Stage `0` and Stage `4` with zero spatial UV noise (`darkCheek[0] == darkCheek[15]`).
- Non-skin pixels (Twi'lek silver headband `140,140,140`, Bao-Dur dark tattoo `30,26,24`, hair root `12,12,12`, and Duros crimson eye texels) stay unmodified.

## Validation

- Incremental `engine.exe` + `tests.exe` build (`6/6`) staged (`sha256: 012754d630e4885dd9d843cbf03af257516ddd9977851787e4e34c892b79f956`, `3` copies).
- Focused `*Species*` C++ GTests: `9/9 PASSED` (`0 ms`..`2 ms`, `3` suites).
- Full C++ GTest suite: `4209 PASSED, 13 SKIPPED, 0 FAILED` across `626` suites (`61445 ms`).
- Spec schema validation (`pytest tests/test_spec_sheets.py`): `5/5 PASSED` (`5.19 s`).
- Live headless OpenGL CharGen + 7-species showcase (`tools/species_darkside_showcase.py`) + 2-client `--single-port-mux` probe (`tools/race2_multiplayer_species_probe.py`): `ok: true`, `ORPHAN_ENGINE_COUNT=0`; visual inspection confirmed clean Chiss Cobalt Blue Neutral & BioWare Dark IV, seamless Twi'lek Teal face/lekku/eyelids with eyes-only Dark IV, and complete elimination of OIT mouth bracket and cheek/forehead bleed-through artifacts (`validation/2026-12-09-race3-clean-species-recolor-and-opaque-head-fix.json`).
