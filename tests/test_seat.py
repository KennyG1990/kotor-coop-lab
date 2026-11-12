"""The second seat is a friend's or the companion's. Player2 off takes the companion out of the game."""
from concurrent.futures import Future
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_build import Bridge as BuildBridge, Mind, options  # noqa: E402
from test_character_sheet import GAME_ID, Guest, sheet, temp_dir  # noqa: E402

from kotor_player2.controller import Controller  # noqa: E402
from kotor_player2.engine import GameBridge  # noqa: E402
from kotor_player2.profile import ProfileStore  # noqa: E402


class Bridge(BuildBridge):
    """A companion that can leave the game and come back to it."""
    def __init__(self, in_game=True):
        super().__init__()
        self.waiting = []
        self.left = self.joined = self.launched = 0
        if not in_game:
            self.guest = None

    def leave(self):
        if not self.guest:
            return False
        self.left += 1
        self.guest = None
        self.gear_tick = None
        return True

    def join(self):
        self.joined += 1
        self.guest = Guest()
        self.gear_tick = (1, 1)
        return 'Companion connected. Existing saves were preserved.'

    def launch_host(self):
        self.launched += 1
        self.host = object()

    held_by = ''                                     # a friend's name while they hold the only seat

    def seat_held_by_other(self):
        return '' if self.guest else self.held_by


class TheSeat(unittest.TestCase):
    def setUp(self):
        Mind.calls = []
        Mind.level_answer = dict(ability=None, skills=[], feats=[84], powers=[], why='Because.')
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

    def start(self, bridge, mode='scripted'):
        self.bridge = bridge
        self.controller = Controller(self.temp.name, self.profile, bridge=bridge, client_factory=Mind)
        self.controller._set(mode=mode)
        return self.controller

    def look(self):
        self.controller.last_observe = 0
        self.controller.tick()

    def remembered(self):
        return [e['text'] for e in self.controller.record.select(newest_first=False)] if self.controller.record else []

    def test_player2_off_takes_the_companion_out_of_the_game(self):
        controller = self.start(Bridge())
        self.look()
        self.assertTrue(controller.snapshot()['connected'])
        controller._handle('mode', 'off')
        state = controller.snapshot()
        self.assertEqual((self.bridge.left, self.bridge.guest), (1, None))
        self.assertEqual((state['mode'], state['connected'], state['gear'], state['context']), ('off', False, None, {}))
        self.assertIn('Dessa has left the game', state['last_action'])
        self.assertIn('the seat is free for a friend', state['last_action'])
        self.assertTrue(any('stepped away from the journey' in t for t in self.remembered()))

    def test_with_player2_off_nothing_of_theirs_acts(self):
        bridge = Bridge()
        bridge.waiting = [options()]
        controller = self.start(bridge)
        controller._handle('mode', 'off')
        for _ in range(3):
            self.look()
        self.assertEqual((bridge.taken, bridge.worn, bridge.joined, Mind.calls), ([], [], 0, []))
        self.assertFalse(controller.snapshot()['connected'])

    def test_turning_it_back_on_brings_the_same_companion_back(self):
        controller = self.start(Bridge(), mode='player2')
        self.look()
        controller._handle('mode', 'off')
        controller._handle('mode', 'player2')
        self.assertEqual(self.bridge.joined, 1)
        self.assertIn('Dessa is back in the game', controller.snapshot()['last_action'])
        self.look()
        self.assertTrue(controller.snapshot()['connected'])
        texts = self.remembered()
        self.assertTrue(any('rejoined the journey' in t and 'not there' in t for t in texts))
        self.assertLess(next(i for i, t in enumerate(texts) if 'stepped away' in t),
                        next(i for i, t in enumerate(texts) if 'rejoined' in t))
        controller._handle('mode', 'scripted')          # already in the game: no second join
        self.assertEqual(self.bridge.joined, 1)

    def test_a_companion_who_was_never_in_the_game_is_not_brought_in_by_the_switch(self):
        controller = self.start(Bridge(in_game=False), mode='off')
        controller._handle('mode', 'player2')
        self.assertEqual((self.bridge.joined, self.bridge.left), (0, 0))
        controller._handle('mode', 'off')
        self.assertEqual(self.bridge.left, 0)
        self.assertNotIn('has left the game', controller.snapshot()['last_action'])
        self.assertEqual(self.remembered(), [])

    def test_they_cannot_be_connected_while_player2_is_off(self):
        controller = self.start(Bridge(in_game=False), mode='off')
        with self.assertRaises(ValueError) as refused:
            controller._handle('connect', None)
        self.assertIn('seat is left for a friend', str(refused.exception))
        self.assertEqual(self.bridge.joined, 0)

    def test_with_player2_off_the_game_can_still_be_started_for_hosting(self):
        bridge = Bridge(in_game=False)
        bridge.host = None
        controller = self.start(bridge, mode='off')
        controller._handle('connect', None)
        self.assertEqual((bridge.launched, bridge.joined), (1, 0))
        self.assertIn('free for a friend', controller.snapshot()['last_action'])

    def test_while_a_friend_holds_the_seat_turning_it_on_is_refused_and_says_why(self):
        controller = self.start(Bridge(), mode='player2')
        self.look()
        controller._handle('mode', 'off')
        self.bridge.held_by = 'Mara'                     # a friend joined while the companion was away
        said = controller.snapshot()['last_action']
        for mode in ('player2', 'scripted'):
            with self.assertRaises(ValueError) as refused:
                controller._handle('mode', mode)
            self.assertEqual(str(refused.exception), 'Mara holds the party seat, so your companion stays out of the game. '
                                                     'Bring your companion in once they have left.')
        state = controller.snapshot()
        self.assertEqual((state['mode'], state['connected'], self.bridge.joined), ('off', False, 0))
        self.assertEqual(state['last_action'], said)     # nothing else changed
        self.bridge.held_by = ''                         # the friend left
        controller._handle('mode', 'player2')
        self.assertEqual(self.bridge.joined, 1)
        self.assertIn('Dessa is back in the game', controller.snapshot()['last_action'])

    def test_and_so_is_connecting_a_companion_who_was_never_in_this_game(self):
        bridge = Bridge(in_game=False)
        bridge.held_by = 'Mara'
        controller = self.start(bridge, mode='off')
        with self.assertRaises(ValueError):
            controller._handle('mode', 'player2')
        self.assertEqual(controller.snapshot()['mode'], 'off')
        controller._set(mode='scripted')                 # however the mode came to be on, Connect is refused too
        with self.assertRaises(ValueError) as refused:
            controller._handle('connect', None)
        self.assertIn('Mara holds the party seat', str(refused.exception))
        self.assertEqual(bridge.joined, 0)

    def test_a_companion_already_in_the_game_changes_mode_freely(self):
        controller = self.start(Bridge(), mode='scripted')
        self.bridge.held_by = 'Mara'                     # asked of a bridge whose companion is in: never said
        controller._handle('mode', 'player2')
        self.assertEqual((controller.snapshot()['mode'], self.bridge.joined), ('player2', 0))

    def test_a_choice_still_being_thought_over_is_dropped_when_they_leave(self):
        bridge = Bridge()
        controller = self.start(bridge, mode='player2')
        for kind, payload in (('level', options()), ('gear', bridge.gear())):
            controller._set(mode='player2')
            bridge.guest = Guest()
            answer = Future()
            answer.set_result(dict(ability=None, skills=[], feats=[84], powers=[], changes=[dict(slot=4, item=1)], why='x'))
            controller.pending = (answer, controller.epoch, (kind, payload))
            controller._handle('mode', 'off')
            controller._finish()
            self.assertIsNone(controller.pending)
        self.assertEqual((bridge.taken, bridge.worn), ([], []))

    def test_pressing_connect_after_they_stepped_away_does_not_bring_them_back_twice(self):
        controller = self.start(Bridge())
        self.look()
        controller._handle('mode', 'off')
        controller._set(mode='scripted')                 # the mode is chosen, then Connect is pressed by hand
        controller._handle('connect', None)
        controller._handle('mode', 'player2')
        self.assertEqual(self.bridge.joined, 1)


class Hosting:
    """A host's game, as it reports its seats and who is in it."""
    def __init__(self, seats, taken, names):
        self.answer = dict(options=dict(partySeats=seats), partySeats=dict(taken=taken, present=[]),
                           clients=[dict(name=name, guest=dict(id=300 + i)) for i, name in enumerate(names)])

    def state(self, command='netstatus'):
        return self.answer


class WhoHoldsTheSeat(unittest.TestCase):
    def bridge(self, host, guest=None):
        temp = temp_dir()
        self.addCleanup(temp.cleanup)
        profile = ProfileStore(Path(temp.name) / 'profile.json')
        profile.set_sheet(sheet())
        made = GameBridge.__new__(GameBridge)
        made.profile, made.host, made.guest = profile, host, guest
        return made

    def test_it_is_asked_of_the_hosts_game(self):
        self.assertEqual(self.bridge(Hosting(1, 1, ['Mara'])).seat_held_by_other(), 'Mara')
        self.assertEqual(self.bridge(Hosting(2, 2, ['Mara', 'Jon'])).seat_held_by_other(), 'Mara')
        self.assertEqual(self.bridge(Hosting(1, 1, [])).seat_held_by_other(), 'Someone')

    def test_a_free_seat_or_no_seats_or_no_game_is_nobody(self):
        self.assertEqual(self.bridge(Hosting(1, 0, [])).seat_held_by_other(), '')
        self.assertEqual(self.bridge(Hosting(2, 1, ['Mara'])).seat_held_by_other(), '')     # the second seat is free
        self.assertEqual(self.bridge(Hosting(0, 0, ['Mara'])).seat_held_by_other(), '')     # this game keeps no seats
        self.assertEqual(self.bridge(None).seat_held_by_other(), '')
        self.assertEqual(self.bridge(Hosting(1, 1, ['Dessa']), guest=object()).seat_held_by_other(), '')   # it is theirs


if __name__ == '__main__':
    unittest.main()
