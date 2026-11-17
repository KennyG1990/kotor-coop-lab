"""Talks aboard (approved idea 5): on the Ebon Hawk, between worlds, one companion turns to the other about what they
have just been through; the player may listen or join (company.py, Controller._maybe_ship_talk)."""
from concurrent.futures import Future
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from kotor_player2 import company as companies  # noqa: E402
from kotor_player2.budget import BACKGROUND  # noqa: E402
from kotor_player2.company import Company  # noqa: E402
from kotor_player2.persona import opening_messages  # noqa: E402


class Clock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now


def pair():
    clock = Clock()
    c = Company(clock=clock)
    c.join('Dessa')
    c.join('Korvan')
    return c, clock


class Aboard(unittest.TestCase):
    def test_one_talk_a_boarding_and_it_is_said_to_the_other(self):
        c, clock = pair()
        self.assertEqual(c.claim_ship_talk('Dessa'), 'Korvan')
        self.assertIsNone(c.claim_ship_talk('Korvan'))         # this boarding has its talk
        self.assertTrue(c.ship_talk_lately())
        clock.now += companies.SHIP_GAP
        self.assertFalse(c.ship_talk_lately())

    def test_nothing_said_gives_the_talk_back(self):
        c, _ = pair()
        c.claim_ship_talk('Dessa')
        c.release_ship_talk('Korvan')                          # only the one who opened it can
        self.assertTrue(c.ship_talk_lately())
        c.release_ship_talk('Dessa')
        self.assertFalse(c.ship_talk_lately())
        self.assertEqual(c.claim_ship_talk('Korvan'), 'Dessa')

    def test_they_take_turns_opening(self):
        c, clock = pair()
        c.claim_ship_talk('Dessa')
        clock.now += companies.SHIP_GAP
        self.assertIsNone(c.claim_ship_talk('Dessa'))          # Korvan has the first chance at this one
        self.assertEqual(c.claim_ship_talk('Korvan'), 'Dessa')
        clock.now += companies.SHIP_GAP
        self.assertIsNone(c.claim_ship_talk('Korvan'))
        clock.now += companies.SHIP_YIELD                      # Dessa did not take it: Korvan may
        self.assertEqual(c.claim_ship_talk('Korvan'), 'Dessa')

    def test_alone_there_is_nobody_to_turn_to(self):
        c = Company(clock=Clock())
        c.join('Dessa')
        self.assertIsNone(c.claim_ship_talk('Dessa'))

    def test_in_a_talk_lines_are_answered_without_names_a_few_times_each_way(self):
        c, clock = pair()
        c.claim_ship_talk('Dessa')
        answered = {'Dessa': 0, 'Korvan': 0}
        speaker, listener = 'Dessa', 'Korvan'
        for _ in range(10):
            clock.now += 6                                      # each reply takes a few seconds
            if c.answers_peer(listener, speaker, 'That droid nearly had us.'):
                answered[listener] += 1
                speaker, listener = listener, speaker
            else:
                break
        self.assertEqual(answered, {'Dessa': companies.SHIP_STREAK, 'Korvan': companies.SHIP_STREAK})

    def test_the_player_joining_ends_the_talk_and_is_answered(self):
        c, clock = pair()
        c.claim_ship_talk('Dessa')
        clock.now += 6
        self.assertTrue(c.answers_peer('Korvan', 'Dessa', 'You froze back there.'))
        self.assertTrue(c.answers_player('Korvan', 'Korvan, did you?'))
        clock.now += 6
        self.assertFalse(c.answers_peer('Dessa', 'Korvan', 'I did not freeze.'))   # no name, no talk aboard any more

    def test_outside_a_talk_a_line_without_their_name_is_not_answered(self):
        c, clock = pair()
        clock.now += 100
        self.assertFalse(c.answers_peer('Korvan', 'Dessa', 'That droid nearly had us.'))
        self.assertTrue(c.answers_peer('Korvan', 'Dessa', 'Korvan, that droid nearly had us.'))

    def test_the_opening_is_background_and_says_who_they_turn_to(self):
        self.assertIn('companion_ship_talk', BACKGROUND)
        from kotor_player2.profile import ProfileStore
        from test_character_sheet import sheet
        import tempfile
        with tempfile.TemporaryDirectory() as folder:
            store = ProfileStore(Path(folder) / 'profile.json')
            store.set_sheet(sheet('Dessa'))
            messages = opening_messages(store.snapshot(), 'You have just come aboard.', ['A fight with two droids ended.'],
                                        'Host', to='Korvan')
        self.assertIn('turn to Korvan', messages[0]['content'])
        self.assertIn('A fight with two droids ended.', messages[1]['content'])


class Record:
    def __init__(self, entries):
        self.entries = entries                                  # newest last; ids rise
        self.appended = []

    def select(self, kinds=None, limit=50, **_):
        rows = [e for e in reversed(self.entries) if kinds is None or e['kind'] in kinds]
        return rows[:limit]

    def append(self, kind, text, **more):
        self.appended.append((kind, text, more))


class TheController(unittest.TestCase):
    def make(self, entries, module='ebo_m12aa', rolls=0.1):
        from kotor_player2.controller import Controller

        class Client:
            asked = []

            def speak_first(self, profile, occasion, recent=(), partner='', to=''):
                Client.asked.append(dict(occasion=occasion, recent=list(recent), partner=partner, to=to))
                return 'You froze when the droid turned.'

        class Now:
            def submit(self, fn, *args, **kw):
                f = Future()
                f.set_result(fn(*args, **kw))
                return f

        class Profile:
            turns = []

            def snapshot(self):
                return dict(name='Dessa', game_client_id='x', sheet={'name': 'Dessa'}, introduced=True,
                            speaks_first='sometimes', history=[])

            def record_turn(self, said, line, remembered):
                Profile.turns.append((said, line))

        clock = Clock()
        company = Company(clock=clock)
        company.join('Dessa')
        company.join('Korvan')
        c = Controller.__new__(Controller)
        c.company, c.profile, c.client_factory, c.executor = company, Profile(), lambda key: Client(), Now()
        c.state = dict(mode='player2', context={})
        c.pending, c.unanswered, c.peer_waiting, c.talk = None, [], [], None
        c.ship_boarding = c.ship_mark = None
        c.epoch, c.last_think = 0, 0.0
        record = Record(entries)
        c._memory = lambda: record
        c.chance = lambda: rolls
        c.said = []
        c._set = lambda **kw: c.said.append(kw.get('last_action'))
        context = dict(connected=True, actions_allowed=True, module=module, leader=dict(name='Host'))
        return c, Client, Profile, record, context, company

    def test_after_boarding_with_something_behind_them_one_turns_to_the_other(self):
        entries = [dict(id=1, kind='arrival', text='Arrived at Taris.')]
        c, Client, _, record, context, company = self.make(entries, module='tar_m02aa')
        c._maybe_ship_talk(context, 100.0)                       # their first look, on Taris
        record.entries += [dict(id=2, kind='fight', text='A fight with two droids. Both went down.'),
                           dict(id=3, kind='arrival', text='Arrived at the Ebon Hawk.')]
        context['module'] = 'ebo_m12aa'
        c._maybe_ship_talk(context, 110.0)                       # just aboard: they settle first
        self.assertIsNone(c.pending)
        c._maybe_ship_talk(context, 110.0 + 9)
        self.assertIsNotNone(c.pending)
        self.assertEqual(c.pending[2], ('opening', dict(kind='ship', module='ebo_m12aa', to='Korvan')))
        self.assertEqual(Client.asked[-1]['to'], 'Korvan')
        self.assertEqual(Client.asked[-1]['recent'], ['A fight with two droids. Both went down.'])   # not the boarding
        self.assertTrue(company.ship_talk_lately())

    def test_off_the_ship_or_with_nothing_behind_them_nothing_is_said(self):
        entries = [dict(id=1, kind='arrival', text='Arrived at Taris.')]
        c, _, _, record, context, company = self.make(entries, module='tar_m02aa')
        c._maybe_ship_talk(context, 100.0)
        record.entries += [dict(id=2, kind='fight', text='A fight.')]
        c._maybe_ship_talk(context, 200.0)                       # still on Taris
        self.assertIsNone(c.pending)
        record.entries += [dict(id=3, kind='arrival', text='Arrived at the Ebon Hawk.')]
        context['module'] = 'ebo_m12aa'
        c.ship_mark = 3                                          # as if the fight were already talked over
        c._maybe_ship_talk(context, 300.0)
        c._maybe_ship_talk(context, 320.0)
        self.assertIsNone(c.pending)
        self.assertFalse(company.ship_talk_lately())

    def test_beginning_on_the_ship_is_no_boarding(self):
        entries = [dict(id=1, kind='fight', text='A fight.'), dict(id=2, kind='arrival', text='Arrived at the Ebon Hawk.')]
        c, _, _, _, context, _ = self.make(entries)
        c._maybe_ship_talk(context, 100.0)
        c._maybe_ship_talk(context, 200.0)
        self.assertIsNone(c.pending)

    def test_a_roll_can_let_a_boarding_pass(self):
        entries = [dict(id=1, kind='arrival', text='Arrived at Taris.')]
        c, _, _, record, context, _ = self.make(entries, module='tar_m02aa', rolls=0.95)
        c._maybe_ship_talk(context, 100.0)
        record.entries += [dict(id=2, kind='fight', text='A fight.'), dict(id=3, kind='arrival', text='Aboard.')]
        context['module'] = 'ebo_m12aa'
        c._maybe_ship_talk(context, 110.0)
        c._maybe_ship_talk(context, 130.0)
        self.assertIsNone(c.pending)

    def test_what_they_say_is_said_to_the_other_and_leaves_the_hourly_rule_alone(self):
        from kotor_player2 import controller as controllers
        entries = [dict(id=1, kind='arrival', text='Aboard.')]
        c, _, Profile, record, _, _ = self.make(entries)
        c.last_unprompted = c.last_spoken = -1.0

        class Bridge:
            guest = None
        c.bridge = Bridge()
        c._maybe_told = lambda line: None
        controllers.Controller._take_opening(c, dict(kind='ship', module='ebo_m12aa', to='Korvan'), 'You froze back there.')
        self.assertEqual(c.last_unprompted, -1.0)
        self.assertIn('turned to Korvan', Profile.turns[-1][0])
        self.assertEqual(record.appended[-1][2]['people'], ['Korvan'])

    def test_turned_away_unanswered_the_boarding_is_not_used_up(self):
        # Seen 2026-11-17 on GPT-6 Luna: the opener was refused by the minute's limit as they came aboard, and the
        # boarding was already marked talked over, so no talk came at all.
        import time
        from kotor_player2 import controller as controllers
        from kotor_player2.budget import OverBudget
        entries = [dict(id=1, kind='arrival', text='Arrived at Taris.')]
        c, Client, _, record, context, company = self.make(entries, module='tar_m02aa')
        c._maybe_ship_talk(context, 100.0)
        record.entries += [dict(id=2, kind='fight', text='A fight with two droids.'), dict(id=3, kind='arrival', text='Aboard.')]
        context['module'] = 'ebo_m12aa'
        c._maybe_ship_talk(context, 110.0)
        c._maybe_ship_talk(context, 120.0)
        self.assertIsNotNone(c.pending)

        class Bridge:
            guest = object()
        refused = Future()
        refused.set_exception(OverBudget('Player2 call limit reached', minute=True))
        c.bridge, c.pending = Bridge(), (refused, c.epoch, c.pending[2])
        controllers.Controller._finish(c) if hasattr(controllers.Controller, '_finish') else None
        self.assertFalse(company.ship_talk_lately())
        self.assertEqual(c.ship_mark, 1)                         # the fight is still to be talked over
        later = time.monotonic() + controllers.SHIP_SETTLE + 1
        c.pending = None
        c._maybe_ship_talk(context, later)
        self.assertIsNotNone(c.pending)
        self.assertEqual(Client.asked[-1]['recent'], ['A fight with two droids.'])

    def test_saying_nothing_gives_the_talk_back(self):
        from kotor_player2 import controller as controllers
        c, _, _, _, _, company = self.make([dict(id=1, kind='arrival', text='Aboard.')])
        company.claim_ship_talk('Dessa')
        controllers.Controller._take_opening(c, dict(kind='ship', module='ebo_m12aa', to='Korvan'), '')
        self.assertFalse(company.ship_talk_lately())



class TheWholeLine(unittest.TestCase):
    """A long line goes out as two chat lines; the other companion hears it whole, once (seen 2026-11-17 on GPT-6 Luna:
    "Unless what, Dessa? You can't leave a sentence half-stitched.", an answer to the first half alone)."""

    def test_the_first_part_brings_the_whole_and_the_rest_is_not_heard_again(self):
        c = Company(clock=Clock())
        c.join('Dessa')
        c.join('Korvan')
        c.spoke('Dessa', ['Join if you like. Korvan said it brought the war back I was', 'reminding him to tell me first.'])
        self.assertEqual(c.whole('Dessa', 'Join if you like. Korvan said it brought the war back I was'),
                         'Join if you like. Korvan said it brought the war back I was reminding him to tell me first.')
        self.assertIsNone(c.whole('Dessa', 'reminding him to tell me first.'))
        self.assertEqual(c.whole('Dessa', 'Something else entirely.'), 'Something else entirely.')
        self.assertEqual(c.whole('Korvan', 'reminding him to tell me first.'), 'reminding him to tell me first.')

    def test_say_tells_the_lines_before_the_first_goes_out(self):
        from kotor_player2.engine import say
        order = []

        class Channel:
            chat_fit = (40, 5)

            def cmd(self, line):
                order.append(('sent', line))
        lines = say(Channel(), 'This is a line long enough to go out as two. And here is the rest of it.',
                    heard=lambda parts: order.append(('heard', list(parts))))
        self.assertEqual(order[0], ('heard', lines))
        self.assertGreater(len(lines), 1)
        self.assertEqual([o[1] for o in order[1:]], ['coopsay ' + line for line in lines])

    def test_the_listener_keeps_and_answers_the_whole_line(self):
        from kotor_player2.controller import Controller
        company = Company(clock=Clock())
        company.join('Dessa')
        company.join('Korvan')

        class Profile:
            def snapshot(self):
                return dict(name='Korvan')
        c = Controller.__new__(Controller)
        c.company, c.profile, c.peer_waiting, kept = company, Profile(), [], []
        c._overheard = lambda speaker, words: kept.append((speaker, words))
        company.answers_peer = lambda own, speaker, words: True
        company.spoke('Dessa', ['Korvan, you went quiet back there and I', 'want to know why.'])
        c._hear_companions(['Dessa: Korvan, you went quiet back there and I', 'Dessa: want to know why.'])
        self.assertEqual(kept, [('Dessa', 'Korvan, you went quiet back there and I want to know why.')])
        self.assertEqual(len(c.peer_waiting), 1)
        self.assertIn('I want to know why.', c.peer_waiting[0])


if __name__ == '__main__':
    unittest.main()
