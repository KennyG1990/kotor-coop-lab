"""The companion's build: level-ups and equipment chosen by them, or by the player, and always legal."""
import copy
from pathlib import Path
import time
import unittest

from kotor_player2.build import (format_choice, gear_line, gear_request, gear_stamp, legal_gear_changes,
                                 legal_level_choice, level_line, level_request, parse_choice, plain_gear_changes,
                                 wearable)
from kotor_player2.controller import Controller
from kotor_player2.player2 import GEAR_SCHEMA, LEVEL_SCHEMA, Player2Client, Player2Error
from kotor_player2.profile import ProfileStore
from test_character_sheet import GAME_ID, Guest, sheet, temp_dir


def options(level=2, ability_due=False, feat_choices=1, power_choices=0, points=5, recommended='c2|a-1|s2:5|f113|p'):
    """What the engine reports for a scoundrel's next level (the shape cooplevelupoptions prints)."""
    names = ('computeruse', 'demolitions', 'stealth', 'awareness', 'persuade', 'repair', 'security', 'treatinjury')
    class_skills = {1, 2, 3, 4, 6}
    return {
        'class': 2, 'className': 'Scoundrel', 'level': level,
        'ability': dict(due=ability_due, scores=[dict(id=i, name=n, score=10 + i) for i, n in enumerate(
            ('strength', 'dexterity', 'constitution', 'intelligence', 'wisdom', 'charisma'))]),
        'skills': dict(points=points, list=[dict(id=i, name=n, rank=0, cost=1 if i in class_skills else 2,
                                                 cap=level + 3 if i in class_skills else (level + 3) // 2,
                                                 classSkill=i in class_skills) for i, n in enumerate(names)]),
        'feats': dict(choices=feat_choices, candidates=[dict(id=84, name='Toughness', description='More vitality.'),
                                                        dict(id=113, name='Dueling', description='One weapon.'),
                                                        dict(id=9, name='Power Blast', description='A heavy shot.')]),
        'powers': dict(choices=power_choices, candidates=[dict(id=20, name='Cure', description='Heals.'),
                                                          dict(id=31, name='Stun', description='Stops.')]),
        'recommended': recommended}


def gear(bag=None, on=None):
    """What the engine reports for their equipment (the shape coopgear prints)."""
    names = {0: 'head', 1: 'body', 3: 'hands', 4: 'main hand', 5: 'off hand', 7: 'left arm', 8: 'right arm',
             9: 'implant', 10: 'belt'}
    on = {1: dict(tpl='g_a_clothes01', name='Clothing', description='Plain clothes.')} if on is None else on
    slots = [dict(slot=s, name=n, **({'item': on[s]} if s in on else {})) for s, n in names.items()]
    bag = bag if bag is not None else [
        dict(tpl='g_w_blstrpstl001', name='Blaster Pistol', description='A common sidearm.', stack=1, slots=[4, 5]),
        dict(tpl='g_w_vbroshort01', name='Vibroblade', description='A short blade.', stack=1, slots=[4, 5]),
        dict(tpl='g_i_medeqpmnt01', name='Medpac', description='Heals wounds.', stack=3, slots=[]),
        dict(tpl='g_a_class8001', name='Heavy Battle Armor', description='Thick plate.', stack=1, slots=[],
             cannot='needs training this character does not have'),
        dict(tpl='g_a_class4001', name='Combat Suit', description='Light armour.', stack=1, slots=[1])]
    return dict(slots=slots, bag=bag)


class ChoiceText(unittest.TestCase):
    def test_a_choice_reads_back_as_it_was_written(self):
        text = format_choice(2, 5, {4: 2, 0: 1}, [84], [20, 31])
        self.assertEqual(text, 'c2|a5|s0:1,4:2|f84|p20,31')
        self.assertEqual(parse_choice(text), dict(clazz=2, ability=5, skills={0: 1, 4: 2}, feats=[84], powers=[20, 31]))
        self.assertEqual(parse_choice('c0|a-1|s|f|p'), dict(clazz=0, ability=-1, skills={}, feats=[], powers=[]))

    def test_anything_else_is_refused(self):
        for bad in ('', 'c2', 'c2|a|s|f|p', 'c2|a-1|s1:x|f|p', 'level up', None):
            with self.assertRaises(ValueError):
                parse_choice(bad)


class LevelChoices(unittest.TestCase):
    def test_no_picks_means_the_games_recommended_set(self):
        choice, summary = legal_level_choice(options(), None)
        self.assertEqual(choice, 'c2|a-1|s2:5|f113|p')
        self.assertFalse(summary['theirs'])
        self.assertEqual(level_line(summary), 'Level 2: Dueling; Stealth +5.')

    def test_their_own_picks_are_used_when_the_rules_allow_them(self):
        picked = dict(ability=None, skills=[dict(id=4, ranks=3), dict(id=6, ranks=2)], feats=[84], powers=[])
        choice, summary = legal_level_choice(options(), picked)
        self.assertEqual(choice, 'c2|a-1|s4:3,6:2|f84|p')
        self.assertTrue(summary['theirs'])
        self.assertEqual(summary['skills'], {'Persuade': 3, 'Security': 2})

    def test_points_are_never_overspent_and_never_wasted(self):
        # Six ranks asked of five points: five are bought. A cross-class skill costs two.
        choice, _ = legal_level_choice(options(), dict(skills=[dict(id=4, ranks=6)], feats=[], powers=[]))
        self.assertEqual(parse_choice(choice)['skills'], {4: 5})
        choice, _ = legal_level_choice(options(), dict(skills=[dict(id=0, ranks=9)], feats=[], powers=[]))
        spent = parse_choice(choice)['skills']
        self.assertEqual(spent[0], 2)                       # cap for a cross-class skill at level 2
        self.assertEqual(sum(spent.values()) - spent[0] + spent[0] * 2, 5)   # the fifth point went somewhere legal

    def test_a_cap_is_never_passed(self):
        opts = options(points=9)
        choice, _ = legal_level_choice(opts, dict(skills=[dict(id=2, ranks=9)], feats=[], powers=[]))
        self.assertEqual(parse_choice(choice)['skills'][2], 5)

    def test_an_ability_point_is_spent_only_when_one_is_due(self):
        choice, _ = legal_level_choice(options(), dict(ability=5, skills=[], feats=[], powers=[]))
        self.assertEqual(parse_choice(choice)['ability'], -1)
        due = options(level=4, ability_due=True, recommended='c2|a1|s2:5|f|p', feat_choices=0)
        choice, summary = legal_level_choice(due, dict(ability=5, skills=[], feats=[], powers=[]))
        self.assertEqual(parse_choice(choice)['ability'], 5)
        self.assertEqual(summary['ability'], 'Charisma')
        choice, _ = legal_level_choice(due, dict(ability=17, skills=[], feats=[], powers=[]))
        self.assertEqual(parse_choice(choice)['ability'], 1)      # nonsense falls back to the game's pick

    def test_feats_and_powers_come_only_from_the_candidates_and_fill_every_place(self):
        opts = options(feat_choices=2, power_choices=1, recommended='c2|a-1|s2:5|f113,84|p20')
        choice, summary = legal_level_choice(opts, dict(skills=[], feats=[9999, 9, 9, 'x'], powers=[77]))
        parsed = parse_choice(choice)
        self.assertEqual(parsed['feats'], [9, 113])               # theirs first, then the game's
        self.assertEqual(parsed['powers'], [20])
        self.assertEqual(summary['feats'], ['Power Blast', 'Dueling'])

    def test_a_careless_answer_never_breaks_the_choice(self):
        for junk in ({}, dict(skills='all of them'), dict(skills=[None, 3, dict(id='a', ranks=1)], feats=None, ability='str'),
                     dict(skills=[dict(id=2, ranks=-4)], feats=[True], powers=[False]), 'text', 7):
            choice, _ = legal_level_choice(options(), junk)
            parsed = parse_choice(choice)
            self.assertEqual(sum(parsed['skills'].values()), 5)
            self.assertEqual(len(parsed['feats']), 1)

    def test_the_request_lists_what_can_be_chosen_and_the_limits(self):
        text = level_request(options(level=4, ability_due=True, power_choices=1))
        for expected in ('level 4 (Scoundrel)', 'ABILITY: raise one', 'id 5 charisma: 15 (modifier +2); one more makes 16 (modifier +3)',
                         'rises only when the score reaches an even number', 'SKILLS: 5 point(s) to spend',
                         '"ranks" is how many ranks you ADD now', 'id 4 Persuade: you have 0; 1 point a rank; you may add up to 5',
                         'id 0 Computer Use: you have 0; 2 points a rank', '; you may add up to 2',
                         'FEATS: choose 1 by id', 'id 84 Toughness: More vitality.', 'FORCE POWERS: choose 1', 'id 31 Stun'):
            self.assertIn(expected, text)
        self.assertIn('FORCE POWERS: none this level', level_request(options()))

    def test_ranks_given_as_where_they_mean_to_end_are_read_as_that(self):
        """Seen on the free model over a run from level 1 to 20, 2026-11-15: asked how many ranks to add, it often gave
        the rank it meant to end at, for every skill it had. Read as ranks to add, the first skill named took
        every point; their reasons then spoke of skills they never got."""
        have = options()
        for skill in have['skills']['list']:
            skill.update(rank=dict(persuade=4, stealth=2).get(skill['name'], 0), cap=9)
        ids = {s['name']: s['id'] for s in have['skills']['list']}
        ends = [dict(id=s['id'], ranks=s['rank']) for s in have['skills']['list'] if s['name'] not in ('persuade', 'stealth')]
        choice, summary = legal_level_choice(have, dict(skills=[dict(id=ids['persuade'], ranks=6), dict(id=ids['stealth'], ranks=3)] + ends))
        self.assertEqual(set(summary['skills']), {'Persuade', 'Stealth'})          # not the first skill named, with every point
        self.assertGreaterEqual(summary['skills']['Persuade'], 2)
        self.assertGreaterEqual(summary['skills']['Stealth'], 1)
        self.assertEqual(sum(summary['skills'].values()), have['skills']['points'])
        self.assertFalse(summary['trimmed'])

    def test_ranks_that_can_be_ranks_to_add_are_still_read_as_that(self):
        have = options()
        ids = {s['name']: s['id'] for s in have['skills']['list']}
        _, summary = legal_level_choice(have, dict(skills=[dict(id=ids['persuade'], ranks=2), dict(id=ids['stealth'], ranks=1)]))
        self.assertEqual(summary['skills'].get('Persuade'), 2)
        self.assertGreaterEqual(summary['skills'].get('Stealth'), 1)
        self.assertFalse(summary['trimmed'])

    def test_asking_for_more_than_there_is_marks_what_was_sent_as_cut_down(self):
        have = options()
        ids = {s['name']: s['id'] for s in have['skills']['list']}
        _, summary = legal_level_choice(have, dict(skills=[dict(id=ids['persuade'], ranks=1), dict(id=ids['stealth'], ranks=10)]))
        self.assertTrue(summary['trimmed'])

    def test_points_left_over_go_to_what_they_are_practised_in_not_to_the_cheapest_skill(self):
        have = options()
        for skill in have['skills']['list']:
            skill.update(rank=dict(persuade=5, awareness=3).get(skill['name'], 0), cap=9, cost=1)
        ids = {s['name']: s['id'] for s in have['skills']['list']}
        _, summary = legal_level_choice(have, dict(skills=[dict(id=ids['persuade'], ranks=1)]))
        self.assertEqual(sum(summary['skills'].values()), have['skills']['points'])
        self.assertEqual(set(summary['skills']), {'Persuade', 'Awareness'})        # their trade, as their record shows it

    def test_an_ability_is_shown_with_what_one_more_point_does(self):
        text = level_request(options(level=4, ability_due=True))
        self.assertIn('id 0 strength: 10 (modifier +0); one more makes 11 (modifier +0)', text)   # an odd score changes nothing

    def test_the_schema_asks_for_every_part_and_a_reason(self):
        self.assertEqual(set(LEVEL_SCHEMA['required']), {'ability', 'skills', 'feats', 'powers', 'why'})
        self.assertFalse(LEVEL_SCHEMA['additionalProperties'])


class GearChoices(unittest.TestCase):
    def test_only_items_that_can_go_somewhere_are_offered(self):
        self.assertEqual([i['name'] for i in wearable(gear())], ['Blaster Pistol', 'Vibroblade', 'Combat Suit'])
        text = gear_request(gear())
        self.assertIn('slot 1 body: Clothing', text)
        self.assertIn('slot 4 main hand: nothing', text)
        self.assertIn('item 1 Blaster Pistol (fits slot 4 main hand, 5 off hand)', text)
        self.assertIn('Heavy Battle Armor: needs training this character does not have', text)
        self.assertNotIn('Medpac', text)

    def test_a_pick_is_kept_only_where_the_game_lets_the_item_go(self):
        picked = dict(changes=[dict(slot=4, item=2), dict(slot=1, item=3), dict(slot=0, item=1), dict(slot=4, item=1),
                               dict(slot=5, item=9), dict(slot=99, item=1), 'sword', dict(slot='4', item=1)])
        changes = legal_gear_changes(gear(), picked)
        self.assertEqual(changes, [dict(slot=1, tpl='g_a_class4001', name='Combat Suit'),
                                   dict(slot=4, tpl='g_w_vbroshort01', name='Vibroblade')])
        self.assertEqual(gear_line(changes), 'Combat Suit in body; Vibroblade in main hand.')

    def test_one_item_is_not_put_in_two_places(self):
        changes = legal_gear_changes(gear(), dict(changes=[dict(slot=4, item=1), dict(slot=5, item=1)]))
        self.assertEqual([c['slot'] for c in changes], [4])

    def test_taking_off_works_except_for_clothes_and_empty_slots(self):
        wearing = gear(on={1: dict(tpl='g_a_clothes01', name='Clothing', description=''),
                           4: dict(tpl='g_w_blstrpstl001', name='Blaster Pistol', description='')}, bag=[])
        changes = legal_gear_changes(wearing, dict(changes=[dict(slot=1, item=0), dict(slot=4, item=0), dict(slot=5, item=0)]))
        self.assertEqual(changes, [dict(slot=4, tpl=None, name='Blaster Pistol')])
        self.assertEqual(gear_line(changes), 'took off Blaster Pistol.')

    def test_what_is_already_on_is_not_put_on_again_and_nothing_means_nothing(self):
        wearing = gear(on={1: dict(tpl='g_a_class4001', name='Combat Suit', description='')})
        self.assertEqual(legal_gear_changes(wearing, dict(changes=[dict(slot=1, item=3)])), [])
        self.assertEqual(legal_gear_changes(gear(), dict(changes=[])), [])
        self.assertEqual(legal_gear_changes(gear(), None), [])

    def test_without_a_mind_to_ask_only_empty_hands_are_filled(self):
        self.assertEqual(plain_gear_changes(gear()), [dict(slot=4, tpl='g_w_blstrpstl001', name='Blaster Pistol')])
        armed = gear(on={1: dict(tpl='g_a_clothes01', name='Clothing', description=''),
                         4: dict(tpl='g_w_vbroshort01', name='Vibroblade', description='')})
        self.assertEqual(plain_gear_changes(armed), [])

    def test_the_stamp_moves_with_gear_and_not_with_supplies(self):
        before = gear()
        fewer = copy.deepcopy(before)
        fewer['bag'][2]['stack'] = 1                  # a medpac was used
        self.assertEqual(gear_stamp(before), gear_stamp(fewer))
        more = copy.deepcopy(before)
        more['bag'].append(dict(tpl='g_w_lghtsbr01', name='Lightsaber', description='', stack=1, slots=[4, 5]))
        self.assertNotEqual(gear_stamp(before), gear_stamp(more))

    def test_the_schema_asks_for_changes_and_a_reason(self):
        self.assertEqual(set(GEAR_SCHEMA['required']), {'changes', 'why'})


class Bridge:
    """A connected companion whose engine reports a waiting level and a bag."""
    def __init__(self):
        self.host, self.guest = object(), Guest()
        self.waiting = [options(), options(level=3, feat_choices=0, recommended='c2|a-1|s2:5|f|p')]
        self.taken, self.refuse = [], set()
        self.gear_now = gear()
        self.gear_tick = (1, 1)
        self.worn, self.given = [], []

    def observe(self):
        return dict(connected=True, actions_allowed=True, level_up_available=bool(self.waiting), module='end_m01aa')

    def ready(self):
        return False

    def follow(self):
        pass

    def close(self):
        pass

    def level_options(self):
        return copy.deepcopy(self.waiting[0]) if self.waiting else None

    def take_level(self, choice):
        if choice in self.refuse:
            return False, 'level_up_invalid'
        self.taken.append(choice)
        self.waiting.pop(0)
        return True, 'none'

    def gear(self):
        return copy.deepcopy(self.gear_now)

    def wear(self, tpl, slot):
        self.worn.append((tpl, slot))
        entry = next(s for s in self.gear_now['slots'] if s['slot'] == slot)
        if tpl is None:
            entry.pop('item', None)
        else:
            entry['item'] = next(dict(tpl=i['tpl'], name=i['name'], description='') for i in self.gear_now['bag'] if i['tpl'] == tpl)
        return True

    def host_items(self):
        return [dict(tpl='g_w_lghtsbr01', name='Lightsaber', stack=1)]

    def give(self, tpl):
        if tpl != 'g_w_lghtsbr01':
            raise ValueError('Could not hand it over: no such item in the inventory')
        self.given.append(tpl)
        self.gear_now['bag'].append(dict(tpl=tpl, name='Lightsaber', description='An elegant weapon.', stack=1, slots=[4, 5]))
        self.gear_tick = (self.gear_tick[0] + 1, self.gear_tick[1])


class Mind:
    """Stands in for Player2: fixed picks, counted."""
    calls, level_answer, gear_answer = [], None, None

    def __init__(self, game_id):
        pass

    def embed(self, texts):
        return [[1.0] + [0.0] * 255 for _ in texts]

    def decide(self, profile, message, context, memory=None):
        Mind.calls.append(('decide', message))
        return dict(reply='I am Dessa.', intent=dict(kind='keep', target_id=None, skill=None), build=None, remember=[])

    def choose_level(self, profile, opts, recent=(), asked=()):
        Mind.calls.append(('level', opts['level']))
        if isinstance(Mind.level_answer, Exception):
            raise Mind.level_answer
        return copy.deepcopy(Mind.level_answer)

    def choose_gear(self, profile, gear_now, recent=(), asked=()):
        Mind.calls.append(('gear', [i['name'] for i in wearable(gear_now)]))
        if isinstance(Mind.gear_answer, Exception):
            raise Mind.gear_answer
        return copy.deepcopy(Mind.gear_answer)


class TheirBuildInTheRunningCompanion(unittest.TestCase):
    def setUp(self):
        Mind.calls = []
        Mind.level_answer = dict(ability=None, skills=[dict(id=4, ranks=3), dict(id=6, ranks=2)], feats=[84], powers=[],
                                 why='I would rather talk my way past a guard than shoot him.')
        Mind.gear_answer = dict(changes=[dict(slot=4, item=2)], why='A blade is honest. I will not carry a blaster.')
        self.temp = temp_dir()
        self.profile = ProfileStore(Path(self.temp.name) / 'profile.json')
        self.profile.configure({'game_client_id': GAME_ID})
        self.profile.set_sheet(sheet())
        self.profile.mark_introduced()
        self.bridge = Bridge()
        self.controller = Controller(self.temp.name, self.profile, bridge=self.bridge, client_factory=Mind)

    def tearDown(self):
        for pool in (self.controller.executor, self.controller.health_executor, self.controller.memory_executor):
            pool.shutdown(wait=True, cancel_futures=True)
        self.controller.close_memory()
        self.temp.cleanup()

    def run_for(self, ticks=1):
        """Observe again and let any background answer land."""
        for _ in range(ticks):
            self.controller.last_observe = 0
            deadline = time.monotonic() + 5
            self.controller.tick()
            while self.controller.pending and time.monotonic() < deadline:
                time.sleep(0.01)
                self.controller.tick()

    def spoken(self):
        return [c for c in self.bridge.guest.commands if c.startswith('coopsay ')]

    def remembered(self):
        return [e['text'] for e in self.controller.record.select(newest_first=False)] if self.controller.record else []

    def test_they_choose_their_own_level_say_why_and_remember_it(self):
        self.bridge.gear_tick = None                  # equipment out of the way
        self.bridge.waiting = self.bridge.waiting[:1]
        self.controller._set(mode='player2')
        self.run_for()
        self.assertEqual(self.bridge.taken, ['c2|a-1|s4:3,6:2|f84|p'])
        self.assertIn(('level', 2), Mind.calls)
        self.assertEqual(len(self.spoken()), 1)
        self.assertIn('talk my way past a guard', self.spoken()[0])
        self.assertIn('Level 2: Toughness; Persuade +3, Security +2.', self.controller.snapshot()['last_action'])
        self.assertTrue(any('chose at a new level' in t and 'talk my way past a guard' in t for t in self.remembered()))

    def test_levels_waiting_one_behind_another_are_each_chosen(self):
        self.bridge.gear_tick = None
        self.controller._set(mode='player2')
        self.run_for(3)
        self.assertEqual(len(self.bridge.taken), 2)
        self.assertEqual([c for c in Mind.calls if c[0] == 'level'], [('level', 2), ('level', 3)])

    def test_a_level_just_taken_is_not_asked_about_again_while_the_game_still_shows_it(self):
        self.bridge.gear_tick = None
        self.bridge.waiting = self.bridge.waiting[:1]
        stale, take = copy.deepcopy(self.bridge.waiting[0]), self.bridge.take_level
        def take_and_linger(choice):
            result = take(choice)
            self.bridge.waiting.insert(0, copy.deepcopy(stale))   # the game has not caught up: the same level still shows
            return result
        self.bridge.take_level = take_and_linger
        self.controller._set(mode='player2')
        self.run_for(3)
        self.assertEqual(len([c for c in Mind.calls if c[0] == 'level']), 1)
        self.assertEqual(len(self.bridge.taken), 1)

    def test_an_answer_for_a_level_no_longer_waiting_is_dropped_quietly(self):
        self.bridge.gear_tick = None
        self.bridge.waiting = self.bridge.waiting[:1]
        self.bridge.take_level = lambda choice: (False, 'no level-up allowed now')
        self.controller._set(mode='player2')
        self.run_for()
        self.assertEqual(self.controller.snapshot()['error'], '')
        self.assertNotIn('refused', self.controller.snapshot()['last_action'])
        self.assertEqual(self.spoken(), [])

    def test_with_their_body_out_of_the_world_the_decision_is_kept_and_they_are_not_asked_again(self):
        """Seen with Player2 answering, 2026-11-15: during a scene the host said no_slot; it was taken for a refusal
        of their picks, the decision was thrown away, and they were asked again and chose differently."""
        self.bridge.gear_tick = None
        self.bridge.waiting = self.bridge.waiting[:1]
        sent, take = [], self.bridge.take_level
        self.bridge.take_level = lambda choice: (sent.append(choice), (False, 'no_slot'))[1]
        self.controller._set(mode='player2')
        self.run_for(3)
        self.assertEqual(len([c for c in Mind.calls if c[0] == 'level']), 1)      # asked once
        self.assertEqual(len(set(sent)), 1)                                       # the same picks each time; never the game's instead
        self.assertNotIn('refused', self.controller.snapshot()['last_action'])
        self.bridge.take_level = take
        self.controller.last_level_try = float('-inf')
        self.run_for(2)
        self.assertEqual(self.bridge.taken, [sent[0]])                            # taken as they decided, once they are back
        self.assertEqual(len([c for c in Mind.calls if c[0] == 'level']), 1)

    def test_without_player2_they_take_the_games_picks_and_that_is_said(self):
        self.bridge.gear_tick = None
        self.bridge.waiting = self.bridge.waiting[:1]
        self.controller._set(mode='scripted')
        self.run_for()
        self.assertEqual(self.bridge.taken, ['c2|a-1|s2:5|f113|p'])
        self.assertEqual(Mind.calls, [])
        self.assertIn('recommended picks', self.controller.snapshot()['last_action'])
        self.assertEqual(self.spoken(), [])

    def test_if_player2_fails_they_still_level_on_the_games_picks(self):
        self.bridge.gear_tick = None
        self.bridge.waiting = self.bridge.waiting[:1]
        Mind.level_answer = Player2Error('Player2 is not running.')
        self.controller._set(mode='player2')
        self.run_for()
        self.assertEqual(self.bridge.taken, ['c2|a-1|s2:5|f113|p'])
        self.assertIn('Player2 could not be asked', self.controller.snapshot()['last_action'])

    def test_if_the_host_refuses_their_picks_the_games_are_offered(self):
        self.bridge.gear_tick = None
        self.bridge.waiting = self.bridge.waiting[:1]
        self.bridge.refuse = {'c2|a-1|s4:3,6:2|f84|p'}
        self.controller._set(mode='player2')
        self.run_for()
        self.assertEqual(self.bridge.taken, ['c2|a-1|s2:5|f113|p'])
        self.assertIn('host refused their own picks', self.controller.snapshot()['last_action'])

    def test_nothing_is_chosen_while_the_companion_is_switched_off(self):
        self.run_for(2)
        self.assertEqual((self.bridge.taken, self.bridge.worn, Mind.calls), ([], [], []))

    def test_when_the_player_decides_the_level_waits_for_them(self):
        self.bridge.gear_tick = None
        self.bridge.waiting = self.bridge.waiting[:1]
        self.profile.configure({'level_ups': 'player'})
        self.controller._set(mode='player2')
        self.run_for(2)
        self.assertEqual((self.bridge.taken, [c for c in Mind.calls if c[0] == 'level']), ([], []))
        self.assertEqual(self.controller.snapshot()['level_options']['level'], 2)
        self.controller.submit('level', dict(ability=None, skills=[dict(id=2, ranks=1), dict(id=3, ranks=4)], feats=[9], powers=[]))
        self.run_for()
        self.assertEqual(self.bridge.taken, ['c2|a-1|s2:1,3:4|f9|p'])
        self.assertIsNone(self.controller.snapshot()['level_options'])
        self.assertIn('You chose these for them', self.controller.snapshot()['last_action'])
        self.assertEqual(self.spoken(), [])

    def test_the_player_cannot_pick_for_them_while_they_decide(self):
        self.bridge.waiting = []
        self.controller._set(mode='scripted')
        for verb, payload in (('level', None), ('equip', dict(slot=4, tpl='g_w_blstrpstl001'))):
            with self.assertRaises(ValueError):
                self.controller._handle(verb, payload)

    def test_they_dress_themselves_from_what_they_carry_and_say_why(self):
        self.bridge.waiting = []
        self.controller._set(mode='player2')
        self.run_for()
        self.assertEqual(self.bridge.worn, [('g_w_vbroshort01', 4)])
        self.assertIn('I will not carry a blaster', self.spoken()[0])
        self.assertIn('Vibroblade in main hand.', self.controller.snapshot()['last_action'])
        self.assertTrue(any('changed what they wear' in t for t in self.remembered()))
        # Their mind is made up: the same things on the same back are not thought about again.
        self.run_for(2)
        self.assertEqual(len([c for c in Mind.calls if c[0] == 'gear']), 1)

    def test_a_half_settled_view_after_a_change_does_not_make_them_think_again(self):
        self.bridge.waiting = []
        look, wear, lag = self.bridge.gear, self.bridge.wear, []
        def wear_then_lag(tpl, slot):
            lag.append(1)   # the host has confirmed the hand; the bag follows a moment later
            return wear(tpl, slot)
        def look_through_the_lag():
            view = look()
            if lag:
                lag.pop()
                view['bag'].append(dict(tpl='g_w_stunbaton01', name='Stun Baton', description='', stack=1, slots=[4]))
            return view
        self.bridge.wear, self.bridge.gear = wear_then_lag, look_through_the_lag
        self.controller._set(mode='player2')
        self.run_for()
        self.assertEqual(self.bridge.worn, [('g_w_vbroshort01', 4)])
        self.controller.last_gear_try = float('-inf')
        self.run_for(2)
        self.assertEqual(len([c for c in Mind.calls if c[0] == 'gear']), 1)

    def test_they_may_decline_everything_and_say_so(self):
        self.bridge.waiting = []
        Mind.gear_answer = dict(changes=[], why='I have never needed a weapon to do my work.')
        self.controller._set(mode='player2')
        self.run_for()
        self.assertEqual(self.bridge.worn, [])
        self.assertIn('never needed a weapon', self.spoken()[0])
        self.assertIn('kept what they had on', self.controller.snapshot()['last_action'])

    def test_something_handed_to_them_makes_them_think_again(self):
        self.bridge.waiting = []
        self.controller._set(mode='player2')
        self.run_for()
        Mind.gear_answer = dict(changes=[dict(slot=4, item=4)], why='I will carry it. I do not promise to like it.')
        self.controller.last_gear_try = float('-inf')
        self.controller.submit('give', 'g_w_lghtsbr01')
        self.run_for(2)
        self.assertEqual(self.bridge.given, ['g_w_lghtsbr01'])
        self.assertEqual(self.bridge.worn[-1], ('g_w_lghtsbr01', 4))
        self.assertTrue(any('The player handed Dessa Lightsaber' in t for t in self.remembered()))
        self.assertEqual(len([c for c in Mind.calls if c[0] == 'gear']), 2)

    def test_handing_over_what_is_not_there_is_refused_with_the_reason(self):
        with self.assertRaises(ValueError) as refused:
            self.controller._handle('give', 'g_w_nothing')
        self.assertIn('no such item', str(refused.exception))

    def test_when_the_player_decides_equipment_they_leave_it_alone_and_the_player_dresses_them(self):
        self.bridge.waiting = []
        self.profile.configure({'equipment': 'player'})
        self.controller._set(mode='player2')
        self.run_for(2)
        self.assertEqual((self.bridge.worn, [c for c in Mind.calls if c[0] == 'gear']), ([], []))
        self.controller.submit('equip', dict(slot=4, tpl='g_w_blstrpstl001'))
        self.run_for()
        self.assertEqual(self.bridge.worn, [('g_w_blstrpstl001', 4)])
        self.assertIn('You chose for them: Blaster Pistol in main hand.', self.controller.snapshot()['last_action'])
        with self.assertRaises(ValueError):
            self.controller._handle('equip', dict(slot=0, tpl='g_w_blstrpstl001'))    # a pistol is not a hat
        self.controller.submit('equip', dict(slot=4, tpl=None))
        self.run_for()
        self.assertEqual(self.bridge.worn[-1], (None, 4))

    def test_without_player2_they_only_fill_an_empty_hand(self):
        self.bridge.waiting = []
        self.controller._set(mode='scripted')
        self.run_for(2)
        self.assertEqual(self.bridge.worn, [('g_w_blstrpstl001', 4)])
        self.assertEqual(Mind.calls, [])

    def test_the_build_switches_are_saved_and_checked(self):
        self.profile.configure({'level_ups': 'player', 'equipment': 'player'})
        again = ProfileStore(self.profile.path).snapshot()
        self.assertEqual((again['level_ups'], again['equipment']), ('player', 'player'))
        with self.assertRaises(ValueError):
            self.profile.configure({'equipment': 'whoever'})


class Player2BuildCalls(unittest.TestCase):
    """What is sent to Player2 when they choose: this game, the build feature key, the sheet, the options."""
    def setUp(self):
        self.sent = []
        client = Player2Client(GAME_ID)
        client._structured = lambda messages, name, schema, resource, check, **kw: self.sent.append(
            (messages, name, schema, resource)) or check(self.answer)
        self.client = client
        self.profile = dict(name='Dessa', personality='', sheet=sheet(), history=[], memories=[],
                            build=dict(class_name='scoundrel', gender='female', skill_priority=[]), actual_build=None)

    def test_a_level_is_asked_for_with_who_they_are_and_what_is_allowed(self):
        self.answer = dict(ability=None, skills=[], feats=[84], powers=[], why='Because.')
        picked = self.client.choose_level(self.profile, options(), ['Fought two Sith on the bridge.'], ['Be careful.'])
        messages, name, schema, resource = self.sent[0]
        self.assertEqual((name, schema, resource, picked['feats']), ('companion_level', LEVEL_SCHEMA, 'companion-build', [84]))
        self.assertIn('Nobody gets left behind', messages[0]['content'])
        self.assertIn('Fought two Sith on the bridge.', messages[0]['content'])
        self.assertIn('Do not choose what is merely strongest', messages[0]['content'])
        self.assertIn('id 84 Toughness', messages[1]['content'])

    def test_equipment_is_asked_for_the_same_way(self):
        self.answer = dict(changes=[], why='')
        self.client.choose_gear(self.profile, gear(), [], [])
        messages, name, schema, resource = self.sent[0]
        self.assertEqual((name, schema, resource), ('companion_gear', GEAR_SCHEMA, 'companion-build'))
        self.assertIn('Keeping everything as it is, is a real choice', messages[0]['content'])
        self.assertIn('item 2 Vibroblade', messages[1]['content'])

    def test_an_answer_that_is_not_an_answer_is_refused(self):
        self.answer = dict(skills=[])
        with self.assertRaises(ValueError):
            self.client.choose_level(self.profile, options())
        self.answer = dict(why='no')
        with self.assertRaises(ValueError):
            self.client.choose_gear(self.profile, gear())


if __name__ == '__main__':
    unittest.main()
