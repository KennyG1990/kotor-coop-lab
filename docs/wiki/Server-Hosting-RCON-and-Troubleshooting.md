# Server Hosting, RCON & Troubleshooting

## 1. Running the Dedicated MMO Cluster (Mini PC / Host PC)

Launch `KotOR Unscripted.exe` -> **Multiplayer Sandbox Server**:
* **Galaxy Mode:**
  * `Pure KotOR I (k1)`: Lv 1–20, classic K1 worlds & Star Forge Malak Lv 20 (zero K2 files required).
  * `Combined Galaxy (combined)`: KotOR I + KotOR II (`--k2merge 1`), cross-epoch Ebon Hawk/ferry travel, Lv 15 Prestige Classes, Dxun/Nar Shaddaa HQs, and Lv 50 Sith Triumvirate + Twin Revan raids.
* **1-Click Safe Server Access & Port Shield:**
  * **Single-Port UDP Shield (`27015` / configured port):** Keeps all backend planet shards bound to `127.0.0.1` so only **ONE public UDP port** needs router/UPnP forwarding!
* **Automatic Hardening Flags:** Dedicated shards launch automatically with `--coop-no-pause` and `--coop-no-story`, and clients automatically sync `SessionFlags`.

---

## 2. Arma-Style Live RCON Console

Inside the Server Dashboard RCON panel (`127.0.0.1` localhost admin only):

| RCON Command | Purpose |
|---|---|
| `help` / `?` | List all RCON admin commands |
| `status` | Server uptime, LAN IP/port, UDP mux mode, total RAM MB, shard & player counts |
| `health` | Coordinator health, tick stalls, ENet errors, mux drops & recent log tail |
| `shards` | List active planet shards with PID, UDP port, RAM, tick rate & NPC counts |
| `players` | List online players with ping, acks, resends & rejections |
| `npcs [zone]` | List tracked NPC/boss/camp IDs, roles, HP and `(x, y, z)` coordinates |
| `dump <obj_id> [zone]` | Dump full live engine JSON state of any object ID |
| `say <message...>` | Broadcast `[SERVER] <message>` to every active planet shard |
| `save` | Force-save player vaults (`players.json`) and dedicated world state across all shards |
| `revive <player>` | Revive a downed player on their current shard |
| `kick <id\|name> [zone]` | Disconnect a player from a shard |
| `sethp <id> <hp> [zone]` | Set an NPC's HP directly |
| `kill <id> [zone]` | Defeat an NPC by object ID |
| `restart [reason]` | Rolling restart warning all connected players |
| `update_restart` | Pull fast-forward GitHub update (or launch release auto-updater on packaged installs) + rolling restart |
| `diag` | Write sanitized System Info + Engine log bundle and generate a 1-click GitHub Issue URL |

---

## 3. Packaged In-App Auto-Updater & Clean Shutdown
* Packaged Windows installs (`KotOR-Unscripted-Setup-*.exe`) check GitHub `/releases/latest` automatically inside **Multiplayer Sandbox Server -> Check GitHub** (no Git installation required).
* Clicking **Install `<release>`** downloads the signed `KOTORUNS` setup `.exe` to a temporary folder, cleanly stops any running Launcher/server inside the install directory, updates files in place, and relaunches the updated Launcher.
* Closing the chromeless Launcher window automatically exits the background Python host once the browser heartbeat stops (unless a game or dedicated server child process is running).

## 4. Crash Diagnostics & GitHub Reporting

If a shard fails to boot (`EXITED (1)` / `TimeoutError: Dedicated shard control port did not open`):
1. Click **Report Crash on GitHub** in the Server Dashboard (or type `diag` in RCON).
2. A sanitized bundle (CPU, RAM, OS, KotOR I/II path checks, `engine.json` build SHA, and sanitized `dedicated-engine.log` tails — with local usernames/secrets scrubbed) opens directly as a pre-filled GitHub Issue URL for `KennyG1990/kotor-unscripted`.

---

## 4. Quick Player Troubleshooting

* **Can't pause combat (`Space` does nothing):** Intended! Zero-Pause MMO mode prevents any single player from freezing the shared world.
* **Shattered Mirror won't summon Revan:** Check `!echoes` and make sure `4/4` Echo Beacons around the chamber are lit, AND ensure at least `2` players stand simultaneously in the Left Cyan and Right Red Pads during the 5.5s ritual.
* **Can't enter `raid_ravager` / `raid_trayus` / `raid_revan`:** Verify the server is running `--galaxy-mode combined` (or `k2`) and every player in your party is **Level 50**.
* **Stuck on terrain:** Type `!unstuck` in HoloChat to warp safely back to the shard hub anchor.
