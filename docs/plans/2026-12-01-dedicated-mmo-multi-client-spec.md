# Dedicated Real-Time Pseudo-MMO Server & Multi-Client Gameplay Spec

> **Target Branch:** [`KennyG1990/kotor-coop-lab`](https://github.com/KennyG1990/kotor-coop-lab/tree/self-directed-build) (`self-directed-build`)  
> **Companion Telemetry Record:** [`../../validation/2026-12-01-mmo-multi-client-playtest.json`](../../validation/2026-12-01-mmo-multi-client-playtest.json)

---

## 1. Architecture Summary

This milestone turns `kotor_player2.sandbox_server` + `play/fork/host/engine.exe --dedicated --coop-no-pause` into a runnable real-time dedicated server loop tested end-to-end against three simultaneous remote headless client processes (`AriaVanguard` Soldier, `VexPathfinder` Scout, `JaxCorsair` Scoundrel):

1. **Real-Time Zero-Pause Dedicated Hosting (`engine.exe --dedicated --coop-no-pause`):**
   - `SandboxServerDaemon` drives authoritative world initialization, respawning camps (`CAMP_BLUEPRINTS_BY_ZONE`), 5-phase Raid World Bosses (`BOSS_BY_ZONE`), clickable NPC Envoys (`HUB_NPCS` + `talkRequests`), roaming AI travellers (`roaming_bots`), static-unique container stripping + timed randomized chest refills (`CHEST_LOOT_TABLE`), and per-player persistence (`players.json`).
   - Safe inner-district spawns (`hub_plaza`, `frontier_camp`, `outpost_ridge` within `3.5..9.5m`) isolate fresh Level-1 arrivals from outer combat camps (`28..56m`, `>=22m` from districts) and World Bosses (`50..95m`, `>=45m` from districts).
   - **Trigger & Sanctuary Guards:** `_segment_clear_of_triggers` keeps outdoor camp routes at least `13.5m` away from module cutscene/transition triggers (e.g., `dan14_bay` on `danm14aa`) so crossing plains toward camps never hijacks `--dedicated` into `Screen::Conversation`, while `_update_combat_and_spawns` neutralizes unmanaged vanilla trigger-spawns within `24.0m` of `hub_plaza`.
2. **Player Loop (`!class`, `!spawn`, `coopequip`, `!loot`, `coopattack`, `!bounty`, D20 Level-Up, `!jedi`/`!sith`, `!travel`):**
   - **Class & Starting District:** `!class <soldier|scout|scoundrel>` provisions proficiency-legal starter kits (`STARTER_KITS`) via `giveloot` + `coopgive`, and `!spawn <hub_plaza|frontier_camp|outpost_ridge>` places guests cleanly within the district while resetting vitals.
   - **Host-Validated Equipment:** Clients equip via `coopequip <tpl> <slot>`, enforced against D20 armor/weapon proficiencies and slot rules by the C++ host (`evaluateEquipmentCandidate`).
   - **Real-Time Combat, Drops & Bounties:** Clients issue `coopattack <target_id>` without combat pause. Killing camp mobs awards `xp_multiplier`-scaled XP, credits via `coopcredits`, quest kill credit, and `MOB_LOOT_TABLE` non-unique gear (`is_unique_item(tpl) == False`).
   - **D20 Level-Up & Lv 8 Force Trials:** Clients read `coopdump` `sheet.levelUp` + `cooplevelupoptions` and commit builds via `cooplevelupchoose`. Once Level `>= 8` (`jedi_unlock_level`), `!jedi` / `!sith` spawns a solo Trial Champion; defeating it calls `addfeat`, `coopawaken`, and delivers a lightsaber + robes.
   - **Shuttle Travel:** `!travel <zone>` warps the server and connected clients (`warp <zid>`) and rebuilds zone districts, NPCs, camps, and boss state in the target module.

---

## 2. Honest Architectural Constraints (Known Limits)

1. **Single Loaded Module per Dedicated Process:** One `engine.exe --dedicated` process hosts one active module at a time, so `!travel <zone>` warps all connected clients together to the new planet/zone rather than splitting players across independent instances simultaneously. Per-player independent planet residency requires multi-process zone sharding with character-sheet handoff between ports.
2. **Launcher / Config Surfaces Remain Iterative:** End-to-end multi-client verification ran via `tools/mmo_playtest_harness.py` against `SandboxServerDaemon` and the staged fork binary. Persistent multi-server directory browsing and cross-zone character save migration remain future work.

---

## 3. Verified Validation Summary

- **Unit & Server Integration Tests (`pytest`):** `18 / 18` passed (`tests/test_sandbox_server.py`, `tests/test_sandbox.py`, `tests/test_launcher_preflight.py`, `tests/test_launcher_server.py`, `18.40 s`).
- **Live 4-Process Playtest (`tools/mmo_playtest_harness.py`):** **`10 / 10` checks passed**, zero orphaned `engine.exe` processes (`ENGINE_PROCS = 0`), and verified `1920x1080` live Dantooine 3-client screenshot (`mmo-dedicated-3client-live.png`) plus clean `!travel korr_m33aa` transition (`Dread Lord Bandon`).
