"""A reply that says one of the companion's own last lines again, word for word, is asked for once more with that
line shown (Player2Client.decide and read_and_answer). Seen in hidden games, 2026-11-19, on gpt-oss-120b: having just
used a medpac on the player, a companion answered "I'm not a medic; get to the exit." again, as before it."""
import json
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_any_model import Line, reply  # noqa: E402
from test_character_sheet import GAME_ID, sheet  # noqa: E402
from test_reader import a_reading  # noqa: E402

from kotor_player2.player2 import Player2Client, repeated_line  # noqa: E402

BEFORE = 'I’m not a medic; get to the exit.'


def answer(words):
    return dict(reply=words, intent=dict(kind='keep', target_id=None, skill=None), build=None, remember=[])


def who(history):
    return dict(name='Dara', personality='', sheet=sheet(), history=history, memories=[], actual_build=None,
                build=dict(class_name='soldier', gender='female', skill_priority=[]))


HISTORY = [dict(role='user', content="I'm dying here, do something!"), dict(role='assistant', content=BEFORE),
           dict(role='user', content='Fine.'), dict(role='assistant', content='Okay.')]


class TheSameWordsAgain(unittest.TestCase):
    def test_the_same_words_with_other_punctuation_and_case_are_the_same_line(self):
        self.assertEqual(repeated_line("I'm not a medic, get to the exit", HISTORY), BEFORE)

    def test_other_words_are_not(self):
        self.assertIsNone(repeated_line("I'm not a medic, but I patched you up.", HISTORY))

    def test_a_short_line_said_again_is_not_a_repeat(self):
        self.assertIsNone(repeated_line('Okay.', HISTORY))

    def test_only_their_own_lines_count(self):
        self.assertIsNone(repeated_line("I'm dying here, do something!", HISTORY))

    def test_only_their_last_few_lines_count(self):
        old = [dict(role='assistant', content=BEFORE)] + [dict(role='assistant', content=f'Line number {n} of mine here.') for n in range(8)]
        self.assertIsNone(repeated_line(BEFORE, old))


class AskedOnceMore(unittest.TestCase):
    def decide(self, *answers):
        line = Line(*[reply(json.dumps(a)) for a in answers])
        got = Player2Client(GAME_ID, opener=line).decide(who(HISTORY), "I'm dying here, do something!", dict(module='end_m01aa'))
        return got, line.sent

    def test_a_repeat_is_asked_for_once_more_with_the_earlier_line_shown(self):
        got, sent = self.decide(answer(BEFORE), answer('You are patched up. Now move.'))
        self.assertEqual(got['reply'], 'You are patched up. Now move.')
        self.assertEqual(len(sent), 2)
        last = sent[1]['payload']['messages'][-1]['content']
        self.assertIn('the very words you said a little while ago: "' + BEFORE + '"', last)
        self.assertIn('you may hold to the same thing', last)
        self.assertTrue(last.endswith("I'm dying here, do something!"))
        self.assertNotIn('the very words', sent[0]['payload']['messages'][-1]['content'])

    def test_the_same_words_a_second_time_are_their_answer(self):
        got, sent = self.decide(answer(BEFORE), answer(BEFORE))
        self.assertEqual((got['reply'], len(sent)), (BEFORE, 2))

    def test_if_asking_again_fails_the_first_answer_stands(self):
        bad = reply('not json at all')
        line = Line(reply(json.dumps(answer(BEFORE))), bad, bad, bad)
        got = Player2Client(GAME_ID, opener=line).decide(who(HISTORY), "I'm dying here, do something!", dict(module='x'))
        self.assertEqual(got['reply'], BEFORE)

    def test_a_new_line_is_asked_for_once(self):
        got, sent = self.decide(answer('Hold still, I have a medpac.'))
        self.assertEqual((got['reply'], len(sent)), ('Hold still, I have a medpac.', 1))


class ReadAndAnsweredTogether(unittest.TestCase):
    def ask(self, words):
        line = Line(reply(json.dumps(dict(read=a_reading(reading='The partner asks for help.', attempt='direct', needs_memory=False,
                                                          places=[], people=[], search=[]), answer=answer(words)))))
        memory = dict(recent=[], recalled=[], unknown=[], places=[], unsearched=True)
        return Player2Client(GAME_ID, opener=line).read_and_answer(who(HISTORY), "I'm dying here, do something!",
                                                                   dict(module='x'), memory=memory)

    def test_a_repeat_is_left_for_the_usual_reply_which_asks_again(self):
        reading, got = self.ask(BEFORE)
        self.assertEqual(reading['attempt'], 'direct')
        self.assertIsNone(got)

    def test_a_new_answer_stands(self):
        _, got = self.ask('Hold still, I have a medpac.')
        self.assertEqual(got['reply'], 'Hold still, I have a medpac.')


if __name__ == '__main__':
    unittest.main()
