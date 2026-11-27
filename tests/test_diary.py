"""A journal you can read (approved idea 6): they write entries in their own time, and the player reads them on the
game's conversation screen (diary.py, talk.journal_exchange, Controller._maybe_diary and _show_journal)."""
from concurrent.futures import Future
from pathlib import Path
import json
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from kotor_player2 import diary  # noqa: E402
from kotor_player2 import talk  # noqa: E402
from kotor_player2.budget import BACKGROUND  # noqa: E402
from kotor_player2.profile import ProfileStore  # noqa: E402
from test_character_sheet import sheet  # noqa: E402

ENTRY = ('Taris was louder than I expected. Korvan froze when the droid turned and I said nothing about it. '
         'Our partner did not leave the wounded man behind, which I keep turning over.')


class Rules(unittest.TestCase):
    def test_an_entry_is_due_after_enough_has_happened_and_some_time_has_passed(self):
        self.assertFalse(diary.due(diary.EVENTS_DUE, diary.SECONDS_DUE - 1, False))
        self.assertFalse(diary.due(diary.EVENTS_DUE - 1, diary.SECONDS_DUE * 3, False))
        self.assertTrue(diary.due(diary.EVENTS_DUE, diary.SECONDS_DUE, False))

    def test_coming_aboard_ends_a_stretch_sooner(self):
        self.assertTrue(diary.due(diary.ABOARD_EVENTS_DUE, diary.ABOARD_SECONDS_DUE, True))
        self.assertFalse(diary.due(diary.ABOARD_EVENTS_DUE, diary.ABOARD_SECONDS_DUE - 1, True))
        self.assertFalse(diary.due(diary.ABOARD_EVENTS_DUE - 1, diary.ABOARD_SECONDS_DUE, True))

    def test_an_entry_is_checked_and_kept_to_whole_sentences(self):
        got = diary.check_entry(dict(title=' "After the cantina." ', entry=ENTRY))
        self.assertEqual(got['title'], 'After the cantina')
        self.assertEqual(got['entry'], ENTRY)
        long = ' '.join(['I watched the street from the window again tonight.'] * 14)
        cut = diary.check_entry(dict(title='Long night', entry=long))['entry']
        self.assertLessEqual(len(cut), diary.ENTRY_LENGTH)
        self.assertTrue(cut.endswith('.'))
        for bad in (dict(title='x', entry=ENTRY), dict(title='Short', entry='Too short.'), dict(entry=ENTRY), 'text'):
            with self.assertRaises(ValueError):
                diary.check_entry(bad)

    def test_the_request_holds_what_happened_what_was_said_and_the_rule_for_the_secret(self):
        messages = diary.entry_messages('WHO YOU ARE\nDessa.', ['A fight with two droids.'], 'Host: Well fought.', 'Host',
                                        ['Korvan'], last='Yesterday I wrote about Telos.')
        self.assertIn('write nothing of your secret unless you would tell it', messages[0]['content'])
        self.assertIn('Korvan', messages[0]['content'])
        self.assertIn('- A fight with two droids.', messages[1]['content'])
        self.assertIn('Host: Well fought.', messages[1]['content'])
        self.assertIn('Yesterday I wrote about Telos.', messages[1]['content'])

    def test_their_own_voice_is_said_beside_the_request(self):
        # Seen 2026-11-22 on gpt-oss-120b: a "Quick and dry" character's second entry ran long and even.
        messages = diary.entry_messages('WHO YOU ARE\nDessa.', ['A fight.'], '', 'Host', voice='Quick and dry.')
        self.assertIn('HOW YOU TALK: Quick and dry. You write the way you talk', messages[0]['content'])
        self.assertNotIn('the way you talk', diary.entry_messages('Dessa.', ['A fight.'], '', 'Host')[0]['content'])

    def test_how_their_talk_runs_is_settled_before_the_entry_and_the_room_is_said(self):
        # Seen 2026-11-23 on gpt-oss-120b: a quick, dry talker and a rambler wrote the same smooth prose, and the
        # rambler's one long sentence ran off the page.
        self.assertEqual(list(diary.ENTRY_SCHEMA['properties'])[0], 'rhythm')
        self.assertIn('rhythm', diary.ENTRY_SCHEMA['required'])
        messages = diary.entry_messages('Dessa.', ['A fight.'], '', 'Host', voice='Quick and dry.')
        self.assertIn('never more than about %d words' % diary.ENTRY_WORDS, messages[0]['content'])
        self.assertNotIn('two to five sentences', messages[0]['content'])
        self.assertLess(diary.ENTRY_WORDS * 6, diary.ENTRY_LENGTH)
        got = diary.check_entry(dict(rhythm='Short, dry.', title='Droids', entry=ENTRY))
        self.assertEqual(set(got), {'title', 'entry'})

    def test_one_long_winding_sentence_is_ended_at_its_last_clause(self):
        clause = 'and the road, my friend, had its own opinion of the matter as it always does'
        long = '; '.join([clause] * 8) + '.'
        cut = diary.check_entry(dict(title='The road', entry=long))['entry']
        self.assertLessEqual(len(cut), diary.ENTRY_LENGTH)
        self.assertTrue(cut.endswith('does.'), cut[-40:])

    def test_long_entry_never_clips_inside_open_quotes(self):
        lead = ('We set out along the upper walkway after dawn; two patrol droids barred the bend until we brought '
                'them down; Korvan steadied his breathing beside the rail, and I kept my own counsel as an archivist '
                'must when the corridor grows narrow. ') * 2
        text = lead + 'Host looked back across the landing and called out, "We leave nobody behind. Not here, not ever."'
        self.assertGreater(len(text), diary.ENTRY_LENGTH)
        cut = diary.check_entry(dict(title='Upper walkway', entry=text))['entry']
        self.assertLessEqual(len(cut), diary.ENTRY_LENGTH)
        self.assertEqual(cut.count('"') % 2, 0, cut)
        self.assertNotIn('We leave nobody behind.', cut)

        # Fallback ellipsis trim when only an unclosed quote is open near limit.
        one = ('We crossed the long concourse while Host spoke softly, "' + ('word ' * 110)).strip() + '."'
        cut_ellipsis = diary.whole_sentences(one, diary.ENTRY_LENGTH)
        self.assertLessEqual(len(cut_ellipsis), diary.ENTRY_LENGTH)
        self.assertEqual(cut_ellipsis.count('"') % 2, 0, cut_ellipsis)

        # Long run-on sentence with coordinating conjunction after limit // 2 ends cleanly with '.' instead of '...'.
        run_on = ('Ah, the Upper City cantina, where holo-lights flickered over stale ale, ' * 7
                  + 'we crossed the back room quickly, and then Host asked whether Korvan could be trusted after all.')
        self.assertGreater(len(run_on), diary.ENTRY_LENGTH)
        cut_conj = diary.check_entry(dict(title='Run on', entry=run_on))['entry']
        self.assertLessEqual(len(cut_conj), diary.ENTRY_LENGTH)
        self.assertTrue(cut_conj.endswith('.'), cut_conj)
        self.assertFalse(cut_conj.endswith('...'), cut_conj)
        self.assertEqual(cut_conj.count('"') % 2, 0, cut_conj)

    def test_what_was_said_leaves_out_notes_in_brackets(self):
        history = [dict(role='user', content='[Nobody had spoken to you.]'), dict(role='user', content='Ready?'),
                   dict(role='assistant', content='Always.')]
        self.assertEqual(diary.said_lines(history, 'Dessa', 'Host'), 'Host: Ready?\nDessa: Always.')

    def test_writing_an_entry_is_background(self):
        self.assertIn('companion_diary', BACKGROUND)


def store_in(folder):
    store = ProfileStore(Path(folder) / 'profile.json')
    store.set_sheet(sheet('Dessa'))
    store.mark_introduced()
    return store


class Kept(unittest.TestCase):
    def test_entries_are_numbered_kept_with_the_newest_and_read_up_to_the_newest(self):
        with tempfile.TemporaryDirectory() as folder:
            store = store_in(folder)
            for i in range(diary.ENTRIES_KEPT + 2):
                store.add_diary('Day ' + str(i), ENTRY, 'Taris', upto=10 + i)
            data = store.snapshot()
            self.assertEqual(len(data['diary']), diary.ENTRIES_KEPT)
            self.assertEqual(data['diary'][-1]['n'], diary.ENTRIES_KEPT + 2)
            self.assertEqual(data['diary_mark'], 10 + diary.ENTRIES_KEPT + 1)
            self.assertEqual(store.read_diary(), diary.ENTRIES_KEPT + 2)
            self.assertEqual(store.read_diary(), 0)
            store.add_diary('Late', ENTRY, upto=3)                  # an older mark never moves it back
            self.assertEqual(store.snapshot()['diary_mark'], 10 + diary.ENTRIES_KEPT + 1)
            with self.assertRaises(ValueError):
                store.add_diary('', ENTRY)

    def test_a_profile_saved_before_the_journal_has_an_empty_one(self):
        with tempfile.TemporaryDirectory() as folder:
            store = store_in(folder)
            data = json.loads(store.path.read_text(encoding='utf-8'))
            for key in ('diary', 'diary_count', 'diary_read', 'diary_mark'):
                data.pop(key, None)
            store.path.write_text(json.dumps(data), encoding='utf-8')
            again = ProfileStore(store.path).snapshot()
            self.assertEqual((again['diary'], again['diary_count'], again['diary_read'], again['diary_mark']), ([], 0, 0, 0))


def option(label):
    return dict(label=label, line=label + '.', attempt='none', hard='easy')


class Screen(unittest.TestCase):
    def test_a_row_for_the_journal_only_once_there_is_an_entry_and_every_row_stays_in_sight(self):
        options = [option('One'), option('Two'), option('Three'), option('Four')]
        spec, rows = talk.exchange('Hello.', options, give=True)
        self.assertNotIn('journal', [r['kind'] for r in rows])
        spec, rows = talk.exchange('Hello.', options, give=True, journal=True)
        self.assertLessEqual(len(rows), talk.ROWS)
        labels = [o['label'] for o in spec['options']]
        self.assertIn(talk.JOURNAL_NEW, labels)
        self.assertEqual(rows[labels.index(talk.JOURNAL_NEW)], dict(kind='journal', page=0, opened=True))
        self.assertEqual(rows[-1]['kind'], 'leave')
        spec, _ = talk.exchange('Hello.', options, journal=False)
        self.assertIn(talk.JOURNAL, [o['label'] for o in spec['options']])

    def test_entries_are_read_newest_first_one_to_a_screen(self):
        entries = [dict(n=1, title='First', entry='The first entry, a sentence long.', place='Taris'),
                   dict(n=2, title='Second', entry='The second entry, also a sentence.', place=''),
                   dict(n=3, title='Third', entry='The third entry, the newest one.', place='Ebon Hawk')]
        spec, rows = talk.journal_exchange('Dessa', entries)
        self.assertEqual(spec['line'], "(Dessa's journal, entry 3, Ebon Hawk: Third.) The third entry, the newest one.")
        self.assertEqual([r['kind'] for r in rows], ['journal', 'back', 'leave'])
        self.assertEqual(rows[0]['page'], 1)
        spec, rows = talk.journal_exchange('Dessa', entries, 1)
        self.assertIn('entry 2: Second.', spec['line'])
        self.assertEqual([(r['kind'], r.get('page')) for r in rows], [('journal', 2), ('journal', 0), ('back', None), ('leave', None)])
        spec, rows = talk.journal_exchange('Dessa', entries, 2)
        self.assertEqual([r['kind'] for r in rows], ['journal', 'back', 'leave'])
        self.assertEqual(rows[0]['page'], 1)
        spec, rows = talk.journal_exchange('Dessa', entries, 99)      # out of range: the newest
        self.assertIn('entry 3', spec['line'])
        spec, rows = talk.journal_exchange('Dessa', [])
        self.assertEqual(spec['line'], '(Dessa has written nothing yet.)')
        self.assertEqual([r['kind'] for r in rows], ['back', 'leave'])


class Record:
    def __init__(self, entries):
        self.entries = entries
        self.appended = []

    def select(self, kinds=None, limit=50, **_):
        rows = [e for e in reversed(self.entries) if kinds is None or e['kind'] in kinds]
        return rows[:limit]

    def append(self, kind, text, **more):
        self.appended.append((kind, text, more))


class Now:
    def submit(self, fn, *args, **kw):
        f = Future()
        try:
            f.set_result(fn(*args, **kw))
        except Exception as error:
            f.set_exception(error)
        return f


class Client:
    def __init__(self):
        self.asked = []

    def write_diary(self, profile, happened, said='', partner='', others=(), last=''):
        self.asked.append(dict(happened=list(happened), said=said, partner=partner, others=list(others), last=last))
        return dict(title='After the droids', entry=ENTRY)


class Bridge:
    guest = None
    last_place = dict(areaName='Upper City South')

    def __init__(self):
        self.opened = []

    def player_stats(self):
        return {}

    def talk_open(self, word):
        self.opened.append(word)
        return dict(opened=len(self.opened))


class TheController(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)

    def make(self, entries, module='tar_m02aa'):
        from kotor_player2.company import Company
        from kotor_player2.controller import Controller
        store = store_in(self.folder.name)
        store.data['game_client_id'] = 'x'
        company = Company(clock=lambda: 0.0)
        company.join('Dessa')
        company.join('Korvan')
        c = Controller.__new__(Controller)
        client = Client()
        c.profile, c.company, c.client_factory = store, company, lambda key: client
        c.life_executor = Now()
        c.state = dict(mode='player2', context=dict(module=module, leader=dict(name='Host')))
        c.epoch = 0
        c.diary_pending = c.diary_last = None
        c.bridge = Bridge()
        record = Record(entries)
        c._memory = lambda: record
        c.said = []
        c._set = lambda **kw: c.said.append(kw.get('last_action'))
        context = dict(connected=True, actions_allowed=True, module=module, leader=dict(name='Host'))
        return c, client, record, context

    def events(self, n, start=1):
        return [dict(id=start + i, kind='fight', text='Fight ' + str(start + i) + '.') for i in range(n)]

    def test_when_enough_has_happened_they_write_and_it_is_kept(self):
        c, client, record, context = self.make(self.events(diary.EVENTS_DUE))
        c._maybe_diary(context, 100.0)                          # their first look: time counts from now
        self.assertIsNone(c.diary_pending)
        c._maybe_diary(context, 100.0 + diary.SECONDS_DUE)
        self.assertIsNotNone(c.diary_pending)
        asked = client.asked[-1]
        self.assertEqual(asked['happened'], ['Fight ' + str(i) + '.' for i in range(1, diary.EVENTS_DUE + 1)])  # oldest first
        self.assertEqual((asked['partner'], asked['others']), ('Host', ['Korvan']))
        c._maybe_diary(context, 100.0 + diary.SECONDS_DUE + 1)
        data = c.profile.snapshot()
        self.assertEqual(data['diary'][-1]['title'], 'After the droids')
        self.assertEqual(data['diary'][-1]['place'], 'Upper City South')
        self.assertEqual(data['diary_mark'], diary.EVENTS_DUE)
        # What the entry covered is not written about again; the next waits for more and for time.
        record.entries += self.events(diary.EVENTS_DUE, start=diary.EVENTS_DUE + 1)
        c._maybe_diary(context, 100.0 + diary.SECONDS_DUE + 60)
        self.assertIsNone(c.diary_pending)
        c._maybe_diary(context, 100.0 + 2 * diary.SECONDS_DUE + 2)
        self.assertEqual(client.asked[-1]['happened'][0], 'Fight ' + str(diary.EVENTS_DUE + 1) + '.')
        self.assertEqual(client.asked[-1]['last'], ENTRY)

    def test_coming_aboard_with_something_behind_them_is_written_sooner(self):
        entries = self.events(1) + [dict(id=2, kind='arrival', text='Arrived at the Ebon Hawk.')]
        c, client, _, context = self.make(entries, module='ebo_m12aa')
        c._maybe_diary(context, 100.0)
        c._maybe_diary(context, 100.0 + diary.ABOARD_SECONDS_DUE)
        self.assertEqual(len(client.asked), 1)

    def test_with_their_life_between_conversations_off_or_before_meeting_nothing_is_written(self):
        c, client, _, context = self.make(self.events(10))
        c.profile.configure({'background': False})
        c._maybe_diary(context, 100.0)
        c._maybe_diary(context, 100.0 + diary.SECONDS_DUE)
        self.assertEqual(client.asked, [])
        c.profile.configure({'background': True})
        c.profile.data['introduced'] = False
        c._maybe_diary(context, 100.0 + 2 * diary.SECONDS_DUE)
        self.assertEqual(client.asked, [])

    def test_an_entry_finished_after_the_game_moved_elsewhere_is_not_kept(self):
        c, client, _, context = self.make(self.events(diary.EVENTS_DUE))
        c._maybe_diary(context, 100.0)
        c._maybe_diary(context, 100.0 + diary.SECONDS_DUE)
        c.epoch += 1
        c._maybe_diary(context, 100.0 + diary.SECONDS_DUE + 1)
        self.assertEqual(c.profile.snapshot()['diary'], [])

    def test_reading_what_is_new_is_known_to_them_once(self):
        c, _, record, _ = self.make([])
        c.profile.add_diary('After the droids', ENTRY, 'Taris', 3)
        self.assertTrue(c._journal_row())
        self.assertTrue(c._show_journal(0, opened=True))
        self.assertEqual(c.talk['rows'][-2:], [dict(kind='back'), dict(kind='leave')])
        self.assertEqual([a[0] for a in record.appended], ['noted'])
        self.assertIn('Host read your journal', record.appended[0][1])
        self.assertFalse(c._journal_row())
        c._show_journal(0, opened=True)
        self.assertEqual(len(record.appended), 1)                # nothing new was read
        c.profile.data['diary'] = []
        self.assertIsNone(c._journal_row())


if __name__ == '__main__':
    unittest.main()
