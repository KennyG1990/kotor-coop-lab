"""Seeing to wounds: they use a thing that heals on whichever of the two is badly hurt (heal.py)."""
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_build  # noqa: E402
from test_build import Mind  # noqa: E402
from test_character_sheet import GAME_ID, sheet, temp_dir  # noqa: E402
from test_doing import Port  # noqa: E402

from kotor_player2 import heal  # noqa: E402
from kotor_player2.controller import Controller  # noqa: E402
from kotor_player2.engine import GameBridge  # noqa: E402
from kotor_player2.profile import ProfileStore, debt  # noqa: E402

MEDPAC = dict(tpl='g_i_medeqpmnt01', name='Medpac', description='', stack=2, slots=[], use='heal')
GRENADE = dict(tpl='g_w_fraggren01', name='Frag Grenade', description='', stack=1, slots=[], use='attack')
SHIELD = dict(tpl='g_i_frarmbnds01', name='Energy Shield', description='', stack=1, slots=[7, 8], use='guard')


def bodies(own=(9, 9), partner=(30, 30)):
    return dict(own=dict(id=340, name='Dessa', hp=own[0], maxhp=own[1]), leader=dict(id=2, name='Kaela', hp=partner[0], maxhp=partner[1]))


class WhoAndWithWhat(unittest.TestCase):
    def test_only_what_the_game_sorts_as_healing_is_used(self):
        self.assertEqual(heal.healing(dict(bag=[GRENADE, MEDPAC, SHIELD, dict(tpl='g_w_blstrpstl001', name='Blaster Pistol')])), [MEDPAC])
        self.assertEqual(heal.healing(None), [])

    def test_nobody_is_seen_to_who_is_not_badly_hurt(self):
        self.assertIsNone(heal.who(bodies(own=(4, 9), partner=(11, 30))))        # both above a third
        self.assertIsNone(heal.who({}))
        self.assertIsNone(heal.who(dict(own=dict(id=1, hp='?', maxhp=9))))

    def test_the_badly_hurt_one_is_seen_to(self):
        self.assertEqual(heal.who(bodies(partner=(8, 30))), dict(own=False, id=2, name='Kaela', hp=8, full=30))
        self.assertEqual(heal.who(bodies(own=(3, 9))), dict(own=True, id=340, name='Dessa', hp=3, full=9))

    def test_the_worse_off_comes_first_and_their_partner_when_it_is_even(self):
        self.assertTrue(heal.who(bodies(own=(1, 9), partner=(8, 30)))['own'])
        self.assertFalse(heal.who(bodies(own=(3, 9), partner=(10, 30)))['own'])

    def test_the_fallen_are_not_seen_to_with_a_medpac(self):
        self.assertIsNone(heal.who(bodies(partner=(0, 30))))

    def test_the_record_says_who_and_how_they_stood(self):
        self.assertEqual(heal.record('Dessa', 'Medpac', dict(own=False, name='Kaela', hp=8, full=30)), 'Dessa used Medpac on Kaela, who was at 8 of 30 health.')
        self.assertEqual(heal.record('Dessa', 'Medpac', dict(own=True, name='Dessa', hp=3, full=9)), 'Dessa used Medpac on themselves, at 3 of 9 health.')


class TheGamesAnswer(unittest.TestCase):
    def bridge(self, verdict, replies=None):
        bridge = object.__new__(GameBridge)
        bridge.guest = Port(dict(coopresult=verdict), replies=replies or dict(coopitem=['coop use_item seq=9 actor=340 target=2']))
        return bridge

    def test_the_item_is_used_on_the_one_named_and_the_hosts_word_is_returned(self):
        bridge = self.bridge(dict(seq=9, accepted=True, reason='none'))
        self.assertEqual(bridge.use_item('g_i_medeqpmnt01', 2), (True, 'none'))
        self.assertEqual(bridge.guest.commands, ['coopitem g_i_medeqpmnt01 2'])
        self.assertEqual(bridge.use_item('g_i_medeqpmnt01'), (True, 'none'))
        self.assertEqual(bridge.guest.commands[-1], 'coopitem g_i_medeqpmnt01')

    def test_a_refusal_comes_back_with_the_games_reason(self):
        self.assertEqual(self.bridge(dict(seq=9, accepted=False, reason='item_unavailable')).use_item('g_i_medeqpmnt01', 2), (False, 'item unavailable'))

    def test_nothing_that_is_not_an_item_is_sent(self):
        bridge = self.bridge(dict(pending=True))
        self.assertEqual(bridge.use_item('medpac; quit', 2)[0], False)
        self.assertEqual(bridge.guest.commands, [])


class Carrying(test_build.Bridge):
    """A connected companion who carries what the test gives them, beside a partner as hurt as the test says."""
    def __init__(self):
        super().__init__()
        self.waiting = []
        self.gear_now = test_build.gear(bag=[dict(GRENADE), dict(MEDPAC)])
        self.seen, self.used, self.verdict = bodies(), [], (True, 'none')

    def observe(self):
        return dict(connected=True, actions_allowed=True, module='end_m01aa', **self.seen)

    def use_item(self, tpl, target_id=None):
        self.used.append((tpl, target_id))
        return self.verdict


class InTheRunningCompanion(unittest.TestCase):
    def setUp(self):
        Mind.calls = []
        self.temp = temp_dir()
        self.profile = ProfileStore(Path(self.temp.name) / 'profile.json')
        self.profile.configure({'game_client_id': GAME_ID, 'equipment': 'player'})
        self.profile.set_sheet(sheet())
        self.profile.mark_introduced()
        self.bridge = Carrying()
        self.controller = Controller(self.temp.name, self.profile, bridge=self.bridge, client_factory=Mind)
        self.controller._set(mode='player2')

    tearDown = __import__('test_doing').WhatTheyAreToldHappened.tearDown
    run_for = test_build.TheirBuildInTheRunningCompanion.run_for
    remembered = __import__('test_doing').WhatTheyAreToldHappened.remembered

    def test_with_nobody_badly_hurt_nothing_is_used(self):
        self.run_for(2)
        self.assertEqual(self.bridge.used, [])

    def test_their_partner_badly_hurt_is_seen_to_and_it_is_in_their_record(self):
        self.bridge.seen = bodies(partner=(8, 30))
        self.run_for()
        self.assertEqual(self.bridge.used, [('g_i_medeqpmnt01', 2)])
        self.assertIn('Dessa used Medpac on Kaela, who was at 8 of 30 health.', self.remembered())
        self.assertEqual(debt(self.profile.snapshot()['bond'])['by_partner'][-1], 'You used Medpac on them when they were at 8 of 30 health.')
        self.assertEqual(Mind.calls, [])                    # a reflex: no model is asked

    def test_badly_hurt_themselves_they_use_it_on_themselves(self):
        self.bridge.seen = bodies(own=(2, 9))
        self.run_for()
        self.assertEqual(self.bridge.used, [('g_i_medeqpmnt01', None)])
        self.assertIn('Dessa used Medpac on themselves, at 2 of 9 health.', self.remembered())

    def test_they_are_not_seen_to_again_at_once(self):
        self.bridge.seen = bodies(partner=(8, 30))
        self.run_for(3)
        self.assertEqual(len(self.bridge.used), 1)
        self.controller.heal_after = 0                       # the round is over, and it helped but not enough
        self.bridge.seen = bodies(partner=(10, 30))
        self.run_for()
        self.assertEqual(len(self.bridge.used), 2)

    def test_a_thing_that_left_the_wound_as_it_was_is_not_used_again(self):
        self.bridge.seen = bodies(partner=(8, 30))
        self.run_for()
        self.controller.heal_after = 0
        self.run_for(2)                                      # still at 8: it did nothing for them
        self.assertEqual(len(self.bridge.used), 1)
        self.assertIn('g_i_medeqpmnt01', self.controller.heal_useless)

    def test_carrying_nothing_that_heals_they_do_nothing(self):
        self.bridge.gear_now = test_build.gear(bag=[dict(GRENADE)])
        self.bridge.seen = bodies(partner=(8, 30))
        self.run_for(2)
        self.assertEqual(self.bridge.used, [])

    def test_a_refusal_is_noted_and_nothing_is_claimed(self):
        self.bridge.verdict = (False, 'item unavailable')
        self.bridge.seen = bodies(partner=(8, 30))
        self.run_for()
        self.assertEqual(self.remembered(), [])
        self.assertIn('the game refused it: item unavailable', self.controller.snapshot()['last_action'])

    def test_not_while_a_scene_or_a_menu_holds_them(self):
        self.bridge.seen = bodies(partner=(8, 30))
        self.bridge.observe = lambda: dict(connected=True, actions_allowed=False, module='end_m01aa', **self.bridge.seen)
        self.run_for(2)
        self.assertEqual(self.bridge.used, [])

    def test_a_companion_switched_off_does_nothing(self):
        self.controller._set(mode='off')
        self.bridge.seen = bodies(partner=(8, 30))
        self.run_for(2)
        self.assertEqual(self.bridge.used, [])


if __name__ == '__main__':
    unittest.main()
