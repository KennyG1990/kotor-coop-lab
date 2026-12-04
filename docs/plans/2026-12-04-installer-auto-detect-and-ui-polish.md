# Smart Existing-Install Auto-Detection & Win32 Setup UI Fixes (`v0.6.0-rc8`)

- **Date:** 2026-12-04
- **Repo:** `kotor-coop` (`self-directed-build`)
- **Lane:** Full
- **Status:** VERIFIED

## 1. Baseline & Objective
- **Baseline:** `kotor-coop` at `ca8eaa45e09fb60129afd25ce412034792ba7ebd` (`v0.6.0-rc7`), `kotor-coop-player2` clean at `dcc1442ef92b034e97ad166e051bf48b6852c77b`.
- **Problems Reported (`media_1796364772561_00caa5e9.png`):**
  1. Updating overwrote the destination input back to `%LOCALAPPDATA%\Programs\KotOR Unscripted` instead of remembering or finding the player's existing install folder.
  2. Native Win32 Setup UI had black checkbox text on dark navy, a clipped install button (`_npack Open KotOR: Unscripted Setup`), and an unescaped `&` rendering as `_16-slide launcher`.
  3. Clicking `Browse...` on an already-named folder like `H:\Games\KoToR Unscripted` nested another `\KotOR Unscripted` subfolder inside it.

## 2. Changes Implemented
1. **Multi-Stage Existing Install Auto-Detection & Persistence (`tools/launcher_exe/main.cpp`, `kotor_player2/launcher_app.py`):**
   - `detect_install_dir()` checks: (1) `HKCU\Software\KotOR Unscripted\InstallDir`, (2) Desktop `KotOR Unscripted.lnk` (`IShellLinkW` target/working dir), (3) installer parent directory, (4) `%LOCALAPPDATA%\Programs\KotOR Unscripted`, (5) shallow fixed-drive scan (`Games\KotOR Unscripted`, `Games\KoToR Unscripted`, `KotOR Unscripted`, `KoToR Unscripted`), and (6) default fresh path fallback.
   - Persists `InstallDir` on GUI unpack finish, Mode 2 daily launch (`KotOR Unscripted.exe`), and packaged `LauncherState.__init__` (only when `sandbox_server_dir is None` + `KotOR Unscripted.exe` + `build-version.json` are present).
   - Fixed `Browse...` check using `is_valid_install_dir(p)` and case-insensitive `_wcsicmp(..., L"KotOR Unscripted")`, plus `EN_CHANGE` dynamic mode switching (`Update & Launch` vs `Install & Launch`).
   - Added `--detect-to`, `--preview-bmp`, `--reg-subkey`, `--lnk-path`, `--no-drive-scan`, and `--save-install-dir` flags for isolated testing without mutating user registry keys.
2. **Win32 Setup UI & Locked-File Error Polish (`tools/launcher_exe/main.cpp`, `tools/launcher_exe/inflate_zip.hpp`):**
   - Split checkbox into unlabeled `BS_AUTOCHECKBOX` + bright clickable `IDC_SHORTCUT_LBL` (`SS_NOTIFY | SS_NOPREFIX`).
   - Widened `IDC_INSTALL_BTN` to `310px` flush-right with `Browse...`, added `DT_NOPREFIX` to every `DrawTextW`, added `WM_PRINTCLIENT` support, and clarified in-place locked-file error copy.

## 3. Validation Ledger
- **Pytest (`tests/test_launcher_server.py`, `tests/test_package.py`, `tests/test_hardening_rc7.py`):** Verified all fresh-install, HKCU persistence, `.lnk` fallback, in-place update save/game preservation, CRC-32 negative tamper check, and BMP preview capture (`exit 0`).
- **Rendered Win32 GUI Screenshots Verified (`read_file`):**
  - Fresh Install mode (`installer-preview-fresh.png`) & Existing Update mode (`installer-preview-update.png`): crisp bright checkbox label, clean `Install & Launch KotOR: Unscripted` / `Update & Launch KotOR: Unscripted` button with zero clipping, clean `&` rendering, and single-line status copy.
- **Packaged Installer (`v0.6.0-rc8`):** Rebuilt via `python tools/package.py` and unpack-verified via `Start-Process ... --unpack-to ... --no-launch -Wait -PassThru`.

## 4. AAR Summary
- **Triggers:** First headless `--preview-bmp` capture used `PrintWindow(..., PW_RENDERFULLCONTENT)` before DWM composition and produced black frames; second capture used `WM_PRINT` without `WM_PRINTCLIENT` in `SetupWndProc` (leaving GDI text unpainted while controls rendered); third caught minor 1-line status clipping in `installer-preview-update.png`.
- **Sustain:** Extracting `paint_setup_client` for both `WM_PAINT` and `WM_PRINTCLIENT` and visually inspecting every rendered screenshot caught all 3 visual issues before packaging.
- **Highest-Risk Evidenced Weakness:** None — isolated HKCU test subkey cleanup and headless flag gating keep automated runs completely isolated from user registry and real game folders.
