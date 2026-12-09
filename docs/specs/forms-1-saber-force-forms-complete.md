---
id: FORMS-1
title: Complete Lightsaber & Force Forms (Blaster Redirect, K1 Potency/Mastery, Standalone K1, Aura Sync & Enemy AI)
repo: kotor-unscripted
milestone: v0.9.0-physics-combat
status: Done
labels: enhancement, combat, d20, vfx, spec-sheet, repo:kotor-unscripted
source_ref: kotor-coop/engine/{include/reone/{game/d20/forms.h,game/attack.h,game/object/creature.h,game/saberclash.h,net/protocol.h,resource/k2merge.h,script/executioncontext.h},src/libs/{game/{d20/forms.cpp,attack.cpp,coopreplication.cpp,coopsession.cpp,coopprogress.cpp,coopfree.cpp,coopgame.cpp,saberclash.cpp,action/{attackobject.cpp,castspellatobject.cpp,usefeat.cpp},gui/{actionbar.cpp,chargen.cpp},object/creature.cpp,script/{runner.cpp,routine/impl/{effect.cpp,main.cpp}}},resource/{k2merge.cpp,di/module.cpp},scene/graph.cpp}}
commits: Wave 1 (FORMS-1 + PHYS-3) on main
validation: Full GTest 4183 passed / 13 pre-existing skipped / 0 failed (620 suites, 60749 ms); focused 119/119 passed (125 ms); 6/6 live hidden-engine 2-client OpenGL checks green (orphan_engine_count=0); centered stance aura & Shien redirect PNG captures visually verified.
---

# [FORMS-1] Complete Lightsaber & Force Forms (Blaster Redirect, K1 Potency/Mastery, Standalone K1, Aura Sync & Enemy AI)

## Problem

`[REPRODUCED]` Audit of KotOR II forms (`forms::kShiiCho..kMastery`, `258..268`) in merged K1+K2 mode uncovered four gaps:
1. `applyBlasterDeflection` (`attack.cpp`) never reads `forms::`, so Soresu/Shien grant zero deflection bonus and Shien never redirects bolt damage back to shooters.
2. Force Potency (`kPotency`) and Force Mastery (`kMastery`) charge `+20%` FP via `forcePointCostMultiplier`, yet K1 `k_sp1_generic` spell scripts never query `IsFormActive`, so players pay extra FP in K1 for zero `+30%` damage or `2x` buff duration.
3. Pure K1 launches without `--k2game` omit `spells.2da` rows `258..268`, disabling forms completely outside `--k2merge`.
4. Active forms lack world-space stance aura tells, enemy Jedi/Sith bosses never switch forms dynamically, and remote clients only see `activeForm` on their own sheet rather than replicated per-creature over `EntityState::progress`.

## Scope & Target Functions

- `engine/include/reone/game/d20/forms.h` & `engine/src/libs/game/d20/forms.cpp`: blaster deflection modifiers, Redirect Shot trigger rules, K1 Force Potency/Mastery damage & duration multipliers, per-form visual RGB specs, `formFromName`, `encodeProgressForm`/`decodeProgressForm`, and tactical `chooseEnemyForm`
- `engine/include/reone/game/attack.h` & `engine/src/libs/game/attack.cpp`: wire form deflection bonuses, Shien/high-margin Redirect Shot damage back to ranged attackers (zero bounce loop), and aimed bolt ricochets
- `engine/include/reone/script/executioncontext.h`, `engine/src/libs/game/script/runner.cpp`, `effect.cpp`, `main.cpp`: tag `!isK2Script` and scale K1 Force power `EffectDamage` (`1.30x`) and allied temporary buffs (`2.0x` under Mastery)
- `engine/include/reone/resource/k2merge.h`, `engine/src/libs/resource/k2merge.cpp`, `di/module.cpp`, `chargen.cpp`, `coopprogress.cpp`, `actionbar.cpp`: inject standalone rows `258..268` + K1 icons/strings when `--k2game` is absent
- `engine/include/reone/net/protocol.h`, `coopreplication.cpp`, `scene/graph.cpp`, `creature.h`, `creature.cpp`, `coopfree.cpp`: replicate active form bits in `EntityState::progress`, render `shape=4` concentric foot stance aura + floating switch tag, run host-authoritative enemy form AI, and add `coopsandbox set_form`

## Design & Contracts

- Blaster deflection modifiers: `Soresu +2`, `Shien +2`, `Makashi -2`, `Ataru -2`, `Juyo -2`. Redirect Shot triggers on `kShien`, `kSoresu` with margin `>= 3`, or any saber form with margin `>= 6`, dealing `100%` (Shien) or `75%` (margin) weapon damage back to the shooter cleanly without infinite deflection chains.
- K1-only Potency/Mastery scaling applies strictly when `!ctx.execution.isK2Script` so K2 scripts (`k2:*`) never double-scale.
- `StandaloneFormsTwoDAs` keeps `_services->k2Merge == nullptr` so standalone K1 never misreports K2-merged state while granting `formsDue` progression.
- Enemy Form AI runs on host only (`<= 4.0s` cadence) for in-combat hostile Force users `>= Lv 5` or wielding a lightsaber.

## Acceptance Criteria

- Pure K1 (`no --k2game`) and merged K1+K2 both grant and cast forms `258..268`, display per-form foot stance auras synced across ENet, reflect Redirect Shot damage in Shien, apply Force Potency `+30%` K1 spell damage & Mastery `2x` buff duration, and drive visible enemy form switches in combat.

## Negative & Edge-Case Checks

- Redirected damage never triggers recursive blaster deflection or damages already-dead attackers.
- K2 scripts (`isK2Script == true`) never double-multiply Potency/Mastery damage or buff durations.
- Form foot auras clear immediately on death, clear, or creature removal, and skip GPU buffers under Null-RHI (`isNoGpuMode()`).

## Validation

- Full C++ GTest suite on final staged build (`eab434f0fd2317de5f08320c9b4bbb6e50243023b9f3e4bb0f624c0cedc20ab9`): `4196` tests ran across `620` suites -> `4183 PASSED`, `13` pre-existing skipped, `0 FAILED` (`60749 ms`).
- Focused Wave 1 GTest suite (`C08Test.*:C10HitPhysics.*:K2Forms.*:NetProtocol.*:CoopNet*`): `119 PASSED`, `0 FAILED` (`125 ms`), including blaster deflection form modifiers, Shien Redirect Shot, `!isK2Script` Potency/Mastery K1 scaling, `StandaloneFormsTwoDAs`, `EntityState::progress` 4-bit form nibble round-trip, and Enemy Form AI selection.
- Live 2-client hidden-engine `1280x720` OpenGL verification (`orphan_engine_count: 0`):
  - `standalone_k1_no_k2game`: booted pure K1 server + client without `--k2game`; `set_form` activated `262` on both host and remote client.
  - `stance_auras_and_enet_sync`: ENet replicated `FormDuellistA=264` (Juyo) and `FormDuellistB=260` (Soresu) identically on both clients (`wave1-forms-stance-auras.png`); visual inspection confirmed both duelists stand dead-center inside crisp concentric stance rings after fixing `CoopSession::clientTick`/`present` interpolation-end `restoreTransform` and `> 3 m` teleport snapping.
  - `shien_redirect_shot`: Shien Form (`262`) deflected and redirected blaster fire (`redirect_count: 0 -> 1`, shooter HP `950 -> 949`, `wave1-shien-redirect.png`).
  - `k1_force_potency_cast`: Force Potency (`266`) + K1 Shock (`43`) damaged target (`500 -> 452`).
  - `enemy_form_ai`: `Dark Jedi Apprentice` (`g_darkjedi01`) dynamically entered combat form `260` (Soresu) on the host.
- Recorded sanitized evidence in `validation/2026-12-09-wave1-forms1-phys3.json`.
