"""What they have set their heart on: a goal the game can prove (the owner's ruling, 2026-11-14).

The companion is random every time, so no quest is written in advance. A goal is made only of facts the game already
reports, from a short menu, filled in at random. Code chooses it and counts it; the model gives the reason once, from
their written life, and afterwards only voices it. Two kinds so far: reach a world, and stand together through a
number of fights with neither of the two going down."""
import json
from pathlib import Path
import random
import sys
import time
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_any_model import Line as Wire, reply  # noqa: E402
from test_character_sheet import GAME_ID, sheet, temp_dir  # noqa: E402
from test_life import who  # noqa: E402
from test_plan import InPlay, Planner  # noqa: E402

from kotor_player2 import goal as goals  # noqa: E402
from kotor_player2.controller import ARRIVAL_SETTLE, GOAL_OWED, GOAL_TRUST  # noqa: E402
from kotor_player2.persona import briefing  # noqa: E402
from kotor_player2.player2 import Player2Client, Player2Error  # noqa: E402
from kotor_player2.profile import ProfileStore, debt  # noqa: E402
from kotor_player2.record import PLANETS, Record  # noqa: E402
from kotor_player2.witness import Witness  # noqa: E402

WHY = 'My brother talked about the dunes his whole last leave. I want to see what he saw.'
REACH = dict(kind='reach', place='Tatooine', count=None)
STAND = dict(kind='stand', place=None, count=5)
SAID = 'So this is it. He said the light was different here. He was right.'


class Picks:
    """Stands in for chance: gives the prepared picks in turn, and keeps what each was chosen from."""
    def __init__(self, *picks):
        self.picks, self.offered = list(picks), []

    def choice(self, options):
        self.offered.append(tuple(options))
        pick = self.picks.pop(0)
        assert pick in options, (pick, options)
        return pick


class TheMenu(unittest.TestCase):
    def test_every_place_is_one_of_the_games_own_worlds_and_none_is_where_the_story_begins_or_ends(self):
        worlds = {name for _, name in PLANETS}
        self.assertTrue(set(goals.REACH_PLACES) <= worlds)
        for kept_back in ('the Endar Spire', 'Taris', 'the Ebon Hawk', 'the Star Forge', 'the Unknown World', 'the Leviathan'):
            self.assertNotIn(kept_back, goals.REACH_PLACES)

    def test_a_world_they_stand_on_have_been_to_or_come_from_is_not_somewhere_to_set_out_for(self):
        rng = Picks('reach', 'Kashyyyk')
        self.assertEqual(goals.choose(rng, here='Dantooine', been=['Taris', 'tatooine'], homeworld='Manaan'),
                         dict(kind='reach', place='Kashyyyk', count=None))
        self.assertEqual(rng.offered, [goals.KINDS, ('Kashyyyk', 'Korriban')])

    def test_with_nowhere_left_to_go_they_are_given_a_stand(self):
        rng = Picks(8)
        self.assertEqual(goals.choose(rng, been=goals.REACH_PLACES), dict(kind='stand', place=None, count=8))
        self.assertEqual(rng.offered, [goals.STAND_COUNTS])

    def test_left_to_chance_both_kinds_come_up_and_each_is_a_goal(self):
        rng = random.Random(7)
        made = [goals.choose(rng, here='the Endar Spire', homeworld='Telos') for _ in range(40)]
        self.assertEqual({goal['kind'] for goal in made}, set(goals.KINDS))
        for chosen in made:
            self.assertIsNotNone(goals.first_goal(chosen, WHY))

    def test_what_is_not_a_goal_is_not_kept_and_a_count_never_runs_past_its_end(self):
        for junk in (None, 'reach', {}, dict(kind='marry'), dict(kind='reach', place='Alderaan'), dict(kind='stand', count=0),
                     dict(kind='stand', count='five'), dict(kind='stand', count=True)):
            self.assertIsNone(goals.clean_goal(junk), junk)
        self.assertEqual(goals.clean_goal(dict(STAND, progress=9))['progress'], 5)
        self.assertEqual(goals.clean_goal(dict(STAND, progress=2, done=True))['progress'], 5)
        self.assertEqual(goals.first_goal(REACH, '  It   matters. ', played=61.4),
                         dict(kind='reach', place='Tatooine', count=None, why='It matters.', progress=0, done=False, played=61))


class WhatTheyRead(unittest.TestCase):
    def test_it_is_in_front_of_them_with_how_it_stands_and_no_further(self):
        text = '\n'.join(goals.goal_lines(goals.first_goal(REACH, WHY)))
        self.assertIn('WHAT YOU HAVE SET YOUR HEART ON', text)
        self.assertIn('To reach Tatooine with your partner. Why: ' + WHY, text)
        self.assertIn('You have not got there yet.', text)
        self.assertIn('it is yours, not a task your partner gave you', text)
        counted = '\n'.join(goals.goal_lines(dict(goals.first_goal(STAND, WHY), progress=3)))
        self.assertIn('To come through five fights beside your partner with neither of you going down.', counted)
        self.assertIn('So far: 3 of 5.', counted)

    def test_done_it_is_behind_them_and_never_something_still_to_do(self):
        """Seen on the free model, 2026-11-14: told only "It is done" beneath the goal, asked what they still wanted
        they named it again."""
        reached = '\n'.join(goals.goal_lines(dict(goals.first_goal(REACH, WHY), done=True)))
        self.assertIn('WHAT YOU HAD SET YOUR HEART ON, AND NOW HAVE', reached)
        self.assertIn('Never speak of it as something still to do or still wanted', reached)
        self.assertIn('You wanted to reach Tatooine with your partner, and you have: they brought you there. Why it mattered: ' + WHY, reached)
        self.assertNotIn('WHAT YOU HAVE SET YOUR HEART ON', reached)
        self.assertNotIn('not got there yet', reached)
        stood = '\n'.join(goals.goal_lines(dict(goals.first_goal(STAND, WHY), done=True)))
        self.assertIn('You wanted to come through five fights beside your partner with neither of you going down, and you have.', stood)
        self.assertNotIn('So far', stood)

    def test_it_follows_what_they_want_and_one_with_none_reads_nothing_of_it(self):
        text = briefing(who(goal=goals.first_goal(REACH, WHY)))
        self.assertLess(text.index('WHAT YOU WANT'), text.index('WHAT YOU HAVE SET YOUR HEART ON'))
        self.assertLess(text.index('WHAT YOU HAVE SET YOUR HEART ON'), text.index('WHAT YOU NEED FROM A TRAVELLING PARTNER'))
        self.assertIn('WHAT YOU HAD SET YOUR HEART ON, AND NOW HAVE', briefing(who(goal=dict(goals.first_goal(REACH, WHY), done=True))))
        self.assertNotIn('SET YOUR HEART', briefing(who()))
        self.assertEqual(goals.goal_lines(None), [])


class TheReason(unittest.TestCase):
    def test_code_chose_it_and_they_are_asked_only_why_from_their_life_as_written(self):
        system, user = (m['content'] for m in goals.goal_messages(who(), REACH))
        self.assertIn('it is this: to reach Tatooine with your partner', system)
        self.assertIn('It must follow from your past, your loss and what you want as they are written below', system)
        self.assertIn('Bring in no person, event or promise that is not written there', system)
        self.assertIn('do not say you have done it or been there already', system)
        # Seen on the free model, 2026-11-14: "Tatooine is the only world that might hold those answers" (of a lost brother).
        self.assertIn('do not say that anyone or any answer from your past is waiting there or will be found by it', system)
        self.assertIn('WHO YOU ARE', system)
        self.assertEqual(user, 'Why does it matter to you?')
        self.assertIn('to come through eight fights beside your partner', goals.goal_messages(who(), dict(STAND, count=8))[0]['content'])

    def test_the_call_gives_the_reason_tidied_and_no_reason_is_a_failure(self):
        client = Player2Client(GAME_ID, opener=Wire(reply(json.dumps(dict(why='  He talked  of the dunes. ')))))
        self.assertEqual(client.state_goal(who(), REACH), 'He talked of the dunes.')
        empty = reply(json.dumps(dict(why='')))
        with self.assertRaises(Player2Error):
            Player2Client(GAME_ID, opener=Wire(empty, empty, empty)).state_goal(who(), REACH)


class Kept(unittest.TestCase):
    def setUp(self):
        self.temp = temp_dir()
        self.profile = ProfileStore(Path(self.temp.name) / 'profile.json')
        self.profile.set_sheet(sheet())

    def tearDown(self):
        self.temp.cleanup()

    def test_it_is_given_once_and_stays_theirs(self):
        self.assertIsNone(self.profile.snapshot()['goal'])
        self.assertEqual(self.profile.set_goal(goals.first_goal(REACH, WHY))['place'], 'Tatooine')
        self.assertIsNone(self.profile.set_goal(goals.first_goal(STAND, WHY)))
        self.assertIsNone(self.profile.set_goal('to be rich'))
        self.assertEqual(ProfileStore(self.profile.path).snapshot()['goal']['place'], 'Tatooine')

    def test_a_new_person_has_none(self):
        self.profile.set_goal(goals.first_goal(REACH, WHY))
        self.profile.set_sheet(sheet())
        self.assertIsNone(self.profile.snapshot()['goal'])

    def test_a_stand_is_counted_to_its_end_and_any_goal_is_done_once(self):
        self.assertIsNone(self.profile.goal_step())                                     # nothing to count
        self.profile.set_goal(goals.first_goal(dict(STAND, count=2), WHY))
        self.assertEqual([self.profile.goal_step()['progress'] for _ in range(3)], [1, 2, 2])
        self.assertEqual(self.profile.goal_done()['done'], True)
        self.assertIsNone(self.profile.goal_done())
        self.assertIsNone(self.profile.goal_step())

    def test_a_place_is_not_counted(self):
        self.profile.set_goal(goals.first_goal(REACH, WHY))
        self.assertIsNone(self.profile.goal_step())

    def test_a_file_holding_something_that_is_not_a_goal_is_read_as_none(self):
        data = json.loads(self.profile.path.read_text(encoding='utf-8'))
        data['goal'] = dict(kind='reach', place='Alderaan')
        self.profile.path.write_text(json.dumps(data), encoding='utf-8')
        self.assertIsNone(ProfileStore(self.profile.path).snapshot()['goal'])


class WhatCounts(unittest.TestCase):
    def fight(self, **facts):
        return dict(dict(enemies=2, defeated=2, fell=[], leader='Kaela'), **facts)

    def test_a_fight_counts_when_the_other_side_lost_someone_and_neither_of_the_two_went_down(self):
        goal = goals.first_goal(STAND, WHY)
        self.assertTrue(goals.fight_counts(goal, self.fight(), 'Dessa', 'Kaela'))
        self.assertTrue(goals.fight_counts(goal, self.fight(fell=['Carth']), 'Dessa', 'Kaela'))     # it is about the two of them
        self.assertFalse(goals.fight_counts(goal, self.fight(fell=['Dessa']), 'Dessa', 'Kaela'))
        self.assertFalse(goals.fight_counts(goal, self.fight(fell=['Kaela']), 'Dessa', 'Kaela'))
        self.assertFalse(goals.fight_counts(goal, self.fight(defeated=0), 'Dessa', 'Kaela'))        # walked away from: not come through

    def test_what_the_game_did_not_say_is_not_counted(self):
        goal = goals.first_goal(STAND, WHY)
        self.assertFalse(goals.fight_counts(goal, dict(enemies=2, defeated=2), 'Dessa', 'Kaela'))   # written before the fallen were kept
        self.assertFalse(goals.fight_counts(goal, self.fight(), 'Dessa', ''))                       # nobody known to be beside them
        self.assertFalse(goals.fight_counts(goal, None, 'Dessa', 'Kaela'))
        self.assertFalse(goals.fight_counts(goals.first_goal(REACH, WHY), self.fight(), 'Dessa', 'Kaela'))
        self.assertFalse(goals.fight_counts(dict(goal, done=True), self.fight(), 'Dessa', 'Kaela'))

    def test_only_the_world_they_set_out_for_is_an_arrival(self):
        goal = goals.first_goal(REACH, WHY)
        self.assertTrue(goals.arrived(goal, 'Tatooine'))
        for elsewhere in ('Taris', '', None):
            self.assertFalse(goals.arrived(goal, elsewhere))
        self.assertFalse(goals.arrived(dict(goal, done=True), 'Tatooine'))
        self.assertFalse(goals.arrived(goals.first_goal(STAND, WHY), 'Tatooine'))
        self.assertFalse(goals.arrived(None, 'Tatooine'))


class TheWitnessSaysWhoFell(unittest.TestCase):
    def setUp(self):
        self.temp = temp_dir()
        self.record = Record(Path(self.temp.name) / 'record.sqlite')
        self.witness = Witness(self.record, 'Dessa')

    def tearDown(self):
        self.record.close()
        self.temp.cleanup()

    def host(self, fighting, soldier_hp, own_hp=8):
        soldier = dict(id=332, name='Sith Soldier', type='creature', hostile=True, hp=soldier_hp, dead=soldier_hp <= 0)
        return dict(module='end_m01aa', area='Command Module', screen='in_game', leader=2, conversation=None,
                    combat=[dict(actions=[dict(attacker=332, target=2)])] if fighting else [],
                    party=[dict(id=2, name='Kaela', hp=6, maxhp=6, level=1, inCombat=fighting, dead=False)],
                    nearby=[soldier, dict(id=340, name='Dessa', type='creature', hp=own_hp, dead=own_hp <= 0)])

    def fought(self, own_hp=8):
        self.witness.see(self.host(True, 2, own_hp), None, own_id=340)
        for _ in range(5):
            self.witness.see(self.host(False, 0), None, own_id=340)
        return self.record.select(kinds=('fight',), limit=1)[0]['source']

    def test_a_fight_is_written_with_who_fell_how_many_went_down_and_who_led(self):
        self.assertEqual(self.fought(), dict(enemies=1, defeated=1, fell=[], leader='Kaela'))

    def test_one_who_went_down_in_it_is_named(self):
        self.assertEqual(self.fought(own_hp=0)['fell'], ['Dessa'])

    def test_they_are_named_as_themselves_though_the_game_renames_a_body(self):
        """Seen in a hidden game, 2026-11-14: "Fought three Sith Soldiers. All of them went down. Remains fell during
        it." It was the companion who fell, and a fight they fell in would have counted as come through."""
        self.witness.see(self.host(True, 2), None, own_id=340)
        body = self.host(True, 2, own_hp=0)
        body['nearby'][1]['name'] = 'Remains'
        self.witness.see(body, None, own_id=340)
        for _ in range(5):
            self.witness.see(self.host(False, 0), None, own_id=340)
        entry = self.record.select(kinds=('fight',), limit=1)[0]
        self.assertEqual(entry['source']['fell'], ['Dessa'])
        self.assertIn('Dessa fell during it.', entry['text'])
        self.assertFalse(goals.fight_counts(goals.first_goal(STAND, WHY), entry['source'], 'Dessa', 'Kaela'))

    def test_a_party_member_keeps_the_name_they_had_on_their_feet(self):
        def host(fighting, carth_hp, soldier_hp=2):
            seen = self.host(fighting, soldier_hp)
            seen['party'].append(dict(id=5, name='Carth' if carth_hp > 0 else 'Remains', hp=carth_hp, maxhp=10, level=3,
                                      inCombat=fighting, dead=carth_hp <= 0))
            return seen
        self.witness.see(host(True, 10), None, own_id=340)
        self.witness.see(host(True, 0), None, own_id=340)
        for _ in range(5):
            self.witness.see(host(False, 0, 0), None, own_id=340)
        self.assertEqual(self.record.select(kinds=('fight',), limit=1)[0]['source']['fell'], ['Carth'])


class TheWitnessKnowsWhoTheFightWasWith(unittest.TestCase):
    """Seen in a hidden game, 2026-11-14: one Sith soldier was fought and beaten, and it was written down as "Fought
    two Sith Soldiers and a Remains. A remains went down." The game renames the dead and keeps them in its list, and
    two soldiers duelling in another room were hostile and near."""
    def setUp(self):
        self.temp = temp_dir()
        self.record = Record(Path(self.temp.name) / 'record.sqlite')
        self.witness = Witness(self.record, 'Dessa')

    def tearDown(self):
        self.record.close()
        self.temp.cleanup()

    def host(self, fighting=False, enemy=None, rounds=(), more=()):
        duellists = [dict(id=i, name='Sith Soldier', type='creature', hostile=True, hp=18, dead=False) for i in (59, 62)]
        return dict(module='end_m01aa', area='Command Module', screen='in_game', leader=2, conversation=None,
                    combat=[dict(actions=[dict(attacker=a, target=t) for a, t in rounds])] if rounds else [],
                    party=[dict(id=2, name='Kaela', hp=6, maxhp=6, level=1, inCombat=fighting, dead=False)],
                    nearby=duellists + ([enemy] if enemy else []) + list(more))

    def soldier(self, number=340, hp=2):
        return dict(id=number, name='Sith Soldier' if hp > 0 else 'Remains', type='creature', hostile=True, hp=hp, dead=hp <= 0,
                    attackTarget=2)

    def see(self, *hosts):
        for host in hosts:
            self.witness.see(host, None, own_id=338)

    def last(self):
        entry = self.record.select(kinds=('fight',), limit=1)[0]
        return entry['text'], entry['source']

    def calm(self, *left):
        self.see(*[self.host(more=left) for _ in range(4)])

    def test_the_beaten_keep_their_name_and_bystanders_were_not_in_it(self):
        self.see(self.host(enemy=self.soldier()),                                             # hostile and near, before anything
                 self.host(True, self.soldier(), rounds=[(340, 2), (338, 340)]),
                 self.host(False, self.soldier(hp=0)))
        self.calm()
        text, facts = self.last()
        self.assertIn('Fought a Sith Soldier at Command Module. All of them went down.', text)
        self.assertNotIn('Remains', text)
        self.assertEqual((facts['enemies'], facts['defeated']), (1, 1))

    def test_one_beaten_before_they_were_seen_fighting_is_still_who_they_were(self):
        self.see(self.host(enemy=self.soldier()),                                             # seen alive, no fight yet
                 self.host(True, self.soldier(hp=0)))                                         # and dead by the time one shows
        self.calm()
        self.assertIn('Fought a Sith Soldier at Command Module. All of them went down.', self.last()[0])

    def test_what_is_left_of_the_last_fight_is_no_enemy_of_the_next(self):
        body = self.soldier(hp=0)
        self.see(self.host(enemy=self.soldier()), self.host(True, self.soldier(), rounds=[(340, 2)]), self.host(False, body))
        self.calm(body)
        self.see(self.host(enemy=self.soldier(343), more=[body]), self.host(True, self.soldier(343), rounds=[(343, 2)], more=[body]),
                 self.host(False, self.soldier(343, hp=0), more=[body]))
        self.calm(body)
        text, facts = self.last()
        self.assertIn('Fought a Sith Soldier at Command Module. All of them went down.', text)
        self.assertEqual((facts['enemies'], facts['defeated']), (1, 1))

    def test_a_body_that_was_lying_there_all_along_is_nobody_they_fought(self):
        old = dict(id=77, name='Remains', type='creature', hostile=True, hp=0, dead=True)
        self.see(self.host(enemy=self.soldier(), more=[old]), self.host(True, self.soldier(), rounds=[(340, 2)], more=[old]),
                 self.host(False, self.soldier(hp=0), more=[old]))
        self.calm(old)
        self.assertEqual(self.last()[1]['enemies'], 1)

    def test_with_no_word_of_who_struck_whom_everyone_hostile_who_was_there_is_named_as_before(self):
        plain = dict(id=340, name='Sith Soldier', type='creature', hostile=True, hp=2, dead=False)
        self.see(self.host(True, plain), self.host(False, dict(plain, hp=0, dead=True)))
        self.calm()
        text, facts = self.last()
        self.assertIn('Fought three Sith Soldiers at Command Module. A Sith Soldier went down.', text)
        self.assertEqual((facts['enemies'], facts['defeated']), (3, 1))


class Dreamer(Planner):
    """Stands in for Player2: gives the reason for a goal and a line when it is done, and keeps what it was asked."""
    asked, spoken, fails = [], [], False

    def state_goal(self, profile, chosen):
        Dreamer.asked.append(dict(chosen))
        if Dreamer.fails:
            raise Player2Error('Player2 did not answer.')
        return WHY

    def speak_first(self, profile, occasion, recent=(), partner=''):
        Dreamer.spoken.append((occasion, partner))
        return SAID


class WithAGoal(unittest.TestCase):
    """A companion in play beside Kaela, on the Endar Spire, whose goal is chosen by the test. (The list tests'
    companion, without those tests.)"""
    picks = ('reach', 'Tatooine')
    tearDown, look, noted = InPlay.tearDown, InPlay.look, InPlay.noted

    def setUp(self):
        InPlay.setUp(self)
        Dreamer.asked, Dreamer.spoken, Dreamer.fails = [], [], False
        seen = self.bridge.observe
        self.bridge.observe = lambda: dict(seen(), leader=dict(id=2, name='Kaela'))
        self.shown = []
        self.bridge.hint = lambda text, seconds=14: self.shown.append(text) or True
        self.controller.hinted = True
        self.controller.client_factory = Dreamer
        self.controller.goal_rng = self.rng = Picks(*self.picks)
        self.controller.last_goal_try = float('-inf')        # the mind before this one could not be asked
        self.name = self.profile.snapshot()['name']

    def later_look(self, ticks=1):
        for _ in range(ticks):
            self.controller.notice_after = 0.0
            if self.controller.goal_to_say:
                self.controller.goal_to_say['after'] = 0.0      # the new place has had its moment to be drawn
            self.look()

    def goal(self):
        return self.profile.snapshot()['goal']

    def fight(self, fell=(), defeated=2):
        self.controller._memory().append('fight', 'Fought two Sith Soldiers at the Command Module.', how='saw', module='end_m01aa',
                                         source=dict(enemies=2, defeated=defeated, fell=list(fell), leader='Kaela'))


class GivenOnce(WithAGoal):
    def test_code_chooses_it_from_what_the_game_can_offer_and_they_are_asked_once_why(self):
        self.later_look(3)
        self.assertEqual(Dreamer.asked, [REACH])
        self.assertEqual(self.rng.offered, [goals.KINDS, goals.REACH_PLACES])
        self.assertEqual((self.goal()['place'], self.goal()['why'], self.goal()['done']), ('Tatooine', WHY, False))
        self.assertEqual(self.shown, [f'{self.name} has set their heart on reaching Tatooine.'])
        self.assertEqual(len(self.profile.snapshot()['history']), 0)                    # nothing was said by anyone
        self.assertIn('To reach Tatooine with your partner. Why: ' + WHY, briefing(self.profile.snapshot()))

    def test_a_world_their_record_already_has_is_not_offered(self):
        self.controller._memory().append('arrival', 'Arrived at Anchorhead on Tatooine.', how='saw', module='tat_m17aa')
        self.rng.picks = ['reach', 'Manaan']
        self.later_look()
        self.assertNotIn('Tatooine', self.rng.offered[1])
        self.assertEqual(self.goal()['place'], 'Manaan')

    def test_not_before_they_have_introduced_themselves(self):
        with self.profile.lock:
            self.profile.data['introduced'] = False
        self.controller.last_think = float('inf')            # and they are not introducing themselves in this test
        self.later_look()
        self.assertEqual((Dreamer.asked, self.goal()), ([], None))

    def test_unanswered_they_have_none_and_are_asked_again_later(self):
        Dreamer.fails = True
        self.later_look(2)
        self.assertEqual((len(Dreamer.asked), self.goal(), self.shown), (1, None, []))
        Dreamer.fails = False
        self.rng.picks = ['reach', 'Tatooine']
        self.controller.last_goal_try -= 120
        self.later_look()
        self.assertEqual(self.goal()['place'], 'Tatooine')

    def test_a_mind_that_cannot_be_asked_is_not(self):
        self.controller.client_factory = Planner
        self.later_look()
        self.assertIsNone(self.goal())


class ReachingThePlace(WithAGoal):
    def setUp(self):
        super().setUp()
        self.later_look(2)
        self.shown.clear()

    def test_the_game_reports_them_there_and_it_is_done(self):
        self.bridge.module = 'tar_m02aa'
        self.later_look()
        self.assertFalse(self.goal()['done'])                                           # Taris is not Tatooine
        self.bridge.module = 'tat_m17aa'
        self.later_look(3)
        self.assertTrue(self.goal()['done'])
        owed = debt(self.profile.snapshot()['bond'])
        self.assertEqual((owed['balance'], owed['to_partner']),
                         (GOAL_OWED, ['They brought you to Tatooine, where you had set your heart on going.']))
        self.assertIn(f'{self.name} reached Tatooine with Kaela, which {self.name} had set their heart on.', self.noted())
        self.assertEqual(self.shown[0], f'{self.name} has reached Tatooine, as they set out to.')
        self.assertIn(f'{self.name} owes you for that.', self.shown)

    def test_they_are_given_the_opening_to_speak_of_it_once_and_what_they_say_is_said(self):
        self.bridge.module = 'tat_m17aa'
        self.later_look(3)
        self.assertEqual(len(Dreamer.spoken), 1)
        occasion, partner = Dreamer.spoken[0]
        self.assertIn('You have just arrived on Tatooine with Kaela: the place you had set your heart on reaching.', occasion)
        self.assertIn('Why it mattered to you: ' + WHY, occasion)
        self.assertEqual(partner, 'Kaela')
        history = self.profile.snapshot()['history']
        self.assertEqual((history[-2]['content'], history[-1]['content']),
                         ('[Nobody had spoken to you. You spoke first, about something you had set your heart on, now done.]', SAID))
        self.assertIn('You wanted to reach Tatooine with your partner, and you have', briefing(self.profile.snapshot()))

    def test_the_telling_waits_until_the_new_place_can_be_seen(self):
        """Seen in a hidden game: the game reports the new world while its screen is still black."""
        self.bridge.module = 'tat_m17aa'
        self.look()
        self.look()
        self.assertTrue(self.goal()['done'])
        self.assertEqual((self.shown, Dreamer.spoken), ([], []))
        self.assertGreater(self.controller.notice_after, time.monotonic() + ARRIVAL_SETTLE - 2)
        self.later_look(3)
        self.assertEqual((self.shown[0], len(Dreamer.spoken)), (f'{self.name} has reached Tatooine, as they set out to.', 1))

    def test_it_is_done_once_however_long_they_stay(self):
        self.bridge.module = 'tat_m17aa'
        self.later_look(4)
        self.bridge.module = 'tat_m18aa'
        self.later_look(2)
        self.assertEqual((debt(self.profile.snapshot()['bond'])['balance'], len(Dreamer.spoken)), (GOAL_OWED, 1))
        self.assertEqual(self.shown.count(f'{self.name} has reached Tatooine, as they set out to.'), 1)

    def test_one_who_never_speaks_first_says_nothing_and_the_player_is_still_told(self):
        self.profile.configure({'speaks_first': 'never'})
        self.bridge.module = 'tat_m17aa'
        self.later_look(3)
        self.assertEqual(Dreamer.spoken, [])
        self.assertIn(f'{self.name} has reached Tatooine, as they set out to.', self.shown)

    def test_away_from_their_partner_nothing_is_reached(self):
        self.bridge.away, self.bridge.module = True, 'tat_m17aa'
        self.later_look()
        self.assertFalse(self.goal()['done'])


class StandingTogether(WithAGoal):
    picks = ('stand', 5)

    def setUp(self):
        super().setUp()
        self.later_look(2)
        self.assertEqual(self.shown, [f'{self.name} means to come through five fights beside you, neither of you falling.'])
        self.shown.clear()

    def test_a_fight_come_through_side_by_side_is_counted_and_the_player_is_told(self):
        self.fight()
        self.later_look(3)
        self.assertEqual(self.goal()['progress'], 1)
        self.assertIn(f'{self.name}: 1 of 5 fights come through beside you.', self.shown)
        self.assertIn('So far: 1 of 5.', briefing(self.profile.snapshot()))

    def test_a_fight_in_which_either_went_down_or_nobody_was_beaten_is_not(self):
        for fell, defeated in ((['Kaela'], 2), ([self.name], 2), ([], 0)):
            self.fight(fell, defeated)
            self.later_look()
        self.assertEqual(self.goal()['progress'], 0)

    def test_two_fights_ended_between_looks_are_both_counted(self):
        self.fight()
        self.fight()
        self.later_look()
        self.assertEqual(self.goal()['progress'], 2)

    def test_the_last_of_them_finishes_it_with_trust_earned_and_they_speak_of_it(self):
        for _ in range(4):
            self.fight()
            self.later_look()
        before = self.profile.snapshot()['bond']['trust']
        self.shown.clear()
        self.fight()
        self.later_look(4)
        goal, bond = self.goal(), self.profile.snapshot()['bond']
        self.assertEqual((goal['done'], goal['progress']), (True, 5))
        earned = next(m for m in bond['moves'] if 'five fights beside them' in m['cause'])
        self.assertEqual((earned['now'] - earned['was'], bond['trust'] >= before + GOAL_TRUST), (GOAL_TRUST, True))
        self.assertIn(f'{self.name} has come through five fights beside you, as they set out to.', self.shown)
        self.assertNotIn(f'{self.name}: 5 of 5 fights come through beside you.', self.shown)
        self.assertIn(f'{self.name} and Kaela came through five fights side by side with neither going down, which {self.name} had set out to do.',
                      self.noted())
        self.assertIn('The fight that has just ended was the fifth you and Kaela have come through side by side', Dreamer.spoken[0][0])
        self.fight()
        self.later_look(2)
        self.assertEqual((self.goal()['progress'], len(Dreamer.spoken)), (5, 1))        # and it is over: nothing more is counted


class WhatThePlayerIsTold(unittest.TestCase):
    def test_each_line_fits_the_games_notice_bar(self):
        for chosen in (dict(kind='reach', place=place, count=None) for place in goals.REACH_PLACES):
            goal = goals.first_goal(chosen, WHY)
            for line in (goals.given_notice('Wrenavodaria', goal), goals.done_notice('Wrenavodaria', goal)):
                self.assertLessEqual(len(line), 90, line)
        for count in goals.STAND_COUNTS:
            goal = dict(goals.first_goal(dict(STAND, count=count), WHY), progress=count - 1)
            for line in (goals.given_notice('Wrenavodaria', goal), goals.progress_notice('Wrenavodaria', goal),
                         goals.done_notice('Wrenavodaria', goal)):
                self.assertLessEqual(len(line), 90, line)


if __name__ == '__main__':
    unittest.main()
