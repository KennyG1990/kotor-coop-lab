---
id: PERF-4
title: Zero-Loss Dedicated SimAnimation Bypass, PathBarrier Cache & Coordinator Hot-Path Throttling
repo: kotor-unscripted
milestone: v0.9.0-alpha-hardening
status: Done
labels: performance, engine, dedicated-server, spec-sheet, repo:kotor-unscripted
source_ref: kotor-coop/engine/include/reone/game/object/area.h, kotor-coop/engine/src/libs/game/object/{area.cpp,creature.cpp}, kotor-coop/engine/src/libs/scene/node/{model.cpp,emitter.cpp,particle.cpp,mesh.cpp,light.cpp,grass.cpp,sound.cpp}, kotor-coop/kotor_player2/{sandbox_cluster.py,sandbox_server.py}, kotor-coop/engine/test/game/coopnet.cpp, kotor-coop/tests/test_perf_and_hardening.py, kotor-coop/validation/2026-12-08-perf4-dedicated-cpu-and-pathbarrier-opt.json
---

# [PERF-4] Zero-Loss Dedicated SimAnimation Bypass, PathBarrier Cache & Coordinator Hot-Path Throttling

## Problem

After `ARCH-3` eliminated dedicated GPU VRAM (`0.0 MB`), 8-shard hardware profiling (`ARCH-3 server_scale`) showed aggregate dedicated CPU still sitting around `~75.7%` (with empty `manm26aa` averaging `13.65 ms` / `24.39 ms p95`):
1. `SimAnimation` accounted for `44%-70%` of non-save dedicated CPU time (`16.11 ms` on `tat_m17aa`, `13.62 ms` on `301nar`, `11.69 ms` on `201tel`, `10.33 ms` on `manm26aa`) because Null-RHI dedicated shards still traversed model child subtrees, sampled keyframe bone states (`computeAnimationStates`), applied 3D bone matrix transforms (`applyAnimationStates`), `applyLookAt`, `applyReferenceAim`, emissive fitting lights, preallocated particle pools (`EmitterSceneNode::init`), particle emitters, dangly-mesh/UV/saber physics, grass clusters, light flicker, and audio clip playback (`SoundSceneNode::playSound`).
2. `Area::refreshPathBarriers()` recomputed `O(V^2)` closed-door walkmesh extents and sorted a new vector on every tick for both server and client even when zero doors changed state, while `Area::updateObjectSelection()` and `Area::updateCombatMusic()` still ran on dedicated hosts.
3. Python coordinator `step_all()` rebuilt `_collect_shard_npcs()` (`704` calls / `0.186s` in 10s) and `sandbox_server.py` ran `strip_and_seed_containers()` every `0.1s` tick even on unoccupied shards.

## Scope & Target Functions

- `kotor-coop/engine/src/libs/scene/node/{model.cpp,emitter.cpp,particle.cpp,mesh.cpp,light.cpp,grass.cpp,sound.cpp}`:
  - Under `graphics::isNoGpuMode()`, `ModelSceneNode::update` updates only child `ModelSceneNode` attachments in `_attachments` and calls `updateAnimations(dt)` only when `!_animChannels.empty()`, skipping `SceneNode::update` subtree walks and `applyReferenceAim()`; `updateAnimationChannel` advances timers/events while skipping `computeAnimationStates` and `rearmSingleEmitters`; `ModelSceneNode::updateAnimations` skips `applyAnimationStates` and `applyLookAt`; `ModelSceneNode::spawnEmissiveFittingLights`, `ModelSceneNode::prewarmEmitters`, `ModelSceneNode::signalEvent("detonate")`, `EmitterSceneNode::init`/`update`/`prewarmContinuousParticles`/`detonate`, `ParticleSceneNode::update`, `MeshSceneNode::update`, `LightSceneNode::update`, `GrassSceneNode::update`, and `SoundSceneNode::update`/`playSound` return early in Null-RHI.
- `kotor-coop/engine/include/reone/game/object/area.h`, `engine/src/libs/game/object/{area.cpp,creature.cpp}`:
  - Cache `DoorBarrierSig` (`id`, `open`, `locked`, `isStatic`, `walkmesh`) in `Area::refreshPathBarriers()` (reset on `Area::load()`) so `setPathBarriers` runs only when a door changes state.
  - Early-return `Area::updateObjectSelection()` and `Area::updateCombatMusic()` on dedicated hosts (`_game.coop() && _game.coop()->dedicated()`); skip `Creature::updateLightsaberSoundPositions()` when `graphics::isNoGpuMode()`.
- `kotor-coop/kotor_player2/{sandbox_cluster.py,sandbox_server.py}`:
  - Cache `_collect_shard_npcs` in `SandboxClusterCoordinator.step_all()` for `1.0s` per shard (preserving `shard['last_dstate']` and checking `zid in self._shard_cached_npcs` in `write_cluster_status`).
  - Throttle repeat `strip_and_seed_containers` scans on `0`-client shards (`last_container_scan <= 0.0 or (now - last_container_scan) >= 2.0`) to every `2.0s` after the initial scan, keeping every-tick responsiveness whenever players are present.

## Design & Contracts

- **Zero Simulation or Visual Quality Loss:**
  - Normal windowed & `--headless` clients have `isNoGpuMode() == false` and keep 100% identical animations, particles, sound, lighting, and rendering.
  - On Null-RHI dedicated shards, `updateAnimationChannel` still advances animation durations and triggers combat/door/event callbacks deterministically, and `Area::refreshPathBarriers()` invalidates immediately whenever any door opens, closes, locks, unlocks, or reloads.

## Acceptance Criteria

- C++ unit tests pass (`GraphicsNoGpuModeTest.perf4_null_rhi_skips_visual_particles_while_advancing_animation_events` + `CoopNetTest.perf4_refresh_path_barriers_caches_door_signature_and_invalidates_on_state_change`).
- Python unit tests pass (`tests/test_perf_and_hardening.py::PerfAndHardeningTests::test_perf4_coordinator_caches_npcs_and_daemon_throttles_unoccupied_container_scans` + full suite).
- Live Wave 2 E2E (`tools/mmo_wave2_replayability_and_perf_harness.py`) passes `4/4` (`orphans=0`).
- Live 8-shard hardware scale benchmark (`tools/mmo_fullscale_load_benchmark.py --mode server_scale`) shows meaningful `CPU_sum` and per-shard frame-time reduction vs `ARCH-3` while maintaining `0.0 MB` VRAM and `0` orphans.

## Negative & Edge-Case Checks

- Toggling a door's open/locked/static state in an `Area` invalidates `DoorBarrierSig` and updates `Pathfinder` barriers on the very next `refreshPathBarriers()` tick; external clears with unchanged door state confirm cache hit without recompute.
- `ModelSceneNode::update(dt)` under `isNoGpuMode() == true` still finishes animations and invokes `IAnimationEventListener::onEventSignalled` while keeping `stateByNodeNumber` and emitter particle children empty.
- Unoccupied dedicated shards perform the initial container scan immediately (`last_container_scan <= 0.0`), throttling subsequent empty polls to `>= 2.0s` while scanning every tick when occupied.

## Validation

- **C++ GTests:** `4154 passed, 13 pre-existing skipped, 0 failed` (`612 suites, 52.3s`), including `2/2` `*perf4*` tests (`2 ms`).
- **Python pytest:** `2162 passed, 0 failed` (`264.00s`, `NO_PROXY=127.0.0.1,localhost`).
- **Null-RHI Proofs A–E:** All `5/5` passed (`vram_mb=0.0`, `rss_mb=218.02`, `gpu_icd_hits=[]`, `opengl32_mapped_only_pe_import=False`, normal client frame `1024x768`, `mean_luma=50.66`, `orphans=0`).
- **Live Wave 2 E2E (`mmo_wave2_replayability_and_perf_harness.py`):** `4/4` green (`aoiCulled=144`, `salvage_cores=2`, `orphans=0`).
- **Live 8-Shard `server_scale` vs `ARCH-3`:**
  - Aggregate shard CPU sum: `75.7% -> 31.0%` (**-59.0%**; 4-shard `28.2% -> 9.0%` / **-68.1%**, 6-shard `39.0% -> 14.9%` / **-61.8%**, 1-shard `4.5% -> 2.9%` / **-35.6%**); peak host CPU `32.0% -> 20.5%`.
  - Aggregate 8-shard RAM: RSS `2476.4 -> 2336.1 MB` (**-140.3 MB**), USS `2311.6 -> 2172.8 MB` (**-138.8 MB**), `vram_mb=0.0`, `orphans=0`.
  - Per-shard frame avg (`ARCH-3 -> PERF-4`): `manm26aa 13.65 -> 1.97 ms`, `201tel 10.48 -> 0.90 ms`, `tat_m17aa 9.36 -> 0.90 ms`, `301nar 6.83 -> 1.24 ms`, `501ond 6.27 -> 1.25 ms`, `danm13 5.56 -> 0.59 ms`, `tar_m02aa 3.98 -> 0.61 ms`, `raid_star_forge 5.24 -> 0.22 ms` (`5x–23.8x` faster per shard).
  - Coordinator `cProfile` (`10s`, 8 shards): function calls `2,438,277 -> 1,759,365` (**-27.8%**), `sandbox_server.py:step` self-time `0.116s -> 0.062s`, `_collect_shard_npcs` eliminated from top-20.
  - Sanitized report: `validation/2026-12-08-perf4-dedicated-cpu-and-pathbarrier-opt.json`.
