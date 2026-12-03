# Dual Revan Summoning Events (Darth Revan + Revan the Prodigal Knight -> Revan Reborn)

```text
Task: Dual Revan Event-Driven Summoning (Star Forge Hard Mode Crucible Altar + Korriban Secret Tomb Shattered Mirror 4-Beacon & Twin Polarity Ritual)
Lane: FULL | Status: VERIFIED

BASELINE:
- kotor-coop-player2 rev: 810e43757e11b57d9d5a58068203d51a3475b2fe (self-directed-levelup)
- kotor-coop rev: 07d5ace6671ad7c0e02234b19918a87ef1d2e414 (self-directed-build, tag v0.6.0-rc3)
- Staged engine sha256: 2d8ac657ace472334513846624f199b498815e7999c3281f1bf32767e02897b8

PLAN:
- In-Scope:
  1. Galaxy-wide `[WORLD EVENT]` broadcast (`SandboxClusterCoordinator.broadcast_world_event` -> `SandboxServerDaemon.broadcast_world_event`) and persistent `revan_echoes` player tracking (`grant_revan_echo`, Relic Rift `'rift'` echo, `!echoes` chat command).
  2. Event 1 (`StarForgeRaidEncounterManager`): remove automatic 66% Phantom Revan spawn; require Hard Mode (Stasis Tank intact or Dark Drain used) to unlock `fp_sf_revan_altar`, requiring a Cyan Awakening Soak ritual to summon Secret Darth Revan (`n_darthrevan` / `revan_fake`).
  3. Event 2 (`RevanApexRaidEncounterManager` in `711kor`): start empty (ZERO Revans spawned) with 4 Galaxy Echo Beacons (`star_forge`, `ravager`, `malachor`, `rift`) + Shattered Mirror Shrine (`fp_rev_mirror`); ignite beacons via held echoes or Trial Guardians; trigger simultaneous 2P Left Cyan Light + Right Red Dark Polarity Ritual to summon BOTH **Darth Revan** (`revan_fake`) & **Revan the Prodigal Knight** (`n_jedicounm001`) with a Fractured Balance 20% HP tether -> Phase 2 Convergence **Revan Reborn**.
  4. Unit tests (`tests/test_revan_summon_events.py`), regression pytest, live 2-client `1920x1080` summoning harness (`tools/mmo_revan_dual_summon_harness.py`) + PNG inspection, commit + tag `v0.6.0-rc4`, and `tools/package.py` unpack verification.
- Out-of-Scope: C++ engine edits; breaking pure `k1` isolation; modifying `Play-KotOR-Coop.cmd`.
- Negative Checks: Normal Star Forge clear never unlocks Crucible Altar; failed Awakening Soak refuses summon; Mirror refuses summon before 4 beacons lit; Mirror Twin Ritual fails when only 1 polarity pad is occupied; `711kor` opens with zero Revans pre-spawned; twin HP imbalance > 20% triggers Force Equalization.
- Rollback Method: Git checkout on explicit files / previous tag `v0.6.0-rc3`.

IMPLEMENT:
- `kotor_player2/sandbox_cluster.py`: added `broadcast_world_event` and wired `broadcast_callback` into all shard daemons.
- `kotor_player2/sandbox_server.py`: added `broadcast_world_event`, `grant_revan_echo` (persisting to `players.json`), Relic Rift `'rift'` echo award, `!echoes` chat command, and exempted instanced `flashpoint`/`raid` shards from the open-world `< 16.0m hub_plaza` hostile spawn eviction guard.
- `kotor_player2/flashpoint.py`: added `revan_echo` grants on Ravager (`'ravager'`), Trayus Core (`'malachor'`), and Star Forge (`'star_forge'`); converted Star Forge Darth Revan into the Hard-Mode Rakatan Crucible Altar + Awakening Soak event; converted `RevanApexRaidEncounterManager` (`711kor`) into an empty chamber requiring 4 Galaxy Echo Beacons + simultaneous 2-player Left Cyan Light / Right Red Dark Twin Polarity Ritual to summon **Darth Revan** & **Revan the Prodigal Knight** (Phase 1 Split Soul + 20% HP balance tether -> Phase 2 Convergence **Revan Reborn**).

VALIDATE:
- Pytest (`test_revan_summon_events.py`, `test_zero_pause_story_off_and_raids.py`, `test_hub_polish_and_auto_equip.py`, `test_combined_k1_k2_galaxy.py`, `test_diagnostics_and_crash_reporter.py`): `20 passed` in `4.95s`, exit 0.
- Live 2-player `1920x1080` harness (`tools/mmo_revan_dual_summon_harness.py`): `4/4 passed` (`tomb_starts_empty_without_pre_spawned_revans`, `echoes_command_and_4_beacons_ignited`, `twin_polarity_ritual_summoned_both_revans_and_world_event` with `d_alive=true`, `l_alive=true`, `world_event_seen=true`, `shot_twin_summon_valid`), `0` orphan `engine.exe`, visually verified via `read_file` on `mmo-revan-event-twin-summon.png`.

REVIEW:
- All requirements done (evidenced). Pure `k1` isolation preserved; Star Forge Hard Mode secret summon & `711kor` empty-tomb 4-Beacon + 2P Polarity Ritual verified both in unit tests and live 2-player runtime.

CLOSE:
- Artifacts: `validation/2026-12-03-dual-revan-summoning-events.json`
- Release tag: `v0.6.0-rc4` (local commit + installer verified; host-shell push/release commands provided).

AAR:
- Triggers: 2 live bugs exposed and fixed during live 2P harness: (1) open-world `< 16.0m hub_plaza` hostile spawn eviction removed newly summoned twins in `711kor` and would silently cull close-quarters raid spawns; (2) `grant_revan_echo` did not flush to `players.json` immediately before `!echoes` read `refresh_from_disk=True`; plus HUD title/detail overlap + Y-axis pad framing fixed cleanly from screenshot inspection.
- Sustain: Testing with a real 2-player daemon cluster rather than mocks alone caught both live cluster bugs immediately.
- Improve approach: Exempt instanced `flashpoint`/`raid` zones when adding open-world town safety buffers, and flush cross-shard progression tokens (`players.json`) on write.
- Highest-risk evidenced weakness: Mirror Beacon Trial Guardians require defeating spawned Lv-50 guards if players arrive with 0 Echoes; if a single player arrives solo with 0 allies, they cannot occupy both West & East Polarity Pads simultaneously by design (anti-solo event gate).
```
