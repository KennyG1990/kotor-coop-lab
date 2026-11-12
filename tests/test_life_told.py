"""Two of the owner's rulings on their autobiography (2026-11-12). Asked about a part of their life that is not
written yet, they put it off in character and that part is written next: nothing is improvised on the spot. And
the panel keeps a journal of their life that holds only what they have told the player, in their own words."""
import copy
import json
from pathlib import Path
import re
import sys
import time
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_any_model import Line, reply  # noqa: E402
from test_character_sheet import GAME_ID, Bridge, sheet, temp_dir  # noqa: E402
from test_life import BONES, CHAPTER, Scribe, who  # noqa: E402
from test_reader import a_reading  # noqa: E402

from kotor_player2 import life as lives  # noqa: E402
from kotor_player2.controller import Controller  # noqa: E402
from kotor_player2.persona import briefing  # noqa: E402
from kotor_player2.player2 import Player2Client, Player2Error  # noqa: E402
from kotor_player2.profile import TOLD_KEPT, TOLD_LENGTH, ProfileStore  # noqa: E402
from kotor_player2.reader import check_reading  # noqa: E402

PANEL = (Path(__file__).resolve().parents[1] / 'kotor_player2/ui.html').read_text(encoding='utf-8')
SCHOOL = 'How were you schooled, growing up?'
CLINIC = 'Tell me about the clinic on the east terrace.'
TOLD = 'We lived over the clinic. The stairs smelled of bacta, and Tavin and I slept in the store room.'


def begun(*written):
    """A profile whose life has its bones and these chapters."""
    return who(life=dict(copy.deepcopy(BONES), chapters={key: dict(CHAPTER) for key in written}, hidden=dict(sensitive=False, kind=None, signs=[])))


class WhatIsWrittenNext(unittest.TestCase):
    def test_in_order_unless_the_player_asked_about_one(self):
        profile = begun('born', 'parents')
        self.assertEqual(lives.unwritten(profile)[:2], ['kin', 'home'])
        self.assertEqual(lives.next_step(profile), 'kin')
        self.assertEqual(lives.next_step(profile, 'schooling'), 'schooling')
        self.assertEqual(lives.next_step(profile, 'born'), 'kin')              # already written: the order stands
        self.assertEqual(lives.next_step(profile, 'no such part'), 'kin')

    def test_the_bones_always_come_first_and_a_whole_life_wants_nothing(self):
        self.assertEqual((lives.unwritten(who()), lives.next_step(who(), 'schooling')), ([], 'skeleton'))
        whole = begun(*lives.CHAPTER_KEYS)
        self.assertEqual((lives.unwritten(whole), lives.next_step(whole, 'schooling')), ([], None))
        self.assertEqual(lives.unwritten(dict(begun(), sheet=None)), [])

    def test_they_are_told_which_parts_they_have_not_gone_back_over_and_to_make_up_nothing(self):
        text = briefing(begun(*[key for key in lives.CHAPTER_KEYS if key not in ('schooling', 'dream')]))
        self.assertIn('You have not yet gone back over these parts of your life: Schooling; A dream that comes back. Asked about '
                      'one of them, you give no more than the plain facts above and put the rest off for now, in your own '
                      'manner. You make up nothing.', text)
        self.assertNotIn('not yet gone back over', briefing(begun(*lives.CHAPTER_KEYS)))


class TheSmallQuestions(unittest.TestCase):
    def test_which_part_was_asked_about_is_put_as_a_question_of_its_own(self):
        system, user = (m['content'] for m in lives.asked_messages('Dessa', SCHOOL, ['schooling', 'dream']))
        self.assertIn('- schooling: Schooling. How you were taught', system)
        self.assertIn('- dream: A dream that comes back.', system)
        self.assertNotIn('- home:', system)                                    # only what is not written yet
        self.assertIn('Answer none when it is not a question about your own past', system)
        self.assertEqual(user, 'THE QUESTION: ' + SCHOOL)

    def test_the_answer_is_one_of_the_parts_asked_about_or_none(self):
        def asked(*answers):
            wire = Line(*[reply(json.dumps(dict(chapter=answer))) for answer in answers])
            return Player2Client(GAME_ID, opener=wire).life_asked('Dessa', SCHOOL, ['schooling', 'dream'])
        self.assertEqual(asked('schooling'), 'schooling')
        self.assertEqual(asked(' Dream '), 'dream')
        self.assertIsNone(asked('none'))
        with self.assertRaises(Player2Error):
            asked('home', 'home', 'home')                                      # a part that was not offered is no answer

    def test_what_they_told_is_asked_of_the_chapters_that_had_come_back_to_them(self):
        secret = dict(CHAPTER, text='I left him on the ridge.', from_age=26, to_age=26, tell='deep', public='I was posted elsewhere.')
        system, user = (m['content'] for m in lives.told_messages('Dessa', TOLD, dict(home=CHAPTER, secret=secret)))
        self.assertIn('- home: Home and early childhood (you were 0 to 7): We lived over the clinic', system)
        self.assertIn('- secret: Your secret, as it happened (you were 26 to 26): I left him on the ridge. What you tell '
                      'people instead: I was posted elsewhere.', system)
        self.assertIn('in the true version or in the version you give people instead', system)
        self.assertIn('A part you only hinted at, refused to speak of, or did not touch is not told.', system)
        self.assertEqual(user, 'WHAT YOU SAID: ' + TOLD)

    def test_only_chapters_that_were_put_to_it_can_come_back(self):
        wire = Line(reply(json.dumps(dict(told=['home', 'war', 7]))))
        self.assertEqual(Player2Client(GAME_ID, opener=wire).life_told('Dessa', TOLD, dict(home=CHAPTER, kin=CHAPTER)), ['home'])
        with self.assertRaises(Player2Error):
            Player2Client(GAME_ID, opener=Line(*[reply(json.dumps(dict(told='home')))] * 3)).life_told('Dessa', TOLD, dict(home=CHAPTER))


class TheJournal(unittest.TestCase):
    def setUp(self):
        self.temp = temp_dir()
        self.addCleanup(self.temp.cleanup)
        self.profile = ProfileStore(Path(self.temp.name) / 'profile.json')
        self.profile.set_sheet(sheet())
        self.profile.begin_life(copy.deepcopy(BONES), dict(sensitive=False, kind=None, signs=[]))
        self.profile.set_life_chapter('home', dict(CHAPTER))
        self.profile.set_life_chapter('secret', dict(CHAPTER, tell='deep', public='I was posted elsewhere that day.'))

    def test_it_holds_their_own_words_and_only_for_a_chapter_that_is_written(self):
        self.assertEqual(lives.journal(self.profile.snapshot()), [])
        self.assertTrue(self.profile.note_told('home', '  We lived over\n the clinic.  '))
        self.assertFalse(self.profile.note_told('schooling', 'I had a tutor.'))        # not written: nothing to have told
        self.assertFalse(self.profile.note_told('home', '   '))
        self.assertEqual(lives.journal(self.profile.snapshot()), [dict(about='Home and early childhood', said=['We lived over the clinic.'])])
        self.assertEqual(lives.journal(ProfileStore(self.profile.path).snapshot()), lives.journal(self.profile.snapshot()))   # and is kept

    def test_the_newest_few_are_kept_and_nothing_twice(self):
        for number in range(TOLD_KEPT + 2):
            self.profile.note_told('home', 'Line %d.' % number)
        self.profile.note_told('home', 'Line %d.' % (TOLD_KEPT + 1))
        self.assertEqual(lives.journal(self.profile.snapshot())[0]['said'], ['Line %d.' % n for n in range(2, TOLD_KEPT + 2)])
        self.profile.note_told('home', 'x' * (TOLD_LENGTH + 50))
        self.assertEqual(len(lives.journal(self.profile.snapshot())[0]['said'][-1]), TOLD_LENGTH)

    def test_no_heading_gives_anything_away(self):
        self.assertEqual(set(lives.JOURNAL_TITLES), set(lives.CHAPTER_KEYS))
        self.assertEqual(list(lives.JOURNAL_TITLES)[-1], 'secret')                      # last, wherever it falls in their life
        for about in lives.JOURNAL_TITLES.values():
            self.assertFalse(re.search(r'secret|hidden|\blie|\byour\b', about, re.I), about)
        private = {key: title for key, title, _, _ in lives.CHAPTERS}
        self.assertNotEqual(lives.JOURNAL_TITLES['secret'], private['secret'])
        self.profile.note_told('secret', 'I was posted elsewhere that day.')
        self.profile.note_told('home', 'We lived over the clinic.')
        self.assertEqual([page['about'] for page in lives.journal(self.profile.snapshot())],
                         ['Home and early childhood', 'Other things they have told you'])

    def test_the_panel_shows_it(self):
        self.assertIn("for(let page of j){L.push('  '+page.about);for(let said of page.said)L.push('    \"'+said+'\"');}", PANEL)
        self.assertIn("else L.push('They have told you nothing of it yet. Ask them.')", PANEL)


class Teller(Scribe):
    """Stands in for Player2: reads the line as the test says, answers, writes a life, and answers the two small
    questions about it."""
    attempt, search, asked_about, told, said, questions = 'ask', [], None, [], TOLD, []

    def embed(self, texts):
        return [[1.0] + [0.0] * 255 for _ in texts]

    def create_sheet(self, seed):
        return sheet(seed['name'] or 'Marn')

    def read_line(self, name, line, *, recent=(), place='', hours=0, places=()):
        return check_reading(copy.deepcopy(a_reading(reading='A reading.', attempt=Teller.attempt, needs_memory=bool(Teller.search),
                                                     places=[], search=list(Teller.search))))

    def decide(self, profile, message, context, memory=None):
        return dict(reply=Teller.said, intent=dict(kind='keep', target_id=None, skill=None), build=None, remember=[])

    def life_asked(self, name, line, keys):
        Teller.questions.append(('asked', line, list(keys)))
        if isinstance(Teller.asked_about, Exception):
            raise Teller.asked_about
        return Teller.asked_about

    def life_told(self, name, said, chapters):
        Teller.questions.append(('told', said, sorted(chapters)))
        if isinstance(Teller.told, Exception):
            raise Teller.told
        return [key for key in Teller.told if key in chapters]


class InPlay(unittest.TestCase):
    def setUp(self):
        Scribe.asked, Scribe.fail = [], set()
        Teller.attempt, Teller.search, Teller.asked_about, Teller.told, Teller.said, Teller.questions = 'ask', [], None, [], TOLD, []
        self.temp = temp_dir()
        self.profile = ProfileStore(Path(self.temp.name) / 'profile.json')
        self.profile.configure({'game_client_id': GAME_ID, 'long_memory': 'keyword'})
        self.profile.set_sheet(sheet())
        self.profile.mark_introduced()
        self.controller = Controller(self.temp.name, self.profile, bridge=Bridge(), client_factory=Teller)
        self.controller._set(mode='player2')
        self.controller.life_roll = False

    def tearDown(self):
        for pool in (self.controller.executor, self.controller.early_executor, self.controller.health_executor,
                     self.controller.memory_executor, self.controller.life_executor):
            pool.shutdown(wait=True, cancel_futures=True)
        self.controller.close_memory()
        self.temp.cleanup()

    def write(self, times=1):
        """Enough time has passed for one more piece of their life; it is written and kept."""
        for _ in range(times):
            self.controller.last_life, self.controller.last_think = float('-inf'), 0
            self.controller._write_life(time.monotonic())
            if self.controller.life_pending:
                try:
                    self.controller.life_pending[0].result(timeout=5)
                except Player2Error:
                    pass
            self.controller._write_life(time.monotonic())

    def say(self, line):
        self.controller._chat(line)
        deadline = time.monotonic() + 5
        while self.controller.pending and time.monotonic() < deadline:
            self.controller._finish()
            time.sleep(0.01)
        for future, _, _ in self.controller.life_sides:
            try:
                future.result(timeout=5)
            except Exception:
                pass
        self.controller._life_sides_done()

    def written(self):
        return list(self.profile.snapshot()['life']['chapters'])

    def test_a_part_they_are_asked_about_before_it_is_written_is_written_next(self):
        self.write(3)                                                           # the bones, born, parents
        Teller.asked_about = 'schooling'
        self.say(SCHOOL)
        asked = [q for q in Teller.questions if q[0] == 'asked']
        self.assertEqual((len(asked), asked[0][1], asked[0][2][:2]), (1, SCHOOL, ['kin', 'home']))   # only the unwritten parts are offered
        self.write(2)
        self.assertEqual(self.written(), ['born', 'parents', 'schooling', 'kin'])     # then the order is taken up again

    def test_a_chapter_being_written_when_they_were_asked_is_still_kept(self):
        self.write(2)                                                           # the bones, born
        self.controller.last_life, self.controller.last_think = float('-inf'), 0
        self.controller._write_life(time.monotonic())                           # 'parents' is being written
        self.controller.life_pending[0].result(timeout=5)
        self.controller.life_first = 'dream'                                    # and now the player has asked about another part
        self.controller._write_life(time.monotonic())
        self.assertEqual(self.written(), ['born', 'parents'])
        self.write()
        self.assertEqual(self.written(), ['born', 'parents', 'dream'])

    def test_nothing_is_asked_when_it_could_not_be_about_an_unwritten_part(self):
        self.say(SCHOOL)                                                        # no life begun yet
        self.write(1 + len(lives.CHAPTER_KEYS))
        self.say(SCHOOL)                                                        # the life is whole
        self.write(0)
        Teller.attempt = 'direct'
        self.profile.set_sheet(sheet('Marn'))
        self.write(2)
        self.say('Stay close.')                                                 # not read as a question
        self.say('[The door opens.]')                                           # not the player's own line
        self.assertEqual([q for q in Teller.questions if q[0] == 'asked'], [])

    def test_an_answer_that_is_none_or_fails_or_names_a_written_part_changes_nothing(self):
        self.write(3)
        for answer in (None, Player2Error('no answer'), 'born'):
            Teller.asked_about = answer
            self.say(SCHOOL)
            self.assertIsNone(self.controller.life_first)
        self.write()
        self.assertEqual(self.written(), ['born', 'parents', 'kin'])
        self.assertEqual(self.controller.snapshot()['error'], '')

    def test_what_they_tell_of_a_chapter_that_came_back_to_them_goes_into_the_journal(self):
        self.write(1 + len(lives.CHAPTER_KEYS))
        Teller.search, Teller.told = ['clinic east terrace bacta'], list(lives.CHAPTER_KEYS)   # "all that were put to me"
        self.say(CLINIC)
        told = [q for q in Teller.questions if q[0] == 'told']
        self.assertEqual(len(told), 1)
        self.assertEqual(told[0][1], TOLD)                                      # what they said, not what the player asked
        came = told[0][2]                                                       # only the chapters that had come back to them
        self.assertTrue(came and set(came) < set(lives.CHAPTER_KEYS), came)
        shown = self.controller.snapshot()['profile']['life']
        self.assertEqual(shown, dict(written=18, of=18, journal=[dict(about=about, said=[TOLD])
                                                                 for key, about in lives.JOURNAL_TITLES.items() if key in came]))
        self.assertNotIn('groaned at night', json.dumps(self.controller.snapshot()))    # the chapter itself is never shown

    def test_a_reply_that_told_nothing_of_them_leaves_the_journal_as_it_was(self):
        self.write(1 + len(lives.CHAPTER_KEYS))
        Teller.search, Teller.told = ['clinic east terrace bacta'], []
        self.say(CLINIC)
        Teller.told = Player2Error('not read')
        self.say(CLINIC)
        self.assertEqual(self.controller.snapshot()['profile']['life']['journal'], [])
        self.assertEqual(self.controller.snapshot()['error'], '')

    def test_when_no_chapter_came_back_nothing_is_asked(self):
        self.write(1 + len(lives.CHAPTER_KEYS))
        Teller.search = []                                                      # nothing remembered bears on the line
        self.say('Which way now?')
        self.assertEqual([q for q in Teller.questions if q[0] == 'told'], [])

    def test_a_new_person_starts_with_nothing_asked_and_nothing_told(self):
        self.write(3)
        self.controller.life_first = 'dream'
        self.profile.note_told('born', 'I was born on Telos.')
        self.controller._handle('create', dict(name='Marn'))
        deadline = time.monotonic() + 5
        while self.controller.pending and time.monotonic() < deadline:
            self.controller._finish()
            time.sleep(0.01)
        self.assertIsNone(self.controller.life_first)
        self.assertIsNone(self.controller.snapshot()['profile']['life'])


if __name__ == '__main__':
    unittest.main()
