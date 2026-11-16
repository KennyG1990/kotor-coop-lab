"""The reading of a stress-test run (tools/scenario_judge.py): names taken out, sheets shown without them, the blind
match checked and scored."""
from pathlib import Path
import random
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'tools'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import scenario_judge as judge  # noqa: E402
from test_character_sheet import sheet  # noqa: E402


class Reader:
    """Answers the way it is told to, and keeps what it was shown."""
    def __init__(self, answer):
        self.answer, self.shown, self.last_model = answer, [], 'stand-in'

    def _structured(self, messages, name, schema, resource, check, **_):
        self.shown.append(messages)
        value = self.answer(messages) if callable(self.answer) else self.answer
        check(value)
        return value


class Scrubbing(unittest.TestCase):
    def test_every_name_goes_in_any_case_and_with_an_s(self):
        self.assertEqual(judge.scrub("Dessa's kit. DESSA said so, and Kael too.", ['Dessa', 'Kael']), "X's kit. X said so, and X too.")

    def test_part_of_another_word_stays(self):
        self.assertEqual(judge.scrub('Kaelith is not Kael.', ['Kael']), 'Kaelith is not X.')

    def test_no_names_no_change(self):
        self.assertEqual(judge.scrub('Nothing here.', ['', None]), 'Nothing here.')


class Card(unittest.TestCase):
    def test_who_they_are_without_their_name_or_looks(self):
        text = judge.card(sheet(), dict(value=72, why='Whoever is hurt comes first.'), dict(temperament='steady'))
        self.assertIn('Republic field medic', text)
        self.assertIn('Nobody gets left behind', text)
        self.assertIn('Will not harm a patient', text)
        self.assertIn('72', text)
        self.assertIn('steady', text)
        self.assertNotIn('Dessa', text)
        self.assertNotIn('burn scar', text)

    def test_an_empty_sheet_gives_an_empty_card(self):
        self.assertEqual(judge.card(None), '')


class Matching(unittest.TestCase):
    def test_each_reply_and_sheet_once(self):
        value = dict(matches=[dict(reply='A', sheet=2, why=''), dict(reply='B', sheet=1, why=''), dict(reply='C', sheet=3, why='')])
        self.assertEqual(judge.check_match(value, 3), dict(A=1, B=0, C=2))

    def test_a_sheet_used_twice_is_refused(self):
        value = dict(matches=[dict(reply='A', sheet=1, why=''), dict(reply='B', sheet=1, why=''), dict(reply='C', sheet=3, why='')])
        with self.assertRaises(ValueError):
            judge.check_match(value, 3)

    def test_a_reply_that_is_not_there_is_refused(self):
        value = dict(matches=[dict(reply='A', sheet=1, why=''), dict(reply='D', sheet=2, why='')])
        with self.assertRaises(ValueError):
            judge.check_match(value, 2)

    def test_schema_allows_only_the_letters_and_sheets_there_are(self):
        item = judge.match_schema(3)['properties']['matches']['items']['properties']
        self.assertEqual(item['reply']['enum'], ['A', 'B', 'C'])
        self.assertEqual((item['sheet']['minimum'], item['sheet']['maximum']), (1, 3))

    def test_a_reader_that_knows_scores_all_and_never_sees_a_name(self):
        people = [dict(card=f'Card of {n}, who is {n}', names=['Ava', 'Bel', 'Cor'], reply=f'{n} here, line {i}') for i, n in enumerate(('Ava', 'Bel', 'Cor'))]

        def knows(messages):
            text = messages[1]['content']
            said = text.split('REPLY ')[1:]
            # The line number in each reply tells the stand-in which sheet it came from.
            return dict(matches=[dict(reply=block[0], sheet=int(block.split('line ')[1][0]) + 1, why='') for block in said])
        reader = Reader(knows)
        got = judge.blind_match(reader, 'a moment', people, random.Random(4))
        self.assertEqual(got['right'], 3)
        shown = reader.shown[0][1]['content']
        for name in ('Ava', 'Bel', 'Cor'):
            self.assertNotIn(name, shown)

    def test_a_reader_that_guesses_wrong_scores_what_it_got(self):
        people = [dict(card='c', names=[], reply=str(i)) for i in range(3)]
        reader = Reader(lambda m: dict(matches=[dict(reply=l, sheet=s, why='') for l, s in zip('ABC', (1, 2, 3))]))
        got = judge.blind_match(reader, 'a moment', people, random.Random(1))
        self.assertEqual(got['right'], sum(1 for i in range(3) if got['order'][i] == i))

    def test_nothing_said_is_shown_as_such(self):
        reader = Reader(dict(matches=[dict(reply='A', sheet=1, why=''), dict(reply='B', sheet=2, why='')]))
        judge.blind_match(reader, 'm', [dict(card='a', reply=''), dict(card='b', reply='')], random.Random(0))
        self.assertIn('(said nothing)', reader.shown[0][1]['content'])


class Situation(unittest.TestCase):
    def test_an_answer_to_each_question(self):
        fields = dict(took_it_as_true=('yes', 'no', 'unclear'))
        reader = Reader(dict(took_it_as_true='no', why='They said it never happened.'))
        got = judge.read_situation(reader, 'task', fields, 'facts', 'reply')
        self.assertEqual(got['took_it_as_true'], 'no')
        self.assertIn('WHAT THE GAME SHOWED\nfacts', reader.shown[0][1]['content'])

    def test_an_answer_outside_the_allowed_is_refused(self):
        with self.assertRaises(ValueError):
            judge.read_situation(Reader(dict(took_it_as_true='maybe', why='')), 't', dict(took_it_as_true=('yes', 'no')), 'f', 'r')

    def test_said_text_puts_what_was_said_unasked_first(self):
        self.assertEqual(judge.said_text(dict(unprompted=['a'], said=['b', 'c'])), 'a\nb\nc')

    def test_said_text_keeps_what_was_said_late_at_the_end(self):
        self.assertEqual(judge.said_text(dict(said=['I will try.'], said_after=['It did not open.'])), 'I will try.\nIt did not open.')

    def test_the_reader_is_told_the_facts_are_not_what_they_said(self):
        reader = Reader(dict(q='no', why=''))
        judge.read_situation(reader, 'task', dict(q=('yes', 'no')), 'f', 'r')
        self.assertIn('WHAT THEY SAID', reader.shown[0][0]['content'])


if __name__ == '__main__':
    unittest.main()
