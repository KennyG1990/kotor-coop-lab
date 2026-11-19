"""Choices nobody prompted (night-run queue item 4): a level-up or a look over their gear gets the memories that bear
on it, found by relevance to the situation, not only the newest eight of their own notes. An early request about how
they train, long buried under the journey since, still reaches the choice."""
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_build  # noqa: E402
from test_build import Mind  # noqa: E402

from kotor_player2.controller import GEAR_SITUATION, LEVEL_SITUATION, NOTES_NEWEST  # noqa: E402

ASKED = 'Kaela said to you: "Learn to treat injuries. I cannot keep patching us both up."'


class Listening(Mind):
    asked = {}

    def choose_level(self, profile, opts, recent=(), asked=()):
        Listening.asked['level'] = list(asked)
        return super().choose_level(profile, opts, recent, asked)

    def choose_gear(self, profile, gear_now, recent=(), asked=()):
        Listening.asked['gear'] = list(asked)
        return super().choose_gear(profile, gear_now, recent, asked)


class WhatAChoiceNobodyPromptedIsGiven(unittest.TestCase):
    tearDown = test_build.TheirBuildInTheRunningCompanion.tearDown
    run_for = test_build.TheirBuildInTheRunningCompanion.run_for

    def setUp(self):
        test_build.TheirBuildInTheRunningCompanion.setUp(self)
        Listening.asked = {}
        self.controller.client_factory = Listening
        self.profile.configure({'long_memory': 'keyword'})
        record = self.controller._memory()
        record.append('said_player', ASKED, how='heard', played=10, people=['Kaela'])
        for n in range(14):
            record.append('arrival', f'Arrived at Taris - corridor {n}.', how='saw', played=100 + n)
        for n in range(10):
            self.profile.record_turn(f'line {n}', f'reply {n}', [f'Kaela likes droids {n}'], None, None)

    def test_a_level_gets_the_old_request_and_the_newest_notes(self):
        self.bridge.gear_tick = None
        self.bridge.waiting = self.bridge.waiting[:1]
        self.controller._set(mode='player2')
        self.run_for()
        asked = Listening.asked['level']
        self.assertTrue(any('Learn to treat injuries' in line for line in asked), asked)
        self.assertEqual([line for line in asked if 'likes droids' in line][-NOTES_NEWEST:],
                         [f'Kaela likes droids {n}' for n in range(10 - NOTES_NEWEST, 10)])
        self.assertFalse(any('likes droids 0' in line for line in asked))   # the old notes are no longer all sent

    def test_a_look_over_their_gear_is_searched_by_its_own_situation(self):
        self.controller._memory().append('said_player', 'Kaela said to you: "Wear the heavy armour I gave you."', how='heard',
                                         played=11, people=['Kaela'])
        self.bridge.waiting = []
        self.controller._set(mode='player2')
        self.run_for(2)
        self.assertTrue(any('heavy armour' in line for line in Listening.asked.get('gear', [])), Listening.asked)

    def test_the_situations_are_written_as_what_is_looked_for(self):
        self.assertIn('what my partner asked of how I train', LEVEL_SITUATION)
        self.assertIn('things my partner gave me or asked me to use', GEAR_SITUATION)

    def test_with_memory_off_the_newest_notes_go_as_before(self):
        self.profile.configure({'long_memory': 'off'})
        self.bridge.gear_tick = None
        self.bridge.waiting = self.bridge.waiting[:1]
        self.controller._set(mode='player2')
        self.run_for()
        self.assertEqual(Listening.asked['level'], [f'Kaela likes droids {n}' for n in range(2, 10)])


if __name__ == '__main__':
    unittest.main()
