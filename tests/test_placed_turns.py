"""Where each exchange was said: kept with it, and a line from a place they have left is sent marked so.
Seen 2026-11-22 in the hidden-game explorer on Haiku: on Tatooine the companion said "the lab door is still there",
a door from Taris."""
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from kotor_player2.player2 import placed_turns  # noqa: E402
from kotor_player2.profile import ProfileStore  # noqa: E402
from test_character_sheet import sheet  # noqa: E402

TARIS = ('tar_m02ac', 'Upper City South on Taris')


class KeptWithWhereItWasSaid(unittest.TestCase):
    def store(self, folder):
        store = ProfileStore(Path(folder) / 'p.json')
        store.set_sheet(sheet())
        return store

    def test_the_place_is_kept_with_the_line_and_not_with_the_answer(self):
        with tempfile.TemporaryDirectory() as folder:
            store = self.store(folder)
            store.record_turn('Can you get that lab door open?', 'I can try.', [], where=TARIS)
            said, answered = store.snapshot()['history'][-2:]
            self.assertEqual((said['module'], said['place']), TARIS)
            self.assertEqual(set(answered), {'role', 'content'})

    def test_unknown_or_unreadable_places_keep_nothing(self):
        with tempfile.TemporaryDirectory() as folder:
            store = self.store(folder)
            for where in (None, (None, ''), ('', 'Taris'), 'tar_m02ac', ('a', 'b', 'c')):
                store.record_turn('Line.', 'Reply.', [], where=where)
                self.assertNotIn('module', store.snapshot()['history'][-2])

    def test_a_restart_keeps_where_each_line_was_said(self):
        with tempfile.TemporaryDirectory() as folder:
            self.store(folder).record_turn('Line.', 'Reply.', [], where=TARIS)
            again = ProfileStore(Path(folder) / 'p.json')
            self.assertEqual(again.snapshot()['history'][-2]['module'], 'tar_m02ac')


class SentMarkedWhenTheyHaveLeft(unittest.TestCase):
    HISTORY = [dict(role='user', content='Can you get that lab door open?', module='tar_m02ac', place='Upper City South on Taris'),
               dict(role='assistant', content='I can try.'),
               dict(role='user', content='What do you see?', module='tat_m17aa', place='Anchorhead on Tatooine'),
               dict(role='assistant', content='Dust.')]

    def test_a_line_from_where_they_no_longer_are_says_so(self):
        sent = placed_turns(self.HISTORY, 'tat_m17aa')
        self.assertEqual(sent[0]['content'], '[Said at Upper City South on Taris, which you have since left.] '
                                             'Can you get that lab door open?')
        self.assertEqual(sent[2]['content'], 'What do you see?')      # said here
        self.assertEqual(sent[1]['content'], 'I can try.')            # their own words go as they were

    def test_only_role_and_words_are_sent(self):
        for turn in placed_turns(self.HISTORY, 'tat_m17aa'):
            self.assertEqual(set(turn), {'role', 'content'})

    def test_with_no_place_now_or_none_kept_nothing_is_marked(self):
        old = [dict(role='user', content='Hello.'), dict(role='assistant', content='Hi.')]
        self.assertEqual([t['content'] for t in placed_turns(old, 'tat_m17aa')], ['Hello.', 'Hi.'])
        self.assertEqual([t['content'] for t in placed_turns(self.HISTORY, None)],
                         [t['content'] for t in self.HISTORY])


if __name__ == '__main__':
    unittest.main()
