"""What the companion is told of the world is in the world's own terms (seen in the stress test, 2026-11-16, on
gpt-oss-120b: "the game blocked it - not hostile enough to fire", "the screen's still on this conversation")."""
import json
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_character_sheet import sheet, temp_dir  # noqa: E402
from test_mood import Line, reply, said, who  # noqa: E402
from kotor_player2.engine import GameBridge  # noqa: E402
from kotor_player2.controller import Controller  # noqa: E402
from kotor_player2.persona import IN_WORLD, NOW_SAID, WHY_NOT, body_line, looks, seen_health, since_note, why_not  # noqa: E402
from kotor_player2.record import Record  # noqa: E402
from kotor_player2.player2 import Player2Client  # noqa: E402
from kotor_player2.profile import ProfileStore  # noqa: E402

GAME_ID = '01234567-89ab-cdef-0123-456789abcdef'
PLAYERS_ONLY = ('game', 'screen', 'menu', 'command', 'target', 'refused')


class WhyNot(unittest.TestCase):
    def test_every_reason_the_engine_gives_is_put_in_the_worlds_terms(self):
        for code in ('target_too_far', 'target_invalid', 'item_unavailable', 'skill_unavailable', 'feat_unavailable',
                     'power_unavailable', 'actor_unavailable', 'not_controlled', 'no_slot', 'busy', 'rate_limited',
                     'point_invalid', 'not_supported', 'none'):
            words = why_not(code)
            self.assertIn(code, WHY_NOT)
            self.assertFalse([w for w in PLAYERS_ONLY if w in words.lower()], (code, words))

    def test_the_engine_spelling_with_spaces_and_a_full_stop_is_the_same_reason(self):
        self.assertEqual(why_not('target too far.'), 'it was out of your reach')

    def test_a_reason_already_in_the_worlds_words_goes_through(self):
        self.assertEqual(why_not('they have it on'), 'they have it on')
        self.assertEqual(why_not(''), WHY_NOT['none'])


class TheirOwnRefusals(unittest.TestCase):
    """The companion program's own refusals (engine.py) reach the companion as they are."""
    def bridge(self, nearby):
        bridge = GameBridge.__new__(GameBridge)
        bridge.observe = lambda: dict(connected=True, actions_allowed=True, nearby=nearby)
        return bridge

    def refused(self, intent, nearby):
        with self.assertRaises(ValueError) as caught:
            GameBridge.intent(self.bridge(nearby), intent)
        return str(caught.exception)

    def test_shooting_someone_who_is_no_enemy(self):
        words = self.refused(dict(kind='attack', target_id=5, skill=None),
                             [dict(id=5, name='Republic Soldier', hostile=False, pos=[0, 0, 0])])
        self.assertEqual(words, 'no shot was fired: Republic Soldier is no enemy')

    def test_something_no_longer_there(self):
        words = self.refused(dict(kind='interact', target_id=9, skill=None), [])
        self.assertFalse([w for w in PLAYERS_ONLY if w in words.lower()], words)


class TheRule(unittest.TestCase):
    def test_every_reply_is_told_to_stay_in_the_world(self):
        wire = Line(reply(json.dumps(said())))
        Player2Client(GAME_ID, opener=wire).decide(who(), 'Which way?', {})
        rules = wire.sent[0]['payload']['messages'][0]['content']
        self.assertIn(IN_WORLD.strip(), rules)
        self.assertNotIn('the game is paused', rules)

    def test_with_nothing_close_they_are_told_not_to_describe_the_last_place_again(self):
        # Seen 2026-11-19 on gpt-oss-120b (explorer, tat_m18aa): the game listed nothing near them, and they gave word
        # for word what they had said in the place before ("two Czerka Marker Posts ... fifteen paces").
        wire = Line(reply(json.dumps(said())))
        Player2Client(GAME_ID, opener=wire).decide(who(), 'What do you see?', dict(nearby=[], module='tat_m18aa'))
        rules = wire.sent[0]['payload']['messages'][0]['content']
        self.assertIn('Asked what is around you, name only what "nearby" lists now', rules)
        self.assertIn('When "nearby" is empty, nobody and nothing is close enough to make out', rules)
        # Seen 2026-11-22 on gpt-oss-120b: "the faint outline of a settlement ahead", nothing listed.
        self.assertIn('add no one and nothing to go to', rules)
        self.assertIn('the two or three of what "nearby" lists that stand out', rules)
        self.assertIn('never describe it again as what is around you now', rules)


class HealthAsTheyLook(unittest.TestCase):
    def test_how_someone_looks_by_what_they_have_left(self):
        self.assertEqual([looks(hp, 48) for hp in (48, 47, 30, 16, 7, 0)],
                         ['unhurt', 'only scratched', 'hurt', 'badly hurt', 'barely standing', 'down'])
        self.assertEqual(looks(None, 48), '')

    def test_what_they_are_shown_has_no_numbers_for_anyone(self):
        context = dict(own=dict(id=1, name='Dessa', hp=6, maxhp=6), leader=dict(id=2, name='Kaela', hp=14, maxhp=48),
                       nearby=[dict(id=5, name='Republic Soldier', hp=1, maxhp=20), dict(id=6, name='Remains', hp=0, maxhp=20, dead=True),
                               dict(id=7, name='Door', type='door', locked=True)], fighting=True)
        shown = seen_health(context)
        self.assertNotIn('hp', json.dumps(shown))
        self.assertEqual((shown['own']['looks'], shown['leader']['looks']), ('unhurt', 'badly hurt'))
        self.assertEqual([x.get('looks') for x in shown['nearby']], ['barely standing', 'dead', None])
        self.assertEqual(context['leader']['hp'], 14)      # what the program itself goes by is left as it was

    def test_how_far_things_are_is_words_not_paces(self):
        # Seen 2026-11-22 on gpt-oss-120b: "one about nineteen paces out, the other twenty-two paces away".
        paces = (1.5, 4, 9.9, 19, 22, 40)
        context = dict(nearby=[dict(id=n, name='Turret', dist=d, faction=5, pos=[1.0, 2.0, 0.0], hostile=True)
                               for n, d in enumerate(paces)] + [dict(id=9, name='Box')])
        shown = seen_health(context)
        for key in ('dist', 'faction', 'pos'):     # "belonging to faction 5", read out (2026-11-22)
            self.assertNotIn(key, json.dumps(shown))
        self.assertEqual([x.get('how_far') for x in shown['nearby']],
                         ['beside you', 'a few steps away', 'close by', 'a short way off', 'a short way off', 'some way off', None])
        self.assertEqual(context['nearby'][0]['dist'], 1.5)   # the program still goes by the number
        # "a hulking, armored creature" for a gang member (2026-11-22): the game's word for anyone alive is not shown.
        shown = seen_health(dict(nearby=[dict(id=1, name='Black Vulkar', type='creature'), dict(id=2, name='Door', type='door')]))
        self.assertEqual([x.get('type') for x in shown['nearby']], [None, 'door'])

    def test_what_is_around_them_shows_only_what_stands_out(self):
        # Seen 2026-11-22 on gpt-oss-120b at Taris and Anchorhead: every entry carried "dead": false, "hostile": false,
        # "locked": false, "open": false and "unhurt", and the look gave each one in turn.
        context = dict(own=dict(id=1, name='Dessa', hp=6, maxhp=6, dead=False),
                       nearby=[dict(id=5, name='Black Vulkar', tag='blackvulka034', hp=20, maxhp=20, dead=False, hostile=False),
                               dict(id=6, name='Rakghoul', hp=3, maxhp=20, dead=False, hostile=True),
                               dict(id=7, name='Standard Door', tag='tar04_stddoor', type='door', dead=None, hostile=False,
                                    locked=False, open=False),
                               dict(id=8, name='Door', type='door', locked=True, open=False)])
        shown = seen_health(context)
        self.assertEqual(shown['nearby'], [dict(id=5, name='Black Vulkar'),
                                           dict(id=6, name='Rakghoul', hostile=True, looks='barely standing'),
                                           dict(id=7, name='Standard Door', type='door'),
                                           dict(id=8, name='Door', type='door', locked=True)])
        self.assertEqual(shown['own']['looks'], 'unhurt')    # asked how they are, they are told
        rules = Player2Client(GAME_ID)._decision_request(who(), 'What do you see?', context)[0][0]['content']
        self.assertIn('someone with no "looks" is unhurt, a door with no "locked" is not locked', rules)
        self.assertNotIn('tar04_stddoor', rules)

    def test_how_far_off_is_marked_only_for_anyone_hostile_and_a_placeable_is_just_a_thing(self):
        # Seen 2026-11-23 on gpt-oss-120b at Anchorhead and the Leviathan: with "how_far" on every entry each was given
        # its distance in turn, and "a placeable Droid Upgrades".
        context = dict(nearby=[dict(id=1, name='Technician', dist=1.0, hostile=True),
                               dict(id=2, name='Droid Upgrades', type='placeable', dist=3.0),
                               dict(id=3, name='Duros Miner', type='creature', dist=6.0),
                               dict(id=4, name='Standard Door', type='door', dist=9.0),
                               dict(id=5, name='static', type='door', dist=10.0)])
        shown = seen_health(context)['nearby']
        self.assertEqual([x.get('how_far') for x in shown], ['beside you', None, None, None, None])
        self.assertEqual([x.get('type') for x in shown], [None, None, None, 'door', 'door'])
        self.assertEqual(shown[4], dict(id=5, type='door'))   # the game's internal label is no name
        rules = Player2Client(GAME_ID)._decision_request(who(), 'What do you see?', context)[0][0]['content']
        self.assertIn('how far off ("how_far") is marked only for anyone hostile', rules)
        self.assertIn('call it a door', rules)

    def test_the_reply_is_sent_no_health_numbers(self):
        wire = Line(reply(json.dumps(said())))
        Player2Client(GAME_ID, opener=wire).decide(who(), 'Which way?', dict(leader=dict(id=2, name='Kaela', hp=14, maxhp=48)))
        rules = wire.sent[0]['payload']['messages'][0]['content']
        self.assertIn('"looks": "badly hurt"', rules)
        self.assertNotIn('"hp"', rules)


class SinceTheyLastSpoke(unittest.TestCase):
    """What happened around them since they last answered goes with the player's next line (seen in the stress test,
    2026-11-16: Trask's last words sat unheeded in a long list further up, and no one spoke of a body beside them)."""
    def controller(self, record):
        controller = Controller.__new__(Controller)
        controller.spoke_mark, controller.bodies_seen = None, set()
        return controller, record

    def test_only_what_is_new_since_they_last_answered(self):
        with temp_dir() as folder:
            record = Record(Path(folder) / 'r.sqlite')
            controller, _ = self.controller(record)
            record.append('conversation', 'Trask said: "You can left-click on an object."', how='heard', played=10)
            self.assertEqual(controller._since_they_spoke(record, {}), [])      # the first answer: nothing marked yet
            record.append('conversation', 'Trask said: "Damn - another Dark Jedi! I\'ll try to hold him off, you get to the escape pods! Go!"',
                          how='heard', played=20)
            record.append('said_player', 'Kaela said to you: "We need to keep going."', how='heard', played=21)
            got = controller._since_they_spoke(record, {})
            self.assertEqual(got, ['Trask said: "Damn - another Dark Jedi! I\'ll try to hold him off, you get to the escape pods! Go!"'])
            self.assertEqual(controller._since_they_spoke(record, {}), [])      # told once

    def test_a_place_reached_stays_however_much_is_said_there_after(self):
        # Seen 2026-11-19 on gpt-oss-120b: four lines of Marlena Venn's talk pushed the arrival out of the note, and
        # asked what was around them they described the place before, word for word.
        with temp_dir() as folder:
            controller, record = self.controller(Record(Path(folder) / 'r.sqlite'))
            record.append('arrival', 'Arrived at Tatooine - Eastern Dune Sea.', how='saw', played=1)
            controller._since_they_spoke(record, {})
            record.append('arrival', 'Arrived at Tatooine - Dune Sea.', how='saw', played=10)
            for n in range(5):
                record.append('conversation', f'Marlena Venn said: "Line {n}."', how='heard', played=11 + n)
            near = dict(nearby=[dict(id=5, name='Rakghoul', type='creature', dead=True, dist=2.0)])
            got = controller._since_they_spoke(record, near)
            self.assertEqual(got, ['Arrived at Tatooine - Dune Sea.', 'Marlena Venn said: "Line 3."', 'Marlena Venn said: "Line 4."',
                                   'The body of a Rakghoul lies right beside you.'])
            self.assertIn('Arrived at Tatooine - Dune Sea.', since_note(got))
            record.append('conversation', 'Marlena Venn said: "One more."', how='heard', played=20)
            self.assertEqual(controller._since_they_spoke(record, {}), ['Marlena Venn said: "One more."'])   # told once

    def test_a_body_newly_beside_them_once(self):
        with temp_dir() as folder:
            controller, record = self.controller(Record(Path(folder) / 'r.sqlite'))
            near = dict(nearby=[dict(id=5, name='Republic Soldier', type='creature', dead=True, dist=2.0),
                                dict(id=6, name='Door', type='door', locked=True)])
            self.assertEqual(controller._since_they_spoke(record, near), ['The body of a Republic Soldier lies right beside you.'])
            self.assertEqual(controller._since_they_spoke(record, near), [])

    def test_a_body_spotted_on_a_tick_is_kept_by_its_live_name_even_if_the_corpse_fades_before_they_speak(self):
        with temp_dir() as folder:
            controller, record = self.controller(Record(Path(folder) / 'r.sqlite'))
            controller._spot_bodies(dict(connected=True, module='end_m01aa',
                                         nearby=[dict(id=5, name='Republic Soldier', type='creature', dead=False, dist=4.0)]))
            controller._spot_bodies(dict(connected=True, module='end_m01aa',
                                         nearby=[dict(id=5, name='Remains', type='creature', dead=True, dist=4.0)]))
            record.append('noted', 'Internal note after last turn.', how='concluded', played=12)
            # The corpse has despawned by the time the player speaks, and internal 'noted' lines stay out.
            self.assertEqual(controller._since_they_spoke(record, dict(module='end_m01aa', nearby=[])),
                             ['The body of a Republic Soldier lies a few paces from you.'])
            # Leaving the area clears bodies spotted in the previous module.
            controller._spot_bodies(dict(connected=True, module='end_m01aa',
                                         nearby=[dict(id=9, name='Sith Soldier', type='creature', dead=True, dist=2.0)]))
            controller._spot_bodies(dict(connected=True, module='end_m01ab', nearby=[]))
            self.assertEqual(controller._since_they_spoke(record, dict(module='end_m01ab', nearby=[])), [])

    def test_what_the_game_leaves_of_a_body_is_a_body(self):
        with temp_dir() as folder:
            controller, record = self.controller(Record(Path(folder) / 'r.sqlite'))
            near = dict(nearby=[dict(id=353, name='Remains', tag='body bag', type='placeable', dist=1.9, container=True),
                                dict(id=7, name='Footlocker', tag='end_locker01', type='placeable', dist=2.5, container=True)])
            self.assertEqual(controller._since_they_spoke(record, near), ['The body of someone lies right beside you.'])

    def test_the_note_goes_with_the_line_and_the_line_is_marked(self):
        wire = Line(reply(json.dumps(said())))
        Player2Client(GAME_ID, opener=wire).decide(who(), 'We need to keep going.',
                                                   dict(_since=['Trask said: "Go!"', 'The body of someone lies a few paces from you.']))
        last = wire.sent[0]['payload']['messages'][-1]['content']
        note, line = last.split(NOW_SAID)
        self.assertTrue(note.startswith('[Since you last spoke, around you: Trask said: "Go!" The body of someone'))
        self.assertEqual(line, 'We need to keep going.')
        self.assertNotIn('_since', wire.sent[0]['payload']['messages'][0]['content'])

    def test_the_note_keeps_the_newest_few(self):
        note = since_note(['one', 'two', 'three', 'four', 'five'])
        self.assertNotIn('one.', note)
        self.assertIn('five.', note)
        self.assertEqual(since_note([]), '')
        self.assertEqual(body_line(dict(name='Remains', dist=9)), 'The body of someone lies a few paces from you.')


class NotesAreNotTheirPartner(unittest.TestCase):
    def test_how_a_note_sat_with_them_is_not_kept_as_something_said(self):
        with temp_dir() as folder:
            store = ProfileStore(Path(folder) / 'p.json')
            store.set_sheet(sheet())
            store.record_turn('[What happened, as it really was] You tried Security on Door. It did not work.', 'Locked.', [],
                              inner=dict(thought='Annoying.', landed='stung', depth=2))
            self.assertEqual(store.snapshot().get('inner') or [], [])
            store.record_turn('You were slow back there.', 'Was I.', [], inner=dict(thought='Rude.', landed='stung', depth=2))
            self.assertEqual([k['about'] for k in store.snapshot()['inner']], ['You were slow back there.'])


if __name__ == '__main__':
    unittest.main()
