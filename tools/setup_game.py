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
from kotor_player2.install import SetupError, check_install, copy_game, find_install  # noqa: E402


def main(argv=None, ask=input):
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8', errors='replace')
    parser = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    parser.add_argument('--source', help='your KotOR folder (the one with swkotor.exe and chitin.key)')
    parser.add_argument('--if-needed', action='store_true', help='skip when the game data is already copied')
    args = parser.parse_args(argv)
    destination = ROOT / 'test-install'
    if destination.exists():
        if check_install(destination) is None:
            if not args.if_needed:
                print(f'The game data is already set up in {destination}.')
            return 0
        print(f'{destination} is there but incomplete ({check_install(destination)}). '
              'Delete that folder and run this again.')
        return 1
    source = Path(args.source) if args.source else find_install()
    if source is None:
        print('Knights of the Old Republic was not found in the usual Steam or GOG folders.')
        typed = ask('Paste the folder it is installed in (the one with swkotor.exe), or press Enter to stop: ').strip().strip('"')
        if not typed:
            return 1
        source = Path(typed)
    else:
        print(f'Found Knights of the Old Republic in {source}')
    try:
        copy_game(source, destination)
    except SetupError as error:
        print('Setup stopped: ' + str(error))
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main())
