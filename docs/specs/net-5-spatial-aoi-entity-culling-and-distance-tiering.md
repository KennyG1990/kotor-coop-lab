---
id: NET-5
title: Spatial Area-of-Interest (AOI) Entity Culling & Distance Tiering
repo: kotor-unscripted
milestone: v0.9.0-alpha-hardening
status: Done
labels: performance, networking, engine, mmo-sandbox, spec-sheet, repo:kotor-unscripted
source_ref: kotor-coop/engine/include/reone/game/coopsession.h, kotor-coop/engine/src/libs/game/coopsession.cpp, kotor-coop/engine/test/game/coopnet.cpp
commits: main (Wave 2: ARCH-2, NET-5, MERC-1, EVENT-1, BOUNTY-1 & AAR Bug Sweep)
validation: validation/2026-12-08-arch2-net5-merc1-event1-bounty1-e2e.json (all_passed=True, orphans=0; live E2E net5_aoi_live aoiCulled=109), C++ GTest (474/474 passed, net5_spatial_aoi_culls_far_npcs_throttles_mid_range_and_preserves_exemptions), full pytest (2161 passed, 0 warnings)
---

# [NET-5] Spatial Area-of-Interest (AOI) Entity Culling & Distance Tiering

## Problem

Under `CoopSession::hostSendSnapshot` (`coopsession.cpp`), every tick iterates and delta-encodes every entity in `snapshot.entities` for every connected client regardless of distance. When shards host `16` players plus mercenaries (`MERC-1`), camps, patrols, and Galaxy Invasion waves (`EVENT-1`), transmitting every distant NPC state at `30 Hz` multiplies bandwidth and snapshot CPU linearly with `players * entities`.

## Scope & Target Functions

- `kotor-coop/engine/include/reone/game/coopsession.h`: add `aoiCulled`, `lastAoiCulled`, and `aoiVisibleIds` hysteresis tracking fields on `CoopSession::HostClient`.
- `kotor-coop/engine/src/libs/game/coopsession.cpp`: filter `filtered.entities` inside `hostSendSnapshot` (scoped strictly to `freeMode() && _sandboxHostActive && client.guestId != 0`) and report `aoiCulled` + `lastAoiCulled` in `statusJson()`.

## Design & Contracts

- **3-Tier Distance Policy (`10m` Hysteresis Band):**
  - **Near (`<= 65m`):** Full `30 Hz` replication on every tick.
  - **Mid (`65m < d <= 115m`, or `<= 125m` while already visible):** Throttled to every `4`th tick (`~7.5 Hz`) by preserving previous tick state from `previous->entities`.
  - **Far (`> 125m` leave / `> 115m` enter):** Removed from `filtered.entities` so `hostEncodeSnapshot` automatically emits `kFieldRemoved` once and re-spawns cleanly on re-entry.
- **Mandatory Exemptions:** Observer's own `client.guestId`, all `isPlayerControlled(id)` guest avatars, `EntityType::Door`, and `EntityType::Placeable` are never culled or throttled so remote players, world interactables, chests, and docking terminals stay visible across the entire module.

## Acceptance Criteria

- In Free-Mode dedicated sandbox shards, NPC creatures beyond `125m` are omitted from client delta snapshots (`aoiCulled` increments) while re-entering `< 115m` restores them seamlessly via existing `hostEncodeSnapshot` full-mask emission.
- Story Mode and non-sandbox co-op sessions remain 100% untouched.

## Negative & Edge-Case Checks

- Entities oscillating between `116m` and `124m` do not flicker remove/spawn (`10m` enter `115m` vs leave `125m` hysteresis).
- Doors, placeables, self creature, and remote player guests at `> 150m` remain present in every snapshot.

## Validation

- **C++ GTests (`474/474` passed, `0` failed):** Including `CoopNetTest.net5_spatial_aoi_culls_far_npcs_throttles_mid_range_and_preserves_exemptions` verifying `<= 65m` full tick updates, `65–115m` 4-tick throttle, `> 125m` / `< 115m` hysteresis band without flicker, and exemption of self/players/doors/placeables.
- **Live Hidden-Engine E2E (`validation/2026-12-08-arch2-net5-merc1-event1-bounty1-e2e.json`):** `net5_aoi_live` passed (`aoiCulled = 109` entities culled from client delta snapshot on `tar_m03aa` while keeping near NPCs, guests, and props active, `orphan_engine_count = 0`).
