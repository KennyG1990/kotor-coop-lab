---
id: SEC-1
title: C++ Engine Crash, Authority, Chat Wire & Identity Security Hardening
repo: kotor-unscripted
milestone: v0.9.0-alpha-hardening
status: Done
labels: security, bug, cpp, multiplayer, spec-sheet, repo:kotor-unscripted
source_ref: kotor-coop/engine/src/libs/game/{coopcontrol.cpp,coopsession.cpp,coopfree.cpp,coopprogress.cpp,coopcommand.cpp,coopmg.cpp,coopchat.cpp,coopchatsession.cpp,coopflows.cpp,coopbench.cpp,coopgame.cpp,outsidedialog.cpp}, kotor-coop/engine/src/libs/net/{protocol.cpp,gnstransport.cpp,signallink.cpp}, kotor-coop/engine/include/reone/game/coopsession.h
commits: SEC-1 C++ engine hardening + SEC-2/3 & ARCH-1 spec sheets (main)
validation: 355/355 C++ GTests passed (*Coop*:*Repute*:*NoStory*:*Prestige*:*OutsideDialog*:*ModMenu*), 2129/2129 Python pytest passed, 7/7 live Conquest OpenGL E2E passed, 5/5 live AILIVE OpenGL E2E passed (SHA256 40a83da1453f914860512e492d85cbac40eae65d2d73dd6a77a3b7fbddb4cb8a)
---

# [SEC-1] C++ Engine Crash, Authority, Chat Wire & Identity Security Hardening

## Problem

`[REPRODUCED]` Deep security and crash auditing of `engine/` surfaced critical C++ defects enabling single-client shard crashes, player/admin impersonation, token theft on redirects, unauthorized character progression, and silent chat/combat-log drops:
1. `CoopSession::hostApplySteering` (`coopcontrol.cpp:185`) unconditionally dereferences `a.actions().front()->isUserAction()` when a guest is movement-restricted with an empty action queue, crashing the entire shard.
2. `sanitizeName` (`coopsession.cpp:72-80`) permits `:` and whitespace, and duplicate suffixes (`" (2)"`) can push names past 32 bytes; case-sensitive vault maps allow `"Alice"` vs `"alice"` collisions, `hostTrimAbsentGuests` evicts `_authoritativeVault` owners after 32 transient joins, and `Game::redirectCoopClient` (`coopgame.cpp:212-272`) forwards server passwords and rejoin tokens even when redirected to a different host IP.
3. In `_authoritativeVault` / sandbox hosts, clients can print infinite Pazaak credits (`PazaakResult`, plus `std::abs(INT32_MIN)` UB), self-promote into Jedi classes at Level 2 (`validateCoopLevelUp`), bypass Level-1 feat/skill/ability point-buy/species limits (`sanitizeNewDedicatedGuest`), bypass `hostCheckGuest` feat/spell validation (`&&` bug for IDs `< 1024`), bypass hostile PvP/Sanctuary checks on `UseItem` / `SetMine`, hijack minigame transitions (`hostRequestGuestMiniGame`), use stores/workbenches remotely across the map/in combat, corrupt Free Mode `client.slot` via `PickSlot`, and spoof `[#S] ` / `[#C] ` chat tags.
4. `GnsTransport` (`gnstransport.cpp:454`) excludes `_accepted` pre-Hello handshakes from slot limits and `CoopSession::hostTick()` never times out un-Hello'd peers; `hostSendSnapshot` blasts unthrottled 30 Hz full snapshots until acked; `decode(ChatMessage)` (`protocol.cpp:2681`) enforces `200` bytes (`kMaxChatBytes`) against `512`-byte encoded MMO chat/combat logs; `chat_inject` uses mismatched ID/name matching & unconstrained Base64; `decodeBase64` (`outsidedialog.cpp`) shifts signed `int`; `SignalLink::run` lacks Linux `FD_SET` bounds; `aoe_resolve` spins on extreme angles; `resolveHostId` throws uncaught `std::out_of_range`.

## Scope & Target Functions

- `kotor-coop/engine/src/libs/game/coopcontrol.cpp`: `CoopSession::hostApplySteering`
- `kotor-coop/engine/include/reone/game/coopsession.h` & `coopsession.cpp`: `sanitizeName`, `baseName`, case-insensitive `_guests` / `_guestOwners`, `hostTrimAbsentGuests`, pre-Hello handshake timeout, unacked full-snapshot pacing, `resolveHostId`
- `kotor-coop/engine/src/libs/game/coopgame.cpp`: `extractCoopHost` and credential scrubbing in `Game::redirectCoopClient`
- `kotor-coop/engine/src/libs/game/coopfree.cpp` & `coopbench.cpp`: `sanitizeNewDedicatedGuest`, `hostCheckGuest`, `hostFreeOfferCommand` (`PazaakResult`), `findClient`, `chat_inject`, `hostStoreCommand`, `hostBenchCommand`, `aoe_resolve`
- `kotor-coop/engine/src/libs/game/coopprogress.cpp` & `coopcommand.cpp`: `validateCoopLevelUp(..., restrictJediMulticlass)`, `UseItem` hostile checks, `SetMine` sanctuary/cap, `PickSlot` Free-Mode rejection (`coopflows.cpp`)
- `kotor-coop/engine/src/libs/game/coopmg.cpp`, `coopchat.cpp`, `coopchatsession.cpp`, `outsidedialog.cpp`: `hostRequestGuestMiniGame`, `unpackMmoWireTag`, `hostHandleChat`, unsigned `decodeBase64`/`encodeBase64`
- `kotor-coop/engine/src/libs/net/protocol.cpp`, `gnstransport.cpp`, `signallink.cpp`: `decode(ChatMessage)` (`kMaxChatWireBytes`), UTF-8 name checks, `_accepted` slot accounting + send buffer config, POSIX `FD_SETSIZE` guard

## Design & Contracts

- Restrict player names cleanly (`[A-Za-z0-9_-]`, collision suffix `_N` bounded `<= 32` bytes), enforce case-insensitive vault ownership preserved across `hostTrimAbsentGuests`, and strip saved passwords/tokens if redirected cross-host.
- Enforce server-side progression authority: block `PazaakResult` credit payouts on `_authoritativeVault` shards, block un-awakened Jedi multiclassing via `validateCoopLevelUp`, enforce 30-point-buy / class hit die / skill budget / Level-1 feat legality in `sanitizeNewDedicatedGuest`, apply `UsePower`-equivalent hostile checks on `UseItem`, block guest minigames on sandbox shards, and strip forged `[#S] `/`[#C] ` client chat prefixes.
- Fix protocol & DoS hazards without breaking existing Story Co-Op flows: pre-Hello 10s timeout + GNS `_accepted` admission control, full-snapshot throttle (`>= 10` ticks spacing before ack), `kMaxChatWireBytes` (512B) `ChatMessage` decode matching encoder/logger, and numeric/name `chat_inject` targeting.

## Acceptance Criteria

- Pressing movement keys while stunned/knocked down with an empty action queue never crashes the host shard.
- Forged `Hello::playerName` with `:`/` `, cross-host token/password forwarding, unauthorized Lv-2 Jedi multiclassing, Lv-1 stat/feat bypass, Pazaak vault printing, hostile grenade Sanctuary bypass, `[#S]` chat spoofing, and >200B `ChatMessage` packet drops are eliminated and covered by deterministic C++ GTests.
- Rebuilt `engine.exe` is staged across `play/fork/`, `play/fork/host/`, and `play/fork/join/` with updated `play/fork/engine.json` SHA-256 and passes full pytest + live OpenGL E2E.

## Negative & Edge-Case Checks

- Sending `PazaakResult(INT32_MIN)` or replaying `PazaakResult(+wager)` under `_authoritativeVault` rejects cleanly with zero credit mutation and zero signed UB.
- Corrupt Base64 in `chat_inject` or `decodeBase64`, extreme floats in `aoe_resolve`, >10-digit IDs in `resolveHostId`, unwelcomed TCP/GNS stallers, and 33+ churned non-vault connections fail safely without crashes or evicting vault owners.
- Attempting `validateCoopLevelUp` from `Soldier` -> `JediGuardian` without `FeatType::ForceSensitive` returns `CommandReject::ClassLocked` when `restrictJediMulticlass=true`, while succeeding once `ForceSensitive` is granted.

## Validation

- C++ GTests (`engine/build/bin/tests.exe --gtest_brief=1 --gtest_filter="*Coop*:*Repute*:*NoStory*:*Prestige*:*OutsideDialog*:*ModMenu*"`) covering all new `SEC-1` security cases with zero failures.
- Python `tests/test_engine_verify.py`, full `pytest tests`, and live hidden-engine OpenGL E2E verification.
