"""Gifts that land (idea 3 of the approved list, 2026-11-16)."""
import json
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_duel  # noqa: E402
from test_mood import Line, reply, said, who  # noqa: E402
from kotor_player2.engine import GameBridge  # noqa: E402
from kotor_player2.persona import briefing  # noqa: E402
from kotor_player2.player2 import GIFT_RULE, Player2Client, soften_decision, validate_decision  # noqa: E402

GAME_ID = '01234567-89ab-cdef-0123-456789abcdef'


class TheIntent(unittest.TestCase):
    def test_a_gift_needs_a_thing_and_someone(self):
        good = dict(reply='For you.', intent=dict(kind='gift', target_id=12, skill='g_i_medeqpmnt01'), build=None, remember=[])
        self.assertEqual(validate_decision(dict(good))['intent']['skill'], 'g_i_medeqpmnt01')
        for bad in (dict(kind='gift', target_id=None, skill='g_i_medeqpmnt01'), dict(kind='gift', target_id=12, skill=None)):
            with self.assertRaises(ValueError):
                validate_decision(dict(good, intent=bad))
            self.assertEqual(soften_decision(dict(good, intent=dict(bad)))['intent']['kind'], 'keep')

    def test_the_rule_says_where_their_id_is(self):
        self.assertIn('"travellers"', GIFT_RULE)
        self.assertIn('"leader"', GIFT_RULE)

    def test_what_they_carry_goes_with_every_reply_even_without_their_sheet(self):
        """Seen 2026-11-16: told a medpac was theirs to give, with no list of what they carried, they gave nothing."""
        wire = Line(reply(json.dumps(said())))
        gear = dict(bag=[dict(tpl='g_i_medeqpmnt01', name='Medpac', use='heal')])
        Player2Client(GAME_ID, opener=wire).decide(who(), 'You have a medpac now; give it if you like.',
                                                    dict(_focus=['party'], own_gear=gear))
        system = wire.sent[0]['payload']['messages'][0]['content']
        self.assertIn('WHAT YOU CARRY: Medpac (id g_i_medeqpmnt01', system)
        self.assertEqual(system.count('WHAT YOU CARRY:'), 1)

    def test_every_reply_knows_what_a_gift_is(self):
        wire = Line(reply(json.dumps(said())))
        Player2Client(GAME_ID, opener=wire).decide(who(), 'Which way?', {})
        self.assertIn(GIFT_RULE.strip(), wire.sent[0]['payload']['messages'][0]['content'])


class Host:
    def __init__(self):
        self.sent = []

    def state(self, command):
        return dict(partySeats=dict(present=[11, 12]), clients=[dict(name='Dessa', guest=dict(id=11)), dict(name='Veya', guest=dict(id=12))])

    def cmd(self, command):
        self.sent.append(command)
        return dict(output=[])


class TheBridge(unittest.TestCase):
    def bridge(self):
        class Profile:
            def snapshot(self):
                return dict(name='Dessa')
        bridge = GameBridge.__new__(GameBridge)
        bridge.host, bridge.profile = Host(), Profile()
        return bridge

    def test_to_their_partner_it_is_handed_over(self):
        bridge = self.bridge()
        self.assertTrue(bridge.gift('g_i_medeqpmnt01', 2, dict(leader=dict(id=2, name='Kaela'))).startswith('Given to Kaela'))
        self.assertEqual(bridge.host.sent, ['cooptakeback Dessa g_i_medeqpmnt01'])
        self.assertFalse(bridge.last_gift['peer'])

    def test_to_the_other_companion_it_goes_through_their_partners_pack(self):
        bridge = self.bridge()
        bridge.gift('g_i_medeqpmnt01', 12, dict(leader=dict(id=2)))
        self.assertEqual(bridge.host.sent, ['cooptakeback Dessa g_i_medeqpmnt01', 'coopgive Veya g_i_medeqpmnt01'])
        self.assertEqual((bridge.last_gift['to'], bridge.last_gift['peer']), ('Veya', True))

    def test_to_one_of_the_games_own_party_they_are_told_how_it_can_reach_them(self):
        bridge = self.bridge()
        bridge.last_host_state = dict(party=[dict(id=2, name='Kaela'), dict(id=7, name='Carth Onasi')])
        with self.assertRaises(ValueError) as told:
            bridge.gift('g_i_medeqpmnt01', 7, dict(leader=dict(id=2), travellers={'Carth Onasi': 7}))
        self.assertIn('give it to your partner', str(told.exception))
        self.assertEqual(bridge.host.sent, [])

    def test_a_thing_named_as_the_game_names_it_is_the_thing_they_carry(self):
        """Seen 2026-11-16: a gift of "medpac" for g_i_medeqpmnt01."""
        bridge = self.bridge()
        bridge.gear = lambda: dict(bag=[dict(tpl='g_i_medeqpmnt01', name='Medpac')])
        bridge.gift('medpac', 12, dict(leader=dict(id=2)))
        self.assertEqual(bridge.host.sent, ['cooptakeback Dessa g_i_medeqpmnt01', 'coopgive Veya g_i_medeqpmnt01'])
        # Named as it leaves: afterwards nothing of theirs says what it was (seen 2026-11-17: "Lokan gave Wrelo
        # g_i_medeqpmnt01." in the record).
        self.assertEqual(bridge.last_gift['name'], 'Medpac')
        with self.assertRaises(ValueError) as told:
            bridge.gift('stimulant', 12, dict(leader=dict(id=2)))
        self.assertIn('not carrying', str(told.exception))

    def test_seen_a_moment_ago_under_an_id_their_body_has_since_lost_it_still_reaches_them(self):
        """Seen 2026-11-16: the other's body was 343, then 351, then 396 within minutes; a gift refused."""
        bridge = self.bridge()
        bridge.gift('g_i_medeqpmnt01', 351, dict(leader=dict(id=2), travellers={'Veya': 351}))   # Veya is 12 now
        self.assertEqual(bridge.host.sent, ['cooptakeback Dessa g_i_medeqpmnt01', 'coopgive Veya g_i_medeqpmnt01'])
        with self.assertRaises(ValueError):
            bridge.gift('g_i_medeqpmnt01', 352, dict(leader=dict(id=2), travellers={'Veya': 351}))   # nobody they know

    def test_aimed_by_the_id_they_stood_near_with_it_still_reaches_them(self):
        """Seen 2026-11-17 on GPT-6 Luna: the other companion, badly hurt, was aimed at by the id they were near with
        (352, then 367), which the seat list no longer had; refused as "not someone travelling with you", twice."""
        bridge = self.bridge()
        near = [dict(id=352, name='Veya', type='creature'), dict(id=40, name='Sith Trooper', type='creature')]
        bridge.gift('g_i_medeqpmnt01', 352, dict(leader=dict(id=2), travellers={'Veya': 351}, nearby=near))   # Veya is 12 now
        self.assertEqual(bridge.host.sent, ['cooptakeback Dessa g_i_medeqpmnt01', 'coopgive Veya g_i_medeqpmnt01'])
        with self.assertRaises(ValueError):
            bridge.gift('g_i_medeqpmnt01', 40, dict(leader=dict(id=2), travellers={'Veya': 351}, nearby=near))   # not one of them

    def test_an_id_they_saw_the_other_by_lately_still_reaches_them(self):
        """Seen 2026-11-17 on gpt-oss-120b: the other's body went 340, 345, 355, 360 within a minute; a gift aimed at
        340, as seen when the choice was made, was refused by the time it was carried out."""
        from kotor_player2.engine import IDS_KEPT_SECONDS
        import time as clock
        bridge = self.bridge()
        bridge._seen_ids({'Veya': 340}, [dict(id=40, name='Sith Trooper', type='creature')])
        bridge.gift('g_i_medeqpmnt01', 340, dict(leader=dict(id=2), travellers={'Veya': 345}))   # Veya is 12 now
        self.assertEqual(bridge.host.sent, ['cooptakeback Dessa g_i_medeqpmnt01', 'coopgive Veya g_i_medeqpmnt01'])
        with self.assertRaises(ValueError) as told:
            bridge.gift('g_i_medeqpmnt01', 40, dict(leader=dict(id=2), travellers={'Veya': 345}))   # an enemy: nobody of theirs
        self.assertIn('not someone travelling with you', str(told.exception))
        bridge._seen_ids({}, [], now=clock.monotonic() + IDS_KEPT_SECONDS + 1)   # long ago: forgotten
        self.assertNotIn(340, bridge.ids_seen)

    def test_to_the_other_while_their_body_is_away_it_waits_for_them(self):
        """Seen 2026-11-16: the other's seat empty for a moment; a gift refused, the next handed to the player."""
        bridge = self.bridge()
        bridge.host.state = lambda command: dict(partySeats=dict(present=[11]), clients=[
            dict(name='Dessa', guest=dict(id=11)), dict(name='Veya', guest=dict(id=0))])
        with self.assertRaises(ValueError) as told:
            bridge.gift('g_i_medeqpmnt01', 351, dict(leader=dict(id=2), travellers={'Veya': 351}))
        self.assertTrue(str(told.exception).startswith("that player's character is not here"))
        self.assertEqual(bridge.host.sent, [])                      # nothing has left their hands

    def test_not_to_a_stranger_or_themselves(self):
        bridge = self.bridge()
        for target in (99, 11):
            with self.assertRaises(ValueError):
                bridge.gift('g_i_medeqpmnt01', target, dict(leader=dict(id=2)))
        self.assertEqual(bridge.host.sent, [])


class BetweenTwo(test_duel.TwoInADuel):
    """Two companions in one game, as the duel tests set them up; only the gift test runs here."""
    def test_the_one_given_to_is_told_keeps_it_and_counts_it(self):
        dessa, veya = self.controllers
        dessa.profile.record_turn('Anything for Veya?', 'Veya, take this medpac. You get hurt more than I do.', [])
        dessa.bridge.last_gift = dict(tpl='g_i_medeqpmnt01', to='Veya', to_id=12, peer=True)
        dessa._watch_gift(dessa.state['context'])
        self.assertTrue(any('gave g_i_medeqpmnt01 to Veya' in e['text'] or 'gave' in e['text'] for e in dessa._memory().select(kinds=('noted',))))
        self.assertTrue(veya.peer_waiting[0].startswith('[Dessa has just given you'))
        self.assertIn('You get hurt more than I do.', veya.peer_waiting[0])
        self.assertEqual(veya.profile.snapshot()['rivals']['Dessa']['gifts'], 1)
        self.assertIn('Dessa: no bouts yet; they have given you 1 thing.', briefing(veya.profile.snapshot()))
        bond_before = dessa.profile.snapshot()['bond']
        self.assertEqual(veya.profile.snapshot()['bond']['regard'], bond_before['regard'])   # not their regard for the player

    def test_a_gift_that_could_not_be_given_is_told_as_a_gift_to_them(self):
        """Seen 2026-11-16: refused, they were told "You went to use it", and could not say what had gone wrong."""
        dessa, _ = self.controllers
        context = dict(dessa.state['context'], nearby=[], travellers={'Veya': 12}, leader=dict(id=2, name='Kaela'))
        self.assertEqual(dessa._step_words(dict(kind='gift', target_id=12, skill='g_i_medeqpmnt01'), context),
                         'hand g_i_medeqpmnt01 to Veya')
        self.assertEqual(dessa._step_words(dict(kind='duel', target_id=2), context), 'square up to Kaela')
        self.assertEqual(dessa._step_words(dict(kind='gift', target_id=99, skill='x'), context), 'hand x to them')



class ARefusalIsTold(unittest.TestCase):
    """Seen in a hidden game, 2026-11-16: "Here's the medpac", refused, and they went on as if it had been given."""
    def test_a_gift_the_game_refuses_is_told_to_them(self):
        import time
        import test_build
        from test_character_sheet import sheet, temp_dir
        from kotor_player2.controller import Controller
        from kotor_player2.profile import ProfileStore
        temp = temp_dir()
        self.addCleanup(temp.cleanup)
        profile = ProfileStore(Path(temp.name) / 'profile.json')
        profile.configure({'game_client_id': GAME_ID})
        profile.set_sheet(sheet())
        profile.mark_introduced()
        answer = dict(reply="Here's the medpac.", intent=dict(kind='gift', target_id=12, skill='g_i_medeqpmnt01'), build=None, remember=[])

        class Giver(test_build.Mind):
            def decide(self, profile, message, context, memory=None, talk=False):
                return dict(answer)
        bridge = test_build.Bridge()
        bridge.waiting, bridge.gear_tick = [], None
        bridge.gear_now = test_build.gear(bag=[dict(tpl='g_i_medeqpmnt01', name='Medpac', description='')])

        def intent(i):
            raise ValueError('they are not someone travelling with you')
        bridge.intent = intent
        bridge.observe = lambda: dict(connected=True, actions_allowed=True, module='end_m01aa',
                                      travellers={'Veya': 12}, nearby=[])
        controller = Controller(temp.name, profile, bridge=bridge, client_factory=Giver)
        controller._set(mode='player2', gear=bridge.gear_now)
        try:
            controller._chat('Give Veya that medpac.')
            deadline = time.monotonic() + 5
            while controller.pending and time.monotonic() < deadline:
                controller._finish()
                time.sleep(0.01)
            self.assertIn('could not be done: they are not someone travelling with you', controller.attempt_line or '')
            self.assertIn('hand Medpac to', controller.attempt_line)
        finally:
            for pool in (controller.executor, controller.health_executor, controller.memory_executor):
                pool.shutdown(wait=True, cancel_futures=True)
            controller.close_memory()


for _name in [n for n in dir(test_duel.TwoInADuel) if n.startswith('test_')]:
    setattr(BetweenTwo, _name, None)   # the duel tests run in their own file


if __name__ == '__main__':
    unittest.main()
