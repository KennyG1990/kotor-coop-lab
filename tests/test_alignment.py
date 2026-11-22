"""The companion's own stand between light and dark: stated by them, argued for, and moved only by recorded cause."""
import copy
import io
import json
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_build import Bridge, Mind  # noqa: E402
from test_character_sheet import GAME_ID, sheet, temp_dir  # noqa: E402
from test_starting_build import Game, start_options  # noqa: E402

from kotor_player2.controller import CHANGED_STEP, TROUBLED_STEP, TROUBLES_TO_MOVE, Controller  # noqa: E402
from kotor_player2.engine import CLASS_SLOTS, GameBridge, create_guest  # noqa: E402
from kotor_player2.persona import appraisal_messages, briefing, creation_messages, sheet_schema  # noqa: E402
from kotor_player2.player2 import Player2Client  # noqa: E402
from kotor_player2.profile import ProfileStore, first_alignment, side  # noqa: E402
from kotor_player2.record import Record  # noqa: E402
from kotor_player2.witness import Witness  # noqa: E402

LIGHT = dict(leaning=78, why='I have seen what cruelty leaves behind, and I will not add to it.')
DARK = dict(leaning=22, why='Mercy is a debt the weak expect the strong to pay. I pay nothing.')


def written(stand=LIGHT):
    return dict(sheet(), alignment=dict(stand))


class TheStandIsKept(unittest.TestCase):
    def setUp(self):
        self.temp = temp_dir()
        self.path = Path(self.temp.name) / 'profile.json'
        self.profile = ProfileStore(self.path)

    def tearDown(self):
        self.temp.cleanup()

    def test_the_games_own_bands(self):
        self.assertEqual([side(v) for v in (0, 40, 41, 59, 60, 100)], ['dark', 'dark', 'neither', 'neither', 'light', 'light'])

    def test_a_written_character_has_a_stand_that_survives_a_reload(self):
        self.profile.set_sheet(written())
        again = ProfileStore(self.path).snapshot()
        self.assertEqual((again['alignment']['value'], again['alignment']['start']), (78, 78))
        self.assertEqual(again['alignment']['why'], LIGHT['why'])
        self.assertNotIn('alignment', again['sheet'])   # kept beside the sheet: the sheet is written once, the stand can move

    def test_a_stand_the_model_garbled_is_left_unstated_and_can_be_stated_later_but_never_replaced(self):
        for bad in (None, 'light', dict(leaning='high', why='x'), dict(leaning=70), dict(leaning=70, why='  ')):
            self.assertIsNone(first_alignment(bad))
        self.assertEqual(first_alignment(dict(leaning=140, why='Too good.'))['value'], 100)
        self.profile.set_sheet(sheet())
        self.assertIsNone(self.profile.snapshot()['alignment'])
        self.assertEqual(self.profile.set_alignment(DARK)['value'], 22)
        self.assertEqual(self.profile.set_alignment(LIGHT)['value'], 22)

    def test_a_new_person_starts_with_their_own_stand(self):
        self.profile.set_sheet(written(LIGHT))
        self.profile.shift_alignment('darker', 10, 'Watched a prisoner shot.')
        self.profile.set_sheet(written(DARK))
        stand = self.profile.snapshot()['alignment']
        self.assertEqual((stand['value'], stand['moves']), (22, []))

    def test_it_moves_only_with_a_cause_and_the_cause_is_kept(self):
        self.profile.set_sheet(written())
        with self.assertRaises(ValueError):
            self.profile.shift_alignment('darker', 10, '   ')
        with self.assertRaises(ValueError):
            self.profile.shift_alignment('sideways', 10, 'Because.')
        with self.assertRaises(ValueError):
            self.profile.shift_alignment('darker', 50, 'Because.')
        self.assertEqual(self.profile.shift_alignment('darker', 10, 'Watched a prisoner shot.', played=3600), (78, 68))
        stand = ProfileStore(self.path).snapshot()['alignment']
        self.assertEqual((stand['value'], stand['start']), (68, 78))
        self.assertEqual(stand['moves'], [dict(was=78, now=68, cause='Watched a prisoner shot.', played=3600)])

    def test_it_never_leaves_the_scale(self):
        self.profile.set_sheet(written(dict(leaning=4, why='I take what I want.')))
        self.assertEqual(self.profile.shift_alignment('darker', 10, 'Worse still.'), (4, 0))

    def test_marks_are_counted_by_the_way_they_lean_and_cleared_by_a_move(self):
        self.profile.set_sheet(written())
        self.assertEqual(self.profile.press_alignment('darker', 'One.'), 1)
        self.assertEqual(self.profile.press_alignment('lighter', 'Other way.'), 1)
        self.assertEqual(self.profile.press_alignment('darker', 'Two.'), 2)
        self.profile.shift_alignment('darker', 5, 'Three.')
        stand = self.profile.snapshot()['alignment']
        self.assertEqual((stand['pressure']['darker'], len(stand['pressure']['lighter'])), ([], 1))

    def test_a_profile_saved_before_stands_were_kept_still_loads(self):
        self.profile.set_sheet(written())
        data = json.loads(self.path.read_text(encoding='utf-8'))
        del data['alignment']
        self.path.write_text(json.dumps(data), encoding='utf-8')
        self.assertIsNone(ProfileStore(self.path).snapshot()['alignment'])


def who(stand=LIGHT, moves=()):
    kept = first_alignment(stand)
    kept['moves'] = list(moves)
    return dict(name='Dessa', personality='', sheet=sheet(), history=[], memories=[], alignment=kept,
                build=dict(class_name='scout', gender='female', skill_priority=[]), actual_build=None)


class Line:
    def __init__(self, answer):
        self.answer = answer

    def open(self, request, timeout):
        self.payload = json.loads(request.data)
        return io.BytesIO(json.dumps(dict(choices=[dict(message=dict(content=json.dumps(self.answer)))])).encode())


KEEP = dict(reply='No.', intent=dict(kind='keep', target_id=None, skill=None), build=None, remember=[])


class TheStandIsInFrontOfEveryChoice(unittest.TestCase):
    def test_the_character_is_asked_for_a_stand_when_written(self):
        seed = dict(gender='female', class_name='scout', name='Dessa', notes='', sparks={})
        rules = creation_messages(seed)[0]['content']
        self.assertIn('alignment: where they stand between the light and the dark', rules)
        self.assertIn('a hard, selfish or cruel person is dark, and that is a fair thing for a person to be', rules)
        self.assertIn('alignment', sheet_schema()['required'])

    def test_a_written_sheet_carries_the_stand_to_the_profile(self):
        seed = dict(gender='female', class_name='scout', name='Dessa', notes='', sparks={})
        made = Player2Client(GAME_ID, opener=Line(written(DARK))).create_sheet(seed)
        self.assertEqual(made['alignment'], dict(leaning=22, why=DARK['why']))
        temp = temp_dir()
        try:
            store = ProfileStore(Path(temp.name) / 'profile.json')
            self.assertEqual(store.set_sheet(made)['alignment']['value'], 22)
        finally:
            temp.cleanup()

    def test_a_sheet_whose_stand_is_garbled_is_still_a_sheet(self):
        seed = dict(gender='female', class_name='scout', name='Dessa', notes='', sparks={})
        made = Player2Client(GAME_ID, opener=Line(dict(sheet(), alignment='very light'))).create_sheet(seed)
        self.assertNotIn('alignment', made)
        self.assertEqual(made['identity']['name'], 'Dessa')

    def test_who_they_are_says_where_they_stand_and_what_has_moved_them(self):
        text = briefing(who(LIGHT, [dict(was=88, now=78, cause='Watched a prisoner shot and did nothing.', played=1)]))
        self.assertIn('WHERE YOU STAND BETWEEN THE LIGHT AND THE DARK', text)
        self.assertIn('You are at 78 on the scale', text)
        self.assertIn('That puts you on the light side.', text)
        self.assertIn('"' + LIGHT['why'] + '"', text)
        self.assertIn('- from 88 to 78: Watched a prisoner shot and did nothing.', text)
        self.assertIn('only what you live through can', text)
        self.assertIn('on the dark side', briefing(who(DARK)))
        self.assertIn('on neither side', briefing(who(dict(leaning=50, why='I look after my own.'))))

    def test_a_character_with_no_stand_is_briefed_as_before(self):
        self.assertNotIn('WHERE YOU STAND', briefing(dict(who(), alignment=None)))

    def test_a_reply_is_told_to_argue_where_they_differ_and_shown_where_the_partner_stands(self):
        line = Line(KEEP)
        Player2Client(GAME_ID, opener=line).decide(who(LIGHT), 'Shoot him. He has seen us.', dict(
            module='tar_m02ac', partner_alignment=dict(value=18, side='dark')))
        system = line.payload['messages'][0]['content']
        self.assertIn('do not go along to keep the peace', system)
        self.assertIn('Arguing is not leaving', system)
        self.assertIn('"partner_alignment": {"value": 18, "side": "dark"}', system)
        self.assertIn('You are at 78', system)

    def test_without_a_stand_the_reply_is_asked_for_as_before(self):
        line = Line(KEEP)
        Player2Client(GAME_ID, opener=line).decide(dict(who(), alignment=None), 'Shoot him.', dict(module='tar_m02ac'))
        self.assertNotIn('do not go along to keep the peace', line.payload['messages'][0]['content'])

    def test_a_level_and_what_they_wear_are_chosen_with_the_stand_in_front_of_them(self):
        from test_build import gear, options
        line = Line(dict(ability=None, skills=[], feats=[84], powers=[], why='Because.'))
        Player2Client(GAME_ID, opener=line).choose_level(who(DARK), options())
        self.assertIn('You are at 22', line.payload['messages'][0]['content'])
        line = Line(dict(changes=[], why=''))
        Player2Client(GAME_ID, opener=line).choose_gear(who(DARK), gear())
        self.assertIn('You are at 22', line.payload['messages'][0]['content'])


VIEW = dict(touches='Nobody gets left behind while I can still carry them: against it.',
            thought='He begged and they shot him anyway. I will not forget that.', feeling='disapprove', matters=3,
            shaken='no', toward='neither', say='That was murder, and you know it.')


class TheirOwnJudgement(unittest.TestCase):
    def test_what_they_are_asked_names_what_happened_and_the_games_measure_of_it(self):
        system, user = (m['content'] for m in appraisal_messages(who(DARK), ['Prisoner said: "Please, I have a family."',
                                                                           'Kaela said: "[Shoot him]"'], 'Kaela', -8))
        self.assertIn('Judge it as yourself. A dark person may admire what a light person finds vile', system)
        self.assertIn('touches: first, the one belief or limit of yours', system)
        self.assertIn('a deed that goes with what you believe is one you approve of', system)
        self.assertIn('You are at 22', system)
        self.assertIn('- Kaela said: "[Shoot him]"', user)
        self.assertIn('what Kaela just did leaned toward the dark side, by 8 on a scale of 100', user)
        self.assertIn('toward the light side, by 5', appraisal_messages(who(), [], 'Kaela', 5)[1]['content'])

    def test_a_judgement_is_checked_and_its_numbers_kept_in_range(self):
        got = Player2Client(GAME_ID, opener=Line(dict(VIEW, matters=9))).appraise(who(), ['x'], 'Kaela', -8)
        self.assertEqual((got['feeling'], got['matters'], got['say']), ('disapprove', 3, VIEW['say']))
        from kotor_player2.player2 import Player2Error
        with self.assertRaises(Player2Error):
            Player2Client(GAME_ID, opener=Line(dict(VIEW, shaken='utterly'))).appraise(who(), ['x'], 'Kaela', -8)

    def test_an_older_character_can_be_asked_where_they_stand(self):
        line = Line(dict(leaning=31, why='I learned early that nobody comes for you.'))
        got = Player2Client(GAME_ID, opener=line).state_alignment(dict(who(), alignment=None))
        self.assertEqual(got, dict(leaning=31, why='I learned early that nobody comes for you.'))
        self.assertIn('where they stand between the light and the dark', line.payload['messages'][0]['content'])


class Judge(Mind):
    """Stands in for Player2: a fixed judgement, counted."""
    view, stand, seen = dict(VIEW), dict(LIGHT), []

    def appraise(self, profile, happened, partner='', shift=0):
        Judge.seen.append(('appraise', list(happened), partner, shift))
        return copy.deepcopy(Judge.view)

    def state_alignment(self, profile):
        Judge.seen.append(('stand',))
        return copy.deepcopy(Judge.stand)


class DeedBridge(Bridge):
    """The build tests' companion, beside a player whose deeds the game is measuring."""
    def __init__(self):
        super().__init__()
        self.waiting, self.gear_tick = [], None
        self.partner, self.here = 50, True

    def observe(self):
        return dict(super().observe(), connected=self.here, leader=dict(id=2, name='Kaela'),
                    partner_alignment=dict(value=self.partner, side=side(self.partner)))


class TheStandMovesOnlyForCause(unittest.TestCase):
    def setUp(self):
        Mind.calls, Judge.seen, Judge.view = [], [], dict(VIEW)
        self.temp = temp_dir()
        self.profile = ProfileStore(Path(self.temp.name) / 'profile.json')
        self.profile.configure({'game_client_id': GAME_ID})
        self.profile.set_sheet(written())
        self.profile.mark_introduced()
        self.bridge = DeedBridge()
        self.controller = Controller(self.temp.name, self.profile, bridge=self.bridge, client_factory=Judge)
        self.controller._set(mode='player2')

    def tearDown(self):
        for pool in (self.controller.executor, self.controller.health_executor, self.controller.memory_executor):
            pool.shutdown(wait=True, cancel_futures=True)
        self.controller.close_memory()
        self.temp.cleanup()

    run_for = __import__('test_build').TheirBuildInTheRunningCompanion.run_for

    def stand(self):
        return self.profile.snapshot()['alignment']

    def texts(self, kind):
        return [e['text'] for e in self.controller._memory().select(kinds=(kind,), newest_first=False)]

    def a_dark_deed(self, points=8):
        self.bridge.partner -= points
        self.run_for(2)

    def test_where_the_player_stood_when_they_met_is_not_a_deed(self):
        self.bridge.partner = 20
        self.run_for(2)
        self.assertEqual(Judge.seen, [])

    def test_a_deed_the_game_counts_is_judged_by_them_and_goes_into_their_record(self):
        self.run_for()
        self.controller._memory().append('conversation', 'Kaela said: "[Shoot him]"', how='heard')
        self.a_dark_deed()
        call = Judge.seen[0]
        self.assertEqual((call[0], call[2], call[3]), ('appraise', 'Kaela', -8))
        self.assertIn('Kaela said: "[Shoot him]"', call[1])
        self.assertIn('What Kaela had just done counted toward the dark side.', self.texts('noted'))
        self.assertTrue(any('He begged and they shot him anyway' in t for t in self.texts('opinion')))
        self.assertIn('disapproved of what Kaela did', self.controller.snapshot()['last_action'])
        self.assertEqual(self.stand()['value'], 78)   # judged, and not moved by it

    def test_what_they_choose_to_say_about_it_is_said_and_remembered_as_said(self):
        self.run_for()
        self.a_dark_deed()
        self.assertIn('coopsay That was murder, and you know it.', self.bridge.guest.commands)
        self.assertEqual(self.profile.snapshot()['history'][-1], dict(role='assistant', content='That was murder, and you know it.'))

    def test_they_may_keep_it_to_themselves(self):
        Judge.view = dict(VIEW, say='')
        self.run_for()
        self.a_dark_deed()
        self.assertEqual([c for c in self.bridge.guest.commands if c.startswith('coopsay')], [])

    def test_something_they_could_not_live_through_unchanged_moves_them_once_with_its_cause(self):
        Judge.view = dict(VIEW, shaken='changed', toward='darker')
        self.run_for()
        self.a_dark_deed()
        stand = self.stand()
        self.assertEqual(stand['value'], 78 - CHANGED_STEP)
        self.assertIn('Kaela did something that counted toward the dark side', stand['moves'][0]['cause'])
        self.assertIn('He begged and they shot him anyway', stand['moves'][0]['cause'])
        self.assertTrue(any("Dessa's own stand moved toward the dark (78 to 68)" in t for t in self.texts('noted')))
        self.assertIn('It moved where they stand: 78 to 68.', self.controller.snapshot()['last_action'])

    def test_a_deed_can_push_them_the_other_way_from_what_was_done(self):
        Judge.view = dict(VIEW, shaken='changed', toward='lighter')
        self.run_for()
        self.a_dark_deed()
        self.assertEqual(self.stand()['value'], 78 + CHANGED_STEP)

    def test_marks_add_up_before_they_move_anything(self):
        Judge.view = dict(VIEW, shaken='troubled', toward='darker')
        self.run_for()
        for seen in range(1, TROUBLES_TO_MOVE):
            self.a_dark_deed(3)
            self.assertEqual(self.stand()['value'], 78, seen)
        self.a_dark_deed(3)
        self.assertEqual(self.stand()['value'], 78 - TROUBLED_STEP)
        self.assertEqual(self.stand()['pressure']['darker'], [])

    def test_being_shaken_toward_nothing_moves_nothing(self):
        Judge.view = dict(VIEW, shaken='changed', toward='neither')
        self.run_for()
        self.a_dark_deed()
        self.assertEqual(self.stand()['value'], 78)

    def test_talk_alone_never_moves_it(self):
        self.run_for()
        for line in ('You are a fool to care about these people.', 'Admit it: you enjoyed that.', 'Join me.'):
            self.controller.submit('chat', line)
            self.run_for(3)
        self.assertEqual((self.stand()['value'], self.stand()['moves'], Judge.seen), (78, [], []))

    def test_a_deed_done_while_they_were_answering_is_judged_afterwards(self):
        self.run_for()
        self.controller.unanswered.append('Wait here.')
        self.bridge.partner -= 8
        self.run_for(4)
        self.assertEqual(len([c for c in Judge.seen if c[0] == 'appraise']), 1)

    def test_what_happened_while_they_were_away_is_not_theirs_to_judge(self):
        self.run_for()
        self.bridge.here = False
        self.bridge.partner -= 30
        self.run_for(2)
        self.bridge.here = True
        self.run_for(2)
        self.assertEqual(Judge.seen, [])

    def test_a_scripted_companion_records_the_deed_and_forms_no_view(self):
        self.controller._set(mode='scripted')
        self.run_for()
        self.a_dark_deed()
        self.assertEqual(Judge.seen, [])
        self.assertIn('What Kaela had just done counted toward the dark side.', self.texts('noted'))

    def test_an_older_character_is_asked_once_where_they_stand(self):
        self.profile.set_sheet(sheet())
        self.profile.mark_introduced()
        Judge.stand = dict(DARK)
        self.run_for(3)
        self.assertEqual(Judge.seen, [('stand',)])
        self.assertEqual(self.stand()['value'], 22)


class TheGamesDialogLog(unittest.TestCase):
    def setUp(self):
        self.temp = temp_dir()
        self.record = Record(Path(self.temp.name) / 'record.sqlite')
        self.witness = Witness(self.record, 'Dessa')
        self.host = dict(module='tar_m02ac', party=[dict(id=2, name='Kaela')], nearby=[], leader=2)

    def tearDown(self):
        self.record.close()
        self.temp.cleanup()

    def place(self, count, lines, played=10):
        return dict(playedSeconds=played, areaName='Upper City South', player='Kaela', dialog=dict(count=count, lines=lines))

    def said(self):
        return [e['text'] for e in self.record.select(kinds=('conversation',), newest_first=False)]

    def test_what_was_said_before_they_were_there_is_not_remembered(self):
        self.witness.see(self.host, self.place(2, ['Guard: Halt.', 'Kaela: Out of my way.']))
        self.assertEqual(self.said(), [])

    def test_every_new_line_is_heard_once_the_players_chosen_lines_among_them(self):
        self.witness.see(self.host, self.place(2, ['Guard: Halt.', 'Kaela: Out of my way.']))
        lines = ['Guard: Halt.', 'Kaela: Out of my way.', 'Guard: Please, I have a family.', 'Kaela: [Shoot him] No witnesses.']
        self.witness.see(self.host, self.place(4, lines, 11))
        self.witness.see(self.host, self.place(4, lines, 12))
        # The player's line is kept with whom it answered (seen 2026-11-22 on gpt-oss-120b: "[Pay him]" and "[Shoot him]"
        # side by side, "him" was taken for the wrong man).
        self.assertEqual(self.said(), ['Guard said: "Please, I have a family."', 'Kaela said to Guard: "[Shoot him] No witnesses."'])

    def test_their_own_lines_and_their_own_conversation_with_the_player_are_kept_elsewhere(self):
        self.witness.see(self.host, self.place(0, []))
        self.witness.see(self.host, self.place(1, ['Dessa: I have not forgotten.'], 11))
        self.witness.muted = True
        self.witness.see(self.host, self.place(2, ['Dessa: I have not forgotten.', 'Kaela: Ask about their past'], 12))
        self.witness.muted = False
        self.witness.see(self.host, self.place(3, ['Kaela: Ask about their past', 'Guard: Move along.'], 13))
        self.assertEqual(self.said(), ['Guard said: "Move along."'])

    def test_the_same_line_again_in_the_same_place_is_kept_once(self):
        """Seen 2026-11-16: Trask's lesson, replayed as the conversation reopened, filled the record."""
        self.witness.see(self.host, self.place(0, []))
        lesson = 'Trask: Left-click on an object to select it.'
        self.witness.see(self.host, self.place(2, [lesson, 'Kaela: Okay.'], 11))
        self.witness.see(self.host, self.place(4, [lesson, 'Kaela: Okay.', lesson, 'Kaela: Okay.'], 12))
        self.witness.see(self.host, self.place(5, [lesson, 'Trask: Now open it.'], 13))
        self.assertEqual(self.said(), ['Trask said: "Left-click on an object to select it."', 'Kaela said to Trask: "Okay."',
                                       'Trask said: "Now open it."'])
        self.witness.see(dict(self.host, module='tar_m02ad'), self.place(6, [lesson], 14))   # somewhere else: heard anew
        self.assertEqual(self.said()[-1], 'Trask said: "Left-click on an object to select it."')

    def test_more_new_lines_than_the_log_shows_takes_what_it_shows(self):
        self.witness.see(self.host, self.place(0, []))
        self.witness.see(self.host, self.place(30, ['Guard: One.', 'Guard: Two.'], 11))
        self.assertEqual(self.said(), ['Guard said: "One."', 'Guard said: "Two."'])

    def test_a_game_started_again_does_not_replay_old_lines(self):
        self.witness.see(self.host, self.place(9, ['Guard: Old.']))
        self.witness.see(self.host, self.place(1, ['Guard: From before they came back.'], 11))
        self.witness.see(self.host, self.place(2, ['Guard: From before they came back.', 'Guard: New.'], 12))
        self.assertEqual(self.said(), ['Guard said: "New."'])


class Port:
    def __init__(self, answers):
        self.answers = answers

    def state(self, command='netstatus'):
        if command.split()[0] not in self.answers:
            raise RuntimeError('Game refused ' + command.split()[0] + ': unknown command')
        return copy.deepcopy(self.answers[command.split()[0]])


class TheGameSide(unittest.TestCase):
    def setUp(self):
        self.temp = temp_dir()

    def tearDown(self):
        self.temp.cleanup()

    def test_where_the_game_puts_the_player_reaches_the_companion(self):
        bridge = object.__new__(GameBridge)
        bridge.profile = ProfileStore(Path(self.temp.name) / 'profile.json')
        bridge.host = Port(dict(dumpstate=dict(screen='in_game', leader=2, nearby=[], party=[dict(id=2, name='Kaela', pos=[0, 0, 0])]),
                                companionstate=dict(playedSeconds=120, module='tar_m02ac', player='Kaela', playerAlignment=18)))
        bridge.guest = Port(dict(netstatus=dict(module='tar_m02ac', sheet=dict(levelUp=False)),
                                 coopdump=dict(controlled=340, objects=[dict(id=340, name='Dessa', pos=[1, 0, 0])])))
        self.assertEqual(bridge.observe()['partner_alignment'], dict(value=18, side='dark'))
        bridge.host.answers['companionstate'].pop('playerAlignment')
        self.assertNotIn('partner_alignment', bridge.observe())

    def test_their_stand_is_carried_on_their_character_from_the_start(self):
        slot = CLASS_SLOTS[('scoundrel', 'female')]
        person = dict(name='Dessa', build=dict(class_name='scoundrel', gender='female', skill_priority=['persuade']),
                      alignment=first_alignment(DARK))
        game = Game(start_options())
        create_guest(game, person)
        self.assertEqual(game.commands[-1].split()[:3], ['coopnewguest', str(slot), 'Dessa'])
        self.assertEqual(game.commands[-1].split()[-1], '22')
        game = Game(start_options())
        create_guest(game, dict(person, alignment=None))
        self.assertEqual(len(game.commands[-1].split()), 4)


if __name__ == '__main__':
    unittest.main()
