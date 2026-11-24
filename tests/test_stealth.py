"""Unit tests for F6 stealth infiltration & multi-step stealth chains (kotor_player2/stealth.py)."""
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_character_sheet import GAME_ID, sheet, temp_dir  # noqa: E402
from test_life import who  # noqa: E402

from kotor_player2 import focus, stealth  # noqa: E402
from kotor_player2.build import can_do  # noqa: E402
from kotor_player2.controller import Controller  # noqa: E402
from kotor_player2.player2 import Player2Client, decision_with_inner, take_then  # noqa: E402
from kotor_player2.profile import ProfileStore  # noqa: E402


class FakeStealthBridge:
    def __init__(self, *, belt=True, rank=4, fighting=False, accept=True, reason=''):
        self.belt = belt
        self.rank = rank
        self.fighting = fighting
        self.accept = accept
        self.reason = reason
        self.cmds = []
        self.stealthed = False
        self.host = True
        self.guest = self
        self.own_sheet = dict(
            level=4,
            stealthed=False,
            classes=[dict(id=2, name='Scoundrel', level=4)],
            abilities=[dict(name='dexterity', score=16, modifier=3)],
            skills=[dict(id=2, name='stealth', rank=rank, value=rank + 3, untrained=False)],
            feats=[], powers=[],
        )

    def cmd(self, command):
        self.cmds.append(command)
        if command.startswith('coopstealth ') and self.accept:
            self.stealthed = command.endswith('1')
            self.own_sheet['stealthed'] = self.stealthed
        return dict(ok=True, output=['coop stealth seq=1'])

    def _verdict(self, reply):
        return self.accept, self.reason

    def observe(self):
        return dict(
            connected=True, actions_allowed=True, fighting=self.fighting, module='end_m01aa',
            own=dict(id=340, name='Dessa', pos=[0.0, 0.0, 0.0], hp=20, maxhp=20),
            leader=dict(id=2, name='Kaela', pos=[1.0, 0.0, 0.0], hp=24, maxhp=24),
            own_sheet=self.own_sheet,
            nearby=[dict(id=74, name='Security Terminal', type='placeable', pos=[2.0, 0.0, 0.0], dist=2.0, locked=False)],
        )

    def gear(self):
        belt_item = dict(tpl='g_i_belt010', name='Stealth Field Generator', description='Cloaking belt.') if self.belt else None
        return dict(slots=[dict(slot=10, name='belt', item=belt_item)], bag=[])

    def sheet(self):
        return self.own_sheet

    def intent(self, intent):
        kind = intent['kind']
        if kind == 'stealth':
            return stealth.execute(self, intent.get('skill'), self.observe(), self.gear())
        if kind == 'use_skill':
            self.cmds.append(f"coopskill {intent['skill']} {intent['target_id']}")
            return 'The game accepted the use skill; what comes of it is still to be seen.'
        if kind == 'follow':
            self.cmds.append('follow')
            return 'Following.'
        return 'ok'

    def follow(self):
        return 'Following.'

    def ready(self):
        return False


class StealthTests(unittest.TestCase):
    def test_mode_normalization_and_decision_validation(self):
        self.assertEqual(stealth.normalize_mode(None), 'on')
        self.assertEqual(stealth.normalize_mode('on'), 'on')
        self.assertEqual(stealth.normalize_mode('cloak'), 'on')
        self.assertEqual(stealth.normalize_mode('0'), 'off')
        self.assertEqual(stealth.normalize_mode('uncloak'), 'off')
        self.assertIsNone(stealth.normalize_mode('sideways'))

        dec = decision_with_inner(dict(
            reply='Cloaking up and slicing that terminal.',
            intent=dict(kind='stealth', target_id=99, skill='cloak'),
            then=[
                dict(kind='use_skill', target_id=74, skill='computeruse'),
                dict(kind='stealth', target_id=None, skill='off'),
            ],
            build=None, remember=[],
        ))
        self.assertEqual(dec['intent'], dict(kind='stealth', target_id=None, skill='on'))
        self.assertEqual(dec['then'], [
            dict(kind='use_skill', target_id=74, skill='computeruse'),
            dict(kind='stealth', target_id=None, skill='off'),
        ])
        self.assertEqual(take_then(dict(then=[dict(kind='stealth', target_id=None, skill='nonsense')])), [])

    def test_refuses_in_combat_or_without_belt_or_skill(self):
        in_fight = FakeStealthBridge(fighting=True)
        with self.assertRaisesRegex(ValueError, 'middle of a fight'):
            stealth.execute(in_fight, 'on', in_fight.observe(), in_fight.gear())

        no_belt = FakeStealthBridge(belt=False, accept=False, reason='stealth unavailable')
        with self.assertRaisesRegex(ValueError, 'no stealth field generator on your belt'):
            stealth.execute(no_belt, 'on', no_belt.observe(), no_belt.gear())

        no_skill = FakeStealthBridge(belt=True, rank=0, accept=False, reason='stealth unavailable')
        with self.assertRaisesRegex(ValueError, 'no training in Stealth'):
            stealth.execute(no_skill, 'on', no_skill.observe(), no_skill.gear())

    def test_zero_prompt_bloat_on_unrelated_turn_and_sheet_line_when_cloaked(self):
        client = Player2Client(GAME_ID)
        ctx = dict(nearby=[], _focus={'party'}, own_sheet=dict(
            level=4, stealthed=False, classes=[dict(id=2, name='Scoundrel', level=4)],
            abilities=[], skills=[dict(id=2, name='stealth', rank=4, value=4)], feats=[], powers=[]))
        # Unrelated small talk ('party' focus only): stealth.RULE stays out
        msgs = client._decision_request(who(), 'How are you holding up?', ctx)[0]
        self.assertNotIn('- stealth: cloak or uncloak', msgs[0]['content'])
        self.assertNotIn('STEALTH: you are currently cloaked', can_do(ctx['own_sheet']))

        # While cloaked, focus.by_facts includes 'stealth' even on 'party' focus, and can_do reports it
        ctx_cloaked = dict(ctx, own_sheet=dict(ctx['own_sheet'], stealthed=True))
        self.assertIn('stealth', focus.by_facts(ctx_cloaked, {}, False))
        msgs_cloaked = client._decision_request(who(), 'How are you holding up?', ctx_cloaked)[0]
        self.assertIn('- stealth: cloak or uncloak', msgs_cloaked[0]['content'])
        self.assertIn('STEALTH: you are currently cloaked in stealth mode.', msgs_cloaked[0]['content'])

    def test_stealth_chain_advances_and_records_cloak_event(self):
        temp = temp_dir()
        self.addCleanup(temp.cleanup)
        profile = ProfileStore(Path(temp.name) / 'profile.json')
        profile.configure({'game_client_id': GAME_ID, 'reads_you': 'words', 'long_memory': 'keyword'})
        profile.set_sheet(sheet('Dessa'))
        bridge = FakeStealthBridge(belt=True, rank=4, accept=True)

        class ChainClient:
            def __init__(self, gid):
                pass

            def decide(self, prof, msg, ctx, memory=None, talk=False):
                return dict(
                    reply='Slipping under cloak now.',
                    intent=dict(kind='stealth', target_id=None, skill='on'),
                    then=[dict(kind='follow', target_id=None, skill=None)],
                    task=None, build=None, remember=[],
                )

        ctrl = Controller(Path(temp.name), profile, bridge=bridge, client_factory=ChainClient)
        self.addCleanup(ctrl.close_memory)
        ctrl.state['mode'] = 'player2'
        ctrl.state['context'] = bridge.observe()
        ctrl._handle('chat', 'Cloak up and stay with me.')
        deadline = __import__('time').monotonic() + 3.0
        while __import__('time').monotonic() < deadline and 'coopstealth 1' not in bridge.cmds:
            ctrl.tick()
            __import__('time').sleep(0.02)
        self.assertIn('coopstealth 1', bridge.cmds)
        self.assertTrue(bridge.stealthed)
        notes = [e['text'] for e in ctrl._memory().select(kinds=('noted',))]
        self.assertTrue(any('Dessa slipped into stealth.' in n for n in notes), notes)
        # Advance step clock past STEP_SECONDS so 'then' step ('follow') runs and then finishes
        ctrl.step['since'] -= 1.0
        ctrl._plan_tick(bridge.observe(), ctrl.step['since'] + 1.1)
        self.assertIn('follow', bridge.cmds)
        ctrl._plan_tick(bridge.observe(), ctrl.step['since'] + 0.2)
        self.assertIsNone(ctrl.step)


if __name__ == '__main__':
    unittest.main()
