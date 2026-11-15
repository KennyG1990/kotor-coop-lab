"""The companion knows its own sheet, from the game, and speaks, levels and arms itself by it."""
import copy
import io
import json
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_build import Bridge, Mind, gear, options  # noqa: E402
from test_character_sheet import GAME_ID, sheet, temp_dir  # noqa: E402

from kotor_player2.build import SELF_RULE, can_do, trained_in  # noqa: E402
from kotor_player2.controller import Controller  # noqa: E402
from kotor_player2.engine import GameBridge  # noqa: E402
from kotor_player2.player2 import Player2Client  # noqa: E402
from kotor_player2.profile import ProfileStore  # noqa: E402

SKILLS = ('computeruse', 'demolitions', 'stealth', 'awareness', 'persuade', 'repair', 'security', 'treatinjury')


def own(level=3, ranks=None, feats=None, powers=None):
    """What the engine reports for the companion's own sheet (the shape coopsheet prints)."""
    ranks = {0: 6, 3: 2} if ranks is None else ranks
    return dict(
        classes=[dict(id=1, name='Scout', level=level)], level=level,
        abilities=[dict(name=n, score=s, modifier=(s - 10) // 2) for n, s in zip(
            ('strength', 'dexterity', 'constitution', 'intelligence', 'wisdom', 'charisma'), (10, 16, 12, 14, 10, 8))],
        skills=[dict(id=i, name=n, rank=ranks.get(i, 0), value=ranks.get(i, 0) + (2 if i == 0 and ranks.get(i) else 0),
                     untrained=i not in (1, 6)) for i, n in enumerate(SKILLS)],
        feats=[dict(id=92, name='Weapon Proficiency: Blaster Pistol', description='Can use blaster pistols.')] + (feats or []),
        powers=powers or [], hp=30, maxHp=30, force=0, maxForce=0, alignment=50, xp=3000)


TWO_WEAPON = dict(id=9, name='Two-Weapon Fighting', description='Lessens the penalties\n for fighting with a weapon in each hand.')


class WhatTheyAreAsTheModelReadsIt(unittest.TestCase):
    def test_the_sheet_is_written_out_in_the_games_own_names(self):
        text = can_do(own(feats=[TWO_WEAPON]))
        self.assertIn('You are a level 3 Scout.', text)
        self.assertIn('Dexterity 16', text)
        self.assertIn('Two-Weapon Fighting: Lessens the penalties for fighting with a weapon in each hand.', text)
        self.assertIn('FORCE POWERS YOU HAVE: none.', text)

    def test_the_games_opening_block_of_a_description_is_passed_over(self):
        light = dict(id=4, name='Armor Proficiency: Light', description='Prerequisites:\nNone\n\nThis feat allows a character '
                     'to wear Light armor.')
        text = can_do(own(feats=[light]))
        self.assertIn('Armor Proficiency: Light: This feat allows a character to wear Light armor.', text)
        self.assertNotIn('Prerequisites', text)
        self.assertNotIn('None This feat', text)
        # A description that is one line, or starts with its real text, is shown from its start.
        self.assertIn('Weapon Proficiency: Blaster Pistol: Can use blaster pistols.', text)

    def test_a_rank_is_shown_against_the_most_anyone_of_that_level_could_have(self):
        text = can_do(own())
        self.assertIn('6 is the most anyone of your experience can have', text)  # level 3: the game's cap is level + 3
        self.assertIn('Computer Use: 6, as trained as anyone of your experience can be (counts as 8 with your abilities '
                      'and what you have on)', text)
        self.assertIn('Awareness: 2\n', text)   # some training, short of the most: the number alone
        self.assertNotIn('as trained as anyone', can_do(own(level=6)))   # the same six ranks at level 6 are no longer the most
        self.assertIn('9 is the most', can_do(own(level=6)))

    def test_no_training_is_said_plainly_and_so_is_what_cannot_be_tried_without_it(self):
        text = can_do(own())
        self.assertIn('Repair: 0\n', text)
        self.assertIn('Demolitions: 0 (cannot be attempted without training)', text)
        self.assertIn('Security: 0 (cannot be attempted without training)', text)

    def test_what_they_have_on_is_named_and_empty_hands_are_said(self):
        on = {1: dict(tpl='g_a_clothes01', name='Clothing'), 4: dict(tpl='g_w_blstrpstl001', name='Blaster Pistol')}
        text = can_do(own(), gear(on=on))
        self.assertIn('WHAT YOU HAVE ON: body Clothing (id g_a_clothes01); main hand Blaster Pistol (id g_w_blstrpstl001); off hand nothing', text)
        self.assertNotIn('WHAT YOU HAVE ON', can_do(own()))

    def test_nothing_from_the_game_means_nothing_is_said(self):
        self.assertEqual(can_do(None), '')
        self.assertEqual(trained_in(None), ())

    def test_new_training_changes_the_mark_and_a_spent_medpac_does_not(self):
        before = trained_in(own())
        self.assertEqual(before, trained_in(dict(own(), hp=4)))
        self.assertNotEqual(before, trained_in(own(feats=[TWO_WEAPON])))
        self.assertNotEqual(before, trained_in(own(powers=[dict(id=23, name='Force Push', description='')])))


class Line:
    """Stands in for the Player2 connection: keeps what was sent, returns one fixed answer."""
    def __init__(self, answer):
        self.answer = answer

    def open(self, request, timeout):
        self.payload = json.loads(request.data)
        return io.BytesIO(json.dumps(dict(choices=[dict(message=dict(content=json.dumps(self.answer)))])).encode())


def profile():
    return dict(name='Dessa', personality='', sheet=sheet(), history=[], memories=[],
                build=dict(class_name='scout', gender='female', skill_priority=[]),
                actual_build=dict(level=1, character_sheet=dict(LBL_LEVEL1=dict(text='1'))))


class TheSheetReachesEveryChoice(unittest.TestCase):
    def test_a_reply_is_given_the_sheet_as_fact_and_not_the_stale_build(self):
        line = Line(dict(reply='I can slice it.', intent=dict(kind='keep', target_id=None, skill=None), build=None, remember=[]))
        context = dict(module='tar_m02ac', own_sheet=own(feats=[TWO_WEAPON]), own_gear=gear(),
                       classes_and_skills=dict(level=1))
        Player2Client(GAME_ID, opener=line).decide(profile(), 'Can you slice that terminal?', context)
        system = line.payload['messages'][0]['content']
        self.assertIn(SELF_RULE, system)
        self.assertIn('Do not deny or play down training you have', system)
        self.assertIn('the first words of your reply say whether you have the training for it', system)
        self.assertIn('Computer Use: 6', system)
        self.assertIn('Two-Weapon Fighting', system)
        self.assertIn('WHAT YOU HAVE ON: body Clothing (id g_a_clothes01); main hand nothing; off hand nothing', system)
        # The raw report is not also dumped into the observed state, and the creation-time build is gone.
        self.assertNotIn('own_sheet', system)
        self.assertNotIn('own_gear', system)
        self.assertNotIn('classes_and_skills', system)
        self.assertNotIn('actual_build', system)
        self.assertIn('own_sheet', context)  # the caller's context is not changed

    def test_without_the_games_report_the_reply_is_asked_for_as_before(self):
        line = Line(dict(reply='Maybe.', intent=dict(kind='keep', target_id=None, skill=None), build=None, remember=[]))
        Player2Client(GAME_ID, opener=line).decide(profile(), 'Can you slice that terminal?', dict(module='tar_m02ac'))
        system = line.payload['messages'][0]['content']
        self.assertNotIn('WHAT YOU ARE AND CAN DO', system)
        self.assertIn('actual_build', system)

    def test_a_level_is_chosen_knowing_what_they_already_are_and_carry(self):
        line = Line(dict(ability=None, skills=[], feats=[84], powers=[], why='Because.'))
        on = {1: dict(tpl='g_a_clothes01', name='Clothing'), 4: dict(tpl='g_w_blstrpstl001', name='Blaster Pistol')}
        Player2Client(GAME_ID, opener=line).choose_level(profile(), options(), [], [], own=own(), gear=gear(on=on))
        system = line.payload['messages'][0]['content']
        self.assertIn('Build on the person that record shows, or turn from it on purpose.', system)
        self.assertIn('Computer Use: 6', system)
        self.assertIn('main hand Blaster Pistol', system)

    def test_equipment_is_chosen_knowing_what_they_are_trained_in(self):
        line = Line(dict(changes=[], why=''))
        Player2Client(GAME_ID, opener=line).choose_gear(profile(), gear(), [], [], own=own(feats=[TWO_WEAPON]))
        system = line.payload['messages'][0]['content']
        self.assertIn('training you took and never use is wasted', system)
        self.assertIn('Two-Weapon Fighting', system)

    def test_without_the_report_those_choices_are_asked_for_as_before(self):
        line = Line(dict(changes=[], why=''))
        Player2Client(GAME_ID, opener=line).choose_gear(profile(), gear(), [], [])
        self.assertNotIn('WHAT YOU ARE AND CAN DO', line.payload['messages'][0]['content'])


class Channel:
    """Stands in for a game's control port: fixed answers by command, counted."""
    def __init__(self, answers):
        self.answers, self.asked = answers, []

    def state(self, command='netstatus'):
        self.asked.append(command.split()[0])
        answer = self.answers[command.split()[0]]
        if isinstance(answer, Exception):
            raise answer
        return copy.deepcopy(answer)


def bridge_with(sheet_answer, temp):
    bridge = object.__new__(GameBridge)
    bridge.profile = ProfileStore(Path(temp) / 'profile.json')
    bridge.host = Channel(dict(
        dumpstate=dict(screen='in_game', leader=2, nearby=[], party=[dict(id=2, name='Host', tag='player', pos=[0, 0, 0])]),
        companionstate=dict(playedSeconds=120, module='tar_m02ac')))
    bridge.guest = Channel(dict(netstatus=dict(module='tar_m02ac', sheet=dict(levelUp=False, updates=1)),
                                coopdump=dict(controlled=340, objects=[dict(id=340, name='Dessa', pos=[1, 0, 0], hp=9, maxhp=9)]),
                                coopsheet=sheet_answer))
    return bridge


class TheBridgeReadsTheSheetFromTheGame(unittest.TestCase):
    def setUp(self):
        self.temp = temp_dir()

    def tearDown(self):
        self.temp.cleanup()

    def test_the_games_report_rides_with_what_is_observed_in_place_of_the_stale_build(self):
        bridge = bridge_with(own(), self.temp.name)
        context = bridge.observe()
        self.assertEqual(context['own_sheet']['skills'][0]['rank'], 6)
        self.assertNotIn('classes_and_skills', context)

    def test_it_is_read_again_only_when_the_host_sends_a_new_sheet(self):
        bridge = bridge_with(own(), self.temp.name)
        bridge.observe()
        bridge.observe()
        self.assertEqual(bridge.guest.asked.count('coopsheet'), 1)
        bridge.guest.answers['netstatus']['sheet']['updates'] = 2
        bridge.guest.answers['coopsheet'] = own(feats=[TWO_WEAPON])
        self.assertEqual(len(bridge.observe()['own_sheet']['feats']), 2)
        self.assertEqual(bridge.guest.asked.count('coopsheet'), 2)

    def test_an_engine_without_the_command_is_asked_once_and_nothing_changes(self):
        bridge = bridge_with(RuntimeError('Command refused: coopsheet'), self.temp.name)
        context = bridge.observe()
        bridge.observe()
        self.assertNotIn('own_sheet', context)
        self.assertIn('classes_and_skills', context)
        self.assertEqual(bridge.guest.asked.count('coopsheet'), 1)

    def test_a_body_that_is_away_for_a_moment_is_asked_about_again(self):
        bridge = bridge_with(RuntimeError('Command failed: no companion'), self.temp.name)
        self.assertNotIn('own_sheet', bridge.observe())
        bridge.guest.answers['coopsheet'] = own()
        self.assertIn('own_sheet', bridge.observe())


class SheetBridge(Bridge):
    """The build tests' companion, whose engine also reports its own sheet."""
    def __init__(self):
        super().__init__()
        self.waiting = []
        self.own = own()

    def observe(self):
        return dict(super().observe(), own_sheet=copy.deepcopy(self.own))


class SheetMind(Mind):
    seen = []

    def choose_level(self, profile, opts, recent=(), asked=(), own=None, gear=None):
        SheetMind.seen.append(('level', own, gear))
        return super().choose_level(profile, opts, recent, asked)

    def choose_gear(self, profile, gear_now, recent=(), asked=(), own=None):
        SheetMind.seen.append(('gear', own))
        return super().choose_gear(profile, gear_now, recent, asked)

    def decide(self, profile, message, context, memory=None, talk=False):
        SheetMind.seen.append(('decide', context))
        return super().decide(profile, message, context, memory)


class TheyActByTheirSheet(unittest.TestCase):
    def setUp(self):
        Mind.calls, SheetMind.seen = [], []
        Mind.level_answer = dict(ability=None, skills=[], feats=[84], powers=[], why='I want to last longer.')
        Mind.gear_answer = dict(changes=[dict(slot=4, item=1)], why='A pistol will do.')
        self.temp = temp_dir()
        self.profile = ProfileStore(Path(self.temp.name) / 'profile.json')
        self.profile.configure({'game_client_id': GAME_ID})
        self.profile.set_sheet(sheet())
        self.profile.mark_introduced()
        self.bridge = SheetBridge()
        self.controller = Controller(self.temp.name, self.profile, bridge=self.bridge, client_factory=SheetMind)
        self.controller._set(mode='player2')

    def tearDown(self):
        for pool in (self.controller.executor, self.controller.health_executor, self.controller.memory_executor):
            pool.shutdown(wait=True, cancel_futures=True)
        self.controller.close_memory()
        self.temp.cleanup()

    run_for = __import__('test_build').TheirBuildInTheRunningCompanion.run_for

    def gear_calls(self):
        return [c for c in SheetMind.seen if c[0] == 'gear']

    def test_they_arm_themselves_knowing_what_they_are_trained_in(self):
        self.run_for()
        self.assertEqual(self.gear_calls()[0][1]['skills'][0]['rank'], 6)
        self.assertEqual(self.bridge.worn, [('g_w_blstrpstl001', 4)])

    def test_new_training_makes_them_look_again_at_how_they_are_armed(self):
        self.run_for()
        self.run_for(2)
        self.assertEqual(len(self.gear_calls()), 1)  # nothing new: their mind is made up
        # They learn to fight with a weapon in each hand; nothing in the bag has changed.
        self.bridge.own = own(feats=[TWO_WEAPON])
        Mind.gear_answer = dict(changes=[dict(slot=5, item=2)], why='One in each hand now. I trained for it.')
        self.controller.last_gear_try = float('-inf')
        self.run_for(2)
        self.assertEqual(len(self.gear_calls()), 2)
        self.assertIn('Two-Weapon Fighting', [f['name'] for f in self.gear_calls()[1][1]['feats']])
        self.assertEqual(self.bridge.worn[-1], ('g_w_vbroshort01', 5))
        self.run_for(2)
        self.assertEqual(len(self.gear_calls()), 2)

    def test_a_moment_without_their_body_is_not_new_training(self):
        # A door or a scene takes their body away for a moment: the sheet is not in what is observed then.
        self.run_for()
        self.assertEqual(len(self.gear_calls()), 1)
        real = self.bridge.observe
        self.bridge.observe = lambda: {k: v for k, v in dict(real(), connected=False).items() if k != 'own_sheet'}
        self.controller.last_gear_try = float('-inf')
        self.run_for(2)
        self.bridge.observe = real
        self.controller.last_gear_try = float('-inf')
        self.run_for(2)
        self.assertEqual(len(self.gear_calls()), 1)

    def test_a_level_is_chosen_with_the_sheet_and_what_they_have_on(self):
        self.run_for()  # they have looked over what they carry before the level comes
        self.bridge.waiting = [options()]
        self.controller.last_level_try = float('-inf')
        self.run_for()
        level = next(c for c in SheetMind.seen if c[0] == 'level')
        self.assertEqual(level[1]['level'], 3)
        self.assertTrue(level[2]['slots'])

    def test_a_reply_is_asked_for_with_the_sheet_and_what_they_have_on(self):
        self.run_for()
        self.controller.submit('chat', 'Can you slice that terminal?')
        self.run_for(3)
        context = next(c for c in SheetMind.seen if c[0] == 'decide')[1]
        self.assertEqual(context['own_sheet']['skills'][0]['rank'], 6)
        self.assertTrue(context['own_gear']['slots'])

    def test_changing_mode_before_their_body_is_in_the_world_is_not_a_fault(self):
        def cmd(command):
            if command == 'coopcancel':
                raise RuntimeError('Game refused coopcancel: Command failed: no companion is assigned yet')
            return dict(ok=True, output=[])
        self.bridge.guest.cmd = cmd
        self.controller._handle('mode', 'scripted')
        self.assertEqual(self.controller.snapshot()['mode'], 'scripted')

    def test_the_players_own_choice_of_equipment_is_left_alone_by_new_training(self):
        self.profile.configure({'equipment': 'player'})
        self.run_for()
        self.bridge.own = own(feats=[TWO_WEAPON])
        self.run_for(2)
        self.assertEqual(self.gear_calls(), [])


if __name__ == '__main__':
    unittest.main()
