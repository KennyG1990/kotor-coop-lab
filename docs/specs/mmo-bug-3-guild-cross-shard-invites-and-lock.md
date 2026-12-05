---
id: MMO-BUG-3
title: Persist Guild Invites Across Shards & Lock Entire Read-Modify-Write
repo: kotor-coop-lab
milestone: v0.8.0
status: Done
labels: bug, social, persistence, spec-sheet, repo:kotor-coop-lab
source_ref: MMO server/client live bug hunt
commits: kotor-coop@self-directed-build
validation: validation/2026-12-05-kjk-t2-1-probes-contact-shadows-and-mmo-bughunt.json
---

# [MMO-BUG-3] Persist Guild Invites Across Shards & Lock Entire Read-Modify-Write

## Problem

`GuildManager` previously held `self.invites` strictly in process memory (breaking invites when the target player traveled across shards or reconnected), released `self.lock` between `_load()` and `_save()` (allowing lost updates under multi-shard concurrency), and did not enforce `MAX_GUILD_MEMBERS` inside `accept()`.

## Scope & Target Functions

- `kotor-coop/kotor_player2/mmo_social.py`: `GuildManager` (`_load_unlocked`, `_save_unlocked`, `_invites_path`, `create`, `invite`, `accept`, `leave`, `kick`, `guild_of`)

## Design & Contracts

- Hold `self.lock` (defaulting to an internal `threading.RLock` when caller omits `lock`) across the entire read-modify-write cycle of every mutating method using `_load_unlocked()` / `_save_unlocked()`.
- Atomically persist pending invites to `<server_dir>/guild_invites.json` so any shard reading the shared server directory sees invites immediately without breaking `<server_dir>/guilds.json` backwards compatibility.
- Enforce `len(members) >= MAX_GUILD_MEMBERS` inside `accept()` before appending.

## Acceptance Criteria

- Invites created on one shard (`GuildManager` instance A) are accepted cleanly on another shard (instance B).
- `accept()` rejects joining when a guild reaches `MAX_GUILD_MEMBERS`.

## Negative & Edge-Case Checks

- Accepting a missing invite or joining at member cap fails closed without mutating `guilds.json`.

## Validation

- Verified by `tests/test_mmo_bugfixes.py::test_mmo_bug_3_guild_cross_shard_invites_and_member_cap` and `tests/test_mmo_social_and_combat_depth.py`.
