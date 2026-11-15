"""How they fight: their own stated way, what the game is told to hold back, and what they used (fight.py)."""
from pathlib import Path
import sys
import time
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_build  # noqa: E402
from test_character_sheet import GAME_ID, sheet, temp_dir  # noqa: E402
from test_doing import Port  # noqa: E402
from test_heal import Fighter, GRENADE, MEDPAC, bodies  # noqa: E402

from kotor_player2 import fight  # noqa: E402
from kotor_player2.controller import Controller  # noqa: E402
from kotor_player2.engine import GameBridge  # noqa: E402
from kotor_player2.profile import ProfileStore  # noqa: E402

OWN = dict(level=1, classes=[dict(id=1, name='Scout', level=1)], feats=[dict(id=11, name='Flurry'), dict(id=30, name='Rapid Shot')],
           powers=[dict(id=3, name='Stun')])


class TheirWay(unittest.TestCase):
    def test_a_stated_way_is_kept_as_three_plain_choices_and_a_reason(self):
        self.assertEqual(fight.clean_style(dict(feats=True, powers=False, grenades=False, why='  I do not   throw fire into a crowd. ')),
                         dict(feats=True, powers=False, grenades=False, why='I do not throw fire into a crowd.'))
        self.assertEqual(fight.clean_style(dict(grenades=False))['feats'], True)        # what was not said plainly is used
        for nothing in (None, {}, dict(feats='yes'), 'all of it'):
            self.assertIsNone(fight.clean_style(nothing))
        with self.assertRaises(ValueError):
            fight.check_style(dict(why='I fight.'))

    def test_what_the_game_is_told_to_hold_back(self):
        self.assertEqual(fight.holds(None), 0)
        self.assertEqual(fight.holds(dict(feats=True, powers=True, grenades=True)), 0)
        self.assertEqual(fight.holds(dict(feats=True, powers=False, grenades=False)), 6)
        self.assertEqual(fight.holds(dict(feats=False, powers=True, grenades=True)), 1)
        self.assertEqual(fight.holds(None, heals=False), 8)                             # their partner's say, above theirs
        self.assertEqual(fight.holds(dict(feats=True, powers=True, grenades=False), heals=False), 12)

    def test_it_is_asked_again_only_when_what_they_can_do_has_changed(self):
        gear = dict(bag=[dict(MEDPAC)])
        first = fight.stamp(OWN, gear)
        self.assertEqual(fight.stamp(dict(OWN, hp=3), dict(bag=[dict(MEDPAC, stack=1)])), first)
        self.assertNotEqual(fight.stamp(dict(OWN, feats=OWN['feats'] + [dict(id=8, name='Critical Strike')]), gear), first)
        self.assertNotEqual(fight.stamp(dict(OWN, powers=[]), gear), first)
        self.assertNotEqual(fight.stamp(OWN, dict(bag=[dict(GRENADE)])), first)

    def test_the_question_is_put_to_them_as_a_habit_of_theirs(self):
        system, user = (m['content'] for m in fight.style_messages('WHO YOU ARE: Dessa.', 'WHAT YOU ARE AND CAN DO: Flurry.', ['Frag Grenade']))
        self.assertIn('not from what would win fastest', system)
        self.assertIn('WHO YOU ARE: Dessa.', system)
        self.assertIn('WHAT YOU ARE AND CAN DO: Flurry.', system)
        self.assertEqual(user, 'What you carry that is thrown: Frag Grenade.\nHow do you fight?')
        self.assertIn('nothing just now', fight.style_messages('x', '', [])[1]['content'])

    def test_their_record_says_it_in_plain_words(self):
        self.assertEqual(fight.style_line('Dessa', dict(feats=True, powers=True, grenades=False, why='Fire does not choose.')),
                         'Dessa settled how they fight: they use their trained attacks and the Force; they leave grenades alone. '
                         'Their reason: "Fire does not choose."')
        self.assertEqual(fight.style_line('Dessa', dict(feats=False, powers=False, grenades=False, why='')), 'Dessa settled how they fight: plain attacks only.')

    def test_what_the_game_queued_is_named_from_the_games_own_lists(self):
        gear = dict(bag=[dict(GRENADE)])
        used = fight.named([('attack_object', None, None, None), ('use_feat', 30, None, None), ('use_talent_on_object', None, None, None),
                            ('cast_spell_at_object', None, 'G_W_FRAGGREN01', 87), ('cast_spell_at_object', None, None, 3)], OWN, gear)
        self.assertEqual(used, dict(feats={'Rapid Shot'}, powers={'Stun'}, items={'Frag Grenade'}))
        self.assertEqual(fight.used_line('Dessa', used), 'In that fight Dessa used Rapid Shot, Stun and Frag Grenade.')
        self.assertEqual(fight.used_line('Dessa', fight.named([('attack_object', None, None, None)], OWN, gear)), '')
        gone = fight.named([('cast_spell_at_object', None, 'g_w_fraggren01', 87)], OWN, dict(bag=[]), known={'g_w_fraggren01': 'Frag Grenade'})
        self.assertEqual(gone['items'], {'Frag Grenade'})                              # the last one, thrown: still named


class TheGamesSide(unittest.TestCase):
    def test_the_hold_is_sent_to_the_host_and_their_queue_is_read_from_it(self):
        bridge = object.__new__(GameBridge)
        bridge.host = Port(dict(dumpobject=dict(actions=[dict(type='use_talent_on_object', sub=dict(type='cast_spell_at_object', item='g_w_fraggren01', spell=87)),
                                                         dict(type='use_feat', feat=30)])))
        self.assertTrue(bridge.brain_holds(340, 6))
        self.assertEqual(bridge.host.commands, ['brainholds 340 6'])
        self.assertEqual(bridge.own_actions(340), [('use_talent_on_object', None, None, None), ('cast_spell_at_object', None, 'g_w_fraggren01', 87),
                                                   ('use_feat', 30, None, None)])
        bridge.host = None
        self.assertEqual((bridge.brain_holds(340, 6), bridge.own_actions(340)), (False, []))


class Styled(test_build.Mind):
    """A mind that, asked how it fights, leaves grenades alone."""
    asked, answer = 0, dict(feats=True, powers=True, grenades=False, why='I will not throw fire into a room I am standing in.')

    def choose_style(self, profile, own=None, gear=None):
        Styled.asked += 1
        if isinstance(Styled.answer, Exception):
            raise Styled.answer
        return fight.check_style(Styled.answer)


class Armed(Fighter):
    """Their character with a sheet the game reports, on a host that can hold things back and list their queue."""
    def __init__(self):
        super().__init__()
        self.held, self.queue, self.fighting = [], [], False

    def observe(self):
        return dict(super().observe(), own_sheet=dict(OWN), fighting=self.fighting)

    def brain_holds(self, body_id, mask):
        self.held.append((body_id, mask))
        return True

    def own_actions(self, body_id):
        return list(self.queue)


class InTheRunningCompanion(unittest.TestCase):
    def setUp(self):
        test_build.Mind.calls = []
        Styled.asked, Styled.answer = 0, dict(feats=True, powers=True, grenades=False, why='I will not throw fire into a room I am standing in.')
        self.temp = temp_dir()
        self.profile = ProfileStore(Path(self.temp.name) / 'profile.json')
        self.profile.configure({'game_client_id': GAME_ID, 'equipment': 'player'})
        self.profile.set_sheet(sheet())
        self.profile.mark_introduced()
        self.bridge = Armed()
        self.controller = Controller(self.temp.name, self.profile, bridge=self.bridge, client_factory=Styled)
        self.controller._set(mode='player2')

    tearDown = __import__('test_doing').WhatTheyAreToldHappened.tearDown
    remembered = __import__('test_doing').WhatTheyAreToldHappened.remembered

    def run_for(self, ticks=1):
        for _ in range(ticks):
            self.controller.last_observe = 0
            self.controller.tick()
            deadline = time.monotonic() + 5
            while self.controller.style_future is not None and not self.controller.style_future.done() and time.monotonic() < deadline:
                time.sleep(0.01)

    def test_they_state_their_way_once_and_the_game_is_told_what_to_hold_back(self):
        self.run_for(4)
        self.assertEqual(Styled.asked, 1)
        self.assertEqual(self.profile.snapshot()['fight_style'], dict(feats=True, powers=True, grenades=False, why='I will not throw fire into a room I am standing in.'))
        self.assertEqual(self.bridge.held[-1], (340, 4))                    # grenades held back, by their own say
        self.assertEqual(self.bridge.asked[-1], True)
        self.assertIn('Dessa settled how they fight: they use their trained attacks and the Force; they leave grenades alone. '
                      'Their reason: "I will not throw fire into a room I am standing in."', self.remembered())

    def test_until_they_have_said_the_game_uses_what_they_have(self):
        Styled.answer = RuntimeError('no answer')
        self.run_for(3)
        self.assertEqual(self.bridge.held[-1], (340, 0))
        self.assertIsNone(self.profile.snapshot()['fight_style'])
        self.assertEqual(Styled.asked, 1)                                   # and they are not asked again at once

    def test_it_is_stated_again_when_what_they_can_do_has_changed(self):
        self.run_for(3)
        self.bridge.gear_now = test_build.gear(bag=[dict(MEDPAC)])          # the grenades are gone
        self.bridge.gear_tick = (self.bridge.gear_tick[0] + 1, self.bridge.gear_tick[1])
        self.controller.style_tried = float('-inf')
        self.run_for(3)
        self.assertEqual(Styled.asked, 2)

    def test_their_partners_say_about_medpacs_is_held_too(self):
        self.run_for(3)
        self.profile.configure({'heals': False})
        self.run_for()
        self.assertEqual(self.bridge.held[-1], (340, 12))

    def test_told_to_hold_back_the_brain_is_taken_off_and_they_are_not_asked_how_they_fight(self):
        self.profile.configure({'fights': False})
        self.run_for(3)
        self.assertEqual((self.bridge.asked, self.bridge.held, Styled.asked), ([False], [], 0))

    def test_what_they_used_in_a_fight_goes_into_their_record_when_it_is_over(self):
        self.run_for(3)
        self.bridge.fighting, self.bridge.queue = True, [('use_feat', 30, None, None)]
        self.run_for()
        self.bridge.queue = [('cast_spell_at_object', None, 'g_w_fraggren01', 87)]
        self.run_for()
        self.assertNotIn('In that fight', ' '.join(self.remembered()))      # not while it lasts
        self.bridge.fighting, self.bridge.queue = False, []
        self.run_for(2)
        self.assertEqual([t for t in self.remembered() if t.startswith('In that fight')], ['In that fight Dessa used Rapid Shot and Frag Grenade.'])

    def test_a_fight_of_plain_attacks_leaves_no_such_line(self):
        self.run_for(3)
        self.bridge.fighting, self.bridge.queue = True, [('attack_object', None, None, None)]
        self.run_for()
        self.bridge.fighting = False
        self.run_for()
        self.assertEqual([t for t in self.remembered() if t.startswith('In that fight')], [])

    def test_they_are_not_asked_in_the_middle_of_a_fight(self):
        self.bridge.fighting = True
        self.run_for(3)
        self.assertEqual(Styled.asked, 0)


if __name__ == '__main__':
    unittest.main()
