# KotOR: Unscripted — Synchronized Lightsaber Effects, Low-Latency Netcode, Walkmesh Clearance & Contested MMO Gameplay

**Date:** 2026-12-02
**Lane:** FULL (`VERIFIED`)
**Repos:** `kotor-coop-player2` (`self-directed-levelup`), `kotor-coop` (`self-directed-build`)

---

## 1. `[REPRODUCED]` Root Causes Fixed
1. **Unlit / Desynced Client Lightsabers & Missing Combat Clash/Throw Effects:**
   - `CoopReplication::capture` and `CoopReplication::apply` never replicated lightsaber blade ignition state (`kProgressSaberPowered`) or replica combat guard pose (`setReplicaCombatActive`), causing equipped sabers on clients to remain `"off"` (`blade` scaled to `0`) even in active combat.
   - `Creature::setLightsabersPowered` dropped `_lightsabersPowered` state when `_sceneNode` was null, `hitvisuals::presentAttack` returned early on `!landed` so parried blows threw zero clash sparks (`kSparksMelee` `4004`), 3D melee/parry/clash sounds were host-only (`EventKind::CombatHit`), and `LightsaberThrowEffect` rendered zero flying boomerang lightsaber model (`EventKind::SaberThrow`).
2. **Wall-Clipping Spawns & Moves:**
   - `Area::landObject` only probed `(x, y)` and 4 cardinal points at `1.0m` with zero radial wall-clearance checks, and callers in `coopfree.cpp` (`hostSpawnGuest`, `coopsandbox spawn|move|revive`) ignored `false` returns, leaving players/NPCs embedded in slanted walls. Added `Area::findSafeWalkmeshPoint`, `Area::snapObjectToWalkmeshSafe`, and `coopsandbox safe_point`.
3. **Micro-Stutter, Jitter Lag & Swings Cancelled by Input:**
   - `CoopSession` held `kMinDelayTicks = 2`, froze replicas for an entire tick during buffer `advance == 0` catch-up, clamped local prediction without checking `testWalk`, snapped `setAnimationTime` on every tick delta, steered at `20 Hz`, and `coopcommand.cpp` cancelled active combat rounds instead of queueing abilities near swing completion. Tuned `kMinDelayTicks = 1`, added velocity dead-reckoning on `advance == 0` ticks, `1/60s` steering, smooth `> 0.18f` animation phase resync, and bounded `UsePower` queuing.
4. **HDR / Bloom IEEE-754 `NaN`/`Inf` Dark Square Shader Defect (`645x646` Bloom Mip Block):**
   - GPU SFU `normalize()` accuracy causes `dot(N, V)` / `dot(H, V)` to slightly exceed `1.0f`, producing negative bases in unguarded `pow(1.0 - dot, exp)` calls (notably `pow(1.0 - NdotV, 3.2)` in `glsl/f_rtr_opaqmodel.glsl`) and `asin(d.y)` in `glsl/i_envmap.glsl`, while bright additive sparks (`glow^4 > 65504`) in `glsl/f_oit_particles.glsl` overflowed `RGBA16F` to `+Inf`, causing `+Inf / +Inf = NaN` in Karis Bloom (`glsl/f_pp_bloompass.glsl`) that expanded across the 6-level Bloom mip pyramid (`20x11` texels at `1280x720`, ~64x65 px per texel).
   - Clamped `1.0 - dot` to `[0.0, 1.0]`, guarded `asin(clamp(d.y, -1.0, 1.0))` and `cross()` poles, capped additive particle `glow` to `12.0` prior to `glow^4`, added finite `isnan`/`isinf`/`clamp(..., 0.0, 60000.0)` HDR sanitization across opaque/OIT/bloom/exposure/tonemap/TAA shaders, and included `create_shaderpack` in release builds so `shaderpack.erf` always stays synchronized.

## 2. MMO Gameplay Systems Implemented
1. **Contested Rakatan Holocron Relic Rift (`!rift`, `!claim`):**
   - Spawns an open-walkmesh Relic Placeable (`coopsandbox safe_point`) guarded by blaster-wielding Sentinels (`320 HP`, triggering live saber blaster deflection) and lit by pulsing Force VFX.
   - Claiming grants a carrier aura + escort objective; drops on PvP death; awards `+50%` party XP/credits + `Mantle of the Force` cache on `45s` capture.
2. **Cross-Player Force Resonance Combos (`Primer -> Detonator`):**
   - Priming a target (`Stasis`, `Force Push`, `Wound`, `Whirlwind` within `5.0s`) allows a different party member to detonate with `Throw Lightsaber` or `Force Lightning/Storm` for `[FORCE COMBO: SHATTERPOINT!]` / `[FORCE COMBO: TEMPEST CHAIN!]`. Fixed `_poll_force_combos` in `kotor_player2/sandbox_server.py` to match C++ snake_case `cast_spell_at_object` / `use_talent_on_object` actions.
3. **Raid Boss Force Ward & Blaster Crossfire Phase:**
   - At `<= 75%` HP Bosses raise an armored Force Ward (`80%` damage mitigation) and summon 2 East-flank ranged blaster guards until players shatter it with a 2-player Force Combo (`[WARD SHATTERED!]`).

## 3. Verified Acceptance Results & Negative Checks
- **C++ Build & Shaderpack:** `cmake --build ... --config Release --target create_shaderpack engine tests -j 8` exited `0`; `engine.exe` (`sha256: 56f20ddf4aa08bd7ba53011b2b576379d3516a1980ff6322bf2e7689e810129d`) and `shaderpack.erf` (`sha256: b156d460a5bfed19b4e7ebb35ad43e36cb080ebd5404a39bea8cbd457c83bc57e`) verified matching across `play/fork/{,host,join}`.
- **C++ Unit & Negative Tests:** `tests.exe --gtest_filter="*Dedicated*:*Coop*:*Protocol*:*Roundtrip*:*StepF*:*Tactical*:*GateG1*:*Creature*:*BlasterDeflection*:*c08b*:*Shader*:*Preset*" --gtest_brief=1` -> `442 / 442 passed` (including negative invalid-flag / malformed packet rejections and `Area::findSafeWalkmeshPoint`).
- **Python Unit & Negative Tests:** `pytest tests/test_sandbox_server.py -v` -> `14 / 14 passed` (including self-combo & opposing-faction combo rejections, sanctuary attack block, friendly-fire lock, and chat wraparound).
- **Live 1-Server 4-Client Showcase (`tools/mmo_live_gameplay_showcase_harness.py`):** `4 / 4 passed` (`force_combos: 2`, `wards_shattered: 1`, `ward_active: false`, `carrier: "AriaVanguard"`, all 4 creatures `saber_powered == true` & `blade_anim == "powerup"` & `wall_clearance == 2.0m`, `sceneSnapshotsDropped == 0`, `ENGINE_PROCS == 0`).
- **900-Frame Artifact Gate & Director Trailer:** `6 / 6` `1080p@24fps` MP4s scanned (`900 / 900` frames, `0` box/NaN hits); Director `qc_film` passed (`ok: true`, `56.25s`, `1920x1080`, `24.0 fps`, `mean_db: -18.2`, `max_db: -2.9`, `clipping: false`, `black_spans: []`, `mid_shot_cuts: []`, `issues: []`, `spent_usd: 0.0`).
