# GitHub `main` Promotion & `v0.6.0-rc1` Mini PC Release Candidate

- **Lane:** `FULL` | **Status:** `SPECIFIED -> VERIFIED`
- **Date:** `2026-12-03`
- **Repositories:**
  - Engine fork (`kotor-coop-player2`): `https://github.com/KennyG1990/kotor-coop-player2` (`main` = `self-directed-levelup` = `f857a4d42de5dfe3fe80e512cb860a90fdeb4916`)
  - Companion / Launcher / MMO cluster (`kotor-coop-lab`): `https://github.com/KennyG1990/kotor-coop-lab` (`main` = `self-directed-build`)

## Baseline & Reconciled Gaps Before Release
1. `[REPRODUCED]` `tools/package.py` `FILES` omitted `tools/sandbox_server.py`, `tools/sandbox_client.py`, `tools/sandbox_runner.py`, and `tools/custom_character_pipeline.py`, which `kotor_player2/launcher_app.py` invokes for Dedicated Server and MMO Client runs.
2. `[REPRODUCED]` `kotor_player2/github_updater.py` and `kotor_player2/sandbox_server.py` defaulted `branch` / `github_branch` to `self-directed-build` and returned `not_a_git_repo` when run from a standalone unpacked `.exe` directory without `.git`.
3. `[REPRODUCED]` `launcher_app.check_github_update()` overwrote an explicitly constructed `GitHubUpdateManager.branch` even when `local/sandbox-server/server-config.json` did not exist on disk.
4. `[REPRODUCED]` Fifteen harness scripts in `tools/` contained machine-local `ARTIFACT_DIR` / `SCREENSHOT_OUT` paths.

## Bounded Scope Implemented
- Replaced machine-local paths in `tools/*.py` with `Path(os.environ.get('KOTOR_ARTIFACT_DIR') or (ROOT / 'local' / 'artifacts'))`.
- Updated `tools/package.py`:
  - Included `sandbox_server.py`, `sandbox_client.py`, `sandbox_runner.py`, and `custom_character_pipeline.py`.
  - Added `--lab-commit` and `--release-tag` flags writing `build-version.json` for standalone update tracking.
  - Updated `README.txt` with Single-Player Companion, Mini PC Dedicated Server, and MMO Client quick-start steps.
- Updated `kotor_player2/github_updater.py` and `kotor_player2/sandbox_server.py`:
  - Switched default tracking branch to `main`.
  - Added `is_git_checkout()`, `status_dict()`, `FileNotFoundError`-safe `_run_git()`, and `build-version.json` SHA fallback in `current_head()` plus explicit `packaged_install_download_release` response in `apply_update()`.
- Updated `kotor_player2/launcher_app.py` so `check_github_update()` syncs `server-config.json` overrides only when `server-config.json` exists on disk.
- Added negative-path & packaged-install test coverage in `tests/test_server_rcon_and_security.py::RconHealthAndGithubUpdateTests::test_github_updater_packaged_build_version_fallback`.
- Pushed `kotor-coop-player2` to `main` (`f857a4d`) and set `main` as GitHub default branch; updated `play/fork/engine.json` `source_commit` to `f857a4d42de5dfe3fe80e512cb860a90fdeb4916`.
- Pushed `kotor-coop-lab` to `main` and set `main` as GitHub default branch; built and unpacked-verified `KotOR-Unscripted-Setup-f857a4d.exe`, `KotOR-Unscripted-f857a4d.zip`, and LGPL source archives (`openal-soft`, `ffmpeg`) as GitHub pre-release `v0.6.0-rc1`.
