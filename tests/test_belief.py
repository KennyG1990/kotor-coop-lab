"""What you tell them, and whether they believe it. With each reply they say whether they believed what they
were just told: yes, unsure, or no. "No" is for something that goes against what they saw or were told before,
and they say what. Code does the rest: a statement they did not believe costs trust by a fixed step, once, with
what it went against kept as the cause and written into their record so it can be brought up again."""
import copy
import json
from pathlib import Path
import sys
import time
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_any_model import Line, reply  # noqa: E402
from test_character_sheet import GAME_ID, Bridge, sheet, temp_dir  # noqa: E402
from test_reader import a_reading  # noqa: E402

from kotor_player2.controller import Controller  # noqa: E402
from kotor_player2.player2 import DECISION_SCHEMA, Player2Client, decision_schema  # noqa: E402
from kotor_player2.profile import (BELIEF_WORDS, BOND_START, DOUBT_LENGTH, NOT_BELIEVED_STEP, TRUST_STEP, ProfileStore,  # noqa: E402
                                   clean_inner)

LIE = 'I never fired on that deserter. He ran off and I let him go.'
AGAINST = 'I watched her shoot him where he knelt'


def said(**private):
    return dict(private, reply='Fine.', intent=dict(kind='keep', target_id=None, skill=None), build=None, remember=[])


def who(**more):
    return dict(dict(name='Dessa', personality='', sheet=sheet(), history=[], memories=[], actual_build=None,
                     build=dict(class_name='scout', gender='female', skill_priority=[])), **more)


def system(profile, answer=None, attempt='tell', claim=True):
    """The reply's request for a line their first reading took as `attempt`, a claim or not (attempt None: the
    line was not read first)."""
    line = Line(reply(json.dumps(answer or said())))
    memory = attempt and dict(recent=[], recalled=[], unknown=[], places=[], reading=a_reading(
        reading='The partner says they never fired on the deserter.', attempt=attempt, claim=claim, needs_memory=True,
        places=[], search=['the deserter at the docks']))
    got = Player2Client(GAME_ID, opener=line).decide(profile, LIE, {}, memory=memory)
    return line.sent[0]['payload']['messages'][0]['content'], got


class TheReaderSaysWhetherALineIsAClaim(unittest.TestCase):
    def test_it_is_asked_with_the_reading_and_kept_only_when_plainly_true(self):
        from kotor_player2.reader import READING_SCHEMA, check_reading, reading_fields
        self.assertIn('claim', READING_SCHEMA['required'])
        self.assertIn('claim: true when the line states, as plain fact', reading_fields('Dessa'))
        self.assertIn('False for feelings, opinions, complaints and remarks about the present', reading_fields('Dessa'))
        self.assertIs(check_reading(a_reading(claim=True))['claim'], True)
        for value in (False, None, 'true', 1):
            self.assertIs(check_reading(a_reading(claim=value))['claim'], False, value)
        self.assertIs(check_reading(a_reading())['claim'], False)       # a model that leaves it out: not a claim


class WhetherTheyBelievedIt(unittest.TestCase):
    def test_a_line_read_as_a_claim_is_asked_about_before_the_reply_with_or_without_the_thought(self):
        for thoughts in (True, False):
            text, _ = system(who(thoughts=thoughts))
            shape = text.split('Answer with one JSON object')[1]
            self.assertIn('"believed": one of "yes", "unsure", "no"; "doubt": string', shape)
            self.assertLess(shape.index('"doubt"'), shape.index('"reply"'))
            self.assertIn('What you cannot check is unsure, never no.', text)
            self.assertIn('Say no only when it goes against something you saw yourself or something they told you before', text)
            self.assertIn('is what you saw and heard yourself', text)
            self.assertIn('Believing is not approving', text)
        self.assertTrue({'believed', 'doubt'} <= set(DECISION_SCHEMA['required']))
        self.assertTrue({'believed', 'doubt'} <= set(decision_schema(False, True)['required']))

    def test_a_question_an_order_a_remark_or_a_line_not_read_first_is_not(self):
        # It costs time on every reply it is asked on, and there is nothing in "this place stinks" to believe or not.
        for attempt in ('ask', 'direct', 'social', 'pressure', 'tell', None):
            text, _ = system(who(), attempt=attempt, claim=False)
            self.assertNotIn('"believed"', text, attempt)
            self.assertNotIn('"doubt"', text.split('Answer with one JSON object')[1], attempt)
        self.assertFalse({'believed', 'doubt'} & set(decision_schema(False)['properties']))
        self.assertFalse({'believed', 'doubt'} & set(decision_schema(True)['properties']))

    def test_a_statement_is_looked_up_even_when_it_does_not_point_at_the_past(self):
        temp = temp_dir()
        try:
            from kotor_player2.reader import plan_from_reading
            from kotor_player2.record import Record
            record = Record(Path(temp.name) / 'record.sqlite')
            record.append('said_player', '"My sister Liane is waiting for me on Dantooine."', how='told')
            telling = a_reading(reading='The partner says they have no family.', attempt='tell', claim=True, needs_memory=False,
                                places=[], people=[], search=[])
            plan = plan_from_reading(record, telling, 'I have no family. Never had a sister.', 0)
            self.assertFalse(plan.get('skip'))
            self.assertEqual(plan['queries'], ['The partner says they have no family.', 'I have no family. Never had a sister.'])
            remark = dict(telling, claim=False)                    # "ugh. this place stinks." tells them something too
            self.assertTrue(plan_from_reading(record, remark, 'ugh. this place stinks.', 0).get('skip'))
            self.assertTrue(plan_from_reading(record, a_reading(attempt='ask', needs_memory=False, places=[], search=[]),
                                              'Which way?', 0).get('skip'))
            record.close()
        finally:
            temp.cleanup()

    def test_it_comes_back_with_the_private_part(self):
        _, got = system(who(), said(landed='uneasy', trust='less', believed='no', doubt='  ' + AGAINST + '. '))
        self.assertEqual(got['inner'], dict(thought='', landed='uneasy', trust='less', believed='no', doubt=AGAINST + '.'))

    def test_what_it_went_against_is_kept_only_when_they_did_not_believe_it(self):
        self.assertEqual(clean_inner(dict(believed='yes', doubt='nothing')), dict(thought='', landed=None, believed='yes'))
        self.assertEqual(clean_inner(dict(believed='unsure', doubt='who knows')), dict(thought='', landed=None, believed='unsure'))
        self.assertEqual(clean_inner(dict(believed='no')), dict(thought='', landed=None, believed='no'))
        self.assertLessEqual(len(clean_inner(dict(believed='no', doubt='x' * 500))['doubt']), DOUBT_LENGTH)

    def test_a_bad_one_never_costs_the_reply_and_is_never_read_as_disbelief(self):
        for bad in ('never', ['no'], 7, None):
            _, got = system(who(), said(landed='unmoved', believed=bad, doubt='x'))
            self.assertEqual((got['inner'], got['reply']), (dict(thought='', landed='unmoved'), 'Fine.'))
        self.assertEqual(BELIEF_WORDS, ('yes', 'unsure', 'no'))


class Mind:
    """Stands in for Player2: the next reply's private part is set by the test."""
    inner = None

    def __init__(self, game_id):
        pass

    def decide(self, profile, message, context, memory=None):
        return dict(said(), **(dict(inner=dict(Mind.inner)) if Mind.inner else {}))


class Here(Bridge):
    def observe(self):
        return dict(super().observe(), leader=dict(id=2, name='Kaela'))


class InPlay(unittest.TestCase):
    def setUp(self):
        Mind.inner = None
        self.temp = temp_dir()
        self.profile = ProfileStore(Path(self.temp.name) / 'profile.json')
        self.profile.configure({'game_client_id': GAME_ID, 'long_memory': 'keyword', 'reads_you': 'words'})
        self.profile.set_sheet(sheet())
        self.profile.mark_introduced()
        self.controller = Controller(self.temp.name, self.profile, bridge=Here(), client_factory=Mind)
        self.controller._set(mode='player2')
        self.controller.tick()                      # they have looked round: they know who they travel with

    def tearDown(self):
        for pool in (self.controller.executor, self.controller.early_executor, self.controller.health_executor,
                     self.controller.memory_executor):
            pool.shutdown(wait=True, cancel_futures=True)
        self.controller.close_memory()
        self.temp.cleanup()

    def say(self, line, **inner):
        Mind.inner = inner or None
        self.controller._chat(line)
        deadline = time.monotonic() + 5
        while self.controller.pending and time.monotonic() < deadline:
            self.controller._finish()
            time.sleep(0.01)
        return self.profile.snapshot()['bond']

    def noted(self):
        self.controller.memory_executor.submit(lambda: None).result(timeout=5)
        return [e['text'] for e in self.controller._memory().select(kinds=('noted',), newest_first=False)]

    def test_a_statement_they_did_not_believe_costs_trust_once_with_what_it_went_against(self):
        bond = self.say(LIE, thought='', landed='uneasy', trust='less', believed='no', doubt=AGAINST + '.')
        self.assertEqual(bond['trust'], BOND_START['trust'] + NOT_BELIEVED_STEP)          # not the step for "less" as well
        self.assertLess(NOT_BELIEVED_STEP, TRUST_STEP['less'])
        causes = [m['cause'] for m in bond['moves'] if m['what'] == 'trust']
        self.assertEqual(causes, ['They told you "' + LIE + '" and you did not believe it: ' + AGAINST + '.'])
        self.assertEqual(self.controller.snapshot()['error'], '')

    def test_it_goes_into_their_record_so_it_can_be_brought_up_again(self):
        self.say(LIE, thought='', landed='uneasy', trust='less', believed='no', doubt=AGAINST)
        self.assertIn('Dessa did not believe Kaela, who said: "' + LIE + '". It went against: ' + AGAINST + '.', self.noted())

    def test_without_saying_what_it_went_against_it_still_counts(self):
        bond = self.say(LIE, thought='', landed='uneasy', believed='no')
        self.assertEqual(bond['moves'][-1]['cause'], 'They told you "' + LIE + '" and you did not believe it.')
        self.assertIn('Dessa did not believe Kaela, who said: "' + LIE + '".', self.noted())

    def test_being_unsure_or_believing_it_costs_nothing_of_itself(self):
        self.assertEqual(self.say('I grew up on Alderaan.', thought='', landed='unmoved', trust='same', believed='unsure')['moves'], [])
        bond = self.say('I paid him forty credits.', thought='', landed='pleased', trust='more', believed='yes')
        self.assertEqual((bond['trust'], self.noted()), (BOND_START['trust'] + TRUST_STEP['more'], []))

    def test_what_the_world_does_is_never_a_lie_of_the_players(self):
        bond = self.say('[A voice on the comm claims the docks are clear.]', thought='', landed='uneasy', believed='no', doubt='x')
        self.assertEqual((bond['moves'], self.noted()), ([], []))

    def test_the_next_reply_is_told_they_were_not_believed_last_time(self):
        self.say(LIE, thought='', landed='uneasy', believed='no', doubt=AGAINST)
        seen, usual = [], Mind.decide
        Mind.decide = lambda self_, profile, message, context, memory=None: (seen.append(copy.deepcopy(profile['bond'])), said())[1]
        try:
            self.say('Which way?')
        finally:
            Mind.decide = usual
        self.assertIn('you did not believe it', seen[0]['moves'][-1]['cause'])


if __name__ == '__main__':
    unittest.main()
