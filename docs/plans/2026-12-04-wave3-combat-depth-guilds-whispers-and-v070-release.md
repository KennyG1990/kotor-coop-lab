# Wave 3 Plan (`v0.7.0` Final Polish & Packaged Release)

Task: Wave 3 — Group Combat Depth (Boss Target HUD + Death Recap), Persistent Guilds & Private Whispers, 16x AF HD Compatibility Docs, Live 2P Verification, and Packaged `v0.7.0` Windows Installer
Lane: FULL | Status: VERIFIED

## BASELINE
- `kotor-coop-player2` (`self-directed-levelup`): `7f15715` (`tests.exe --gmock_verbose=error`: `4082 passed, 13 skipped, 0 failed`; staged `sha256: a6745cc72372cee797e5865d314abd64a95bb07947c1fba95ba20e7fb1a6a1aa`).
- `kotor-coop` (`self-directed-build`): `d35787e` (`39/39` live zones PASS, `71` pytest pass, `ORPHAN_ENGINE_COUNT=0`; pre-existing dirty `validation/2026-12-03-dedicated-host-stealth-cross-epoch-mux-and-packaging.json` preserved untouched).

## PLAN
1. Create `kotor_player2/mmo_social.py`:
   - `GuildManager` with atomic locked `<server_dir>/guilds.json` persistence, `!guild create <TAG> <Name>`, `!guild invite`, `!guild accept`, `!guild leave`, `!guild kick`, `!guild roster`, and private `!g <msg>` delivery via `coopsandbox say_to`.
   - `WhisperManager` supporting `/w <player> <msg>`, `!w <player> <msg>`, `!tell`, and `!r <msg>` private delivery via `coopsandbox say_to` (never leaking onto public `_say`).
2. Wire Boss Target HUD (`<BossName> -> <TargetName>` in `_publish_mmo_hud`), PvE `[DEATH RECAP]` tracking + `!recap` command, Comlink Guild summary in `mmo_comlink.py`, and `--anisofilter 4` (16x AF) when `enhanced=True` in `tools/sandbox_client.py` + `docs/wiki/HD-Mod-Packs-and-Override.md`.
3. Add `tests/test_mmo_social_and_combat_depth.py` + run full 11-file pytest regression (`NO_PROXY=127.0.0.1,localhost`).
4. Run live 2P hidden-engine verification (`tools/mmo_v070_wave3_social_combat_live_check.py`) testing Guilds, Whispers/Reply, Boss Target HUD, and Death Recap on `tar_m03aa` (`visible=False`, ephemeral UDP port, `REONE_COOP_LOOPBACK=1`).
5. Package `dist/KotOR-Unscripted-Setup-v0.7.0.exe` via `tools/package.py` + isolated unpack verify (`Start-Process -Wait -PassThru` + `UNPACK_EXIT=0` + `ORPHAN_ENGINE_COUNT=0`), update docs/roadmap/AAR, commit, and attempt remote push.

## IMPLEMENT
- `kotor-coop/kotor_player2/mmo_social.py`: Added persistent locked `<server_dir>/guilds.json` `GuildManager` (`!guild create/invite/accept/leave/kick/roster` + private `!g` via `say_to`) and private `WhisperManager` (`/w`, `!w`, `!tell`, `!r` via `say_to`).
- `kotor-coop/kotor_player2/sandbox_server.py`: Wired `self.guild_mgr`, `self.whisper_mgr`, `_say_private`, Boss Target HUD (`<BossName> -> <TargetName>` reading C++ `dumpstate` `attackTarget` + `target` fallback), `_record_guest_damage` + `[DEATH RECAP]` + `!recap`, and `/w` / `/r` HoloChat normalization.
- `kotor-coop/kotor_player2/mmo_comlink.py`, `tools/sandbox_client.py`, `docs/wiki/HD-Mod-Packs-and-Override.md`, `docs/wiki/Getting-Started-and-Controls.md`: Surfaced Guild info in Comlink Social menu, enabled `--anisofilter 4` (`16x` AF) on enhanced clients, documented HD `override/` + `enhanced_textures/` installation, and documented all Wave 3 chat commands.

## VALIDATE
- `tools/mmo_v070_wave3_social_combat_live_check.py`: exit `0` -> `4/4 PASS` (`persistent_guilds_and_private_gchat`, `private_whispers_and_reply`, `boss_taunt_target_and_aggro_tracking [boss_id=554, boss_target=558, gid1=558]`, `death_recap_on_pve_defeat_and_replay`).
- `pytest` (`NO_PROXY=127.0.0.1,localhost`, 11 files including `tests/test_mmo_social_and_combat_depth.py`): exit `0` -> `74 passed in 43.60s`.
- `python tools/package.py --version v0.7.0 --release-tag v0.7.0`: exit `0` -> `dist/KotOR-Unscripted-Setup-v0.7.0.exe` (`53.0 MB`, `sha256: 554ae659e087b14c8bed2137329d2e1f61daf4c63eda995d34025a08409ce69f`).
- Unpack verification (`Start-Process ... --unpack-to <temp> --no-launch --no-drive-scan -Wait -PassThru`): `UNPACK_EXIT=0`, `MISSING=0`, `ORPHAN_ENGINE_COUNT=0`, `build-version.json` `release_tag='v0.7.0'`, `lab_commit='152d07b0e93c761c4602faeda2329871b20c139f'`.
- Telemetry: `validation/2026-12-04-v070-wave3-social-combat-and-package.json`.

## REVIEW & CLOSE
- Waves 1 (`v0.7.0` Economy/Comlink), 2 (`39/39` live zone sweep + fixes), and 3 (Guilds/Whispers/Boss Target/Death Recap/16x AF/Packaged EXE) are all `VERIFIED` and committed cleanly with zero orphan engine processes.

## AAR
- **Triggers:** C++ `statedump.cpp:445` uses `attackTarget` (not `target`) on nearby creatures, `coopsandbox damage` accepts numeric `obj_id` (not player name), and `_say_to_player` broadcasts publicly outside `ebo_m12aa`.
- **Sustain:** Running real hidden 2-player live checks after unit tests immediately caught the `attackTarget` vs `target` field mismatch and `_say_to_player` public fallback.
- **Improve approach:** Added `_say_private` helper for strictly private whispers, replies, and death recaps on any planet shard.
- **Highest-risk evidenced weakness:** Resolved — `build_client_args` launching K1 with `--hud k2` requires `--k2game <k2_dir>` in combined mode (`test` & live harness aligned).

