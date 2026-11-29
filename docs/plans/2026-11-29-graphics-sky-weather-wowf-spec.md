# KotOR 1 Enhanced OpenGL Overhaul — Volumetric Sky, Dynamic Weather, Wet Surfaces & `WoW: Forever` Pass (Steps F1–F3)

> **Target Branch:** [`KennyG1990/kotor-coop-player2`](https://github.com/KennyG1990/kotor-coop-player2/tree/self-directed-levelup) (`self-directed-levelup`)  
> **Companion Telemetry Record:** [`../../validation/2026-11-29-graphics-weather-wowf-summary.json`](../../validation/2026-11-29-graphics-weather-wowf-summary.json)

---

## 1. Architecture Summary

This overhaul upgrades `reone`'s OpenGL Retro/Enhanced pipeline cleanly behind existing `--atmosphere` / `gfx` switches without mutating retail defaults or Star-Forge/space interiors:

1. **Step F1 — Physical Atmosphere & 3D Volumetric Clouds (`glsl/i_sky.glsl`, `glsl/i_water.glsl`):**
   - Replaced flat 2D painted skybox domes on open worlds (`danm14aa`, `tat_m18aa`, `unk_m41aa`, `korr_m33aa`, `tar_m02ab`) with spherical shell Rayleigh/Mie scattering, Henyey-Greenstein multi-scattering cumulus raymarching, cirrus jet-stream streaks, twin-sun Tatooine discs, and sky-reflected ocean waves.
   - Kept Endar Spire / deep-space interiors (`_atmosParams.x == 0`) strictly untouched.
2. **Step F2 — Real-Time Sky Motion, 8-Mode Dynamic Weather & Wet Characters:**
   - **Live Time Fix:** `Game` calls `SceneGraph::updatePresentation(dt)` rather than `SceneGraph::update(dt)`. Moving `_forceSightPhase` and `_atmosTime += dt` into `SceneGraph::updatePresentation(dt)` (`src/libs/scene/graph.cpp`, guarded by `_updateRoots`) unblocked live sky cloud advection (`driftKm`), internal cloud churn, water ripples/waves, grass wind gusts, and rain animation.
   - **Uniform & `.are` Plumbing:** Added `weatherOverride` (`auto|off|clear|overcast|rain|storm|lightning|sandstorm|snow`), `gfx weather <mode>`, and `"weather"` JSON serialization (`include/reone/graphics/options.h`, `src/libs/graphics/preset.cpp`); wired `Area::loadBehaviourFlags` -> `ISceneGraph::setAreaWeather` (`src/libs/game/object/area.cpp`, `include/reone/scene/graph.h`); added `uWeatherParams` & `uWeatherConfig` globals (`include/reone/graphics/uniforms.h`, `glsl/u_globals.glsl`).
   - **Seamless Cylindrical Precipitation & Multi-Azimuth Storm Lightning (`glsl/f_pp_volcomp.glsl`, `glsl/i_sky.glsl`, `glsl/f_pp_volumetric.glsl`):** Replaced sphere-projected `viewPerp` precipitation with 4-layer cylindrical parallax shells gated by `sShadowMap` roof visibility (`precipShadowVis`), added warm desert ochre sandstorm sky tinting, and added 3-azimuth (`0°`, `±145°`) storm lightning cells and bolts.
   - **Wet World & Wet Characters (`glsl/f_rtr_opaqmodel.glsl`):** Added terrain puddles (`puddleMask`) + dynamic `waterRainRipples` + SSR `reflectivity` + overcast `sunCloudTrans` glare gating, plus outdoor character wetness (`isChar = isFeatureEnabled(FEATURE_OBJECTLIGHTS)`): roof/wind shelter gating, downward gravity rivulets (`charRivulet`), close-up raindrop micro-normals, porous cloth darkening & chroma saturation, water-film clearcoat fallback for outfits without external `_m` maps, and dual-lobe wet skin specular.
3. **Step F3 — `WoW: Forever` (`wowf` `1.60.1.71139`) Read-Only Audit & Shader Pass:**
   - Audited an installed Direct3D 12 `SM6` (`vrs:2`, `bary:1`, `mesh:1`, `pull:1`) *World of Warcraft: Forever* client (`wowf` `1.60.1.71139`) read-only (`Config.wtf` CVars + engine render symbols including `ParticulateVolumeWeather`, `CWeatherLightningManager`, `useSkyFogColor`, `HeightFogBlendPercent`, `LiquidTypePBRWater`, `AreaLiquidShoreDistanceField`, `CascadedShadowMap`, `assaoDetailShadowStrength`).
   - **Sky-Driven Valley/Height Fog (`skyEvalWeatherFog` in `glsl/i_sky.glsl` -> `glsl/f_rtr_opaqmodel.glsl` & `glsl/f_rtr_grass.glsl`):** Unifies distant terrain, grass, and storm/desert sky haze vertically.
   - **Weather-Coupled Ocean Reflections (`waterSampleSkyWeather` in `glsl/i_water.glsl`):** Syncs reflected clouds to wind direction, suppresses clear-day sun glints under overcast, and layers animated coastal surf crests.
   - **Multi-Bounce GTAO & Detail Crevice Shadows (`glsl/f_pp_aoapply.glsl`):** Contrast-shapes GTAO (`pow(..., 1.26)`), adds chromatic `multiBounceAO`, and couples `detailCrevice` contact shadows.
   - **5-Tap Catmull-Rom TAA + Karis Resolve (`glsl/f_pp_taa.glsl`):** Eliminates bilinear history soften and HDR lightning/specular fireflies (`gfx aa taa`).

---

## 2. Hard Compiler, Shader & Test Guardrails

1. **Zero `#include` substring inside `glsl/i_sky.glsl` or `glsl/i_water.glsl`:** `Shaders::initShader` concatenates includes without deduplication, and `test/graphics/shadersemantics.cpp` enforces `find("#include") == npos` on both files — never place `#include` there even in comments.
2. **Keep `AntiAliasing::SMAA` on `GraphicsPreset::Enhanced`:** `test/graphics/preset.cpp` asserts `Enhanced` selects `SMAA`. Users or harnesses can opt into `gfx aa taa` cleanly without breaking preset invariants.
3. **Outdoor Weather Interior Gate (`tar_m02ab` caveat):** BioWare's `.are` `Flags` mark `tar_m02ab` (`Upper City North`) as `isInterior() == true` (`Area::loadBehaviourFlags` -> `_areaWeather.interior`), so `SceneGraph` keeps weather disabled there unless unlocked explicitly, whereas `tar_m02aa` (`isInterior() == false`) receives rain & wet SSR (except under high canopies beyond the sun shadow cascade).

---

## 3. Verified Validation Summary

- **Unit & Semantics Tests (`tests.exe`, filtered Graphics/Scene/Shader/Surface suite):**
  - Step F2: **`271 / 271` passed**
  - Step F3: **`272 / 272` passed** (`903 ms`, exit `0`, including `StepF2WeatherShader` and `StepF3WowForeverShader`)
  - *(Unfiltered `tests.exe` omitted because unrelated savegame tests hang in headless runs.)*
- **`1920x1080` Headless OpenGL Verification (`shader_errors: []`, all frame times `< 6.7 ms`):**
  - **Sky motion (`danm14aa`):** `MAD(0->3s) = 32.028 (86.99%)`, `MAD(0->6s) = 41.362 (90.35%)`.
  - **Wet character (`danm14aa` close-up):** `clear` vs `rain` character ROI `MAD = 17.125 (74.43%)` (`4.433 / 4.686 / 4.911 ms`).
  - **Sky/Height Fog (`tat_m18aa` sandstorm):** Before vs After horizon ROI `MAD = 9.893 (80.38%)` (`5.205 ms`).
  - **Catmull-Rom TAA vs SMAA (`danm14aa`):** `5.822 ms` vs `5.730 ms` (`MAD = 10.94`, `72.33%`).
  - **Indoor Space Safety (`end_m01aa`):** `off` vs `lightning` full-frame `MAD = 0.001 (0.0%)` (`3.153 / 3.164 ms`).
