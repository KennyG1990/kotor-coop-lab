---
id: VPS-2
title: Hetzner and Remote PC Combined K1+K2 Deploy Kit and WAN Client Probe
repo: kotor-coop
milestone: v0.8.0-mmo-hardening
status: Done
labels: ops, linux, dedicated-server, qa
source_ref: kotor-coop/tools/vps/{setup_hetzner_ubuntu.sh,sync_game_data.ps1,xvfb-kotor.service.template,kotor-unscripted-mmo.service.template,README.md}, kotor-coop/tools/wan_client_probe.py
commits: kotor-coop Wave 20
validation: VERIFIED locally (sync_game_data.ps1 -DryRun + negative check; wan_client_probe.py --dry-run + live Combined K1+K2 mux probe + build_mismatch negative check). Live Hetzner WAN probe awaits remote host deployment.
---

# [VPS-2] Hetzner and Remote PC Combined K1+K2 Deploy Kit and WAN Client Probe

## Problem

`[REPRODUCED]` Standing up `KotOR: Unscripted` on an external Ubuntu Hetzner VPS or a secondary test PC with Combined K1+K2 data currently requires manual dependency installation, custom Mesa/Xvfb service wiring, ad-hoc retail data copying (risking uploading saves or secrets), and has no headless single-command WAN client verification tool that fast-fails on `BuildMismatch` or `FilesMismatchK1`.

## Scope & Target Functions

- `kotor-coop/tools/vps/setup_hetzner_ubuntu.sh`: Ubuntu 24.04 bootstrap (deps, engine+shaderpack build, `.so` bundling, `linux_sha256` manifest update, optional UFW + systemd setup)
- `kotor-coop/tools/vps/xvfb-kotor.service.template` & `kotor-coop/tools/vps/kotor-unscripted-mmo.service.template`: headless software-GL systemd units
- `kotor-coop/tools/vps/sync_game_data.ps1`: least-privilege PowerShell `ssh`/`scp` retail data sync (`chitin.key`, `dialog.tlk`, `data/`, `modules/`, game `.exe` only — never `saves/`) with `-DryRun`
- `kotor-coop/tools/vps/README.md`: operator runbook for Hetzner Ubuntu VPS and second home PC (Windows/Linux over OpenSSH/Tailscale)
- `kotor-coop/tools/wan_client_probe.py`: isolated headless Combined K1+K2 client verifier with `--dry-run`, fast rejection detection, OpenGL frame capture, and scrubbed JSON output
- `kotor-coop/tests/test_vps_portability_and_deploy.py`

## Design & Contracts

- Default target mode is `combined` (KotOR I + KotOR II systems merge) listening behind `ClusterUdpMux` on UDP port `27016` (`--single-port-mux --public-host <ip>`) so only `22/tcp` and `27016/udp` need external firewall exposure.
- All deploy templates, shell scripts, and probe outputs keep zero hardcoded public/private IPs, tokens, or personal Windows usernames; shell scripts maintain strict LF (`\n`) endings and cap `--jobs` at `8`.
- `wan_client_probe.py` validates `--host <ip:port>`, supports `--dry-run`, inspects `engine.log` alongside `netstatus` during polling to fast-fail on handshake rejections (`BuildMismatch`, `FilesMismatchK1`, `BadPassword`, `ProtocolMismatch`), captures optional PNG screenshots, and cleans up isolated child processes deterministically.

## Acceptance Criteria

- `sync_game_data.ps1 -DryRun` validates local K1+K2 directories and prints exact non-destructive `ssh`/`scp` commands without transferring saves or secrets.
- `setup_hetzner_ubuntu.sh` parses `--combined`, `--port 27016`, `--single-port-mux`, `--k1-dir`, `--k2-dir`, and `--public-host` cleanly with LF line endings and zero hardcoded credentials.
- `wan_client_probe.py` passes against a live Combined K1+K2 `--single-port-mux` server, captures a valid non-black OpenGL PNG frame, and cleans up with `0` orphan engine processes.

## Negative & Edge-Case Checks

- `sync_game_data.ps1` exits non-zero cleanly when `chitin.key` is missing in `-K1Dir` or `-K2Dir`.
- `wan_client_probe.py` exits non-zero cleanly on malformed `--host` values (missing port or out-of-range port `> 65535`).
- Against a live Combined K1+K2 `--single-port-mux` server, running `wan_client_probe.py` with `REONE_COOP_BUILD_ID=mismatch-test-999` fast-fails with non-zero exit code and reports `BuildMismatch` rather than hanging until timeout.

## Validation

- `pytest tests/test_vps_portability_and_deploy.py tests/test_spec_sheets.py tests/test_diagnostics_and_crash_reporter.py tests/test_qa_launcher_and_udp_mux.py -q`: `23 passed in 18.78s` (covering LF-only bash/systemd templates, `sync_game_data.ps1 -DryRun` positive + missing-`chitin.key` negative rejection, and `wan_client_probe.py --dry-run` positive + invalid-endpoint negative rejection).
- Live Combined K1+K2 `--single-port-mux` `tools/wan_client_probe.py`: positive probe reached `screen=in_game`, `module=manm26aa`, `paused=false`, captured `vps-wan-probe-combined-manm26aa.png` (visually verified), cleaned temp dirs, and negative `REONE_COOP_BUILD_ID=mismatch-test-999` fast-failed with `reject_reason=build_mismatch` (`ORPHAN_ENGINE_COUNT=0`).
- External WAN soak & Ubuntu 24.04 build execution run on the user's Hetzner VPS or second test PC once retail data is synced via `sync_game_data.ps1`.
