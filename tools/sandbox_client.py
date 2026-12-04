"""Arma-style Remote Client Launcher for KotOR: Unscripted Galaxy Sandbox."""
import argparse
import os
from pathlib import Path
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from kotor_player2 import engine as eng_mod, games as games_mod, sandbox as sandbox_mod  # noqa: E402


def build_client_args(
    exe_path,
    game_dir,
    player_name,
    address,
    *,
    password='',
    visible=True,
    control_port=0,
    resolution='',
    refresh_rate=0,
    display_mode='borderless',
    enhanced=True,
    start_zone='',
    galaxy_mode='k1',
    k1_dir=None,
    k2_dir=None,
):
    mode = sandbox_mod.normalize_galaxy_mode(galaxy_mode)
    start_spec = sandbox_mod.ZONE_BY_ID.get(str(start_zone or '').strip().lower())
    start_is_k2 = (start_spec is not None and start_spec.game_id == 'k2') or mode == 'k2'
    hud_profile = 'k2' if (mode in ('k2', 'combined') or start_is_k2) else 'k1'
    args = [
        str(exe_path),
        '--game', str(game_dir),
        '--hud', hud_profile,
        '--coop-mode', 'free',
        '--coop-no-pause',
        '--coop-no-story',
        '--coop-name', player_name,
        '--join', str(address).strip(),
        '--run-unfocused', '1',
        '--enhanced', '1' if enhanced else '0',
        '--headless', '0' if visible else '1',
        '--logsev', '3',
    ]
    if enhanced:
        args += ['--anisofilter', '4']
    if mode == 'combined':
        if start_is_k2:
            if k1_dir:
                args += ['--k1game', str(k1_dir)]
        elif k2_dir:
            args += ['--k2game', str(k2_dir), '--k2merge', '1']
    elif mode == 'k2' and k1_dir and (Path(k1_dir) / 'chitin.key').is_file():
        args += ['--k1game', str(k1_dir)]
    elif (
        mode == 'k1'
        and k2_dir
        and (Path(k2_dir) / 'chitin.key').is_file()
        and (Path(k2_dir) / 'swkotor2.exe').is_file()
    ):
        # Pure K1 keeps K2 systems disabled (--k2merge 0), while enabling in-window epoch redirect if joining a Combined server.
        args += ['--k2game', str(k2_dir), '--k2merge', '0']
    if start_zone:
        args += ['--coop-start-zone', str(start_zone).strip()]
    if visible:
        args += eng_mod.window_arguments(
            resolution or None,
            refresh_rate=refresh_rate,
            display_mode=display_mode,
        )
    else:
        if resolution:
            args += eng_mod.window_arguments(resolution, refresh_rate=refresh_rate, display_mode=display_mode)
        args += ['--musicvol', '0', '--voicevol', '0', '--soundvol', '0', '--movievol', '0']
    if password:
        args += ['--coop-password', str(password)]
    if control_port:
        args += ['--control-port', str(control_port)]
    return args


def main(argv=None):
    parser = argparse.ArgumentParser(description='Connect KotOR Sandbox Client to a Dedicated Server')
    parser.add_argument('--name', default='Wanderer', help='Character name for coop_guest_<Name>.bin')
    parser.add_argument('--address', default='127.0.0.1:27016', help='Server ip:port or join code')
    parser.add_argument('--password', default='', help='Optional server password')
    parser.add_argument('--base-class', default='soldier', help='Recommended starting base class reminder')
    parser.add_argument('--start-zone', default='', help='Preferred starting planet/zone for a new character')
    parser.add_argument('--galaxy-mode', choices=('k1', 'k2', 'combined'), default='k1',
                        help='Universe ruleset matching the target server (k1, combined, k2)')
    parser.add_argument('--k2-dir', default='', help='Optional KotOR II installation path override')
    parser.add_argument('--headless', action='store_true', help='Run hidden window (automation)')
    parser.add_argument('--resolution', default='', help='Target resolution e.g. 3840x2160, 2560x1440, 3440x1440')
    parser.add_argument('--refresh-rate', type=int, default=0, help='Monitor refresh rate in Hz (0 = max supported)')
    parser.add_argument('--display-mode', default='borderless', choices=('borderless', 'fullscreen', 'windowed'), help='Display presentation mode')
    parser.add_argument('--retail', action='store_true', help='Use classic retail visuals instead of Enhanced + Day/Night Atmosphere')
    parser.add_argument('--state-dir', default='', help='Isolated runtime folder')
    args = parser.parse_args(argv)

    player_name = sandbox_mod.sanitize_player_name(args.name)
    eset = eng_mod.engine_set(ROOT)
    if args.state_dir:
        cdir = Path(args.state_dir).resolve()
        eng_mod.copy_runtime(eset['join'], cdir)
    else:
        safe_folder = ''.join(c if c.isalnum() or c in '-_' else '_' for c in player_name)
        cdir = ROOT / 'local' / 'sandbox-client' / safe_folder
        cdir.mkdir(parents=True, exist_ok=True)
        for f in eset['join'].iterdir():
            dst = cdir / f.name
            if f.is_file() and (
                not dst.exists()
                or dst.stat().st_size != f.stat().st_size
                or int(dst.stat().st_mtime) != int(f.stat().st_mtime)
            ):
                shutil.copy2(f, dst)

    exe_path = cdir / 'engine.exe'
    eng_mod.verify_engine(exe_path, eset['sha256'])
    clean_addr, invite_mode = sandbox_mod.parse_server_invite(args.address)
    mode = sandbox_mod.normalize_galaxy_mode(invite_mode or args.galaxy_mode)
    k1_dir = ROOT / 'test-install'
    k2_dir = Path(args.k2_dir).resolve() if args.k2_dir else Path(games_mod.copied_game_dir(ROOT, 'k2')[0])
    gal_ok, gal_reason, _ = games_mod.validate_galaxy_installs(ROOT, mode)
    if not gal_ok:
        if not (mode == 'k2' and args.k2_dir and (k2_dir / 'chitin.key').is_file()):
            raise RuntimeError(gal_reason or 'Required game installation missing.')
    start_spec = sandbox_mod.ZONE_BY_ID.get(str(args.start_zone or '').strip().lower())
    boot_k2 = (mode == 'k2') or (mode == 'combined' and start_spec is not None and start_spec.game_id == 'k2')
    game_dir = k2_dir if boot_k2 else k1_dir
    if not (game_dir / 'chitin.key').is_file():
        raise RuntimeError(f'Isolated game data missing in {game_dir}.')

    cmd = build_client_args(
        exe_path,
        game_dir,
        player_name,
        clean_addr,
        password=args.password,
        visible=not args.headless,
        resolution=args.resolution,
        refresh_rate=args.refresh_rate,
        display_mode=args.display_mode,
        enhanced=not args.retail,
        start_zone=args.start_zone,
        galaxy_mode=mode,
        k1_dir=k1_dir,
        k2_dir=k2_dir,
    )
    proc = subprocess.Popen(
        cmd,
        cwd=str(cdir),
        creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0) if args.headless else 0,
    )
    return int(proc.wait())


if __name__ == '__main__':
    sys.exit(main())
