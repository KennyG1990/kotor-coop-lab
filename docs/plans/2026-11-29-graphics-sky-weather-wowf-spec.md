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

---

## 4. Step F4 — Cloud De-Banding, Particulate Rain Needles & Sky-Coupled Hemisphere Irradiance (`2026-12-01`)

> **Companion Telemetry Record:** [`../../validation/2026-12-01-graphics-wowf-stepf4-summary.json`](../../validation/2026-12-01-graphics-wowf-stepf4-summary.json)

### Implemented Upgrades (`kotor-coop-player2`)
1. **De-Banded Eroded Volumetric Cumulus (`glsl/i_sky.glsl`):**
   - Upgraded `skyCloudDensity` to blend 2-octave `skyFbm3D` turrets with `skyWorley3D` and softened outer rim extinction (`pow(remapped, 1.18)`).
   - Expanded `skyMarchClouds` to `30..42` steps across an `18.0 km` slant cap and added first-hit midpoint boundary substep refinement (`skyAccumulateCloudStep`) plus upgraded dual-lobe Henyey-Greenstein silver-lining phase (`g = 0.76 / -0.24`), eliminating concentric cloud slicing rings under spatial `SMAA`.
2. **Fine `ParticulateVolumeWeather` Rain Needles (`glsl/f_pp_volcomp.glsl`):**
   - Replaced coarse 47-column rain bars (`smoothstep(0.14, 0.02, uOff)`) with high-density 4-shell rain needles (`cols` scaled `10.5..6.2` per meter of circumference, `fallRate` `21..34.5 m/s`, `smoothstep(0.085, 0.010, uOff)`), directional sun-forward rain scatter, distant wind-driven rain-sheet mist (`layer >= 2`), and surface splash spray (`surfaceDist - tCyl < 1.8`).
3. **Sky-Coupled Hemisphere Irradiance & Foliage Translucency (`glsl/i_sky.glsl`, `glsl/f_rtr_opaqmodel.glsl`, `glsl/f_rtr_grass.glsl`):**
   - Added `skyEvalHemisphereIrradiance(...)` in `glsl/i_sky.glsl` (zero `#include` strings preserved) and coupled outdoor geometry, lightmap shadow fill, overcast sun dimming (`sunCloudTrans`), grass blades (`f_rtr_grass.glsl`), and green-gated alpha foliage subsurface backlight (`foliageBacklight` in `f_rtr_opaqmodel.glsl`).
4. **Crepuscular Sun-Shafts & Tropical Shoreline Surf (`glsl/f_pp_volumetric.glsl`, `glsl/i_water.glsl`):**
   - Scaled volumetric sun-shaft intensity by `sunCloudTrans` so heavy overcast dims shafts naturally while clear golden-hour enhances sunlit air contrast; added deep-to-shallow turquoise absorption and two-band shoreline swash foam in `waterShadeSurface`.
5. **Launcher Fork Staging (`play/fork/`):**
   - Updated `play/fork/{engine.exe,shaderpack.erf}`, `play/fork/host/`, `play/fork/join/`, and `play/fork/engine.json` (`sha256: 1b73edbe6a5cfbc0d80ada1613276bc61c1c510f1373e351fb85ae06a2175e43`), backing up the prior build under `play/fork/previous/2026-11-25-7e6f6ca/`.

### Step F4 Verification Results
- **Unit & Semantics Tests:** **`273 / 273` passed** (`865 ms`, exit `0`, including `StepF4WowForeverShader`).
- **`1920x1080` Headless OpenGL (`gfx preset enhanced`, SMAA, `shader_errors: []`):**
  - `danm14aa` `clear = 12.221 ms`, `lightning = 12.839 ms`, `wet_jedi_closeup = 8.723 ms`.
  - `unk_m41aa` `clear = 10.456 ms`, `storm = 12.025 ms` (bay cove `clear = 10.724 ms`, `storm = 11.625 ms`).
  - `tat_m18aa` `clear = 9.561 ms`, `sandstorm = 11.818 ms`.
  - `korr_m33aa` (outdoor colony canyon) `clear = 16.437 ms`, `lightning = 16.318 ms`.
  - `end_m01aa` indoor safety: `off = 4.206 ms` vs `lightning = 4.435 ms`, **`MAD = 0.0` (`0.0%` pixel diff)**.
- **Known Open Visual Tradeoffs:** High-altitude Korriban sky views sit near the `16.6 ms` `60 FPS` frame ceiling at full-resolution `30..42` cloud steps; bright clear horizon sky near the sun on `unk_m41aa` still compresses overhead cloud silhouette contrast.

---

## 5. Step F5 — Seamless Multi-Stem Weather Audio Loops & Lightning Thunder Cues (`2026-12-01`)

> **Companion Telemetry Record:** [`../../validation/2026-12-01-weather-audio-stepf5-summary.json`](../../validation/2026-12-01-weather-audio-stepf5-summary.json)

### Implemented Upgrades (`kotor-coop-player2`)
1. **Resource-Override First + Built-In Seamless `WeatherAudio` Synthesizer (`include/reone/scene/weatheraudio.h`, `src/libs/scene/weatheraudio.cpp`):**
   - Queries `_resourceSvc.audioClips.get(resRef)` first so custom `.wav`/`.mp3` files in `Override/` or `streamsounds/` take precedence over built-in synthesis.
   - When absent (vanilla KotOR 1 ships zero rain/storm/thunder/sandstorm loop WAVs), synthesizes `8.0 s` (`352,800` frames at `44100 Hz`, `Stereo16`) seamless looping stems via circular pre-warmed Cytomic TPT state-variable filters, periodic integer-harmonic gust LFOs, and modulo-wrapped droplet chimes:
     - `wx_rain_loop` (warm `420 Hz` rain bed + stereo `1.6/3.7 kHz` foliage patter + `96` wrapped water droplets)
     - `wx_storm_loop` (convective `115 Hz` rumble + heavy downpour + L/R phase-offset resonant wind howl)
     - `wx_wind_loop` (dual-formant open-sky canyon wind `220/410 Hz` + soft air rush)
     - `wx_sandstorm_loop` (low desert gale + surging `3.9 kHz` silica grit hiss)
     - `wx_snow_loop` (muffled alpine lowpass wind + crisp `2.35 kHz` spindrift wisps)
     - `wx_thunder_01..03` (`4.5 s` decay-to-zero stereo thunderclaps triggered on rising lightning flashes with `3.5 s` cooldown).
2. **Smooth Crossfader, Shelter Ducking & Scene Plumbing (`src/libs/scene/graph.cpp`, `src/libs/game/game.cpp`, `src/apps/engine/engine.cpp`):**
   - `SceneGraph::updatePresentation(dt)` drives `_weatherAudio.update(dt, input)` using live outdoor sky/area weather evaluation (`0` mixer calls on `clear` or indoor areas).
   - `Game::updateAmbientRoomScale(dt)` forwards `.are` `Rooms/AmbientScale` into `ISceneGraph::setListenerAmbientScale` to duck outdoor rain (`0.32..1.0x`) and storm/wind rumble (`0.58..1.0x`) under sheltered overhangs.
   - Registered console command `weatheraudio [on|off|export <dir>]` in `Engine::initAutomationCommands()`.
3. **Launcher Fork Staging (`play/fork/`):**
   - Staged `engine.exe` + `shaderpack.erf` into `play/fork/`, `play/fork/host/`, and `play/fork/join/`, and updated `play/fork/engine.json` (`sha256: 12efb9e019d343c6fbe57e77a9a72ed4dd19573d3170251fcec9e31e0a446285`).

### Step F5 Verification Results
- **Unit Tests (`tests.exe`, filtered `*WeatherAudio*:*Audio*:*Scene*:*Graphics*:*Shader*`):** **`118 / 118` passed** (`656 ms`, exit `0`, including seamlessness/RMS/wrap-continuity, resource override precedence, crossfading, shelter ducking, thunder cooldown, and RIFF `WAV` export round-trip through `WavReader`).
- **Live Headless `engine.exe` Verification (`weatheraudio` telemetry + WAV export):**
  - `danm14aa` `clear` -> `playing_sources = 0`, all stems `0.0`.
  - `danm14aa` `rain` -> `playing_sources = 3`, `stems.rain = 0.547`, `stems.storm = 0.304`, `stems.wind = 0.391`.
  - `danm14aa` `lightning` -> `playing_sources = 4`, `stems.rain = 0.720`, `stems.storm = 0.653`, `thunder_count = 1`.
  - `danm14aa` `off` -> faded cleanly to `playing_sources = 0`.
  - `tat_m18aa` `sandstorm` -> `playing_sources = 2`, `stems.sandstorm = 0.626`, `stems.wind = 0.350`.
  - `unk_m41aa` `snow` -> `playing_sources = 2`, `stems.snow = 0.476`, `stems.wind = 0.446`.
  - `end_m01aa` interior `lightning` -> `active = false`, `playing_sources = 0`.
  - Exported 6 `44100 Hz` `Stereo16` `.wav` files (`wx_rain_loop.wav`, `wx_storm_loop.wav`, `wx_wind_loop.wav`, `wx_sandstorm_loop.wav`, `wx_snow_loop.wav`, `wx_thunder_01.wav`) verified clip-free with `rms` `0.0884..0.1120`.

---

## 6. Step F6: Conductor Metallic SSR, NPC Water Reflections & Snell Light Refraction

Upgrades screen-space and transparent water/glass rendering in the KotOR 1 OpenGL Retro pipeline (`kotor-coop-player2`) so metallic hulls, deck plates, rain puddles, pools, and rivers reflect nearby NPCs/architecture with conductor chroma tinting and bend underwater light via depth-guarded Snell refraction and caustics.

### 6.1 Implementation Surface
1. **Opaque Reflectivity & Metallic Decoupling (`glsl/f_rtr_opaqmodel.glsl`):**
   - Decoupled `fragColor.a` SSR reflectivity from `envScale` (which previously crushed metallic SSR to `0.03..0.13` under Enhanced surface detail) while preserving `envScale` for legacy `sEnvMap` fallback.
   - Added material-map driven `matRefl` (`ssrMetallic` / `ssrSmoothness`, gated via `smoothstep(0.26, 0.68, ssrSmoothness)` so matte rock/dirt/cloth stays `0.0`), raised opaque `atmosWater` alpha sentinel to `0.97`, and capped non-water reflectivity at `min(0.89, max(max(envRefl, matRefl), wetRefl))` so the `> 0.90` GTAO skip sentinel stays intact.
   - Tightened rain `puddleMask` slope cutoff to `geomNormal.z > 0.92` (`smoothstep(0.92, 0.985, geomNormal.z)`) to keep outdoor puddles in level hollows rather than sloping dunes.
2. **Near-Field NPC Raymarching & Distance-Scaled Depth24 Normals (`glsl/f_pp_ssr.glsl`, `src/libs/scene/render/pipeline.cpp`):**
   - Raised `kSSRMaxDistance` from `18.0f` to `34.0f` (`110.0f` for water) and `kSSRStrength` to `0.88f`.
   - Upgraded SSR traversal (`40` metal / `48` water steps, `6` bisection refinements, `tStart = 0.035..0.06 m`, hybrid quadratic-linear step spacing `mix(s, s * s, 0.68)`) so close-range NPC boots/silhouettes on metal decks and water edges reflect cleanly.
   - Added distance-scaled 8-tap bilateral normal reconstruction (`viewNormalScaled` + `smoothViewNormal`) and gentle horizontal world-Z leveling beyond `2.5 m` to eliminate Depth24 quantization contour rings on outdoor sand/floor slopes, plus contact-hardening 4-tap gloss blur and alloy-tinted conductor Fresnel (`conductorTint`, `f0 = 0.08..0.68`).
3. **Snell Underwater Light Refraction, Caustics & OIT Water/Glass SSR (`src/libs/scene/render/pipeline/retro.cpp`, `glsl/f_oit_model.glsl`, `glsl/i_water.glsl`):**
   - Bound `_targets.opaqueColor` (`TextureUnits::ssr` / `sSSR`) alongside `_targets.opaqueDepthTexture` (`TextureUnits::gBufDepth`) during `TransparentGeometry` gated by `refractScene = _options.reflections && _targets.opaqueDepthTexture && _targets.opaqueColor` (`uParticleParams.w = refractScene ? 1.0 : 0.0`).
   - Added depth-guarded Snell underwater light refraction (`refrLinD < surfLinDepth - 0.02` foreground-bleed rejection), 3-channel RGB chromatic dispersion (`0.88x / 1.00x / 1.12x`), Beer-Lambert spectral water absorption (`exp(-waterDepth * vec3(0.85, 0.28, 0.18))`), dual-lattice sunlight caustics (`waterCausticPattern`), live 20-step screen-space NPC/world reflections on transparent water, waterfall backdrop refraction, and `IOR = 1.49` Snell refraction on refractive glass/kolto panels.

### 6.2 Step F6 Verification Results
- **Unit Tests:** `122/122` tests passed across `31` suites (`*Graphics*:*Scene*:*Shader*:*Surface*:*Water*:*Atmos*:*StepF*:*WeatherAudio*`), including `StepF6ReflectionsAndRefraction.metallic_conductor_ssr_npc_water_and_snell_refraction`.
- **1920x1080 Live OpenGL `gfxperf` (`reflections 0` vs `reflections 1`, `shader_errors = []`):**
  - `end_m01aa` (`off`): frame `8.769 ms` -> `13.872 ms`, `ssr = 1.717 ms`, lower-half `MAD = 1.874` (`14.9%`).
  - `manm26aa` (`clear`): frame `15.882 ms` -> `10.387 ms`, `ssr = 0.450 ms`, lower-half `MAD = 1.435` (`11.09%`).
  - `manm26ab_pool` (`clear`): frame `17.507 ms` -> `17.704 ms`, `ssr = 0.930 ms`, `transparent = 0.079 ms`, lower-half `MAD = 15.318` (`93.04%`).
  - `danm14aa_river` (`clear`): frame `17.329 ms` -> `18.176 ms`, `ssr = 0.810 ms`, `transparent = 1.724 ms -> 1.796 ms`, lower-half `MAD = 6.147` (`25.63%`).
  - `unk_m41aa_hull` (`storm`): frame `15.347 ms` -> `17.612 ms`, `ssr = 1.220 ms`, lower-half `MAD = 7.196` (`47.03%`).
  - `tar_m02ab_wet` (`rain`): frame `5.923 ms` -> `7.222 ms`, `ssr = 0.670 ms`, lower-half `MAD = 2.222` (`20.65%`).
- **Visual Limitations Noted:** Screen-space raymarching fades off-screen silhouettes into the area reflection probe / sky model, and coarse low-poly KotOR terrain triangles along Lehon beach hollows can still expose a geometric fold seam inside close-up rain puddles.

---

## 6. Step F6: Conductor Metallic SSR, NPC Water Reflections & Snell Light Refraction

Upgraded metallic conductor reflections, near-field NPC screen-space reflections, underwater light refraction, caustics, and refractive transparent surfaces across the Retro OpenGL pipeline (`kotor-coop-player2`):

1. **Conductor Metallic SSR Decoupling & Material Reflectivity (`glsl/f_rtr_opaqmodel.glsl`, `glsl/f_pp_ssr.glsl`):**
   - Decoupled SSR buffer alpha (`fragColor.a`) from `envScale` (`0.05..0.24`, retained strictly for legacy `sEnvMap` under `surfaceDetail`) so metals no longer lose up to 95% SSR strength.
   - Added material-map metallic/smoothness reflectivity (`matRefl` using `ssrMetallic` and `ssrSmoothness`, gated above `0.26` smoothness so matte stone, dirt, skin, and cloth remain `0.0`, while capping non-water reflectivity at `0.89` below the `> 0.90` opaque-water/GTAO sentinel).
   - Added conductor Fresnel (`f0 = 0.08..0.68`) and surface-chroma conductor tinting (`conductorTint`) in `f_pp_ssr.glsl`.
2. **Near-Field NPC Raymarching & Distance-Scaled Depth24 Normals (`src/libs/scene/render/pipeline.cpp`, `glsl/f_pp_ssr.glsl`):**
   - Raised `kSSRMaxDistance` (`18m -> 34m`, `110m` for opaque water), expanded SSR raymarch steps (`40` metal / `48` water + `6` bisection refinements) with hybrid quadratic-linear spacing (`mix(s, s*s, 0.68)`) and near-field `tStart` (`0.035..0.06m`) to capture NPCs and props right next to floors and shorelines.
   - Replaced raw 1-texel Depth24 normals on non-water surfaces with distance-scaled 8-tap bilateral `viewNormalScaled` / `smoothViewNormal` plus horizontal world-Z leveling beyond `2.5m` (eliminating Depth24 contour stair-stepping on wet beach hollows) and added distance-scaled 4-tap gloss blur.
3. **Depth-Guarded Snell Underwater Refraction, Caustics & OIT Water SSR (`src/libs/scene/render/pipeline/retro.cpp`, `glsl/f_oit_model.glsl`, `glsl/i_water.glsl`):**
   - Bound `_targets.opaqueColor` (`TextureUnits::ssr` -> `sSSR`) alongside `_targets.opaqueDepthTexture` during `TransparentGeometry` when `_options.reflections` is enabled (`uParticleParams.w = 1.0`).
   - Added depth-guarded Snell background displacement (`refrLinD < surfLinDepth - 0.02` foreground rejection), RGB chromatic dispersion (`0.88x / 1.00x / 1.12x`), Beer-Lambert spectral absorption (`exp(-waterDepth * vec3(0.85, 0.28, 0.18))`), dual-lattice sunlight caustics (`waterCausticPattern`), and live 20-step screen-space NPC/world reflections on transparent OIT water, plus `IOR = 1.49` Snell refraction on waterfall/glass/force-field panels.

### Step F6 Verification Results
- **Unit Tests:** `122/122` filtered tests across `31` suites passed (`tests.exe --gtest_filter=*Graphics*:*Scene*:*Shader*:*Surface*:*Water*:*Atmos*:*StepF*:*WeatherAudio*`), including `StepF6ReflectionsAndRefraction.metallic_conductor_ssr_npc_water_and_snell_refraction`.
- **1920x1080 Live OpenGL A/B (`gfx reflections 0` vs `1`, `shader_errors = []`):**
  - `end_m01aa` (`off`): `ssr = 1.717 ms`, frame `8.769 ms -> 13.872 ms`, lower-half `14.90%` (`MAD 1.874`).
  - `manm26aa` (`clear`): `ssr = 0.450 ms`, frame `15.882 ms -> 10.387 ms`, lower-half `11.09%` (`MAD 1.435`).
  - `manm26ab_pool` (`clear`): `ssr = 0.930 ms`, frame `17.507 ms -> 17.704 ms`, lower-half `93.04%` (`MAD 15.318`).
  - `danm14aa_river` (`clear`): `ssr = 0.810 ms`, `transparent = 1.724 ms -> 1.796 ms`, frame `17.329 ms -> 18.176 ms`, lower-half `25.63%` (`MAD 6.147`).
  - `unk_m41aa_hull` (`storm`): `ssr = 1.220 ms`, frame `15.347 ms -> 17.612 ms`, lower-half `47.03%` (`MAD 7.196`).
  - `tar_m02ab_wet` (`rain`): `ssr = 0.670 ms`, frame `5.923 ms -> 7.222 ms`, lower-half `20.65%` (`MAD 2.222`).

---

## 7. Step F7 — Cloud Frame-Cost Recovery, Horizon Shoulder & Puddle Facet Softening

### Changes Implemented (`kotor-coop-player2`)
1. **Korriban / High-Cloud Raymarch Budget Recovery (`glsl/i_sky.glsl`):**
   - Tightened adaptive cloud step count (`18..26` steps instead of up to `42`) with `worleyGate = smoothstep(30.0, 13.0, distKm)` skipping expensive 3D Worley erosion in far horizon shells.
   - Gated secondary sun shadow taps (`sd2`) on `transmittance > 0.22` once clouds reach optical saturation.
2. **Horizon Highlight Shoulder (`glsl/i_sky.glsl`):**
   - Calmed Mie horizon scattering (`0.042 + 0.095 * horizonBand`) and applied pre-bloom `skyHighlightShoulder(...)` roll-off so white cumulus cloud silhouettes remain crisp against bright solar horizons (`unk_m41aa`).
3. **Low-Poly 2003 Terrain Puddle Facet Softening (`glsl/f_rtr_opaqmodel.glsl`, `glsl/f_pp_ssr.glsl`):**
   - Added screen-space geometry normal derivative detector `facetCrease = clamp(length(fwidth(geomNormal)) * 6.5, 0.0, 1.0)` plus `edgeOrganic` noise-feathered slope mask `worldSlopeSoft = smoothstep(0.80, 0.965, geomNormal.z + edgeOrganic)` to soften cliff-edge puddle borders and attenuate `wetRefl` across sharp triangle folds (`1.0 - 0.55 * facetCrease`).
   - Strengthened horizontal world-Z water-table leveling (`horizAmt * 0.88`, `length(P) > 1.8`) in `f_pp_ssr.glsl` so SSR reflections stay cohesive across coarse terrain quads.

### Step F7 Verification Results
- **Unit & Semantics Tests:** `123 / 123` filtered tests passed (`731 ms`), including `StepF7GraphicsPolishAndPerf.adaptive_cloud_steps_horizon_shoulder_and_facet_softening`.
- **`1920x1080` Live OpenGL Metrics (`shader_errors = []`, staged `shaderpack.erf`):**
  - `korr_m33aa` (`clear`): `frame = 9.452 ms` (down from `16.4 ms`), `volumetrics = 0.464 ms`, `ssr = 0.187 ms`.
  - `korr_m33aa` (`storm`): `frame = 9.157 ms`, `volumetrics = 0.539 ms`, `ssr = 0.197 ms`.
  - `unk_m41aa_horizon`: `frame = 6.870 ms`, `volumetrics = 0.474 ms`, `ssr = 0.230 ms` (clean white cumulus clouds above Temple ridge).
  - `unk_m41aa_puddle`: `frame = 7.961 ms`, `volumetrics = 0.574 ms`, `ssr = 0.588 ms` (organic feathered puddle silhouettes on Lehon sand).

---

## 7. Step F7 — Volumetric Cloud Budget Recovery, Horizon Shoulder & Terrain Puddle Facet Softening

> **Target Branch:** [`KennyG1990/kotor-coop-player2`](https://github.com/KennyG1990/kotor-coop-player2/tree/self-directed-levelup) (`self-directed-levelup`)  
> **Companion Telemetry Record:** [`../../validation/2026-12-01-graphics-stepf7-polish-summary.json`](../../validation/2026-12-01-graphics-stepf7-polish-summary.json)

### Step F7 Shader & Budget Improvements
1. **Korriban / High-Cloud Raymarch Frame Budget Recovery (`glsl/i_sky.glsl`):**
   - Tightened adaptive volumetric cloud raymarch step ceiling from `30..42` down to `18..26` steps max, preserving blue-noise jitter.
   - Added `worleyGate = smoothstep(30.0, 13.0, distKm)` early-out to skip costly Worley erosion evaluations on distant clouds.
   - Gated secondary directional sun shadow taps (`sd2`) behind `transmittance > 0.22` to avoid wasted shadow samples inside optically dense cores.
2. **Horizon Cloud Contrast & Anti-Overexposure (`glsl/i_sky.glsl`):**
   - Calmed clear-sky horizon Mie forward-scatter (`0.042 + 0.095 * horizonBand`) and added pre-bloom `skyHighlightShoulder(...)` roll-off so white cumulus silhouettes retain definition directly over bright horizon suns (`unk_m41aa` Temple beach sky).
3. **2003 Low-Poly Terrain Puddle Facet Softening (`glsl/f_rtr_opaqmodel.glsl`, `glsl/f_pp_ssr.glsl`):**
   - Added screen-space geometric derivative crease detection (`facetCrease = clamp(length(fwidth(geomNormal)) * 6.5, 0.0, 1.0)`) and noise-feathered slope thresholds (`worldSlopeSoft = smoothstep(0.80, 0.965, geomNormal.z + edgeOrganic)`) in `f_rtr_opaqmodel.glsl`, softening puddle roughness on polygon creases and attenuating `wetRefl` by `(1.0 - 0.55 * facetCrease)`.
   - Strengthened horizontal world-Z water-table normal leveling beyond `length(P) > 1.8` (`horizAmt * 0.88`) in `glsl/f_pp_ssr.glsl` to stop cross-triangle specular reflection snapping on coarse KotOR sand meshes.

### Step F7 Verification Results
- **Unit & Semantics Tests:** `123/123` filtered tests passed (`731 ms`, `tests.exe --gtest_filter=*Graphics*:*Scene*:*Shader*:*Surface*:*Water*:*Atmos*:*StepF*:*WeatherAudio*`), including `StepF7GraphicsPolishAndPerf.adaptive_cloud_steps_horizon_shoulder_and_facet_softening`.
- **1920x1080 Live OpenGL Captures (`shader_errors = []`):**
  - `korr_m33aa` (`clear`): frame **`9.452 ms`** (`volumetrics = 0.464 ms`, `ssr = 0.187 ms`, down from `16.4 ms`).
  - `korr_m33aa` (`storm`): frame **`9.157 ms`** (`volumetrics = 0.539 ms`, `ssr = 0.197 ms`).
  - `unk_m41aa_horizon` (`clear`): frame **`6.87 ms`** (`volumetrics = 0.474 ms`, `ssr = 0.23 ms`) — crisp white cloud silhouettes over Temple ridge.
  - `unk_m41aa_puddle` (`clear`/`rain`): frame **`7.961 ms`** (`volumetrics = 0.574 ms`, `ssr = 0.588 ms`) — feathered, crease-free terrain puddle reflections.
- **Staged Fork Engine:** Copied rebuilt `shaderpack.erf` into `play/fork/`, `play/fork/host/`, and `play/fork/join/` (`sha256: 6c660ed55388c75fc6a1ae86b9093efa496009ae5d7f298606b7ac68f2326c8b`), verified by `preflight.check_engine_integrity` (`status: "pass"`).
