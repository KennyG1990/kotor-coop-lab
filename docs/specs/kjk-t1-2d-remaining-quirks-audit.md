---
id: KJK-T1-2D
title: Audit Remaining QUIRKS.md Fixes (Q-0136, Q-0141, Q-0230, Q-0764)
repo: kotor-coop-player2
milestone: kjk-tier1
status: Todo
labels: bug, engine, spec-sheet, repo:kotor-coop-player2
source_ref: kjk-engine/kjk QUIRKS.md Q-0136, Q-0141, Q-0230, Q-0764 (MIT)
commits: Audit follow-up (Q-0133, NotReorienting, StoreList, _nodeByNumber already present)
validation: Pending line-level audit & targeted C++ regression tests
---

# [KJK-T1-2D] Audit Remaining QUIRKS.md Fixes (Q-0136, Q-0141, Q-0230, Q-0764)

## Problem

Reconciliation confirmed `Q-0133` (`MeshSceneNode::shouldRender`), `NotReorienting`, `StoreList`, and `_nodeByNumber` are already present in `reone`, while four documented KotOR/reone quirks (`Q-0136`, `Q-0141`, `Q-0230`, `Q-0764`) remain `[HYPOTHESIS]` unverified or broken.

## Scope & Target Functions

- `Q-0136`: `pause1` idle animation handling for droids
- `Q-0141` / `Q-0230`: dialogue camera honoring per-line FOV and `CameraAngle`
- `Q-0764`: `dan14_cutscene` Sandral/Matale persuade softlock (safe runtime DLG patch gated on original link structure)

## Design & Contracts

- Inspect each of the four code paths individually in `kotor-coop-player2`, mark already-fixed ones with line citations, and patch any confirmed breaks with focused C++ tests.
- For `Q-0764`, gate runtime DLG patching strictly on vanilla link structure checksum/signature so modded DLGs are never corrupted.

## Acceptance Criteria

- Every audited quirk is either proven already handled in fork with test coverage or fixed with deterministic C++ verification.

## Negative & Edge-Case Checks

- Modded `dan14_cutscene` DLG structures mismatching vanilla signature are left untouched.
- Missing `CameraAngle` or `0.0` FOV falls back to default conversation camera.

## Validation

- Planned: `tests.exe` focused conversation/camera/animation tests + hidden-engine `danm14aa` / dialogue verification.
