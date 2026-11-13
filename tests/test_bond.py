"""Trust and regard: two numbers between the companion and the player, kept by code. The model only gives
words (how a line landed, whether it made them trust the player more or less, how much a deed mattered);
fixed steps move the numbers, every move has its cause, and how far they trust the player decides how
they treat them and whether they may tell their secret."""
import copy
import json
from pathlib import Path
import sys
import time
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_any_model import Line, reply  # noqa: E402
from test_character_sheet import GAME_ID, Bridge, sheet, temp_dir  # noqa: E402

from kotor_player2.controller import Controller  # noqa: E402
from kotor_player2.persona import TRUST_BANDS, bond_lines, briefing  # noqa: E402
from kotor_player2.player2 import DECISION_SCHEMA, Player2Client, decision_schema  # noqa: E402
from kotor_player2.profile import (BOND_MOVES_KEPT, BOND_START, REGARD_STEP, TRUST_STEP, TRUST_TO_TELL, TRUST_WORDS,  # noqa: E402
                                   ProfileStore, clean_inner, first_bond)

SECRET = 'She left a wounded officer behind to save two privates and told no one.'


def said(**private):
    return dict(private, reply='Fine.', intent=dict(kind='keep', target_id=None, skill=None), build=None, remember=[])


def who(**more):
    return dict(dict(name='Dessa', personality='', sheet=sheet(), history=[], memories=[], actual_build=None,
                     build=dict(class_name='scout', gender='female', skill_priority=[])), **more)


def system(profile, answer=None):
    line = Line(reply(json.dumps(answer or said())))
    got = Player2Client(GAME_ID, opener=line).decide(profile, 'Hello.', {})
    return line.sent[0]['payload']['messages'][0]['content'], got


class TheWordForTrust(unittest.TestCase):
    def test_every_reply_is_asked_for_it_before_its_words_with_or_without_the_thought(self):
        for thoughts in (True, False):
            text, _ = system(who(thoughts=thoughts))
            shape = text.split('Answer with one JSON object')[1]
            self.assertIn('"trust": one of "more", "same", "less"', shape)
            self.assertLess(shape.index('"trust"'), shape.index('"reply"'))
            self.assertIn('Liking someone and trusting them are different things', text)
        self.assertIn('trust', DECISION_SCHEMA['required'])
        self.assertIn('trust', decision_schema(False)['required'])

    def test_it_comes_back_with_the_private_part_and_a_bad_one_never_costs_the_reply(self):
        _, got = system(who(), said(landed='stung', trust='less'))
        self.assertEqual(got['inner'], dict(thought='', landed='stung', trust='less'))
        _, got = system(who(), said(landed='stung', trust='never'))
        self.assertEqual((got['inner'], got['reply']), (dict(thought='', landed='stung'), 'Fine.'))
        _, got = system(who(), said(trust='more'))
        self.assertEqual(got['inner'], dict(thought='', landed=None, trust='more'))
        self.assertIsNone(clean_inner(dict(trust=['more'])))
        self.assertEqual(set(TRUST_STEP), set(TRUST_WORDS))


class TheNumbersAreKept(unittest.TestCase):
    def setUp(self):
        self.temp = temp_dir()
        self.profile = ProfileStore(Path(self.temp.name) / 'profile.json')
        self.profile.set_sheet(sheet())

    def tearDown(self):
        self.temp.cleanup()

    def bond(self):
        return self.profile.snapshot()['bond']

    def test_a_stranger_starts_where_strangers_start(self):
        self.assertEqual(self.bond(), first_bond())
        self.assertLess(BOND_START['trust'], TRUST_TO_TELL)

    def test_a_move_is_kept_with_its_cause_and_survives_a_reload(self):
        self.assertEqual(self.profile.move_bond('trust', 2, 'They said "I came back for you."'), (25, 27))
        self.assertEqual(self.profile.move_bond('regard', -4, 'They said "Dead weight." and it left you stung.'), (50, 46))
        again = ProfileStore(self.profile.path).snapshot()['bond']
        self.assertEqual((again['trust'], again['regard']), (27, 46))
        self.assertEqual(again['moves'][0], dict(what='trust', was=25, now=27, cause='They said "I came back for you."'))

    def test_nothing_moves_without_a_cause_or_by_more_than_a_step_can(self):
        for what, points, cause in (('trust', 2, '  '), ('trust', 0, 'x'), ('trust', 11, 'x'), ('trust', 1.5, 'x'),
                                    ('love', 2, 'x'), ('regard', -11, 'x')):
            with self.assertRaises(ValueError, msg=(what, points, cause)):
                self.profile.move_bond(what, points, cause)
        self.assertEqual(self.bond(), first_bond())

    def test_the_numbers_stay_between_0_and_100_and_only_the_last_moves_are_kept(self):
        self.profile.add_played(3600)   # past the first hour, in which their trust does not fall below a floor
        for _ in range(12):
            self.profile.move_bond('trust', -10, 'They betrayed you again.')
            self.profile.move_bond('regard', 10, 'They saved your life again.')
        bond = self.bond()
        self.assertEqual((bond['trust'], bond['regard'], len(bond['moves'])), (0, 100, BOND_MOVES_KEPT))

    def test_a_new_person_starts_as_a_stranger_again(self):
        self.profile.move_bond('trust', 10, 'They kept their word.')
        self.profile.set_sheet(sheet('Marn'))
        self.assertEqual(self.bond(), first_bond())

    def test_a_profile_written_before_this_existed_loads_as_a_stranger(self):
        old = json.loads(self.profile.path.read_text(encoding='utf-8'))
        del old['bond']
        self.profile.path.write_text(json.dumps(old), encoding='utf-8')
        self.assertEqual(ProfileStore(self.profile.path).snapshot()['bond'], first_bond())

    def test_an_unreadable_one_is_refused_and_the_file_left_alone(self):
        old = json.loads(self.profile.path.read_text(encoding='utf-8'))
        old['bond'] = dict(trust=140, regard='high', moves=[])
        self.profile.path.write_text(json.dumps(old), encoding='utf-8')
        with self.assertRaises(ValueError):
            ProfileStore(self.profile.path)
        self.assertEqual(json.loads(self.profile.path.read_text(encoding='utf-8'))['bond']['trust'], 140)


class WhereThingsStandIsInFrontOfEveryReply(unittest.TestCase):
    def test_both_numbers_what_they_mean_and_what_moved_them(self):
        bond = dict(trust=34, regard=72, moves=[dict(what='trust', was=38, now=34, cause='They said "I lied about the pay."'),
                                                dict(what='regard', was=69, now=72, cause='They said "Sit, I will keep watch."')])
        text = bond_lines(dict(bond=bond))
        self.assertIn('HOW THINGS STAND BETWEEN YOU AND YOUR PARTNER', text)
        self.assertIn('Trust, 34 of 100: You do not know yet whether they can be relied on.', text)
        self.assertIn('Regard, 72 of 100: You like them.', text)
        self.assertIn('- your trust went down: They said "I lied about the pay."', text)
        self.assertIn('- your regard went up: They said "Sit, I will keep watch."', text)
        self.assertIn(text, briefing(who(bond=bond)))

    def test_every_value_has_words_and_the_words_change_with_it(self):
        words = [bond_lines(dict(bond=dict(trust=value, regard=value, moves=[]))) for value in (0, 19, 20, 39, 40, 59, 60, 79, 80, 100)]
        self.assertEqual(len(set(words[::2])), 5)
        for low, high in zip(words[::2], words[1::2]):
            self.assertEqual(low.split(': ', 1)[1].split('\n')[0], high.split(': ', 1)[1].split('\n')[0])
        self.assertEqual([below for below, _ in TRUST_BANDS], [20, 40, TRUST_TO_TELL, 80, 101])

    def test_the_rule_about_strangers_gives_way_to_where_things_stand(self):
        text, _ = system(who(bond=dict(trust=70, regard=70, moves=[])))
        self.assertIn('How far you trust and like this person is under "HOW THINGS STAND BETWEEN YOU AND YOUR PARTNER"', text)
        self.assertNotIn('You met this person only moments ago', text)
        text, _ = system(who())            # a profile that keeps no such record is told what it always was
        self.assertIn('You met this person only moments ago', text)
        self.assertNotIn('HOW THINGS STAND', text)

    def test_the_secret_is_kept_until_they_trust_enough_and_is_theirs_to_tell_after(self):
        low = briefing(who(bond=dict(trust=TRUST_TO_TELL - 1, regard=90, moves=[])))
        self.assertIn('Your secret, which you will not tell your partner: you do not trust them enough yet.', low)
        self.assertIn(SECRET, low)          # they know it; they are told not to tell it
        high = briefing(who(bond=dict(trust=TRUST_TO_TELL, regard=10, moves=[])))
        self.assertIn('You now trust your partner enough that you may tell them', high)
        self.assertIn('It is still yours to choose: ' + SECRET, high)
        self.assertIn('Your secret, which you do not volunteer: ' + SECRET, briefing(who()))


class Mind:
    """Stands in for Player2: the next reply's private part is set by the test."""
    inner, seen = None, []

    def __init__(self, game_id):
        pass

    def decide(self, profile, message, context, memory=None):
        Mind.seen.append(copy.deepcopy(profile.get('bond')))
        return dict(said(), **(dict(inner=dict(Mind.inner)) if Mind.inner else {}))


class InPlay(unittest.TestCase):
    def setUp(self):
        Mind.inner, Mind.seen = None, []
        self.temp = temp_dir()
        self.profile = ProfileStore(Path(self.temp.name) / 'profile.json')
        self.profile.configure({'game_client_id': GAME_ID, 'long_memory': 'keyword', 'reads_you': 'words'})
        self.profile.set_sheet(sheet())
        self.profile.mark_introduced()
        self.controller = Controller(self.temp.name, self.profile, bridge=Bridge(), client_factory=Mind)
        self.controller._set(mode='player2')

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

    def test_a_line_that_stung_and_cost_trust_moves_both_by_the_fixed_steps_with_the_line_as_cause(self):
        bond = self.say('You are   dead weight.', thought='', landed='stung', trust='less')
        self.assertEqual((bond['regard'], bond['trust']),
                         (BOND_START['regard'] + REGARD_STEP['stung'], BOND_START['trust'] + TRUST_STEP['less']))
        self.assertEqual([m['cause'] for m in bond['moves']],
                         ['They said "You are dead weight." and it left you stung.',
                          'They said "You are dead weight." and you trusted them less for it.'])
        self.assertEqual(self.controller.snapshot()['error'], '')

    def test_a_kindness_that_warmed_them_and_won_trust(self):
        bond = self.say('Sit. I will keep watch.', thought='', landed='warmed', trust='more')
        self.assertEqual((bond['regard'], bond['trust']), (50 + REGARD_STEP['warmed'], 27))

    def test_a_line_that_left_them_as_they_were_moves_nothing(self):
        self.assertEqual(self.say('Which way?', thought='', landed='unmoved', trust='same')['moves'], [])
        self.assertEqual(self.say('Which way?')['moves'], [])            # no private part at all

    def test_what_the_world_does_is_not_the_players_doing(self):
        self.assertEqual(self.say('[A patrol opened fire on you both.]', thought='', landed='stung', trust='less')['moves'], [])

    def test_the_next_reply_is_given_where_things_now_stand(self):
        self.say('You are dead weight.', thought='', landed='stung', trust='less')
        self.say('I said move.')
        self.assertEqual((Mind.seen[0]['regard'], Mind.seen[1]['regard'], Mind.seen[1]['trust']), (50, 46, 21))

    def test_a_deed_they_witnessed_moves_regard_by_how_much_it_mattered_and_trust_only_when_it_mattered_most(self):
        seen = dict(shift=-8, partner='Kaela', happened=['Kaela shot the deserter where he knelt.'], module='tar_m02ac')
        view = dict(touches='', thought='He begged.', feeling='disapprove', matters=2, shaken='no', toward='neither', say='')
        self.controller._take_appraisal(seen, view)
        bond = self.profile.snapshot()['bond']
        self.assertEqual((bond['regard'], bond['trust']), (48, 25))
        self.assertEqual(bond['moves'][-1]['cause'], 'You saw what Kaela did: Kaela shot the deserter where he knelt.')
        self.controller._take_appraisal(seen, dict(view, matters=3))
        bond = self.profile.snapshot()['bond']
        self.assertEqual((bond['regard'], bond['trust']), (45, 23))
        self.controller._take_appraisal(dict(seen, shift=8), dict(view, feeling='approve', matters=3))
        bond = self.profile.snapshot()['bond']
        self.assertEqual((bond['regard'], bond['trust']), (48, 24))

    def test_a_deed_they_were_indifferent_to_or_that_did_not_matter_moves_nothing(self):
        seen = dict(shift=-8, partner='Kaela', happened=['Kaela haggled.'], module='tar_m02ac')
        for feeling, matters in (('indifferent', 3), ('mixed', 3), ('disapprove', 0)):
            self.controller._take_appraisal(seen, dict(touches='', thought='So?', feeling=feeling, matters=matters, shaken='no',
                                                       toward='neither', say=''))
        self.assertEqual(self.profile.snapshot()['bond']['moves'], [])


if __name__ == '__main__':
    unittest.main()
