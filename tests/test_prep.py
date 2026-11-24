"""Unit tests for pre-fight prep and between-fight Force recovery (prep.py, Wave 1 F1)."""
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_build  # noqa: E402
from test_build import Mind  # noqa: E402
from test_character_sheet import GAME_ID, sheet, temp_dir  # noqa: E402
from test_doing import Port  # noqa: E402
from test_self_knowledge import own as make_own  # noqa: E402

from kotor_player2 import focus, prep  # noqa: E402
from kotor_player2.controller import Controller  # noqa: E402
from kotor_player2.engine import GameBridge  # noqa: E402
from kotor_player2.player2 import Player2Client, decision_with_inner, take_then  # noqa: E402
from kotor_player2.profile import ProfileStore, debt  # noqa: E402

STIM = dict(tpl='g_i_adrnaline002', name='Adrenal Alacrity', description='Boosts Dexterity.', stack=2, slots=[], use='guard')
MEDPAC = dict(tpl='g_i_medeqpmnt01', name='Medpac', description='Heals wounds.', stack=2, slots=[], use='heal')
GRENADE = dict(tpl='g_w_fraggren01', name='Frag Grenade', description='Explodes.', stack=1, slots=[], use='attack')
PISTOL = dict(tpl='g_w_blstrpstl001', name='Blaster Pistol', description='Sidearm.', stack=1, slots=[4, 5])

CURE = dict(id=20, name='Cure', description='Heals party wounds.')
HEAL = dict(id=21, name='Heal', description='Strong healing.')
AURA = dict(id=14, name='Force Aura', description='Raises defense.')
SHOCK = dict(id=38, name='Shock', description='Strikes an enemy with lightning.')
FACTS = dict(powers=[
    dict(id=14, name='Force Aura', side='light', hostile=False),
    dict(id=20, name='Cure', side='light', hostile=False),
    dict(id=21, name='Heal', side='light', hostile=False),
    dict(id=38, name='Shock', side='dark', hostile=True),
])


class PurePrepValidation(unittest.TestCase):
    def test_only_guard_and_heal_items_are_usable_for_prep(self):
        gear = dict(bag=[STIM, MEDPAC, GRENADE, PISTOL])
        self.assertEqual(prep.prep_items(gear), [STIM, MEDPAC])
        self.assertEqual(prep.resolve_prep_item(gear, 'g_i_adrnaline002')['name'], 'Adrenal Alacrity')
        self.assertEqual(prep.resolve_prep_item(gear, 'Medpac')['tpl'], 'g_i_medeqpmnt01')
        with self.assertRaisesRegex(ValueError, 'thrown at an enemy'):
            prep.resolve_prep_item(gear, 'g_w_fraggren01')
        with self.assertRaisesRegex(ValueError, 'worn or held'):
            prep.resolve_prep_item(gear, 'g_w_blstrpstl001')
        with self.assertRaisesRegex(ValueError, 'not carrying'):
            prep.resolve_prep_item(gear, 'g_i_adrnaline003')

    def test_only_known_non_hostile_powers_with_force_points_are_usable(self):
        sheet_now = dict(make_own(powers=[CURE, AURA, SHOCK]), force=25, maxForce=40)
        self.assertEqual(prep.resolve_prep_power(sheet_now, 'Cure', FACTS), dict(id=20, name='Cure', healing=True))
        self.assertEqual(prep.resolve_prep_power(sheet_now, '14', FACTS), dict(id=14, name='Force Aura', healing=False))
        with self.assertRaisesRegex(ValueError, 'striking an enemy'):
            prep.resolve_prep_power(sheet_now, 'Shock', FACTS)
        with self.assertRaisesRegex(ValueError, 'do not have'):
            prep.resolve_prep_power(sheet_now, 'Master Valor', FACTS)
        drained = dict(sheet_now, force=0, maxForce=40)
        with self.assertRaisesRegex(ValueError, 'no strength in the Force'):
            prep.resolve_prep_power(drained, 'Cure', FACTS)

    def test_target_validation_allows_self_and_party_and_blocks_stim_on_others(self):
        ctx = dict(own=dict(id=340, name='Dessa', hp=20, maxhp=20),
                   leader=dict(id=2, name='Kaela', hp=18, maxhp=30),
                   party_with_you=['Carth'], travellers=dict(Carth=15),
                   nearby=[dict(id=99, name='Sith Trooper', hostile=True)])
        self.assertEqual(prep.allowed_prep_target(None, ctx, for_guard=True), (None, None))
        self.assertEqual(prep.allowed_prep_target(340, ctx, for_guard=True), (None, None))
        with self.assertRaisesRegex(ValueError, 'only works on yourself'):
            prep.allowed_prep_target(2, ctx, for_guard=True)
        self.assertEqual(prep.allowed_prep_target(2, ctx, for_guard=False), (2, 'Kaela'))
        self.assertEqual(prep.allowed_prep_target(15, ctx, for_guard=False), (15, 'Carth'))
        with self.assertRaisesRegex(ValueError, 'not someone travelling with you'):
            prep.allowed_prep_target(99, ctx, for_guard=False)

    def test_force_recovery_picks_heal_or_cure_at_three_quarters_health_out_of_combat(self):
        sheet_cure = dict(make_own(powers=[CURE]), force=20, maxForce=30)
        ctx = dict(connected=True, actions_allowed=True, fighting=False,
                   own=dict(id=340, name='Dessa', hp=20, maxhp=20),
                   leader=dict(id=2, name='Kaela', hp=21, maxhp=30))  # 70% <= 75%
        found = prep.force_recovery(ctx, sheet_cure, FACTS)
        self.assertIsNotNone(found)
        self.assertEqual((found[0]['name'], found[1]['name'], found[1]['own']), ('Cure', 'Kaela', False))
        # Above 75% is left alone; in combat is left alone.
        self.assertIsNone(prep.force_recovery(dict(ctx, leader=dict(id=2, name='Kaela', hp=24, maxhp=30)), sheet_cure, FACTS))
        self.assertIsNone(prep.force_recovery(dict(ctx, fighting=True), sheet_cure, FACTS))


class SchemaRoutingAndBridge(unittest.TestCase):
    def test_prep_chains_validate_and_unrelated_turns_add_zero_prep_tokens(self):
        steps = take_then(dict(then=[
            dict(kind='use_power', target_id=None, skill='Force Aura'),
            dict(kind='interact', target_id=42, skill=None),
        ]))
        self.assertEqual(steps, [
            dict(kind='use_power', target_id=None, skill='Force Aura'),
            dict(kind='interact', target_id=42, skill=None),
        ])
        checked = decision_with_inner(dict(
            thought='Steady first.', landed='unmoved', depth=0, trust='same', believed='unsure', doubt='', owns_up=False,
            reply='Popping a stim and taking the door.',
            intent=dict(kind='use_item', target_id=None, skill='g_i_adrnaline002'),
            then=steps, task=None, promised=None, build=None, remember=[]))
        self.assertEqual(checked['intent'], dict(kind='use_item', target_id=None, skill='g_i_adrnaline002'))
        self.assertEqual(len(checked['then']), 2)

        client = Player2Client(GAME_ID)
        prof = dict(name='Dessa', personality='', sheet=sheet(), history=[], memories=[],
                    build=dict(class_name='scout', gender='female', skill_priority=[]), actual_build=None)
        small_talk = client._decision_request(prof, 'Nice weather.', dict(nearby=[], _focus={'party'}))[0][0]['content']
        self.assertNotIn('use_power calls on a non-hostile Force power', small_talk)
        prep_turn = client._decision_request(prof, 'Get ready before we go in.', dict(nearby=[], _focus={'prep'}))[0][0]['content']
        self.assertIn('use_power calls on a non-hostile Force power', prep_turn)
        self.assertIn('prep', focus.CARRY)

    def test_bridge_executes_prep_out_of_combat_and_refuses_mid_fight(self):
        bridge = object.__new__(GameBridge)
        bridge.guest = Port(
            dict(coopresult=dict(seq=11, accepted=True, reason='none')),
            replies=dict(coopuseitem=['coop use_item host_item=77'], cooppower=['coop use_power seq=11 actor=340 target=2']))
        bridge.gear = lambda: dict(bag=[STIM, MEDPAC, GRENADE])
        bridge.own_sheet = dict(make_own(powers=[CURE, SHOCK]), force=20, maxForce=30)
        bridge.fight_facts = lambda: FACTS
        ctx = dict(connected=True, actions_allowed=True, fighting=False,
                   own=dict(id=340, name='Dessa', hp=20, maxhp=20),
                   leader=dict(id=2, name='Kaela', hp=18, maxhp=30), nearby=[])
        bridge.observe = lambda: ctx
        self.assertEqual(bridge.intent(dict(kind='use_item', target_id=None, skill='g_i_adrnaline002')), 'Used Adrenal Alacrity.')
        self.assertEqual(bridge.intent(dict(kind='use_power', target_id=2, skill='Cure')), 'Used Cure on Kaela.')
        self.assertEqual(bridge.guest.commands, ['coopuseitem g_i_adrnaline002', 'cooppower 20 2'])
        with self.assertRaisesRegex(ValueError, 'not in the middle of a fight'):
            bridge.prep_intent(dict(kind='use_item', target_id=None, skill='g_i_adrnaline002'), dict(ctx, fighting=True))


class PrepBridge(test_build.Bridge):
    def __init__(self):
        super().__init__()
        self.waiting = []
        self.gear_now = test_build.gear(bag=[dict(STIM), dict(MEDPAC)])
        self.own_sheet = dict(make_own(powers=[CURE, AURA]), force=25, maxForce=35)
        self.used_items, self.used_powers = [], []
        self.leader_hp = (20, 30)  # 66.7%: hurt (<= 75%), but NOT badly hurt (above 33.3%, where medpacs trigger!)

    def fight_facts(self):
        return FACTS

    def observe(self):
        return dict(connected=True, actions_allowed=True, fighting=False, module='end_m01aa',
                    own=dict(id=340, name='Dessa', hp=25, maxhp=25, pos=[0.0, 0.0, 0.0]),
                    leader=dict(id=2, name='Kaela', hp=self.leader_hp[0], maxhp=self.leader_hp[1], pos=[1.0, 0.0, 0.0]),
                    own_sheet=self.own_sheet, nearby=[])

    def use_item(self, tpl, target_id=None):
        self.used_items.append((tpl, target_id))
        return True, 'none'

    def use_power(self, spell_id, target_id=None):
        self.used_powers.append((spell_id, target_id))
        return True, 'none'


class ForceRecoveryBeforeMedpacs(unittest.TestCase):
    def test_between_fights_force_heal_mends_partner_before_spending_medpacs(self):
        Mind.calls = []
        temp = temp_dir()
        try:
            profile = ProfileStore(Path(temp.name) / 'profile.json')
            profile.configure({'game_client_id': GAME_ID, 'equipment': 'player', 'heals': True})
            profile.set_sheet(sheet())
            profile.mark_introduced()
            bridge = PrepBridge()
            bridge.leader_hp = (8, 30)  # badly hurt: would spend a medpac if Cure did not fire first!
            controller = Controller(temp.name, profile, bridge=bridge, client_factory=Mind)
            controller._set(mode='player2', gear=bridge.gear_now)
            controller.last_observe = -10
            controller.tick()
            self.assertEqual(bridge.used_powers, [(20, 2)])
            self.assertEqual(bridge.used_items, [])
            self.assertEqual(debt(profile.snapshot().get('bond'))['balance'], -1)
            entries = [e['text'] for e in controller._memory().select(kinds=('noted',), limit=5)]
            self.assertTrue(any('Dessa used Cure on Kaela' in t for t in entries))
        finally:
            controller.close_memory()
            temp.cleanup()


if __name__ == '__main__':
    unittest.main()
