# 16-Player Multi-Shard Independent Pseudo-MMO Architecture

Date: 2026-12-01  
Branch targets: `kotor-coop` (`self-directed-build`) + `kotor-coop-player2` (`self-directed-levelup`)  
Status: Implemented and verified via C++ GTests (326/326), Python unit tests (22/22), live 7-process multi-shard integration harness (7/7), and Launcher UI verification.

---

## 1. Problem Statement

Two architectural limits previously prevented the dedicated sandbox server from feeling like independent simultaneous playthroughs for up to 16 players:

1. **Single-Module Travel Lock:** A single `engine.exe --dedicated` process loads one `.mod` area at a time, so `!travel <zone>` warped the entire server together rather than letting Player A visit Korriban while Player B stayed on Dantooine.
2. **Legacy Story Coupling & Combat Crutches:**
   - Dedicated server capacity peaked at 8 (`kDedicatedMaxPlayers = 8`).
   - Vanilla `updatePartyVitality()` could trigger host-wide `Party Defeated` resets when guests or host anchors dropped.
   - `sandbox_server.py` manipulated creatures through selection-dependent console commands (`selectobjectbyid` / `selectleader` / `giveloot` / `coopgive`) and applied an artificial `last_second_wind_at` combat heal (`hp <= 35 -> 85`).
   - Vanilla boss/story scripts (e.g., `g_bandon` opening `k_h_bandon` `Screen::Conversation` on `korr_m33aa`) could lock `_standInPause = "conversation"` and block guest spawns shard-wide.

---

## 2. Multi-Shard & Transfer Architecture

### 2.1 16-Player Engine Capacity (`kotor-coop-player2`)
- Raised `kDedicatedMaxPlayers` in `include/reone/game/dedicated.h` from `8` to `16` and added `kDedicatedDefaultPlayers = 8`.
- Kept `startCoopSession` (`src/libs/game/coopgame.cpp`) bounded to `1..16` on direct UDP (`launch.service.empty()`) while preserving the `7`-client cap when using `--coop-server` join-code relay.
- Updated CLI validation and range clamping (`--coop-max-players`) across `src/libs/game/dedicated.cpp` and `src/apps/engine/optionsparser.cpp`.

### 2.2 Per-Client Shard Handoff (`NoticeKind::Redirect`)
- Added `NoticeKind::Redirect = 6` (`include/reone/net/protocol.h`, `src/libs/net/protocol.cpp`).
- Added `resolveCoopRedirectAddress(dialAddress, targetAddress)` so a cluster host can emit `:port` (resolved against the client's existing server IP/hostname for WAN/LAN play) or an explicit `host:port`.
- Client poll (`Game::update()` -> `CoopSession::takePendingRedirect()` -> `Game::redirectCoopClient()` in `src/libs/game/game.cpp` and `src/libs/game/coopgame.cpp`):
  1. Flushes `GuestCharacter` state to disk (`flushClientGuestSave()`).
  2. Tears down the old shard connection (`endCoopSession()`).
  3. Immediately opens a fresh client ENet session to the resolved destination shard using the player's preserved name/password and local `GuestCharacter` save.

### 2.3 Demand-Paged Planet Coordinator (`kotor_player2/sandbox_cluster.py`)
- `SandboxClusterCoordinator` boots the Gateway shard on the configured primary UDP port (up to 16 players) and demand-pages secondary per-zone shards on dynamic UDP ports as players invoke `!travel <zone_id>`.
- **Shard Reuse:** Subsequent players traveling to an already-live zone (e.g., Dantooine -> Korriban) redirect to that same live shard UDP port and play in the same world instance.
- **Persistent Shared Player Ledger:** Uses a shared threading lock (`shared_players_lock`) around `players.json` across shards so progression, class lock, home district, and Jedi/Sith trial rank persist across planet transfers.
- **Idle Hibernation:** Non-gateway shards shut down cleanly after a 30s join grace window + `idle_shard_ttl_sec` (default 180s) with 0 connected clients.
- **Aggregated Status:** Publishes `server-status.json` combining active shards, player counts, and recent cluster events for the Launcher HUD.

---

## 3. Clean Server API, Solo D20 Balance & Story Isolation

### 3.1 Dedicated Anchor Protection & Zero Global Wipe
- `CoopSession::hostUpdateDedicated()` (`src/libs/game/coopdedicated.cpp`) enforces `immortal=true` and `Faction::Neutral` on the hidden host anchor (`actualPlayer()`).
- `Module::updatePartyVitality()` (`src/libs/game/object/module.cpp`) suppresses `_game.onPartyDefeated()` on dedicated hosts so individual player deaths never wipe or reset other players.

### 3.2 Atomic `coopsandbox` Console API (`src/libs/game/coopfree.cpp`)
Replaces selection-stateful console scripting with structured JSON-returning subcommands:
- `init_host`: Neutralizes host dummy avatar and reports module/leader state.
- `spawn <tpl> <x> <y> <z> <faction> [hp_override]`: Spawns mobs/bosses/champions without touching player selection.
- `grant <who> <xp> <credits> <items_csv>`: Atomically awards XP, credits, and comma-separated blueprint items and syncs `GuestCharacter` + sheet + inventory.
- `move <who> <x> <y> <z> [hp]`: Lands the guest safely at district/sanctuary coordinates.
- `revive <who> <x> <y> <z> [hp_pct]`: Resurrects (or restores from in-place corpse respawn), clears combat/actions, moves to sanctuary, and notifies the client.
- `redirect <who> <addr>`: Saves/syncs `GuestCharacter`, dispatches `NoticeKind::Redirect`, despawns the source avatar, and retires the source rejoin token so returning later reloads cleanly from the client's synced save.
- `set_faction <obj_id> <faction>` & `kill <obj_id>`: Safe hub pacification and server moderation/testing primitives.

### 3.3 True 1x Balance & Individual 3s Medbay Evacuation
- Shards boot with `--coop-enemy-scaling 0.0` (`sandbox_cluster.py`) so unscaled 1x KotOR D20 pacing stays balanced for solo roamers without `last_second_wind_at` combat HP overrides (removed from `kotor_player2/sandbox_server.py`).
- When a player falls in combat, `SandboxServerDaemon._update_combat_and_spawns()` tracks `_downed_players[name]` (`at`, `gid`). Because C++ `hostSyncGuest` clamps `currentHp >= 1` when a decayed guest puppet respawns ~2s later, the daemon preserves the countdown if `gid` changes or `hp <= 1` until 3.0s elapses, then invokes `coopsandbox revive` to return the player to their home district at full health.
- **Stray Story Dialog Prevention:** Replaced `g_bandon` in `BOSS_BY_ZONE` (`korr_m33aa`, `korr_m36aa`) with non-conversational `'g_darkjedi005'`, and added `_clear_story_blockers(dump)` in `SandboxServerDaemon` to clear stray vanilla `movie`/`conversation` states via `skipmovie`, `autoskipenable`, and `pickreply 0`.

---

## 4. Verification Summary

| Layer | Scope | Result |
|---|---|---|
| C++ Unit / Protocol Tests | `*Dedicated*:*Coop*:*Protocol*:*Roundtrip*:*StepF*` | 326 / 326 passed |
| Python Unit Tests | `test_sandbox_server.py`, `test_sandbox.py`, `test_launcher_preflight.py`, `test_launcher_server.py` | 22 / 22 passed |
| Live 7-Process Multi-Shard Harness | 3 dedicated shards (`danm14aa`, `korr_m33aa`, `tat_m17aa`) + 4 simultaneous clients, split `!travel`, shard reuse, 1x D20 combat + Lv 2 level-up, solo death Medbay evac, dual 1080p live captures | 7 / 7 passed |
| Engine Integrity & Launcher UI | Fork SHA-256 preflight + live browser check of Dedicated Server `Max Players (1–16)` | Passed |
