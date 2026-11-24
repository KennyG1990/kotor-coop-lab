from pathlib import Path
import shutil
import unittest
import uuid

from test_character_sheet import sheet
from kotor_player2 import milestones
from kotor_player2.controller import Controller
from kotor_player2.profile import ProfileStore

ROOT = Path(__file__).resolve().parents[1]


class FakeConsole:
    def __init__(self):
        self.commands = []

    def cmd(self, line):
        self.commands.append(line)
        return dict(output=[])

    def state(self, line='netstatus'):
        return dict(clients=[])


class FakeBridge:
    def __init__(self):
        self.host = FakeConsole()
        self.guest = FakeConsole()


class FakeMilestoneClient:
    spoken_occasions = []

    def __init__(self, game_id):
        pass

    def speak_first(self, profile, occasion, recent=(), partner='', *, to=''):
        FakeMilestoneClient.spoken_occasions.append((profile['name'], occasion, partner))
        return 'Watching Taris burn brings Telos right back.'


class MilestonesTests(unittest.TestCase):
    def setUp(self):
        self.scratch = ROOT / '.scratch' / f'test-milestones-{uuid.uuid4().hex[:8]}'
        self.scratch.mkdir(parents=True, exist_ok=True)
        FakeMilestoneClient.spoken_occasions = []

    def tearDown(self):
        shutil.rmtree(self.scratch, ignore_errors=True)

    def test_taris_escaped_requires_prior_taris_visit_and_persists_across_reload(self):
        store = ProfileStore(self.scratch / 'profile.json')
        store.set_sheet(sheet('Dessa'))

        # Direct jump to danm13 with no Taris in record -> None
        self.assertIsNone(milestones.detect_milestone('danm13', store.snapshot(), [], partner='Kaela'))

        # With Taris in record -> fires once
        entries = [dict(kind='arrival', text='Arrived at South Apartments.', module='tar_m02aa')]
        hit = milestones.detect_milestone('danm13', store.snapshot(), entries, partner='Kaela')
        self.assertIsNotNone(hit)
        self.assertEqual(hit['key'], 'taris_escaped')
        self.assertTrue(store.note_milestone('taris_escaped'))
        self.assertFalse(store.note_milestone('taris_escaped'))

        reloaded = ProfileStore(self.scratch / 'profile.json')
        self.assertEqual(reloaded.snapshot()['milestones_seen'], ['taris_escaped'])
        self.assertIsNone(milestones.detect_milestone('danm13', reloaded.snapshot(), entries, partner='Kaela'))

    def test_leviathan_escaped_never_spoils_revan_unless_witnessed_in_record(self):
        store = ProfileStore(self.scratch / 'profile.json')
        store.set_sheet(sheet('Dessa'))
        store.note_milestone('leviathan_captured')

        # Unwitnessed -> zero Revan words
        entries_plain = [dict(kind='arrival', text='Arrived at Leviathan.', module='lev_m40aa')]
        hit_plain = milestones.detect_milestone('ebo_m12aa', store.snapshot(), entries_plain, partner='Kaela')
        self.assertEqual(hit_plain['key'], 'leviathan_escaped')
        self.assertNotIn('revan', hit_plain['occasion'].lower())
        self.assertNotIn('revan', hit_plain['record_line'].lower())

        # Witnessed in record -> includes exact witnessed line
        entries_revan = entries_plain + [
            dict(kind='conversation',
                 text='Darth Malak said to Kaela: "You were once Darth Revan, Dark Lord of the Sith."',
                 module='lev_m40ac'),
        ]
        hit_revan = milestones.detect_milestone('ebo_m12aa', store.snapshot(), entries_revan, partner='Kaela')
        self.assertIn('Darth Revan', hit_revan['occasion'])
        self.assertIn('Revan', hit_revan['record_line'])

    def test_unknown_world_and_star_forge_milestones_detect_cleanly(self):
        store = ProfileStore(self.scratch / 'profile.json')
        store.set_sheet(sheet('Dessa'))
        u = milestones.detect_milestone('unk_m41aa', store.snapshot(), [], partner='Kaela')
        sf = milestones.detect_milestone('sta_m45aa', store.snapshot(), [], partner='Kaela')
        self.assertEqual(u['key'], 'unknown_world')
        self.assertEqual(sf['key'], 'star_forge')

    def test_controller_milestone_watch_queues_unthrottled_opening_and_speaks_aloud(self):
        store = ProfileStore(self.scratch / 'profile.json')
        store.configure({'game_client_id': '12345678-1234-4234-8234-123456789abc'})
        store.set_sheet(sheet('Dessa'))
        store.mark_introduced()

        bridge = FakeBridge()
        ctrl = Controller(ROOT, store, bridge=bridge, client_factory=FakeMilestoneClient)
        try:
            ctrl._handle('mode', 'player2')
            ctrl.last_unprompted = 1000.0   # even if they spoke unprompted a moment ago, milestones are unthrottled
            ctrl._memory().append('arrival', 'Arrived at South Apartments.', how='saw', module='tar_m02aa')

            ctx = dict(module='danm13', connected=True, actions_allowed=True, fighting=False,
                       leader=dict(id=1, name='Kaela'))
            ctrl._set(context=ctx, connected=True)

            milestones.watch(ctrl, ctx, 1005.0)
            self.assertEqual(store.snapshot()['milestones_seen'], ['taris_escaped'])
            self.assertEqual(len(ctrl.goal_to_say), 1)
            self.assertEqual(ctrl.goal_to_say[0]['kind'], 'milestone')

            ctrl._maybe_goal_said(ctx, 1012.0)
            self.assertIsNotNone(ctrl.pending)
            ctrl.pending[0].result(timeout=5)
            ctrl._finish()

            self.assertEqual(len(FakeMilestoneClient.spoken_occasions), 1)
            self.assertTrue(any('Telos' in cmd for cmd in bridge.guest.commands))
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
