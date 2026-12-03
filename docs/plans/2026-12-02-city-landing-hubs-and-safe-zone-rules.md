# KotOR: Unscripted — City Landing Zone Hubs & Hostiles-Aware Safe Zones

**Date:** 2026-12-02  
**Lane:** FULL (`Status: VERIFIED`)  
**Repo:** `kotor-coop` (`self-directed-build` @ `d752591`)

---

## BASELINE & CONSTRAINTS
- `kotor-coop` (`self-directed-build` @ `d752591`), `ENGINE_PROCS = 0`, `test-install/Override` empty (`0` files).
- Preserving pre-existing uncommitted launcher/suite files (`launcher_app.py`, `launcher_ui.html`, `tests/test_launcher_server.py`) and previous MMO overhaul plans/validation JSONs.
- All automated live runs use isolated temp directories (`visible=False`, ephemeral UDP ports `!= 27015`, `REONE_COOP_LOOPBACK='1'`). Zero `git commit` or `git push`.

## RECONCILE (Empirical Module & Hostile Audit)
Audited every installed `.rim`/`.git` module in `kotor-coop/test-install/modules`:
- **Hostile-populated / non-safe areas (must NOT be Hubs or Safe Zones):**
  - `danm14aa` (Dantooine Courtyard): `10/22` native hostiles (`g_kathhound002`, `g_kathhound003`) -> open-world frontier (`is_hub=False, is_safe_zone=False`).
  - `tar_m03aa` (Taris Lower City Streets): `2/19` native hostiles (`tar03_blackv040`, `4` encounters) -> contested streets (`is_hub=False, is_safe_zone=False`).
  - `tar_m05aa` (Taris Lower Sewers): `27/29` native hostiles (`tar05_gammorean`, `tar04_rakghou001`, `2` encounters; previously mislabeled Upper City Cantina) -> frontier (`is_hub=False, is_safe_zone=False`).
  - `tar_m08aa` (`24/34` hostiles), `tar_m10aa` (`23/26` hostiles), `tar_m11aa` (`1/14` hostiles) -> hostile faction compounds (`kind='hq'`, `is_hub=False, is_safe_zone=False`).
  - `fp_enclave` (`danm13` Flashpoint instance): dungeon siege (`is_hub=False, is_safe_zone=False`).
- **0-Hostile City & Starport Landing Zone Hubs (`is_hub=True, is_safe_zone=True`):**
  - `manm26aa` (Manaan Ahto West Spaceport, `0/29` hostiles, `0` encounters) -> new `DEFAULT_HUB_ZONE_ID`.
  - `tat_m17aa` (Tatooine Anchorhead Spaceport, `0/41` hostiles), `danm13` (Jedi Enclave Landing Pad, `0/22` hostiles), `tar_m02aa` (Taris Upper City South, `0/14`), `tar_m02ae` (true Upper City Cantina, `0/40`), `korr_m33aa` (Dreshdae Spaceport, `0/30`), `korr_m35aa` (Sith Academy, `0/36`), `kas_m22aa` (Kashyyyk Czerka Landing Port, `0/16`).
- **0-Hostile Faction HQs (`is_hub=False, is_safe_zone=True`):**
  - `tat_m17ad`, `tat_m17ag`, `kas_m23aa`, `manm26ab`, `manm26ae`.

## PLAN & ACCEPTANCE CONTRACT
1. Classify every `SandboxZoneSpec` with explicit `is_hub` and `is_safe_zone` flags, expose them in `sandbox_ui_catalog`, add `tar_m02ae` (`Taris — Upper City Cantina`), correct `tar_m05aa` (`Taris — Lower Sewers`), and move default gateway hub from `danm14aa` to `manm26aa`.
2. In `SandboxServerDaemon`, detect native living hostiles on `initialize_world()` (`self._zone_has_default_hostiles`), disable Sanctuary shields and `[SANCTUARY - SAFE ZONE]` HUD banners whenever `not is_safe_zone`, `_zone_has_default_hostiles`, or `kind == 'flashpoint'`, stop artificially pacifying open-world wildlife, keep `!rest` locked to safe City Hubs/Sanctuaries, spawn all 3 Hub Terminals only in safe City Hubs while spawning only a single Field Extraction Shuttle in open-world zones, and present context-aware `[HUB]` / `[COMBAT]` Shuttle menus.
3. Validate via full PyTest suite (`test_sandbox_server.py`, `test_custom_character_and_flashpoint.py`, `test_factions.py`, `test_sandbox.py`, `test_window.py`, `test_launcher_server.py`), live multi-shard harness (`manm26aa` City Hub, `danm14aa` non-safe open world, `fp_enclave` non-safe Flashpoint), visual PNG inspection via `read_file`, clean process/Override checks, and zero path leaks.


---

## FULL-LANE TASK RECORD (CLOSE & AAR)

```text
Task: City Landing Zone Hubs & Hostiles-Aware Safe Zones
Lane: FULL | Status: SPECIFIED -> VERIFIED

BASELINE:
  kotor-coop@d752591 | ENGINE_PROCS=0 | test-install/Override=0 | pre-existing launcher & prior MMO
  overhaul files preserved cleanly.

RECONCILE:
  Audited all 22 installed KotOR 1 module .rim/.git files for native FactionID in (1, 3) creatures:
  - Previously misconfigured Safe/Hub zones with native hostiles: danm14aa (10/22 Kath Hounds),
    tar_m03aa (2/19 Black Vulkars), tar_m05aa (27/29 Gamorreans/Rakghouls; mislabeled Upper City
    Cantina), tar_m08aa (24/34), tar_m10aa (23/26), tar_m11aa (1/14).
  - True 0-hostile City/Starport Landing Hubs: manm26aa (0/29), tat_m17aa (0/41), danm13 (0/22),
    tar_m02aa (0/14), tar_m02ae (real Upper City Cantina, 0/40), korr_m33aa (0/30), korr_m35aa (0/36),
    kas_m22aa (0/16).
  - Couplings checked across sandbox.py, sandbox_server.py, launcher_app.py, launcher_ui.html,
    tools/sandbox_server.py, tests/test_sandbox_server.py, and tools/mmo_systematic_overhaul_harness.py.

PLAN:
  Scoped to classifying is_hub & is_safe_zone across all zones, moving default gateway hub from
  danm14aa to manm26aa, runtime detection of native living hostiles (_zone_has_default_hostiles),
  disabling 16m open-world sanctuary bubbles, Flashpoint safe-zone exclusion, stopping wildlife
  pacification outside Safe Zones, gating !rest & City Terminals (3 Hub Terminals vs 1 Field
  Extraction Shuttle), and context-aware Shuttle ModMenu choices.

IMPLEMENT:
  - kotor-coop/kotor_player2/sandbox.py: Added DEFAULT_HUB_ZONE_ID='manm26aa', SandboxZoneSpec.is_hub &
    is_safe_zone, added tar_m02ae ('Taris — Upper City Cantina'), fixed tar_m05aa ('Taris — Lower
    Sewers'), exposed is_hub/is_safe_zone in launcher_catalog, updated ZONE_ALIASES & defaults.
  - kotor-coop/kotor_player2/sandbox_server.py: Switched default zone to DEFAULT_HUB_ZONE_ID, focused
    BOSS_BY_ZONE on combat zones, added _zone_has_default_hostiles detection before init_host, added
    _zone_is_safe(), removed open-world 16m sanctuary bubble, gated camps/patrols/bosses/rifts/pacify
    and !rest on safe-zone status, gated 3 Hub Terminals vs Field Extraction Shuttle, updated
    shuttle_term RemoteModMenu ([HUB] vs [COMBAT]), and bound HUD 'sn' / 'od' to _zone_is_safe().
  - kotor-coop/kotor_player2/launcher_app.py, launcher_ui.html, tools/sandbox_server.py: Switched
    default zone fallbacks from danm14aa to manm26aa.
  - kotor-coop/tests/test_sandbox_server.py & tools/mmo_systematic_overhaul_harness.py: Added positive
    and negative unit + live checks for City Hub safety, hostile-zone sanctuary refusal, Flashpoint
    non-sanctuary HUD, and single-terminal Extraction Shuttle in danm14aa.

VALIDATE:
  - Python PyTests (test_sandbox_server.py, test_custom_character_and_flashpoint.py, test_factions.py,
    test_sandbox.py, test_window.py, test_launcher_server.py): 37/37 PASSED in 35.38s (exit 0).
  - Live Multi-Shard Harness (tools/mmo_systematic_overhaul_harness.py): ALL_PASSED=True (19/19 checks,
    exit 0), confirming manm26aa City Hub (hostiles=False, boss=False, camps=0, 3 terminals),
    fp_enclave Flashpoint (safe=False), danm14aa open world (hostiles=True, safe=False, only
    shuttle_term spawned), and n_rakatboss Stage 3 custom boss clear.
  - Rendered PNG Inspection (1920x1080): Inspected mmo-hub-terminals-and-hud.png (Ahto West Spaceport
    with green [SANCTUARY - SAFE ZONE] & 3 terminals), mmo-remote-modmenu-shuttle.png ([HUB] &
    [COMBAT] menu), and mmo-raid-hud-primer-and-custom-boss.png ([SANCTUARY - SAFE ZONE] absent
    during Archon Vaelor Stage 3 boss encounter).
  - Hygiene: ENGINE_PROCS=0, test-install/Override=0, 0 path leaks.

REVIEW:
  All requirements and negative checks passed with evidence. Note from visual review of
  mmo-raid-hud-primer-and-custom-boss.png: Stage 3 custom boss HUD/no-sanctuary state is verified,
  though n_rakatwarlord's procedural skinning still exhibits a few stretched outlier vertex lines
  in-scene (logged as a separate custom_character.py weight-cleanup follow-up outside this task).

CLOSE:
  No blockers; Play-KotOR-Coop.cmd and test-install/ untouched.
  Suggested commit title: feat(mmo): move hubs to 0-hostile city spaceports and enforce safe-zone rules

AAR:
  - Triggers: Initial PyTest run failed 2 tests (stale korr_m33aa expectation in BOSS_BY_ZONE and
    incomplete simulated camp dict in test_resolve_zone_aliases_qol_commands_and_champion_cleanup);
    fixed in test fixtures and re-ran to 37/37 green.
  - Sustain: Auditing raw .rim/.git creature factions caught mislabeled tar_m05aa (27/29 hostiles)
    vs true Upper City Cantina tar_m02ae (0/40) and prevented danm14aa/tar_m03aa from falsely acting
    as safe zones.
  - Improve approach: Gate zone safety empirically on both static zone spec AND runtime native hostile
    scans so future zones cannot silently become safe sanctuaries over hostiles.
  - Highest-risk evidenced weakness & fix: Stock 'city' kind previously lacked Safe Zone wild-spawn
    suppression (causing World Bosses inside cities) while open-world zones got a 16m safe bubble ->
    unified behind SandboxZoneSpec.is_hub/is_safe_zone + _zone_is_safe().
```
