"""A level decided on is not lost when the game will not take it at that moment.

The game lets a level be taken only between conversations and fights, and on a busy host that comes and goes
within seconds, while their answer from Player2 takes several seconds to arrive. Seen live: the offer was open,
the answer came back eleven seconds later to "no level-up allowed now", the decision was thrown away and Player2
was asked again, five times running. Now the decision is kept and taken when the game next offers that level."""
from pathlib import Path
import sys
import time
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_build import Bridge, Mind, options  # noqa: E402
from test_character_sheet import GAME_ID, sheet, temp_dir  # noqa: E402

from kotor_player2.controller import LEVEL_RETRY_SECONDS, Controller  # noqa: E402
from kotor_player2.profile import ProfileStore  # noqa: E402

THEIRS = 'c2|a-1|s4:3,6:2|f84|p'


class Busy(Bridge):
    """A game that will not take a level for the first few tries (the host is in a conversation), then will."""
    def __init__(self, busy_for):
        super().__init__()
        self.waiting, self.busy_for, self.tried, self.gear_tick = self.waiting[:1], busy_for, [], None

    def take_level(self, choice):
        self.tried.append(choice)
        if len(self.tried) <= self.busy_for:
            return False, 'no level-up allowed now'
        return super().take_level(choice)


class ALevelDecidedOnIsKeptUntilTheGameAllowsIt(unittest.TestCase):
    def setUp(self):
        Mind.calls = []
        Mind.level_answer = dict(ability=None, skills=[dict(id=4, ranks=3), dict(id=6, ranks=2)], feats=[84], powers=[],
                                 why='I would rather talk my way past a guard than shoot him.')
        Mind.gear_answer = dict(changes=[], why='')
        self.temp = temp_dir()
        self.profile = ProfileStore(Path(self.temp.name) / 'profile.json')
        self.profile.configure({'game_client_id': GAME_ID})
        self.profile.set_sheet(sheet())
        self.profile.mark_introduced()

    def tearDown(self):
        for pool in (self.controller.executor, self.controller.health_executor, self.controller.memory_executor):
            pool.shutdown(wait=True, cancel_futures=True)
        self.controller.close_memory()
        self.temp.cleanup()

    def play(self, busy_for):
        self.bridge = Busy(busy_for)
        self.controller = Controller(self.temp.name, self.profile, bridge=self.bridge, client_factory=Mind)
        self.controller._set(mode='player2')

    def run_for(self, ticks=1):
        for _ in range(ticks):
            self.controller.last_observe = 0
            self.controller.last_level_try = float('-inf')   # as if the wait between tries had passed
            deadline = time.monotonic() + 5
            self.controller.tick()
            while self.controller.pending and time.monotonic() < deadline:
                time.sleep(0.01)
                self.controller.tick()

    def asked(self):
        return [c for c in Mind.calls if c[0] == 'level']

    def test_they_are_asked_once_and_the_level_is_taken_when_the_game_allows(self):
        self.play(busy_for=3)
        self.run_for()
        self.assertEqual((len(self.asked()), self.bridge.taken), (1, []))
        panel = self.controller.snapshot()
        self.assertIn('will take it as soon as the game allows', panel['last_action'])
        self.assertEqual(panel['error'], '')
        self.run_for(3)
        self.assertEqual(self.bridge.taken, [THEIRS])             # their own picks, not the game's
        self.assertEqual(len(self.asked()), 1)                    # and they were not asked again
        self.assertEqual(self.bridge.tried, [THEIRS] * 4)
        self.assertIn('Level 2', self.controller.snapshot()['last_action'])
        self.assertIsNone(self.controller.level_decided)
        self.assertTrue(any('I would rather talk my way past a guard' in c for c in self.bridge.guest.commands))

    def test_it_is_tried_again_sooner_than_a_new_level_is_looked_for(self):
        self.assertLess(LEVEL_RETRY_SECONDS, 20)
        self.play(busy_for=1)
        self.run_for()
        self.controller.last_observe = 0
        self.controller.tick()                                    # at once: too soon, nothing is tried
        self.assertEqual(len(self.bridge.tried), 1)

    def test_a_decision_is_for_one_level_only(self):
        self.play(busy_for=1)
        self.run_for()
        self.bridge.waiting = [options(level=3, feat_choices=0, recommended='c2|a-1|s2:5|f|p')]   # another level is offered instead
        self.run_for()
        self.assertEqual([c[1] for c in self.asked()], [2, 3])    # asked afresh for the level now waiting

    def test_if_the_player_takes_over_deciding_what_they_had_decided_is_let_go(self):
        self.play(busy_for=1)
        self.run_for()
        self.profile.configure({'level_ups': 'player'})
        self.run_for()
        self.assertEqual(self.bridge.taken, [])
        self.assertIsNone(self.controller.level_decided)
        self.assertIn('waiting for you to choose', self.controller.snapshot()['last_action'])

    def test_one_persons_decision_is_never_taken_by_another(self):
        self.play(busy_for=1)
        self.run_for()
        self.controller.level_decided = ('Someone Else',) + self.controller.level_decided[1:]
        self.run_for()
        self.assertEqual(len(self.asked()), 2)                    # the person here now is asked for themselves

    def test_without_player2_the_games_picks_wait_in_the_same_way(self):
        self.play(busy_for=2)
        self.controller._set(mode='scripted')
        self.run_for(3)
        self.assertEqual((self.bridge.taken, self.asked()), (['c2|a-1|s2:5|f113|p'], []))


if __name__ == '__main__':
    unittest.main()
