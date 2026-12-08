---
id: NET-4
title: ClusterUdpMux Shared-NAT Transfer Fairness, Nonce Flood Isolation & Batch UDP Drain
repo: kotor-unscripted
milestone: v0.9.0-alpha-hardening
status: Done
labels: networking, performance, security, cluster, spec-sheet, repo:kotor-unscripted
source_ref: kotor-coop/kotor_player2/sandbox_cluster.py
commits: main (Tier 1 Server Performance Wave)
validation: tests/test_perf_and_hardening.py (11/11 passed incl. test_net4_shared_nat_draining_transfers_batch_drain_and_forged_nonce_dos_guard), tests/test_mmo_adversarial_stress.py, tests/test_hardening_rc7.py, tests/test_qa_launcher_and_udp_mux.py, full pytest (2151 passed), validation/2026-12-08-perf2-perf3-net4-benchmark.json (all_passed=True, storm mux 4051 fwd/0 drop/2 transfer_matches, soak mux 7662 fwd/0 drop, orphans=0)
---

# [NET-4] ClusterUdpMux Shared-NAT Transfer Fairness, Nonce Flood Isolation & Batch Drain

## Problem

Under real multi-player shared-NAT load and high packet rates, `ClusterUdpMux` (`sandbox_cluster.py:76-494`) exhibits three limitations:
1. `_bind_new_session_unlocked` counts `_draining` pre-redirect sockets toward `max_sessions_per_ip` (`8`), causing simultaneous zone transfers from players sharing one residential NAT IP to exhaust the per-IP cap (`old + new` pairs double-counted during the `8s` drain window).
2. Transfer handshakes (`MUX_ROUTE_MAGIC + 8B nonce`) from an unbound client source port share the unauthenticated `_ip_rate` counter (`max_pps_per_ip`) until bound, allowing a single abusive port from a shared NAT IP to block valid nonce transfers for other players behind the same NAT.
3. `_loop()` receives only `1` packet per readable socket per `select.select()` wake without `SO_RCVBUF`/`SO_SNDBUF` sizing, increasing Python syscall overhead and risking OS UDP buffer drops under bursty ENet traffic.

## Scope & Target Functions

- `kotor-coop/kotor_player2/sandbox_cluster.py`:
  - `ClusterUdpMux._tune_udp_socket` (`512 KB` `SO_RCVBUF`/`SO_SNDBUF` on front & backend proxy sockets)
  - `ClusterUdpMux._bind_new_session_unlocked` (inline expired draining sweep, active vs draining `max_sessions_per_ip` fairness with hard `2x` upper cap)
  - `ClusterUdpMux._allow_packet` (verified `MUX_ROUTE_MAGIC` nonce bypasses unauth `_ip_rate` under bounded per-nonce budget, while unauthenticated/forged nonces still hit `_ip_rate`)
  - `ClusterUdpMux._loop` (non-blocking batch drain up to `32` packets per readable socket per `select()` wakeup)

## Design & Contracts

- **Shared-NAT Session Fairness Without Unlimited Growth:** Active (non-draining) sessions per IP remain bounded by `max_sessions_per_ip`, while transient `_draining` redirect sockets do not block concurrent transfers up to a hard ceiling of `2 * max_sessions_per_ip` total sockets per IP. Expired `_draining` entries are evicted immediately when `max_sessions` is reached.
- **Verified Nonce Isolation:** Packets bearing `MUX_ROUTE_MAGIC` + a valid matching `(ip, nonce)` in `_nonce_routes` draw from a tight per-nonce rate budget (`<= 16` pkts/sec) instead of `_ip_rate`. Forged, wrong-IP, or expired nonces gain zero bypass and count against `_ip_rate`.
- **High-Throughput Batch Drain:** Each `select()` wakeup drains up to `32` queued datagrams per readable socket (`BlockingIOError` terminates cleanly), preserving fair round-robin service across all connected sessions.

## Acceptance Criteria

- Four or more clients behind a single NAT IP with `max_sessions_per_ip=4` can concurrently initiate shard transfers while pre-redirect sockets drain without false session rejections.
- Verified transfer nonces succeed even when unauthenticated `_ip_rate` for that NAT IP is saturated by a noisy/abusive source port.
- Burst UDP forwarding of `64+` datagrams completes with `0` dropped packets under mux relay.

## Negative & Edge-Case Checks

- Unbound source-port floods (`_route_for_client` / `_allow_packet` without valid nonce) still fail cleanly at `max_sessions_per_ip` and `max_pps_per_ip` (existing adversarial tests remain green).
- Forged or wrong-IP `MUX_ROUTE_MAGIC` packets increment `transfer_mismatches`, never bypass `_ip_rate`, and are dropped cleanly.

## Validation

- Existing `tests/test_mmo_adversarial_stress.py`, `tests/test_hardening_rc7.py`, `tests/test_qa_launcher_and_udp_mux.py` plus new unit tests in `tests/test_perf_and_hardening.py`.
- Live multi-shard benchmark verification with `mux_dropped == 0` under `tools/mmo_fullscale_load_benchmark.py`.
