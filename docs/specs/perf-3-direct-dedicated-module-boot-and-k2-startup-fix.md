---
id: PERF-3
title: Direct Dedicated Start-Module Boot & Skip Retail Legal Intro Video
repo: kotor-unscripted
milestone: v0.9.0-alpha-hardening
status: Done
labels: performance, dedicated, k2, startup, spec-sheet, repo:kotor-unscripted
source_ref: kotor-coop/engine/include/reone/game/gui/chargen.h, kotor-coop/engine/src/libs/game/gui/chargen.cpp, kotor-coop/engine/src/libs/game/game.cpp, kotor-coop/engine/src/libs/game/dedicated.cpp, kotor-coop/engine/src/libs/game/dedicatedgame.cpp, kotor-coop/kotor_player2/sandbox_cluster.py
commits: main (Tier 1 Server Performance Wave)
validation: validation/2026-12-08-perf2-perf3-net4-benchmark.json (all_passed=True, orphans=0; K2 301nar cold boot 41.26s->7.03s [5.87x] multizone & 7.56s server_scale; 501ond 7.45s; 201tel 7.77s; K1 raid_star_forge 16.51s->8.58s [1.92x]; danm13 21.56s->9.53s, manm26aa 18.89s->8.41s, tat_m17aa 20.58s->9.03s; idle GW tar_m02aa 16.81s->10.58s [1.59x]), C++ GTest DedicatedTest+control_protocol (45/45), full pytest (2151 passed)
---

# [PERF-3] Direct Dedicated Start-Module Boot & Skip Retail Legal Intro Video

## Problem

Baseline live profiling (`validation/2026-12-08-fullscale-load-profile.json`, `6e376ab`) showed K1 dedicated shards booting in `16.81–21.56s` and K2 dedicated shards (`301nar`) taking **`41.26s`** (`autoskipenable` max `4,305.67ms`). Root causes:
1. `Game::init()` (`game.cpp:613`) triggers `playVideo("legal")` even under `--dedicated`.
2. `DedicatedGameBackend::startNewGame(module)` runs `"newgame 2 Server"`, which unconditionally loads retail starter modules (`end_m01aa` for K1, heavy Peragus prologue `001ebo` for K2), waits for `worldReady()` to settle past initial movies/dialogs, and only then executes `"warp <module>"` (reloading a second module from scratch).
3. `wait_for_dedicated_world` in `sandbox_cluster.py` unconditionally issues `autoskipenable 1`, 256 `autoskipentries`, and 64 `autoskipreplies` on every boot and polls every `0.35s`.

## Scope & Target Functions

- `kotor-coop/engine/include/reone/game/gui/chargen.h` & `engine/src/libs/game/gui/chargen.cpp`: add optional `startModule` parameter to `CharacterGeneration::finishQuickForAutomation` and load it directly in `CharacterGeneration::finish()` when non-empty.
- `kotor-coop/engine/src/libs/game/game.cpp`: skip `playVideo("legal")` when `_options.dedicated.enabled` in `Game::init()`, and extend `Game::consoleNewGame` to accept optional `--module <resref>`.
- `kotor-coop/engine/src/libs/game/dedicatedgame.cpp`: pass `--module <module>` in `DedicatedGameBackend::startNewGame` (after validating module resref) and skip redundant `warp` in `worldReady()` once `currentModule()` matches target.
- `kotor-coop/kotor_player2/sandbox_cluster.py`: make `autoskipenable`/`autoskipentries`/`autoskipreplies` lazy in `wait_for_dedicated_world` and shorten poll sleep to `0.10s`.

## Design & Contracts

- **Direct First-Load Boot:** Dedicated hosts load `--dedicated-start-module` during initial character-generation completion without ever parsing `end_m01aa` or `001ebo` resources.
- **Validation & Safe Fallback:** Module resrefs passed to `consoleNewGame --module` and `DedicatedGameBackend::startNewGame` must match `[A-Za-z0-9_-]` (`1..32` chars); `worldReady()` still checks `boost::to_lower_copy(currentModule()) == boost::to_lower_copy(module)` and retains `warp <module>` fallback if a save/fallback landed elsewhere.
- **Single-Player & Client Behavior Unchanged:** Non-dedicated launches and plain `newgame [slot] [name]` keep existing `legal` video and starter modules (`end_m01aa` / `001ebo`) untouched.

## Acceptance Criteria

- Both K1 (`tar_m02aa`, `raid_star_forge`) and K2 (`301nar`) dedicated shards boot directly into target zones without Endar Spire / Peragus loads or legal videos.
- Measured cold boot latency improves substantially vs archived baseline (`16.8–21.6s` K1, `41.26s` K2 `301nar`), and world scripts/doors/npcs remain functional for connecting co-op guests.

## Negative & Edge-Case Checks

- `newgame 2 Server --module` with missing argument or invalid characters (`..`, spaces, `;`, >32 chars) throws cleanly without loading arbitrary paths.
- `DedicatedGameBackend::startNewGame` rejects malformed module names and returns `false` with a clear error message rather than issuing unsafe console commands.

## Validation

- C++ GTests covering valid direct-module `DedicatedGameBackend::startNewGame`, redundant-warp bypass when already in target module, and invalid module name rejection.
- Live K1 + K2 (`301nar`) dedicated cold boot + client join + movement verification in `tools/mmo_fullscale_load_benchmark.py`.
