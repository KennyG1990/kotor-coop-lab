"""A mood that carries. A line that stung is still with them for the next few exchanges, unless something said
since has eased it. It is read from their own words for how each line landed, and it reaches them as a stage
direction with the player's next line, where (measured on the free model) it is in their private thought every
time. While they are sore, a sting they report on a line that was not an attack is the old hurt speaking: it is
kept as carried, costs the player nothing more, and does not start the hurt again."""
import copy
import json
from pathlib import Path
import sys
import time
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_alignment import DeedBridge, Judge, VIEW, written  # noqa: E402
from test_any_model import Line, reply  # noqa: E402
from test_build import Mind  # noqa: E402
from test_character_sheet import GAME_ID, sheet, temp_dir  # noqa: E402
from test_reader import a_reading  # noqa: E402

from kotor_player2.controller import Controller  # noqa: E402
from kotor_player2.persona import mood_stage  # noqa: E402
from kotor_player2.player2 import Player2Client  # noqa: E402
from kotor_player2.profile import BOND_START, EASED_BY, HURT_LASTS, REGARD_STEP, ProfileStore, lingering  # noqa: E402
from kotor_player2.reader import check_reading  # noqa: E402

INSULT = 'You are dead weight.'


def said(**private):
    return dict(private, reply='Fine.', intent=dict(kind='keep', target_id=None, skill=None), build=None, remember=[])


def who(**more):
    return dict(dict(name='Dessa', personality='', sheet=sheet(), history=[], memories=[], actual_build=None,
                     build=dict(class_name='scout', gender='female', skill_priority=[])), **more)


def after(*landings, first=INSULT):
    """The kept record of some exchanges, oldest first: the first line, then ordinary ones, each with how it landed.
    A landing given as ('unmoved', True) was the old hurt speaking."""
    kept = []
    for number, landed in enumerate(landings):
        carried = isinstance(landed, tuple)
        entry = dict(about=first if number == 0 else 'Line %d.' % number, thought='', landed=landed[0] if carried else landed)
        kept.append(dict(entry, carried=True) if carried else entry)
    return kept


class WhatIsStillWithThem(unittest.TestCase):
    def test_nothing_until_a_line_stings(self):
        for record in ([], None, after('unmoved', 'uneasy', None), after('uneasy')):
            self.assertIsNone(lingering(record))

    def test_a_line_that_stung_is_still_there_four_exchanges_on_and_gone_at_the_fifth(self):
        self.assertEqual(HURT_LASTS, 4)
        for others in range(HURT_LASTS):
            self.assertEqual(lingering(after('stung', *['unmoved'] * others)), dict(about=INSULT, ago=others + 1), others)
        self.assertIsNone(lingering(after('stung', *['unmoved'] * HURT_LASTS)))

    def test_something_kind_said_since_eases_it(self):
        self.assertEqual(EASED_BY, ('warmed', 'pleased'))
        for kind in EASED_BY:
            self.assertIsNone(lingering(after('stung', 'unmoved', kind)))
            self.assertIsNone(lingering(after('stung', kind, 'unmoved')))
        self.assertEqual(lingering(after('stung', 'uneasy'))['ago'], 2)          # unease is not ease

    def test_the_old_hurt_speaking_is_not_a_new_one(self):
        self.assertEqual(lingering(after('stung', ('unmoved', True), ('unmoved', True))), dict(about=INSULT, ago=3))
        again = after('stung', ('unmoved', True), 'stung')                       # a second real one starts it afresh
        self.assertEqual(lingering(again), dict(about='Line 2.', ago=1))


class SaidWithTheirNextLine(unittest.TestCase):
    def test_what_was_said_how_long_ago_and_that_it_has_not_been_put_right(self):
        self.assertEqual(mood_stage(dict(inner=after('stung'))),
                         '[You are still sore about what they said a moment ago: "You are dead weight." It has not been put right. '
                         'It is in your thought, and your answer is shorter and cooler for it: you do not pretend nothing happened.]')
        self.assertIn('what they said 3 exchanges ago: "You are dead weight."', mood_stage(dict(inner=after('stung', 'unmoved', 'unmoved'))))
        self.assertEqual(mood_stage(dict(inner=after('unmoved'))), '')
        self.assertEqual(mood_stage(dict()), '')

    def request(self, profile, line='Which way?'):
        wire = Line(reply(json.dumps(said())))
        Player2Client(GAME_ID, opener=wire).decide(profile, line, {})
        return wire.sent[0]['payload']['messages']

    def test_it_comes_in_with_the_players_line_and_nowhere_else(self):
        history = [dict(role='user', content=INSULT), dict(role='assistant', content='Say that again.')]
        messages = self.request(who(history=history, inner=after('stung')))
        self.assertEqual(messages[-1]['content'], mood_stage(dict(inner=after('stung'))) + '\nWhich way?')
        self.assertEqual([m['content'] for m in messages[1:-1]], [INSULT, 'Say that again.'])   # what was said, as it was said
        self.assertNotIn('You are still sore', messages[0]['content'])

    def test_with_nothing_lingering_the_line_goes_as_it_is(self):
        self.assertEqual(self.request(who(inner=after('unmoved')))[-1]['content'], 'Which way?')
        self.assertEqual(self.request(who())[-1]['content'], 'Which way?')

    def test_what_the_world_does_is_not_given_a_mood_of_theirs(self):
        messages = self.request(who(inner=after('stung')), '[A patrol opened fire on you both.]')
        self.assertEqual(messages[-1]['content'], '[A patrol opened fire on you both.]')


class Moody(Judge):
    """Stands in for Player2: reads the attempt and answers with how the line landed, as the test says."""
    attempt, landed, sent = 'ask', 'unmoved', []

    def read_line(self, name, line, *, recent=(), place='', hours=0, places=()):
        return check_reading(copy.deepcopy(a_reading(reading='A reading.', attempt=Moody.attempt, needs_memory=False,
                                                     places=[], search=[])))

    def decide(self, profile, message, context, memory=None):
        Moody.sent.append(mood_stage(profile))
        answer = super().decide(profile, message, context, memory)
        return dict(answer, inner=dict(thought='', landed=Moody.landed)) if Moody.landed else answer


class InPlay(unittest.TestCase):
    def setUp(self):
        Mind.calls, Judge.seen, Judge.view = [], [], dict(VIEW)
        Moody.attempt, Moody.landed, Moody.sent = 'ask', 'unmoved', []
        self.temp = temp_dir()
        self.profile = ProfileStore(Path(self.temp.name) / 'profile.json')
        self.profile.configure({'game_client_id': GAME_ID, 'long_memory': 'keyword'})
        self.profile.set_sheet(written())
        self.profile.mark_introduced()
        self.controller = Controller(self.temp.name, self.profile, bridge=DeedBridge(), client_factory=Moody)
        self.controller._set(mode='player2')
        self.controller.chance = lambda: 0.99
        self.controller.last_life = float('inf')

    def tearDown(self):
        for pool in (self.controller.executor, self.controller.early_executor, self.controller.health_executor,
                     self.controller.memory_executor, self.controller.life_executor):
            pool.shutdown(wait=True, cancel_futures=True)
        self.controller.close_memory()
        self.temp.cleanup()

    def say(self, line, attempt='ask', landed='unmoved'):
        Moody.attempt, Moody.landed = attempt, landed
        self.controller._chat(line)
        deadline = time.monotonic() + 5
        while self.controller.pending and time.monotonic() < deadline:
            self.controller._finish()
            time.sleep(0.01)
        return self.profile.snapshot()

    def insult(self):
        return self.say(INSULT, attempt='pressure', landed='stung')

    def test_three_ordinary_lines_later_they_are_still_told_of_it(self):
        self.insult()
        for line in ('Which way?', 'And the docks?', 'Hand me that medpac.'):
            self.say(line)
        self.assertEqual(Moody.sent[0], '')
        self.assertIn('what they said 3 exchanges ago: "You are dead weight."', Moody.sent[3])
        self.assertEqual(self.controller.snapshot()['profile']['still_sore'], dict(about=INSULT, ago=4))
        self.say('One more.')
        self.assertIsNone(self.controller.snapshot()['profile']['still_sore'])           # and then it has faded
        self.assertNotIn('still_sore', json.loads(self.profile.path.read_text(encoding='utf-8')))   # worked out, not saved

    def test_the_old_hurt_speaking_costs_the_player_nothing_more(self):
        hurt = BOND_START['regard'] + REGARD_STEP['stung']
        self.assertEqual(self.insult()['bond']['regard'], hurt)
        data = self.say('Which way?', attempt='ask', landed='stung')              # an ordinary question, and yet "stung"
        self.assertEqual(data['bond']['regard'], hurt)
        self.assertEqual(data['inner'][-1], dict(about='Which way?', thought='', landed='unmoved', carried=True))
        data = self.say('How much water is left?', attempt='ask', landed='uneasy')
        self.assertEqual((data['bond']['regard'], data['inner'][-1].get('carried')), (hurt, True))
        self.assertEqual(lingering(data['inner']), dict(about=INSULT, ago=3))    # still the insult, three exchanges old

    def test_a_second_real_attack_while_they_are_sore_counts_and_starts_it_again(self):
        self.insult()
        data = self.say('And you are a coward.', attempt='pressure', landed='stung')
        self.assertEqual(data['bond']['regard'], BOND_START['regard'] + 2 * REGARD_STEP['stung'])
        self.assertEqual(lingering(data['inner']), dict(about='And you are a coward.', ago=1))

    def test_an_apology_that_lands_eases_it_and_the_next_line_comes_in_plain(self):
        self.insult()
        data = self.say('That was unfair of me. I am sorry.', attempt='social', landed='warmed')
        self.assertIsNone(lingering(data['inner']))
        self.assertEqual(data['bond']['regard'], BOND_START['regard'] + REGARD_STEP['stung'] + REGARD_STEP['warmed'])
        self.say('Shall we go?')
        self.assertEqual(Moody.sent[-1], '')

    def test_when_they_are_not_sore_an_uneasy_line_counts_as_it_always_did(self):
        data = self.say('I do not like the look of this.', attempt='tell', landed='uneasy')
        self.assertEqual((data['bond']['regard'], data['inner'][-1].get('carried')), (BOND_START['regard'] + REGARD_STEP['uneasy'], None))

    def test_read_by_the_word_rules_the_old_hurt_still_costs_nothing_more(self):
        self.profile.configure({'reads_you': 'words'})
        hurt = self.say(INSULT, landed='stung')['bond']['regard']
        data = self.say('Which way?', landed='stung')
        self.assertEqual((data['bond']['regard'], data['inner'][-1].get('carried')), (hurt, True))


if __name__ == '__main__':
    unittest.main()
