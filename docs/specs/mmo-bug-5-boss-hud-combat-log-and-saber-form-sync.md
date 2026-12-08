---
id: MMO-BUG-5
title: Fix Boss HUD Target Overlap, Remote Combat Log Tab, Active Saber Form Sync & Lv-50 Help
repo: kotor-coop-player2
milestone: v0.9.0-alpha-hardening
status: Done
labels: bug, ui, replication, spec-sheet, repo:kotor-coop-player2
source_ref: Live Lv-50 Star Forge Malak Raid Verification (`k2-in-k1-lv50-malak-demo.md`)
commits: kotor-unscripted@main
validation: validation/2026-12-07-mmo-bug5-mp2-net3-e2e.json (8/8 PASS, 1920x1080 & 1280x720 Boss HUD + Combat tab + Form * PNGs inspected); C++ GTests 409 passed (57 suites); pytest 2147 passed (0 failed, 0 warnings)
---

# [MMO-BUG-5] Fix Boss HUD Target Overlap, Remote Combat Log Tab, Active Saber Form Sync & Lv-50 Help

## Problem

`[REPRODUCED]` Live 4-process Star Forge Lv-50 Darth Malak verification surfaced 4 UI/replication defects:
1. Boss HUD header overlaps when a boss acquires a long target (`Darth Malak (Lv 50) -> BastilaMaster` collides with right-aligned `[P2/4] 30750` HP readout).
2. Remote clients' native `Messages -> Combat` tab remains empty because host `LogChannel::Combat` d20 rolls only broadcast to MMO `[Combat]` chat, not native `MessageLog`.
3. `coopCharacterSheet` (`src/libs/game/coopprogress.cpp:651-691`) omits `activeForm` (`258..268`), leaving remote clients' lightsaber form action-bar `*` badge visually unlit even while host combat math applies `saberFormInEffect`.
4. `coopsandbox set_level` (`src/libs/game/coopfree.cpp:3760,3772`) prints stale `1..20` range help text even though `kCoopGuestLevelCap == 50`.

## Scope & Target Functions

- `kotor-coop-player2/src/libs/game/coopchatui.cpp`: Boss HUD target label truncation / two-line split layout
- `kotor-coop-player2/src/libs/game/coopsession.cpp`: replicate host combat summary lines into client `MessageLog` (`Combat` tab)
- `kotor-coop-player2/src/libs/game/coopprogress.cpp`: serialize & apply `activeForm` in `coopCharacterSheet`
- `kotor-coop-player2/src/libs/game/coopfree.cpp`: update `set_level` range string to `1..50` (`kCoopGuestLevelCap`)

## Design & Contracts

- Ellipsize or wrap `-> <targetName>` onto its own sub-row or bounded width in Boss HUD (`coopchatui.cpp`) with a strict horizontal gutter (`>= 12px`) clear of `[P.../...] <HP>`.
- Extend `coopCharacterSheet` payload with `activeForm` and sync local creature `setSaberFormInEffect` safely on remote client arrival so action-bar `*` indicator renders accurately.
- Forward concise combat d20 hit/damage/save entries to client `MessageLog` (`Combat` channel) whenever combat feedback replicates.
- Update `coopsandbox set_level` usage/error literal to `kCoopGuestLevelCap` (`1..50`).

## Acceptance Criteria

- Boss HUD has zero glyph overlap with 24-character boss and player names at both `1920x1080` and `1280x720`.
- Remote clients see live d20 attack/damage entries inside `Messages -> Combat` AND display the `*` badge on their active KotOR II Lightsaber Form (`258..268`).

## Negative & Edge-Case Checks

- Invalid or unknown `activeForm` IDs received over net packets are clamped/ignored cleanly with zero crashes.
- `coopsandbox set_level 51` or `0` rejects with `1..50` error message.

## Validation

- Add C++ regression checks for `coopCharacterSheet` form serialization and `set_level` error bounds.
- Re-run Star Forge Lv-50 Malak raid PNG captures (`Boss HUD`, `Messages -> Combat`, `Action Bar *` badge) and inspect all frames via `read_file`.
