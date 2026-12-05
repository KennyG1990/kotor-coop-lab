---
id: KJK-T2-6
title: Launcher One-Click Join-Code UI Over Existing --coop-server & Seat Tokens
repo: kotor-coop-lab
milestone: kjk-tier2
status: Todo
labels: enhancement, networking, ux, launcher, spec-sheet, repo:kotor-coop-lab
source_ref: kjk-engine/kjk docs/NET.md, crates/game/src/seat_tokens.rs (MIT)
commits: Backend coop_rejoin.json & --coop-server/--coop-relay-only already in kotor-coop-player2; Launcher UI pending
validation: Pending pytest launcher API tests + browser subagent UI inspection + WAN relay check
---

# [KJK-T2-6] Launcher One-Click Join-Code UI Over Existing --coop-server & Seat Tokens

## Problem

Reconcile showed `kotor-coop-player2` already implements `coop_rejoin.json` (`rejoinToken`) and `--coop-server` / `--coop-relay-only` (`createOnlineHostTransport` / `createCodeClientTransport`), but the Unified Launcher UI does not yet expose one-click join-code creation, copy, and paste-to-join UX.

## Scope & Target Functions

- `kotor-coop/kotor_player2/launcher_app.py`: Co-Op Host/Join endpoints supporting join code + relay-only toggle
- `kotor-coop/kotor_player2/launcher_ui.html`: clean join-code display, copy button, and paste-to-join form
- `kotor-coop/tests/test_launcher_join_code.py`

## Design & Contracts

- Expose `--coop-server` / `--coop-relay-only` args from Launcher Host/Join flows using clear human-readable join-code controls.
- Surface `coop_rejoin.json` reconnect availability cleanly in the Launcher status card without leaking raw tokens in public logs.

## Acceptance Criteria

- Host can launch with one click and copy a shareable join code; client can paste the join code and connect without manual router port forwarding.

## Negative & Edge-Case Checks

- Malformed/empty join codes return clear inline UI validation errors before spawning `engine.exe`.

## Validation

- Planned: `pytest` API/validation checks + `browser` subagent visual/DOM verification (`Model='flash'`) + local relay round-trip test.
