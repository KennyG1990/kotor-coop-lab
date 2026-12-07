---
id: MMO-BUG-11
title: Wire C++ NPC & Boss Damage Multipliers into tune_npc & Combat Resolution
repo: kotor-unscripted
milestone: v0.9.0-alpha-hardening
status: Done
labels: bug, combat, engine, config, spec-sheet, repo:kotor-unscripted
source_ref: kotor-coop/engine/include/reone/game/object/creature.h, kotor-coop/engine/src/libs/game/coopflows.cpp, kotor-coop/engine/src/libs/game/coopfree.cpp, kotor-coop/kotor_player2/mmo_director.py
commits: main (Option A Foundation Hardening wave)
validation: C++ GTest 70/70 passed (CoopDedicatedSessionTest.tune_npc_damage_multiplier_and_poll_events), tests/test_perf_and_hardening.py (6/6 passed), validation/2026-12-07-perf1-data1-net1-bug11-e2e.json (4/4 live E2E passed; 1.0x avg 15.33 vs 4.0x avg 50.67, neg_rejected=true), full pytest suite (2116 passed)
---

# [MMO-BUG-11] Wire C++ NPC & Boss Damage Multipliers into tune_npc & Combat Resolution

## Problem

`[REPRODUCED]` `SandboxServerConfig.enemy_damage_multiplier` (`hardcore=1.5`, `raid-night=1.25`) and `SandboxServerConfig.boss_damage_multiplier` (`hardcore=1.5`, `raid-night=1.5`) are editable in Launcher UI, RCON `set`, and CLI presets, but `coopsandbox tune_npc` (`engine/src/libs/game/coopfree.cpp:3083`) and C++ combat resolution never accept or apply per-creature outgoing damage multipliers. Presets therefore scale HP without changing incoming damage pressure.

## Scope & Target Functions

- `engine/src/libs/game/object/creature.h` / `creature.cpp`: per-creature outgoing damage multiplier (`mmoDamageMultiplier`, clamped `[0.25, 5.0]`, default `1.0`)
- `engine/src/libs/game/action/attack.cpp` & combat spell damage application: scale hostile NPC -> player damage by `attacker->mmoDamageMultiplier()`
- `engine/src/libs/game/coopfree.cpp`: optional trailing `dmg_mult` parameter in `coopsandbox tune_npc`
- `kotor_player2/mmo_director.py`: pass `boss_damage_multiplier` (`raid_boss`) or `enemy_damage_multiplier` (`champion`/`mob`) from `_tune_npc_combat_ai`

## Design & Contracts

- Keep `mmoDamageMultiplier` strictly server-side on host NPC creatures (`default = 1.0f`); clamp parsed float arguments cleanly to `[0.25f, 5.0f]`.
- Keep existing `tune_npc` 5..7-arg invocations 100% backwards-compatible when `dmg_mult` is omitted.

## Acceptance Criteria

- Hardcore preset (`boss_damage_multiplier=1.5`, `enemy_damage_multiplier=1.5`) produces measurably higher incoming damage per swing/cast than Standard (`1.0x`) on identical host targets.

## Negative & Edge-Case Checks

- Invalid/NaN/out-of-range `dmg_mult` inputs are rejected or clamped safely without crashing or inverting healing/damage signs.
- Player-to-player PvP damage and healing effects remain unaffected by NPC damage scaling.

## Validation

- C++ GTest covering `tune_npc` damage multiplier clamping and combat roll scaling.
- Live headless Hardcore vs Standard incoming damage comparison probe.
