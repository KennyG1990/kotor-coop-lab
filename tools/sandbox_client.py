"""Arma-style Remote Client Launcher for KotOR: Unscripted Galaxy Sandbox."""
import argparse
import os
from pathlib import Path
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from kotor_player2 import engine as eng_mod, sandbox as sandbox_mod  # noqa: E402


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
):
    args = [
        str(exe_path),
        '--game', str(game_dir),
        '--hud', 'k1',
        '--coop-mode', 'free',
        '--coop-name', player_name,
        '--join', str(address).strip(),
        '--run-unfocused', '1',
        '--enhanced', '1' if enhanced else '0',
        '--headless', '0' if visible else '1',
        '--logsev', '3',
    ]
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
            if f.is_file() and (not dst.exists() or dst.stat().st_size != f.stat().st_size):
                shutil.copy2(f, dst)

    exe_path = cdir / 'engine.exe'
    eng_mod.verify_engine(exe_path, eset['sha256'])
    game_dir = ROOT / 'test-install'
    if not (game_dir / 'chitin.key').is_file():
        raise RuntimeError('Isolated game data missing in test-install.')

    cmd = build_client_args(
        exe_path,
        game_dir,
        player_name,
        args.address,
        password=args.password,
        visible=not args.headless,
        resolution=args.resolution,
        refresh_rate=args.refresh_rate,
        display_mode=args.display_mode,
        enhanced=not args.retail,
        start_zone=args.start_zone,
    )
    proc = subprocess.Popen(
        cmd,
        cwd=str(cdir),
        creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0) if args.headless else 0,
    )
    return int(proc.wait())


if __name__ == '__main__':
    sys.exit(main())
