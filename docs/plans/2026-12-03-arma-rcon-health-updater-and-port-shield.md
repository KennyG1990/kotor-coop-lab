# Arma-Style Dedicated Server RCON, Health Watchdog, GitHub Auto-Updater & Hardened 1-Click Port Shield

## Architecture & Security Summary
Implemented a full Arma 3-style Dedicated Server Operations & RCON experience inside the Unified Launcher (`kotor-coop`), keeping the Launcher strictly local (`127.0.0.1`) while giving server hosts live visibility into cluster memory, shard ticks, ENet connection health, NPC object IDs, interactive RCON administration, GitHub mismatch detection with 1-click Update & Restart, and a hardened 1-port UDP shield.

### 1. Localhost-Only RCON CLI (`sandbox_cluster.py`, `tools/sandbox_server.py`)
- **`ClusterRconServer`** binds exclusively to `127.0.0.1:0`, writes an ephemeral `secrets.token_hex(24)` token to `rcon.json` (auto-deleted on shutdown), rejects non-loopback callers or invalid `X-Rcon-Token` headers with `403`, and wakes the cluster step loop immediately (`cluster.wait_next_tick`) so RCON commands answer synchronously.
- **Commands**: `help`, `status`, `health`, `shards`, `players`, `npcs [zone]`, `dump <id> [zone]`, `say <text>`, `save`, `revive <player>`, `kick <id|name> [zone]`, `sethp <id> <hp> [zone]`, `kill <id> [zone]`, `restart [reason]`, `update_restart`, and `raw <zone> <cmd>`.
- **`SandboxClusterCoordinator` Watchdog & Telemetry**: Records coordinator + per-shard working-set RAM (`network_access.process_rss_mb` via `K32GetProcessMemoryInfo` / `/proc/{pid}/statm`), shard PIDs, tick stall detection (`> 8s`), ENet ping/ack/resend/reject/violation counts, deduplicated live NPC ID lists (`dumpstate` + `netstatus` legends + `boss` + `camps` + `patrols`), and surfaces exceptions/crashes in `server-status.json` `health`.

### 2. Hardened Single-Port UDP Mux & Safe 1-Click Port Shield (`network_access.py`, `sandbox_cluster.py`)
- **`ClusterUdpMux` Hardening**:
  - Drops malformed/oversized UDP packets (`< 2B` or `> 2048B`), caps active mux sessions (`max_sessions=64`), enforces per-IP PPS rate limiting (`max_pps_per_ip=450`), evicts idle sockets (`90s`), resolves real client IPs from internal proxy ports (`resolve_client_ip`) during cross-shard transfers, and forces `REONE_COOP_LOOPBACK=1` on all backend `engine.exe` shards so only the single muxed UDP port is ever exposed externally.
- **`NetworkAccessManager` & `UpnpPortMapper`**:
  - Strictly validates `is_rfc1918_private_ip` on SSDP `LOCATION` & UPnP control URLs (SSRF defense blocking `169.254.169.254`, loopback, and public hosts), rejects DTD/`<!ENTITY` payloads before XML parsing (XXE defense), allows **UDP game port `[1024, 65535]` only** with a 3600s UPnP lease, revokes UPnP automatically on `atexit` or `stop_sandbox_server()`, masks external IPs (`203.0.***.***`) behind an explicit `Reveal` button, and optionally invokes standard Windows UAC for inbound UDP firewall rules.

### 3. Launcher Security & GitHub Version Monitor (`launcher_app.py`, `launcher_ui.html`)
- **Browser CSRF & DNS Rebinding Guard**: `make_launcher_server` validates `Host` (`127.0.0.1`/`localhost`/`[::1]`), enforces `Content-Type: application/json`, blocks cross-site `Sec-Fetch-Site` / cross-origin requests, and injects a per-session `<meta name="launcher-csrf">` token verified on every browser `POST` (`X-Launcher-Token`).
- **GitHub Mismatch Poller + Update & Restart**: Launcher polls `/api/sandbox/github-status` (`GitHubUpdateManager.check_for_update()` cached 120s) + manual `↻ Check GitHub`, surfaces **`⬆ Update Available!`** (`local_sha -> remote_sha`) with dirty-worktree protection, and wires **`⬆ Update`** / **`⬆ Update & Restart Server`** (triggering `update_restart` cleanly over RCON while holding active clients via `NoticeKind::ServerRestarting`).

## Task Record & Verification (Full Lane)
- **Unit, Integration & Security Tests (`pytest`)**: **`57 / 57` passed** across 7 suites including `tests/test_server_rcon_and_security.py` (Host DNS rebinding `403`, Origin/CSRF token `403`, RCON token `403`, UPnP SSRF `169.254.169.254` & XXE rejection, `ClusterUdpMux` packet drop & real-client-IP transfer resolution, live `ClusterRconServer` NPCs/Health/Rolling-Restart, and local bare-repo GitHub mismatch + dirty-worktree guard + update & restart).
- **Browser Visual Verification (`Model="flash"`)**: Verified rendered `Dedicated Server (Host / VPS)` modal against an isolated live `make_launcher_server` + `ClusterRconServer` instance: GitHub Update banner, 1-Click UPnP Port Shield + `Single-Port UDP Shield` checkbox, Server Health Warning telemetry + RAM/Players/Errors, Active NPC IDs (`Inspect` buttons), and live `npcs` / `health` RCON CLI execution. Inspected `final_step_8.png` and `final_step_14.png` (`0` running `engine.exe` processes).
- **AAR**:
  - *Sustain*: Separating localhost-only token-authenticated RCON + Launcher CSRF/Host guards from the 1-port UDP game mux eliminates attack surface on HTTP/TCP control planes.
  - *Improve Approach*: When `mock` or user actions toggle backend flags (`single_port_mux`), always push the updated server `config` field back into UI checkbox state (`_renderNetworkBox`) rather than syncing only inside full modal open; caught and fixed during browser verification (`final_step_14.png`).
  - *Highest-Risk Evidenced Weakness*: None open (`No evidenced risk delta`).
