---
id: NET-3
title: Actionable Client Handshake Rejection Reasons, K2 Overlay Guard & Harness Parity
repo: kotor-coop-player2
milestone: v0.9.0-alpha-hardening
status: Done
labels: bug, networking, ux, spec-sheet, repo:kotor-coop-player2
source_ref: kotor-coop-player2/src/libs/game/coopsession.cpp:808-809,1495-1503 & kotor-coop/tools/mmo_live_gameplay_showcase_harness.py:482
commits: kotor-unscripted@main
validation: validation/2026-12-07-mmo-bug5-mp2-net3-e2e.json (8/8 PASS, K2 overlay & bad password reject <= 0.41s handshake); Chromium #sbxClientRejectBanner verified (0 console/CSP errors); C++ GTests 409 passed; pytest 2147 passed
---

# [NET-3] Actionable Client Handshake Rejection Reasons, K2 Overlay Guard & Harness Parity

## Problem

`[REPRODUCED]` When a client joins a Combined Galaxy server without `--k2game` (reproduced directly in `kotor-coop/tools/mmo_live_gameplay_showcase_harness.py:482` timing out), `CoopSession::hostHandleHello` (`coopsession.cpp:808-809`) reuses `RejectReason::FilesMismatchK1` with `"Combined K1+K2 server requires KotOR II (--k2game)"`, which `CoopSession::failureMessage()` (`coopsession.cpp:1495-1503`) misformats as `"Your Knights of the Old Republic files differ from the host's..."`. Combined with `--logsev 3`, clients wait silently until timeout or get misleading remediation.

## Scope & Target Functions

- `kotor-coop-player2/include/reone/net/protocol.h` & `src/libs/net/protocol.cpp`: add `RejectReason::RequiresK2Overlay` (or explicit K2 requirement reject variant)
- `kotor-coop-player2/src/libs/game/coopsession.cpp`: `hostHandleHello`, `failureMessage`, `clientHandleReject`
- `kotor-coop-player2/test/game/coopnet.cpp`
- `kotor-coop/tools/mmo_live_gameplay_showcase_harness.py` (line 482 `k1_dir`/`k2_dir` propagation)
- `kotor-coop/kotor_player2/launcher_app.py`: surface structured reject reason immediately

## Design & Contracts

- Add dedicated `RejectReason::RequiresK2Overlay` and map it cleanly in `failureMessage()` to an unambiguous message (`"This Combined Galaxy server requires KotOR II: The Sith Lords (--k2game). Configure your KotOR II path in the Launcher."`).
- Include exact mismatch detail (`chitin.key`, `dialog.tlk`, K2 presence, build hash) in `Reject.detail` and emit it cleanly in engine telemetry + `dumpstate` + Launcher client monitor without exposing raw local usernames.
- Update `tools/mmo_live_gameplay_showcase_harness.py` to pass `k1_dir=ROOT / 'test-install'` and `k2_dir=ROOT / 'games' / 'k2'` matching coordinator defaults.

## Acceptance Criteria

- K1-only client joining a Combined Galaxy shard fails immediately (`< 3s`) with exact KotOR II requirement guidance rather than misreporting K1 file corruption or hanging silently.
- `tools/mmo_live_gameplay_showcase_harness.py` completes joins cleanly with K2 overlay parity enabled.

## Negative & Edge-Case Checks

- Connecting with wrong password, wrong build hash, or missing K2 overlay produces three distinct, accurate user-facing error strings within `< 3s` of UDP handshake.
- Old/malformed `RejectReason` enum values never crash client deserialization and fall back to `"The host refused the connection (<reason>)."`.

## Validation

- C++ unit tests in `test/game/coopnet.cpp`.
- Python regression test verifying `mmo_live_gameplay_showcase_harness.py` connects cleanly and mismatching K2 fails fast with exact rejection reason.
