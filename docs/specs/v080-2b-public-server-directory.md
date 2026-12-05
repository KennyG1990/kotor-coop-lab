---
id: V080-2B
title: Public MMO Server Directory & Launcher Browser Tab
repo: kotor-coop-lab
milestone: v0.8.0
status: Todo
labels: enhancement, social, networking, launcher, spec-sheet, repo:kotor-coop-lab
source_ref: Remaining v0.8.0 social discovery feature
commits: Pending implementation
validation: Pending implementation & browser UI verification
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

- Planned: pytest API/mock directory tests + `browser` subagent Launcher Server Browser inspection.
