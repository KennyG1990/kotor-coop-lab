---
id: NET-1
title: Isolate Concurrent Same-NAT Shard Transfers in ClusterUdpMux
repo: kotor-unscripted
milestone: v0.9.0-alpha-hardening
status: Done
labels: bug, networking, security, spec-sheet, repo:kotor-unscripted
source_ref: kotor-coop/kotor_player2/sandbox_cluster.py (`ClusterUdpMux`)
commits: main (Option A Foundation Hardening wave)
validation: tests/test_qa_launcher_and_udp_mux.py, tests/test_mmo_adversarial_stress.py, validation/2026-12-07-perf1-data1-net1-bug11-e2e.json (4/4 live E2E passed; concurrent 127.0.0.1 tar_m03aa + danm13 warp, mux_matches=4, mux_mismatches=0), full pytest suite (2116 passed)
---

# [NET-1] Isolate Concurrent Same-NAT Shard Transfers in ClusterUdpMux

## Problem

`[HYPOTHESIS]` Code inspection of `ClusterUdpMux.reserve_transfer` (`kotor_player2/sandbox_cluster.py:162-218`) shows pending cross-shard transfers are keyed solely by `client_ip` in a FIFO queue (`self._reserved[ip_key]`). If two players behind the same home NAT or LAN router (sharing one public IP) warp to different planet shards within the 12s reservation window, `_route_for_client()` pops entries FIFO by IP and can misroute Player A to Player B's destination shard.

## Scope & Target Functions

- `kotor-coop/kotor_player2/sandbox_cluster.py`: `ClusterUdpMux.reserve_transfer`, `ClusterUdpMux._route_for_client`, `ClusterUdpMux.cancel_transfer`, `SandboxClusterCoordinator.request_player_transfer`, `write_cluster_status`
- Optional protocol discriminator if needed: `kotor-coop-player2/src/libs/net/gnstransport.cpp` / `coopsession.cpp` (`NoticeKind::Redirect` nonce or short-lived dedicated redirect discriminator)
- `kotor-coop/tests/test_qa_launcher_and_udp_mux.py`

## Design & Contracts

- Replace bare `(client_ip -> FIFO queue)` transfer matching with a cryptographically random per-transfer routing nonce or short-lived dedicated redirect discriminator bound to the specific migrating player session so same-NAT clients never steal each other's destination backend shard route.
- Preserve the `8.0s` draining window (`self._draining`) on the pre-redirect `(ip, src_port)` socket so `NoticeKind::Redirect` packets reliably finish delivery before socket eviction.
- Expose per-route transfer matches, mismatches/rejections, and packet drop counters in `server-status.json`.
- Enforce strict bounds (`ttl_sec`, queue capacity cap, existing `max_pps_per_ip` and `max_pps_per_session` rate limiters).

## Acceptance Criteria

- Two clients sharing identical IPv4 source addresses concurrently transferring to two different shards (`korr_m33aa` and `danm13`) are deterministic and isolated 100% of the time.
- Existing `NoticeKind::Redirect` delivery and `cancel_transfer` rollback remain intact without dropping unrelated clients behind the same NAT.

## Negative & Edge-Case Checks

- Two simulated clients sharing `127.0.0.1` concurrently warping to `korr_m33aa` and `danm13` never swap shards even if packets arrive out of order.
- Expired transfer reservations (`> 12s`) clean up automatically, fall back to the default gateway cleanly, and leak zero UDP sockets.
- Spoofed/invalid redirect nonces or packet floods remain dropped by `max_pps_per_ip` / `max_pps_per_session` rate limits.

## Validation

- Add deterministic concurrency & race unit tests in `kotor-coop/tests/test_qa_launcher_and_udp_mux.py`.
- Run a live 2-client hidden-engine loopback concurrent cross-shard warp check and verify both players land on their exact requested shards.
