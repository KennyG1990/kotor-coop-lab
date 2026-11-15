"""What they agreed to do while their body was away, or the game was paused, is done once they can (Controller._carry_out_held)."""
from pathlib import Path
import sys
import threading
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from kotor_player2 import controller as controlling  # noqa: E402
from kotor_player2.controller import Controller  # noqa: E402

FOOTLOCKER = dict(id=7, name='Footlocker', type='placeable', dist=3.0, container=True)
HERE = dict(connected=True, actions_allowed=True, nearby=[FOOTLOCKER])


class Bridge:
    def __init__(self, replies):
        self.replies, self.asked = list(replies), []

    def intent(self, intent):
        self.asked.append(intent['kind'])
        reply = self.replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return reply


def companion(replies):
    c = object.__new__(Controller)
    c.lock = threading.Lock()
    c.state = dict(context=HERE, last_action='')
    c.bridge = Bridge(replies)
    c.attempt_line, c.attempt_of_list, c.held_intent = None, False, None
    c.intent = dict(kind='interact', target_id=7, skill=None)
    c.handed = []
    c._handed_back = c.handed.append
    return c


class HeldIntentTests(unittest.TestCase):
    def test_done_as_soon_as_they_are_back(self):
        c = companion(['The game accepted the interact.'])
        c.held_intent = (c.intent, 100.0)
        c._carry_out_held(dict(HERE, connected=False), 101.0)
        self.assertEqual(c.bridge.asked, [])                       # still away: nothing yet
        c._carry_out_held(HERE, 102.0)
        self.assertEqual(c.bridge.asked, ['interact'])
        self.assertIsNone(c.held_intent)
        self.assertEqual(c.state['last_action'], 'The game accepted the interact.')

    def test_still_held_back_it_is_tried_again(self):
        c = companion(['Intent deferred while the host is paused, in a menu or in dialogue.', 'Done.'])
        c.held_intent = (c.intent, 100.0)
        c._carry_out_held(HERE, 101.0)
        self.assertIsNotNone(c.held_intent)
        c._carry_out_held(HERE, 102.0)
        self.assertEqual(c.bridge.asked, ['interact', 'interact'])
        self.assertIsNone(c.held_intent)

    def test_too_late_it_is_let_go_and_they_are_told(self):
        c = companion([])
        c.held_intent = (c.intent, 100.0)
        c._carry_out_held(HERE, 100.0 + controlling.HELD_SECONDS + 1)
        self.assertEqual(c.bridge.asked, [])
        self.assertIn('Footlocker', c.attempt_line or '')
        self.assertIn('not done', c.attempt_line)

    def test_something_asked_since_stands_instead(self):
        c = companion([])
        c.held_intent = (c.intent, 100.0)
        c.intent = dict(kind='follow', target_id=None, skill=None)
        c._carry_out_held(HERE, 101.0)
        self.assertEqual(c.bridge.asked, [])
        self.assertIsNone(c.held_intent)
        self.assertIsNone(c.attempt_line)

    def test_a_refusal_is_told_to_them(self):
        c = companion([ValueError('that is locked')])
        c.held_intent = (c.intent, 100.0)
        c._carry_out_held(HERE, 101.0)
        self.assertIn('that is locked', c.attempt_line)

    def test_a_held_hand_back_is_recorded_only_once_done(self):
        c = companion(['Handed over: g_w_blstrpstl001.'])
        c.intent = dict(kind='hand_back', target_id=None, skill='g_w_blstrpstl001')
        c.held_intent = (c.intent, 100.0)
        c._carry_out_held(HERE, 101.0)
        self.assertEqual(c.handed, ['g_w_blstrpstl001'])


if __name__ == '__main__':
    unittest.main()
