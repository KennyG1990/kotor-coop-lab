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
   - Scope: Server/engine threat tracking, clickable/hotkey Tank Taunt, boss cast-bar/target indicator, party buff/debuff icons, and concise death recap line (`"Killed by Star Forge Shatter Nova for 420 dmg"`).
2. **Guilds/Clans, Whispers (`/w`), & Public Server Directory**
   - Labels: `enhancement`, `social`, `v0.8.0`
   - Scope: Persistent Guild rosters/tags/chat, private whispers, and opt-in server listing alongside existing invite codes.
3. **Decompose `sandbox_server.py` (6,846 lines) into Focused Modules**
   - Labels: `tech-debt`, `refactor`, `v0.8.0`
   - Scope: Extract `economy.py`, `party_pvp.py`, `chat_commands.py`, `world_spawns.py`, and `player_vault.py` cleanly with existing pytest coverage preserved.
4. **HD `override/` Character Mod-Pack Compatibility & Engine Shader Polish**
   - Labels: `enhancement`, `graphics`, `v0.8.0`
   - Scope: Ensure third-party HD `.mdl`/`.mdx` + alpha hair cards + 2K/4K `.tga`/`.dds` character packs in `override/` render crisply via wrap skin lighting, crisp alpha-hair cutoff/sorting, specular/normal support, and anisotropic filtering (zero ripped Nexus assets bundled).

---

## Automated Pre-Release QA Sweeps (Run By Agent, Zero User Burden)

1. **Adversarial All-39-Zones Sweep (`v0.7.0` Prep):** Spawn headless clients across every K1 (`30`) and K2 (`9`) zone, exercise walkmesh bounds, local transit loops, enemy camp pulls, death/evac, and Kolto interactions, and fix every geometry/script/crash bug automatically.
   - Status: **Done (Local — `39/39 PASS` + `0` static issues in `validation/2026-12-04-wave2-all-39-zones-sweep.json`)**

---

## Syncing to GitHub From Your Host Terminal

If you ran this build offline / behind sandbox TLS, push both repos and sync GitHub Releases + Projects from a normal Windows PowerShell terminal:

```powershell
# 1. Authenticate GitHub CLI (if expired)
gh auth login -h github.com

# 2. Push engine fork first, then main lab repo + tags
git -C G:\DEV_ENV\projects\SwToR_Co-Op_Player2\kotor-coop-player2 push origin self-directed-levelup
git -C G:\DEV_ENV\projects\SwToR_Co-Op_Player2\kotor-coop push origin self-directed-build

# 3. Publish v0.6.0-rc10 release (enables one-click packaged auto-update!)
gh release create v0.6.0-rc10 `
  G:\DEV_ENV\projects\SwToR_Co-Op_Player2\kotor-coop\dist\KotOR-Unscripted-Setup-925b016.exe `
  --repo KennyG1990/kotor-coop-lab `
  --target self-directed-build `
  --title "v0.6.0-rc10 — Raid Soak Fix, Cross-Epoch Gear Preservation & Packaged Auto-Updater"

# 4. Sync roadmap issues & link to your GitHub Project (optional: pass -ProjectNumber <N>)
powershell -ExecutionPolicy Bypass -File G:\DEV_ENV\projects\SwToR_Co-Op_Player2\kotor-coop\tools\sync_github_projects.ps1
```
