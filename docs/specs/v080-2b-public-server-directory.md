---
id: V080-2B
title: Public MMO Server Directory & Launcher Browser Tab
repo: kotor-coop-lab
milestone: v0.8.0
status: Done
labels: enhancement, social, networking, launcher, spec-sheet, repo:kotor-coop-lab
source_ref: Remaining v0.8.0 social discovery feature
commits: kotor-coop@0372fb1
validation: validation/2026-12-06-v080-refactor-directory-and-release.json
---

# [V080-2B] Public MMO Server Directory & Launcher Browser Tab

## Problem

New players cannot browse active community MMO shards without out-of-band IP/port sharing.

## Scope & Target Functions

- `kotor-coop/kotor_player2/launcher_app.py` & `launcher_ui.html`: Server Directory view & opt-in listing client
- `kotor-coop/tools/sandbox_server.py`: opt-in public heartbeat publisher (disabled by default for private servers)

## Design & Contracts

- Require explicit `--public` / UI opt-in before publishing server title, shard epoch mode, player count, and join address/code.
- Expire stale server entries automatically via TTL heartbeat window.

## Acceptance Criteria

- Opted-in servers appear in the Launcher Server Browser with live player counts and one-click connect.

## Negative & Edge-Case Checks

- Private servers (`public=False`, default) never publish IP/endpoint externally.
- Directory endpoint unreachable degrades gracefully in the Launcher UI without blocking local/direct connect.

## Validation

- Verified: `tests/test_server_directory.py` + `tests/test_launcher_server.py` (`17 passed`), full `pytest tests/` (`2073 passed` pre-UI-polish + `3/3` `test_qa_launcher_and_udp_mux.py` post-polish), and live Chromium `browser` verification of `#sandboxTabBrowserBtn` ("Server Browser"), `1-click Connect` prefill, default-unchecked `#sbxSrvPublic` opt-in toggle, and graceful offline directory degradation (`0` console/page errors).
