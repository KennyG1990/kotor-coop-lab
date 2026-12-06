---
id: VPS-1
title: Cross-OS Build Identity and Linux MMO Cluster Portability
repo: both
milestone: v0.8.0-mmo-hardening
status: Done
labels: networking, linux, dedicated-server, cross-platform
source_ref: kotor-coop-player2/src/libs/game/coopgame.cpp (`coopBuildVersion`), kotor-coop/kotor_player2/{engine,games,sandbox_cluster,diagnostics,network_access}.py, kotor-coop/tools/sandbox_server.py
commits: kotor-coop-player2@87c084d, kotor-coop Wave 20
validation: VERIFIED locally (4104 C++ passed; 126 + 23 Python passed; live Combined K1+K2 mux probe pass + BuildMismatch negative check). Live Ubuntu 24.04 Linux build/runtime soak runs once deployed on remote Hetzner VPS.
---

# [VPS-1] Cross-OS Build Identity and Linux MMO Cluster Portability

## Problem

`[REPRODUCED]` Deploying the MMO dedicated cluster on a Linux VPS or secondary machine fails for local Windows clients across two coupled layers:

1. `coopBuildVersion()` (`kotor-coop-player2/src/libs/game/coopgame.cpp`) hashes the raw engine executable file bytes on disk (`net::hashFile(executable)`), so a Linux ELF server and a Windows PE client built from the exact same commit fail `CoopSession::hostHandleHello` with `RejectReason::BuildMismatch`.
2. `kotor-coop`'s cluster server stack (`engine.py`, `sandbox_cluster.py`, `diagnostics.py`, `network_access.py`, `games.py`) hardcodes `engine.exe`, Windows-only `ctypes.WinDLL('kernel32')`, `CREATE_NO_WINDOW`, `netsh`, and case-sensitive K2 path lookups without POSIX/`Xvfb` + Mesa `llvmpipe` fallback for GPU-less servers.

## Scope & Target Functions

- `kotor-coop-player2/src/libs/game/coopgame.cpp`: `coopBuildVersion`
- `kotor-coop-player2/test/game/coopnet.cpp`: cross-OS build identity & override rejection unit tests
- `kotor-coop/kotor_player2/engine.py`: `engine_binary_name`, `process_running`, `upstream_engine_set`, `engine_set`, `start_engine`
- `kotor-coop/kotor_player2/games.py`: `find_child_ci`, `is_valid_k2_install`, `check_game_source`
- `kotor-coop/kotor_player2/sandbox_cluster.py`: `build_shard_launch_plan`, `SandboxClusterCoordinator._default_spawn_shard`
- `kotor-coop/tools/sandbox_server.py`: `--k1-dir` and `--k2-dir` CLI overrides
- `kotor-coop/kotor_player2/diagnostics.py`: `_linux_ram_mb`, `_is_windows_admin`, `collect_system_info`, `_diagnose_hints`
- `kotor-coop/kotor_player2/network_access.py`: `NetworkAccessManager.firewall_cli_hint`

## Design & Contracts

- Replace raw-executable hashing in `coopBuildVersion()` with a deterministic source/protocol tag: `"reone-coop/p" + kProtocolVersion + "/" + cleanTag`, where `cleanTag` defaults to `"kotor-unscripted-2026.12-mp1"` and can be overridden via `REONE_COOP_BUILD_ID` (sanitized to printable ASCII `0x21..0x7e` excluding `'/'`, max `40` chars, falling back to default if empty).
- Make Python binary resolution OS-aware (`engine.exe` on `os.name == 'nt'`, `engine` on POSIX), support optional `linux_sha256` in `play/fork/engine.json`, and use `os.kill(pid, 0)` in `process_running()` on POSIX.
- Use `build_shard_launch_plan()` on POSIX to prepend `runtime_dir` to `LD_LIBRARY_PATH`, inject Mesa `llvmpipe` (`LIBGL_ALWAYS_SOFTWARE=1`, `MESA_GL_VERSION_OVERRIDE=4.0`, `MESA_GLSL_VERSION_OVERRIDE=400`) when `DISPLAY` is unset or `KOTOR_FORCE_SOFTWARE_GL=1`, and wrap with `xvfb-run` when `DISPLAY` is unset and `xvfb-run` is available.
- Use case-insensitive child lookup (`find_child_ci`) for K1/K2 data validation on POSIX filesystems, and provide Linux `/proc/meminfo` + `geteuid() == 0` + `ufw allow <port>/udp` diagnostics/hints.

## Acceptance Criteria

- Two executables with distinct binary contents produce identical `coopBuildVersion()` strings under the default tag, while a different `REONE_COOP_BUILD_ID` produces a distinct build tag that `CoopSession::hostHandleHello` still rejects with `BuildMismatch`.
- `kotor-coop` server modules run cleanly on both Windows and Linux without `ctypes.WinDLL('kernel32')` or hardcoded `engine.exe` crashes, and pass all existing and new unit tests.
- Staging the rebuilt Windows `engine.exe` keeps local Combined K1+K2 `--single-port-mux` clients connecting cleanly without `BuildMismatch`.

## Negative & Edge-Case Checks

- Malformed `linux_sha256` in `play/fork/engine.json` raises `ValueError`.
- Invalid or exited POSIX PIDs (`pid <= 0`, `ProcessLookupError`) return `False` from `process_running()`.
- `REONE_COOP_BUILD_ID` values containing slashes, spaces, or control characters sanitize cleanly without breaking the `reone-coop/p<ver>/<tag>` format, and mismatched `REONE_COOP_BUILD_ID` clients are rejected with `RejectReason::BuildMismatch`.
- K1-only folder missing `swkotor2.exe` is rejected by `games.is_valid_k2_install` even with mixed-case filenames.

## Validation

- `kotor-coop-player2/build/bin/tests.exe --gmock_verbose=error`: `4104 passed, 13 skipped, 0 failed` across `603` suites (including `coopBuildVersion_matches_across_different_binary_bytes` and `coopBuildVersion_env_override_sanitizes_and_differs`).
- `pytest` (8 suites, `NO_PROXY=127.0.0.1,localhost`): `126 passed in 31.47s`, followed by post-polish gate `pytest` (4 suites: `test_vps_portability_and_deploy.py`, `test_spec_sheets.py`, `test_diagnostics_and_crash_reporter.py`, `test_qa_launcher_and_udp_mux.py`): `23 passed in 18.78s`.
- Live Windows Combined K1+K2 `--single-port-mux` probe (`manm26aa`): positive join verified (`build=reone-coop/p15/kotor-unscripted-2026.12-mp1`, `paused=false`, PNG visually inspected), negative `REONE_COOP_BUILD_ID=mismatch-test-999` rejected with `build_mismatch`, `ORPHAN_ENGINE_COUNT=0`.
- Remaining remote-only step: execute `tools/vps/setup_hetzner_ubuntu.sh` on Ubuntu 24.04 once Hetzner host access & retail K1/K2 data upload are authorized.
