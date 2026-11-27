"""Unit tests for visual world pings and hazard callouts (scout.py, Wave 1 F4)."""
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_build  # noqa: E402
from test_build import Mind  # noqa: E402
from test_character_sheet import GAME_ID, sheet, temp_dir  # noqa: E402
from test_doing import Port  # noqa: E402
from test_self_knowledge import own as make_own  # noqa: E402

from kotor_player2 import scout  # noqa: E402
from kotor_player2.controller import Controller  # noqa: E402
from kotor_player2.engine import GameBridge  # noqa: E402
from kotor_player2.persona import seen_health  # noqa: E402
from kotor_player2.player2 import DECISION_SCHEMA, Player2Client, decision_schema, decision_with_inner  # noqa: E402
from kotor_player2.profile import ProfileStore  # noqa: E402


class TriggerFilteringAndSeenHealth(unittest.TestCase):
    def test_only_selectable_detected_traps_appear_in_nearby_without_trigger_jargon(self):
        bridge = object.__new__(GameBridge)
        bridge.place_supported = False
        bridge.sheet_supported = False
        bridge.seats_at = float('inf')
        bridge.seats_seen, bridge.seats_ids = [], {}
        bridge.profile = type('P', (), {'snapshot': lambda self: {'name': 'Dessa', 'actual_build': None}})()
        host_dump = dict(
            screen='in_game', paused=False, conversation=None, movie=False, leader=2,
            party=[dict(id=2, name='Kaela', pos=[0.0, 0.0, 0.0], hp=20, maxhp=20)],
            nearby=[
                dict(id=101, name='', tag='room_trig', type='trigger', selectable=False, pos=[2.0, 0.0, 0.0]),
                dict(id=102, name='Minor Frag Mine', tag='frag_mine', type='trigger', selectable=True, pos=[4.0, 1.0, 0.0]),
                dict(id=103, name='Footlocker', tag='locker', type='placeable', selectable=True, hasInventory=True, pos=[3.0, 0.0, 0.0]),
            ],
        )
        guest_dump = dict(controlled=340, objects=[dict(id=340, name='Dessa', pos=[0.0, 0.0, 0.0], hp=20, maxhp=20)])
        bridge.host = Port(dict(dumpstate=host_dump))
        bridge.guest = Port(dict(netstatus=dict(module='tar_m10aa', slot=dict(inCombat=False)), coopdump=guest_dump))
        ctx = bridge.observe()
        ids = [x['id'] for x in ctx['nearby']]
        self.assertEqual(ids, [103, 102])
        mine = next(x for x in ctx['nearby'] if x['id'] == 102)
        self.assertTrue(mine.get('trap'))
        shown = seen_health(ctx)['nearby']
        shown_mine = next(x for x in shown if x['id'] == 102)
        self.assertEqual(shown_mine, dict(id=102, name='Minor Frag Mine'))


class HazardSpottingRules(unittest.TestCase):
    def test_awareness_or_demolitions_spots_once_per_mine_with_cooldown_and_module_reset(self):
        state = scout.new_state()
        skilled = make_own(ranks={3: 4})  # awareness 4
        untrained = make_own(ranks={0: 4})  # computeruse only
        mine1 = dict(id=102, name='Minor Frag Mine', trap=True, dist=6.0, pos=[4.0, 1.5, 0.0])
        mine2 = dict(id=105, name='Plasma Mine', trap=True, dist=8.0, pos=[6.0, 2.0, 0.0])
        base = dict(connected=True, actions_allowed=True, fighting=False, module='tar_m10aa', nearby=[mine1, mine2])

        # Untrained companion does not auto-ping mines.
        self.assertIsNone(scout.spot_hazard(state, dict(base, own_sheet=untrained), 100.0))
        # In combat or paused does not auto-ping.
        self.assertIsNone(scout.spot_hazard(state, dict(base, own_sheet=skilled, fighting=True), 100.0))

        # First mine spotted immediately; second mine waits for PING_COOLDOWN.
        first = scout.spot_hazard(state, dict(base, own_sheet=skilled), 100.0)
        self.assertEqual((first['id'], first['name'], first['pos']), (102, 'Minor Frag Mine', [4.0, 1.5, 0.0]))
        self.assertIsNone(scout.spot_hazard(state, dict(base, own_sheet=skilled), 110.0))  # cooldown active
        second = scout.spot_hazard(state, dict(base, own_sheet=skilled), 150.0)
        self.assertEqual(second['id'], 105)
        # Neither mine pings a second time in the same module.
        self.assertIsNone(scout.spot_hazard(state, dict(base, own_sheet=skilled), 250.0))
        # Changing module clears seen IDs.
        reset = scout.spot_hazard(state, dict(base, module='tar_m10ab', own_sheet=skilled), 300.0)
        self.assertEqual(reset['id'], 102)


class ConversationalPingAndController(unittest.TestCase):
    def test_ping_id_softens_cleanly_and_executes_cooppingat_without_costing_reply(self):
        self.assertNotIn('ping_id', DECISION_SCHEMA['required'])
        self.assertIn('ping_id', decision_schema(True, True, ping=True)['required'])
        good = decision_with_inner(dict(
            thought='', landed='unmoved', depth=0, trust='same', believed='unsure', doubt='', owns_up=False,
            reply='Right over by the wall.', intent=dict(kind='keep', target_id=None, skill=None),
            then=[], task=None, promised=None, build=None, remember=[], ping_id=85))
        self.assertEqual(good['ping_id'], 85)
        bad = decision_with_inner(dict(
            thought='', landed='unmoved', depth=0, trust='same', believed='unsure', doubt='', owns_up=False,
            reply='Still answers.', intent=dict(kind='keep', target_id=None, skill=None),
            then=[], task=None, promised=None, build=None, remember=[], ping_id=-3))
        self.assertNotIn('ping_id', bad)

        client = Player2Client(GAME_ID)
        prof = dict(name='Dessa', personality='', sheet=sheet(), history=[], memories=[],
                    build=dict(class_name='scout', gender='female', skill_priority=[]), actual_build=None)
        small = client._decision_request(prof, 'Hello there.', dict(nearby=[], _focus={'party'}))[0][0]['content']
        self.assertNotIn('mark where it stands', small)
        near = client._decision_request(prof, 'Where is that locker?', dict(nearby=[dict(id=85, name='Footlocker')], _focus={'nearby'}))[0][0]['content']
        self.assertIn('point to it', near)

    def test_controller_pings_spotted_mine_and_conversational_ping_id(self):
        Mind.calls = []
        temp = temp_dir()
        try:
            profile = ProfileStore(Path(temp.name) / 'profile.json')
            profile.configure({'game_client_id': GAME_ID, 'equipment': 'player', 'reads_you': 'words', 'long_memory': 'keyword'})
            profile.set_sheet(sheet())
            profile.mark_introduced()

            class ScoutBridge(test_build.Bridge):
                def __init__(self):
                    super().__init__()
                    self.waiting = []
                    self.pings = []
                    self.own_sheet = make_own(ranks={1: 3, 3: 4})  # demolitions + awareness

                def ping_at(self, pos):
                    self.pings.append(tuple(pos))
                    return True

                def ping_object(self, target_id, context=None):
                    obj = next((x for x in (context or {}).get('nearby') or () if x.get('id') == target_id), None)
                    if obj and self.ping_at(obj['pos']):
                        return obj['name']
                    return None

                def observe(self):
                    return dict(
                        connected=True, actions_allowed=True, fighting=False, module='tar_m10aa',
                        own=dict(id=340, name='Dessa', hp=25, maxhp=25, pos=[0.0, 0.0, 0.0]),
                        leader=dict(id=2, name='Kaela', hp=25, maxhp=25, pos=[1.0, 0.0, 0.0]),
                        own_sheet=self.own_sheet,
                        nearby=[
                            dict(id=102, name='Minor Frag Mine', trap=True, dist=5.0, pos=[4.0, 1.0, 0.0]),
                            dict(id=85, name='Footlocker', container=True, dist=3.0, pos=[2.0, 2.0, 0.0]),
                        ])

            class PingMind(Mind):
                def decide(self, profile, message, context, memory=None, talk=False):
                    return dict(reply='The footlocker is right by the bulkhead.',
                                intent=dict(kind='keep', target_id=None, skill=None),
                                then=[], task=None, ping_id=85, build=None, remember=[])

            bridge = ScoutBridge()
            controller = Controller(temp.name, profile, bridge=bridge, client_factory=PingMind)
            controller._set(mode='player2')
            controller.last_observe = -10
            controller.tick()
            # 1. Zero-call hazard spotter pinged the mine automatically!
            self.assertEqual(bridge.pings, [(4.0, 1.0, 0.0)])
            entries = [e['text'] for e in controller._memory().select(kinds=('noted',), limit=5)]
            self.assertTrue(any('Dessa spotted and marked Minor Frag Mine.' in t for t in entries))

            # 2. Conversational ping_id marks the Footlocker!
            import time
            controller._handle('chat', 'Where is the footlocker?')
            for _ in range(30):
                controller.tick()
                if len(bridge.pings) >= 2:
                    break
                time.sleep(0.02)
            self.assertIn((2.0, 2.0, 0.0), bridge.pings)
            self.assertEqual(controller.snapshot()['last_action'], 'Marked Footlocker for you.')
        finally:
            controller.close_memory()
            temp.cleanup()

    def test_wave12_ping_id_precedes_reply_and_guards_observed_id_leaks(self):
        import io
        import json

        # Schema placement: ping_id strictly before reply when ping=True; exact DECISION_SCHEMA intact when ping=False
        pinged_schema = decision_schema(True, True, ping=True)
        req_keys = list(pinged_schema['properties'])
        self.assertLess(req_keys.index('ping_id'), req_keys.index('reply'))
        self.assertLess(pinged_schema['required'].index('ping_id'), pinged_schema['required'].index('reply'))
        self.assertIs(decision_schema(True, True), DECISION_SCHEMA)
        self.assertEqual(list(decision_schema(False)['properties'])[:4], ['landed', 'depth', 'trust', 'reply'])

        ctx = dict(
            nearby=[
                dict(id=71, name='Security Terminal', dist=6.5),
                dict(id=102, name='Minor Frag Mine', trap=True, dist=4.2),
            ]
        )
        self.assertEqual(scout.leaked_observed_id('The Security Terminal (id 71) is over there.', ctx), 71)
        self.assertEqual(scout.leaked_observed_id('Watch the Minor Frag Mine (102) ahead.', ctx), 102)
        self.assertEqual(scout.leaked_observed_id('Terminal 71 sits by the door.', ctx), 71)
        self.assertIsNone(scout.leaked_observed_id('We pulled 71 credits from that crate.', ctx))
        self.assertIsNone(scout.leaked_observed_id('There is a security terminal ahead and a frag mine on your left.', ctx))

        cleaned = scout.strip_leaked_ids('Check the Security Terminal (id 71) and hold your 71 credits.', ctx)
        self.assertNotIn('(id 71)', cleaned)
        self.assertIn('71 credits', cleaned)

        # Player2Client.decide retries once cleanly when a model leaks an observed ID in speech
        seen_prompts = []
        answers = [
            dict(thought='Pointing it out.', landed='unmoved', depth=0, trust='same', believed='unsure', doubt='',
                 owns_up=False, ping_id=71, reply='The Security Terminal (id 71) is right beside you.',
                 intent=dict(kind='keep', target_id=None, skill=None), then=[], task=None, promised=None,
                 build=None, remember=[]),
            dict(thought='Pointing cleanly without digits.', landed='unmoved', depth=0, trust='same', believed='unsure',
                 doubt='', owns_up=False, ping_id=71, reply='The security terminal is just to your left by the bulkhead.',
                 intent=dict(kind='keep', target_id=None, skill=None), then=[], task=None, promised=None,
                 build=None, remember=[]),
        ]

        class LeakRetryOpener:
            def open(self, request, timeout):
                payload = json.loads(request.data)
                seen_prompts.append(payload['messages'][-1]['content'])
                ans = answers[min(len(seen_prompts) - 1, len(answers) - 1)]
                return io.BytesIO(json.dumps(dict(choices=[dict(message=dict(content=json.dumps(ans)))])).encode('utf-8'))

        client = Player2Client(GAME_ID, opener=LeakRetryOpener())
        prof = dict(name='Dessa', personality='', sheet=sheet(), history=[], memories=[],
                    build=dict(class_name='scout', gender='female', skill_priority=[]), actual_build=None)
        got = client.decide(prof, 'Where is the terminal?', ctx)
        self.assertEqual(len(seen_prompts), 2)
        self.assertIn('leaked a raw engine ID number (71)', seen_prompts[1])
        self.assertEqual(got['ping_id'], 71)
        self.assertNotIn('71', got['reply'])


if __name__ == '__main__':
    unittest.main()
