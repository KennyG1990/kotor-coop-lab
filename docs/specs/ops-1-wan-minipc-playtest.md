---
id: OPS-1
title: Real 2-Person Mini PC + WAN Playtest (COOP-001 / COOP-003)
repo: kotor-coop-lab
milestone: v0.6.0-rc10
status: Todo
labels: qa, playtest, spec-sheet, repo:kotor-coop-lab
source_ref: Production WAN + Mini PC human acceptance gate
commits: Pending host push
validation: Pending human playtest after host GitHub push
---

# [OPS-1] Real 2-Person Mini PC + WAN Playtest (COOP-001 / COOP-003)

## Problem

All recent builds (`v0.6.0-rc10` through Tier 2 Wave 1) have been verified via local headless harnesses and `pytest`, but still lack a real 2-person WAN internet playtest with the Mini PC host.

## Scope & Target Functions

- Push `self-directed-levelup` and `self-directed-build` + publish GitHub Release installer
- Deploy onto dedicated Mini PC host and connect second remote Windows client over WAN
- Exercise Single-Port UDP Mux, packaged auto-updater, K1<->K2 ferry, Galactic Comlink, and raid boss soak

## Design & Contracts

- Host pushes repos + release asset via `tools/push_and_sync_github.ps1` and `gh release create`.
- Run 60-120 minute human playtest capturing latency, sync behavior, updater round-trip, and `F12` bug-report bundles.

## Acceptance Criteria

- Both players connect across WAN via Single-Port Mux, transition K1<->K2 shards cleanly, complete a raid encounter, and export an `F12` bundle if any issue appears.

## Negative & Edge-Case Checks

- Forced disconnect / client restart reconnects via persisted seat without losing vault gear or soft-locking the server.

## Validation

- Blocked locally until host pushes commits/release; execute on real Mini PC + WAN pair and record findings in a sanitized `validation/` JSON report.
