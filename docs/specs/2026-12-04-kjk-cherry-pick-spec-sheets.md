# `kjk-engine/kjk` Clean-Room Cherry-Pick Spec Sheets (Tier 1–3)

**Source Reference:** [`kjk-engine/kjk`](https://github.com/kjk-engine/kjk) (MIT License, Copyright (c) 2026 the kjk contributors)
**Target Architecture:** `kotor-coop-player2` (C++20 / OpenGL GPL-3.0 `reone` fork) + `kotor-coop` (Python 3.12 MMO server / Unified Launcher)
**Legal & Architectural Boundary:** `kjk`'s MIT license is one-way compatible with both our GPL-3.0 C++ engine fork and our Python MMO stack. Because `kjk` is written in Rust (`Bevy 0.19` + `wgpu` + `Rapier3D`) around a 125 Hz Jedi Academy action-combat sim, zero Rust code can be dropped in directly. All adopted features are clean-room reimplementations or direct ingestion of MIT-licensed TOML data with attribution, preserving KotOR's d20 RPG rules, 39-zone MMO cluster, dedicated no-pause server, and live K1↔K2 cross-epoch ferry.

---

## Tier 1 — Immediate High-ROI Ports

### `KJK-T1-1` — Curated K1 & TSL Emissive Light-Fitting Tables
- **Source:** `kjk` `data/lights/k1.toml`, `data/lights/tsl.toml`, MIT `LICENSE`
- **Status:** `Verified Locally (This Wave)` (`kotor-coop-player2` @ `fe2461a`)
- **Problem:** Vanilla KotOR room lightmaps leave many glowing displays, force cages (`plc_frcdist01`), burning junk piles (`plc_burnjunk`), firepits (`plc_firepit2`), and neon wall strips (`nar_jtrm`) flat/unlit dynamically, while naive auto-light heuristics falsely emit pools from crates, wall swords, beer glasses (`plc_beer`), or trim (`lda_trim03`).
- **Implemented (`kotor-coop-player2`):**
  - Embedded MIT-attributed `k1.toml` (`185` entries) & `tsl.toml` (`197` entries) under `data/lights/` and `src/libs/scene/lightfittings_data.h`, parsed by `LightFittingsTable` (`include/reone/scene/lightfittings.h`, `src/libs/scene/lightfittings.cpp`).
  - Wired `GraphicsOptions::emissiveFittings` (`false` in Retail, `true` in Enhanced), `--emissivefittings` / `CB_EMISSIVE` toggle, and `UserSettings::builtinDefaults()["optgraphicsadv.CB_EMISSIVE"] = "1"`.
  - `ModelSceneNode::spawnEmissiveFittingLights()` spawns up to `6` Room or `2` Placeable synthetic `LightSceneNode`s at priority `100`, suppressing `lamp = false` exclusions and duplicates within `1.0f` m of native MDL lights, while `SceneGraph::computeClosestLights()` prioritizes native MDL lights before synthetic lights so native room lighting is never evicted.
- **Acceptance Criteria:**
  - K1/K2 glowing consoles, firepits, force cages, and wall strips spawn localized fill/dynamic lights bounded by area light limits without lighting `lamp = false` textures or evicting native MDL lights (`4093` C++ tests passed; live A/B visual check verified in `end_m01aa` and `tar_m03aa`).
  - Zero copyrighted assets bundled; TOML parser rejects malformed entries gracefully.

### `KJK-T1-2` — `QUIRKS.md` Engine Fixes (`Q-0023` / `Q-0024` Triggers, K2-Style TXI Fallback, Particle Orientation)
- **Source:** `kjk` `QUIRKS.md`, `docs/MODEL-FX.md`, `docs/GRASS-WEATHER.md`
- **Status:** `Core 3 Verified Locally (This Wave)` | `Follow-Up Audit Open`
- **Implemented in This Wave (`kotor-coop-player2`):**
  1. **Concave & Stacked-Floor Triggers (`Q-0023` & `Q-0024`):**
     - `TriggerSceneNode::isIn` replaces centroid-fan triangle intersection with exact 2D even-odd point-in-polygon over `_geometry` (fixes 44 K1 & 20 TSL concave triggers such as Tatooine dunes and Endar Spire reinforcements).
     - `ISceneGraph::walkableElevationsAt` + `Trigger::isIn(const glm::vec3 &)` resolves stacked walkable floors within ±0.5 m while preserving single-floor floating triggers (e.g. Dantooine Star Map at `+7.5 m`) and off-mesh ±2.0 m fallback.
  2. **K2-Style TXI Fallback (`Textures::doGet`):**
     - When a modded loose `.tga` in `Override/` has no loose `.txi`, read the embedded TXI metadata from the fallback stock `.tpc` (`ResourceId(resRef, ResType::Tpc)`), while an explicit empty loose `.txi` still suppresses fallback. Prevents modded blasters/armor from rendering semi-transparent when alpha is a shine mask.
  3. **`AlignedToParticleDir` Birth-Heading (`EmitterSceneNode` / `ParticleSceneNode`):**
     - Lock particle quad basis (`_birthRight`, `_birthDir`) from the emitter's spread-tilted heading at spawn time instead of reading live emitter orientation on render, stopping deflected surf/spray sheets (e.g. Manaan waves) from standing vertically through walkways.
- **Remaining Audit Backlog (`[HYPOTHESIS]` — Follow-Up):**
  - `Q-0133` (missing-diffuse mesh skipping), `Q-0136` (`pause1` frozen droids), `Q-0141`/`Q-0230` (dialogue camera FOV & `CameraAngle`), `Q-0764` (`dan14_cutscene` Sandral/Matale persuade softlock), duplicate MDL node-name clip binding by node number (Star Forge `head03`).
- *(Verified Already Present in Fork: `NotReorienting` in `creature.cpp` and `StoreList` loading in `area.cpp`.)*

### `KJK-T1-3` — One-Click `F12` Bug-Report Bundle (Engine + Launcher)
- **Source:** `kjk` `docs/BUG-REPORTS.md`, `crates/game/src/report.rs`
- **Status:** `Verified Locally (This Wave)`
- **Scope:**
  - **C++ (`kotor-coop-player2`):** Press `F12` in-game or run console command `bugreport [note...]` to write sanitized `f12-<stamp>-<seq>-report.json` breadcrumbs (screen, module, area, leader position/HP, coop role, in-conversation state, user note) plus `f12-<stamp>-<seq>.tga` via `_captureRequest`. Directory controlled by `KOTOR_BUGREPORT_DIR` (defaults to `./bug-reports`).
  - **Python (`kotor-coop`):** `diagnostics.export_bug_report_zip` gathers sanitized server diagnostics, logs, latest F12 breadcrumbs, and PNG-converted screenshot (capped at 20 MB, retention-pruned) into `bug-report-<stamp>-<sig>.zip` with zero leaked secrets, API keys, passwords, usernames, or public WAN IPs, wired to `/api/sandbox/report-issue` (`mode: 'export_zip'`) and the Launcher UI **Export Bug Report (.zip)** button.

---

## Tier 2 — High-Impact Engine & UX Upgrades

### `KJK-T2-1` — 6-Directional Per-Model Light Probes + Capsule Contact Shadows
- **Source:** `kjk` `crates/game/src/odyssey.wgsl`, `light_probes.rs`, `shadows.rs`
- **Status:** `Spec Ready`
- **Target:** `kotor-coop-player2` `src/libs/scene/node/model.cpp` + OpenGL PBR shaders
- **Design:** Sample 6-axis irradiance (`±X/±Y/±Z`) from surrounding room lightmaps per dynamic model (`probe_list` style) and add soft capsule contact darkening (`CONTACT_REACH = 0.35 m`) against nearby floor/wall geometry so characters sit naturally inside lightmapped rooms instead of looking flatly lit by ambient alone.

### `KJK-T2-2` — Procedural Character Life (`foot_plant`, `hilt_stow`; `head_look` Present)
- **Source:** `kjk` `crates/game/src/head_look.rs`, `foot_plant.rs`, `hilt_stow.rs` (commit `f0053302`)
- **Status:** `Partial (head_look Present in Fork)` | `foot_plant` & `hilt_stow` `Spec Ready`
- **Target:** `kotor-coop-player2` `src/libs/scene/node/model.cpp`, `src/libs/game/object/creature.cpp`
- **Design:** `ModelSceneNode::_lookAt` already implements smooth bone-clamped head/neck tracking; remaining scope adds 2-bone/pelvis slope foot-planting on stairs/ramps and hip-stowed saber hilts measuring hip bounds while excluding K2 robe skirt bones (`pmbnm`/`pfbnm` etc.) so hilts sit flush under robes.

### `KJK-T2-3` — Saber/Body Scorch Marks (`glow_shell` Present)
- **Source:** `kjk` `crates/game/src/glow_shell.rs`, `glow_shell.wgsl`, `saber_marks.rs`, `body_marks.rs`
- **Status:** `Partial (FEATURE_SHELL Present in Fork)` | `saber_marks` & `body_marks` `Spec Ready`
- **Target:** `kotor-coop-player2` `src/libs/game/effect/visual.cpp`, PBR/FX render passes
- **Design:** `glsl/v_model.glsl` (`FEATURE_SHELL` + `uSurfaceParams.y`) already extrudes normal shells; remaining scope adds projected saber scorch decals on static geometry and hit marks on creatures.

### `KJK-T2-4` — GPU Room Occlusion Queries + Fog-Range VIS Expansion (`Q-0305`)
- **Source:** `kjk` `crates/game/src/room_queries.rs`, `docs/GRASS-WEATHER.md`
- **Status:** `Partial — Q-0305 Fog-Range VIS Verified Locally (kotor-coop-player2 @ 29eaea7)` | `GL_ANY_SAMPLES_PASSED Pending`
- **Target:** `kotor-coop-player2` `src/libs/scene/graph.cpp`, `src/libs/game/object/area.cpp`
- **Implemented (`KJK-T2-4a`):** `isRoomWithinFogRange()` + `Area::updateRoomVisibility()` now mark rooms within `SunFogFar` (`_fogFar`) visible even outside VIS links, eliminating cantina archway pop-in. Remaining `KJK-T2-4b` adds `GL_ANY_SAMPLES_PASSED` bounding-box queries with 15-frame hysteresis.

### `KJK-T2-5` — Deterministic Peer-Synced Weather (`FNV-1a` Epoch Seed + `DisableWeather`)
- **Source:** `kjk` `docs/GRASS-WEATHER.md`, `crates/game/src/weather.rs`
- **Status:** `Verified Locally (kotor-coop-player2 @ 29eaea7)`
- **Target:** `kotor-coop-player2` `include/reone/scene/weather.h`, `src/libs/scene/graph.cpp`, `src/libs/game/object/area.cpp`, `src/libs/game/game.cpp`
- **Implemented:** `evaluateDeterministicWeather()` seeds 300-second epochs via 64-bit `FNV-1a(area_resref, epoch, channel)` + SplitMix64 percent rolls against `ChanceRain`/`ChanceSnow`/`ChanceLightning` with a 12-second smooth epoch crossfade, synced to host simulation tick (`_tickCount` / `CoopSession::appliedTick()`), and shelters cleanly whenever `ARE_Rooms::DisableWeather != 0`.

### `KJK-T2-6` — NAT-Free Co-Op Join Codes / UDP Relay Polish (`coop_rejoin.json` + `--coop-server` Present)
- **Source:** `kjk` `docs/NET.md`, `crates/game/src/seat_tokens.rs`
- **Status:** `Partial (coop_rejoin.json & --coop-server/TURN Relay Already Implemented)` | `Launcher Join-Code UI Polish Spec Ready`
- **Target:** `kotor-coop` (`launcher_app.py` / `launcher_ui.html`) + end-to-end WAN verification
- **Design:** `kotor-coop-player2` already persists `coop_rejoin.json` (`rejoinToken`) and implements `--coop-server` / `--coop-relay-only` (`net::createOnlineHostTransport` / `createCodeClientTransport`); remaining scope exposes one-click join-code creation/joining directly in the Unified Launcher UI.

### `KJK-T2-7` — Client-Side Active Ragdolls & Optional Saber Dismemberment
- **Source:** `kjk` `docs/RAGDOLLS.md`, `crates/ragdoll`
- **Status:** `Low Priority / Deferred (Requires C++ Physics Integration)`
- **Target:** `kotor-coop-player2` (future view-only Jolt Physics integration)
- **Design:** Pure view-side ragdolls and deterministic seeded saber severing (`hash(entity_id, kill_tick)`) with cooling seared limb caps, zero sim/netcode state coupling. Deferred until C++ physics dependency (`JoltPhysics`) is justified.

---

## Tier 3 — Explicit Non-Goals (Skipped / Redundant)

1. **Core Odyssey Parsers / NWScript VM / Multi-Game Support (`fmt_odyssey`, `script_ncs`):** Redundant; our `reone` C++ fork already implements K1+K2 parsing, merged K2 fallback tables, live in-window K1↔K2 epoch switching, and headless dedicated hosting.
2. **Jedi Academy Real-Time Combat / Ghoul2 / Brush Collision (`sim/combat`, `asset_ja`, `data/clip`):** Wrong fit for a d20 RPG MMO; breaks KotOR feats/builds/raid balance and forces players to own/install a third game (*Jedi Academy*) while introducing known JA-on-KOTOR animation clipping issues.
3. **DLSS 310.5.3 / wgpu Ray Queries / `egui` Save Editor:** Tightly coupled to `wgpu`/Bevy and restricted by NVIDIA NGX distribution licensing; our OpenGL PBR + `16x` AF + optional HD Override support suffices without third-party SDK bottlenecks.
4. **Pure-Rust Bink Decoder (`crates/bink`):** Low ROI for MMO Free Mode gameplay where story cutscenes are secondary or bypassed.
