# KotOR MMO World Systems: Hostile NPC Barks, Native 4K/Refresh Support, 4-Phase Day/Night Cycle & Non-Disconnecting Server Auto-Update

## Scope & Honest Architectural Notes
1. **Hostile NPC Voice + Overhead Combat Speech (`CreatureBark`):**
   - Hybrid design: `Creature::ensureFallbackSoundSet()` resolves missing NPC voice `.ssf` sets from `soundset.2da` (matching droids, female NPCs, Sith/Dark Jedi, Mandalorians, Tuskens, and Republic soldiers) so native positional 3D KotOR voice clips trigger automatically alongside `FloatingText::addSpeech()` styled overhead pills (`HostileSpeech`, `BossSpeech`, `AllySpeech`).
   - Replicated host -> client via `NoticeKind::CreatureBark` (`<hostId>|<soundEntry>|<style>|<duration>|<text>`) and driven both automatically in C++ (`Creature::bark()` -> `CoopSession::hostNotifyAutoCombatBark` with 3.5s global / 9.0s per-creature cooldown) and situationally from Python (`SandboxServerDaemon._poll_hostile_combat_barks` + Boss Force Ward callouts, 3.0s shard / 9.0s per-NPC cooldown). Beasts (`kath`, `kinrath`, `tukata`, `wraid`, `rakghoul`, `krayt`, `rancor`) emit native `.ssf` growls without synthetic English subtitles.
   - Note on trade-off: Synthesizing arbitrary new spoken WAVs at runtime would require an external TTS service; pairing KotOR's 3D positional `.ssf` soundsets with contextual floating overhead pills delivers native audio + readable MMO callouts offline with zero external audio cost.

2. **Native 4K / 2K / Ultrawide Resolutions & Monitor Max Refresh Rate:**
   - `GraphicsOptions::refreshRate` defaults to `0` (automatically picks highest supported monitor Hz from `SDL_GetDesktopDisplayMode` / `SDL_GetFullscreenDisplayModes`).
   - `Window::queryDisplayModes()`, `Window::maxMonitorRefreshRate()`, `Window::applyDisplayMode()`, and `Window::displayModesJson()` expose live resolution + refresh enumeration (`displaymodes` console command + `optresolution` `LB_RESOLUTIONS` list with curated `3840x2160`, `3440x1440`, `2560x1440`, `1920x1080`, `1280x720` entries).
   - `IContext` / `Context` routes framebuffer `0` through an offscreen `_presentFbo` (`GL_RGBA8` + `GL_DEPTH24_STENCIL8`) whenever requested render resolution differs from physical drawable `GL_BACK` size, downsampling smoothly via `Context::presentToWindow()` and reading `_presentFbo` in `captureScreen()` so native `3840x2160` (`4K UHD`) and `2560x1440` (`2K QHD`) render cleanly without OS window clamping.

3. **Synchronized 4-Phase Day/Night Cycle (`WorldClock`):**
   - `SceneGraph::render` continuously solves **Dawn -> Midday -> Golden Dusk -> Starlit Night** across a configurable cycle duration (`dayNightCycleSeconds`, default `1200s`) or pinned solar hour (`dayNightHour` `0..24`), driving sun/lunar shadow vectors, zenith/horizon sky gradients, dusk godrays, fog tint, and ambient light while preserving playable silver-blue moonlight and activating `glsl/i_sky.glsl` twinkling stars at night.
   - Replicated host -> client via `NoticeKind::WorldClock` and controllable live via `!time` / `!settime <0..24 | dawn|day|dusk|night>` and `coopsandbox set_time`. Default `tools/sandbox_client.py` launches with `--enhanced 1` so atmospheric sky/stars/godrays render out of the box (`--retail` opts out).

4. **GitHub Auto-Update & Rolling Server Restart Without Client Disconnect:**
   - Opt-in `GitHubUpdateManager` (`kotor_player2/github_updater.py`) checks GitHub commits REST API or `git ls-remote`, checks ancestry (`merge-base --is-ancestor`) to avoid spurious downgrades, refuses updates over dirty tracked worktrees unless `allow_dirty=True`, and applies fast-forward pulls (`git merge --ff-only`).
   - `SandboxClusterCoordinator.perform_rolling_update_restart()` saves `players.json` + `dedicated save`, broadcasts `NoticeKind::ServerRestarting` + `Bye{"server_restarting:<eta>|<reason>"}`, applies clean Git update, and reboots the gateway on the exact same UDP port.
   - Clients stay `InGame` (`ClientState::Reconnecting`, `1500ms` retry cadence, `180s` deadline), display the modal `HUD::renderCoopReconnectOverlay()` banner (`SERVER UPDATING - HOLDING YOUR CONNECTION`), re-submit guest state on `Welcome`, and cleanly rebind entities via `_hostRestartedPendingModule` (`hostRestartRejoins`).
   - Operational caveat: source/script/config updates apply automatically across restarts; C++ native fork binary updates require either rebuilding or attaching a signed release binary bundle.

## Verification Coverage
- C++ Release Build (`create_shaderpack`, `engine`, `tests`) + staging (`stage_engine.py`): clean exit `0`.
- C++ GTests (`*Dedicated*:*Coop*:*Protocol*:*Roundtrip*:*NetCoverage*:*StepF*:*Tactical*:*GateG1*:*Creature*:*Shader*:*Preset*:*Graphics*`): **479/479 passed** across 94 suites.
- Python PyTest (`tests/test_sandbox_server.py`, `tests/test_window.py`): **19/19 passed**, including negative `dirty_worktree` block and bark cooldown suppression.
- Live isolated hidden-engine harness (`tools/mmo_world_systems_harness.py`): **4/4 live systems & visual captures verified** (`3840x2160` 4K UHD capture, 4-phase Dawn/Midday/Dusk/Night palette shifts, replicated Dark Jedi overhead bark pill, and live Git remote commit auto-update rolling restart without client disconnect returning to exact coordinates `[176.03, 111.53, 1.46]`).
