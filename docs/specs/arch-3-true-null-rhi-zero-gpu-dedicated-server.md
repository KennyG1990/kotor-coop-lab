---
id: ARCH-3
title: True Zero-GPU Null-RHI Dedicated Server
repo: kotor-unscripted
milestone: v0.9.0-alpha-hardening
status: Done
labels: performance, engine, dedicated-server, spec-sheet, repo:kotor-unscripted
source_ref: kotor-coop/engine/src/apps/engine/{engine.h,engine.cpp,optionsparser.cpp}, kotor-coop/engine/src/libs/graphics/{window.cpp,context.cpp,uniformbuffer.cpp,shader.cpp,shaderprogram.cpp,framebuffer.cpp,renderbuffer.cpp,gputimer.cpp,pbrtextures.cpp,texture.cpp}, kotor-coop/engine/src/libs/resource/provider/shaders.cpp, kotor-coop/engine/test/game/coopnet.cpp, kotor-coop/kotor_player2/sandbox_cluster.py, kotor-coop/tools/vps/{kotor-unscripted-mmo.service.template,setup_hetzner_ubuntu.sh}, kotor-coop/tests/test_vps_portability_and_deploy.py
commits: main (ARCH-3: True Zero-GPU Null-RHI Dedicated Server)
validation: validation/2026-12-08-arch3-true-null-rhi-zero-gpu.json (all_passed=True, orphans=0; 8-shard VRAM 1972.3->0.0 MB [-100.0% vs 542e8b8], 51.5->0.0 MB [-100.0% vs ARCH-2 7eb6b4a]; RSS 3810.8->2476.4 MB [-35.0% vs 542e8b8], 3160.9->2476.4 MB [-21.7% vs 7eb6b4a]; USS 3429.9->2311.6 MB [-32.6% vs 542e8b8], 2780.3->2311.6 MB [-16.9% vs 7eb6b4a]), Zero-GPU Negative Proofs A-E (SDL_VIDEODRIVER=nonexistent_driver_fail boot 3.937s, vram_mb=0.0, gpu_icd_hits=[], opengl32_mapped=False), C++ GTest (4152 passed / 13 skipped / 0 failed; filtered 475/475), full pytest (2161 passed, 0 warnings), Wave 2 E2E (4/4)
---

# [ARCH-3] True Zero-GPU Null-RHI Dedicated Server

## Problem

`ARCH-2` (`7eb6b4a`) bypassed disk/DXT texture decoding and GPU mesh/texture uploads on `--dedicated` shards, cutting 8-shard VRAM by `97.4%` (`1,972.3 MB -> 51.5 MB`), but each dedicated shard still called `SDL_Init(SDL_INIT_VIDEO)`, created a hidden `64x64` OpenGL 4.0 Core window and context (`Window::init`), loaded OpenGL pointers via `gladLoadGL` (`Context::init`), initialized ImGui OpenGL3 (`imguiInitWindow`), allocated GL framebuffers/renderbuffers/UBOs, and extracted/compiled ~70 GLSL shaders (`Shaders::init`). Consequently, dedicated shards still consumed `~6.4 MB` VRAM per process on Windows and still required `Xvfb` + Mesa `llvmpipe` on headless Linux VPSs, failing completely on GPU-less hosts without software GL emulation.

## Scope & Target Functions

- `kotor-coop/engine/src/apps/engine/{engine.h,engine.cpp,optionsparser.cpp}`:
  - Add `--nullrhi` CLI option (and enable `_options.graphics.vkrt = false` + `dedicatedNoGpu = true` under both `--dedicated` and `--nullrhi`).
  - Track `_sdlVideoInited` and `_imguiInited` in `Engine`; skip `SDL_Init(SDL_INIT_VIDEO)`, `SDL_InitSubSystem(SDL_INIT_GAMEPAD)`, `imguiInit()`, `imguiInitWindow()`, `processEvents()`, `syncPointer()`, `imguiNewFrame()`, `imguiShutdown()`, and `SDL_Quit()` when `_options.graphics.dedicatedNoGpu` is enabled.
  - Reject `capture`, `capturebg`, and `capturedepth` console commands immediately in Null-RHI mode instead of queueing a render-loop capture that cannot run.
- `kotor-coop/engine/src/libs/graphics/{window.cpp,context.cpp,uniformbuffer.cpp,shader.cpp,shaderprogram.cpp,framebuffer.cpp,renderbuffer.cpp,gputimer.cpp,pbrtextures.cpp,texture.cpp}`:
  - Turn `Window::init()`/`deinit()`/`queryDisplayModes()`/`maxMonitorRefreshRate()`/`swap()`/`setRelativeMouseMode()` into zero-SDL Null-RHI implementations when `_options.dedicatedNoGpu` is enabled.
  - Guard `Context::init()` (`gladLoadGL` skipped, CPU state stacks initialized) and all GL state/framebuffer/blit/readback calls with `isNoGpuMode()`.
  - Guard `UniformBuffer`, `Shader`, `ShaderProgram`, `Framebuffer`, `Renderbuffer`, `gputimer`, `PBRTextures::refresh()`, and `Texture::unbind()` with `isNoGpuMode()` + zero-handle checks (`_nameGL != 0`) so zero OpenGL calls occur.
- `kotor-coop/engine/src/libs/resource/provider/shaders.cpp`:
  - Bypass `shaderpack.erf` resource reads, `#include` regex parsing, GLSL program binding, and uniform uploads in `Shaders::initShader()` / `Shaders::initShaderProgram()` when `_graphicsOpt.dedicatedNoGpu` is enabled.
- `kotor-coop/kotor_player2/sandbox_cluster.py`, `kotor-coop/tools/vps/{kotor-unscripted-mmo.service.template,setup_hetzner_ubuntu.sh}`, `kotor-coop/tests/test_vps_portability_and_deploy.py`:
  - Teach `build_shard_launch_plan` to launch `--dedicated` / `--nullrhi` POSIX shards directly without `xvfb-run` or `LIBGL_ALWAYS_SOFTWARE` Mesa env injection (keeping `xvfb-run` + Mesa only for non-Null-RHI `--headless` visual captures or `KOTOR_LEGACY_XVFB=1`), and drop mandatory `Xvfb`/Mesa dependencies from the systemd template and Ubuntu VPS bootstrap script.

## Design & Contracts

- **True Zero-GPU Dedicated Contract:** Under `--dedicated` (and `--nullrhi`), the engine process must never initialize SDL video, load an OpenGL driver/context, initialize ImGui OpenGL3, allocate GPU VRAM (`0.0 MB`), or depend on `DISPLAY` / `Xvfb` / Mesa `llvmpipe`.
- **Client & Headless Screenshot Preservation:** Non-dedicated windowed launches and `--headless` visual automation clients preserve full SDL3 video, OpenGL 4.0 Core, shader compilation, ImGui, and framebuffer capture behavior unchanged.
- **Deterministic Simulation Parity:** Walkmeshes, `.lyt`/`.vis` room visibility, AABBs, font glyph metrics, networking, scripting, AI, and world simulation remain bit-for-bit identical to `ARCH-2`.

## Acceptance Criteria

- C++ GTests pass with new `GraphicsNoGpuModeTest.arch3_true_null_rhi_inits_window_context_and_gl_objects_without_opengl` verifying `Window`, `Context`, `UniformBuffer`, `Shader`, `ShaderProgram`, `Framebuffer`, `Renderbuffer`, and `gputimer` succeed with zero OpenGL context.
- Dedicated shards boot to `dedicated status -> running` and `dumpstate -> in_game` even with `SDL_VIDEODRIVER=nonexistent_driver_fail` and `DISPLAY=""`.
- Live 8-shard hardware scale benchmark (`tools/mmo_fullscale_load_benchmark.py --mode server_scale`) measures `0.0 MB` total GPU VRAM across all 8 shards (`-100.0%` vs `1,972.3 MB` baseline and vs `51.5 MB` `ARCH-2`) with `ORPHAN_ENGINE_COUNT=0`, and Wave 2 E2E harness (`tools/mmo_wave2_replayability_and_perf_harness.py`) passes `4/4`.
- `build_shard_launch_plan` and VPS templates launch dedicated POSIX shards natively without `xvfb-run` or Mesa llvmpipe, while keeping legacy `xvfb-run` support for `--headless` visual tests.

## Negative & Edge-Case Checks

- `SDL_VIDEODRIVER=nonexistent_driver_fail` positive control: launching `engine.exe --headless` (without `--dedicated` or `--nullrhi`) MUST fail non-zero with `SDL_Init failed`, proving the env trap catches any SDL video initialization, whereas `--dedicated` MUST succeed cleanly.
- `capture`, `capturebg`, and `capturedepth` issued to a Null-RHI dedicated shard return a deterministic error rather than hanging or calling `glReadPixels`.
- No OpenGL ICD driver DLL (`nvoglv64.dll`, `atio6axx.dll`, `ig*icd64.dll`, etc.) is mapped into the running Null-RHI `--dedicated` shard process, and PDH dedicated GPU memory usage stays `0.0 MB`.
- Normal `--headless` screenshot capture (non-dedicated client) still renders non-black 1080p/720p pixels without regression.

## Validation

- **Sanitized Validation Report:** `validation/2026-12-08-arch3-true-null-rhi-zero-gpu.json` (`all_passed=True`, `orphan_engine_count=0`).
- **C++ GTests:**
  - Filtered (`*Coop*:*Dedicated*:*Control*:*control_protocol*:*Net*:*NoStory*:*GraphicsNoGpuMode*`): `475/475` passed across `70` suites (`9866 ms`), including `GraphicsNoGpuModeTest.arch3_true_null_rhi_inits_window_context_and_gl_objects_without_opengl`.
  - Full binary (`tests.exe`): `4,165` ran (`4,152` passed, `13` pre-existing skipped, `0` failed, `52.0s`).
- **Python Pytest (`NO_PROXY=127.0.0.1,localhost`):** `2,161/2,161` passed (`0` failed, `0` warnings, `250.53s`), including updated `tests/test_vps_portability_and_deploy.py`.
- **Deterministic Zero-GPU Proofs (`Proofs A-E`, `ORPHAN_ENGINE_COUNT=0`):**
  - `Proof D (Positive Control)`: `engine.exe --headless 1` under `SDL_VIDEODRIVER=nonexistent_driver_fail` exited `3` with `SDL_Init failed`.
  - `Proof A`: `engine.exe --dedicated` under `SDL_VIDEODRIVER=nonexistent_driver_fail` and `DISPLAY=""` booted `manm26aa` to `in_game` (`ticks 6 -> 15`, `"Null-RHI mode active"` logged) in `3.937s`.
  - `Proof B`: Running dedicated Null-RHI shard mapped `0` GPU ICD driver DLLs (`opengl32_mapped=False`, `gpu_icd_hits=[]`) and `0.0 MB` PDH GPU VRAM (`232.49 MB` RSS).
  - `Proof C`: `capture`, `capturebg`, and `capturedepth` rejected cleanly (`capture... unavailable in dedicated Null-RHI mode`).
  - `Proof E`: Normal isolated `--headless` client joining Null-RHI shard captured crisp `1024x768` rendered scene (`mean_luma=50.54`, visually verified).
- **Live Wave 2 E2E (`tools/mmo_wave2_replayability_and_perf_harness.py`):** `4/4` passed (`net5_aoi_live` `aoiCulled=109`, `merc1_live`, `event1_live`, `bounty1_live`, `orphans=0`).
- **Live 8-Shard Scale Benchmark (`tools/mmo_fullscale_load_benchmark.py --mode server_scale`, `orphans=0`):**
  - **VRAM (8 shards):** `1,972.3 MB` (`542e8b8`) -> `51.5 MB` (`7eb6b4a` ARCH-2) -> **`0.0 MB`** (`ARCH-3`, `-100.0%` vs both).
  - **RSS (8 shards):** `3,810.8 MB` (`542e8b8`) -> `3,160.9 MB` (`7eb6b4a`) -> **`2,476.4 MB`** (`-684.5 MB` / `-21.7%` vs `ARCH-2`, `-35.0%` vs `542e8b8`).
  - **USS (8 shards):** `3,429.9 MB` (`542e8b8`) -> `2,780.3 MB` (`7eb6b4a`) -> **`2,311.6 MB`** (`-468.7 MB` / `-16.9%` vs `ARCH-2`, `-32.6%` vs `542e8b8`).
  - **Pacing & Cold Boots:** `step_all p95 = 29.63 ms` (vs `30.3 ms`); `201tel` `8.19s -> 4.52s`, `raid_star_forge` `11.03s -> 7.11s`, `301nar` `5.83s -> 5.23s`, `501ond` `5.95s -> 4.94s`.
