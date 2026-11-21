"""Duels between those who travel together (duel.py, and what the bridge, profile and controller do with one)."""
import json
from pathlib import Path
import sys
import time
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_character_sheet import sheet, temp_dir  # noqa: E402
from test_mood import Line, reply, said, who  # noqa: E402
from kotor_player2 import duel  # noqa: E402
from kotor_player2.company import Company  # noqa: E402
from kotor_player2.controller import Controller  # noqa: E402
from kotor_player2.engine import GameBridge  # noqa: E402
from kotor_player2.persona import briefing  # noqa: E402
from kotor_player2.player2 import Player2Client, soften_decision, validate_decision  # noqa: E402
from kotor_player2.profile import ProfileStore  # noqa: E402

GAME_ID = '01234567-89ab-cdef-0123-456789abcdef'


class Words(unittest.TestCase):
    def test_the_record_says_who_yielded_to_whom(self):
        self.assertEqual(duel.outcome_words('Dessa', 'Veya', 'Veya'), 'Dessa and Veya fought a duel to the first to yield. Veya yielded to Dessa.')
        self.assertIn('neither yielded', duel.outcome_words('Dessa', 'Veya', '', drawn=True))

    def test_the_note_after_it_is_theirs_and_names_the_other(self):
        self.assertIn('You yielded: Veya had the better of you.', duel.over_note('Dessa', 'Veya', 'Dessa'))
        self.assertIn('Veya yielded to you.', duel.over_note('Dessa', 'Veya', 'Veya'))
        self.assertIn('to Veya now, by name', duel.over_note('Dessa', 'Veya', 'Veya'))

    def test_a_lesson_is_a_sentence_or_two_about_something(self):
        self.assertEqual(duel.check_lesson(dict(lesson='  I hold back   when it matters. ', about='myself')),
                         dict(lesson='I hold back when it matters.', about='myself'))
        for bad in (dict(lesson='no', about='myself'), dict(lesson='A good long lesson.', about='luck'), None):
            with self.assertRaises(ValueError):
                duel.check_lesson(bad)


class Rivalry(unittest.TestCase):
    """Idea 2, approved 2026-11-16: wins, losses and grudges add up, and a rematch carries history."""
    def test_bouts_add_up_and_are_in_front_of_them(self):
        with temp_dir() as folder:
            store = ProfileStore(Path(folder) / 'p.json')
            store.set_sheet(sheet())
            store.count_bout('Veya', True)
            store.count_bout('Veya', False)
            tally = store.count_bout('Veya', True)
            self.assertEqual({k: tally[k] for k in ('won', 'lost', 'drawn', 'last')}, dict(won=2, lost=1, drawn=0, last='won'))
            text = briefing(ProfileStore(Path(folder) / 'p.json').snapshot())
            self.assertIn('YOU AND THOSE YOU TRAVEL WITH: BOUTS AND GIFTS', text)
            self.assertIn('- Veya: 3 bouts; you won 2, yielded 1. The last time you won.', text)

    def test_a_rematch_says_how_things_stand(self):
        tally = dict(won=1, lost=2, drawn=0, last='lost')
        self.assertIn('You have fought them 3 times before: you won 1, yielded 2.', duel.drawn_on_note('Veya', tally))
        self.assertIn('All told you have fought them 3 times: you won 1, yielded 2.', duel.over_note('Dessa', 'Veya', 'Dessa', tally=tally))
        self.assertNotIn('fought them', duel.drawn_on_note('Veya'))
        with temp_dir() as folder:
            store = ProfileStore(Path(folder) / 'p.json')
            with self.assertRaises(ValueError):
                store.count_bout('', True)


class TheIntent(unittest.TestCase):
    def test_a_duel_needs_someone_to_fight(self):
        good = dict(reply='Draw.', intent=dict(kind='duel', target_id=7, skill=None), build=None, remember=[])
        self.assertEqual(validate_decision(dict(good))['intent']['kind'], 'duel')
        bad = dict(good, intent=dict(kind='duel', target_id=None, skill=None))
        with self.assertRaises(ValueError):
            validate_decision(bad)
        self.assertEqual(soften_decision(dict(bad))['intent']['kind'], 'keep')

    def test_every_reply_knows_what_a_duel_is(self):
        wire = Line(reply(json.dumps(said())))
        Player2Client(GAME_ID, opener=wire).decide(who(), 'Which way?', {})
        rules = wire.sent[0]['payload']['messages'][0]['content']
        self.assertIn(duel.RULE.strip(), rules)
        self.assertIn('the one way to fight someone travelling with you is a duel', rules)


class Lessons(unittest.TestCase):
    def test_kept_for_the_rest_of_the_journey_and_in_front_of_them(self):
        with temp_dir() as folder:
            store = ProfileStore(Path(folder) / 'p.json')
            store.set_sheet(sheet())
            store.add_lesson('Veya fights dirty when she is losing; I will not turn my back on her.', 'them', 'Veya', False)
            again = ProfileStore(Path(folder) / 'p.json')                 # kept on disk
            self.assertEqual(again.snapshot()['lessons'][0]['against'], 'Veya')
            text = briefing(again.snapshot())
            self.assertIn('WHAT YOUR FIGHTS WITH THOSE YOU TRAVEL WITH HAVE TAUGHT YOU', text)
            self.assertIn('I will not turn my back on her. (from a duel with Veya, which you lost)', text)

    def test_only_the_newest_few_are_carried(self):
        with temp_dir() as folder:
            store = ProfileStore(Path(folder) / 'p.json')
            store.set_sheet(sheet())
            for n in range(duel.LESSONS_KEPT + 3):
                store.add_lesson(f'Lesson number {n} of many.', 'fighting', 'Veya', True)
            kept = store.snapshot()['lessons']
            self.assertEqual(len(kept), duel.LESSONS_KEPT)
            self.assertTrue(kept[-1]['lesson'].startswith(f'Lesson number {duel.LESSONS_KEPT + 2}'))
            with self.assertRaises(ValueError):
                store.add_lesson('', 'fighting', 'Veya', True)


class Host:
    """The game's host: a party, and coopduel as the engine fork answers it."""
    def __init__(self):
        self.sent, self.hp = [], {11: 30, 12: 30}

    def state(self, command):
        if command == 'netstatus':
            return dict(partySeats=dict(taken=2, present=[11, 12]))
        # As the game has it: those in the party seats are not in the host's party list, only around it.
        return dict(party=[dict(id=2, name='Kaela')], nearby=[dict(id=11, name='Dessa'), dict(id=12, name='Veya'), dict(id=40, name='Trask')])

    def cmd(self, command):
        self.sent.append(command)
        if command == 'coopduel status':
            side = lambda i: dict(hp=self.hp[i], max=30, yielded=self.hp[i] <= 1)  # noqa: E731
            return dict(output=[json.dumps(dict(duels=[dict(a=11, b=12, first=side(11), second=side(12))]))])
        return dict(output=['{"duel":"ok"}'])


class TheBridge(unittest.TestCase):
    def bridge(self):
        bridge = GameBridge.__new__(GameBridge)
        bridge.host = Host()
        return bridge

    def test_a_duel_with_someone_travelling_with_them(self):
        bridge = self.bridge()
        context = dict(own=dict(id=11), leader=dict(id=2, name='Kaela'))
        self.assertEqual(bridge.duel_with(12, context), 'Duel begun with Veya.')
        self.assertIn('coopduel start 11 12', bridge.host.sent)
        self.assertEqual((bridge.last_duel['a'], bridge.last_duel['b'], bridge.last_duel['against']), (11, 12, 'Veya'))
        self.assertEqual(bridge.duel_with(2, context), 'Duel begun with Kaela.')     # their partner too

    def test_seated_but_beyond_what_the_host_lists_near_is_still_travelling_with_them(self):
        """Seen 2026-11-16: "Quimus isn't traveling with us"."""
        bridge = self.bridge()
        bridge.host.state = lambda command: (dict(partySeats=dict(taken=2, present=[11, 13])) if command == 'netstatus'
                                             else dict(party=[dict(id=2, name='Kaela')], nearby=[dict(id=11, name='Dessa')]))
        context = dict(own=dict(id=11), leader=dict(id=2), travellers={'Quimus': 13, 'Carth Onasi': 7})
        self.assertEqual(bridge.duel_with(13, context), 'Duel begun with Quimus.')
        with self.assertRaises(ValueError):
            bridge.duel_with(7, context)             # in the game's own party, not a seat: as before

    def test_seen_under_an_id_their_body_has_since_lost_the_bout_is_with_who_they_are_now(self):
        bridge = self.bridge()
        context = dict(own=dict(id=11), leader=dict(id=2), travellers={'Veya': 351})
        self.assertEqual(bridge.duel_with(351, context), 'Duel begun with Veya.')
        self.assertIn('coopduel start 11 12', bridge.host.sent)

    def test_chosen_by_an_id_seen_a_moment_ago_the_bout_is_with_who_they_are_now(self):
        """Seen in a hidden game, 2026-11-20: the other companion was chosen as 436, their body was 440 by the time
        the bout began, and it was refused as "not someone travelling with you". What they see now has the new id."""
        bridge = self.bridge()
        bridge.ids_seen = {351: ('Veya', time.monotonic())}
        context = dict(own=dict(id=11), leader=dict(id=2), travellers={'Veya': 12})
        self.assertEqual(bridge.duel_with(351, context), 'Duel begun with Veya.')
        self.assertIn('coopduel start 11 12', bridge.host.sent)

    def test_an_id_seen_lately_is_no_way_to_a_stranger(self):
        bridge = self.bridge()
        bridge.ids_seen = {351: ('Trask', time.monotonic())}     # near, but not in a seat or the party
        with self.assertRaises(ValueError):
            bridge.duel_with(351, dict(own=dict(id=11), leader=dict(id=2), travellers={'Veya': 12}))

    def test_not_with_a_stranger_or_themselves(self):
        bridge = self.bridge()
        context = dict(own=dict(id=11), leader=dict(id=2))
        for target in (99, 11, 40):                     # a stranger, themselves, someone near who is not in the party
            with self.assertRaises(ValueError):
                bridge.duel_with(target, context)

    def test_a_breather_before_another_and_both_put_back_as_they_were(self):
        # Seen 2026-11-16: rematches seconds apart, each over at once with the loser still on one hit point.
        bridge = self.bridge()
        bridge.duel_ended = time.monotonic()
        with self.assertRaises(ValueError) as caught:
            bridge.duel_with(12, dict(own=dict(id=11), leader=dict(id=2)))
        self.assertIn('catching your breath', str(caught.exception))
        bridge.duel_restore(dict(hp={11: 24, 12: 30, 13: None}))
        self.assertEqual([c for c in bridge.host.sent if c.startswith('setvitals')], ['setvitals hp=24 @11', 'setvitals hp=30 @12'])

    def test_how_it_stands_by_the_game(self):
        bridge = self.bridge()
        self.assertEqual(bridge.duel_status()[0]['second'], dict(hp=30, max=30, yielded=False))


class Guest:
    def cmd(self, command):
        return dict(output=[])


class Bridge:
    """One companion's bridge in a game with a duel in it."""
    def __init__(self, host, own_id):
        self.host, self.guest, self.own_id = host, Guest(), own_id
        self.last_duel = None

    def observe(self):
        return dict(connected=True, actions_allowed=True, own=dict(id=self.own_id), leader=dict(id=2, name='Kaela'))

    def ready(self):
        return False

    def follow(self):
        pass

    def intent(self, intent):
        return 'queued'

    def duel_status(self):
        return GameBridge.duel_status(self)

    def duel_end(self, a, b):
        self.host.cmd(f'coopduel end {a} {b}')

    def close(self):
        pass


class Lessoner:
    def __init__(self, game_id):
        self.last_model = 'stand-in'

    def duel_lesson(self, profile, happened, history=''):
        return dict(lesson=f"{profile['name']} learned something from: {happened}", about='fighting')


class TwoInADuel(unittest.TestCase):
    def setUp(self):
        self.temp = temp_dir()
        folder = Path(self.temp.name)
        self.host, company = Host(), Company()
        self.controllers = []
        for name, own in (('Dessa', 11), ('Veya', 12)):
            store = ProfileStore(folder / f'{name}.json')
            store.set_sheet(dict(sheet(), identity=dict(sheet()['identity'], name=name)))
            store.configure({'game_client_id': GAME_ID})
            controller = Controller(folder, store, bridge=Bridge(self.host, own), client_factory=Lessoner, company=company)
            controller.state['mode'] = 'player2'
            controller.state['context'] = dict(own=dict(id=own), leader=dict(id=2, name='Kaela'), module='end_m01aa')
            company.join(name, controller)
            self.controllers.append(controller)

    def tearDown(self):
        for c in self.controllers:
            for pool in ('executor', 'early_executor', 'health_executor', 'life_executor', 'memory_executor'):
                getattr(c, pool).shutdown(wait=True, cancel_futures=True)
            c.close_memory()
        self.temp.cleanup()

    def test_drawn_on_fought_yielded_spoken_and_learned_from(self):
        dessa, veya = self.controllers
        dessa.bridge.last_duel = dict(a=11, b=12, against='Veya', started=time.monotonic())
        dessa._watch_duel(dessa.state['context'], time.monotonic())
        self.assertTrue(veya.duel and not veya.duel['mine'])
        self.assertTrue(veya.peer_waiting[0].startswith('[Dessa has just squared up to you'))
        dessa._watch_duel(dessa.state['context'], time.monotonic() + 2)     # still standing: goes on
        self.assertIsNotNone(dessa.duel)
        self.host.hp[12] = 1                                              # Veya is down to the floor a duel keeps her on
        dessa._watch_duel(dessa.state['context'], time.monotonic() + 4)
        self.assertIn('coopduel end 11 12', self.host.sent)
        self.assertIsNone(dessa.duel)
        self.assertIsNone(veya.duel)
        for c, words in ((dessa, 'Veya yielded to you.'), (veya, 'You yielded: Dessa had the better of you.')):
            self.assertIn(words, c.peer_waiting[0])
            self.assertTrue(any('yielded to Dessa' in e['text'] for e in c._memory().select(kinds=('noted',))))
        for c, won in ((dessa, True), (veya, False)):
            c.lesson_due = (0, c.lesson_due[1], c.lesson_due[2], c.lesson_due[3])
            c._maybe_lesson(time.monotonic())
            c.lesson_pending[0].result(timeout=10)
            c._maybe_lesson(time.monotonic())
            kept = c.profile.snapshot()['lessons']
            self.assertEqual((len(kept), kept[0]['won']), (1, won))

    def test_the_one_fought_is_told_even_while_their_body_is_away(self):
        # Seen 2026-11-16: matched by body alone, the one fought kept nothing of the duel.
        dessa, veya = self.controllers
        veya.state['context'] = dict(veya.state['context'], own=None)
        dessa.bridge.last_duel = dict(a=11, b=12, against='Veya', started=time.monotonic() - duel.DUEL_SECONDS - 1)
        dessa._watch_duel(dessa.state['context'], time.monotonic())        # begun and, long over, called off
        self.assertTrue(any(n.startswith('[Dessa has just squared up to you') for n in veya.peer_waiting))
        self.assertTrue(any('neither of you yielded' in n for n in veya.peer_waiting))
        self.assertTrue(any('neither yielded' in e['text'] for e in veya._memory().select(kinds=('noted',))))

    def test_a_lesson_has_them_think_again_about_how_they_fight(self):
        # Idea 1, approved 2026-11-16: what a duel taught them shapes how they fight and what they train.
        from kotor_player2.fight import style_messages
        dessa, _ = self.controllers
        dessa.duel_over('Dessa', 'Veya', 'Dessa')
        dessa.lesson_due = (0,) + dessa.lesson_due[1:]
        dessa._maybe_lesson(time.monotonic())
        dessa.lesson_pending[0].result(timeout=10)
        dessa._maybe_lesson(time.monotonic())
        self.assertEqual(dessa.style_stamp, 'after a lesson')
        self.assertEqual(dessa.style_after_lesson['against'], 'Veya')
        asked = style_messages(briefing(dessa.profile.snapshot()), '', [])[0]['content']
        self.assertIn('WHAT YOUR FIGHTS WITH THOSE YOU TRAVEL WITH HAVE TAUGHT YOU', asked)
        self.assertIn('may change your habit', asked)

    def test_called_off_when_nobody_yields(self):
        dessa, veya = self.controllers
        dessa.bridge.last_duel = dict(a=11, b=12, against='Veya', started=time.monotonic() - duel.DUEL_SECONDS - 1)
        dessa._watch_duel(dessa.state['context'], time.monotonic())
        dessa._watch_duel(dessa.state['context'], time.monotonic() + 2)
        self.assertIsNone(dessa.duel)
        self.assertIn('neither of you yielded', dessa.peer_waiting[0])
        self.assertIsNone(dessa.lesson_due[3])

    def test_what_the_other_says_is_kept_as_heard(self):
        dessa, _ = self.controllers
        dessa._overheard('Veya', 'That door will not open.')
        self.assertIn('Veya said: "That door will not open."', [e['text'] for e in dessa._memory().select(kinds=('conversation',))])

    def test_no_wounds_are_seen_to_in_a_duel(self):
        dessa, _ = self.controllers
        used = []
        dessa.bridge.use_item = lambda *a: used.append(a)
        dessa.duel = dict(a=11, b=12, against='Veya', started=time.monotonic(), mine=True, last_look=0.0)
        dessa._maybe_heal(dict(connected=True, actions_allowed=True), time.monotonic())
        self.assertEqual(used, [])


if __name__ == '__main__':
    unittest.main()
