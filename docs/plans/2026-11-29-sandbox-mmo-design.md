# KotOR Sandbox MMO Mode (`--sandbox`) Design Specification

> **Hard Preservation Guarantee:** Normal Story Mode (`--coop-mode story`), Free Mode (`--coop-mode free`), `Play-KotOR-Coop.cmd`, and `play/host` + `play/join` stay 100% untouched. The sandbox server ships as its own additive mode (`engine --dedicated --sandbox` + `world_server.py`) so nothing working regresses while iterating.

---

## 1. Design Goals & Economic Reality

OpenRouter benchmarks on fast, inexpensive frontier and open-weights models deliver strong character agency at roughly **$1/day** during active multiplayer playtests—provided the server only invokes inference when a player actively engages an NPC (zero idle background polling).

Because a single `reone` `engine.exe` process loads only one `.rim` module at a time (see [COOP.md](https://github.com/KennyG1990/kotor-coop-player2/blob/self-directed-levelup/docs/COOP.md) and [dedicated_host.md](https://github.com/KennyG1990/kotor-coop-player2/blob/self-directed-levelup/docs/dedicated_host.md)), we do **not** rewrite `Game` to hold six modules in one process. Instead, we run a **Multi-Process Sector Cluster** orchestrated by a Python coordinator + SQLite vault:

```mermaid
flowchart TB
    P1["Client 1 (Player)"] -->|ENet UDP| Z2["Zone 2: Korriban Sith Academy (engine --dedicated :27016)"]
    P2["Client 2 (Player)"] -->|ENet UDP| Z1["Zone 1: Dantooine Jedi Enclave (engine --dedicated :27015)"]
    P3["Client 3 (Player)"] -->|ENet UDP| Z2
    P4["Client 4 (Player)"] -->|ENet UDP| Z4["Zone 4: Contested Warzone (engine --dedicated :27018)"]

    Z1 <-->|"Loopback JSON TCP + Stdin"| WS["world_server.py (Orchestrator + War Ticker)"]
    Z2 <-->|"Loopback JSON TCP + Stdin"| WS
    Z3["Zone 3: Neutral Cantina Hub (engine --dedicated :27017)"] <-->|"Loopback JSON TCP + Stdin"| WS
    Z4 <-->|"Loopback JSON TCP + Stdin"| WS

    WS <-->|"Authoritative Sheets, Faction Ranks, Inventory, Mob DB"| DB[("sandbox.sqlite")]
    WS -->|"On-Demand Chat ONLY when player clicks NPC"| OR["OpenRouter Route (backend.py + locker.py)"]
```

---

## 2. Zone Cluster & Client Travel Flow

| Port | Module / Area | Faction Control & Ruleset | Capacity |
|---:|---|---|---:|
| `27015` | **Dantooine Jedi Enclave** (`danm13`, `danm14aa`) | **Sanctuary Inside / Training Grounds Outside:** Academy Masters, crystal trial quests, Padawan sparring rings (`coopduel`), hostile hounds in plains | `12–16` players |
| `27016` | **Korriban Sith Academy** (`korr_m35aa`, `korr_m36aa`) | **Sanctuary Dorms / Lethal Trials in Tombs:** Sith Overseers, prestige ring challenges, respawning Tuk'ata/Shyrack tombs | `12–16` players |
| `27017` | **Neutral Cantina / Trade Hub** (`tat_m17ag` / `manm26ad`) | **Cross-Faction Sanctuary:** Pazaak tables, Swoop leaderboard, bounty board, smuggling fence, recruitment | `12–16` players |
| `27018` | **Contested Warzone** (`unk_m41aa` / Ruins) | **Open Jedi vs Sith PvP + World Boss:** Territory capture beacons, resource crates, bounty payouts | `12–16` players |

1. Walking onto a Zone Shuttle / Ebon Hawk travel pad opens a clean menu (`OutsideDialog`) letting that **individual player** pick a destination without pulling the rest of the server.
2. `engine --dedicated` saves that player's updated sheet into `world_server.py`, issues a single-use `redirect_token`, and sends **`MessageType::ZoneRedirect (180)`** (`ip`, `port`, `token`, `zoneName`) over ENet.
3. The client disconnects cleanly from Zone A and reconnects automatically to Zone B using `AuthHelloTicket`, loading their exact server-stored character and HP/FP/inventory in ~1.5 seconds.

---

## 3. On-Demand OpenRouter NPC Brain (~$1/Day Target)

Unlike our single-player companion (which polls background thoughts via [budget.py](../../kotor_player2/budget.py)), sandbox MMO NPCs use **zero background polling (`0 calls/min` idle)**.

### Trigger & Budget Controls
- **Reuse existing routing & encryption:** Uses `Route('openrouter', ...)` in [backend.py](../../kotor_player2/backend.py) (`openrouter.ai/api/v1`) and encrypted key storage (`locker.py`), preserving `usd_hour_cap` and model selection from `openrouter_catalog.py`.
- **When LLM Fires:** Strictly **on-demand**:
  1. Player clicks a named LLM NPC -> `OutsideDialog` opens on that player's screen (`speak/reply` cycle).
  2. Trial completion, betrayal, or duel outcome witnessed by an Overseer/Master -> 1 summary appraisal + DB memory append (`<= 5` recent memories + SQLite reputation row).
- **Per-Player & Global Server Safety Caps:**
  - Server enforces per-player talk cooldown (`2.5 s`) and configurable daily/hourly USD ceiling (`usd_hour_cap` in OpenRouter layer routing).
  - Automatic deterministic fallback template response if OpenRouter rate-limits or daily cap hits, so gameplay never freezes.

### Bounded NPC Agency JSON Schema
Every LLM NPC receives `[Persona Card + Faction Standing + Player Class/Alignment/Rank + Active Trial + Recent Memory]` and must return structured JSON validated in Python before touching C++ game state:

```json
{
  "line": "Two to four sentences in character reacting directly to the acolyte's deeds, wounds, or rival duel record.",
  "options": [
    {"label": "[Challenge for the next Sith rank]", "line": "I am ready for the ring, Overseer.", "check": "", "end": false},
    {"label": "[Persuade: Reveal the tomb artifact location]", "line": "Tell me which sarcophagus holds the datapad.", "check": "k_con_persmed", "end": false},
    {"label": "[Leave]", "line": "I will return when the blood has dried.", "check": "", "end": true}
  ],
  "action": {
    "type": "none | offer_task | complete_task | promote_rank | teach_power | start_ring_duel | turn_hostile | open_store | grant_reward | post_bounty",
    "param": "template_or_task_id",
    "alignment_delta": -5,
    "prestige_delta": 25
  }
}
```

> Even when an LLM returns `"action": "promote_rank"` or `"grant_reward"`, deterministic Python/C++ rules validate prerequisites (e.g., actual recorded ring-duel victory or tomb item in inventory) so players cannot prompt-inject free XP, credits, or Jedi Master rank.

---

## 4. Deterministic MMO Simulation Layer ($0 Inference Cost)

### 4.1 Story Gutting (`--sandbox`)
When `engine --dedicated --sandbox` boots a module:
1. **Suppresses campaign `OnEnter` / plot cutscenes** (`sandbox_strip_story = true`), clears quest-locked plot doors, and bypasses starter companion force-joins.
2. **Disables `StoryDriverTracker` conversation hijacking** ([dedicated.h](https://github.com/KennyG1990/kotor-coop-player2/blob/self-directed-levelup/include/reone/game/dedicated.h) / [coopdedicated.cpp](https://github.com/KennyG1990/kotor-coop-player2/blob/self-directed-levelup/src/libs/game/coopdedicated.cpp)) — players talk independently to NPCs without locking the server.
3. Replaces stock module NPC `dialog` hooks with `cooptalkable 1` + sandbox persona bindings (`npc_registry.json`).

### 4.2 Deterministic Mob Camp Spawner & Respawn Engine
World threat and grinding run at **zero LLM cost** via a per-zone Python/C++ spawner loop (`camps/*.json`):
- **Camp Blueprint:** Zone coordinates, waypoint anchor, patrol radius (`8–18 m`), creature ResRefs (`Tuk'ata`, `Shyrack`, `Kath Hound`, `Rogue Acolyte`, `World Boss`), stack count (`2–5`), respawn timer (`45–300 s`), XP/credit loot table, and drop items (crystals, medpacs, stims, tomb tokens).
- **Anti-Cheese Leash (`35 m`):** Mobs pulled further than `35 m` from their camp anchor drop aggro, sprint back invulnerable (`evade`), and reset to full HP.
- **Dynamic Scaling & Loot:** Respawn cadence scales smoothly when >4 players occupy a zone; killing blows credit both final-hit killer and group/nearby damage contributors (`>= 20%` damage) for XP & quest kills.

### 4.3 Factions, Academies & PvP Ruleset

| Faction Path | Rank Ladder (`Prestige`) | Exclusive Unlocks & Trials | Core Loop |
|---|---|---|---|
| **Sith Academy (Korriban)** | `Hopeful -> Acolyte -> Marauder/Sorc Adept -> Sith Apprentice -> Dark Lord` | Red synthetic crystals, Dark Force powers, **Blood Ring Prestige Duels**, tomb relic hunts, backstab bounties | Fight tombs & rivals -> impress Overseer LLM -> challenge sitting **Apprentice / Dark Lord** in the Arena Ring |
| **Jedi Enclave (Dantooine)** | `Initiate -> Padawan -> Knight -> Watchman/Master` | Crystal Cave attunement, Light/Balanced Force powers, **Sparring Trials**, protecting Republic convoys/hubs | Investigate Force/beast threats -> converse & reflect with Masters -> test mastery against Knights |
| **Neutral / Unaligned** | `Freelancer -> Scoundrel / Hunter` | Smuggler stores, **Cross-Faction Pazaak & Bounty Contracts**, double-agent work | Collect player bounties (Jedi heads / Sith tags), smuggle crystals between worlds |

#### PvP Balance & Zone Combat Flags
- **`--coop-no-pause` always active** on dedicated sandbox servers (`30 Hz` continuous combat queue).
- **Hard-CC Diminishing Returns (`PvP` targets only):** Player-cast `Stasis`, `Insanity`, `Force Whirlwind`, and `Horror` clamp to **`3.0 s` max duration** on enemy players, followed by **`10.0 s` stun immunity**.
- **3 Clear PvP Rules:**
  - `Sanctuary` (Cantina / Medbay / Dorms): Hostile targeting blocked.
  - `Sparring Ring` (Academy & Enclave rings): Uses existing [duel.py](../../kotor_player2/duel.py) / `coopduel` non-lethal **`1 HP` yield**; awards Prestige & shifts rank.
  - `Contested / Tomb Deep`: Open faction hostility (`Sith` vs `Jedi`, plus `Outlaw/Bounty` flag); defeat drops a contested trophy/credit percentage and respawns player at hub medbay (no permadeath / no gear wipe).

---

## 5. Required C++ Engine & ENet Protocol Extensions (`kotor-coop-player2`)

Per [protocol.h](https://github.com/KennyG1990/kotor-coop-player2/blob/self-directed-levelup/include/reone/net/protocol.h) (`kProtocolVersion = 15`, IDs `180+` free):

```mermaid
sequenceDiagram
    participant Guest as "Guest Client"
    participant Zone as "Zone Worker (engine --dedicated)"
    participant World as "world_server.py + OpenRouter"

    Guest->>Zone: "Click LLM Overseer (Talk Request)"
    Zone->>World: "talk_request(guest_id, npc_tag, player_sheet)"
    World->>World: "Check SQLite Memory + Call OpenRouter (if reply needed)"
    World-->>Zone: "outside_dialog_open(guest_id, base64 OutsideDialogSpec)"
    Zone-->>Guest: "ENet 181: OutsideDialogOpen (opens native UI on THIS client only)"
    Guest->>Zone: "ENet 182: OutsideDialogPick(row)"
    Zone->>World: "talk_pick(guest_id, npc_tag, row)"
    World-->>Zone: "Next exchange OR validated action (promote / duel / spawn item)"
```

1. **`MessageType::OutsideDialogOpen (181)`, `OutsideDialogPick (182)`, `OutsideDialogClose (183)`:** Adapts [outsidedialog.h](https://github.com/KennyG1990/kotor-coop-player2/blob/self-directed-levelup/include/reone/game/outsidedialog.h) so clicking any sandbox NPC opens the native `p2talk` conversation UI **exclusively on the requesting guest**, with zero effect on surrounding players.
2. **Server-Authoritative Character Vault (`--sandbox`):** Disables trusting client-uploaded `GuestCharacter` stats from [coopfree.cpp](https://github.com/KennyG1990/kotor-coop-player2/blob/self-directed-levelup/src/libs/game/coopfree.cpp). Sends authenticated ticket in `Hello`; server loads/saves feats, classes, alignment, inventory, and rank directly in `sandbox.sqlite`.
3. **`MessageType::ZoneRedirect (180)` & `kDedicatedMaxPlayers` Bump (`8 -> 16`):** Seamless multi-process shuttle jumps across ports (`27015..27018`).
4. **Control Port Spawner & Combat Hooks:** `sandboxspawn`, `sandboxdespawn`, `sandboxsetfaction`, `sandboxduel` (`non-lethal` vs `lethal`), `sandboxzoneflag` (`sanctuary|ring|contested`), `sandboxsave` (`JSON character state`).

---

## 6. Phased Implementation Plan & Milestone 1 Playable Slice

### Milestone 1 — Playable Vertical Slice (`Korriban Sith Academy + Valley`)
Get a playable hosted server up fast where players connect, join the Sith Academy, grind tomb beasts, negotiate with OpenRouter-powered Overseers, and duel each other for rank:
1. **Engine C++ Sprint (`kotor-coop-player2`):**
   - Bump dedicated cap to `16`, add `--sandbox` story-cutscene suppression, implement **per-guest `OutsideDialog` ENet packets (`181–183`)**, add server-side PvP CC cap (`3.0s` + `10s` immunity), and add `sandboxspawn` + `sandboxsetfaction` console commands.
2. **Orchestrator & AI Sprint (`kotor-coop/kotor_sandbox/`):**
   - Build `sandbox_server.py` + `sandbox.sqlite` character vault + camp respawner for `korr_m35aa` / `korr_m36aa` (`Tuk'ata` + `Shyrack` packs + tomb relic chests).
   - Seed **4 Named OpenRouter LLM NPCs** (Headmaster Uthar, Yuthura, Quartermaster, Ring Announcer) with on-demand bounded agency JSON (`talk-only` + duel/rank actions).
3. **Multiplayer Bot & Stress Verification:**
   - Dual/quad headless client test proving 4 simultaneous guests talking to different NPCs independently, killing respawning mobs, winning a `coopduel` ring match, and persisting rank/loot across reconnects.

### Milestone 2 — Dual-School Galaxy (`Dantooine Enclave + Shuttle Cluster + Warzone`)
- Add `MessageType::ZoneRedirect (180)`, launch **Dantooine Enclave** (`27015`), **Tatooine Cantina** (`27017`), and **Contested Warzone** (`27018`), plus cross-faction bounty contracts and Jedi Master trials.

### Milestone 3 — Client Personal Apprentice (`BYO OpenRouter`) + World Bosses
- Let players bring 1 optional personal LLM Padawan/Acolyte billed to their **own** client OpenRouter key during contested strikes.

---

## 7. Implemented Phase M0 — Launcher Galaxy Sandbox & 16-Bot GTA Autonomous Director

Before tackling the full C++ dedicated-server & per-client `OutsideDialog` sprint (Milestone 1), **Phase M0** delivers an immediately playable single-host Galaxy Sandbox directly inside the Unified Launcher using existing engine fork commands (`warp`, `cooplegend`, `coopduel`, `talkopen`, `moveto`, `movetoobject`, `addfeat`, `addspell`, `giveloot`, `equipslot`):

### 7.1 Implemented Surface (`kotor-coop`)
- **Galaxy Sandbox Core (`kotor_player2/sandbox.py`):**
  - **`SANDBOX_CLASSES` (`7` loadouts + `random`):** `Jedi Guardian`, `Jedi Consular`, `Jedi Sentinel`, `Sith Apprentice`, `Republic Soldier`, `Outer Rim Scoundrel`, and `Frontier Scout` — each mapped to verified K1 `FeatType` / `SpellType` IDs, Force Point pool, alignment, starting XP (`6000`), credits (`1500–2200`), robes/armor, lightsabers/blasters, and medical/grenade consumables, with fallback candidates and `selectleader` restoration discipline.
  - **`SANDBOX_ZONES` (`12` destinations + `random`):** Curated K1 plazas, cantinas, sanctuaries, and dynamic-weather outdoor worlds (`danm14aa`, `danm13`, `tar_m02aa`, `tar_m03aa`, `tar_m05aa`, `tat_m17aa`, `tat_m18aa`, `korr_m33aa`, `korr_m36aa`, `kas_m22aa`, `manm26aa`, `unk_m41aa`) filtered against installed `.rim` files.
  - **16-Bot Galaxy Population (`generate_galaxy_roster`):** Allocates up to `8` physically active local `cooplegend` travellers on the active world (ensuring Jedi + Sith faction diversity when `>= 2` bots) while simulating the remaining `8` off-world travellers shuttling across other planets at **0 LLM cost**.
  - **Zero-LLM GTA Director (`SandboxDirector`):** Discovers deduplicated walkable area anchors, fans bots out via `moveto` walk/run orders, auto-triggers non-lethal rival `coopduel` sparring bouts with cooldown & HP restoration, tracks follow patrol mode, and opens native `talkopen` (`<= 7` rows) on click with optional **on-demand** OpenRouter/Player2 dialogue and `[Shuttle to another planet]` travel.
- **Standalone Runner (`tools/sandbox_runner.py`):** Launches hidden/visible Free Mode host directly into the selected Sandbox configuration via `--play --config`.
- **Unified Launcher UI & API (`launcher_app.py`, `launcher_ui.html`):** Adds Step 4 `🌌 Galaxy Sandbox` (`#openSandboxModalBtn`), `#sandboxModal` (character name, class, planet/city, bot count, live preview box, launch button), `/api/state` `sandbox` catalog, and `POST /api/launch-sandbox`.

### 7.2 Honest Current Limits (Phase M0 vs Milestone 1)
- **Non-Lethal Sparring PvP:** `cooplegend` spawns puppets with `Faction::Friendly1` and `setImmortal(true)`, so bot-vs-bot and player-vs-bot encounters run as `coopduel` non-lethal `1 HP` bouts rather than lethal open-world combat until Milestone 1 adds server faction hostility & respawn rules.
- **8 Local Active / 8 Simulated Off-World Split:** Keeping `8` active local `cooplegend` creatures per module keeps area congestion and tick overhead low while representing a `16`-player galaxy.
- **Single-Host Shared Screen Dialogue (`talkopen`):** Works cleanly for host solo/local sandbox play (`Play-KotOR-Coop.cmd` and normal story mode remain untouched); independent multi-client guest `talkopen` still waits on Milestone 1 ENet packets `181–183`.

### 7.3 Phase M0 Validation Summary
- `pytest` unit + HTTP server + MSVC setup + talk regression suite: **`49 passed`** (`test_sandbox.py`, `test_launcher_server.py`, `test_launcher_preflight.py`, `test_talk.py`).
- Live headless `engine.exe` verification on `danm14aa` (`tools/sandbox_bot_check.py`): **`7 / 7` checks passed** (skipped Endar Spire unpaused, Jedi Guardian lightsaber/robes/XP/credits equipped, `8` local + `8` off-world bots, `8/8` bots moved `6.08m–31.30m` autonomously, auto-triggered rival `coopduel` verified & ended cleanly, click-to-talk `talkopen` opened with `5 <= 7` rows, clean OpenGL frame captured).
- Real browser UI verification on `#sandboxModal` (`http://127.0.0.1` Launcher deck): confirmed modal open/close, inline `<select>` styling, live `#sandboxPreviewBox` updates, `POST /api/launch-sandbox` confirmation toast, and running-state button disable lock.
- Machine-readable telemetry: [2026-11-29-sandbox-mode-summary.json](../../validation/2026-11-29-sandbox-mode-summary.json).

---

## 8. Implemented Phase M1 — Arma-Style Dedicated Real-Time Server, AI Fallback Ping, Loot Stripper, 5-Phase World Bosses & Level-8 Order Trials

Building on Phase M0, **Phase M1** splits the Sandbox into an Arma-style **Dedicated Server** (hostable locally, on a second PC, or on a remote Linux/Windows VPS) and a lightweight **Remote Client**, communicating over UDP with real-time combat and server-authoritative progression:

### 8.1 Architecture & Implemented Modules (`kotor-coop`)
- **Server AI Router, Economy & MMO Simulation (`kotor_player2/sandbox_server.py`):**
  - **Real-Time Combat (`--coop-no-pause` + `paused == False` loop):** Disables tactical pausing and autopauses so combat runs live at 30 Hz across all connected clients. Also boots with `--coop-host-only-scenes` (`1`) so clients never trigger single-player story cutscenes.
  - **Dedicated Chat-Driven Interaction Rule:** On `--dedicated`, `Game::Screen::Conversation` broadcasts to every connected client (`coopdedicated.cpp`). All hub masters (`Master Vandar's Envoy`, `Overseer Harkun`, `Marshal Cassus`), bounties, trials, and AI queries therefore operate in 100% real time via click (`talkRequests`) + Co-Op Chat (`!help`, `!status`, `!bounty`, `!jedi`, `!sith`, `!ask <text>`), never calling `talkopen`.
  - **AI Configuration & Live Fallback Ping (`SandboxAiRouter` / `ping_ai_backend`):** Configures OpenRouter (`primary_model`, comma-separated `fallback_models`, `temperature`, `usd_hour_cap`, key via `OPENROUTER_API_KEY` env or encrypted `Locker`) or Player2 App, and runs a real JSON completion round-trip (`"Yep, connected!"`) that automatically cascades through `fallback_models` on transient `5xx`/`429` provider faults (while halting cleanly on `401`/`402`).
  - **Static Unique Stripper & Randomized Respawning Chests (`strip_and_seed_containers`):** Strips vanilla static chest/footlocker loot at boot (`takefrom` or adjacent `click now` -> `takeall` -> `closescreen`), excludes Master/Knight robes, rare crystals, and double-blades (`RAID_ONLY_UNIQUES`), and refills world chests with randomized non-unique consumables/weapons/suits on `chest_respawn_sec`.
  - **Respawning Camps & 5-Phase World Bosses:** Neutralizes vanilla zone guards (`Faction::Neutral`), spawns verified global `Faction::Hostile1` camps at `14m..38m` outer coordinates, awards `xp_multiplier`-scaled XP and atomic server-tracked credits (`coopcredits`), and runs a **5-Phase Raid World Boss** (re-enraging with Force VFX + elite add spawns on each `<= 30%` phase threshold before dropping `WORLD_BOSS_UNIQUE_LOOT` via `coopgive` on Phase 5 kill).
  - **Level-8 Jedi Order & Sith Academy Trials:** Enforces a configurable level gate (`jedi_unlock_level = 8` default, preventing Lv-1 reroll exploits). Reaching Level 8 unlocks `!jedi` / `!sith` -> spawns an Order Trial Champion -> defeating it triggers `coopawaken` (`ForceSensitive 116` + starter Force power + `120` FP), grants lightsaber feats (`43`, `55`), and delivers faction robes + lightsaber over ENet.
- **Standalone Arma-Style Runners (`tools/sandbox_server.py`, `tools/sandbox_client.py`):**
  - `sandbox_server.py` wraps `play/fork/host/engine.exe --dedicated` + `--ping-ai` for headless VPS deployments.
  - `sandbox_client.py` launches `play/fork/join/engine.exe --coop-mode free --join <ip:port>` with isolated per-character storage (`local/sandbox-client/<Name>`).
- **Unified Launcher Server/Client Tabs & API (`launcher_app.py`, `launcher_ui.html`):**
  - Tracks `sandbox_server_proc` independently from `game_proc` so both server and client can run simultaneously on one PC.
  - Exposes `GET /api/sandbox/server-status`, `POST /api/sandbox/ping-ai`, `/api/sandbox/start-server`, `/api/sandbox/stop-server`, and `/api/sandbox/connect-client`, rendered in a 3-tab `#sandboxModal` (`Connect Client`, `Dedicated Server (Host / VPS)`, `Quick Local Solo`).

### 8.2 Honest Phase M1 Limits & VPS Deployment Notes
- **Max 8 Human Players per Server Process (`1` Active Zone):** Current `play/fork/host/engine.exe --dedicated` hard-caps connections at `kDedicatedMaxPlayers = 8` and hosts one loaded module (`--dedicated-start-module`) per process; multi-planet seamless server meshing awaits Milestone 2 (`ZoneRedirect 180`).
- **OpenGL Headless VPS Requirement:** `engine.exe --dedicated` still initializes an OpenGL context on startup (`dedicated.md:127-130`); headless Linux/Windows cloud VPS nodes without a GPU require Mesa `llvmpipe` + `xvfb-run` (or equivalent software GL wrapper).
- **NPC Neutralization & Quest Scope:** `SandboxServerDaemon` turns vanilla area guards Neutral to prevent steal-kills on camps, and keeps AI quests inside bounded deterministic schemas (`hunt_camp`, `slay_champion`) so LLMs never fabricate invalid item/XP rewards.

### 8.3 Phase M1 Validation Summary
- `pytest` unit, HTTP, AI fallback, trial, boss & regression suite (post-final-edit): **`52 passed in 22.15s`** (`test_sandbox_server.py`, `test_sandbox.py`, `test_launcher_server.py`, `test_launcher_preflight.py`, `test_talk.py`).
- Live multi-process UDP verification (`tools/dedicated_sandbox_bot_check.py`, `danm13`): **`9 / 9` checks passed** (headless `--dedicated` server + remote `--join` client, `--coop-no-pause` pause block, container strip & randomized reseed, hostile camps + Boss replicated over ENet, camp kill XP synced, Lv-1 `!jedi` refused, Lv-8 `!jedi` Trial awakening `ForceSensitive 116` + `Force Push 23` + `g_w_lghtsbr01` + `g_a_jedirobe01` replicated on Client, 5-phase Boss enrage + `g_w_dblsbr001` unique drop replicated on Client, OpenGL client screenshot `1024x768` verified).
- Browser UI verification (`#sandboxModal` 3-tab Server/Client deck + `⚡ Ping AI` fallback chain + `● Local Dedicated Server ONLINE`): **passed** against `BROWSER_HOST_FACTS` and inspected screenshot.
- Machine-readable telemetry: [2026-11-29-dedicated-sandbox-summary.json](../../validation/2026-11-29-dedicated-sandbox-summary.json).


