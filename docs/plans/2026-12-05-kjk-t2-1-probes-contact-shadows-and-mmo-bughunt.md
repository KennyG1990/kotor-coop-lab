# Task Record: KJK-T2-1A (6-Dir Light Probes), KJK-T2-1B (Capsule Contact Shadows) & MMO Bug Hunt

```text
Task: Implement KJK-T2-1A & KJK-T2-1B in kotor-coop-player2 + MMO server/client bug hunt in kotor-coop
Lane: FULL | Status: SPECIFIED -> VERIFIED Locally (Outbound GitHub Push Blocked by Sandbox TLS/Keyring)

BASELINE:
- kotor-coop-player2 (self-directed-levelup): 29eaea7 (clean)
- kotor-coop (self-directed-build): d22738b | preserved pre-existing dirty validation/2026-12-03-dedicated-host-stealth-cross-epoch-mux-and-packaging.json untouched
- Sandbox outbound GitHub push/sync blocked (invalid keyring gh token + SEC_E_UNTRUSTED_ROOT)

RECONCILE:
- Audited include/reone/graphics/{uniforms.h,material.h,options.h,dxtutil.h}, src/libs/scene/{graph.cpp,node/model.cpp,node/mesh.cpp,render/pass/retro.cpp}, glsl/{u_locals.glsl,u_globals.glsl,f_rtr_opaqmodel.glsl}.
- Verified DXT decompressDXT1/5 outputs packed ((r<<24)|(g<<16)|(b<<8)|a) and LocalUniforms static_assert layout ends at 448 -> uLightProbe[6] sits cleanly at 464.
- Verified play/fork keeps engine.exe + shaderpack.erf in 3 places: play/fork/, play/fork/host/, play/fork/join/.
- Audited MMO modules (mmo_comlink.py, mmo_economy.py, mmo_social.py, sandbox_server.py) and reproduced 4 real bugs:
  - MMO-BUG-1: Comlink Kolto row mislabeled "(Free)" while charging 200 cr; shop tiers sliced items[:4] making item #5 unreachable; sell page didn't clamp after selling final item on page N>0.
  - MMO-BUG-2: Partial take_item removal in sell_item & bank_deposit dropped removed items without refund.
  - MMO-BUG-3: GuildManager invites stored only in memory (not shared across shards), lock dropped between _load/_save, and MAX_GUILD_MEMBERS wasn't enforced in accept().
  - MMO-BUG-4: _buy_kolto_crystal used `credits or server_credits` truthiness bypass when live wallet was 0, and granted K1 crystal g_w_sbrcrstl01 in K2 zones.

PLAN:
- Implement KJK-T2-1A & KJK-T2-1B C++ + GLSL + C++ unit tests; build with --parallel 8; run full tests.exe; stage binaries + shaderpack.erf in all 3 play/fork paths; run live A/B visual capture & inspect PNGs.
- Fix MMO-BUG-1..4; add tests/test_mmo_bugfixes.py + live Dedicated Server + MMO Client check; update KJK-T2-1A/1B specs + add MMO-BUG-1..4 specs; update test_spec_sheets.py; run full pytest + PS dry-run; commit cleanly.

IMPLEMENT:
- kotor-coop-player2@7a6f369 (self-directed-levelup, 19 files): options/presets/usersettings, LocalUniforms::lightProbe[6], GlobalUniforms::contactShadowParams + contactShadowCapsules[24], DecodedTextureRGB + LightProbeGrid + buildContactShadowCapsule, SceneGraph::updateLightProbes + updateContactShadows, RetroRenderPass bindings, evalLightProbe + evalContactShadow in f_rtr_opaqmodel.glsl, test/scene/lightprobes.cpp.
- kotor-coop (self-directed-build): fixed mmo_comlink.py, mmo_economy.py, mmo_social.py, sandbox_server.py; added tests/test_mmo_bugfixes.py; updated test_spec_sheets.py, kjk-t2-1a/1b specs; added docs/specs/mmo-bug-1..4.md.

VALIDATE:
- C++ build (`create_shaderpack engine tests --parallel 8`) -> exit 0
- C++ full suite (`tests.exe --gmock_verbose=error`) -> 4102 passed, 13 pre-existing skipped, 0 failed (78.1s)
- Live hidden-engine A/B PNGs (`tar_m03ae`, visually inspected):
  - baseline [30.76,35.10,31.37] -> probes-only [29.98,34.45,31.07] (mean_diff=0.8476, max=227)
  - probes-only [29.98,34.45,31.07] -> probes+contact [29.95,34.43,31.05] (mean_diff=0.4532, max=196)
  - Soft contact AO grounds feet/belly/NPCs cleanly; zero NaN or black blowout; orphan_engine_count=0.
- Live MMO Dedicated Server + Client check (`tar_m02aa`, combined K2-in-K1): k2_merged=True, 0-cr Kolto refused fail-closed, Comlink T1 page 2 belt1 + buy + bank deposit/withdraw + sell + 200-cr Kolto + guild create passed; orphan_engine_count=0.
- PS 5.1 sync_github_projects.ps1 -DryRun -> exit 0 (41 atomic spec sheets validated)
- Full Python suite (`python -m pytest tests -q` with NO_PROXY=127.0.0.1,localhost) -> 2002 passed, 0 failed (265.70s)

REVIEW:
- KJK-T2-1A & KJK-T2-1B -> done (evidenced by C++ tests + visually inspected A/B frames)
- MMO-BUG-1..4 -> done (evidenced by unit + negative + live client/server tests)
- 41 atomic spec sheets -> done (PS dry-run + pytest green)
- Untouched baseline `validation/2026-12-03-dedicated-host-stealth-cross-epoch-mux-and-packaging.json` preserved.

CLOSE:
- Push both branches & run `tools/push_and_sync_github.ps1` from authenticated host shell.
- Suggested commit title (kotor-coop): `fix(mmo,docs): fix 4 MMO economy/comlink/guild/kolto bugs & complete KJK-T2-1A/1B specs`

AAR:
- Triggers: (1) initial test_mmo_bug_4 defaulted SandboxServerConfig galaxy_mode='k1', causing '401dxn' zone normalization fallback to K1; fixed test fixture.
- Sustain: checking dxtutil.cpp packRGBA byte order before coding decodeTextureRGB avoided a subtle R/B channel swap bug on DXT lightmaps; visually inspecting all 3 PNGs confirmed subtle grounding and zero blowout.
- Improve approach: inspect SandboxServerConfig.clean() normalization defaults whenever authoring multi-epoch unit tests.
- Improve tools: generalize count assertions in test_spec_sheets.py dynamically against actual file count so new atomic spec sheets integrate smoothly.
- Highest-risk evidenced weakness: out-of-band push/Projects sync remains host-dependent inside TLS-proxied sandbox; mitigated cleanly via self-verifying local push_and_sync_github.ps1. No evidenced runtime risk delta.
```
