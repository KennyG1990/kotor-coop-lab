---
id: DEPLOY-1
title: One-Click Main-Screen GitHub Auto-Updater, Pre-Release Fallback, and Single-Command Release Publisher
repo: kotor-coop
milestone: v0.8.0-release-readiness
status: Done
labels: enhancement, launcher, deployment
source_ref: kotor-coop/kotor_player2/{github_updater.py,launcher_app.py,launcher_ui.html}, kotor-coop/tools/{publish_release.ps1,push_and_sync_github.ps1}
commits: 857d335 (main)
validation: 19 passed (test_server_rcon_and_security + test_launcher_server), browser live click (final_step_4.png)
---

# [DEPLOY-1] One-Click Main-Screen GitHub Auto-Updater, Pre-Release Fallback, and Single-Command Release Publisher

## Problem

Running an installed Windows Launcher (`KotOR Unscripted.exe`) on a dedicated Mini PC failed to detect or install newer updates from GitHub for four compounding reasons:
1. `/releases/latest` returns HTTP `404` whenever a repository has only pre-releases (such as `v0.6.0-rc1`), causing packaged installs to fail update detection silently.
2. GitHub update status and buttons were buried inside the Dedicated Server modal (`#sbxGithubBanner`), with no automatic check on Launcher startup or 1-click update prompt on the main Deck screen.
3. No semver downgrade guard protected `release_tag` comparisons (`local_tag != latest_tag` treated older GitHub releases as updates if a local build was ahead).
4. Windows `http.sslBackend=schannel` blocked git network pushes (`SEC_E_UNTRUSTED_ROOT`), and there was no single-command script to package (`package.py`), push both repositories + tag, and publish the GitHub Release asset bundle together.

## Scope & Target Functions

- `kotor-coop/kotor_player2/github_updater.py`: add `parse_release_tag` / `is_release_newer`, add HTTP `404` fallback from `/releases/latest` to `/releases?per_page=10` (filtering drafts and preferring releases with verified `KotOR-Unscripted-Setup-*.exe` assets), and enforce semver downgrade refusal.
- `kotor-coop/kotor_player2/launcher_ui.html`: add `#mainUpdateBanner` on the main Launcher Deck (`deck-panel`), `#sideCheckUpdateBtn` (`#sideUpdateTag`) in the sidebar Command Deck, automatic `/api/sandbox/github-status` check on `firstLoad` inside `pollState()` plus 5-minute background polling, and 1-click `applyGithubUpdateFromMain()`.
- `kotor-coop/tools/publish_release.ps1` & `push_and_sync_github.ps1`: orchestrate `package.py --version <tag> --release-tag <tag>`, `git -c http.sslBackend=openssl` divergence checks + push for both repos, `gh release create/upload`, and spec-sheet sync.

## Design & Contracts

- Stable releases always win over pre-releases (`v0.8.0 > v0.8.0-rc1`); `/releases?per_page=10` runs only on HTTP `404` from `/releases/latest`, respecting `ALLOWED_DOWNLOAD_HOSTS` SSRF checks on both initial and redirect URLs.
- Main-screen `#mainUpdateBanner` stays hidden (`display:none`) when up to date or offline so daily launches remain uncluttered, appearing immediately whenever `upd.ok && upd.update_available` is true, and routes `applyGithubUpdate(Boolean(srv.running))` so Mini PCs running a server restart cleanly while standalone clients unpack & relaunch without starting a dedicated server.
- `publish_release.ps1` preserves pre-existing Mini PC/client user data implicitly through `KotOR-Unscripted-Setup-<tag>.exe --unpack-to <root> --stop-running --save-install-dir --delay-ms 1500` (which excludes `local/`, `saves/`, and retail KotOR assets).

## Acceptance Criteria

- Packaged installs against a GitHub endpoint with only pre-releases (`/releases/latest` returning `404`) fall back cleanly to `/releases?per_page=10`, download + verify `KOTORUNS`, and launch `--unpack-to` cleanly.
- Packaged installs running a newer tag (`v0.7.0`) than GitHub (`v0.6.0-rc1`) report `update_available=False` (`ahead_of_release`) instead of downgrading.
- Opening `launcher_ui.html` automatically queries GitHub status and renders `#mainUpdateBanner` on the main Deck + `⬆ Ready` in `#sideCheckUpdateBtn`, triggering `/api/sandbox/apply-update` in one click.
- `publish_release.ps1 -Tag v0.8.0 -DryRun` exits `0` showing exact package/push/release/sync commands.

## Negative & Edge-Case Checks

- Disallowed download redirect hosts and corrupt non-`KOTORUNS` payloads are rejected without launching an executable.
- `/releases/latest` `404` paired with empty or draft-only `/releases?per_page=10` returns cleanly (`no_published_releases`) without crashing.
- Running `publish_release.ps1` when `origin/main` has unmerged commits aborts before force-pushing (`is-ancestor` guard).

## Validation

- Unit tests in `tests/test_server_rcon_and_security.py` covering semver parsing, downgrade protection, and `/releases/latest` 404 fallback + draft filtering.
- `tests/test_launcher_server.py` + `tests/test_spec_sheets.py` + `tools/publish_release.ps1 -Tag v0.8.0 -DryRun`.
- Live rendered Launcher UI verification via `browser` subagent confirming main-screen `#mainUpdateBanner` visibility and 1-click update trigger.
