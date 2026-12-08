---
id: MP-2
title: Purge Remaining Single-Player Traps & Contention Risks in Shared MMO World
repo: Both
milestone: v0.9.0-alpha-hardening
status: Done
labels: bug, multiplayer, ux, security, spec-sheet, repo:Both
source_ref: kotor-coop-player2/src/libs/game/gui/{hud.cpp,ingame/map.cpp,ingame.cpp} & kotor-coop/kotor_player2/sandbox_server.py
commits: kotor-unscripted@main
validation: validation/2026-12-07-mmo-bug5-mp2-net3-e2e.json (8/8 PASS, mp2-mmo-map-clean.png inspected, 2-client DQ contention & no death screen verified); C++ GTests 409 passed (57 suites); pytest 2147 passed (0 failed, 0 warnings)
---

# [MP-2] Purge Remaining Single-Player Traps & Contention Risks in Shared MMO World

## Problem

`[REPRODUCED]` Beyond game pausing (`MP-1`), scrutinizing the client UI and server state against a live multi-player MMO world reveals 4 single-player holdovers still exposed to players:
1. `OptionsMenu` / `InGameMenu` / `MapMenu` (`ingame.cpp:171`, `map.cpp:76`) and HUD `TB_SOLO` (`hud.cpp:315,1041`, `V` key) still expose single-player `PartySelection` and `Solo Mode` toggle mechanics even in MMO Free Mode where a guest controls one character rather than a solo-switchable K1 AI party.
2. Dynamic quest world spawns (`sandbox_server.py:883,4449-4600` `self.dq_spawns[qid]`) key spawned quest props/NPCs strictly by `qid` without checking which player or party owns the quest—allowing an unrelated bystander in a shared hub/frontier zone to kill, click, or consume another player's `dq_fug_*` / `dq_node_*` / `dq_salvage_*` spawns.
3. `Module::update` defeat handling (`module.cpp:429` -> `_game.onPartyDefeated()`) falls back to `Game::showDeathScreen()` ("Load Game / Main Menu") outside custom defeat handlers—a single-player dead end if triggered on a multiplayer host/client instead of deterministic MMO corpse/medical-bay respawn.
4. `MapMenu` `BTN_RETURN` (`map.cpp:45,107` "Return to Ebon Hawk") remains a disabled single-player stub (`kReturnTripImplemented = false`) instead of routing to MMO Rapid Transit / Ebon Hawk travel when allowed.

## Scope & Target Functions

- `kotor-coop-player2/src/libs/game/gui/hud.cpp` & `gamekeys.cpp`: hide/disable `TB_SOLO` and `PartySelection` tab when running in `--coop-mode free` / MMO client mode
- `kotor-coop-player2/src/libs/game/gui/ingame.cpp` & `ingame/map.cpp`: hide `BTN_PRTYSLCT` / disabled vanilla `Party` UI in MMO Free Mode; wire or hide `BTN_RETURN` cleanly
- `kotor-coop-player2/src/libs/game/coopsession.cpp` & `object/module.cpp`: ensure MMO sessions never fall into single-player `Load Game` death screen popups
- `kotor-coop/kotor_player2/sandbox_server.py`: scope `dq_spawns` interactions/kills by quest-owner/party (`owner_name` / party IDs) and isolate concurrent player loot/quest interactions in shared zones

## Design & Contracts

- Gate HUD `TB_SOLO` and `InGameMenu` `Party` selection on single-player or Story Co-op (`!freeMode()`), hiding dead single-player controls on MMO clients.
- Bind `(qid, owner_name, party_ids)` ownership metadata to every dynamic quest spawn in `dq_spawns`: reject unrelated bystanders trying to slice/loot someone else's private quest node while still crediting shared party members!
- Replace any MMO defeat path to `showDeathScreen()` with automated Kolto Medical Bay respawn notifications so no player is ever prompted to load a single-player save.

## Acceptance Criteria

- Two players in the same zone running different dynamic quests cannot hijack or lock each other's quest props/bounties.
- MMO Free Mode UI hides `TB_SOLO` / `Party Selection` dead controls and never drops any client onto a single-player Load/Save death prompt.

## Negative & Edge-Case Checks

- Player B clicking Player A's non-party `dq_node_*` or `dq_salvage_*` receives a clear `"Contract belongs to another spacer"` notice without advancing or breaking Player A's quest.
- Party members grouped with Player A CAN assist and share quest credit cleanly.
- Story Mode (host-led classic co-op) keeps vanilla `TB_SOLO` and `PartySelection` working unchanged.

## Validation

- C++ tests in `test/game/k1hud.cpp` and `test/game/coopnet.cpp` covering MMO Free Mode vs Story Mode visibility.
- Live 2-client concurrent contention harness in `kotor-coop` proving zero quest hijacking or death-screen traps.
