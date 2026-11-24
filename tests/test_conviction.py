from pathlib import Path
import shutil
import unittest
import uuid

from test_character_sheet import sheet
from kotor_player2 import compiler, conviction
from kotor_player2.controller import Controller
from kotor_player2.profile import ProfileStore, validate_sheet

ROOT = Path(__file__).resolve().parents[1]


class FakeConsole:
    def cmd(self, line):
        return dict(output=[])

    def state(self, line='netstatus'):
        return dict(clients=[])


class FakeBridge:
    def __init__(self):
        self.host = FakeConsole()
        self.guest = FakeConsole()


class FakeConvictionClient:
    calls = []
    next_result = dict(challenged=0, conceded='Not every Republic officer wastes the lives under them.')

    def __init__(self, game_id):
        pass

    def weigh_conviction_persuade(self, profile, player_line, partner=''):
        FakeConvictionClient.calls.append((profile['name'], player_line, partner))
        return dict(FakeConvictionClient.next_result)


class ConvictionTests(unittest.TestCase):
    def setUp(self):
        self.scratch = ROOT / '.scratch' / f'test-conviction-{uuid.uuid4().hex[:8]}'
        self.scratch.mkdir(parents=True, exist_ok=True)
        FakeConvictionClient.calls = []
        FakeConvictionClient.next_result = dict(
            challenged=0,
            conceded='Not every Republic officer wastes the lives under them.',
        )

    def tearDown(self):
        shutil.rmtree(self.scratch, ignore_errors=True)

    def test_move_conviction_drops_strength_one_step_and_enforces_cooldown_and_floor(self):
        store = ProfileStore(self.scratch / 'profile.json')
        s = sheet('Dessa')
        s['convictions'][0] = dict(belief='Republic brass always spend enlisted blood first.', strength=2)
        store.set_sheet(s)

        m1 = store.move_conviction(0, softened='Some officers stand with their troops.', cause='Kaela argued.', partner='Kaela')
        self.assertIsNotNone(m1)
        self.assertEqual((m1['was'], m1['now']), (2, 1))
        self.assertEqual(store.snapshot()['sheet']['convictions'][0]['strength'], 1)

        # Within 15 play minutes -> blocked by cooldown
        store.add_played(300)
        self.assertIsNone(store.move_conviction(0, softened='Some officers stand with their troops.', cause='Again.'))

        # Past 15 play minutes at strength 1 -> strength stays 1, wording softens, validate_sheet still passes!
        store.add_played(700)
        m2 = store.move_conviction(0, softened='Most brass waste lives, though a rare officer stands beside their crew.',
                                   cause='Kaela proved it.')
        self.assertIsNotNone(m2)
        self.assertEqual((m2['was'], m2['now']), (1, 1))
        self.assertEqual(store.snapshot()['sheet']['convictions'][0]['belief'],
                         'Most brass waste lives, though a rare officer stands beside their crew.')
        validate_sheet(store.snapshot()['sheet'])

    def test_ordinary_errand_persuade_returns_null_and_leaves_convictions_untouched(self):
        res = conviction.check_weigh(dict(challenged=None, conceded=''), 3)
        self.assertIsNone(res['challenged'])
        out_of_range = conviction.check_weigh(dict(challenged=9, conceded='x'), 3)
        self.assertIsNone(out_of_range['challenged'])

    def test_weigh_messages_compiled_within_stage2_allowance(self):
        store = ProfileStore(self.scratch / 'profile.json')
        store.set_sheet(sheet('Dessa'))
        msgs, trace = conviction.weigh_messages(
            store.snapshot(),
            'Carth stayed behind at the escape pods until everyone else launched.',
            partner='Kaela',
        )
        self.assertEqual(trace['budget'], compiler.allowance('companion_conviction'))
        self.assertLessEqual(sum(len(m['content']) for m in msgs), compiler.allowance('companion_conviction'))

    def test_controller_triggers_only_on_passed_persuade_never_failed_lie_or_force_persuade(self):
        store = ProfileStore(self.scratch / 'profile.json')
        store.configure({'game_client_id': '12345678-1234-4234-8234-123456789abc'})
        s = sheet('Dessa')
        s['convictions'][0] = dict(belief='Never risk yourself for strangers.', strength=4)
        store.set_sheet(s)

        ctrl = Controller(ROOT, store, bridge=FakeBridge(), client_factory=FakeConvictionClient)
        try:
            ctrl._handle('mode', 'player2')
            ctx = dict(module='tar_m02aa', connected=True, actions_allowed=True, leader=dict(id=1, name='Kaela'))

            # Failed persuade -> ignored
            ctrl._note_attempt(dict(attempt='persuade', line='Help those refugees.'), False, ctx)
            self.assertIsNone(ctrl.conviction_pending)

            # Passed lie -> ignored
            ctrl._note_attempt(dict(attempt='lie', line='They promised us a reward.'), True, ctx)
            self.assertIsNone(ctrl.conviction_pending)

            # Force persuade -> ignored
            ctrl._note_attempt(dict(attempt='force_persuade', line='You want to help them.'), True, ctx)
            self.assertIsNone(ctrl.conviction_pending)
            self.assertEqual(store.snapshot()['sheet']['convictions'][0]['strength'], 4)

            # Passed persuade -> shifts strength 4 -> 3 and records notice + memory
            ctrl._note_attempt(dict(attempt='persuade', line='If nobody stands up for strangers, nobody stands up for us.'), True, ctx)
            self.assertIsNotNone(ctrl.conviction_pending)
            ctrl.conviction_pending[0].result(timeout=5)
            conviction.watch(ctrl, ctx)

            self.assertEqual(store.snapshot()['sheet']['convictions'][0]['strength'], 3)
            self.assertEqual(len(store.snapshot()['conviction_moves']), 1)
            notes = [e['text'] for e in ctrl._memory().select(kinds=('noted',))]
            self.assertTrue(any('conceded a point to Kaela' in n for n in notes))
        finally:
            ctrl.close_memory()
            ctrl.executor.shutdown(wait=False)
            ctrl.health_executor.shutdown(wait=False)
            ctrl.memory_executor.shutdown(wait=False)
            ctrl.early_executor.shutdown(wait=False)
            ctrl.held_executor.shutdown(wait=False)
            ctrl.life_executor.shutdown(wait=False)
            ctrl.table_executor.shutdown(wait=False)


if __name__ == '__main__':
    unittest.main()
