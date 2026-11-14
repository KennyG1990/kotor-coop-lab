"""What they meant to act on is gone by the time their answer comes (the model takes seconds; the game moves on).
Seen in a hidden game on the free model, 2026-11-14: the game refused the order, the fault went up through the
companion's loop, and the reply was never said."""
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_plan import FOLLOW, LOCKER, InPlay, go, use  # noqa: E402


class TheThingIsNoLongerThere(InPlay):
    def gone(self):
        self.bridge.things = [thing for thing in self.bridge.things if thing['id'] != LOCKER['id']]

    def test_they_still_say_what_they_said_and_nothing_is_done(self):
        self.gone()
        self.say('Go and open that footlocker.', use(LOCKER))                 # would have raised out of the loop
        history = self.profile.snapshot()['history']
        self.assertEqual([turn['content'] for turn in history[-2:]], ['Go and open that footlocker.', 'On it.'])
        self.assertEqual(self.bridge.sent, [])
        self.assertIn('Could not do it: Target is absent', self.controller.snapshot()['last_action'])
        self.assertEqual(self.controller.snapshot()['error'], '')

    def test_they_go_on_as_they_were_and_no_list_is_begun(self):
        self.say('Stay with me.', FOLLOW)
        self.gone()
        self.say('Go to the footlocker and open it.', go(LOCKER), use(LOCKER))
        self.assertEqual(self.controller.intent['kind'], 'follow')
        self.assertFalse(self.controller.plan)
        self.assertIsNone(self.controller.step)


if __name__ == '__main__':
    unittest.main()
