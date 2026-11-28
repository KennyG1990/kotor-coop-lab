"""Wave 15 slim flat hot-path schema, focus-trimmed decision schema, and async post-turn lifecycle tests."""
import copy
import json
from pathlib import Path
import sys
import time
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import journey  # noqa: E402
from test_any_model import GAME_ID, Line, reply  # noqa: E402
from test_character_sheet import Bridge, sheet, temp_dir  # noqa: E402
from test_reader import a_reading  # noqa: E402

from kotor_player2 import openrouter_catalog, promise as promises  # noqa: E402
from kotor_player2.budget import BACKGROUND, POST_TURN_READERS, OverBudget  # noqa: E402
from kotor_player2.controller import Controller  # noqa: E402
from kotor_player2.persona import INNER_RULE, LANDED_RULE  # noqa: E402
from kotor_player2.player2 import (  # noqa: E402
    DECISION_SCHEMA,
    Player2Client,
    decision_schema,
    hot_decision_schema,
    soften_decision,
    validate_decision,
)
from kotor_player2.profile import ProfileStore  # noqa: E402
from kotor_player2.reader import check_hot_reading, check_post_turn, check_reading  # noqa: E402


class SlimSchemasAndFocusTrim(unittest.TestCase):
    def test_hot_decision_schema_has_5_to_6_base_fields_and_omits_bloat(self):
        plain = hot_decision_schema()
        self.assertEqual(list(plain['properties']), ['needs_memory', 'claim', 'vague', 'reply', 'intent'])
        pinged = hot_decision_schema(ping=True)
        self.assertEqual(list(pinged['properties']), ['needs_memory', 'claim', 'vague', 'ping_id', 'reply', 'intent'])
        self.assertLess(list(pinged['required']).index('ping_id'), list(pinged['required']).index('reply'))
        omitted = {
            'thought', 'landed', 'depth', 'trust', 'believed', 'doubt', 'owns_up',
            'remember', 'build', 'then', 'task', 'promised', 'reading', 'wants',
            'search', 'people', 'places', 'happened', 'hours_ago',
        }
        self.assertFalse(omitted & set(pinged['properties']))

    def test_focus_trimmed_decision_schema_preserves_identity_and_drops_unused_fields(self):
        self.assertIs(decision_schema(True, True), DECISION_SCHEMA)
        p = dict(
            name='Dessa', personality='', sheet=sheet(), history=[], memories=[],
            actual_build=None, build=dict(class_name='scout', gender='female', skill_priority=[]),
            introduced=True, thoughts=False,
        )
        client = Player2Client(GAME_ID, opener=object())
        msgs_chat, _, schema_chat, *_ = client._decision_request(p, 'Hi.', dict(_focus=[]))
        sys_chat = msgs_chat[0]['content']
        self.assertFalse({'build', 'then', 'task', 'promised'} & set(schema_chat['properties']))
        self.assertNotIn('- "then": [].', sys_chat)
        self.assertNotIn('- "task": null.', sys_chat)
        self.assertNotIn('- build: null.', sys_chat)
        self.assertNotIn(promises.RULE, sys_chat)

        msgs_full, _, schema_full, *_ = client._decision_request(p, 'Hi.', dict())
        self.assertTrue({'build', 'then', 'task', 'promised'} <= set(schema_full['properties']))

        msgs_hot, _, schema_hot, *_ = client._decision_request(
            p, 'Hi.', dict(_focus=[]), _call='companion_read_and_answer',
            _extra_fields=('Upper City', 1.0, ['Taris']),
        )
        self.assertEqual(list(schema_hot['properties']), ['needs_memory', 'claim', 'vague', 'reply', 'intent'])
        self.assertNotIn(LANDED_RULE, msgs_hot[0]['content'])
        self.assertNotIn(INNER_RULE, msgs_hot[0]['content'])

    def test_soften_decision_defaults_omitted_build_and_remember_while_validate_stays_strict(self):
        slim_ok = soften_decision(dict(reply='On my way.', intent=dict(kind='follow', target_id=None, skill=None)))
        self.assertEqual(validate_decision(slim_ok)['remember'], [])
        self.assertIsNone(slim_ok['build'])
        with self.assertRaises(ValueError):
            validate_decision(dict(reply='On my way.', intent=dict(kind='follow', target_id=None, skill=None)))


class ControllerSlimAndPostTurnLifecycle(unittest.TestCase):
    def _setup(self, client_cls, *, thoughts=False):
        temp = temp_dir()
        store = ProfileStore(Path(temp.name) / 'profile.json')
        store.configure({'game_client_id': GAME_ID, 'long_memory': 'keyword', 'answers': 'together', 'thoughts': thoughts})
        store.set_sheet(sheet())
        store.mark_introduced()
        store.set_nature(dict(temperament='steady', why='calm under fire'))
        bridge = Bridge()
        bridge.last_place = dict(areaName='Ahto West', module='manm26aa')
        ctrl = Controller(temp.name, store, bridge=bridge, client_factory=client_cls)
        ctrl._set(mode='player2')
        ctrl._set(context=dict(connected=True, actions_allowed=True, module='manm26aa',
                               leader=dict(id=2, name='Kaela'), nearby=[]))
        journey.build(ctrl._memory())
        return temp, store, bridge, ctrl

    def _teardown(self, ctrl, temp):
        for pool in (ctrl.executor, ctrl.early_executor, ctrl.held_executor, ctrl.life_executor,
                     ctrl.health_executor, ctrl.memory_executor, ctrl.table_executor):
            pool.shutdown(wait=True, cancel_futures=True)
        ctrl.close_memory()
        temp.cleanup()

    def _run_chat(self, ctrl, line):
        ctrl._chat(line)
        deadline = time.monotonic() + 5
        while ctrl.pending and time.monotonic() < deadline:
            ctrl._finish()
            time.sleep(0.01)

    def _drain_post_turn(self, ctrl):
        deadline = time.monotonic() + 5
        while getattr(ctrl, 'post_turns', None) and time.monotonic() < deadline:
            ctrl._finish_post_turn()
            time.sleep(0.01)

    def test_slim_hit_executes_immediately_and_updates_bond_coercion_and_life_async(self):
        import threading
        release_post = threading.Event()

        class SlimMind:
            calls = []
            post_error = None
            post_reply = dict(attempt='pressure', threat=True, in_play=False, ask='effort',
                              landed='stung', depth=2, trust='less')

            def __init__(self, _gid):
                pass

            def embed(self, texts):
                return journey.fake_embed(texts)

            def read_and_answer(self, profile, message, context, memory=None, talk=False, *, place='', hours=0, places=()):
                SlimMind.calls.append(('read_and_answer', message))
                reading = check_hot_reading(dict(needs_memory=False, claim=False, vague=False), message)
                answer = dict(reply='Fine, moving.', intent=dict(kind='follow', target_id=None, skill=None),
                              build=None, remember=[], _slim=True)
                return reading, answer

            def post_turn(self, profile, message, reply_text, *, recent=()):
                release_post.wait(timeout=2)
                SlimMind.calls.append(('post_turn', message, reply_text))
                if SlimMind.post_error:
                    raise SlimMind.post_error
                return check_post_turn(copy.deepcopy(SlimMind.post_reply))

            def weigh_line(self, line, before=()):
                SlimMind.calls.append(('weigh_line', line))
                return 'nothing'

        SlimMind.calls = []
        SlimMind.post_error = None
        temp, store, bridge, ctrl = self._setup(SlimMind)
        try:
            ctrl.bridge.count_deed = lambda script: False
            ctrl.plan = [dict(kind='wait', target_id=None, skill=None)]
            ctrl.task = dict(goal='old job', module='manm26aa', started=0, count=0)
            before_trust = store.snapshot()['bond']['trust']
            before_regard = store.snapshot()['bond']['regard']

            self._run_chat(ctrl, 'Follow me now or else.')
            # Reply and intent completed immediately while post_turn is still blocked asynchronously.
            self.assertEqual([c[0] for c in SlimMind.calls], ['read_and_answer'])
            self.assertEqual(len(ctrl.post_turns), 1)
            self.assertEqual(ctrl.intent['kind'], 'follow')
            self.assertEqual(store.snapshot()['history'][-1]['content'], 'Fine, moving.')
            self.assertEqual(store.snapshot()['inner'], [])

            release_post.set()
            self._drain_post_turn(ctrl)
            snap = store.snapshot()
            self.assertEqual(len(snap['history']), 2)
            self.assertEqual(len(snap['inner']), 1)
            self.assertEqual(snap['inner'][0]['landed'], 'stung')
            self.assertLess(snap['bond']['trust'], before_trust)
            self.assertLess(snap['bond']['regard'], before_regard)
            self.assertTrue(snap['bond']['scores'])
            self.assertEqual(ctrl.plan, [])
            self.assertIsNone(ctrl.task)
            self.assertIn(('post_turn', 'Follow me now or else.', 'Fine, moving.'), SlimMind.calls)
            self.assertTrue(any(c[0] == 'weigh_line' for c in SlimMind.calls))

            # Stale post_turn result after epoch change is ignored safely.
            ctrl.plan = [dict(kind='wait', target_id=None, skill=None)]
            prev_scores = len(store.snapshot()['bond']['scores'])
            ctrl._chat('Do it now or else.')
            deadline = time.monotonic() + 5
            while ctrl.pending and time.monotonic() < deadline:
                ctrl._finish()
                time.sleep(0.01)
            ctrl.epoch += 1
            self._drain_post_turn(ctrl)
            self.assertEqual(len(store.snapshot()['bond']['scores']), prev_scores)

            # Negative check: OverBudget / error in post_turn never breaks already-spoken reply.
            SlimMind.calls = []
            SlimMind.post_error = OverBudget('minute full', minute=True)
            before_hist = len(store.snapshot()['history'])
            self._run_chat(ctrl, 'Keep moving.')
            self._drain_post_turn(ctrl)
            self.assertEqual(len(store.snapshot()['history']), before_hist + 2)
            self.assertEqual(store.snapshot()['history'][-1]['content'], 'Fine, moving.')
        finally:
            self._teardown(ctrl, temp)

    def test_slim_escalation_claim_skips_read_line_while_memory_and_vague_escalate(self):
        class EscalateMind:
            calls = []
            gate = dict(needs_memory=False, claim=False, vague=False)
            full_reading = a_reading(reading='Reads past line.', attempt='ask', needs_memory=True,
                                     places=[], people=['Mission Vao'], search=['Mission Vao'])

            def __init__(self, _gid):
                pass

            def embed(self, texts):
                return journey.fake_embed(texts)

            def read_and_answer(self, profile, message, context, memory=None, talk=False, *, place='', hours=0, places=()):
                EscalateMind.calls.append(('read_and_answer', message))
                return check_hot_reading(dict(EscalateMind.gate), message), None

            def read_line(self, name, line, *, recent=(), place='', hours=0, places=()):
                EscalateMind.calls.append(('read', line))
                return check_reading(copy.deepcopy(EscalateMind.full_reading))

            def decide(self, profile, message, context, memory=None, talk=False):
                EscalateMind.calls.append(('decide', message, copy.deepcopy(memory)))
                return dict(reply='Answered carefully.', intent=dict(kind='keep', target_id=None, skill=None),
                            build=None, remember=[])

        temp, store, bridge, ctrl = self._setup(EscalateMind)
        try:
            # 1. Claim escalation skips read_line() and searches via plan_from_words + decide().
            EscalateMind.calls = []
            EscalateMind.gate = dict(needs_memory=True, claim=True, vague=False)
            self._run_chat(ctrl, 'I gave you 500 credits back on Taris.')
            self.assertEqual([c[0] for c in EscalateMind.calls], ['read_and_answer', 'decide'])

            # 2. Memory/stranger escalation (not claim) runs full read_line() before decide().
            EscalateMind.calls = []
            EscalateMind.gate = dict(needs_memory=True, claim=False, vague=False)
            self._run_chat(ctrl, 'You and Mission Vao get along?')
            self.assertEqual([c[0] for c in EscalateMind.calls], ['read_and_answer', 'read', 'decide'])
            mem = EscalateMind.calls[-1][2]
            self.assertEqual(mem['strangers'], ['Mission Vao'])

            # 3. Vague escalation also runs full read_line() before decide().
            EscalateMind.calls = []
            EscalateMind.gate = dict(needs_memory=False, claim=False, vague=True)
            EscalateMind.full_reading = a_reading(reading='Ambiguous order.', attempt='direct', clear='vague',
                                                  needs_memory=False, places=[], people=[], search=[],
                                                  readings=['Open door.', 'Attack.'])
            self._run_chat(ctrl, 'Do the thing.')
            self.assertEqual([c[0] for c in EscalateMind.calls], ['read_and_answer', 'read', 'decide'])
            self.assertTrue(EscalateMind.calls[-1][2]['ask_first'])
        finally:
            self._teardown(ctrl, temp)

    def test_budget_and_openrouter_catalog_treat_post_turn_as_upkeep_background(self):
        self.assertIn('companion_post_turn', BACKGROUND)
        self.assertIn('companion_post_turn', POST_TURN_READERS)
        self.assertEqual(openrouter_catalog.CALL_TO_LAYER.get('companion_post_turn'), 'upkeep')

    def test_post_turn_budget_room_and_life_executor_parallelism(self):
        import threading
        from kotor_player2.budget import CallBudget

        now = [1000.0]
        b = CallBudget(6, clock=lambda: now[0], sleep=lambda s: now.__setitem__(0, now[0] + s),
                       daily=100, day_share=0.5, interactive_quiet=20.0)
        for _ in range(3):
            b.take('companion_post_turn', 'Dessa')
        # Ambient call is refused past BACKGROUND_SHARE (3/6)...
        with self.assertRaises(OverBudget) as amb:
            b.take('companion_life_chapter', 'Dessa')
        self.assertTrue(amb.exception.minute)
        # ...while post-turn readers can use up to 5/6 slots, keeping 1 reserved for interactive calls.
        b.take('companion_post_turn', 'Dessa')
        b.take('companion_post_turn', 'Dessa')
        with self.assertRaises(OverBudget) as cap:
            b.take('companion_post_turn', 'Dessa')
        self.assertTrue(cap.exception.minute)
        b.take('companion_read_and_answer', 'Dessa')  # reserved interactive slot succeeds

        # Day share and interactive waiter still stop post_turn immediately.
        b2 = CallBudget(6, clock=lambda: 2000.0, daily=10, day_share=0.5)
        b2.day = dict(date=b2.today().isoformat(), start=None, calls=10, by={})  # spent=5 >= 10*0.5
        with self.assertRaises(OverBudget) as day_err:
            b2.take('companion_post_turn', 'Dessa')
        self.assertFalse(day_err.exception.minute)
        b3 = CallBudget(6, clock=lambda: 3000.0)
        b3._interactive_waiting = 1
        with self.assertRaises(OverBudget) as wait_err:
            b3.take('companion_post_turn', 'Dessa')
        self.assertTrue(wait_err.exception.minute)

        # Controller.life_executor uses 2 workers so long life writes never stall post_turn.
        class SlowMind:
            def __init__(self, _gid):
                pass
        temp, store, bridge, ctrl = self._setup(SlowMind)
        try:
            self.assertEqual(ctrl.life_executor._max_workers, 2)
            started = threading.Event()
            release = threading.Event()
            def slow_life():
                started.set()
                release.wait(timeout=2)
                return 'bones'
            f1 = ctrl.life_executor.submit(slow_life)
            self.assertTrue(started.wait(timeout=2))
            f2 = ctrl.life_executor.submit(lambda: 'post_ok')
            self.assertEqual(f2.result(timeout=1.5), 'post_ok')
            release.set()
            self.assertEqual(f1.result(timeout=1.5), 'bones')
        finally:
            self._teardown(ctrl, temp)


if __name__ == '__main__':
    unittest.main()
