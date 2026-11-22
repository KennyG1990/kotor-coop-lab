"""First-run setup for players (kotor_player2/install.py, tools/setup_game.py): find their KotOR, check it, copy the
game data the engine reads, and never take their saves or mods (shipping checklist, 2026-11-22)."""
from pathlib import Path
import sys
import tempfile
import unittest
from collections import namedtuple

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'tools'))
from kotor_player2 import install  # noqa: E402

Usage = namedtuple('Usage', 'total used free')


def game(folder, *, second=False):
    """A small stand-in for a KotOR installation, with a save and a mod that must not be copied."""
    folder = Path(folder)
    for name in ('chitin.key', 'dialog.tlk', 'swkotor2.exe' if second else 'swkotor.exe'):
        (folder / name).parent.mkdir(parents=True, exist_ok=True)
        (folder / name).write_bytes(b'x' * 10)
    for name in ('data/2da.bif', 'modules/end_m01aa.rim', 'streammusic/mus_theme.wav'):
        (folder / name).parent.mkdir(parents=True, exist_ok=True)
        (folder / name).write_bytes(b'y' * 100)
    (folder / 'saves' / '000001 - Quick').mkdir(parents=True)
    (folder / 'saves' / '000001 - Quick' / 'savegame.sav').write_bytes(b'mine')
    (folder / 'Override').mkdir()
    (folder / 'Override' / 'retexture.tga').write_bytes(b'mod')
    return folder


class Checking(unittest.TestCase):
    def test_a_kotor_folder_passes_and_others_say_what_is_wrong(self):
        with tempfile.TemporaryDirectory() as folder:
            self.assertIsNone(install.check_install(game(Path(folder) / 'swkotor')))
            self.assertIn('does not exist', install.check_install(Path(folder) / 'nowhere'))
            empty = Path(folder) / 'empty'
            empty.mkdir()
            self.assertIn('missing: chitin.key, dialog.tlk, data/, modules/', install.check_install(empty))

    def test_the_second_game_is_told_apart(self):
        with tempfile.TemporaryDirectory() as folder:
            self.assertIn('II', install.check_install(game(Path(folder) / 'swkotor2', second=True)))


class Finding(unittest.TestCase):
    def test_steam_libraries_on_other_drives_are_looked_in(self):
        with tempfile.TemporaryDirectory() as folder:
            steam = Path(folder) / 'Steam'
            (steam / 'steamapps').mkdir(parents=True)
            other = Path(folder) / 'Library2'
            (steam / 'steamapps' / 'libraryfolders.vdf').write_text(
                '"libraryfolders"\n{\n "0"\n {\n  "path"  "%s"\n }\n "1"\n {\n  "path"  "%s"\n }\n}\n'
                % (str(steam).replace('\\', '\\\\'), str(other).replace('\\', '\\\\')), encoding='utf-8')
            self.assertEqual(install.steam_libraries(steam), [steam, other])
            game(other / 'steamapps' / 'common' / 'swkotor')
            registry = lambda path, value: str(steam) if path == r'Software\Valve\Steam' else None  # noqa: E731
            self.assertEqual(install.find_install(env={}, registry=registry), other / 'steamapps' / 'common' / 'swkotor')

    def test_gog_is_found_by_its_registry_entry(self):
        with tempfile.TemporaryDirectory() as folder:
            gog = game(Path(folder) / 'GOG Games' / 'Star Wars - KotOR')
            registry = lambda path, value: str(gog) if 'GOG.com' in path else None  # noqa: E731
            self.assertEqual(install.find_install(env={}, registry=registry), gog)

    def test_nothing_found_is_none(self):
        self.assertIsNone(install.find_install(env={}, registry=lambda path, value: None))


class Copying(unittest.TestCase):
    def test_the_game_data_is_copied_and_checked_without_saves_or_mods(self):
        with tempfile.TemporaryDirectory() as folder:
            source = game(Path(folder) / 'swkotor')
            target = Path(folder) / 'mod' / 'test-install'
            target.parent.mkdir()
            said = []
            got = install.copy_game(source, target, progress=said.append)
            self.assertEqual(got['files'], 6)
            self.assertEqual((target / 'modules' / 'end_m01aa.rim').read_bytes(), b'y' * 100)
            self.assertEqual(list((target / 'saves').iterdir()), [])          # an empty saves folder of its own
            self.assertEqual(list((target / 'Override').iterdir()), [])       # and no mods
            self.assertTrue((source / 'saves' / '000001 - Quick' / 'savegame.sav').is_file())   # theirs untouched
            self.assertFalse(target.with_name('test-install.partial').exists())
            self.assertIn('saves and mods are not copied', said[0])

    def test_it_never_copies_over_what_is_there(self):
        with tempfile.TemporaryDirectory() as folder:
            source = game(Path(folder) / 'swkotor')
            target = Path(folder) / 'test-install'
            target.mkdir()
            with self.assertRaises(install.SetupError):
                install.copy_game(source, target, progress=lambda line: None)

    def test_not_enough_room_says_how_much_is_needed(self):
        with tempfile.TemporaryDirectory() as folder:
            source = game(Path(folder) / 'swkotor')
            with self.assertRaises(install.SetupError) as caught:
                install.copy_game(source, Path(folder) / 'test-install', progress=lambda line: None,
                                  disk_usage=lambda path: Usage(10, 9, 1))
            self.assertIn('Not enough free space', str(caught.exception))
            self.assertFalse((Path(folder) / 'test-install').exists())

    def test_not_into_the_game_folder(self):
        with tempfile.TemporaryDirectory() as folder:
            source = game(Path(folder) / 'swkotor')
            with self.assertRaises(install.SetupError):
                install.copy_game(source, source / 'copy', progress=lambda line: None)

    def test_a_copy_that_did_not_finish_is_started_again(self):
        with tempfile.TemporaryDirectory() as folder:
            source = game(Path(folder) / 'swkotor')
            target = Path(folder) / 'test-install'
            (Path(folder) / 'test-install.partial' / 'data').mkdir(parents=True)
            (Path(folder) / 'test-install.partial' / 'data' / 'half.bif').write_bytes(b'h')
            install.copy_game(source, target, progress=lambda line: None)
            self.assertFalse((target / 'data' / 'half.bif').exists())


class TheSetupTool(unittest.TestCase):
    def test_if_needed_does_nothing_when_the_copy_is_there(self):
        import setup_game
        with tempfile.TemporaryDirectory() as folder:
            original = setup_game.ROOT
            setup_game.ROOT = Path(folder)
            try:
                game(Path(folder) / 'test-install')
                self.assertEqual(setup_game.main(['--if-needed'], ask=lambda prompt: self.fail('asked')), 0)
            finally:
                setup_game.ROOT = original

    def test_nothing_found_asks_and_enter_stops(self):
        import setup_game
        with tempfile.TemporaryDirectory() as folder:
            original, finder = setup_game.ROOT, setup_game.find_install
            setup_game.ROOT, setup_game.find_install = Path(folder), lambda: None
            try:
                self.assertEqual(setup_game.main([], ask=lambda prompt: ''), 1)
                self.assertFalse((Path(folder) / 'test-install').exists())
            finally:
                setup_game.ROOT, setup_game.find_install = original, finder


if __name__ == '__main__':
    unittest.main()
