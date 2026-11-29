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
