---
id: KJK-T2-5
title: Deterministic Peer-Synced Weather (FNV-1a Epoch & DisableWeather)
repo: kotor-coop-player2
milestone: kjk-tier2
status: Done
labels: enhancement, world, networking, spec-sheet, repo:kotor-coop-player2
source_ref: kjk-engine/kjk docs/GRASS-WEATHER.md, crates/game/src/weather.rs (MIT)
commits: kotor-coop-player2@29eaea7, kotor-coop@8867b3c
validation: validation/2026-12-05-kjk-t2-4a-fog-vis-and-t2-5-weather.json
---

# [KJK-T2-5] Deterministic Peer-Synced Weather (FNV-1a Epoch & DisableWeather)

## Problem

Connected co-op/MMO players in outdoor weather zones saw divergent random rain/snow/lightning state unless extra weather packets were streamed, and indoor/covered rooms (`ARE_Rooms::DisableWeather`) needed deterministic sheltering.

## Scope & Target Functions

- `kotor-coop-player2/include/reone/scene/weather.h`: `evaluateDeterministicWeather`
- `kotor-coop-player2/src/libs/scene/graph.cpp`: 64-bit `FNV-1a` + SplitMix64 `300s` epoch rolls & `12s` crossfade
- `kotor-coop-player2/include/reone/game/coopsession.h`: `CoopSession::appliedTick()`
- `kotor-coop-player2/src/libs/game/object/area.cpp` & `game.cpp`: `ARE_Rooms::DisableWeather` shelter + synced clock
- `kotor-coop-player2/test/scene/weather.cpp`

## Design & Contracts

- Seed 300-second epochs via 64-bit `FNV-1a(area_resref, epoch, channel)` + SplitMix64 percentage rolls compared against `ChanceRain`/`ChanceSnow`/`ChanceLightning`, with a `12s` smooth crossfade across epoch boundaries.
- Drive simulation time from host tick (`_tickCount` / `CoopSession::appliedTick()`) so all peers stay locked at zero extra network bandwidth.
- Parse `ARE_Rooms::DisableWeather` per room and fade weather emitter intensity cleanly under sheltered rooms.

## Acceptance Criteria

- Two peers in the same area/tick observe identical weather states and transition epochs simultaneously, and walking into `DisableWeather != 0` rooms shelters cleanly.

## Negative & Edge-Case Checks

- Indoor modules with `ChanceRain=0, ChanceSnow=0, ChanceLightning=0` emit zero precipitation.
- Tick clock jumps never divide by zero or produce negative blend weights.

## Validation

- Verified via `test/scene/weather.cpp`, full `tests.exe` (`4097 passed, 0 failed`), and live `danm13` check (`qa-kjk-t2-weather-outdoor.png`) in `validation/2026-12-05-kjk-t2-4a-fog-vis-and-t2-5-weather.json`.
