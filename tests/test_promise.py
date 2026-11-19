"""Promise discipline (night-run queue item 9): what the companion says it will do is done or taken back honestly.
The model says what each reply promises and whether that answer's own action does it; code keeps a promise nothing
carries out, puts it in front of them until the model settles it, and writes how it ended into their record. Code
checks only what it can see (whether an action or a job was set); it never reads the words of a reply.

Seen 2026-11-19 on gpt-oss-120b (explorer, Manaan): "Sure, I'll try to blast that door open." with keep, and
nothing came of it."""
import copy
from pathlib import Path
import sys
import time
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_character_sheet import GAME_ID, sheet, temp_dir  # noqa: E402
from test_life import who  # noqa: E402
from test_plan import DOOR, ListBridge, Planner, pick  # noqa: E402

from kotor_player2 import promise as promises  # noqa: E402
from kotor_player2.controller import Controller  # noqa: E402
from kotor_player2.player2 import DECISION_SCHEMA, Player2Client, decision_schema, decision_with_inner  # noqa: E402
from kotor_player2.profile import ProfileStore  # noqa: E402

KEEP = dict(kind='keep', target_id=None, skill=None)
BLAST = 'blast that door open'


def answer(intent, promised=None, settled=None, task=None, reply='On it.'):
    got = dict(reply=reply, intent=intent, then=[], task=task, build=None, remember=[], promised=promised)
    if settled:
        got['promise_settled'] = settled
    return got


class TheShape(unittest.TestCase):
    def test_every_reply_says_what_it_promises_and_how_a_held_one_is_settled_only_while_there_is_one(self):
        self.assertIn('promised', DECISION_SCHEMA['required'])
        self.assertNotIn('promise_settled', decision_schema(True, True)['properties'])
        held = decision_schema(False, False, held=True)
        self.assertEqual(held['properties']['promise_settled']['enum'], ['still_meant', 'doing_it', 'taking_it_back'])
        self.assertIn('promise_settled', held['required'])
        self.assertNotIn('thought', held['properties'])

    def test_they_are_told_what_a_promise_is_and_shown_the_one_they_have_not_kept(self):
        rules = Player2Client(GAME_ID)._decision_request(who(), 'Open that door.', dict(nearby=[]))[0][0]['content']
        self.assertIn('Never say you will do a thing now and set keep', rules)
        self.assertNotIn('WHAT YOU SAID YOU WOULD DO, AND HAVE NOT', rules)
        holding = dict(who(), promise=dict(what=BLAST, when='now', said=100.0), played=400.0)
        messages, _, shape, _, _, _ = Player2Client(GAME_ID)._decision_request(holding, 'Well?', dict(nearby=[]))
        self.assertIn('WHAT YOU SAID YOU WOULD DO, AND HAVE NOT\n"blast that door open" (said 5 minutes ago)', messages[0]['content'])
        self.assertIn('promise_settled', shape['required'])

    def test_what_comes_back_is_lifted_out_and_a_bad_one_costs_nothing(self):
        got = decision_with_inner(dict(reply='Sure.', intent=KEEP, then=[], task=None, build=None, remember=[],
                                       promised=dict(what='  open   it ', when='now'), promise_settled='doing_it'))
        self.assertEqual((got['promised'], got['promise_settled']), (dict(what='open it', when='now'), 'doing_it'))
        for bad in ('soon', dict(what=''), dict(what='null', when='later'), 7):
            got = decision_with_inner(dict(reply='Sure.', intent=KEEP, then=[], task=None, build=None, remember=[], promised=bad,
                                           promise_settled='maybe'))
            self.assertEqual((got['promised'], got['promise_settled']), (None, None), bad)
        self.assertEqual(got['reply'], 'Sure.')

    def test_carried_by_the_same_answer_or_not(self):
        now, later = dict(what='x', when='now'), dict(what='x', when='later')
        self.assertTrue(promises.carried(now, True, None))
        self.assertFalse(promises.carried(now, False, None))
        self.assertTrue(promises.carried(later, False, 'search the room'))
        self.assertFalse(promises.carried(later, True, None))


class InPlay(unittest.TestCase):
    def setUp(self):
        Planner.next_answer, Planner.heard = None, []
        self.temp = temp_dir()
        self.profile = ProfileStore(Path(self.temp.name) / 'profile.json')
        self.profile.configure({'game_client_id': GAME_ID, 'long_memory': 'keyword', 'reads_you': 'words'})
        self.profile.set_sheet(sheet())
        self.profile.mark_introduced()
        self.profile.set_nature(dict(temperament='steady', why=''))
        self.bridge = ListBridge()
        self.controller = Controller(self.temp.name, self.profile, bridge=self.bridge, client_factory=Planner)
        self.controller._set(mode='player2')
        self.controller.chance = lambda: 0.99
        self.controller.last_life = float('inf')
        self.look()

    def tearDown(self):
        for pool in (self.controller.executor, self.controller.early_executor, self.controller.health_executor,
                     self.controller.memory_executor, self.controller.life_executor):
            pool.shutdown(wait=True, cancel_futures=True)
        self.controller.close_memory()
        self.temp.cleanup()

    look = __import__('test_build').TheirBuildInTheRunningCompanion.run_for

    def say(self, line, got):
        Planner.next_answer = copy.deepcopy(got)
        self.controller._chat(line)
        deadline = time.monotonic() + 5
        while self.controller.pending and time.monotonic() < deadline:
            self.controller._finish()
            time.sleep(0.01)

    def held(self):
        return self.profile.snapshot()['promise']

    def noted(self):
        self.controller.memory_executor.submit(lambda: None).result(timeout=5)
        return [e['text'] for e in self.controller._memory().select(kinds=('noted',), newest_first=False)]

    def test_said_now_with_nothing_done_it_is_held_and_taken_back_honestly(self):
        self.say('Can you get that door open?', answer(KEEP, dict(what=BLAST, when='now'), reply="Sure, I'll try to blast that door open."))
        self.assertEqual((self.held()['what'], self.held()['when']), (BLAST, 'now'))
        self.say('Well?', answer(KEEP, settled='taking_it_back', reply="I can't blast it. I've nothing to blast it with."))
        self.assertIsNone(self.held())
        self.assertIn(promises.taken_back_words(self.profile.snapshot()['name'], BLAST), self.noted())

    def test_said_now_and_done_now_nothing_is_held(self):
        self.say('Can you get that door open?', answer(pick(DOOR), dict(what='pick the lock', when='now')))
        self.assertIsNone(self.held())

    def test_doing_it_counts_only_with_an_action_set(self):
        self.say('Can you get that door open?', answer(KEEP, dict(what=BLAST, when='now')))
        self.say('Go on then.', answer(KEEP, settled='doing_it'))
        self.assertEqual(self.held()['what'], BLAST)                    # said, and nothing set: still held
        self.say('Go on then.', answer(pick(DOOR), settled='doing_it'))
        self.assertIsNone(self.held())
        self.assertIn(promises.kept_words(self.profile.snapshot()['name'], BLAST), self.noted())

    def test_later_is_carried_by_a_job_and_otherwise_held(self):
        self.say('Search this room later?', answer(KEEP, dict(what='search the room', when='later'), task='search this room'))
        self.assertIsNone(self.held())
        self.say('And the terminal?', answer(KEEP, dict(what='slice the terminal', when='later')))
        self.assertEqual(self.held()['when'], 'later')
        self.say('Anything else?', answer(KEEP, settled='still_meant'))
        self.assertEqual(self.held()['what'], 'slice the terminal')

    def test_a_newer_word_takes_the_place_of_one_never_kept_and_the_record_says_so(self):
        name = self.profile.snapshot()['name']
        self.say('Door?', answer(KEEP, dict(what=BLAST, when='now')))
        self.say('Terminal?', answer(KEEP, dict(what='slice the terminal', when='later'), settled='still_meant'))
        self.assertEqual(self.held()['what'], 'slice the terminal')
        self.assertIn(promises.not_kept_words(name, BLAST), self.noted())

    def test_one_left_too_long_was_not_kept(self):
        name = self.profile.snapshot()['name']
        self.say('Door?', answer(KEEP, dict(what=BLAST, when='now')))
        self.controller._maybe_promise_lapse(time.monotonic() + 60)
        self.assertEqual(self.held()['what'], BLAST)
        self.profile.set_promise(dict(self.held(), said=float(self.profile.snapshot().get('played') or 0) - promises.LAPSE_SECONDS))
        self.controller._maybe_promise_lapse(time.monotonic() + 120)
        self.assertIsNone(self.held())
        self.assertIn(promises.not_kept_words(name, BLAST), self.noted())

    def test_kept_across_a_restart_and_gone_with_a_new_person(self):
        self.say('Door?', answer(KEEP, dict(what=BLAST, when='now')))
        self.assertEqual(ProfileStore(self.profile.path).snapshot()['promise']['what'], BLAST)
        self.profile.set_sheet(sheet())
        self.assertIsNone(self.held())


if __name__ == '__main__':
    unittest.main()
