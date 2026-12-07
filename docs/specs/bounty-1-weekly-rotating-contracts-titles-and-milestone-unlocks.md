---
id: BOUNTY-1
title: Weekly Rotating Galaxy Bounties, Streak Multipliers, and Alignment/Faction Titles
repo: kotor-coop
milestone: v0.9.0-mmo-pillars
status: Todo
labels: enhancement, quests, progression
source_ref: kotor-coop/kotor_player2/{dynamic_quests.py,sandbox_server.py,mmo_comlink.py}
commits: pending
validation: pending (Todo spec sheet; implementation not started)
---

# [BOUNTY-1] Weekly Rotating Galaxy Bounties, Streak Multipliers, and Alignment/Faction Titles

## Problem

[dynamic_quests.py](file:///g:/DEV_ENV/projects/SwToR_Co-Op_Player2/kotor-coop/kotor_player2/dynamic_quests.py) tracks `quests_completed` and `dynamic_quests_completed` as raw integers in `players.json`, offering neither a shared weekly objective across the server nor visible prestige titles and cosmetic unlocks tied to Dark/Light alignment milestones (`RACE-1`/`RACE-2`) and faction mastery.

## Scope & Target Functions

- `kotor-coop/kotor_player2/dynamic_quests.py`: add `generate_weekly_bounties(year, iso_week, *, server_seed=...)` building 3 shared galaxy-wide curated contracts per ISO week (`1` Elite Fugitive Hunt, `1` Cross-Sector Sabotage/Salvage, `1` High-Court Murder Arbitration).
- `kotor-coop/kotor_player2/sandbox_server.py` & `mmo_comlink.py`: persist `weekly_progress`, `bounty_streak`, `unlocked_titles`, and `active_title` in `players.json` (`_save_players`); add `!bounty`, `!title [set <id>|list]`, chat prefix rendering (`[<Title>] Speaker: ...`), and Light/Dark milestone checks (`goodEvil <= 10` / `goodEvil >= 90`).

## Design & Contracts

- **Deterministic ISO-Week Rotation:** All shards across one cluster compute identical weekly targets from `(iso_year, iso_week, server_seed)` so guildmates on different planets work toward the same 3 Weekly Bounties simultaneously.
- **Streak & Prestige Rewards (Zero Inflation):** Clearing all `3/3` in an ISO week increments `bounty_streak` (`+10%` Salvage Core/token bonus capped cleanly at `3` weeks, without breaking `STRESS-1` credit sinks) and unlocks milestone rewards:
  - Collectible chat/profile titles (`[Ahto Arbiter]`, `[Dread Slayer]`, `[Mandalorian Hunter]`, Dark Stage 4 `[Sith Ascendant]`, Light `[Paragon Sentinel]`).
  - Cosmetic saber color crystals & special `RACE-2` skin/palette tokens stored in `players.json` without inflating combat DPS ceiling.

## Acceptance Criteria

- Every player on a cluster sees identical 3 weekly contracts (`!bounty`), completes them cleanly through existing `dynamic_quests.py` interactions, persists progress across shards/restarts, and toggles earned titles (`!title`) in chat and rosters.
- Reaching full Dark Side (`0..10`) or Light Side (`90..100`) awards the corresponding alignment title once per character.

## Negative & Edge-Case Checks

- Completing the same weekly contract slot twice in the same ISO week is rejected (`already claimed this week`), preventing streak or reward farming.
- Arbitrary user-typed strings passed to `!title set <name>` are rejected against `prec['unlocked_titles']` whitelist (no forged admin/NPC prefixes or chat injection).
- Week rollover resets `weekly_progress` cleanly while expiring streak only if an entire week was missed.

## Validation

- Pending unit tests in `tests/test_weekly_bounties_and_titles.py` covering deterministic ISO-week generation, duplicate-claim rejection, spoofed-title rejection, and streak cap math.
