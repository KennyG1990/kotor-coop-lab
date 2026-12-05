---
id: V080-2A
title: Persistent Guilds/Clans (!guild / !g) & Private Whispers (/w / !r)
repo: kotor-coop-lab
milestone: v0.8.0
status: Done
labels: enhancement, social, persistence, spec-sheet, repo:kotor-coop-lab
source_ref: MMO social persistence Wave 3
commits: kotor-coop@152d07b
validation: validation/2026-12-04-v070-wave3-social-combat-and-package.json
---

# [V080-2A] Persistent Guilds/Clans (!guild / !g) & Private Whispers (/w / !r)

## Problem

Players lacked persistent clan identity across restarts and had no private 1-to-1 whisper channel.

## Scope & Target Functions

- `kotor-coop/kotor_player2/mmo_social.py`: guild create/invite/promote/kick/chat (`!guild`, `!g`) persisted to `<server_dir>/guilds.json`
- Private `/w`, `!w`, `!r` routed via engine `say_to`

## Design & Contracts

- Persist guild rosters and officer ranks atomically in `<server_dir>/guilds.json`.
- Track last whisper sender per player so `!r` replies directly without re-typing names.

## Acceptance Criteria

- Guild membership survives server restarts and `/w` / `!r` delivers messages exclusively to sender and target.

## Negative & Edge-Case Checks

- Whispering offline players or `!r` before any received whisper returns clear error messages without broadcast leakage.

## Validation

- Verified in `kotor-coop@152d07b` and `validation/2026-12-04-v070-wave3-social-combat-and-package.json`.
