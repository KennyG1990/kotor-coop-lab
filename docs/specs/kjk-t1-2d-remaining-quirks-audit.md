---
id: KJK-T1-2D
title: Audit Remaining QUIRKS.md Fixes (Q-0136, Q-0141, Q-0230, Q-0764)
repo: kotor-coop-player2
milestone: kjk-tier1
status: Done
labels: bug, engine, spec-sheet, repo:kotor-coop-player2
source_ref: kjk-engine/kjk QUIRKS.md Q-0136, Q-0141, Q-0230, Q-0764 (MIT)
commits: Pending commit (verified in local build + full C++ test suite + validation/2026-12-08-kjk-t1-2d-and-epoch-portrait-1.json)
validation: Focused GTest 164/164 passed; full GTest 4159/4172 passed (13 pre-existing skipped, 0 failed); pytest 19/19 passed
---

# [KJK-T1-2D] Audit Remaining QUIRKS.md Fixes (Q-0136, Q-0141, Q-0230, Q-0764)

## Problem

Reconciliation confirmed `Q-0133` (`MeshSceneNode::shouldRender`), `NotReorienting`, `StoreList`, and `_nodeByNumber` are already present in `reone`, while four documented KotOR/reone quirks (`Q-0136`, `Q-0141`, `Q-0230`, `Q-0764`) were audited and either confirmed already present with regression coverage (`Q-0141`, `Q-0230`) or fixed directly (`Q-0136`, `Q-0764`).

## Scope & Target Functions

- `Q-0136`: `engine/src/libs/game/object/creature.cpp` — `resolveCreatureAnimation` (`lines 154-170`) wired into `Creature::updateModelAnimation` (`1677, 1685, 1692, 1722`), `Creature::playAnimation(name)` (`2382`), and `Creature::playOverlayAnimation` (`2450`) to fall back from `c...`/`C...` animations to unprefixed shared clips on `Creature::ModelType::Creature`.
- `Q-0141`: `engine/src/libs/game/object/camera/animated.cpp` (`40-41, 88-94`) and `engine/src/libs/game/gui/dialog.cpp` (`674`) — confirmed already propagating per-line `CamFieldOfView` to `AnimatedCamera::setFieldOfView` and `PerspectiveCamera::fovy()`.
- `Q-0230`: `engine/src/libs/game/gui/conversation.cpp` (`955-1035`), `engine/src/libs/game/gui/dialog.cpp` (`500, 685-731`), and `engine/src/libs/game/object/camera/dialog.cpp` — confirmed already resolving `CameraAngle` and `kStaticCameraAngle == 6`.
- `Q-0764`: `engine/src/libs/resource/provider/dialogs.cpp` — `isUnconditionalLink` and `patchVanillaDan14Cutscene` (`38-99`), invoked strictly inside `Dialogs::doGet` (`98`) when `resRef == "dan14_cutscene"` and the retail 5-StrRef (`8984, 8870, 8868, -1, 8871`) + `k_con_perseasy` structure matches.

## Design & Contracts

- Keep all fixes in `.cpp` implementation files without altering public `.h` headers.
- For `Q-0764`, gate runtime DLG patching strictly on retail `dan14_cutscene` StrRefs and unconditional link topology so community-patched or non-`dan14_cutscene` DLGs are never modified.
- For `Q-0136`, keep `c...` primary resolution intact and fall back to `substr(1)` only when missing on `Creature::ModelType::Creature`.

## Acceptance Criteria

- Every audited quirk is either proven already handled in fork with test coverage or fixed with deterministic C++ verification.

## Negative & Edge-Case Checks

- Modded/community-patched `dan14_cutscene` DLGs or identical structures under other ResRefs (`other_cutscene`) remain untouched.
- Missing both `c...` and unprefixed animation clips leaves the active animation channel intact without crash.
- Missing `CameraAngle` / non-static angles fall back cleanly to `CameraType::Dialog` and distinct `DialogCamera::frame` geometry.

## Validation

- C++ GTests added in `engine/test/game/c12audiocine.cpp` (`lines 487-666`):
  - `KjkQuirksAudit.q0136_creature_model_falls_back_from_c_prefixed_to_shared_animation`
  - `KjkQuirksAudit.q0141_animated_camera_updates_projection_fov`
  - `C12Test.q0230_dialog_camera_and_conversation_camera_angles_resolve_distinct_shots`
  - `KjkQuirksAudit.q0764_dan14_cutscene_moves_persuade_condition_only_for_vanilla_structure`
- Focused GTest run (`12` suites): `164/164` passed (`0` failed, `122 ms`).
- Full C++ GTest run (`614` suites): `4,159` passed, `13` pre-existing skipped (`entrylifecycle.cpp`, `routines4.cpp`), `0` failed (`56.02 s`).
- Live hidden-engine sweep (`korr_m33aa,901mal`) `2/2` PASS (`orphans=0`) and targeted pytest `19/19` passed (`validation/2026-12-08-kjk-t1-2d-and-epoch-portrait-1.json`).
