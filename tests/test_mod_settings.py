"""The mod's own settings, shared by every companion, apart from each companion's own (the owner, 2026-11-16)."""
import base64
from datetime import date
import json
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from kotor_player2 import settings as mod  # noqa: E402
from kotor_player2.budget import CALL_JOULES, CallBudget, OverBudget, apply_settings  # noqa: E402
from kotor_player2.profile import ProfileStore  # noqa: E402
from kotor_player2.settings_page import RESET, SettingsPage, page  # noqa: E402
from kotor_player2 import talk  # noqa: E402


class Game:
    """The engine's modmenu command, as far as the page needs it."""

    def __init__(self):
        self.page, self.picks, self.commands = None, [], []

    def cmd(self, command):
        self.commands.append(command)
        verb, _, rest = command.partition(' ')
        assert verb == 'modmenu'
        if rest.startswith('set '):
            self.page = json.loads(base64.b64decode(rest[4:]))
            return dict(ok=True, output=['modmenu set 1'])
        if rest == 'off':
            self.page = None
            return dict(ok=True, output=['modmenu off'])
        taken, self.picks = self.picks, []
        return dict(ok=True, output=[json.dumps(dict(active=self.page is not None, picks=taken))])


def budget(daily=10):
    clock = [1000.0]
    b = CallBudget(1000, clock=lambda: clock[0], sleep=lambda s: None, daily=daily, today=lambda: date(2026, 11, 16))
    return b


class TheModsOwnSettings(unittest.TestCase):
    def test_the_owners_numbers_are_the_defaults(self):
        self.assertEqual(mod.DEFAULTS, dict(joules_per_day=200, calls_per_minute=6, background_share=0.5, joule_floor=None))

    def test_kept_across_a_restart_and_only_their_choices(self):
        with tempfile.TemporaryDirectory() as root:
            store = mod.GlobalSettings(root)
            store.set('joules_per_day', 100)
            self.assertEqual(mod.GlobalSettings(root).snapshot()['joules_per_day'], 100)
            with self.assertRaises(ValueError):
                store.set('joules_per_day', 7)
            with self.assertRaises(ValueError):
                store.set('equipment', 'player')            # a companion's own choice is not the mod's
            (Path(root) / mod.FILE).write_text(json.dumps(dict(joules_per_day=99999, calls_per_minute=True)))
            self.assertEqual(mod.GlobalSettings(root).snapshot(), mod.DEFAULTS)

    def test_a_click_steps_to_the_next_choice_and_round(self):
        with tempfile.TemporaryDirectory() as root:
            store = mod.GlobalSettings(root)
            seen = [store.cycle('background_share')['background_share'] for _ in range(4)]
            self.assertEqual(seen, [0.75, 0.0, 0.25, 0.5])

    def test_no_setting_is_both_the_mods_and_a_companions(self):
        self.assertFalse(set(mod.DEFAULTS) & {key for key, _, _ in talk.SETTINGS})


class ThePageInTheGamesOptions(unittest.TestCase):
    def test_it_fits_the_games_page(self):
        shown = page(mod.DEFAULTS, spent=12.5, daily=200, balance=5213, companions=[('Nevdara', 50, 3.0), ('Cordelle', None, 9.5)])
        self.assertEqual(len(shown['rows']), 5)
        self.assertTrue(all(0 < len(row) <= 64 for row in shown['rows']))
        self.assertLessEqual(len(shown['button']), 24)
        self.assertIn('12.5 of 200 joules', shown['text'])
        self.assertIn('Nevdara: 3 joules today, at most 50 of their own.', shown['text'])
        self.assertIn(talk.HOW_WE_WORK, shown['text'])          # where each companion's own choices are

    def test_a_click_in_the_game_changes_the_setting_and_the_shared_budget_at_once(self):
        with tempfile.TemporaryDirectory() as root:
            game, shared = Game(), budget(daily=200)
            shared.forced = dict(per_minute=None, floor=None)
            settings_page = SettingsPage(root, game.cmd, shared)
            settings_page.tick(0)
            self.assertEqual(game.page['rows'][0], 'Joules a day: 200')
            game.picks = [0, 1]                                  # joules a day, then calls a minute
            settings_page.tick(1)
            chosen = mod.GlobalSettings(root).snapshot()
            self.assertEqual((chosen['joules_per_day'], chosen['calls_per_minute']), (300, 10))
            self.assertEqual((shared.daily, shared.per_minute), (300, 10))
            self.assertEqual(game.page['rows'][:2], ['Joules a day: 300', 'Calls a minute, each companion: 10'])
            game.picks = [4]                                     # Restore the defaults
            settings_page.tick(2)
            self.assertEqual(game.page['rows'][4], RESET)
            self.assertEqual(mod.GlobalSettings(root).snapshot(), mod.DEFAULTS)
            settings_page.close()
            self.assertIsNone(game.page)

    def test_an_engine_without_the_page_is_left_alone(self):
        def old_engine(command):
            raise RuntimeError('Game refused modmenu: Unknown command modmenu')
        with tempfile.TemporaryDirectory() as root:
            settings_page = SettingsPage(root, old_engine)
            for second in range(3):
                settings_page.tick(second)
            self.assertTrue(settings_page.unsupported)


class EachCompanionsOwn(unittest.TestCase):
    def test_their_own_share_of_the_day_stops_only_them(self):
        b = budget(daily=100)
        b.member('Nevdara', joules_cap=1)
        for _ in range(int(1 / CALL_JOULES)):
            b.take('companion_decision', 'Nevdara')
        with self.assertRaises(OverBudget) as told:
            b.take('companion_decision', 'Nevdara')
        self.assertIn("Nevdara's own share", str(told.exception))
        b.take('companion_decision', 'Cordelle')                # the other goes on
        self.assertEqual(b.snapshot()['by']['Nevdara']['spent'], 1.0)

    def test_one_who_does_not_think_in_the_background_still_answers(self):
        b = budget(daily=100)
        b.member('Nevdara', background=False)
        with self.assertRaises(OverBudget):
            b.take('companion_life_chapter', 'Nevdara')
        b.take('companion_life_chapter', 'Cordelle')
        b.take('companion_decision', 'Nevdara')

    def test_background_off_for_every_companion(self):
        b = budget(daily=100)
        apply_settings(b, dict(mod.DEFAULTS, background_share=0.0))
        with self.assertRaises(OverBudget) as told:
            b.take('companion_life_chapter', 'Cordelle')
        self.assertIn('off for every companion', str(told.exception))
        b.take('companion_decision', 'Cordelle')

    def test_their_choices_are_kept_in_their_own_profile(self):
        with tempfile.TemporaryDirectory() as root:
            one, two = ProfileStore(Path(root) / 'a.json'), ProfileStore(Path(root) / 'b.json')
            one.configure(dict(joules_cap=50, background=False))
            self.assertEqual((one.snapshot()['joules_cap'], one.snapshot()['background']), (50, False))
            self.assertEqual((two.snapshot()['joules_cap'], two.snapshot()['background']), (None, True))
            with self.assertRaises(ValueError):
                one.configure(dict(joules_cap=7))
            self.assertEqual(ProfileStore(Path(root) / 'a.json').snapshot()['joules_cap'], 50)


if __name__ == '__main__':
    unittest.main()
