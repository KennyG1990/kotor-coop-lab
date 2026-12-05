# KotOR: Unscripted — GitHub Projects Roadmap

Canonical milestone & issue tracker for `KennyG1990/kotor-coop-lab` and `KennyG1990/kotor-coop-player2`.
Use [sync_github_projects.ps1](../tools/sync_github_projects.ps1) from your authenticated host shell to mirror these tracked items into GitHub Issues and your GitHub Project board.

---

## Milestone 1 — `v0.6.0-rc10` (Ready for Mini PC + WAN Playtest)

Status: **Implemented & Packaged locally (`self-directed-build` / `self-directed-levelup`)**

| Key | Title | Repo | Acceptance Summary | Status |
|---|---|---|---|---|
| `RC10-1` | Fix `tune_npc +<heal>` overwriting raid boss max HP | `kotor-coop-player2` | Failing a raid soak ring heals current HP instead of reducing boss max HP to ~1800 | Done (Local) |
| `RC10-2` | Preserve K1-only inventory/equipped items when crossing to K2 shards | `kotor-coop-player2` | Unloaded cross-epoch items persist in `_unloadedGuestItems` and export intact in `vault_export` | Done (Local) |
| `RC10-3` | Word-wrap MMO Objective Tracker HUD box | `kotor-coop-player2` | Long raid/quest objective text wraps cleanly inside dynamic box without right-edge clipping | Done (Local) |
| `RC10-4` | Deduct 200 credits on Kolto Supply Crate purchases | `kotor-coop` | `_buy_kolto_crystal` deducts `-200` cr via engine `grant` (fail-closed on insufficient funds/error) | Done (Local) |
| `RC10-5` | Align raid boss chat HP announcements with engine HP | `kotor-coop` | Announced HP matches HUD bar max HP (`30000` ceiling-safe on `int16_t` roster protocol) | Done (Local) |
| `RC10-6` | Packaged GitHub Release Auto-Updater + `--delay-ms` setup flag | `kotor-coop` | Packaged `.exe` installs check `/releases/latest`, verify `KOTORUNS` trailer, and self-update in place | Done (Local) |
| `RC10-7` | Clean launcher exit via browser heartbeat on Edge `--app` handoff | `kotor-coop` | Closing the browser tab stops idle background `python.exe` after timeout when no child process is active | Done (Local) |
| `OPS-1` | Real 2-Person Mini PC + WAN Playtest (`COOP-001` / `COOP-003`) | `kotor-coop-lab` | Push `v0.6.0-rc10`, deploy on Mini PC, complete 1–2h internet playtest and log real UX pain points | Pending Push & Human Test |

---

## Milestone 2 — `v0.7.0` ("Make It a Real Game Loop")

Target: Give players a progression economy, direct item sharing, build recovery, and diegetic menus instead of 23 chat commands.
Status: **Wave 1 Implemented & Live-Verified locally (`self-directed-build` + `self-directed-levelup` @ `7f15715`)**

1. **Tiered Gear, Crystal & Mod Vendors (`economy` / `credits-sink`)**
   - Labels: `enhancement`, `mmo-economy`, `v0.7.0`
   - Status: **Done (Local)** — Verified 5-tier K1 & K2 vendor catalogs (`!shop`, `!buy`, `!sell`, equipped-sell protection, atomic rollback) in `mmo_economy.py`.
2. **Player-to-Player `!trade` & Personal `!bank` Stash**
   - Labels: `enhancement`, `mmo-economy`, `v0.7.0`
   - Status: **Done (Local)** — Atomic 2P `!trade` with confirm reset & inverse rollback + persistent cross-epoch `!bank` across K1<->K2 (`players.json`).
3. **Credit-Funded Character `!respec` Terminal**
   - Labels: `enhancement`, `rpg-systems`, `v0.7.0`
   - Status: **Done (Local)** — `coopsandbox respec` + `!respec confirm` resets attributes/feats/powers to Lv1 while keeping XP & gear intact.
4. **Unified Diegetic "Galactic Comlink" MMO UI Menu**
   - Labels: `ux`, `enhancement`, `v0.7.0`
   - Status: **Done (Local)** — Multi-page `ModMenuScreen` on `ops_board` + `!menu`/`!comlink` covering Shop, Bank, Respec/Class, Travel/Boss/`!taunt`, Party/Jobs/Factions.

---

## Milestone 3 — `v0.8.0` ("Group Combat Depth, Social Persistence & Architecture")

Target: Deepen co-op raid roles, social retention, and break up the Python server monolith before adding more content.

1. **Tank Threat/Aggro Table, `!taunt` & Party Combat HUD**
   - Labels: `enhancement`, `combat`, `v0.8.0`
   - Status: **Wave 3 Shipped Locally (`v0.7.0`)** — Added `coopsandbox taunt` / `!taunt`, Boss -> Target aggro indicator in `mmo_hud_to`, and PvE `[DEATH RECAP]` + `!recap`.
2. **Guilds/Clans, Whispers (`/w`), & Public Server Directory**
   - Labels: `enhancement`, `social`, `v0.8.0`
   - Status: **Guilds & Whispers Shipped Locally (`v0.7.0`)** — Persistent `<server_dir>/guilds.json` (`!guild`, `!g`) + private `/w` / `!w` / `!r` (`say_to`); public server directory deferred.
3. **Decompose `sandbox_server.py` (6,846 lines) into Focused Modules**
   - Labels: `tech-debt`, `refactor`, `v0.8.0`
   - Status: **Partial (`v0.7.0`)** — Extracted `mmo_economy.py`, `mmo_comlink.py`, and `mmo_social.py`; legacy raid/world helpers remain open.
4. **HD `override/` Character Mod-Pack Compatibility & Engine Shader Polish**
   - Labels: `enhancement`, `graphics`, `v0.8.0`
   - Status: **Wave 3 Shipped Locally (`v0.7.0`)** — Enabled `--anisofilter 4` (`16x` AF) on enhanced clients alongside `hashedAlphaTest` / `normalMaps` + `docs/wiki/HD-Mod-Packs-and-Override.md`.

---

## Automated Pre-Release QA Sweeps (Run By Agent, Zero User Burden)

1. **Adversarial All-39-Zones Sweep (`v0.7.0` Prep):** Spawn headless clients across every K1 (`30`) and K2 (`9`) zone, exercise walkmesh bounds, local transit loops, enemy camp pulls, death/evac, and Kolto interactions, and fix every geometry/script/crash bug automatically.
   - Status: **Done (Local — `39/39 PASS` + `0` static issues in `validation/2026-12-04-wave2-all-39-zones-sweep.json`)**

---

## Milestone 4 — `kjk` Clean-Room Cherry-Picks (Tier 1 & Tier 2 Spec Sheets)

Full technical & legal spec sheets: [docs/specs/2026-12-04-kjk-cherry-pick-spec-sheets.md](specs/2026-12-04-kjk-cherry-pick-spec-sheets.md) (MIT-attributed clean-room ports from `kjk-engine/kjk`; Tier 3 JA combat / wgpu DLSS / Bink explicitly excluded).

| Key | Title | Repo | Acceptance Summary | Status |
|---|---|---|---|---|
| `KJK-T1-1` | Curated K1 & TSL Emissive Light-Fitting Tables | `kotor-coop-player2` | Parse `k1.toml`/`tsl.toml` in `LightFittingsTable` / `ModelSceneNode` to light consoles/fires/strips & skip `lamp=false` fakes | Done (Local) |
| `KJK-T1-2` | `QUIRKS.md` Engine Fixes (`Q-0023`/`Q-0024` Triggers, TXI Fallback, `AlignedToParticleDir`) | `kotor-coop-player2` | Exact even-odd + multi-floor triggers, loose TGA->stock TPC TXI fallback, birth-heading particles (`Q-0133..0764` audit follow-up) | Done (Local) |
| `KJK-T1-3` | One-Click `F12` Bug-Report Bundle (Hotkey + Sanitized `.zip` Exporter) | `Both` | `F12` / `bugreport` captures screenshot + breadcrumbs JSON; Launcher exports zero-secret `.zip` for easy playtest triage | Done (Local) |
| `KJK-T2-1` | 6-Directional Per-Model Light Probes + Capsule Contact Shadows | `kotor-coop-player2` | Sample 6-axis lightmap irradiance per character + soft capsule floor/wall contact darkening in PBR shader | Spec Ready |
| `KJK-T2-2` | Procedural Character Life (`foot_plant`, `hilt_stow`; `_lookAt` present) | `kotor-coop-player2` | Ramp foot IK & K2-robe-aware hip saber holstering (`ModelSceneNode::_lookAt` head tracking already in fork) | Partial / Spec Ready |
| `KJK-T2-3` | Saber/Body Scorch Marks (`FEATURE_SHELL` 2 cm shell present) | `kotor-coop-player2` | Persistent geometry/creature saber scorch decals (`FEATURE_SHELL` normal-extruded shader shell already in fork) | Partial / Spec Ready |
| `KJK-T2-4` | GPU Room Occlusion Queries (`GL_ANY_SAMPLES_PASSED`) + Fog VIS (`Q-0305`) | `kotor-coop-player2` | Fog-range VIS expansion (`isRoomWithinFogRange` in `area.cpp`) Done Locally; `GL_ANY_SAMPLES_PASSED` queries pending | Partial (`Q-0305` Done Local) |
| `KJK-T2-5` | Deterministic Peer-Synced Weather (`FNV-1a` Epoch Seed + `DisableWeather`) | `kotor-coop-player2` | Zero-bandwidth peer-synced rain/snow/lightning every 300 s epoch respecting `ARE_Rooms::DisableWeather` & synced tick | Done (Local) |
| `KJK-T2-6` | UDP Relay / NAT Hole-Punch Polish (`coop_rejoin.json` + `--coop-server` present) | `Both` | End-to-end WAN NAT/TURN relay & Launcher join-code UI UX (`coop_rejoin.json` + `--coop-server` backend already in fork) | Partial / Spec Ready |
| `KJK-T2-7` | Client-Side Active Ragdolls & Optional Saber Dismemberment | `kotor-coop-player2` | View-only physics ragdolls + deterministic `(entity_id, kill_tick)` seeded severing with cooling caps (Jolt-gated) | Spec Ready (Low Priority) |

---

## Syncing to GitHub From Your Host Terminal

If you ran this build offline / behind sandbox TLS, push both repos and sync GitHub Releases + Projects from a normal Windows PowerShell terminal:

```powershell
# 1. Authenticate GitHub CLI (if expired)
gh auth login -h github.com

# 2. Push engine fork first, then main lab repo + tags
git -C G:\DEV_ENV\projects\SwToR_Co-Op_Player2\kotor-coop-player2 push origin self-directed-levelup
git -C G:\DEV_ENV\projects\SwToR_Co-Op_Player2\kotor-coop push origin self-directed-build

# 3. Publish v0.7.0 release (enables one-click packaged auto-update!)
gh release create v0.7.0 `
  G:\DEV_ENV\projects\SwToR_Co-Op_Player2\kotor-coop\dist\KotOR-Unscripted-Setup-v0.7.0.exe `
  --repo KennyG1990/kotor-coop-lab `
  --target self-directed-build `
  --title "v0.7.0 — MMO Economy, Galactic Comlink, 39-Zone Sweep, Guilds, Whispers & Combat Depth"

# 4. Sync roadmap issues & link to your GitHub Project (optional: pass -ProjectNumber <N>)
powershell -ExecutionPolicy Bypass -File G:\DEV_ENV\projects\SwToR_Co-Op_Player2\kotor-coop\tools\sync_github_projects.ps1
```
