---
id: NET-2
title: Automated WAN Lag, Packet-Loss, Jitter & Mid-Combat Reconnect Netcode Soak Suite
repo: kotor-coop-player2
milestone: v0.9.0-alpha-hardening
status: Done
labels: qa, networking, testing, spec-sheet, repo:kotor-coop-player2
source_ref: kotor-coop-player2/src/libs/net/gnstransport.cpp (`FakePacketLag_Send`, `FakePacketLoss_Send`, `FakePacketJitter_Send_Avg`)
commits: kotor-unscripted@main
validation: validation/2026-12-07-netcode-impairment-soak.json (15/15 PASS across clean, wan_normal 90ms/20ms/2%, wan_harsh 150ms/40ms/8%, 100% UDP blackhole disconnect 14.62s, rejoinToken vault parity, impostor guard, orphan_engine_count=0)
---

# [NET-2] Automated WAN Lag, Packet-Loss, Jitter & Mid-Combat Reconnect Netcode Soak Suite

## Problem

`[REPRODUCED]` `src/libs/net/gnstransport.cpp:63-67` already supports GameNetworkingSockets `FakePacketLag_Send`, `FakePacketLoss_Send`, and `FakePacketJitter_Send_Avg`, and `coopsession.cpp` implements `rejoinToken` reconnects, yet ZERO automated harnesses currently exercise multi-client MMO joins, cross-shard K1<->K2 transfers, combat replication, or mid-combat client kills under realistic WAN packet loss, latency, and jitter through `ClusterUdpMux`.

## Scope & Target Functions

- `kotor-coop-player2/src/apps/engine/optionsparser.cpp` & `options.h`: expose opt-in QA flags `--coop-fake-lag-ms`, `--coop-fake-loss-pct`, `--coop-fake-jitter-ms`
- `kotor-coop-player2/src/libs/net/gnstransport.cpp`: wire CLI impairment overrides cleanly when explicitly supplied
- `kotor-coop/tools/mmo_netcode_impairment_soak.py`: new isolated multi-client soak harness writing sanitized `validation/YYYY-MM-DD-netcode-impairment-soak.json`

## Design & Contracts

- Keep packet impairment 100% disabled (`0`) by default in normal play; enable GNS fake lag/loss/jitter strictly when explicit QA CLI flags (or existing env/config test hooks) are passed.
- Build `tools/mmo_netcode_impairment_soak.py` launching an isolated `ClusterUdpMux` cluster + 4 headless `engine.exe` clients (`visible=False`, ephemeral ports `!= 27015`, `REONE_COOP_LOOPBACK=1`) across 3 network profiles:
  1. `clean` (`0ms / 0ms / 0%`)
  2. `wan_normal` (`90ms / 20ms / 2%`)
  3. `wan_harsh` (`150ms / 40ms / 8%`)
- Under each profile verify: initial join of all 4 clients, concurrent cross-shard K1<->K2 transfers, multi-client combat round replication, abrupt `kill` of Client 2 followed by relaunch + `rejoinToken` seat reclaim, HP/XP/inventory parity, zero shard tick stalls, and `orphan_engine_count == 0`.

## Acceptance Criteria

- All 4 clients connect, transfer across K1 and K2 shards, exchange combat actions, and reclaim Client 2's exact seat after a mid-combat kill under `wan_normal` and `wan_harsh` profiles without crashing any shard or losing character inventory/XP.

## Negative & Edge-Case Checks

- 100% packet blackhole disconnect cleanly transitions client state to `disconnected` and surfaces `"Lost the connection to the host."` within `kTimeoutConnectedMs` (`12s`) without freezing UI threads or crashing the dedicated shard.
- Duplicate login attempt with the same character name during the disconnect grace window is rejected cleanly without corrupting the active seat.

## Validation

- Execute `python tools/mmo_netcode_impairment_soak.py` and archive sanitized evidence to `kotor-coop/validation/YYYY-MM-DD-netcode-impairment-soak.json`.
