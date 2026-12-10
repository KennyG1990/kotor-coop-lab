---
id: SCALE-1
title: Raise Per-Zone Cap to 32 and Decouple Persistent Galaxy Cap (64-128)
repo: kotor-unscripted
milestone: v0.9.0-alpha-hardening
status: Done
labels: enhancement, networking, dedicated-server, performance, spec-sheet, repo:kotor-unscripted
source_ref: kotor-coop/engine/{include/reone/{game/dedicated.h,net/protocol.h},src/libs/{game/{dedicated.cpp,cooploot.cpp,coopsession.cpp},net/protocol.cpp},src/apps/engine/{optionsparser.cpp,engine.cpp}} & kotor_player2/{sandbox_server.py,sandbox_cluster.py,mmo_directory.py,launcher_app.py,launcher_ui.html} & tools/{sandbox_server.py,mmo_scale32_soak.py}
commits: See validation/2026-12-10-load1-load2-launcher-ui-signoff.json & Project #9
validation: VERIFIED (validation/2026-12-08-brand1-scale1-persistent-galaxy-32p.json + validation/2026-12-10-load1-load2-launcher-ui-signoff.json): GTests 4161 passed, 20p live soak 0 drops / 0 orphans, pytest 78+54 passed, Chromium Server tab 32/128 caps verified
---

# [SCALE-1] Raise Per-Zone Cap to 32 and Decouple Persistent Galaxy Cap (64-128)

## Problem

Dedicated hosting currently conflates **per-zone population** with **total Persistent Galaxy population**, hard-capping both at `16` across C++ engine constants (`kDedicatedMaxPlayers`, `kMaxPartyEntries`, `kMaxReadyPlayers`, `kMaxGuests`), Python config (`SandboxServerConfig.max_players`), the public server directory (`mmo_directory.py`), and Launcher UI (`1–16`), even though horizontal planet sharding + `#N` overflow (`sandbox_cluster.py`) and spatial AOI culling (`coopsession.cpp`) already scale total capacity across worlds.

## Scope & Target Functions

- C++ Engine (`16 -> 32` per planet shard, keeping `kProtocolVersion = 15` and join-code relay cap `7`):
  - `engine/include/reone/game/dedicated.h` (`kDedicatedMaxPlayers = 32`)
  - `engine/include/reone/net/protocol.h` (`kMaxPartyEntries = 32`, `kMaxReadyPlayers = 32`)
  - `engine/src/libs/game/cooploot.cpp` (`kMaxGuests = 32`), `dedicated.cpp`, `engine/src/apps/engine/optionsparser.cpp`
  - C++ tests in `engine/test/engine/dedicatedoptions.cpp`, `engine/test/game/dedicated.cpp`, and new 32-client loopback `CoopSession` + real UDP `GnsTransport` tests in `engine/test/game/coopnet.cpp`.
- Python Cluster, Directory & Launcher (`max_players: 1..32` per zone, `max_galaxy_players: 1..128` galaxy-wide):
  - `kotor_player2/sandbox_server.py`, `kotor_player2/sandbox_cluster.py` (`ClusterUdpMux` default `max_sessions = 128`, `max_reserved_total = 512`), `kotor_player2/mmo_directory.py`, `tools/sandbox_server.py`, `kotor_player2/launcher_app.py`, `kotor_player2/launcher_ui.html`.
- Live Null-RHI headless soak harness: `tools/mmo_scale32_soak.py`.

## Design & Contracts

- Per-planet shards enforce `1 <= max_players <= 32` (`DEFAULT_PLAYERS_PER_ZONE = 16`, engine CLI `--coop-max-players` `1..32`), preventing corridor/cantina body-blocking while doubling single-zone raid/hub capacity.
- Persistent Galaxy coordinator enforces `max(max_players, 1) <= max_galaxy_players <= 128` (`DEFAULT_GALAXY_PLAYERS = 64`), sizes `ClusterUdpMux(max_sessions >= max(64, max_galaxy_players + 16))`, publishes both `max_players` (galaxy cap) and `max_players_per_zone` to `mmo_directory.py`, and renders `players/max_galaxy (per_zone/zone)` in Launcher UI.
- Protocol decoders reject `count > 32` (`kMaxPartyEntries`, `kMaxReadyPlayers`) and 33rd concurrent clients receive `RejectReason::SessionFull`.

## Acceptance Criteria

- C++ engine accepts `--coop-max-players 32`, admits 32 simultaneous guests over both `CoopSession` loopback and real UDP `GnsTransport`, and rejects client #33 cleanly.
- Decoupled Python galaxy cap `1..128` and per-zone cap `1..32` round-trip across config, CLI, `ClusterUdpMux`, `server-status.json`, directory heartbeat, and Launcher UI.
- Live headless Null-RHI cluster + clients soak passes with `0` packet drops and `0` orphan `engine.exe` processes.

## Negative & Edge-Case Checks

- `--coop-max-players 33` or `0` throws `std::invalid_argument`; `validateDedicatedSettings` rejects `0` and `33`.
- Decoding >32 party or ready-check entries returns `false`.
- `SandboxServerConfig(max_players=24, max_galaxy_players=8).clean()` clamps `max_galaxy_players` up to `24` (`>= max_players`).
- 33rd UDP `GnsTransport` / `CoopSession` client is refused cleanly without disrupting the 32 connected sessions.

## Validation

- Evidence JSON: `validation/2026-12-08-brand1-scale1-persistent-galaxy-32p.json`
- C++ GTests (`VERIFIED`): focused (`*Dedicated*:*Protocol*:*RoundTrip*:*CoopNet*:*GnsTransportScale*:*CoopLoot*`) `162/162 PASSED` (`2105 ms`); full suite `4174` ran (`4161 PASSED`, `13` pre-existing `SKIPPED`, `0 FAILED`, `66348 ms`).
- Fork Staging (`VERIFIED`): `play/fork/{,host,join}/engine.exe` (`sha256: cb06d2036611e6135bf169bc75a53aec72ed7742ce2e6aea217469a4a66ed594`), `verify_engine` x3 passed.
- Live Headless Soak (`VERIFIED`): `python tools/mmo_scale32_soak.py --target-clients 20 --min-free-ram-mb 1200` -> `20/20` real `--nullrhi` guests joined `tar_m02aa` (`gw_boot=10.59s`, `mux_max_sessions=80`, `--coop-max-players=32`, `packets_dropped=0`, `gw_rss=355.3MB`, `clients_avg_rss=335.2MB`, `clients_avg_cpu=5.9%`, `step_p95=22.97ms`, `Pilot01` `237` frames `avg=1.68ms`, `server-status.json` `max_players=32` / `max_galaxy_players=64`, `orphan_engine_count=0`).
- Python Unit & HTTP Markup (`VERIFIED`): `78 passed in 66.25s`, `0` failed.
- Rendered Launcher Chrome UI (`VERIFIED`): Live headless Chromium verification (`0` console errors) on `?modal=sandbox&tab=server` confirmed `#sbxSrvMaxPlayers` (`1..32`, `16`), `#sbxSrvMaxGalaxyPlayers` (`1..128`, `64`), and `#sandboxVpsCmd` (`--max-players 16 --max-galaxy-players 64`) with clean layout; recorded in `validation/2026-12-10-load1-load2-launcher-ui-signoff.json`.
