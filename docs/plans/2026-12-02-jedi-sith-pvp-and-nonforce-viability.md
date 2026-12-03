# KotOR: Unscripted — Sworn Jedi vs Sith Open-World PvP & Non-Force Combat Viability

**Date:** 2026-12-02  
**Lane:** FULL (`Status: VERIFIED`)  
**Repos:** `kotor-coop-player2` (`self-directed-levelup` @ `7e6f6ca`), `kotor-coop` (`self-directed-build` @ `d752591`)

---

## Required Task Record

```text
Task: Sworn Jedi vs Sith Open-World PvP Rules & Non-Force Combat Viability
Lane: FULL | Status: SPECIFIED -> VERIFIED

BASELINE:
- `kotor-coop-player2` (`self-directed-levelup` @ `7e6f6ca`), `kotor-coop` (`self-directed-build` @ `d752591`).
- `ENGINE_PROCS=0`, `test-install/Override=0`, pre-existing launcher & prior overhaul files preserved.

RECONCILE:
- C++ PvP engine (`include/reone/game/reputes.h`, `src/libs/game/reputes.cpp`, `src/libs/game/coopcommand.cpp`, `src/libs/game/coopfree.cpp`, `test/fixtures/game.h`): `Reputes::getIsEnemy` previously auto-flagged any Light (`>=65`) vs Dark (`<=35`) alignment pair regardless of faction allegiance and allowed unconsented one-sided FFA attacks.
- C++ Blaster Deflection & Non-Force Scaling (`include/reone/game/attack.h`, `src/libs/game/attack.cpp`, `src/libs/game/object/creature.cpp`): `applyBlasterDeflection` deflected all ranged shots uniformly without Disruptor/Sonic/Ion bypass or `SniperShot`/`PowerBlast` feat pressure; pure non-Force heroes (`!ForceSensitive`) lacked extra main-hand attack cadence, scaled DPS/accuracy, and anti-Force saving throw resolve.
- Python MMO Server (`kotor_player2/sandbox.py`, `kotor_player2/sandbox_server.py`, `kotor_player2/factions.py`): Needed retail anti-Force starter gear (`g_w_rptnblstr01`, `g_w_dsrptrfl001`, `g_w_dsrptpstl001`, `g_w_sonicpstl01`, `g_i_frarmbnds05`, grenades), starter martial feats, unified Tech/Force grenade+feat combos + `!tech` active ability, Lv-8 `!spec` unlocks (`!commando`/`!hunter`/`!gunslinger`), and exact PvP order + `!pvp align` parity across C++ sync, HUD, and PvP death attribution.
- Capability-map delta: strengthened Open-World PvP (`PvpOrder` Sworn Jedi vs Sith + opt-in `!pvp align`) and Non-Force Viability (`Tech Combos`, `!tech` Force Ward shatter, Lv-8 `!spec`, undeflectable Disruptor/Sonic & anti-Force saves).

PLAN:
- Lock C++ `PvpOrder` (`None`/`Jedi`/`Sith`), `setAlignPvp`, `canPvpEngage` (Sworn Jedi vs Sith + opt-in alignment PvP + mutual FFA), `Attack`/`UseFeat`/`UsePower` rejection, and `coopsandbox pvp order|align` console commands.
- Lock C++ `isUndeflectableRangedAttack`, `rangedDeflectionPenalty`, `isPureNonForceHero` combat scaling (`+1` extra main-hand attack at Lv >= 6, `+2 + min(4, lvl/5)` attack, `+3 + lvl/2` damage), and Force-save resolve (`+4 + lvl/4`) without altering existing creature unit fixtures.
- Lock Python `SANDBOX_CLASSES`/`STARTER_KITS` upgrades, `NONFORCE_STARTER_FEATS`, `_pvp_order_of` & `_is_pvp_pair_hostile`, `!pvp align` + UI labels, grenade/feat Tech Combos, `!tech`, and Lv-8 `!spec`.
- Negative checks: unaffiliated Light/Dark players stay safe in PvE until `!pvp align`; unflagged FFA players cannot be ganked; `!tech` rejects Force users and enforces 25s cooldown; `!spec` rejects < Lv 8.

IMPLEMENT:
- C++ (`kotor-coop-player2`):
  - `include/reone/game/reputes.h`, `src/libs/game/reputes.cpp`, `test/fixtures/game.h`: `PvpOrder`, `setPvpOrder`, `pvpOrderOf`, `setAlignPvp`, `isAlignPvp`, `canPvpEngage`, `getIsEnemy`, cleanup on `replace`/`setPvpGuest(false)`.
  - `src/libs/game/coopcommand.cpp`: hostile `Attack`/`UseFeat`/`UsePower` gated on `reputes.canPvpEngage(*actor, *creature)`.
  - `src/libs/game/coopfree.cpp`: `coopsandbox pvp order` & `pvp align` handlers + `order`/`align_pvp` in `pvp status`.
  - `include/reone/game/attack.h`, `src/libs/game/attack.cpp`, `src/libs/game/object/creature.cpp`: Disruptor/Sonic/Ion undeflectable weapons, `SniperShot`/`PowerBlast` bypass, `RapidShot`/repeater `-6` deflection penalty, `isPureNonForceHero()` extra attack/offense scaling and Force-save bonus.
  - `test/game/coopnet.cpp`, `test/game/action.cpp`: updated PvP GTests and added `BlasterDeflection.disruptor_sonic_and_sniper_powerblast_bypass_lightsaber_deflection`.
- Python (`kotor-coop`):
  - `kotor_player2/sandbox.py`: updated `soldier`, `scoundrel`, `scout` starter weapons, grenades (`g_w_*`), and feats.
  - `kotor_player2/sandbox_server.py`: upgraded `STARTER_KITS`, added `NONFORCE_STARTER_FEATS`, `NONFORCE_SPECIALIZATIONS`, `TECH_PRIMER_SPELLS`/`TECH_DETONATOR_SPELLS`/`TECH_PRIMER_FEATS`/`TECH_DETONATOR_FEATS`, `_pvp_order_of`, `_is_pvp_pair_hostile`, `_sync_guest_party_and_pvp` (`pvp order`/`pvp align`) + immediate trial/leave sync, `!pvp align` + UI menus + HUD `pv_ids` + kill attribution, `record_combat_feat`, `_poll_force_combos` (`use_feat`), `_handle_tech_command` (`!tech`), and `_handle_nonforce_spec_command` (`!spec`/`!commando`/`!hunter`/`!gunslinger`).
  - `tests/test_sandbox_server.py`, `tools/mmo_systematic_overhaul_harness.py`: updated alignment PvP & bounty tests and added Tech/Spec & live open-world PvP + `!tech` Ward-shatter checks.
- Staged binaries into `kotor-coop/play/fork/` (`engine.exe` + `shaderpack.erf`, sha256 `c80b1554fce0a81ed5037f4e89fc4018f69430947982fa8aa73aa3e5d7c99d4b`), keeping `play/host` & `play/join` (`Play-KotOR-Coop.cmd`) untouched.

VALIDATE:
- C++ Release Build (`build_cpp.cmd`, targets `create_shaderpack`, `engine`, `tests`): PASSED (114/114 targets, exit 0).
- C++ Filtered GTests (`tests.exe --gtest_filter="*Dedicated*:*Coop*:*Protocol*:*Roundtrip*:*NetCoverage*:*Chat*:*StepF*:*Tactical*:*Shader*:*Graphics*:*BlasterDeflection*"`): PASSED (410/410 tests across 73 suites, 8789 ms, exit 0).
- Fork Staging & Preflight (`stage_engine.py` + `preflight.check_engine_integrity`): PASSED (`status: "pass"`, sha256 `c80b1554fce0a81ed5037f4e89fc4018f69430947982fa8aa73aa3e5d7c99d4b`).
- Python Test Suite (`NO_PROXY=127.0.0.1,localhost pytest kotor-coop/tests/test_sandbox_server.py kotor-coop/tests/test_custom_character_and_flashpoint.py kotor-coop/tests/test_factions.py kotor-coop/tests/test_sandbox.py kotor-coop/tests/test_window.py kotor-coop/tests/test_launcher_server.py -v`): PASSED (38/38 passed in 31.54s, exit 0).
- Live Multi-Shard Harness (`NO_PROXY=127.0.0.1,localhost python kotor-coop/tools/mmo_systematic_overhaul_harness.py`): PASSED (`ALL_PASSED=True (21/21)`, exit 0), verified `fp_nonforce_tech_shattered_ward`, `open_world_pvp_order_and_optin_verified`, and visual inspection of 3 rendered 1920x1080 PNG captures (`mmo-hub-terminals-and-hud.png`, `mmo-remote-modmenu-shuttle.png`, `mmo-raid-hud-primer-and-custom-boss.png`).
- Runtime Hygiene: `ENGINE_PROCS=0`, `OVERRIDE_FILES=0`.

REVIEW:
- Sworn Jedi vs Sith open-world war enforced at both C++ (`Reputes::canPvpEngage` + `CoopCommand`) and Python server HUD/reward layers -> done (evidenced).
- Unaffiliated Light/Dark players protected from open-world ganking until `!pvp align on`, and FFA requires mutual flags -> done (evidenced).
- Non-Force classes (`soldier`, `scout`, `scoundrel`) viable via undeflectable/anti-deflection combat mechanics, extra attack scaling, Force-save resolve, upgraded retail kits/feats, Tech Combos + `!tech` Ward shatter, and Lv-8 `!spec` unlocks -> done (evidenced).

CLOSE:
- All acceptance criteria passed with zero skipped assertions and clean process/Override state.
- Suggested commit title (when ready to commit): `feat(mmo): sworn Jedi vs Sith open-world PvP, opt-in alignment PvP, and non-Force combat viability`

AAR:
- Triggers: Initial C++ build had `enum class PvpOrder` nested inside `IReputes`; initial Python HTTP test run hit local proxy HTTP 400 until `NO_PROXY=127.0.0.1,localhost` was set.
- Sustain: Verifying retail KotOR UTI resrefs and `spells.2da` IDs against chitin.key up front eliminated guesswork on starter kits, Tech Combo IDs, and specialization gear; scoping `isPureNonForceHero()` cleanly preserved all existing `BlasterDeflection` GTests.
- Improve approach: Run local HTTP pytest invocations with `NO_PROXY=127.0.0.1,localhost` by default alongside live harnesses on proxy-configured Windows hosts.
- Improve tools: No tool changes needed; CMake, GTest, pytest, and headless OpenGL FBO capture all operated reliably.
- Highest-risk evidenced weakness: None unresolved (`canPvpEngage` C++/Python parity and non-Force Ward shatter verified end-to-end across GTest, pytest, and 3-shard live `engine.exe`).
```
