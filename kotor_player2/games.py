"""Multi-game profile definitions for the unified KotOR: Unscripted Setup & Launcher.

Ken's ruling (2026-11-25): build one unified setup + pre-launch verifier + daily launcher for Knights of the Old
Republic ('k1', active today) structured around game profiles so Knights of the Old Republic II: The Sith Lords ('k2')
slots into the exact same launcher later without rewriting setup or verification.
"""
import os
from pathlib import Path

from . import install

GAME_PROFILES = {
    'k1': dict(
        id='k1',
        title='Star Wars: Knights of the Old Republic',
        short_title='KotOR I',
        subtitle='Unscripted AI Companion Campaign',
        era_badge='3956 BBY • ACTIVE',
        enabled=True,
        status='active',
        steam_app=install.STEAM_APP,
        gog_id=install.GOG_ID,
        steam_folder='swkotor',
        exe='swkotor.exe',
        install_subdir='test-install',
        alt_subdirs=('games/k1',),
        engine_flag='--hud k1',
        estimated_gb=3.3,
        headroom_gb=2.0,
        summary=(
            'Step aboard the Endar Spire and Ebon Hawk with a living, unscripted companion generated fresh each '
            'playthrough — complete with spoken voice, microphone speech, native inventory/character sheets, '
            'slow-burn Force awakening, whispered NPC reactions, personal datapads, and wagered sparring.'
        ),
    ),
    'k2': dict(
        id='k2',
        title='Star Wars: KotOR II — The Sith Lords',
        short_title='KotOR II',
        subtitle='The Sith Lords • Unscripted Expansion',
        era_badge='3951 BBY • COMING SOON',
        enabled=False,
        status='coming_soon',
        steam_app='208580',
        gog_id='1421404581',
        steam_folder='Knights of the Old Republic II',
        exe='swkotor2.exe',
        install_subdir='games/k2',
        alt_subdirs=(),
        engine_flag='--tsl',
        estimated_gb=4.2,
        headroom_gb=2.0,
        summary=(
            'Pre-wired in this launcher for future release: bring an unscripted AI companion aboard the Ebon Hawk '
            'from Peragus to Malachor V with deep influence webs, Sith/Jedi prestige paths, and TSLRCM awareness.'
        ),
    ),
}


def profile_for(game_id='k1'):
    """Return a copy of the game profile dict for `game_id` (raises KeyError if unknown)."""
    if game_id not in GAME_PROFILES:
        raise KeyError(f'Unknown game profile: {game_id!r}')
    return dict(GAME_PROFILES[game_id])


def check_game_source(game_id, folder):
    """Return None when `folder` is a valid retail installation for `game_id`, else a plain-English reason."""
    spec = profile_for(game_id)
    folder = Path(folder)
    if game_id == 'k1':
        return install.check_install(folder)
    if not folder.is_dir():
        return 'That folder does not exist.'
    missing = [name for name in install.NEEDED if not (folder / name).is_file()]
    missing += [name + '/' for name in install.NEEDED_FOLDERS if not (folder / name).is_dir()]
    if missing:
        return f'That is not a {spec["short_title"]} folder (missing: ' + ', '.join(missing) + ').'
    if (folder / 'swkotor.exe').is_file() and not (folder / 'swkotor2.exe').is_file():
        return 'That is the first Knights of the Old Republic. Select KotOR I in the sidebar instead.'
    return None


def candidates_for(game_id='k1', env=None, registry=install._registry):
    """Candidate retail installation folders for `game_id`, read-only and deduplicated."""
    if game_id == 'k1':
        return install.candidates(env=env, registry=registry)
    spec = profile_for(game_id)
    env = os.environ if env is None else env
    places = []
    steam = (registry(r'Software\Valve\Steam', 'SteamPath')
             or registry(r'SOFTWARE\WOW6432Node\Valve\Steam', 'InstallPath'))
    if steam:
        for library in install.steam_libraries(steam):
            places.append(library / 'steamapps' / 'common' / spec['steam_folder'])
    gog = (registry(rf'SOFTWARE\WOW6432Node\GOG.com\Games\{spec["gog_id"]}', 'path')
           or registry(rf'SOFTWARE\GOG.com\Games\{spec["gog_id"]}', 'path'))
    if gog:
        places.append(Path(gog))
    for base in (env.get('ProgramFiles(x86)'), env.get('ProgramFiles')):
        if base:
            places += [
                Path(base) / 'Steam' / 'steamapps' / 'common' / spec['steam_folder'],
                Path(base) / 'GOG Galaxy' / 'Games' / 'Star Wars - KotOR II',
                Path(base) / 'LucasArts' / 'SWKotOR2',
            ]
    seen, unique = set(), []
    for place in places:
        key = str(place).lower()
        if key not in seen:
            seen.add(key)
            unique.append(place)
    return unique


def find_retail_install(game_id='k1', env=None, registry=install._registry):
    """Return the first valid retail installation path on this PC for `game_id`, or None."""
    return next((p for p in candidates_for(game_id, env=env, registry=registry)
                 if check_game_source(game_id, p) is None), None)


def copied_game_dir(root, game_id='k1'):
    """Return `(path, valid)` for the mod's isolated game-data copy under `root`."""
    root = Path(root)
    spec = profile_for(game_id)
    primary = root / spec['install_subdir']
    if primary.exists() and check_game_source(game_id, primary) is None:
        return primary, True
    for alt in spec.get('alt_subdirs', ()):
        candidate = root / alt
        if candidate.exists() and check_game_source(game_id, candidate) is None:
            return candidate, True
    return primary, False


def catalog_snapshot(root, *, env=None, registry=install._registry):
    """Summary of all supported game profiles and their local installation state for the launcher sidebar."""
    out = []
    for gid in ('k1', 'k2'):
        spec = profile_for(gid)
        copied_dir, is_copied = copied_game_dir(root, gid)
        retail = find_retail_install(gid, env=env, registry=registry)
        out.append(dict(
            id=spec['id'],
            title=spec['title'],
            short_title=spec['short_title'],
            subtitle=spec['subtitle'],
            era_badge=spec['era_badge'],
            enabled=spec['enabled'],
            status=spec['status'],
            summary=spec['summary'],
            estimated_gb=spec['estimated_gb'],
            headroom_gb=spec['headroom_gb'],
            copied=bool(is_copied),
            copied_dir=str(copied_dir),
            retail_detected=str(retail) if retail else None,
        ))
    return out
