---
id: MMO-BUG-4
title: Fix _buy_kolto_crystal Zero-Credit Bypass & K2 Focusing Crystal Grant
repo: kotor-coop-lab
milestone: v0.8.0
status: Done
labels: bug, mmo-economy, cross-epoch, spec-sheet, repo:kotor-coop-lab
source_ref: MMO server/client live bug hunt
commits: kotor-coop@self-directed-build
validation: validation/2026-12-05-kjk-t2-1-probes-contact-shadows-and-mmo-bughunt.json
---

# [MMO-BUG-4] Fix _buy_kolto_crystal Zero-Credit Bypass & K2 Focusing Crystal Grant

## Problem

`_buy_kolto_crystal` in `SandboxServerDaemon` used `int((guest_entry.get('guest') or {}).get('credits') or prec.get('server_credits') or 0)`. When a player had `0` live credits in wallet (`guest['credits'] == 0`), Python truthiness fell back to stale `prec['server_credits']` and allowed an improper `grant -200` / purchase attempt. Additionally, K2 shards hardcoded K1 template `g_w_sbrcrstl01` instead of native K2 crystal `u_l_crys_01`.

## Scope & Target Functions

- `kotor-coop/kotor_player2/sandbox_server.py`: `SandboxServerDaemon._buy_kolto_crystal`

## Design & Contracts

- Prefer live `inventory` credits when available, else `guest['credits']` using explicit `is not None` (never `or`), else `prec.get('server_credits')`.
- Resolve `crystal_tpl = 'u_l_crys_01'` when `self.zone.game_id == 'k2'` and `'g_w_sbrcrstl01'` in K1 shards.

## Acceptance Criteria

- Live `0`-credit players fail closed with `< 200 cr` even if `server_credits` is stale `999`.
- K2 shards deliver native `u_l_crys_01` Focusing Crystal alongside `g_i_medeqpmnt04`.

## Negative & Edge-Case Checks

- `0`-credit live player receives zero items and triggers zero negative `grant` commands.

## Validation

- Verified by `tests/test_mmo_bugfixes.py::test_mmo_bug_4_kolto_zero_credit_guard_and_k2_crystal`, `tests/test_sandbox_server.py`, and live hidden-engine check.
