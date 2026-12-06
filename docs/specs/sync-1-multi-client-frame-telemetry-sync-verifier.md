---
id: SYNC-1
title: Multi-Client Frame-Telemetry Sync Verifier, Dead-Reckoning Stop Fix, and Whisper Isolation
repo: kotor-coop
milestone: v0.8.0-mmo-hardening
status: Done
labels: networking, testing, bug
source_ref: kotor-coop/kotor_player2/sync_telemetry.py, kotor-coop/tools/mmo_multi_client_sync_probe.py, kotor-coop-player2/src/libs/game/{coopsession.cpp,coopchatsession.cpp,coopchatui.cpp,coopchat.cpp}
commits: kotor-coop@uncommitted, kotor-coop-player2@uncommitted
validation: VERIFIED (7 passed in tests/test_sync_telemetry.py; 4113 C++ tests passed; live 4-client Combined K1+K2 manm26aa mux probe passed with settled_cross_observer_pos_spread_m.max=0.0, anim_match_rate=1.0, hp_match_rate=1.0, whisper_and_reply_isolated=true, rcon_errors_count=0, ORPHAN_ENGINE_COUNT=0).
---

# [SYNC-1] Multi-Client Frame-Telemetry Sync Verifier, Dead-Reckoning Stop Fix, and Whisper Isolation

## Problem

`[REPRODUCED]` Visual frame-by-frame screenshot inspection cannot scale across 4+ live clients, and building a real deterministic 4-client telemetry probe exposed two live multiplayer defects:

1. **Settled Dead-Reckoning Overshoot Leak (`coopsession.cpp`):** When packet gaps triggered dead-reckoning extrapolation in `CoopSession::clientTick()`, remote `replica.state.position` overshot by `0.18m..0.72m`. Once the host creature stopped moving, `_applied->entities[id].position == recon->entities[id].position`, so `exactDiffEntity(*was, state)` omitted `kFieldPosition` and left remote clients permanently misaligned with non-zero velocity until the next move.
2. **Private Whisper Broadcast Leak (`coopchatsession.cpp`, `coopchatui.cpp`, `coopchat.cpp`):** `sandbox_server.py` accepts `/w`, `/whisper`, `/tell`, and `/r` alongside `!` commands, but `CoopSession::hostRelayChat()`, `CoopSession::chatSayMmo()`, `CoopChatPolicy::checkChat()`, and `CoopChatInput::takeSubmission()` only recognized leading `!`. Sending `/w Delta stealth ping` leaked raw whisper text to nearby observers (`Bravo`) and queued it toward `queueCrossShard` when Global/Planet channels were active.

## Scope & Target Functions

- `kotor-coop/kotor_player2/sync_telemetry.py`: `dist3`, `shortest_angle_deg`, `DEFAULT_THRESHOLDS`, `evaluate_sync_timeline`
- `kotor-coop/tests/test_sync_telemetry.py`: unit & negative regression tests for thresholds and isolated single-client desyncs
- `kotor-coop/tools/mmo_multi_client_sync_probe.py`: 4-client Combined K1+K2 `--single-port-mux` sync (`Stage A`), MMO social/economy/RCON parity (`Stage B`), and 2-frame visual gate (`Stage C`)
- `kotor-coop-player2/src/libs/game/coopsession.cpp`: `CoopSession::clientApplyRecon`, `CoopSession::dumpJson` (`localFacing`)
- `kotor-coop-player2/src/libs/game/{coopchatsession.cpp,coopchatui.cpp,coopchat.cpp}`: `isSandboxCommandText`, `CoopSession::chatSayMmo`, `CoopSession::hostRelayChat`, `CoopChatInput::takeSubmission`, `CoopChatPolicy::checkChat`
- `kotor-coop-player2/test/game/{coopnet.cpp,coopchat.cpp}`: dead-reckoning overshoot test + slash-whisper isolation/channel/rate-limit tests

## Design & Contracts

- `evaluate_sync_timeline` verifies all `N * (N - 1)` directed observer pairs using strict thresholds (`settled_max_pos_spread_m = 0.05`, `max_pos_spread_m = 0.35`, `min_anim_match_rate = 0.70`, `min_pair_anim_match_rate = 0.50`, `min_hp_match_rate = 1.0`, `max_facing_drift_deg = 2.0`, `max_local_vs_server_pos_drift_m = 0.01`, `max_anim_speed_spread = 0.02`) and reports `observer_tick_spread` plus worst sample diagnostics without muting single-pair outliers.
- `CoopSession::dumpJson()` emits `localFacing` for deterministic angle parity checks.
- `CoopSession::clientApplyRecon()` clears `replica.velocity` / `velocityTick` when `!authoritativePosChanged` and forces `kFieldPosition` / `kFieldFacing` reconciliation whenever local replica state diverges from authoritative recon state (`!ownNewer`).
- `isSandboxCommandText()` treats both `!` commands and slash whispers (`/w`, `/whisper`, `/tell`, `/r`, case-insensitive) uniformly: `CoopChatInput` routes them on `Local`, `chatSayMmo()` keeps them untagged, `CoopChatPolicy` applies `kCommandMessagesPerWindow`, and `hostRelayChat()` delivers them host+sender-only while excluding them from `queueCrossShard`.

## Acceptance Criteria

- Four concurrent clients (`Alpha`, `Bravo`, `Charlie`, `Delta`) connected over Combined K1+K2 `--single-port-mux` on `manm26aa` execute concurrent two-leg cross-plaza runs and pass all `DEFAULT_THRESHOLDS` with `0.0m` settled spread, `1.0` animation/HP parity, `0.0 deg` facing drift, and active `run` + `animSerial` bumps.
- Stage B verifies `!party`, `!guild` + private `!g`, private `/w` + `!r` (zero leak to `Bravo`), `!factions`, `!rep`, `!shop`, `!bank`, `!trade`, RCON `sethp` cross-observer replication (`8/12` -> restored `12/12`), and zero RCON errors.

## Negative & Edge-Case Checks

- `tests/test_sync_telemetry.py` fails cleanly if a single client pair freezes (`min_pair_anim_match_rate`), exceeds `settled_max_pos_spread_m`, stalls animation serials, or drops HP parity.
- `CoopClientSessionTest.dead_reckoning_overshoot_reconciles_and_clears_velocity_when_host_stops` proves overshoot snapping + velocity clearing after host stops.
- `CoopFreeWhisperIsolationTest.slash_whispers_never_leak_to_other_clients_or_cross_shard_chat` proves `/w`, `[#G] /whisper`, `/tell`, and `/r` never reach other clients or `takeOutboundClusterChat()`, while ordinary `"hello public"` chat still broadcasts.

## Validation

- `kotor-coop-player2/build/bin/tests.exe --gmock_verbose=error`: `4113 passed, 13 skipped, 0 failed` (`605` suites).
- `python -m pytest kotor-coop/tests/test_sync_telemetry.py`: `7 passed`.
- Live 4-client Combined K1+K2 `manm26aa` probe (`validation/2026-12-06-multi-client-sync-telemetry.json`): `"ok": true`, `pairs_observed=12`, `sample_count=19`, `displacements_m={"Alpha": 4.05, "Bravo": 4.534}`, `local_vs_server_pos_drift_m.max=0.0` (`228` checks), `settled_cross_observer_pos_spread_m.max=0.0` (`20` checks), `cross_observer_pos_spread_m` mean `0.0049m` / p95 `0.0m` / max `0.18m` (`76` checks), `facing_drift_deg.max=0.0` (`228` checks), `anim_match_rate=1.0`, `anim_serial_bumps=66`, `hp_match_rate=1.0`, `whisper_and_reply_isolated=true`, `rcon_sethp_cross_client_sync.all_observers_synced=true`, `rcon_errors_count=0`, `ORPHAN_ENGINE_COUNT=0`.
