---
id: ARCH-2
title: Dedicated Zero-VRAM & Low-RAM No-GPU Asset Bypass
repo: kotor-unscripted
milestone: v0.9.0-alpha-hardening
status: Done
labels: performance, engine, dedicated-server, spec-sheet, repo:kotor-unscripted
source_ref: kotor-coop/engine/include/reone/graphics/{options.h,context.h}, kotor-coop/engine/src/libs/graphics/{context.cpp,di/module.cpp,mesh.cpp,texture.cpp}, kotor-coop/engine/src/libs/resource/provider/textures.cpp, kotor-coop/engine/src/libs/scene/node/grass.cpp, kotor-coop/engine/src/libs/gui/control.cpp, kotor-coop/engine/src/libs/game/{game.cpp,presentationgui.cpp}, kotor-coop/engine/src/apps/engine/optionsparser.cpp, kotor-coop/engine/test/game/coopnet.cpp
commits: main (Wave 2: ARCH-2, NET-5, MERC-1, EVENT-1, BOUNTY-1 & AAR Bug Sweep)
validation: validation/2026-12-08-arch2-net5-merc1-event1-bounty1-e2e.json (all_passed=True, orphans=0; 8-shard VRAM 1972.3->51.5 MB [-97.4%, -1920.8 MB], RSS 3810.8->3160.9 MB [-17.1%, -649.9 MB], USS 3429.9->2780.3 MB [-18.9%], CPU_sum 70.2%->69.5%, step p95 30.3ms), C++ GTest (474/474 passed, arch2_nogpu_mode_skips_gl_uploads_and_frees_vertex_data), full pytest (2161 passed, 0 warnings)
---

# [ARCH-2] Dedicated Zero-VRAM & Low-RAM No-GPU Asset Bypass

## Problem

After Tier 1 optimizations (`PERF-2`, `PERF-3`, `NET-4`), each dedicated shard process still costs `~247.5 MB` GPU VRAM and `~458.7 MB` system RAM because headless dedicated shards allocate a `1024x768` OpenGL surface, enable shadows/grass/PBR/post-FX options, decompress every world diffuse/lightmap/bumpmap/GUI texture into RAM/VRAM (`Textures::get`), and upload every `Mesh` and `Texture` into GL VBO/IBO/VAO/texture memory — hitting a `~2 GB` VRAM ceiling at only `8` concurrent planet shards on an `8 GB` workstation GPU.

## Scope & Target Functions

- `kotor-coop/engine/include/reone/graphics/options.h` & `engine/src/apps/engine/optionsparser.cpp`:
  - Add `GraphicsOptions::dedicatedNoGpu` (`false` by default) and enable it strictly under `--dedicated` (`width=64`, `height=64`, disabling shadows, grass, particles, PBR, SSAO, SSR, bloom, AA, volumetrics, SSGI, reflections, saberFX, DOF, normalMaps) without altering non-dedicated `--headless` screenshot rendering.
- `kotor-coop/engine/include/reone/graphics/context.h`, `engine/src/libs/graphics/{context.cpp,di/module.cpp}`:
  - Expose lock-free `isNoGpuMode()` / `setNoGpuMode(bool)` wired in `GraphicsModule::init()` / `deinit()`.
- `kotor-coop/engine/src/libs/resource/provider/textures.cpp`, `engine/src/libs/graphics/{texture.cpp,mesh.cpp}`, `engine/src/libs/scene/node/grass.cpp`:
  - Bypass disk reads & DXT decode in `Textures::get` for `usage != TextureUsage::Font` when `dedicatedNoGpu` is set; skip GL texture/buffer/VAO uploads in `Texture::init()` and `Mesh::init()`/`update()` and free `_layers` / `_vertexData` while preserving CPU `_vertices`, `_faces`, `_aabb`, walkmesh, bones, and font `.txi` glyph metadata. Add null-guards in `GrassSceneNode::renderLeafs`.

## Design & Contracts

- **Simulation Parity Guaranteed:** Area `.lyt`/`.vis`/`.wok` walkmeshes, room AABBs, creature collision radii, animations/bones, and fonts remain loaded identically so combat, line-of-sight, pathfinding, and spawn validation stay 100% deterministic.
- **Render Isolation:** Non-dedicated `--headless` clients and windowed clients keep `dedicatedNoGpu == false` and perform normal OpenGL uploads and screenshots.

## Acceptance Criteria

- Dedicated shard (`--dedicated`) boots cleanly with `64x64` hidden surface and measurable reduction in per-shard GPU VRAM (`247.5 MB -> < 60 MB`) and RSS/boot time across an 8-shard cluster benchmark (`tools/mmo_fullscale_load_benchmark.py --mode server_scale`).
- Non-dedicated `--headless` frame capture (`capture <name>.tga`) remains untouched and renders full textures/meshes.

## Negative & Edge-Case Checks

- `Mesh::init()`, `Mesh::update()`, `Mesh::deinit()`, and `Texture::init()`/`deinit()` execute cleanly with zero GL context calls and zero crash when `isNoGpuMode()` is enabled.
- Null texture returns in dedicated no-GPU mode never trigger null dereferences in `MeshSceneNode`, `GrassSceneNode`, `EmitterSceneNode`, or `LightSceneNode`.

## Validation

- **C++ GTests (`474/474` passed across `70` suites, `0` failed):** Including `GraphicsNoGpuModeTest.arch2_nogpu_mode_skips_gl_uploads_and_frees_vertex_data`.
- **Live 8-Shard Benchmark (`validation/2026-12-08-arch2-net5-merc1-event1-bounty1-e2e.json`, vs baseline `542e8b8`, `orphans=0`):**
  - **8-Shard Total VRAM:** `1,972.3 MB -> 51.5 MB` (`-1,920.8 MB` / **`-97.4%`**, `6.44 MB` per shard vs `247.5 MB`).
  - **8-Shard Total RSS / USS:** `3,810.8 MB -> 3,160.9 MB` (`-649.9 MB` / **`-17.1%`**) and USS `3,429.9 MB -> 2,780.3 MB` (`-18.9%`).
  - **Shard Boots & Tick Pacing:** `301nar` `5.83s`, `501ond` `5.95s`, `manm26aa` `7.8s`, `201tel` `8.19s`, `tat_m17aa` `8.19s`, `danm13` `8.45s`, `tar_m02aa` `10.06s`, `raid_star_forge` `11.03s`; 8-shard `CPU_sum = 69.5%`, `step p95 = 30.3ms`.
  - Also fixed null-`_border` dereference in `Control::setBorderColor`/`getBorderColor` + `PresentationGUI::fillK2SectionStrip` (`--hud k2` dedicated startup) and guarded `Game::render` / `Mesh::draw` / `Texture::bind`+`refresh` when GPU assets are bypassed.
