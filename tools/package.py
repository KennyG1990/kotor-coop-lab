"""Build the player package: one folder (and a zip of it) with everything a player needs except the game itself.

  python tools/package.py                                  # dist/KotOR-Unscripted-<version>/ and its zip
  python tools/package.py --python python-3.12.10-embed-amd64.zip   # bundle Python, so players need none installed

What goes in: the engine fork's build (play/fork, without saves or logs), the companion program, the first-run setup,
the key locker for OpenRouter, a launcher, the player's readme and the licences. What never goes in: game files (the
player's own KotOR is copied on first run), saves, logs, tests, the lab's private local/ folder, or any key or Game
Client ID (shipping checklist, 2026-11-22: putting the Game Client ID in the package is Ken's decision).
"""
import argparse
import fnmatch
import hashlib
import json
from pathlib import Path
import shutil
import sys
import zipfile

ROOT = Path(__file__).resolve().parents[1]
NAME = 'KotOR-Unscripted'
# The Python bundled with the package: python.org's official embeddable build of the version the mod is tested on,
# downloaded 2026-11-22 with Ken's approval; python.exe and python312.dll checked as signed by the Python Software
# Foundation. Kept in the ignored packages/ folder; a file that does not match this hash is refused.
PYTHON_EMBED = ROOT / 'packages' / 'python-embed' / 'python-3.12.10-embed-amd64.zip'
PYTHON_EMBED_SHA256 = '4acbed6dd1c744b0376e3b1cf57ce906f9dc9e95e68824584c8099a63025a3c3'
PYTHON_EMBED_URL = 'https://www.python.org/ftp/python/3.12.10/python-3.12.10-embed-amd64.zip'
# (source, destination) folders and files copied whole, then filtered by SKIP.
TREES = ('kotor_player2', 'play/fork/host', 'play/fork/join')
FILES = ('tools/companion.py', 'tools/setup_game.py', 'tools/key_locker.py', 'play/fork/engine.json', 'NOTICE.md')
SKIP = ('__pycache__', '*.pyc', '*.log', 'saves', 'imgui.ini', 'companion-process.log', 'engine.log', '*.dmp', 'Temp',
        'currentgame', 'gameinprogress', 'logs')
# Anything matching these must never be in a package; the build stops if one turns up.
FORBIDDEN = ('profile.json', 'openrouter.json', '*.sqlite', '*.key', 'chitin.key', 'dialog.tlk', '*.bif', '*.rim',
             'swkotor.exe', '*.sav', 'locker.json', 'server.json')
LAUNCHER = r"""@echo off
rem KotOR: Unscripted. First run copies the game data from your own Knights of the Old Republic; then the game starts
rem with your companion. Your game folder, saves and mods are never changed.
setlocal
cd /d "%~dp0"
set "PY=%~dp0python\python.exe"
if not exist "%PY%" set "PY=py -3"
%PY% tools\setup_game.py --if-needed
if errorlevel 1 goto failed
%PY% tools\companion.py --play
if errorlevel 1 goto failed
exit /b 0
:failed
echo.
echo Something went wrong; the message above says what. Press a key to close.
pause >nul
exit /b 1
"""
README = """KotOR: Unscripted
=================

Knights of the Old Republic with one more person in your party: a companion written new each time you play, who
remembers, judges what you do, argues, and grows. Their words come from an AI model through the Player2 app.

What you need
- Knights of the Old Republic (the first game), installed from Steam, GOG or disc.
- The Player2 app, installed and signed in (https://player2.game).
- Windows 10 or 11, 64-bit, and about {gb} GB free for a copy of the game data.
- The Microsoft Visual C++ 2015-2022 Redistributable (x64), which most PCs already have.{python_note}

Playing
1. Unzip this folder anywhere.
2. Double-click "Play KotOR Unscripted.cmd".
   The first time, it finds your KotOR and copies the game data it needs into test-install\\ here. Your own game
   folder, saves and mods are only read, never changed. If it cannot find the game, it asks you for the folder.
3. The game starts. Your companion is made in the game and walks in.

Your companion's memory and settings stay in local\\ in this folder. To start over, delete local\\.
To remove the mod, delete this folder.

Built {built} from the KotOR: Unscripted engine fork (GPL-3.0, source: {source}, commit {commit}).
See LICENSES\\ for the licences of the engine and the libraries it uses.
"""


def skipped(path):
    return any(fnmatch.fnmatch(part, pattern) for part in path.parts for pattern in SKIP)


def forbidden(path):
    return any(fnmatch.fnmatch(path.name, pattern) for pattern in FORBIDDEN)


def build(out_dir, python_zip=None, licences=(), version=None):
    manifest = json.loads((ROOT / 'play/fork/engine.json').read_text(encoding='utf-8'))
    engine = ROOT / 'play/fork/host/engine.exe'
    if hashlib.sha256(engine.read_bytes()).hexdigest() != manifest['sha256']:
        raise SystemExit('play/fork/host/engine.exe does not match play/fork/engine.json; stage the build first.')
    version = version or manifest.get('source_commit', 'dev')[:7]
    target = Path(out_dir) / f'{NAME}-{version}'
    if target.exists():
        shutil.rmtree(target)
    copied = []
    for tree in TREES:
        for path in sorted((ROOT / tree).rglob('*')):
            relative = path.relative_to(ROOT)
            if path.is_dir() or skipped(relative):
                continue
            if forbidden(path):
                raise SystemExit(f'Refused: {relative} must never be in a package.')
            (target / relative).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(path, target / relative)
            copied.append(relative)
    for name in FILES:
        (target / name).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(ROOT / name, target / name)
        copied.append(Path(name))
    if python_zip:
        if hashlib.sha256(Path(python_zip).read_bytes()).hexdigest() != PYTHON_EMBED_SHA256:
            raise SystemExit(f'{python_zip} is not the verified Python embeddable build ({PYTHON_EMBED_URL}).')
        with zipfile.ZipFile(python_zip) as bundled:
            bundled.extractall(target / 'python')
        # The embeddable Python ignores PYTHONPATH and the script's folder unless told; the package's root is added.
        for pth in (target / 'python').glob('python*._pth'):
            lines = pth.read_text(encoding='utf-8').splitlines()
            if '..' not in lines:
                pth.write_text('\n'.join(lines + ['..', 'import site']) + '\n', encoding='utf-8')
    for licence in licences:
        (target / 'LICENSES').mkdir(exist_ok=True)
        shutil.copy2(licence, target / 'LICENSES' / Path(licence).name)
    (target / 'Play KotOR Unscripted.cmd').write_text(LAUNCHER.replace('\n', '\r\n'), encoding='utf-8')
    from datetime import datetime, timezone
    (target / 'README.txt').write_text(README.format(
        gb=5, built=datetime.now(timezone.utc).strftime('%Y-%m-%d'), source=manifest.get('source', ''),
        commit=manifest.get('source_commit', '')[:12],
        python_note='' if python_zip else '\n- Python 3.12 or newer (this package does not carry its own).'
    ).replace('\n', '\r\n'), encoding='utf-8')
    for path in target.rglob('*'):
        if path.is_file() and forbidden(path):
            raise SystemExit(f'Refused: {path.relative_to(target)} must never be in a package.')
    archive = shutil.make_archive(str(target), 'zip', target.parent, target.name)
    size = sum(p.stat().st_size for p in target.rglob('*') if p.is_file())
    return target, Path(archive), len(copied), size


def main(argv=None):
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8', errors='replace')
    parser = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    parser.add_argument('--out', default=str(ROOT / 'dist'))
    parser.add_argument('--python', default=str(PYTHON_EMBED) if PYTHON_EMBED.is_file() else None,
                        help=f'the Python embeddable zip to bundle (default: {PYTHON_EMBED.name} when it is there)')
    parser.add_argument('--no-python', action='store_true', help='leave Python out; players must have it installed')
    parser.add_argument('--licence', action='append', default=[], help='a licence file to include (repeat)')
    parser.add_argument('--version')
    args = parser.parse_args(argv)
    target, archive, count, size = build(args.out, None if args.no_python else args.python, args.licence, args.version)
    print(f'Package: {target} ({count} files from the lab, {size / 1024 ** 2:.0f} MB)')
    print(f'Zip: {archive} ({archive.stat().st_size / 1024 ** 2:.0f} MB)')
    return 0


if __name__ == '__main__':
    sys.exit(main())
