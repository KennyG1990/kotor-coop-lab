---
id: SEC-2
title: Launcher, HTTP Security, Command/Git Injection, Directory DoS & RCON Hardening
repo: kotor-unscripted
milestone: v0.9.0-alpha-hardening
status: Done
labels: security, launcher, networking, rcon, spec-sheet, repo:kotor-unscripted
source_ref: kotor-coop/kotor_player2/{launcher_app.py,launcher_ui.html,github_updater.py,sandbox_server.py,sandbox_cluster.py,mmo_directory.py,network_access.py,diagnostics.py}, kotor-coop/tools/server_directory.py
commits: SEC-2 hardening commit on main
validation: Targeted security/launcher suites 87/87 passed; Full pytest 2134 passed, 0 failed; Headless Chromium Playwright CSP & delegated UI check passed (0 page errors, 0 CSP violations, 0 non-favicon console errors); ORPHAN_ENGINE_COUNT=0
---

# [SEC-2] Launcher, HTTP Security, Command/Git Injection, Directory DoS & RCON Hardening

## Problem

`[REPRODUCED]` Security auditing of the Python HTTP surfaces, updater, Launcher UI, RCON server, and public directory revealed multiple remote/local exploit chains:
1. `pick_folder_dialog` (`launcher_app.py:90-118`) and `create_desktop_shortcut` (`160-171`) escape only ASCII `'` when formatting PowerShell 5.1 `-Command` single-quoted strings, allowing Unicode smart-quote (`\u2018`/`\u2019`/`\u201a`/`\u201b`) command-injection breakout.
2. `github_updater.py:209, 639` passes unvalidated `github_remote_url`, `github_repo`, and `github_branch` directly to `git ls-remote` / `git fetch` without `--` option termination or HTTPS scheme verification (`--upload-pack=...` RCE).
3. `launcher_app.py:1395-1519, 1637-1647` only checks `X-Launcher-Token` inside `if origin:` (allowing unauthenticated CSRF POSTs without `Origin`), skips `hmac.compare_digest`, omits port matching on `Host` and CSP/`X-Frame-Options: DENY` headers, exposes blind `GET /api/sandbox/directory?url=` SSRF and `GET /api/check-source?path=` UNC/SMB NTLM leakage (plus unguarded redirects in `mmo_directory.py`, `network_access.py`, and `github_updater.py`), allows `http://127.0.0.1:@evil.com` in `/api/open-url`, leaks cleartext server `password` in `/api/state`/`server-status`, and omits `rcon.json`/Locker/diag-token secrets in `export_bug_report_zip` (`diagnostics.py:855-872`).
4. `launcher_ui.html:2065, 2302, 2374-2376, 3179` embeds `escapeHtml(...)` inside single-quoted inline `onclick` JS string literals (attribute-context XSS on remote OpenRouter model/status strings).
5. RCON & Public Directory hardening gaps (`sandbox_cluster.py:2228-2335`, `mmo_directory.py:97-398`): RCON misses `raw dedicated` shutdown checks, bounds on `_rcon_queue`, `Content-Length` try/catch + JSON `dict` check, strict `Host` validation, DPAPI/ACL protection for diagnostic tokens, and `hmac.compare_digest`; Public Directory lacks socket timeouts (`HTTP/1.1` Slowloris DoS), constant-time token checks, hostname/RFC1918 spoofing guards, and random non-squattable `server_id` issuance.

## Scope & Target Functions

- `kotor-coop/kotor_player2/launcher_app.py`: `pick_folder_dialog`, `create_desktop_shortcut`, `_check_host_header`, `_check_post_security`, GET endpoints (`/api/sandbox/directory`, `/api/check-source`, `/api/state`, `/api/sandbox/server-status`), `/api/open-url`, `Content-Length` handling, security response headers
- `kotor-coop/kotor_player2/launcher_ui.html`: replace inline `onclick` string interpolations with `data-*` attributes + delegated `addEventListener`
- `kotor-coop/kotor_player2/github_updater.py` & `sandbox_server.py`: `SandboxServerConfig.clean()` + HTTPS remote / branch / `--` CLI hardening + redirect validation
- `kotor-coop/kotor_player2/mmo_directory.py`, `network_access.py`, `diagnostics.py`, `sandbox_cluster.py`: SSRF redirect handler, socket timeouts, `hmac.compare_digest`, anti-spoofing/anti-squatting IDs, RCON hardening, and unified secret scrubbing in `export_bug_report_zip`

## Design & Contracts

- Enforce unconditional `X-Launcher-Token` via `hmac.compare_digest` on all mutating and sensitive local endpoints, strict `Host` (matching bound loopback host + port), strict `urlparse` checks rejecting userinfo/private IPs/non-HTTP(S) schemes on both initial URLs and HTTP redirects, and CSP `frame-ancestors 'none'` + `X-Frame-Options: DENY`.
- Eliminate shell/PowerShell string interpolation (`env` vars / validated paths) and validate git remote/branch/repo tokens before passing `--` to git subprocesses.
- Scrub all secrets consistently across `collect_diagnostic_bundle`, `export_bug_report_zip`, and `/api/state` / `/api/sandbox/server-status` (`public_snapshot` omitting cleartext server password).

## Acceptance Criteria

- All CSRF, smart-quote PowerShell injection, `--upload-pack` git injection, SSRF redirect, `/api/open-url` userinfo, RCON `raw dedicated`, and Slowloris socket-timeout exploit paths fail closed with HTTP `400`/`403`/`413` or validation errors.
- Launcher Web UI model assignment and RCON quick buttons function cleanly with zero inline JS string interpolation and pass Chromium DOM + console checks.

## Negative & Edge-Case Checks

- Sending `POST` without `Origin` and without valid `X-Launcher-Token`, oversized or non-numeric `Content-Length`, `Host: evil.com`, UNC path `\\attacker\share`, `http://127.0.0.1:@attacker.com`, `github_remote_url=--upload-pack=calc.exe`, or smart-quote `initial_dir` returns explicit rejection with zero subprocess/network side effects.

## Validation

- Security unit/integration tests in `tests/test_server_rcon_and_security.py`, `tests/test_launcher_server.py`, and updater/directory test suites + Chromium UI verification of `launcher_ui.html`.
