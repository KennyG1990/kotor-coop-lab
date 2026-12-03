"""First-run setup for a player: find their own copy of KotOR, check it, and copy the game data the engine reads into
test-install/ beside the mod. Their installation is only read; their saves, mods (Override) and settings are never
copied or changed. The package ships no game files (shipping checklist, 2026-11-22).

The engine (reone) reads the game's data files and never runs swkotor.exe, so any full copy of the game will do:
Steam, GOG or disc. A copy is checked by the files the engine needs, not by the executable's hash.
"""
import hashlib
import os
from pathlib import Path
import re
import shutil
import time

# What the engine reads. Saves, Override (mods), ReShade and the like are left behind on purpose.
RESOURCE_ROOTS = ('data', 'movies', 'streammusic', 'streamsounds', 'streamwaves', 'streamvoice', 'lips',
                  'TexturePacks', 'rims', 'modules', 'miles')
ROOT_FILES = ('swkotor.exe', 'swkotor2.exe', 'binkw32.dll', 'Mss32.dll', 'Patchw32.dll', 'chitin.key', 'dialog.tlk',
              'patch.erf', 'swkotor.ini', 'swkotor2.ini')
NEEDED = ('chitin.key', 'dialog.tlk')           # without these it is not a KotOR installation
NEEDED_FOLDERS = ('data', 'modules')
EMPTY_FOLDERS = ('saves', 'Override', 'logs', 'Temp', 'currentgame', 'gameinprogress')
HEADROOM = 2 * 1024 ** 3                        # free space kept beyond the copy itself
CHUNK = 4 * 1024 * 1024
STEAM_APP = '32370'                             # Star Wars: Knights of the Old Republic on Steam
GOG_ID = '1207666283'                           # the same on GOG


class SetupError(ValueError):
    """Said to the player as it is."""


def check_install(folder):
    """None when folder is a usable KotOR installation; otherwise what is wrong with it, in plain words."""
    folder = Path(folder)
    if not folder.is_dir():
        return 'That folder does not exist.'
    missing = [name for name in NEEDED if not (folder / name).is_file()]
    missing += [name + '/' for name in NEEDED_FOLDERS if not (folder / name).is_dir()]
    if missing:
        return 'That is not a Knights of the Old Republic folder (missing: ' + ', '.join(missing) + ').'
    if (folder / 'swkotor2.exe').is_file() and not (folder / 'swkotor.exe').is_file():
        return 'That is Knights of the Old Republic II. This mod needs the first game.'
    return None


def steam_libraries(steam_root):
    """The Steam library folders listed in steamapps/libraryfolders.vdf under steam_root, steam_root first."""
    steam_root = Path(steam_root)
    found = [steam_root]
    vdf = steam_root / 'steamapps' / 'libraryfolders.vdf'
    try:
        text = vdf.read_text(encoding='utf-8', errors='replace')
    except OSError:
        return found
    for path in re.findall(r'"path"\s+"([^"]+)"', text):
        library = Path(path.replace('\\\\', '\\'))
        if library not in found:
            found.append(library)
    return found


def _registry(path, value, hive_names=('HKEY_CURRENT_USER', 'HKEY_LOCAL_MACHINE')):
    """A string value from the Windows registry, read only; None when absent or off Windows."""
    try:
        import winreg
    except ImportError:
        return None
    for hive_name in hive_names:
        try:
            with winreg.OpenKey(getattr(winreg, hive_name), path) as key:
                got, _ = winreg.QueryValueEx(key, value)
                if isinstance(got, str) and got:
                    return got
        except OSError:
            continue
    return None


def candidates(env=None, registry=_registry):
    """Folders where KotOR is commonly installed on this PC, most likely first. Nothing is changed."""
    env = os.environ if env is None else env
    places = []
    steam = registry(r'Software\Valve\Steam', 'SteamPath') or registry(r'SOFTWARE\WOW6432Node\Valve\Steam', 'InstallPath')
    if steam:
        for library in steam_libraries(steam):
            places.append(library / 'steamapps' / 'common' / 'swkotor')
    gog = (registry(rf'SOFTWARE\WOW6432Node\GOG.com\Games\{GOG_ID}', 'path')
           or registry(rf'SOFTWARE\GOG.com\Games\{GOG_ID}', 'path'))
    if gog:
        places.append(Path(gog))
    for base in (env.get('ProgramFiles(x86)'), env.get('ProgramFiles')):
        if base:
            places += [Path(base) / 'Steam' / 'steamapps' / 'common' / 'swkotor',
                       Path(base) / 'GOG Galaxy' / 'Games' / 'Star Wars - KotOR',
                       Path(base) / 'LucasArts' / 'SWKotOR']
    seen, unique = set(), []
    for place in places:
        key = str(place).lower()
        if key not in seen:
            seen.add(key)
            unique.append(place)
    return unique


def find_install(env=None, registry=_registry):
    """The first usable KotOR installation found, or None."""
    return next((place for place in candidates(env, registry) if check_install(place) is None), None)


def _selected(source):
    """(files to copy, total bytes). Links are refused: a copy follows nothing out of the game folder."""
    children = {entry.name.lower(): entry for entry in source.iterdir()}
    files = []
    seen_files = set()
    for name in ROOT_FILES:
        cand = children.get(name.lower())
        if cand is not None and cand.is_file():
            key = str(cand).lower()
            if key not in seen_files:
                seen_files.add(key)
                files.append(cand)
    for name in RESOURCE_ROOTS:
        start = children.get(name.lower())
        if start is None or not start.exists():
            continue
        if start.is_symlink():
            raise SetupError(f'{name} in the game folder is a link; copy refused.')
        for folder, directories, names in os.walk(start, followlinks=False):
            for entry in directories + names:
                if (Path(folder) / entry).is_symlink():
                    raise SetupError(f'{Path(folder, entry).relative_to(source)} is a link; copy refused.')
            files.extend(Path(folder) / entry for entry in names)
    return files, sum(path.stat().st_size for path in files)


def copy_game(source, destination, progress=print, disk_usage=shutil.disk_usage, on_progress=None, *, validator=None):
    """Copy the game data from source (a KotOR installation) into destination, which must not exist yet. Each file is
    checked by its hash after copying. Returns dict(files, bytes). Raises SetupError with a plain reason."""
    source, destination = Path(source).absolute(), Path(destination).absolute()
    check_fn = validator or check_install
    wrong = check_fn(source)
    if wrong:
        raise SetupError(wrong)
    if destination.exists():
        raise SetupError(f'{destination} already exists; nothing was copied over it.')
    if destination.is_relative_to(source) or source.is_relative_to(destination):
        raise SetupError('The copy cannot go inside the game folder, or the game folder inside it.')
    files, total = _selected(source)
    free = disk_usage(destination.parent if destination.parent.exists() else destination.anchor).free
    if free < total + HEADROOM:
        raise SetupError(f'Not enough free space: the game data needs {total / 1024 ** 3:.1f} GB '
                         f'and {HEADROOM // 1024 ** 3} GB to spare; {free / 1024 ** 3:.1f} GB is free.')
    progress(f'Copying {len(files)} game files ({total / 1024 ** 3:.1f} GB) from {source}. '
             'Your saves and mods are not copied, and nothing in your game folder is changed.')
    partial = destination.with_name(destination.name + '.partial')
    if partial.exists():
        shutil.rmtree(partial)              # an earlier copy that did not finish; ours, beside the package
    partial.mkdir(parents=True)
    done = 0
    started = time.monotonic()
    last_emit = 0.0
    if on_progress is not None:
        on_progress(dict(phase='starting', files_done=0, files_total=len(files),
                         bytes_done=0, bytes_total=total, current_file='', elapsed=0.0))
    for index, path in enumerate(files):
        relative = path.relative_to(source)
        target = partial / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        before = path.stat()
        made = hashlib.sha256()
        with path.open('rb') as incoming, target.open('xb') as outgoing:
            while block := incoming.read(CHUNK):
                made.update(block)
                outgoing.write(block)
        after = path.stat()
        if (before.st_size, before.st_mtime_ns) != (after.st_size, after.st_mtime_ns):
            raise SetupError(f'{relative} changed while it was being copied. Close the game and try again.')
        if _digest(target) != made.hexdigest():
            raise SetupError(f'{relative} did not copy correctly. Check the disk and try again.')
        done += before.st_size
        if index % 2000 == 0 and index:
            progress(f'  {index} of {len(files)} files, {100 * done // max(total, 1)}%')
        if on_progress is not None:
            now = time.monotonic()
            if index == 0 or index + 1 == len(files) or index % 40 == 0 or (now - last_emit) >= 0.08:
                last_emit = now
                on_progress(dict(phase='copying', files_done=index + 1, files_total=len(files),
                                 bytes_done=done, bytes_total=total,
                                 current_file=str(relative).replace('\\', '/'),
                                 elapsed=max(0.001, now - started)))
    for folder in EMPTY_FOLDERS:
        (partial / folder).mkdir(exist_ok=True)
    partial.rename(destination)             # only a finished, checked copy takes the real name
    if on_progress is not None:
        on_progress(dict(phase='done', files_done=len(files), files_total=len(files),
                         bytes_done=total, bytes_total=total, current_file='',
                         elapsed=max(0.001, time.monotonic() - started)))
    progress(f'Done: {len(files)} files copied and checked.')
    return dict(files=len(files), bytes=total)


def _digest(path):
    made = hashlib.sha256()
    with Path(path).open('rb') as stream:
        while block := stream.read(CHUNK):
            made.update(block)
    return made.hexdigest()
