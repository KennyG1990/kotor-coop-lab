---
id: MMO-BUG-14
title: Fix Dynamic Bounty Execution Spawn Passing String Tag Instead of Integer Faction
repo: kotor-unscripted
milestone: v0.9.0-alpha-hardening
status: Done
labels: bug, quests, sandbox, spec-sheet, repo:kotor-unscripted
source_ref: kotor_player2/{mmo_progression.py,mmo_director.py}
commits: main (Wave 13 headless bug hunt)
validation: PASS — Strict C++-parity integer `args[5]` unit test in `tests/test_mmo_bughunt_wave13.py` & full `pytest tests` (2078 passed)
---

# [MMO-BUG-14] Fix Dynamic Bounty Execution Spawn Passing String Tag Instead of Integer Faction

## Problem

`[REPRODUCED]` Auditing every `self._sandbox_op('spawn', ...)` caller against C++ `coopfree.cpp:2653` (`Usage: coopsandbox spawn <tpl> <x> <y> <z> <faction> [hp]`) revealed `_materialize_player_quests_for_zone` (`mmo_progression.py:917-918`) invoked `'spawn', 'g_darkjedi01', x, y, z, f'dq_fug_{qid}', str(hp_val)`. C++ `parseInt(args[5], fac)` rejected the non-numeric tag string with `"coopsandbox spawn: invalid coordinates or faction"`, causing `except RuntimeError: pass` to silently drop every `bounty_execution` fugitive spawn in live engine runs (masked in unit tests because fake host did not validate integer `args[5]`).

## Scope & Target Functions

- `kotor_player2/mmo_progression.py`: `_materialize_player_quests_for_zone` (`arch == 'bounty_execution'`)
- `kotor_player2/mmo_director.py`: `_update_combat_and_spawns` (`dq_spawns` safe-zone `managed_ids` exemption)
- `tests/test_mmo_bughunt_wave13.py`: strict C++-parity integer `args[5]` test

## Design & Contracts

- Pass integer faction `1` (`Faction::Hostile1`) as `args[5]` and `str(hp_val)` as `args[6]` when spawning `bounty_execution` fugitives.
- Include active `dq_spawns` `champion_id` values in safe-zone `managed_ids` so materialized bounty fugitives are never silently pacified before engagement.

## Acceptance Criteria

- Accepting or entering a zone with a `bounty_execution` dynamic quest calls `coopsandbox spawn g_darkjedi01 <x> <y> <z> 1 <hp>` and populates `daemon.dq_spawns[qid]['champion_id']`.

## Negative & Edge-Case Checks

- A fake host validating `int(args[5])` identically to C++ `coopfree.cpp:2663` accepts the command without raising `RuntimeError` or silently dropping `dq_spawns[qid]`.

## Validation

- `$env:NO_PROXY = '127.0.0.1,localhost'; python -m pytest tests/test_mmo_bughunt_wave13.py tests/test_dynamic_quests_and_origins.py -q`
