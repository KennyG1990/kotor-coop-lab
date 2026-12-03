# Spec & Task Record: Clean Vanilla Classes, Non-Force Lv-8 Specialization, Mandalorian HQ & Malak Raids

```text
Task: Clean vanilla class naming, pure non-Force Lv-8 classes, Mandalorian Clans HQ, !tech removal, and Leviathan & Star Forge raids
Lane: FULL | Status: SPECIFIED -> VERIFIED

BASELINE:
- kotor-coop-player2 (self-directed-levelup) HEAD 7e6f6ca (previous staged fork sha256: 841dced1)
- kotor-coop (self-directed-build) had sandbox overhaul + instanced Ebon Hawk verified cleanly (436 GTests, 49 PyTests, 29/29 + 10/10 harnesses)
- Preserved all user/prior changes; isolated hidden engine runs via visible=False, ephemeral ports != 27015, REONE_COOP_LOOPBACK=1

RECONCILE:
- C++ class table loader (`classes.cpp`, `class.cpp`, `d20/attributes.cpp`, `types.h`, `coopfree.cpp`, `coopprogress.cpp`, `coopgame.cpp`, `coopcast.cpp`, `gui/hudcoop.cpp`): K1 `classes.2da` only defines rows 0..8; `TechSpecialist (9)` & `BountyHunter (10)` exist in `ClassType` and vanilla K1 `cls_*` / `feat.2da` tables; `Commando (17)` added safely alongside `prestige.cpp` untouched so `K2PrestigeNewClass` GTests remain intact.
- Python catalogs (`sandbox.py`, `factions.py`, `sandbox_server.py`, `flashpoint.py`, `launcher_app.py`, `launcher_ui.html`) & test/tool harnesses (`tests/*`, `tools/*`).
- Retail verification against `chitin.key` & `Modules/`: verified UTIs (`g_a_class9001..3`, `g_a_class8001`, `g_a_mstrrobe07`, `g_w_rptnblstr03`, `g_w_dsrptpstl002`, `g_w_dsrptrfl002`, `g_w_iongren01`, `g_w_sonicgren01`, `g_w_thermldet01`, `g_w_adhsvgren001`, `g_w_cryobgren001`, `g_i_frarmbnds07`, `g_w_sbrcrstl19`) and modules (`liv_m99aa`, `lev_m40ac`, `sta_m45ad`). Missing UTI (`g_w_lghtsbr07`) excluded.
- Capability-map delta: strengthened with clean 6 starter classes, 3 built-in Lv-8 non-Force advanced classes, Mandalorian Clans (`liv_m99aa`) HQ faction, vanilla Grenade Ward shattering (retiring `!tech`/`!spec`), and 2 multi-stage raids (`raid_leviathan`, Lv-20 `raid_star_forge`).

PLAN:
- Separate Class (pure mechanics: Guardian, Consular, Sentinel, Soldier, Scoundrel, Scout) from Faction/Title (Jedi/Sith/Mandalorian/Republic + class via `compose_player_title`).
- Add built-in vanilla non-Force Lv-8 advanced classes (`Commando=17`, `BountyHunter=10`, `TechSpecialist=9`) promoted via Operations Board Row 2 `ModMenuScreen` & `coopsandbox promote_class`, mutually exclusive with Force awakening (`nonforce_locked` / `force_locked`).
- Rename `bounty_hunters` -> `hunters_lodge` ("Hunters' Lodge") and add `mandalorians` faction (`liv_m99aa` Mandalore Sector Crusader War-Station, removing native `yav47*` / `suvam` creatures).
- Retire `!tech` & `!spec`/`!commando`/`!hunter`/`!gunslinger` chat execution in favor of real quickbar Grenades/Disruptors (`WARD_BREAKING_ORDNANCE_SPELLS`) and Ops Board UI; update C++ Boss Ward banner in `hudcoop.cpp`.
- Add 3-page Ebon Hawk Galaxy Map reaching `raid_leviathan` (`lev_m40ac`: Detention -> Saul Karath + Droid IFF -> Darth Malak Ward) and Level-20 gated `raid_star_forge` (`sta_m45ad`: Lv-20 Droids -> Lv-20 Dark Masters -> 12k-28k HP Darth Malak + clickable Captive Jedi Stasis Tank drain/sever mechanic).

IMPLEMENT:
- C++ (`kotor-coop-player2`): `types.h`, `class.h`, `class.cpp`, `classes.cpp`, `coopcast.cpp`, `coopgame.cpp`, `coopprogress.cpp`, `coopfree.cpp`, `gui/hudcoop.cpp`, `test/game/coopnet.cpp`. Staged `engine.exe` (`sha256: 0212c0c4`).
- Python (`kotor-coop`): `sandbox.py`, `factions.py`, `sandbox_server.py`, `flashpoint.py`, `launcher_app.py`, `launcher_ui.html`, tests (`test_factions.py`, `test_sandbox.py`, `test_sandbox_server.py`, `test_custom_character_and_flashpoint.py`), and harnesses (`tools/mmo_systematic_overhaul_harness.py`, `tools/mmo_classes_mando_raids_harness.py`).

VALIDATE:
- C++ GTests (`tests.exe --gtest_filter=...`): 450/450 PASSED across 79 suites (exit 0), including `vanilla_force_names_and_builtin_nonforce_advanced_classes_promote_and_vault_cleanly`.
- Staging & preflight: `preflight.check_engine_integrity` -> `pass` (`sha256: 0212c0c4d88b769b...`).
- Python unit/integration (`pytest` on 6 suites with `NO_PROXY=127.0.0.1,localhost`): 51 passed in 36.89s (exit 0).
- Live hidden-engine `1920x1080` harnesses:
  - `tools/mmo_classes_mando_raids_harness.py`: ALL_PASSED=True (17/17) against rebuilt `0212c0c4` engine, including live `coopitem g_w_iongren01` Boss Ward shatter, Lv-20 promoted cross-shard `sta_m45ad` transfer, and Stasis Tank sever.
  - Visual screenshot audit (`read_file` on `mmo-mandalorian-war-station-hq.png`, `mmo-raid-leviathan-malak.png`, `mmo-raid-star-forge-malak-lv20.png`): verified unobstructed `liv_m99aa` bay, `"FORCE WARD (80% DR) - 2P COMBO OR GRENADE!"` Boss HUD, Captive Jedi Stasis Tank, and clean vault persistence.
  - `tools/mmo_systematic_overhaul_harness.py`: ALL_PASSED=True (29/29) & `tools/mmo_instanced_ebon_hawk_harness.py`: ALL_PASSED=True (10/10) (ran immediately prior to the final `hudcoop.cpp` string & `liv_m99aa` cleanup polish).
- Residual check: `ENGINE_PROCS=0`, `OVERRIDE_FILES=0`.

REVIEW:
- All requested scope items done and verified. No leftover test processes or Override mutations.

CLOSE:
- Suggested commit title (kotor-coop-player2): `feat(coop): clean vanilla class names, non-force advanced classes, and grenade HUD banner`
- Suggested commit title (kotor-coop): `feat(mmo): add Mandalorian Clans HQ, Ops Board class promotion, and Leviathan/Star Forge raids`

AAR:
- Triggers: Visual inspection caught a stale `!TECH!` string in `hudcoop.cpp:431`; `liv_m99aa` native NPC cleanup initially left `suvam` via `OnEnter` / waypoint check until moved into `step()` and filtered by `type=='creature'`; `FakeDedicatedHost` special-cased `g_darkjedi005` dead flags.
- Sustain: Verifying retail UTIs/RIMs in `chitin.key` upfront prevented broken spawn templates; `read_file` screenshot inspection caught real UI flaws invisible to backend tests.
- Improve approach: Grep both Python AND C++ HUD strings whenever retiring a player-facing chat mechanic.
- Highest-risk evidenced weakness: Non-Force classes still rely on vanilla item/grenade bursts + high BAB/saves/Defense rather than `Master Speed`'s +2 extra Force attacks per round; Star Forge endgame DPS balance assumes party grenade/feat coordination unless item cooldown/weapon tuning is expanded later.
```
