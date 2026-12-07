---
id: DEPLOY-2
title: Unified Monorepo Consolidation (`kotor-unscripted`) and Pure-Python GitHub Release Publisher
repo: kotor-unscripted
milestone: v0.8.0-release-readiness
status: Done
labels: enhancement, deployment, infrastructure
source_ref: engine/, tools/publish_release.py, tools/package.py, tools/publish_release.ps1, .github/workflows/ci.yml
commits: f538a0d (main, tag v0.7.0)
validation: 880/880 C++ build, 46/46 GTests, 53/53 pytest, live v0.7.0 Latest Release HTTP 200 + Setup EXE unpack exit 0
---

# [DEPLOY-2] Unified Monorepo Consolidation (`kotor-unscripted`) and Pure-Python GitHub Release Publisher

## Problem

Development was fragmented across two backwards-named GPL-3.0 repositories (`KennyG1990/kotor-coop-lab` for Python + Player2 AI and `KennyG1990/kotor-coop-player2` for the C++ engine), multiple stale topic branches and `openrouter-check-*` tags, and manual binary staging. Worse, `tools/publish_release.ps1` relied on `gh.exe`, which fails on Windows hosts with custom TLS roots (`x509: certificate signed by unknown authority`), leaving GitHub stuck at `v0.6.0-rc1` (a pre-release whose `/releases/latest` returns HTTP 404).

## Scope & Target Functions

- Subtree-merge the full `kotor-coop-player2` (`main`) C++ engine history into `engine/` inside the single monorepo (`KennyG1990/kotor-unscripted`, branch `main`), remove nested `engine/.github`, add `/engine/build*/` ignores, and isolate `pytest.ini` (`testpaths = tests`).
- `tools/package.py`: read `ENGINE_SOURCE = ROOT / 'engine'` cleanly with legacy `CMakeCache.txt` fallback for vcpkg license discovery, and record `repo='KennyG1990/kotor-unscripted'` in `build-version.json`.
- `kotor_player2/diagnostics.py`, `github_updater.py`, `sandbox_server.py`, `tools/vps/*`, `tools/*github*.ps1`: switch default repo slug to `KennyG1990/kotor-unscripted` (relying on GitHub rename redirects for old clients) and single-branch `main`.
- `tools/publish_release.py` (+ `tools/publish_release.ps1` wrapper): replace `gh.exe` calls with pure-Python `urllib` REST calls using `git credential fill` / env tokens and `git -c http.sslBackend=openssl`, publishing non-prerelease Latest releases by default (`make_latest='true'`) with idempotent asset replacement.
- `.github/workflows/ci.yml` & `.github/workflows/sync-wiki.yml`: unified Python pytest + Linux Ubuntu 24.04 C++ GTest workflow on `main`.

## Design & Contracts

- Both upstream `reone`/`McChaffeeFAF/kotor-coop` attribution and GPL-3.0 notices (`NOTICE.md`, `engine/NOTICE.md`, `engine/COPYING`, `engine/CONTRIBUTORS`) stay intact so `tools/package.py` produces a fully compliant `LICENSES/` bundle from `engine/`.
- `tools/publish_release.py` enforces strict semver tags (`TAG_RE`), owner/repo validation (`REPO_RE`), clean tracked worktree checks unless `--allow-dirty`, `merge-base --is-ancestor` divergence protection, and safe asset re-upload (`DELETE` existing matching asset before `POST`).
- `KennyG1990/kotor-coop-lab` is renamed to `KennyG1990/kotor-unscripted` (preserving automatic HTTP redirects from old `v0.6.0-rc1` clients), while `KennyG1990/kotor-coop-player2` is archived with a pointer to `engine/`.

## Acceptance Criteria

- C++ engine configures and compiles from `engine/build` (`cmake --build engine/build --target engine tests --parallel 8`) with `CraftForgeTest.*`, `NetRoundTrip.*`, and `CoopDedicatedSessionTest.*` passing 100%.
- `tools/package.py` produces `KotOR-Unscripted-Setup-v0.7.0.exe` using `engine/` licenses/sources and unpacks cleanly with `build-version.json` showing `repo == 'KennyG1990/kotor-unscripted'` and `release_tag == 'v0.7.0'`.
- Live `https://api.github.com/repos/KennyG1990/kotor-unscripted/releases/latest` (and redirected `kotor-coop-lab`) returns HTTP 200 for non-prerelease `v0.7.0`, and `GitHubUpdateManager` on a mock `v0.6.0-rc1` install detects `update_available=True`.

## Negative & Edge-Case Checks

- `tools/publish_release.py` rejects malformed tags/repo slugs (`ValueError`), missing `dist/` artifacts (`FileNotFoundError`), and missing credentials (`RuntimeError('missing_github_token')`), while `--dry-run` exits `0` offline.
- Re-publishing an existing tag patches release metadata and deletes colliding release assets cleanly instead of failing HTTP 422.
- Bare `pytest` ignores `engine/tools/coopserver/test_coopserver.py` due to `pytest.ini`.

## Validation

- Engine GTests (`engine/build/bin/tests.exe`), `pytest` unit suite (including `tests/test_publish_release.py`, `tests/test_package.py`, `tests/test_spec_sheets.py`), `publish_release.py --dry-run`, live `v0.7.0` release upload + `releases/latest` API check + Setup EXE unpack verification.
