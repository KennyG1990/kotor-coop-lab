"""How to talk to them, shown once on the game's own screen (the owner, 2026-11-14: "I don't actually know how to open
a conversation with this npc"). The game says it, not the companion: nothing of it is in their voice or their record."""
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_plan import InPlay  # noqa: E402

from kotor_player2 import talk  # noqa: E402
from kotor_player2.engine import GameBridge  # noqa: E402


class ShownOnce(InPlay):
    def setUp(self):
        super().setUp()
        self.shown = []
        self.bridge.hint = lambda text: self.shown.append(text) or True
        self.controller.hinted = False

    def test_beside_the_player_and_free_to_act_the_game_says_how_to_talk_to_them_once(self):
        name = self.profile.snapshot()['name']
        self.look()
        self.look()
        self.assertEqual(self.shown, [f'Click {name} to talk with them. Press Enter to type to them.'])
        self.assertEqual(len(self.profile.snapshot()['history']), 0)          # nothing was said by anyone

    def test_it_waits_while_the_player_is_in_a_menu_or_a_conversation(self):
        self.bridge.allowed = False
        self.look()
        self.assertEqual(self.shown, [])
        self.bridge.allowed = True
        self.look()
        self.assertEqual(len(self.shown), 1)

    def test_switched_off_nothing_is_shown(self):
        self.controller._set(mode='off')
        self.look()
        self.assertEqual(self.shown, [])

    def test_an_engine_that_cannot_show_it_is_asked_once_and_no_more(self):
        asked = []
        self.bridge.hint = lambda text: asked.append(text) and False
        self.look()
        self.look()
        self.assertEqual(len(asked), 1)


class Sent(unittest.TestCase):
    class Host:
        def __init__(self, fails=False):
            self.sent, self.fails = [], fails

        def cmd(self, line):
            if self.fails:
                raise RuntimeError('refused')
            self.sent.append(line)

    def bridge(self, host):
        bridge = GameBridge.__new__(GameBridge)
        bridge.host = host
        return bridge

    def test_it_goes_to_the_players_screen_as_the_games_own_notice(self):
        host = self.Host()
        self.assertTrue(self.bridge(host).hint(talk.how_to_talk('Dessa')))
        self.assertEqual(host.sent, ['showbark 14 Click Dessa to talk with them. Press Enter to type to them.'])

    def test_a_game_that_refuses_or_is_not_there_is_not_an_error(self):
        self.assertFalse(self.bridge(self.Host(fails=True)).hint('x'))
        self.assertFalse(self.bridge(None).hint('x'))


if __name__ == '__main__':
    unittest.main()
