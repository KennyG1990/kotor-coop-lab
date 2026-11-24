"""Unit tests for F7 hidden Force-sensitivity & Jedi training arc (kotor_player2/jedi.py, KCP-67)."""
import json
import random
from pathlib import Path
import tempfile
import unittest
from unittest.mock import MagicMock

from kotor_player2 import jedi
from kotor_player2 import talk as talking
from kotor_player2.controller import Controller
from kotor_player2.life import roll_hidden
from kotor_player2.player2 import Player2Client
from kotor_player2.profile import ProfileStore
from kotor_player2.timeline import Timeline
from test_character_sheet import sheet

ROOT = Path(__file__).resolve().parents[1]
SCRATCH = ROOT / '.scratch'
GAME_ID = '12345678-1234-4234-8234-123456789abc'


def _bridge_stub():
    bridge = MagicMock()
    bridge.host = None
    bridge.guest = None
    bridge.last_place = {}
    bridge.last_host_state = {}
    return bridge


class JediTrainingTests(unittest.TestCase):
    def test_roll_persists_survives_reload_and_never_leaks_to_snapshot_or_prompts(self):
        SCRATCH.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=SCRATCH) as tmp:
            root = Path(tmp)
            store = ProfileStore(root / 'profile.json')
            store.configure({'game_client_id': GAME_ID})
            store.set_sheet(sheet('Kaelen'), sensitive=True)
            tl = Timeline(root / 'profile.timeline.sqlite')
            try:
                store.timeline = tl
                store.place(0, 120)
                store._save()

                # Syncs with begin_life even if caller passed opposite sensitive
                bones = dict(family=[dict(name='Mira', relation='mother', older_by=24, alive=True, fate='Lives on Telos.'),
                                     dict(name='Toma', relation='brother', older_by=2, alive=False, fate='Fell in war.')],
                             timeline=[dict(age=i, what=f'Event {i}') for i in range(10, 18)])
                store.begin_life(bones, roll_hidden(sensitive=False))
                self.assertTrue(store.jedi_sensitive())
                self.assertTrue(store.snapshot()['life']['hidden']['sensitive'])

                # Survives fresh disk reload and timeline restore
                reloaded = ProfileStore(root / 'profile.json')
                self.assertTrue(reloaded.jedi_sensitive())
                saved_state = tl.at([(0, None)], 120)[0]
                reloaded.restore(saved_state, clock=10)
                self.assertTrue(reloaded.jedi_sensitive())
            finally:
                store.timeline = None
                tl.close()

            # Zero leak in controller.snapshot()
            ctrl = Controller(root, store, bridge=_bridge_stub(), client_factory=lambda gid: MagicMock())
            snap_json = json.dumps(ctrl.snapshot())
            self.assertNotIn('_jedi_roll', snap_json)
            self.assertNotIn('"sensitive"', snap_json)
            self.assertEqual(ctrl.snapshot()['profile']['jedi']['status'], 'untried')
            ctrl.close_memory()

            # Zero leak in decision, jedi_lesson, and choose_jedi_class prompts
            client = Player2Client(GAME_ID)
            prof = store.snapshot()
            dec_msgs = client._decision_request(prof, 'Hello there.', dict(nearby=[], _focus=set()))[0]
            self.assertNotIn('sensitive', json.dumps(dec_msgs).lower())
            self.assertNotIn('jedi training:', dec_msgs[0]['content'].lower())

            lesson_msgs = jedi.lesson_messages('WHO YOU ARE\nKaelen', '', trust=55, partner='Revan',
                                               state=jedi.default_state(), teacher_jedi_level=3)
            self.assertNotIn('_jedi_roll', json.dumps(lesson_msgs))
            self.assertIn('You do NOT know whether you are Force-sensitive', lesson_msgs[0]['content'])

    def test_lesson_gating_by_player_jedi_class_and_one_per_companion_level(self):
        prof = dict(jedi=jedi.default_state())
        own_lvl1 = dict(level=1, classes=[dict(id=1, name='Scout', level=1)], abilities=[dict(name='Wisdom', score=14)])
        self.assertFalse(jedi.can_offer_lesson(prof, own_lvl1, dict(playerClasses=[dict(id=1, name='Scout', level=4)])))

        jedi_place = dict(playerClasses=[dict(id=1, name='Scout', level=4), dict(id=4, name='Jedi Consular', level=2)])
        self.assertEqual(jedi.player_jedi_level(jedi_place), 2)
        self.assertTrue(jedi.can_offer_lesson(prof, own_lvl1, jedi_place))
        label, _ = jedi.lesson_row(prof)
        self.assertEqual(label, jedi.TEST_LABEL)

        # Conversation screen stays within 7 visible rows even with Jedi row + give + journal
        spec, rows = talking.exchange(
            'Quiet here.',
            [dict(label='Ask how she is', line='How are you holding up?', attempt='none', hard='easy'),
             dict(label='Check supplies', line='How do our supplies look?', attempt='none', hard='easy')],
            give=True, journal=False,
            extra=[(dict(label=jedi.TEST_LABEL, line=jedi.TEST_SAID), dict(kind='jedi_lesson', line=jedi.TEST_SAID))],
        )
        self.assertLessEqual(len(spec['options']), talking.ROWS)
        self.assertTrue(any(r['kind'] == 'jedi_lesson' for r in rows))

    def test_refusal_consumes_no_roll_non_sensitive_closes_and_sensitive_unlocks(self):
        # Trust floor (< 20) forces refusal and consumes no lesson level
        checked = jedi.check_lesson(dict(willing=True, reply='Fine.', thought='Wary.'), trust=12)
        self.assertFalse(checked['willing'])
        st0, out0 = jedi.resolve_lesson(jedi.default_state(), willing=False, is_sensitive=True, level=1)
        self.assertFalse(out0['tried'])
        self.assertEqual(st0['last_lesson_level'], 0)

        # Non-sensitive always fails (0% chance) and closes after 3 lessons across 3 levels
        self.assertEqual(jedi.lesson_chance(False, wisdom_score=18, teacher_jedi_level=8), 0.0)
        st = jedi.default_state()
        for lvl in (1, 2, 3):
            st, out = jedi.resolve_lesson(st, willing=True, is_sensitive=False, level=lvl, rng=random.Random(0))
            self.assertFalse(out['passed'])
        self.assertEqual(st['status'], 'closed')
        self.assertEqual(st['failures'], 3)
        self.assertFalse(jedi.can_offer_lesson(dict(jedi=st), dict(level=4, classes=[]),
                                               dict(playerClasses=[dict(id=3, name='Jedi Guardian', level=4)])))

        # Sensitive scales 0.40..0.55 by Wisdom & teacher level, and 3 successes unlock Jedi class
        c_low = jedi.lesson_chance(True, wisdom_score=10, teacher_jedi_level=1)
        c_high = jedi.lesson_chance(True, wisdom_score=16, teacher_jedi_level=8)
        self.assertEqual(c_low, 0.40)
        self.assertEqual(c_high, 0.55)

        st_s = jedi.default_state()
        always_low_rng = MagicMock()
        always_low_rng.random.return_value = 0.15
        for lvl in (1, 2, 3):
            st_s, out_s = jedi.resolve_lesson(st_s, willing=True, is_sensitive=True, level=lvl,
                                              wisdom_score=14, teacher_jedi_level=3, rng=always_low_rng)
            self.assertTrue(out_s['passed'])
        self.assertEqual(st_s['status'], 'unlocked')
        self.assertEqual(st_s['successes'], 3)

        picked_cls = jedi.check_jedi_class(dict(class_id=4, adopt_lightsaber=True, why='Wisdom and patience suit me better than a brawl.'))
        self.assertEqual(picked_cls['class_id'], jedi.JEDI_CONSULAR)

    def test_unlabelled_signs_only_for_sensitive_and_without_jedi_or_force_words(self):
        self.assertEqual(jedi.maybe_sign(False, (), 'arrival', module='danm13'), (None, None))
        sign, key = jedi.maybe_sign(True, (), 'arrival', module='danm13')
        self.assertEqual(key, 'danm13')
        self.assertIsNotNone(sign)
        self.assertNotIn('force', sign.lower())
        self.assertNotIn('jedi', sign.lower())
        # Deduplicated on repeat ticks in danm13
        self.assertEqual(jedi.maybe_sign(True, (key,), 'arrival', module='danm13'), (None, None))


if __name__ == '__main__':
    unittest.main()
