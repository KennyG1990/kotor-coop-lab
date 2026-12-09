---
id: FORCE-1
title: Star Wars d20 Force Powers (Tutaminis, Force Pull, Force Repulse, Force Step, Battle Strike) & Lv 25-50 Capstones
repo: kotor-unscripted
milestone: v0.9.0-physics-combat
status: Done
labels: enhancement, combat, force-powers, lv50, spec-sheet, repo:kotor-unscripted
source_ref: kotor-coop/engine/{include/reone/{game/{coopsession.h,d20/tacticalabilities.h,object/creature.h},net/protocol.h},src/libs/{game/{d20/tacticalabilities.cpp,action/castspellatobject.cpp,combatfeedback.cpp,coopfree.cpp,coopprogress.cpp,coopsession.cpp,effect/damage.cpp,gui/chargen.cpp,object/creature.cpp},net/protocol.cpp,resource/k2merge.cpp},test/{game/{c10movement.cpp,coopnet.cpp,k2prestige.cpp},net/{protocol.cpp,roundtrip.cpp}}}
commits: Wave 2 (COMBAT-1 + FORCE-1) on main
validation: Full GTest 4198 passed / 13 pre-existing skipped / 0 failed (622 suites, 50656 ms); focused 65/65 passed (6 ms); 7/7 live hidden-engine 2-client OpenGL checks green (orphan_engine_count=0); wave2-force-repulse-tactical.png and wave2-force-lightsabers-orbit.png visually verified.
---

# [FORCE-1] Star Wars d20 Force Powers (Tutaminis, Force Pull, Force Repulse, Force Step, Battle Strike) & Lv 25-50 Capstones

## Problem

KotOR I+II share a flat sub-Lv-20 Force power list (`spells.2da`) with zero signature endgame unlocks between Lv 25 and the merged Lv 50 cap and no reactive defense/positioning powers like tabletop *Tutaminis*, *Move Object / Pull*, or *Force Phase*.

## Scope & Target Functions

- `engine/src/libs/resource/k2merge.cpp` & `k2merge.h`: inject runtime `spells.2da` rows + talk-table strings for **Tutaminis (Negate Energy)**, **Force Pull**, **Force Repulse**, **Force Step**, **Battle Strike**, and Lv 25-50 capstones (**Force Lightsabers** orbiting blades, **Dark Regenerate**, **Void Drain**)
- `engine/src/libs/game/object/creature.cpp`, `attack.cpp`, `castspellatobject.cpp`: host-authoritative execution, FP spending, cooldown tracking, Tutaminis absorption-to-FP refund, Pull/Repulse integration with `PHYS-3` knockback/wall-slam, walkmesh-safe `7m` Force Step dash, and orbiting Force Lightsabers visual/combat ticks

## Design & Contracts

- Force Pull pulls non-boss foes toward the caster along valid walkmesh triangles; raid bosses resist relocation and instead take threat + brief stagger.
- `Tutaminis` mitigates incoming Energy/Force hits for `4s` and restores a bounded share of absorbed damage into Force Points (`max 1x pool cap`, zero infinite self-heal loops).
- Lv 25-50 capstones (`Force Lightsabers` at Lv 30, `Dark Regenerate` at Lv 38 dark, `Void Drain` at Lv 45) gate behind actual merged Lv 25+ Force progression.

## Acceptance Criteria

- Characters unlock and cast the curated SW d20 Force powers and Lv 25-50 capstones in both K1 and merged K1+K2 Free Mode with replicated VFX, combat log attribution, and balanced boss behavior.

## Negative & Edge-Case Checks

- `Force Pull` and `Force Step` strictly refuse targets behind closed doors or off walkmesh triangles.
- `Force Lightsabers` terminate cleanly on caster death, stun, or module change and cap active orbiting blades per caster (`<= 3`).

## Validation

- Full C++ GTest suite on final staged build (`da378d9c285fecff968d4d86270d4b8b9719a984a58c7698c35fd7659284c952`): `4211` tests ran across `622` suites -> `4198 PASSED`, `13` pre-existing skipped, `0 FAILED` (`50656 ms`).
- Focused Wave 2 GTest suite (`K2Forms.*:Wave2Abilities.*:C10Wave2Physics.*:TacticalBrain.*:NetProtocol.*:CoopNet.*:NetCoverage*`): `65 PASSED`, `0 FAILED` (`6 ms`), verifying `Tutaminis` absorption/FP budget caps, `Force Pull`/`Force Step` off-walkmesh & closed-door rejections, `Force Repulse` wall-slam physics, `Dark Regenerate` single cheat-death vs `DeathEffect`, `Void Drain` HP/FP transfer, and `EventKind::ForceBlades` (`<= 3` blades + death/stun cleanup) ENet serialization.
- Live 2-client hidden-engine `1280x720` OpenGL verification (`orphan_engine_count: 0`, `tar_m03aa`):
  - `unlock_and_alignment_gate`: Lv 45 Dark (`goodEvil=20`) unlocked rows `300..311`; Lv 45 Light (`goodEvil=80`) blocked from `Dark Regenerate` (`310`, `light_has_310: false`, `light_dr_active: false`).
  - `tactical_roll_and_force_step`: `Force Step` dashed `7.0m` onto clear walkmesh and strictly refused wall-blocked paths (`wall_step_refused: true`, zero FP spent).
  - `taunt_boss_dr_and_force_pull`: `Force Pull` (`305`) relocated non-boss `500` HP trooper `4.5m` (`500 -> 445` HP) while `raid_boss` resisted relocation (`boss_moved: 0.0`).
  - `tutaminis_blaster_fp_refund`: active `Tutaminis` (`304`) absorbed incoming blaster damage and refunded bounded FP (`505 -> 507`).
  - `force_repulse_and_void_drain`: `Force Repulse` (`306`) blasted target `5.5m` (`wave2-force-repulse-tactical.png`); `Void Drain` (`311`) drained HP and healed caster (`1400 -> 1514`).
  - `force_lightsabers_sync_and_dark_regenerate`: `Force Lightsabers` (`309`) synced `3` orbiting blades on host & remote client (`wave2-force-lightsabers-orbit.png`); `Dark Regenerate` (`310`) triggered once (`cheat_death_hp: 500`), then second lethal strike killed cleanly with `active_blades == 0` on both peers.
- Recorded sanitized evidence in `validation/2026-12-09-wave2-combat1-force1.json`.
