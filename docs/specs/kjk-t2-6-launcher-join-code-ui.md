---
id: KJK-T2-6
title: Launcher One-Click Join-Code UI Over Existing --coop-server & Seat Tokens
repo: kotor-unscripted
milestone: kjk-tier2
status: In Progress
labels: enhancement, networking, ux, launcher, spec-sheet, repo:kotor-unscripted
source_ref: kotor-coop/kotor_player2/{join_code.py,launcher_app.py,launcher_ui.html}, kotor-coop/tools/launcher.py, kotor-coop/tests/test_launcher_join_code.py, engine/tools/coopserver/{coopserver.py,joincode.py}, engine/src/libs/net/joincode.cpp
commits: Pending commit
validation: PARTIAL (validation/2026-12-08-kjk-t2-6-launcher-join-code.json): 28/28 pytest passed (unit, redaction, HTTP security/lifecycle, live coopserver.py + TURN wire round-trip); browser DevTools UI signoff BLOCKED on missing DevToolsActivePort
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

- Evidence JSON: `validation/2026-12-08-kjk-t2-6-launcher-join-code.json`
- Backend, Security, Wire Relay & Spec Tests (`VERIFIED`): `python -m pytest tests/test_launcher_join_code.py tests/test_launcher_server.py tests/test_launcher_preflight.py tests/test_spec_sheets.py -v` -> `28 passed, 0 failed` (`37.57s`), including live `coopserver.py --builtin-turn --allow-private-peers` host/join/signal/reissue/`bad_code` round-trip and raw `coop_rejoin.json` token redaction checks.
- Rendered Browser Visual/DOM Gate (`BLOCKED` -> spec remains `In Progress`): Chrome DevTools MCP could not attach (`DevToolsActivePort` missing / HTTP 403). Must run rendered browser inspection once `chrome://inspect/#remote-debugging` is enabled before marking `Done`.
