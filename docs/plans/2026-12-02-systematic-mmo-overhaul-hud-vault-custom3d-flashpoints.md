# KotOR: Unscripted — Systematic 3-Pass MMO Overhaul (HUD, Vault, Routing, Custom 3D & Flashpoints)

**Date:** 2026-12-02  
**Lane:** FULL (`Status: VERIFIED`)  
**Repos:** `kotor-coop-player2` (`self-directed-levelup` @ `7e6f6ca`), `kotor-coop` (`self-directed-build` @ `d752591`)

---

## BASELINE & CONSTRAINTS
- `kotor-coop` (`self-directed-build` @ `d752591`) and `kotor-coop-player2` (`self-directed-levelup` @ `7e6f6ca`), preserving all pre-existing uncommitted files (`launcher_app.py`, `launcher_ui.html`, `tests/test_launcher_server.py`, and prior wave docs/validation artifacts).
- Running engine processes at baseline: `ENGINE_PROCS = 0`.
- **Safety & Isolation:**
  - Zero unauthorized spend: Meshy paid API endpoints remain gated behind explicit `--confirm-spend`; automated testing uses a $0.00 headless Blender 5.0 procedural custom character pipeline.
  - Preserve `Play-KotOR-Coop.cmd` (`play/host`, `play/join`) and `test-install/` cleanly; stage automated custom overrides into isolated temporary runtimes only (`visible=False`, ephemeral UDP ports `!= 27015`, `REONE_COOP_LOOPBACK='1'`).
  - No unauthorized Git commits/pushes/resets.

---

## PLAN & ACCEPTANCE CONTRACT

### In-Scope Subsystems
1. **Pass 2A — Firewall-Safe Contiguous Shard Ports & Single-Port UDP Mux (`kotor_player2/sandbox_cluster.py`, `sandbox_server.py`):**
   - Contiguous port span allocation (`port + 1 .. port + shard_port_span - 1`) in `SandboxClusterCoordinator._allocate_shard_port`.
   - `ClusterUdpMux` non-blocking UDP session router for single-port tunnel hosting (`single_port_mux=True`) with `reserve_transfer`.
2. **Pass 2B — Server-Authoritative Character Vault & Anti-Hijack (`coopsession.h`, `coopfree.cpp`, `sandbox_server.py`):**
   - Extend `kRejoinTokenLifetimeSeconds` (`365d`), add `_authoritativeVault` + `sanitizeNewDedicatedGuest`, refuse impostor name hijacks with `RejectReason::Declined`, add `coopsandbox vault_mode|vault_export|vault_import`, and persist authoritative `owner_token` + `vault_b64` inside `players.json`.
3. **Pass 1A — Native SWTOR-Style Raid, Force Ward, 3D Primer & Party HUD (`hud.h`, `hud.cpp`, `hudcoop.cpp`, `protocol.h`, `protocol.cpp`):**
   - `NoticeKind::MmoHudState = 11` (`kMaxStructuredNoticeBytes = 2048` for `>= CreatureBark`), `coopsandbox mmo_hud_to` & `inspect_hud`.
   - Top-center Raid Boss HP + glowing Force Ward shield bar, top-left Sanctuary & Objective tracker, 3D world-projected Force Primer countdown pills (`[PRIMER: ... - DETONATE!]`), `[PVP]` / `[PARTY]` / `[HOLOCRON CARRIER]` badges, and cobalt-blue Force Point bars on Co-Op portraits.
4. **Pass 1B — Clickable Diegetic 3D Terminals, Remote `ModMenuScreen` & `!` Chat Separation (`coopchat.h`, `coopchat.cpp`, `coopchatsession.cpp`, `coopfree.cpp`, `coopsession.cpp`, `sandbox_server.py`):**
   - Separate `kCommandMessagesPerWindow = 25` rate limiter for `!` commands and silent `!_menu` relay; remote `NoticeKind::RemoteModMenu = 10`.
   - Clickable 3D Hub Terminals (`mmo_shuttle_term`, `mmo_kolto_tank`, `mmo_ops_board`), dynamic `mmo_rift_holo` pedestal, friendly player click social menu, and dynamic `mmo_*` placeable replication (`kFieldLook`).
5. **Pass 3A — Custom 3D Character / Raid Boss Pipeline (`types.h`, `glsl/u_bones.glsl`, `kotor_player2/custom_character.py`, `tools/custom_character_pipeline.py`):**
   - Raise `kMaxBones` / `MAX_BONES` from `24` to `64`.
   - Headless Blender 5.0 procedural 3D character `.glb` generator + `PyKotor` & `scipy.spatial.cKDTree` bone-weight transfer onto `n_darthrevan` (`s_male02` supermodel) compiling `.mdl`, `.mdx`, 32-bit `.tga`, `appearance.2da`, and `n_rakatboss.utc`.
6. **Pass 3B — Multi-Stage Co-Op Flashpoint Dungeon (`kotor_player2/flashpoint.py`, `sandbox_cluster.py`, `sandbox_server.py`):**
   - Instanced `fp_enclave` shard (`danm13`, `flashpoint_mode=True`) with 3 tactical stages: (1) Perimeter Breach & Volatile Minefield slicing, (2) Turret/Droid Console flip (`coopsandbox set_faction`), and (3) Custom 3D Raid Boss `Archon Vaelor` (`n_rakatboss`) with Force Ward + Vault unique rewards.

### Required Validation & Negative Checks
1. **C++ Build & GTests:** Clean Release build of `create_shaderpack`, `engine`, `tests` + staging; `tests.exe` passes `*Dedicated*:*Coop*:*Protocol*:*Roundtrip*:*NetCoverage*:*Chat*:*StepF*:*Tactical*:*Shader*:*Graphics*` including negative packet bounds, rate-limit, and vault anti-cheat/anti-hijack checks.
2. **Python PyTests:** `tests/test_sandbox_server.py`, `tests/test_custom_character_and_flashpoint.py`, `tests/test_factions.py`, `tests/test_sandbox.py`, `tests/test_window.py` — including `ClusterUdpMux`, `ModMenuSpec` limits, Flashpoint progression, procedural 3D conversion, and Meshy spend-gate rejection.
3. **Live Multi-Shard Hidden-Engine Harness (`tools/mmo_systematic_overhaul_harness.py`):** End-to-end verification + 3 visually inspected PNG screenshots (`mmo-hub-terminals-and-hud.png`, `mmo-remote-modmenu-shuttle.png`, `mmo-raid-hud-primer-and-custom-boss.png`) with `ENGINE_PROCS == 0` at exit and zero machine path leaks in saved reports.


---

## FULL-LANE TASK RECORD (CLOSE & AAR)

```text
Task: KotOR Unscripted — Systematic 3-Pass MMO Overhaul (HUD, Vault, Routing, Custom 3D & Flashpoints)
Lane: FULL | Status: SPECIFIED -> VERIFIED

BASELINE:
  kotor-coop-player2@7e6f6ca / kotor-coop@d752591 | ENGINE_PROCS=0 | pre-existing launcher WIP preserved |
  isolated test runtime directories only (never touching test-install/ or Play-KotOR-Coop.cmd).

RECONCILE:
  Audited cluster port allocation (sandbox_cluster.py), client/host authentication & guest clamping
  (coopsession.h, coopfree.cpp, sandbox_server.py), HUD rendering & notice transport (hud.cpp, hudcoop.cpp,
  coopflows.cpp, protocol.cpp), placeable selection & command chat limits (placeable.h/.cpp, module.cpp,
  coopchatsession.cpp), skin mesh shader bone limit & MDL/MDX binary writers (types.h, u_bones.glsl,
  mdlmdxreader.cpp, PyKotor io_mdl.py), and 3-stage Flashpoint scripting (flashpoint.py).
  Capabilities added to engine fork + MMO sandbox layer; no duplicate parallel subsystems created.

PLAN:
  Scoped to 6 cohesive passes: (2A) contiguous shard ports & ClusterUdpMux, (2B) server-authoritative
  character vault & anti-hijack, (1A) SWTOR-style Raid/Ward/Sanctuary/Primer/FP HUD overlays, (1B) clickable
  3D hub/flashpoint terminals + RemoteModMenu + command chat separation, (3A) 64-bone skin limit + $0.00
  Blender 5.0 -> PyKotor cKDTree custom character pipeline (Meshy hard-gated by --confirm-spend), and
  (3B) 3-stage fp_enclave Flashpoint dungeon on danm13.

IMPLEMENT:
  - kotor-coop-player2 C++ & GLSL:
    - kMaxBones/MAX_BONES raised 24->64 (include/reone/graphics/types.h, u_bones.glsl); shaderpack rebuilt.
    - NoticeKind::RemoteModMenu (10) & MmoHudState (11) with kMaxStructuredNoticeBytes=2048 in coopflows.cpp.
    - Separate command chat bucket (kCommandMessagesPerWindow=25), !_menu routing (coopchatsession.cpp,
      coopsession.cpp), and dynamic mmo_* placeable replication (coopfree.cpp).
    - Authoritative guest vault mode, rejoin token lifetime extension, impostor RejectReason::Declined, and
      coopsandbox vault_mode|vault_export|vault_import|spawn_placeable|interact_poll|send_menu|mmo_hud_to|inspect_hud.
    - Native SWTOR-style HUD overlays (hudcoop.cpp): Raid Boss HP + glowing cyan Force Ward, Sanctuary/Objective
      cards, 3D Force Primer bars, [PARTY]/[PVP]/[HOLOCRON CARRIER] tags, and 4px cobalt FP bars under portraits.
    - Staged Release engine.exe + shaderpack.erf into kotor-coop/play/fork/ (preflight PASS).
  - kotor-coop Python & Tools:
    - sandbox.py + sandbox_cluster.py: fp_enclave (danm13), ClusterUdpMux, contiguous _allocate_shard_port,
      pre-redirect sync_vault_snapshots/import_player_vault.
    - custom_character.py + tools/custom_character_pipeline.py: Blender 5.0 procedural Archon Vaelor mesh +
      PyKotor/cKDTree weight transfer + _ReoneSafeMDLBinaryWriter fixing trimesh indices_offsets/indices_counts
      and skin bonemap/qbones/tbones binary offsets + Meshy --confirm-spend gate.
    - flashpoint.py + sandbox_server.py: 3-stage FlashpointEncounterManager (term_positions tracking, ASCII
      <=38-char HUD strings, no invalid set_name calls), remote menu handlers, and distance-gated boss HUD.
    - tools/mmo_systematic_overhaul_harness.py: 16-check multi-shard harness + _launch_client_with_retry +
      _open_terminal_menu unpause/click-retry + exact term_positions proximity.

VALIDATE:
  - C++ Release Build & Preflight Staging: PASS (engine_sha256 e66669ab995da3510d53d3475d0a9c34f5a25879bc2950b836457334ee6e48cd)
  - C++ GTests (tests.exe *Dedicated*:*Coop*:*Protocol*:*Roundtrip*:*NetCoverage*:*Chat*:*StepF*:*Tactical*:*Shader*:*Graphics*):
    406/406 PASSED (exit 0)
  - Python PyTests (tests/test_sandbox_server.py, test_custom_character_and_flashpoint.py, test_factions.py,
    test_sandbox.py, test_window.py): 34/34 PASSED in 23.56s (exit 0, including negative spend-gate & binary
    MDL/MDX bonemap/offset assertions)
  - Live Multi-Shard Harness (tools/mmo_systematic_overhaul_harness.py): ALL_PASSED=True (16/16 checks, exit 0),
    confirming vault clamp + impostor rejection, clickable 3D Hub terminals -> RemoteModMenu, contiguous shard
    port allocation, 3-stage Flashpoint clear, n_rakatboss custom 3D boss spawn without fallback, 2P Force Combo
    ward shatter, Raid Unique persistence, and 3 visually inspected 1080p PNG captures.
  - Hygiene: ENGINE_PROCS=0, test-install/Override file count=0.

REVIEW:
  All 6 in-scope subsystems and negative paths are done and evidenced. Play-KotOR-Coop.cmd and test-install/
  remained untouched; Meshy credit spend remained hard-blocked unless --confirm-spend is supplied.

CLOSE:
  Remaining risk: PyKotor MDLBinaryWriter was subclassed cleanly inside custom_character.py without mutating
  site-packages, so external callers of stock pykotor.write_mdl on modified skin models should reuse
  convert_glb_to_kotor_override / _ReoneSafeMDLBinaryWriter.
  Suggested commit titles:
    - kotor-coop-player2: feat(mmo): add native raid HUD, remote menus, authoritative vault & 64-bone skins
    - kotor-coop: feat(mmo): add multishard routing, custom 3D boss pipeline & 3-stage flashpoints

AAR:
  - Triggers: C++ structured notice truncation discovered during live test; PyKotor MDL/MDX EOF & bonemap
    corruption reproduced on custom boss spawn; harness Stage 1 console range & Defender launch race.
  - Sustain: Deterministic offline Blender 5.0 -> PyKotor pipeline ($0.00 cost) paired with multi-shard
    1080p visual inspection caught layout, font, and binary offset bugs that pure unit tests missed.
  - Improve approach: Assert MdlMdxReader binary invariants (indices_counts == 3*faces, indices_offsets <
    mdl_size, intact skin bonemap) directly in unit tests before launching slow multi-shard runs.
  - Improve tools: Banked lessons below; keep _launch_client_with_retry and term_positions standard for
    future Flashpoint/terminal harnesses.
  - Highest-risk evidenced weakness & fix:
    1) CoopSession::hostNotice truncated Notice payloads >128B -> raised kMaxStructuredNoticeBytes to 2048 for
       NoticeKind >= CreatureBark (implemented & verified).
    2) Stock PyKotor MDLBinaryWriter left stale indices_offsets/indices_counts and miscalculated
       _calc_skin_offsets before vertex indices/dangly blocks -> fixed cleanly in _ReoneSafeMDLBinaryWriter
       and verified via live engine.exe spawn (no fallback).
    3) UseObject skips SandboxInteraction queueing beyond 9.5m -> tracked spawned term_positions in Flashpoint.
```
