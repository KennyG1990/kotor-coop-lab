"""Their autobiography. The model writes a life a piece at a time (the bones, then eighteen short chapters); code
refuses what cannot be true and keeps what is written where they can find it again. Whether they are Force
sensitive is decided once, kept hidden, and only changes what a few chapter-writing calls are privately told."""
import copy
import json
from pathlib import Path
import random
import sys
import time
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_any_model import Line, reply  # noqa: E402
from test_character_sheet import GAME_ID, Bridge, sheet, temp_dir  # noqa: E402

from kotor_player2 import life as lives  # noqa: E402
from kotor_player2.controller import LIFE_TRIES, Controller  # noqa: E402
from kotor_player2.persona import briefing  # noqa: E402
from kotor_player2.player2 import Player2Client, Player2Error  # noqa: E402
from kotor_player2.profile import ProfileStore  # noqa: E402
from kotor_player2.recall import label  # noqa: E402

BONES = dict(
    family=[dict(name='Ilsa', relation='mother', older_by=26, alive=False, fate='Died of fever on Telos when you were 19.'),
            dict(name='Bren', relation='father', older_by=29, alive=False, fate='Killed when Telos was bombed.'),
            dict(name='Tavin', relation='brother', older_by=-3, alive=False, fate='Lost when Telos was bombed.'),
            dict(name='Mirel', relation='aunt', older_by=20, alive=True, fate='Runs a clinic on Coruscant.')],
    timeline=[dict(age=4, what="First memory: the smell of bacta in her mother's clinic."),
              dict(age=9, what='Tavin breaks his arm and she sets it herself.'),
              dict(age=14, what='Apprenticed to the colony doctor.'),
              dict(age=19, what='Her mother dies of fever.'),
              dict(age=23, what='Joins the Republic medical corps.'),
              dict(age=26, what='Leaves a wounded officer behind to save two privates.'),
              dict(age=28, what='Telos is bombed; her father and brother are lost.'),
              dict(age=31, what='Aboard the Endar Spire when the Sith attack.')])
CHAPTER = dict(text='We lived over the clinic on the east terrace. The stairs smelled of bacta and boiled linen. Tavin and I slept in '
                    'the store room among the crates. I was afraid of the water tank on the roof, which groaned at night.',
               from_age=0, to_age=7, people=['Tavin', 'Ilsa'], tell='freely', public='')


def who(**more):
    return dict(dict(name='Dessa', personality='', sheet=sheet(), history=[], memories=[], actual_build=None,
                     build=dict(class_name='scout', gender='female', skill_priority=[])), **more)


def bones(**changes):
    value = copy.deepcopy(BONES)
    value.update(changes)
    return value


def family(index, **changes):
    people = copy.deepcopy(BONES['family'])
    people[index].update(changes)
    return people


class TheBonesMustBePossible(unittest.TestCase):
    def refused(self, value, words):
        with self.assertRaisesRegex(ValueError, words):
            lives.check_skeleton(value, sheet())

    def test_a_life_that_holds_together_is_kept(self):
        got = lives.check_skeleton(bones(), sheet())
        self.assertEqual(([p['name'] for p in got['family']], len(got['timeline'])), (['Ilsa', 'Bren', 'Tavin', 'Mirel'], 8))

    def test_a_parent_is_older_than_their_child_by_enough(self):
        self.refused(bones(family=family(0, older_by=9)), 'a parent is at least 16 years older')
        self.refused(bones(family=family(2, older_by=15)), 'would have been 11 when Tavin was born')   # the mother, at her son's birth

    def test_nobody_is_alive_at_an_impossible_age_or_before_they_were_born(self):
        self.refused(bones(family=family(3, older_by=70)), 'would be 101 years old and alive')
        self.refused(bones(family=family(2, older_by=-40)), 'would not have been born yet')
        self.assertTrue(lives.check_skeleton(bones(family=family(3, older_by=70, alive=False)), sheet()))   # the dead may be old

    def test_a_grandparent_two_mothers_or_a_shared_name_are_caught(self):
        self.refused(bones(family=family(3, relation='grandmother')), 'too young to be your grandparent')
        self.refused(bones(family=family(3, relation='mother')), 'only one mother')
        self.refused(bones(family=family(3, name='Ilsa')), 'two people share the name')

    def test_nobody_the_story_already_owns_is_in_the_family(self):
        self.refused(bones(family=family(3, name='Bastila')), 'the story already owns')
        # Seen live: a whole life was lost because an aunt was called Mara. Only this story's own people are refused.
        self.assertTrue(lives.check_skeleton(bones(family=family(3, name='Mara Jun')), sheet()))

    def test_nothing_happens_after_today_or_out_of_order(self):
        late = bones()
        late['timeline'][-1]['age'] = 40
        self.refused(late, 'nothing has happened after today')
        mixed = bones()
        mixed['timeline'][2]['age'] = 3
        self.refused(mixed, 'in the order they happened')

    def test_it_begins_in_childhood_ends_where_they_are_and_has_enough_in_it(self):
        self.refused(bones(timeline=BONES['timeline'][2:] + BONES['timeline'][-1:] * 2), 'early childhood')
        early = bones()
        early['timeline'][-1]['age'] = 27
        early['timeline'][-2]['age'] = 27
        self.refused(early, 'how you came to be here, at 31')
        self.refused(bones(timeline=BONES['timeline'][:5]), 'at least eight dated events')


class AChapterMustBePossible(unittest.TestCase):
    def test_a_good_chapter_is_kept_and_tidied(self):
        got = lives.check_chapter(dict(CHAPTER, text='  ' + CHAPTER['text'] + '  ', tell='shouting'), 31, 'home')
        self.assertEqual((got['from_age'], got['to_age'], got['people'], got['tell']), (0, 7, ['Tavin', 'Ilsa'], 'freely'))

    def test_ages_they_have_not_been_and_borrowed_names_are_refused(self):
        with self.assertRaisesRegex(ValueError, 'between 0 and 31'):
            lives.check_chapter(dict(CHAPTER, to_age=44), 31, 'home')
        with self.assertRaisesRegex(ValueError, 'in order'):
            lives.check_chapter(dict(CHAPTER, from_age=9, to_age=4), 31, 'home')
        with self.assertRaisesRegex(ValueError, 'the story already owns'):
            lives.check_chapter(dict(CHAPTER, people=['Darth Malak']), 31, 'home')
        with self.assertRaisesRegex(ValueError, 'a few sentences'):
            lives.check_chapter(dict(CHAPTER, text='It was fine.'), 31, 'home')

    def test_a_chapter_that_privately_carries_a_sign_may_not_name_what_it_could_be_a_sign_of(self):
        loud = dict(CHAPTER, text=CHAPTER['text'] + ' My mother said the Jedi could do such things.')
        with self.assertRaisesRegex(ValueError, 'must not mention the Force, the Jedi or the Sith'):
            lives.check_chapter(loud, 31, 'home', quiet=True)
        self.assertTrue(lives.check_chapter(loud, 31, 'home'))                      # any other chapter may speak of them
        forced = dict(CHAPTER, text=CHAPTER['text'] + ' He forced the door and we were forced to leave.')
        self.assertTrue(lives.check_chapter(forced, 31, 'home', quiet=True))        # the word, not the letters

    def test_there_are_eighteen_chapters_from_birth_to_the_road_here(self):
        self.assertEqual((len(lives.CHAPTER_KEYS), lives.CHAPTER_KEYS[0], lives.CHAPTER_KEYS[-1]), (18, 'born', 'road'))
        for key, title, settles, span in lives.CHAPTERS:
            low, high = span(31)
            self.assertTrue(0 <= low <= high and title and settles, key)
        for wanted in ('parents', 'kin', 'animal', 'schooling', 'adolescence', 'home'):
            self.assertIn(wanted, lives.CHAPTER_KEYS)


class WhatIsHidden(unittest.TestCase):
    def test_a_sensitive_life_carries_one_kind_of_sign_in_three_chapters(self):
        for seed in range(12):
            hidden = lives.roll_hidden(random.Random(seed), sensitive=True)
            self.assertIn(hidden['kind'], lives.SIGNS)
            self.assertEqual(len(set(hidden['signs'])), 3)
            self.assertTrue(set(hidden['signs']) <= set(lives.SIGN_FITS[hidden['kind']]))

    def test_any_other_life_has_one_ordinary_oddity_so_that_having_one_proves_nothing(self):
        hidden = lives.roll_hidden(random.Random(3), sensitive=False)
        self.assertEqual((hidden['sensitive'], hidden['kind'], len(hidden['signs'])), (False, None, 1))
        note = lives.private_note(hidden, hidden['signs'][0])
        self.assertIn('turned out to have a plain cause', note)

    def test_the_odds_are_the_owners_and_a_roll_follows_them(self):
        self.assertTrue(0 < lives.SENSITIVE_ODDS < 1)
        rolls = [lives.roll_hidden(random.Random(seed))['sensitive'] for seed in range(400)]
        self.assertTrue(70 <= sum(rolls) <= 160)                 # ~28% hidden Force-sensitivity roll (Wave 5 P16)

    def test_only_the_marked_chapters_are_told_and_never_in_words_that_give_it_away(self):
        hidden = dict(sensitive=True, kind='animals', signs=['animal', 'home', 'dream'])
        life = dict(BONES, chapters={})
        told = lives.chapter_messages(who(), life, 'animal', hidden)[0]['content']
        self.assertIn('ONE PRIVATE INSTRUCTION FOR THIS CHAPTER', told)
        self.assertIn('an animal that would not settle for anyone settled for you', told)
        self.assertIn('Never use the words Force, Jedi, gift, power, sense, destiny or special', told)
        self.assertIn('draw no conclusion from it', told)
        self.assertNotIn('PRIVATE INSTRUCTION', lives.chapter_messages(who(), life, 'schooling', hidden)[0]['content'])
        self.assertNotIn('PRIVATE INSTRUCTION', lives.chapter_messages(who(), life, 'animal', None)[0]['content'])


class WhatTheModelIsGiven(unittest.TestCase):
    def test_the_bones_are_asked_for_with_the_sheet_the_times_and_the_arithmetic(self):
        system = lives.skeleton_messages(who())[0]['content']
        for words in ('You are 31.', 'A parent is at least 16 years older', 'Nobody is alive past 95', 'it ends with how you came to be here, at 31',
                      'About four years ago: the Mandalorians were broken', 'What you lost: Her brother, lost when Telos was bombed.',
                      'Your secret: She left a wounded officer behind', 'no Jedi ever taught, tested or noticed you'):
            self.assertIn(words, system)

    def test_the_ages_they_were_are_worked_out_for_the_model(self):
        told = lives.ages_then(31)
        for words in ('began: you were 11.', 'joined it: you were 23.', 'that war ended: you were 27.', 'with a fleet: you were 28.',
                      'Telos was bombed: you were 29.',            # two years ago, by the published chronology (it was given as three)
                      'Before this there was no Sith fleet', 'today, and you are 31. It is the first time that ship was attacked'):
            self.assertIn(words, told)
        self.assertIn('- About two years ago: early in this war, the world of Telos was bombed', lives.LORE)
        self.assertIn('began: 2 years before you were born.', lives.ages_then(18))
        self.assertIn(told, lives.skeleton_messages(who())[0]['content'])
        life = dict(BONES, chapters={})
        self.assertIn(told, lives.chapter_messages(who(), life, 'war', None)[0]['content'])
        wrong = lives.chapter_messages(who(), life, 'wrong_and_right', None)[0]['content']
        self.assertIn('are not your secret and not what you lost', wrong)
        self.assertNotIn('are not your secret and not what you lost', lives.chapter_messages(who(), life, 'home', None)[0]['content'])
        self.assertIn('Most of a life is told freely', wrong)

    def test_a_chapter_is_asked_for_with_everything_it_must_agree_with(self):
        life = dict(BONES, chapters=dict(born=dict(CHAPTER, text='I was born over the clinic on Telos in a wet spring.', to_age=1)))
        system, user = (m['content'] for m in lives.chapter_messages(who(), life, 'schooling', None))
        self.assertIn('The chapter is "Schooling".', system)
        self.assertIn('This chapter falls between 5 and 17. You are 31 now.', system)
        self.assertIn('- Mother: Ilsa, dead. Died of fever on Telos when you were 19.', system)
        self.assertIn('- Aunt: Mirel, alive, about 51. Runs a clinic on Coruscant.', system)
        self.assertIn('- At 14: Apprenticed to the colony doctor.', system)
        self.assertIn('CHAPTERS ALREADY WRITTEN (in short)\n- Where and when you were born (age 0 to 1): I was born over the clinic', system)
        self.assertIn('do not move a death, a birth or a place', system)
        self.assertEqual(user, 'Write the chapter "Schooling".')

    def test_the_calls_check_what_comes_back(self):
        wire = Line(reply(json.dumps(BONES)))
        got = Player2Client(GAME_ID, opener=wire).write_life_bones(who())
        self.assertEqual(len(got['family']), 4)
        profile = who(life=dict(BONES, chapters={}, hidden=dict(sensitive=False, kind=None, signs=['home'])))
        wire = Line(reply(json.dumps(dict(CHAPTER, to_age=60))), reply(json.dumps(CHAPTER)))
        got = Player2Client(GAME_ID, opener=wire).write_life_chapter(profile, 'home')
        self.assertEqual((got['to_age'], len(wire.sent)), (7, 2))                 # an impossible age was sent back once
        self.assertIn('one stroke of odd luck', wire.sent[0]['payload']['messages'][0]['content'])


class Scribe:
    """Stands in for Player2: writes the bones and a chapter for whatever is asked, counted."""
    asked, fail = [], set()

    def __init__(self, game_id):
        pass

    def write_life_bones(self, profile):
        Scribe.asked.append('skeleton')
        if 'skeleton' in Scribe.fail:
            raise Player2Error('no bones')
        return copy.deepcopy(BONES)

    def write_life_chapter(self, profile, key):
        Scribe.asked.append(key)
        if key in Scribe.fail:
            raise Player2Error('no chapter')
        return dict(CHAPTER, text=key + ': ' + CHAPTER['text'], tell='deep' if key == 'secret' else 'freely',
                    public='I was posted elsewhere that day.' if key == 'secret' else '')


class WrittenInTheBackground(unittest.TestCase):
    def setUp(self):
        Scribe.asked, Scribe.fail = [], set()
        self.temp = temp_dir()
        self.profile = ProfileStore(Path(self.temp.name) / 'profile.json')
        self.profile.configure({'game_client_id': GAME_ID})
        self.profile.set_sheet(sheet())
        self.profile.mark_introduced()
        self.controller = Controller(self.temp.name, self.profile, bridge=Bridge(), client_factory=Scribe)
        self.controller._set(mode='player2')
        self.controller.life_roll = False

    def tearDown(self):
        for pool in (self.controller.executor, self.controller.early_executor, self.controller.health_executor,
                     self.controller.memory_executor, self.controller.life_executor):
            pool.shutdown(wait=True, cancel_futures=True)
        self.controller.close_memory()
        self.temp.cleanup()

    def step(self, times=1):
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

    def life(self):
        return self.profile.snapshot()['life']

    def test_first_the_bones_then_a_chapter_at_a_time_in_order(self):
        self.step()
        self.assertEqual((Scribe.asked, sorted(self.life()), self.life()['chapters']), (['skeleton'], ['chapters', 'family', 'hidden', 'timeline'], {}))
        self.step(3)
        self.assertEqual(Scribe.asked, ['skeleton', 'born', 'parents', 'kin'])
        self.assertEqual(list(self.life()['chapters']), ['born', 'parents', 'kin'])

    def test_one_piece_at_a_time_with_a_wait_between(self):
        self.controller.last_think = 0
        self.controller._write_life(time.monotonic())
        self.controller.life_pending[0].result(timeout=5)
        self.controller._write_life(time.monotonic())             # the bones are kept; it is too soon for a chapter
        self.controller._write_life(time.monotonic())
        self.assertEqual(Scribe.asked, ['skeleton'])

    def test_a_reply_always_goes_first(self):
        self.controller.unanswered = ['Wait for me.']
        self.step()
        self.assertEqual(Scribe.asked, [])
        self.controller.unanswered = []
        self.controller._set(mode='scripted')
        self.step()
        self.assertEqual(Scribe.asked, [])

    def test_the_whole_life_gets_written_and_then_nothing_more_is_asked(self):
        self.step(1 + len(lives.CHAPTER_KEYS))
        self.assertEqual(list(self.life()['chapters']), list(lives.CHAPTER_KEYS))
        self.assertIsNone(lives.next_step(self.profile.snapshot()))
        self.step(2)
        self.assertEqual(len(Scribe.asked), 1 + len(lives.CHAPTER_KEYS))

    def test_each_chapter_is_in_their_record_marked_with_whom_they_would_tell_it_to(self):
        self.step(1 + len(lives.CHAPTER_KEYS))
        kept = self.controller._memory().select(kinds=('life',), newest_first=False, limit=40)
        self.assertEqual(len(kept), len(lives.CHAPTER_KEYS))
        self.assertTrue(label(kept[3], 0).startswith('[YOUR OWN LIFE, freely] Home and early childhood (you were 0 to 7): home: We lived over the clinic'))
        secret = next(e for e in kept if e['source']['chapter'] == 'secret')
        self.assertTrue(label(secret, 0).startswith('[YOUR OWN LIFE, deep] Your secret, as it happened'))
        self.assertIn('What you tell people instead: I was posted elsewhere that day.', secret['text'])

    def test_a_chapter_that_cannot_be_written_is_left_as_its_plain_bones_after_three_tries(self):
        Scribe.fail = {'born'}
        self.step(1 + LIFE_TRIES)
        chapter = self.life()['chapters']['born']
        self.assertEqual((Scribe.asked.count('born'), chapter.get('plain')), (LIFE_TRIES, True))
        self.assertTrue(chapter['text'].startswith('Born on Telos, 31 years ago. At 4: First memory'))   # the nearest years, not the latest
        self.step()
        self.assertEqual(Scribe.asked[-1], 'parents')              # and the life goes on

    def test_bones_that_cannot_be_written_are_not_asked_for_for_ever(self):
        Scribe.fail = {'skeleton'}
        self.step(LIFE_TRIES + 3)
        self.assertEqual((Scribe.asked.count('skeleton'), self.life()), (LIFE_TRIES, None))

    def test_a_new_person_has_a_life_of_their_own_to_be_written(self):
        self.step(3)
        self.profile.set_sheet(sheet('Marn'))
        self.assertIsNone(self.life())
        self.assertEqual(lives.next_step(self.profile.snapshot()), 'skeleton')

    def test_what_is_hidden_stays_in_the_profile_and_the_panel_is_told_only_how_much_is_written(self):
        self.controller.life_roll = True
        self.step(4)
        self.assertTrue(self.life()['hidden']['sensitive'])
        shown = self.controller.snapshot()
        self.assertEqual(shown['profile']['life'], dict(written=3, of=18, journal=[]))   # the journal: only what they have told
        told = json.dumps(shown)
        for word in ('sensitive', 'hidden', 'signs', 'We lived over the clinic'):
            self.assertNotIn(word, told)

    def test_a_mind_that_cannot_write_a_life_is_not_asked(self):
        self.controller.client_factory = lambda game_id: object()
        self.step(2)
        self.assertEqual((Scribe.asked, self.controller.snapshot()['error']), ([], ''))


class InFrontOfThemInEveryReply(unittest.TestCase):
    def test_the_bones_and_the_rule_for_what_they_tell_and_to_whom(self):
        life = dict(BONES, chapters=dict(home=CHAPTER), hidden=dict(sensitive=True, kind='animals', signs=['home']))
        text = briefing(who(life=life, bond=dict(trust=34, regard=50, moves=[])))
        self.assertIn('YOUR LIFE, IN SHORT', text)
        self.assertIn('Born on Telos, 31 years ago.', text)
        self.assertIn('Brother: Tavin, dead. Lost when Telos was bombed.', text)
        self.assertIn('At 26: Leaves a wounded officer behind to save two privates.', text)
        self.assertIn('You never contradict it and you do not make up more of it', text)
        self.assertIn('[trusted] you tell only to someone you trust at 40 or more, [deep] only at 60 or more; your trust in your partner is 34', text)
        for word in ('sensitive', 'animals', 'PRIVATE'):
            self.assertNotIn(word, text)                            # what is hidden is never in front of them

    def test_without_a_life_yet_nothing_is_added(self):
        self.assertNotIn('YOUR LIFE', briefing(who()))
        self.assertNotIn('YOUR LIFE', briefing(who(life=None)))


if __name__ == '__main__':
    unittest.main()
