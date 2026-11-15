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


class Fighter(Carrying):
    """Also takes the request to fight with all they have, or to hold back."""
    def __init__(self):
        super().__init__()
        self.asked, self.takes = [], True

    def auto_fight(self, on):
        self.asked.append(on)
        return self.takes


class HowTheyFight(InTheRunningCompanion):
    """Found in the gap audit of 2026-11-14: in a fight they only ever made plain attacks. The game's own companion
    brain chooses feats, powers and grenades for a character on auto-combat; theirs is put on it."""
    def setUp(self):
        super().setUp()
        self.bridge = self.controller.bridge = Fighter()

    test_badly_hurt_themselves_they_use_it_on_themselves = None    # here the game's brain is given a moment first (below)
    test_their_partner_badly_hurt_is_seen_to_and_it_is_in_their_record = None
    test_they_are_not_seen_to_again_at_once = None
    test_a_thing_that_left_the_wound_as_it_was_is_not_used_again = None
    test_a_refusal_is_noted_and_nothing_is_claimed = None

    def test_their_character_is_put_on_it_once(self):
        self.run_for(3)
        self.assertEqual(self.bridge.asked, [True])

    def test_a_new_body_is_asked_again(self):
        self.run_for()
        self.bridge.seen = dict(self.bridge.seen, own=dict(id=512, name='Dessa', hp=9, maxhp=9))    # another area, or back from a scene
        self.run_for(2)
        self.assertEqual(self.bridge.asked, [True, True])

    def test_the_players_say_is_passed_on_and_kept(self):
        self.run_for()
        self.profile.configure({'fights': False})
        self.run_for(2)
        self.assertEqual(self.bridge.asked, [True, False])
        self.profile.configure({'fights': True})
        self.run_for()
        self.assertEqual(self.bridge.asked, [True, False, True])

    def test_a_request_the_game_did_not_take_is_made_again(self):
        self.bridge.takes = False
        self.run_for(2)
        self.assertEqual(self.bridge.asked, [True, True])

    def test_switched_off_or_without_a_body_nothing_is_asked(self):
        self.controller._set(mode='off')
        self.run_for()
        self.controller._set(mode='player2')
        self.bridge.seen = dict(leader=self.bridge.seen['leader'])
        self.run_for()
        self.assertEqual(self.bridge.asked, [])

    def later(self):
        since = self.controller.heal_since
        self.controller.heal_since = (since[0], since[1] - heal.BRAIN_WAIT) + since[2:]

    def test_a_wound_is_left_to_the_games_brain_for_a_moment_first(self):
        self.run_for()                                        # their character is on auto-combat
        for hurt, on in ((bodies(own=(2, 9)), None), (bodies(partner=(8, 30)), 2)):
            self.bridge.used, self.controller.heal_after = [], 0
            self.bridge.seen = hurt
            self.run_for(2)
            self.assertEqual(self.bridge.used, [])            # the brain may be seeing to it: two medpacs are not spent on one wound
            self.later()
            self.run_for()
            self.assertEqual(self.bridge.used, [('g_i_medeqpmnt01', on)])   # still as it was: they see to it themselves

    def test_while_they_use_it_themselves_the_brain_is_off_duty_and_then_asked_back(self):
        self.run_for()
        self.bridge.seen = bodies(partner=(8, 30))
        self.run_for()
        self.later()
        self.run_for()
        self.assertEqual((self.bridge.asked, len(self.bridge.used)), ([True, False], 1))
        self.run_for(2)
        self.assertEqual(self.bridge.asked, [True, False])    # not yet
        self.controller.fight_pause = 0
        self.run_for()
        self.assertEqual(self.bridge.asked, [True, False, True])

    def test_a_wound_the_brain_saw_to_is_left(self):
        self.run_for()
        self.bridge.seen = bodies(own=(2, 9))
        self.run_for()
        self.bridge.seen = bodies(own=(9, 9))
        self.run_for(2)
        self.assertEqual(self.bridge.used, [])
        self.assertIsNone(self.controller.heal_since)

    def test_a_wound_the_brain_saw_to_with_something_of_theirs_is_theirs_to_know(self):
        self.run_for()
        self.bridge.seen = bodies(partner=(8, 30))
        self.run_for()
        self.bridge.gear_now = test_build.gear(bag=[dict(GRENADE), dict(MEDPAC, stack=1)])     # one medpac fewer: the brain used it
        self.bridge.gear_tick = (self.bridge.gear_tick[0] + 1, self.bridge.gear_tick[1])
        self.bridge.seen = bodies(partner=(23, 30))
        self.run_for()
        self.assertEqual(self.bridge.used, [])                # they did not use another
        self.assertIn('Dessa used Medpac on Kaela, who was at 8 of 30 health.', self.remembered())
        self.assertEqual(debt(self.profile.snapshot()['bond'])['by_partner'][-1], 'You used Medpac on them when they were at 8 of 30 health.')

    def test_a_wound_that_mended_with_nothing_of_theirs_gone_is_not_claimed(self):
        self.run_for()
        self.bridge.seen = bodies(partner=(8, 30))
        self.run_for()
        self.bridge.seen = bodies(partner=(23, 30))           # their partner saw to it themselves
        self.run_for()
        self.assertEqual(self.remembered(), [])

    def test_another_ones_wound_is_waited_on_afresh(self):
        self.run_for()
        self.bridge.seen = bodies(own=(2, 9))
        self.run_for()
        self.later()
        self.bridge.seen = bodies(partner=(8, 30))            # theirs was seen to; now their partner is hurt
        self.run_for()
        self.assertEqual(self.bridge.used, [])

    def test_told_to_leave_the_medpacs_be_they_do(self):
        self.profile.configure({'heals': False})
        self.bridge.seen = bodies(partner=(8, 30))
        self.run_for(2)
        self.assertEqual(self.bridge.used, [])

    def test_the_settings_are_yes_or_no(self):
        for key in ('fights', 'heals'):
            with self.assertRaises(ValueError):
                self.profile.configure({key: 'sometimes'})
        self.assertEqual((self.profile.snapshot()['fights'], self.profile.snapshot()['heals']), (True, True))


class TheHostIsStartedForIt(unittest.TestCase):
    def manifest(self, **more):
        import json
        temp = temp_dir()
        self.addCleanup(temp.cleanup)
        fork = Path(temp.name) / 'play/fork'
        fork.mkdir(parents=True)
        (fork / 'engine.json').write_text(json.dumps(dict(sha256='a' * 64, party_seats=1, **more)), encoding='utf-8')
        return temp.name

    def test_the_manifest_can_ask_for_the_guest_brain(self):
        from kotor_player2.engine import engine_set
        self.assertEqual(engine_set(self.manifest())['host_args'], ['--coop-party-seats', '1'])
        self.assertEqual(engine_set(self.manifest(guest_brain=True))['host_args'], ['--coop-party-seats', '1', '--coop-guest-brain'])
        with self.assertRaises(ValueError):
            engine_set(self.manifest(guest_brain='yes'))

    def test_auto_fight_is_the_games_own_auto_combat(self):
        bridge = object.__new__(GameBridge)
        bridge.guest = Port({})
        self.assertTrue(bridge.auto_fight(True))
        self.assertTrue(bridge.auto_fight(False))
        self.assertEqual(bridge.guest.commands, ['autocombat 1', 'autocombat 0'])
        bridge.guest = None
        self.assertFalse(bridge.auto_fight(True))


if __name__ == '__main__':
    unittest.main()
