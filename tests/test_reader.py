"""The reader: the shape of a reading, and the search plan made from one. No word lists decide a meaning."""
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import journey  # noqa: E402
import reader_lines  # noqa: E402
from test_character_sheet import GAME_ID, temp_dir  # noqa: E402

from kotor_player2 import reader  # noqa: E402
from kotor_player2.player2 import Player2Client  # noqa: E402
from kotor_player2.reader import (ATTEMPTS, HAPPENED, READING_SCHEMA, check_reading, name_words, plan_from_reading,  # noqa: E402
                                  reading_messages, same_place, telling_words)
from kotor_player2.recall import plan_from_words, recall, search  # noqa: E402
from kotor_player2.record import Record  # noqa: E402


def a_reading(**changes):
    value = dict(reading='The partner asks what they did on Tatooine.', attempt='ask', wants='an account of Tatooine',
                 clear='clear', readings=[], needs_memory=True, search=['what they did on Tatooine'], people=[],
                 places=['Tatooine'], happened='not_said', hours_ago=None)
    value.update(changes)
    return value


class TheShapeOfAReading(unittest.TestCase):
    def test_a_good_reading_passes_and_is_tidied(self):
        got = check_reading(a_reading(reading='  The partner asks\n what they did.  ', people=['Marek Vossen', '', 7]))
        self.assertEqual(got['reading'], 'The partner asks what they did.')
        self.assertEqual(got['people'], ['Marek Vossen'])
        self.assertEqual(set(got), set(READING_SCHEMA['required']))

    def test_a_reading_that_needs_no_memory_carries_no_search(self):
        got = check_reading(a_reading(needs_memory=False, happened='hours_ago', hours_ago=3))
        self.assertEqual((got['search'], got['people'], got['places'], got['happened'], got['hours_ago']),
                         ([], [], [], 'not_said', None))

    def test_hours_ago_without_a_number_is_no_time_at_all(self):
        self.assertEqual(check_reading(a_reading(happened='hours_ago', hours_ago=None))['happened'], 'not_said')
        self.assertEqual(check_reading(a_reading(happened='hours_ago', hours_ago=-2))['happened'], 'not_said')
        got = check_reading(a_reading(happened='hours_ago', hours_ago=3))
        self.assertEqual((got['happened'], got['hours_ago']), ('hours_ago', 3.0))
        self.assertIsNone(check_reading(a_reading(happened='start_of_journey', hours_ago=5))['hours_ago'])

    def test_a_broken_reading_is_refused(self):
        for broken in (None, 'ask', {}, a_reading(attempt='bribe'), a_reading(clear='maybe'), a_reading(needs_memory='yes'),
                       a_reading(happened='yesterday'), a_reading(search='Tatooine'), a_reading(reading=None)):
            with self.assertRaises(ValueError):
                check_reading(broken)

    def test_the_schema_allows_exactly_what_the_check_accepts(self):
        self.assertEqual(tuple(READING_SCHEMA['properties']['attempt']['enum']), ATTEMPTS)
        self.assertEqual(tuple(READING_SCHEMA['properties']['happened']['enum']), HAPPENED)
        self.assertFalse(READING_SCHEMA['additionalProperties'])


class TheRequest(unittest.TestCase):
    def test_it_gives_the_situation_and_the_turns_before_and_no_character_sheet(self):
        system, user = reading_messages('Dessa', 'how did that end again?', place='Ahto West on Manaan', hours=30.2,
                                        places=['Taris', 'Kashyyyk'], recent=[('Partner', 'Remember Krossk?'), ('Dessa', 'Hard to forget.')])
        self.assertIn('You do not answer it', system['content'])
        self.assertIn('needs_memory', system['content'])
        self.assertIn('(a place, not a person): Ahto West on Manaan', user['content'])
        self.assertIn('about 30 hours', user['content'])
        self.assertIn('PLACES THEY HAVE BEEN: Taris, Kashyyyk', user['content'])
        self.assertIn('Partner: Remember Krossk?\nDessa: Hard to forget.', user['content'])
        self.assertTrue(user['content'].endswith('Partner: how did that end again?'))
        # A short call, not the long roleplay prompt (3200 until two judgements were added: said in play, and how much
        # is asked; 3400 until a live run read an order backed by a threat as a plain order, and a yes or no of its
        # own was asked for the threat; 3600 until gpt-oss-120b read a thanks, a request and a typed narrator's note
        # that took a past event for granted as no claim, and its reading set down what they said happened as fact,
        # 2026-11-22).
        self.assertLess(len(system['content']), 3900)

    def test_no_list_of_names_or_phrases_is_kept_in_the_reader(self):
        source = Path(reader.__file__).read_text(encoding='utf-8').lower()
        for word in ('tatooine', 'korriban', 'alderaan', 'hours? ago', 'stop =', 're.search', 're.findall'):
            self.assertNotIn(word, source)

    def test_it_is_asked_as_this_game_under_its_own_feature_key(self):
        sent = []
        client = Player2Client(GAME_ID)
        client._structured = lambda messages, name, schema, resource, check, **kw: sent.append((name, schema, resource, kw)) or check(a_reading())
        got = client.read_line('Dessa', 'What did we do on Tatooine?', places=['Tatooine'])
        self.assertEqual(got['places'], ['Tatooine'])
        self.assertEqual(sent[0][:3], ('companion_reading', READING_SCHEMA, 'companion-reader'))
        self.assertLessEqual(sent[0][3]['temperature'], 0.3)


class ThePlanFromAReading(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = temp_dir()
        cls.record = Record(Path(cls.temp.name) / 'journey.record.sqlite')
        cls.ids, cls.now = journey.build(cls.record)

    @classmethod
    def tearDownClass(cls):
        cls.record.close()
        cls.temp.cleanup()

    def plan(self, line='x', **changes):
        return plan_from_reading(self.record, check_reading(a_reading(**changes)), line, self.now)

    def test_a_person_the_record_has_never_heard_of_is_a_stranger(self):
        plan = self.plan(people=['Marek Vossen', 'Mission Vao'], places=[])
        self.assertEqual(plan['strangers'], ['Mission Vao'])   # Marek was met; nothing was ever seen or said of the other
        # It is said even when the line itself needs no memory: the question may take knowing them for granted.
        self.assertEqual(self.plan(people=['Mission Vao'], places=[], needs_memory=False)['strangers'], ['Mission Vao'])
        self.assertEqual(self.plan(people=[], places=[])['strangers'], [])

    def test_a_line_only_about_strangers_looks_for_their_names_and_nothing_like_them(self):
        # Seen 2026-11-23 in the stage-4 set on gpt-oss-120b: "You still owe Jassa Vell for the medpacs" brought back the
        # medpac given away, and "Remember Chuundar?" a line that held "remember".
        line = 'Remember when Jassa Vell gave you medpacs?'
        plan = self.plan(line, people=['Jassa Vell'], places=[], search=['medpacs given'])
        self.assertEqual((plan['strangers'], plan['queries']), (['Jassa Vell'], []))
        self.assertEqual(plan['terms'], ['jassa', 'vell'])
        self.assertEqual(search(self.record, plan, self.now)['entries'], [])
        # One person in it the record knows: everything is looked for as before.
        both = self.plan(line, people=['Jassa Vell', 'Marek Vossen'], places=[], search=['medpacs given'])
        self.assertTrue(both['queries'])
        self.assertGreater(len(both['terms']), 4)                     # the line's own words too, not only the names

    def test_a_world_they_went_to_narrows_the_search_to_it(self):
        plan = self.plan(places=['tatooine'])
        self.assertEqual((plan['planet'], plan['abstain'], plan['unknown']), ('Tatooine', False, []))
        self.assertEqual(self.plan(places=['Endar Spire'])['planet'], 'the Endar Spire')
        found = search(self.record, plan, self.now)
        self.assertEqual(found['scope'], 'Tatooine')
        self.assertTrue(found['entries'] and all(e['planet'] == 'Tatooine' for e in found['entries']))

    def test_a_place_the_record_has_never_heard_of_means_nothing_to_say(self):
        plan = self.plan(places=['Felucia'], search=['what happened on Felucia'])
        self.assertEqual((plan['abstain'], plan['unknown']), (True, ['Felucia']))
        self.assertEqual(search(self.record, plan, self.now), dict(entries=[], unknown=['Felucia'], scope='a place this journey has not been'))

    def test_a_place_only_spoken_of_becomes_a_name_to_look_for(self):
        plan = self.plan(places=['Telos'], search=['a promise about Telos'])
        self.assertEqual((plan['planet'], plan['abstain'], plan['unknown'], plan['terms'][0]), (None, False, [], 'telos'))
        self.assertIn(self.ids['promise'], [e['id'] for e in search(self.record, plan, self.now)['entries']])

    def test_people_are_looked_for_by_name(self):
        plan = self.plan(places=[], people=['Marek Vossen'], search=['who Marek Vossen was'])
        self.assertEqual(plan['terms'][:2], ['marek', 'vossen'])
        self.assertIn(self.ids['vossen'], [e['id'] for e in search(self.record, plan, self.now)['entries']])

    def test_time_comes_from_the_reading_not_from_patterns(self):
        self.assertFalse(self.plan(places=[])['timed'])
        start = self.plan(places=[], happened='start_of_journey')
        self.assertTrue(start['timed'] and start['played_to'] - start['played_from'] == 1800)
        self.assertIn(self.ids['rescue'], [e['id'] for e in search(self.record, start, self.now)['entries']])
        hours = self.plan(places=[], happened='hours_ago', hours_ago=3)
        self.assertLess(hours['played_from'], self.now - 3 * 3600)
        self.assertGreater(hours['played_to'], self.now - 3 * 3600)

    def test_a_line_that_needs_no_memory_recalls_nothing(self):
        plan = self.plan(needs_memory=False)
        self.assertTrue(plan['skip'])
        self.assertEqual(search(self.record, plan, self.now)['entries'], [])

    def test_what_is_searched_by_meaning_is_the_readings_own_words_and_the_line(self):
        plan = self.plan(line='the doc who fixed you up', places=[], search=['a surgeon treated a blaster burn'])
        self.assertEqual(plan['queries'], ['a surgeon treated a blaster burn', 'the doc who fixed you up'])
        self.assertEqual(self.plan(line='x', places=[], search=[])['queries'][0], 'The partner asks what they did on Tatooine.')

    def test_rare_words_are_looked_for_exactly_and_common_ones_are_not(self):
        plan = self.plan(line="who wouldn't budge on the price of the coil", places=[], search=['a trader refused to lower the price of a coil'])
        self.assertIn('coil', plan['terms'])
        # 'eyes' and 'your' are in more than one entry in a hundred of this record; the others are too short to tell anything
        self.assertEqual(telling_words(self.record, ['the you for eyes your']), [])
        self.assertEqual(telling_words(self.record, ['zzyzx']), [])           # in no entry at all: nothing to find
        self.assertIn(self.ids['vossen'], [e['id'] for e in search(self.record, plan, self.now)['entries']])

    def test_how_common_a_word_is_comes_from_the_record(self):
        self.assertEqual(self.record.entries_with_word('coil'), 1)
        self.assertGreater(self.record.entries_with_word('eyes'), 50)
        self.assertEqual(self.record.entries_with_word('not a word!'), 0)

    def test_two_worlds_named_do_not_narrow_to_either(self):
        plan = self.plan(places=['Taris', 'Manaan'])
        self.assertIsNone(plan['planet'])
        self.assertFalse(plan['abstain'])

    def test_place_and_name_matching(self):
        self.assertTrue(same_place('the Endar Spire', 'Endar Spire'))
        self.assertTrue(same_place('KASHYYYK', 'Kashyyyk'))
        self.assertFalse(same_place('Korriban', 'Kashyyyk'))
        self.assertFalse(same_place('', 'Taris'))
        self.assertEqual(name_words(['Old Henneth', "Ilsa Dorne's", 'Bo']), ['old', 'henneth', 'ilsa', "dorne's"])


class TheWordRulesAreUnchangedByTheSplit(unittest.TestCase):
    def test_recall_is_the_word_plan_carried_out(self):
        temp = temp_dir()
        record = Record(Path(temp.name) / 'j.sqlite')
        ids, now = journey.build(record)
        try:
            for question, _, _ in journey.QUESTIONS:
                self.assertEqual(recall(record, question, now), search(record, plan_from_words(record, question, now), now))
        finally:
            record.close()
            temp.cleanup()


class TheLines(unittest.TestCase):
    def test_every_line_is_labelled_with_what_the_test_bed_understands(self):
        self.assertGreaterEqual(len(reader_lines.LINES), 60)
        for item in reader_lines.LINES:
            self.assertIn(item['attempt'], ATTEMPTS[:-1] + (None,))
            self.assertIn(item['clear'], ('clear', 'vague'))
            answer = item['answer']
            self.assertTrue(answer in (None, 'quiet') or (isinstance(answer, str) and answer.startswith('world:'))
                            or all(key in [l[0] for l in journey.LANDMARKS] for key in answer), item['line'])


if __name__ == '__main__':
    unittest.main()
