# Wave 2 Plan (`v0.7.0` Prep): Adversarial All-39-Zones Sweep & Fixes

Task: Wave 2 — Static Blueprint/Route Audit + Live `--dedicated` Engine Sweep Across ALL 39 Zones (`30` K1 + `9` K2) & Bug Fixes
Lane: FULL | Status: VERIFIED

## BASELINE
- `kotor-coop-player2` (`self-directed-levelup`): `7f15715` (`tests.exe --gmock_verbose=error`: `4082 passed, 13 skipped, 0 failed`; staged binary `sha256: a6745cc72372cee797e5865d314abd64a95bb07947c1fba95ba20e7fb1a6a1aa`).
- `kotor-coop` (`self-directed-build`): `9118442` (`68` Wave 1 pytest pass; `6/6` live 2P economy & cross-epoch pass; pre-existing dirty `validation/2026-12-03-dedicated-host-stealth-cross-epoch-mux-and-packaging.json` preserved untouched).
- Known `[REPRODUCED]` bug #1 from baseline scan: `BOSS_BY_ZONE['501ond']` references `'n_sithsoldier01'`, which is absent from `games/k2/chitin.key` (`284` UTC resources).
- Running `engine.exe`: `0`.

## RECONCILE & PLAN
- Run Phase A static audit across all `CAMP_BLUEPRINTS_BY_ZONE`, `DEFAULT_CAMPS`, `BOSS_BY_ZONE`, `DEFAULT_BOSS`, loot tables, starter kits, `flashpoint.py`, `factions.py`, `dynamic_quests.py`, and route graph (`validate_travel_route`) against `test-install/chitin.key` (K1) and `games/k2/chitin.key` (K2).
- Run Phase B live `--dedicated --coop-no-pause --coop-no-story` hidden-engine sweep (`tools/mmo_all_39_zones_sweep.py`) across all 39 zones (`visible=False`, ephemeral UDP & TCP ports `!= 27015`, `REONE_COOP_LOOPBACK=1`), verifying `module_ok`, `no_story_lock`, `walkmesh_ok` (`safe_point`), `bootstrap_clean`, `terminals_ok`, `combat_spawns_ok` (frontier/contested/wilds), `safe_zone_ok` (zero unmanaged hostiles `<= 25m` of `hub_plaza`), and `raid_ok`.
- Fix every real bug found, add `tests/test_all_39_zones_integrity.py`, re-verify `39/39` live pass + full pytest pass + live `501ond` client screenshot (`qa-v070-wave2-501ond.png`) inspected via `read_file`.

## IMPLEMENT
- `kotor-coop/kotor_player2/sandbox_server.py`:
  - Fixed `BOSS_BY_ZONE['501ond']`, `_spawn_relic_rift` second guard, and boss Force Ward second guard from missing `'n_sithsoldier01'` to verified `'g_sithtroop01'`.
  - Fixed `_spawn_hub_terminals` (`elif self.zone.is_hub and self.zone.is_safe_zone:`) so K2 Dxun Mandalorian Camp HQ (`402dxn`) spawns full hub terminals (`ops_board`, `kolto_tank`, `local_transit`) even when frame-0 native actors set transient `_zone_has_default_hostiles`.
- `kotor-coop/kotor_player2/flashpoint.py`:
  - Fixed K2 Trayus Core Raid reward typo `'g_w_drkjdisbr01'` -> verified `'g_w_drkjdisbr001'`, and replaced nonexistent `'n_sithsoldier01'` in candidate lists with `'g_sithtroop01'`.
- `kotor-coop/kotor_player2/dynamic_quests.py`:
  - Fixed 12 broken `PLANET_FLAVOR` broker/suspect `.utc` resrefs across Korriban, Dantooine, Taris, Tatooine, Manaan, and Kashyyyk (`n_sithsoldier01` -> `n_sithsoldier`, `n_repcomm01` -> `n_repoff`, `n_commonm01`/`02` -> `n_commm`, `n_commonf01` -> `n_commf`, `n_selkath01` -> `n_selkath`).
- `kotor-coop/tools/mmo_all_39_zones_sweep.py` & `kotor-coop/tests/test_all_39_zones_integrity.py`:
  - Built 39-zone static `chitin.key`/route auditor + live `--dedicated` shard sweeper (`30` K1 + `9` K2) and regression unit tests (`3` tests including `402dxn` hub terminal guard).

## VALIDATE
- `python kotor-coop/tools/mmo_all_39_zones_sweep.py`: exit `0` -> `[PHASE A STATIC] passed=True | zones=39 | issues=0`, `[SUMMARY] static_issues=0 | live=39/39 PASS | passed=True`.
- `pytest` (`NO_PROXY=127.0.0.1,localhost`, 10 files): exit `0` -> `71 passed in 42.72s`, `ORPHAN_ENGINE_COUNT=0`.
- Live `501ond` client visual verification (`qa-v070-wave2-501ond.png`, `1920x1080`, `4164810` bytes): visually inspected via `read_file` confirming crisp K2 Iziz Western Square rendering, `Iziz Royal Sith Inquisitor [P1/4] 7016 / 7016` nameplate (`add_tpl='g_sithtroop01'`), blue speeder transit kiosk, and clean HoloChat travel log.
- Telemetry: `validation/2026-12-04-wave2-all-39-zones-sweep.json`.

## REVIEW & CLOSE
- Every K1 (`30`) and K2 (`9`) zone verified live with zero story locks, finite `safe_point` geometry, intact routes, live combat bosses/camps, and verified `.utc`/`.uti` blueprints (`Status: VERIFIED`).

## AAR
- **Triggers:** Discovery of `n_sithsoldier01`, `g_w_drkjdisbr01`, 12 `PLANET_FLAVOR` UTC typos, `ebon_ramp` naming, and `402dxn` missing hub terminals due to frame-0 hostiles gating `self.zone.is_hub`.
- **Sustain:** Checking both `chitin.key` AND module `.mod`/`.rim` archives proved which resrefs were genuinely missing (`n_sithsoldier01`, `g_w_drkjdisbr01`) vs legitimately module-local (`g_darkpc`, `g_sithcomm002`).
- **Improve approach:** Gating hub terminal spawning on static zone design (`is_hub and is_safe_zone`) rather than mutable frame-0 actor flags keeps faction HQs deterministic even when retail modules toggle NPC hostility during `OnEnter`.
- **Highest-risk evidenced weakness:** Resolved — Trayus Core Raid (`raid_trayus`) would silently skip dropping Darth Traya's lightsaber because `'g_w_drkjdisbr01'` lacked a zero (`'g_w_drkjdisbr001'`), now permanently guarded by `test_all_39_zones_integrity.py`.

