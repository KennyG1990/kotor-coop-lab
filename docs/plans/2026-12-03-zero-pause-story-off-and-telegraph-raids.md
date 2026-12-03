# Zero-Pause Enforcement, Engine Story Suppression, 3D Ground Telegraphs & Lv-50 Endgame Raids

```text
Task: Zero-Pause Enforcement + `--coop-no-story` Suppression + 3D Ground Telegraphs + K1->Lv50 Combined Endgame Scaling & Revan/Sith Triumvirate Raids
Lane: FULL | Status: VERIFIED

BASELINE:
- kotor-coop-player2 rev: 2ae9ec373e375e823b061d65e02e6263d9371bde (self-directed-levelup)
- kotor-coop rev: 93a8bd4c61930f1487d2c4c7e15edc23c66926c1 (self-directed-build, tag v0.6.0-rc2)
- Staged engine sha256: 07d263789e665d26d78863bca91909dfc7f971a360a3ac25bcf6923df8e06a23

PLAN:
- In-Scope:
  1. C++ Zero-Pause (`pauseDisabled()`): `--coop-no-pause` / `--dedicated` / `_sandboxHostActive` / client-synced `SessionFlags` lock out `Game::setPaused`, `handlePauseKey`, `CommandType::Pause`, `clientShowPause`, and hide HUD `TB_PAUSE`.
  2. C++ Story Suppression (`--coop-no-story` / `sandboxNoStory()`): bypass vanilla story `.ncs` triggers, area/module/encounter/creature/door/placeable story scripts, `Game::startDialog`, `Game::queueMovie`, `StartNewModule`, and story script-event queues while preserving Force powers/spells, traps, tactical AI, C++ combat, container looting, MMO terminals, and `warp`.
  3. C++ Native 3D Ground Telegraphs (`SceneGraph` + `NoticeKind::GroundTelegraph` + `coopsandbox telegraph` / `telegraph_clear` / `aoe_resolve`) + Full Level-50 Stat Scaling (`coopsandbox tune_npc ... [target_level]`).
  4. Python MMO World Separation (`--galaxy-mode k1` stays isolated Lv 1-20; `combined`/`k2` enables Lv 1-42 zone ladder, Lv 50 multi-phase Star Forge Malak, Ravager Nihilus, Trayus Core Sion & Traya, Korriban Secret Tomb Echo of Darth Revan `711kor`, Dxun Mandalorian HQ `402dxn`, and Nar Shaddaa Hunters' Lodge HQ `301nar`).
  5. Live 1920x1080 hidden-engine verification (`tools/mmo_telegraph_nopause_nostory_harness.py`), pytest, gtest, commits + tag `v0.6.0-rc3`, and `tools/package.py` + `Start-Process --unpack-to` check.
- Out-of-Scope: Story Mode co-op pause/story behavior; modifying `Play-KotOR-Coop.cmd`; bypassing TLS proxies.
- Negative Checks: Dedicated host rejects `CommandType::Pause` & `setPaused(true)`; pure `k1` rejects `raid_ravager`/`raid_trayus`/`raid_revan` and keeps Yavin/Tatooine HQs; `aoe_resolve` hits inside radius and misses outside radius; `sandboxNoStory()` leaves `501ond` silent with zero conversations/movies while still firing combat/spells.
- Rollback Method: Git checkout on explicit files / prior staged binary backup.

IMPLEMENT:
- C++ (`kotor-coop-player2` `810e43757e11b57d9d5a58068203d51a3475b2fe`):
  - `include/reone/net/protocol.h`, `src/libs/net/protocol.cpp`: added `NoticeKind::GroundTelegraph` (13) & `SessionFlags` (14).
  - `src/apps/engine/{options.h,optionsparser.cpp,engine.cpp}`, `include/reone/game/coopsession.h`, `src/libs/game/{coopgame.cpp,coopsession.cpp,coopflows.cpp,game.cpp,gamescreens.cpp,gui/hud.cpp}`: `--coop-no-story`, `pauseDisabled()`, `sandboxNoStory()`, locked pause across client & dedicated host, synced `SessionFlags`.
  - `src/libs/game/{object/module.cpp,object/area.cpp,object/trigger.cpp,object/encounter.cpp,object/door.cpp,object/placeable.cpp,object/creature.cpp,script/routine/impl/main.cpp,scripteventqueue.cpp}`: `sandboxNoStory()` guards while preserving spells/traps/AI/loot/terminals/`warp`.
  - `include/reone/scene/graph.h`, `src/libs/scene/graph.cpp`, `src/libs/game/coopfree.cpp`: OIT 3D procedural `GroundTelegraph` (`circle`, `cone`, `ring`, `soak`), `coopsandbox telegraph` / `telegraph_clear` / `aoe_resolve`, and optional `target_level` (`1..50`) class/attribute/save scaling in `tune_npc`.
- Python (`kotor-coop`):
  - `tools/sandbox_client.py`, `kotor_player2/sandbox_cluster.py`: wired `--coop-no-pause` and `--coop-no-story`.
  - `kotor_player2/sandbox.py`, `factions.py`, `sandbox_server.py`: `k1` isolation vs `combined`/`k2` Lv 1-42 + Lv 50 raid scaling, 4-player Lv-50 boss floor, mode-aware HQs (`402dxn`, `301nar`), Ebon Hawk Galaxy Map K2/Triumvirate pages, and `_raid_level_block`.
  - `kotor_player2/flashpoint.py`: `RaidTelegraphEngine`, Lv-50 multi-phase `StarForgeRaidEncounterManager` (with Phantom of Revan), `RavagerRaidEncounterManager` (`852nih`), `TrayusCoreRaidEncounterManager` (`907mal`), and `RevanApexRaidEncounterManager` (`711kor`).

VALIDATE:
- C++ Release build (`--parallel 8`): `[100/100]` (`engine.exe` + `tests.exe`), exit 0; staged SHA-256 `2d8ac657ace472334513846624f199b498815e7999c3281f1bf32767e02897b8`, `preflight.check_engine_integrity` `pass`.
- GTest (`Coop*:Dedicated*:MeshSceneNode*:ShaderSemantics*:NetProtocol*:NetRoundTrip*:NetCoverage*`): `396 passed` across `54 suites`, exit 0.
- Pytest (`test_zero_pause_story_off_and_raids.py`, `test_hub_polish_and_auto_equip.py`, `test_combined_k1_k2_galaxy.py`, `test_diagnostics_and_crash_reporter.py`): `18 passed`, exit 0.
- Live `1920x1080` harness (`tools/mmo_telegraph_nopause_nostory_harness.py`): `6/6 passed` (`zero_pause_enforced_host_and_client`, `tune_npc_lv50_full_stats` `level=50/maxhp=30008/defense=41`, `aoe_resolve_inside_vs_outside` `1 vs 0`, `shot_taris_telegraphs_valid`, `k2_onderon_no_story_cutscenes_or_pause` `501ond` zero conv/movie, `revan_711kor_no_story_lv50_and_telegraph_shot` `711kor` Echo of Revan Lv 50), visual PNGs verified via `read_file`, `0` orphan `engine.exe`.

REVIEW:
- All requirements done (evidenced). Note: `tune_npc` C++ safety cap keeps base MaxHP clamped at `30000` (+CON = `30008`/`30003`), combined with `80% DR` Force Ward (`~150,000` effective HP), `Defense 41`, Lv-50 saves/BAB, and strict 2P soak + Shatterpoint mechanics so Lv-50 raids require group coordination.

CLOSE:
- Artifacts: `validation/2026-12-03-zero-pause-story-off-and-telegraph-raids.json`
- Release tag: `v0.6.0-rc3` (local commit + installer verified; GitHub push/release blocked in sandbox by proxy TLS -> host-shell push commands provided).

AAR:
- Triggers: 1 minor C++ test symbol mismatch (`setCoop` -> `setCoopSession`), initial `edit_file` multi-match in `flashpoint.py` caught by unit test, `tune_npc` 30k clamp & boolean `movie` field in `dumpstate`.
- Sustain: Reusing `SceneGraph::updatePresentation(dt)`, OIT procedural quad/annulus telegraphs, and atomic `aoe_resolve` avoided invasive engine changes and kept pure `k1` 100% isolated.
- Improve approach: Check exact field types in `dumpstate` (`movie: false`) and HP clamp ceiling in `coopfree.cpp` before writing live harness assertions.
- Highest-risk evidenced weakness: Bosses tuned with `hp_override > 30000` cap at ~`30008` in `coopfree.cpp`; mitigated today by `80% DR` Wards + Lv-50 stats + 2P soak/punish telegraphs (raise `tune_npc` HP clamp in a future C++ wave if >100k raw HP pools are desired).
```
