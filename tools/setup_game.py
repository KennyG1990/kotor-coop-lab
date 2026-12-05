"""First-run setup: find your copy of Knights of the Old Republic and copy the game data the mod's engine reads into
test-install/ beside the mod. Your game folder is only read: your saves and mods are not copied or changed.

  python tools/setup_game.py                  # find KotOR (Steam or GOG) and copy it
  python tools/setup_game.py --source "D:\\Games\\swkotor"
  python tools/setup_game.py --if-needed      # do nothing when the copy is already there (the launcher uses this)
"""
import argparse
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from kotor_player2 import games  # noqa: E402
from kotor_player2.install import SetupError, copy_game  # noqa: E402


def find_install(game_id='k1'):
    """Locate a retail KotOR / TSL install folder on this machine."""
    return games.find_retail_install(game_id)


def _setup_one(game_id, explicit_source, if_needed, ask):
    spec = games.profile_for(game_id)
    destination = ROOT / spec['install_subdir']
    if destination.exists():
        problem = games.check_game_source(game_id, destination)
        if problem is None:
            if not if_needed:
                print(f'The {spec["short_title"]} game data is already set up in {destination}.')
            return 0
        print(f'{destination} is there but incomplete ({problem}). '
              'Delete that folder and run this again.')
        return 1
    if explicit_source:
        source = Path(explicit_source)
    else:
        source = find_install() if game_id == 'k1' else find_install(game_id)
    if source is None:
        print(f'{spec["title"]} was not found in the usual Steam or GOG folders.')
        typed = ask(f'Paste the folder it is installed in (the one with {spec["exe"]}), or press Enter to stop: ').strip().strip('"')
        if not typed:
            return 1
        source = Path(typed)
    else:
        print(f'Found {spec["title"]} in {source}')
    try:
        copy_game(source, destination, validator=lambda p: games.check_game_source(game_id, p))
    except SetupError as error:
        print('Setup stopped: ' + str(error))
        return 1
    return 0


def main(argv=None, ask=input):
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8', errors='replace')
    parser = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    parser.add_argument('--game', default='k1', choices=('k1', 'k2', 'both'),
                        help='which game to copy into test-install / games/k2 (default: k1)')
    parser.add_argument('--source', help='your KotOR folder (the one with swkotor.exe or swkotor2.exe and chitin.key)')
    parser.add_argument('--if-needed', action='store_true', help='skip when the game data is already copied')
    args = parser.parse_args(argv)
    targets = ('k1', 'k2') if args.game == 'both' else (args.game,)
    for gid in targets:
        explicit = args.source if (args.source and len(targets) == 1) else None
        rc = _setup_one(gid, explicit, args.if_needed, ask)
        if rc != 0:
            return rc
    return 0


if __name__ == '__main__':
    sys.exit(main())
