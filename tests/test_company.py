"""Two companions in one game (company.py, and the bridge and seats they need)."""
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from kotor_player2.company import PEER_GAP, PEER_STREAK, Company, names_in  # noqa: E402
from kotor_player2.engine import GameBridge, with_seats  # noqa: E402


class Clock:
    def __init__(self):
        self.now = 0.0

    def __call__(self):
        return self.now


def two():
    clock = Clock()
    company = Company(clock=clock)
    company.join('Veya')
    company.join('Dessa')
    return company, clock


class WhoAnswersThePlayer(unittest.TestCase):
    def test_exactly_one_answers_each_line(self):
        company, _ = two()
        for line in ('Veya, open that door.', 'Dessa, what do you think?', 'Keep moving.', 'Veya and Dessa, both of you.'):
            self.assertEqual(sum(company.answers_player(n, line) for n in ('Veya', 'Dessa')), 1, line)

    def test_the_one_named_answers_and_an_unnamed_line_goes_to_the_one_last_spoken_to(self):
        company, _ = two()
        self.assertTrue(company.answers_player('Veya', 'Keep moving.'))         # the first to join, to begin with
        self.assertTrue(company.answers_player('Dessa', 'Dessa, cover me.'))
        self.assertFalse(company.answers_player('Veya', 'Dessa, cover me.'))
        self.assertTrue(company.answers_player('Dessa', 'And watch the left.'))
        self.assertFalse(company.answers_player('Veya', 'And watch the left.'))

    def test_with_both_named_the_one_spoken_to_first_answers(self):
        company, _ = two()
        line = 'Dessa, what do you make of Veya, honestly?'
        self.assertTrue(company.answers_player('Dessa', line))
        self.assertFalse(company.answers_player('Veya', line))

    def test_a_name_is_a_whole_word_in_any_case(self):
        self.assertEqual(names_in('veya? VEYA!', ['Veya']), ['Veya'])
        self.assertEqual(names_in('Veyana is not her.', ['Veya']), [])


class EachOther(unittest.TestCase):
    def test_answered_only_when_named_by_the_other(self):
        company, clock = two()
        self.assertFalse(company.answers_peer('Dessa', 'Veya', 'That door will not open.'))
        self.assertTrue(company.answers_peer('Dessa', 'Veya', 'Dessa, can you open it?'))
        self.assertFalse(company.answers_peer('Dessa', 'Dessa', 'Dessa, talking to myself.'))
        self.assertFalse(company.answers_peer('Dessa', 'HostPlayer', 'Dessa, from the player.'))

    def test_they_cannot_talk_on_and_on_between_themselves(self):
        company, clock = two()
        answered = 0
        for _ in range(6):
            clock.now += PEER_GAP + 1
            answered += company.answers_peer('Dessa', 'Veya', 'Dessa, again.')
        self.assertEqual(answered, PEER_STREAK)
        company.answers_player('Dessa', 'Right, both of you, listen.')             # the player speaks: a new run may start
        clock.now += PEER_GAP + 1
        self.assertTrue(company.answers_peer('Dessa', 'Veya', 'Dessa, as I said.'))

    def test_asked_to_speak_to_the_other_their_reply_counts_as_said_to_them_once(self):
        company, clock = two()
        self.assertTrue(company.answers_player('Veya', 'Veya, ask Dessa whether she trusts me.'))
        self.assertTrue(company.answers_peer('Dessa', 'Veya', 'Do you trust them?'))       # no name, still for her
        clock.now += PEER_GAP + 1
        self.assertFalse(company.answers_peer('Dessa', 'Veya', 'And another thing.'))       # once

    def test_not_twice_inside_the_gap(self):
        company, clock = two()
        self.assertTrue(company.answers_peer('Dessa', 'Veya', 'Dessa?'))
        clock.now += PEER_GAP - 1
        self.assertFalse(company.answers_peer('Dessa', 'Veya', 'Dessa!'))


class TheSaveMark(unittest.TestCase):
    """Seen in a hidden game, 2026-11-16: with one mark between them, each took the other's for another journey."""
    def test_each_reads_and_writes_only_its_own_part(self):
        company, _ = two()
        raw = company.compose_mark('Veya', 'store1.0', '')
        raw = company.compose_mark('Dessa', 'store2.3', raw)
        self.assertEqual(company.own_mark('Veya', raw), 'store1.0')
        self.assertEqual(company.own_mark('Dessa', raw), 'store2.3')
        raw = company.compose_mark('Veya', 'store1.1', raw)
        self.assertEqual((company.own_mark('Veya', raw), company.own_mark('Dessa', raw)), ('store1.1', 'store2.3'))

    def test_a_mark_from_before_there_were_two_is_the_first_ones(self):
        company, _ = two()
        self.assertEqual(company.own_mark('Veya', 'store1.0'), 'store1.0')
        self.assertIsNone(company.own_mark('Dessa', 'store1.0'))
        raw = company.compose_mark('Dessa', 'store2.0', 'store1.0')
        self.assertEqual((company.own_mark('Veya', raw), company.own_mark('Dessa', raw)), ('store1.0', 'store2.0'))
        self.assertIsNone(company.own_mark('Dessa', None))


class Seats(unittest.TestCase):
    def test_two_seats_asked_for_replace_what_the_engine_set_had(self):
        self.assertEqual(with_seats(['--coop-party-seats', '1', '--coop-guest-brain'], 2), ['--coop-party-seats', '2', '--coop-guest-brain'])
        self.assertEqual(with_seats(['--coop-guest-brain'], 2), ['--coop-party-seats', '2', '--coop-guest-brain'])
        self.assertEqual(with_seats(['--coop-party-seats', '1'], None), ['--coop-party-seats', '1'])
        with self.assertRaises(ValueError):
            with_seats([], 3)


class WhoTravelsWithThem(unittest.TestCase):
    """Seen 2026-11-16: asked to duel the other companion, one said "Renlessa isn't in our party"."""
    def test_the_other_in_a_party_seat_travels_with_them(self):
        class Host:
            def state(self, command):
                return dict(partySeats=dict(present=[11, 12]), clients=[dict(name='Dessa', guest=dict(id=11)),
                            dict(name='Veya', guest=dict(id=12)), dict(name='Lurker', guest=dict(id=0))])

        class Profile:
            def snapshot(self):
                return dict(name='Dessa')
        bridge = GameBridge(Path('.'), Profile(), host_port=40125, visible=False)
        bridge.host = Host()
        self.assertEqual(bridge.seated_others(dict(id=11)), ['Veya'])

    def test_one_seated_a_moment_ago_and_still_connected_is_still_with_them(self):
        """Seen 2026-11-16: the other's body away for a scene, gone from what one could see, and a gift meant for
        them handed to the player instead."""
        seats = dict(present=[11, 12])

        class Host:
            def state(self, command):
                return dict(partySeats=seats, clients=[dict(name='Dessa', guest=dict(id=11)), dict(name='Veya', guest=dict(id=12))])

        class Profile:
            def snapshot(self):
                return dict(name='Dessa')
        bridge = GameBridge(Path('.'), Profile(), host_port=40127, visible=False)
        bridge.host = Host()
        self.assertEqual(bridge.seated_others(dict(id=11)), ['Veya'])
        seats['present'] = [11]                     # Veya's body away for a moment
        bridge.seats_at = float('-inf')
        self.assertEqual(bridge.seated_others(dict(id=11)), ['Veya'])
        self.assertEqual(bridge.seats_ids, {'Veya': 12})

    def test_a_host_that_cannot_say_has_nobody_else_seated(self):
        class Host:
            def state(self, command):
                raise KeyError(command)

        class Profile:
            def snapshot(self):
                return dict(name='Dessa')
        bridge = GameBridge(Path('.'), Profile(), host_port=40126, visible=False)
        bridge.host = Host()
        self.assertEqual(bridge.seated_others(), [])


class Beside(unittest.TestCase):
    def test_the_second_bridge_shares_the_host_and_never_closes_it(self):
        class Host:
            closed = False

            def close(self):
                Host.closed = True

        class Profile:
            def snapshot(self):
                return dict(name='Dessa')
        first = GameBridge(Path('.'), Profile(), host_port=40123, visible=False)
        first.host, first.engine = Host(), dict(name='fork', guest_dir='guest-fork')
        second = GameBridge.beside(first, Profile())
        self.assertIs(second.host, first.host)
        self.assertEqual(second.host_port, 40123)
        second.close()
        self.assertFalse(Host.closed)

    def test_made_before_the_host_it_takes_the_host_when_it_joins_and_never_starts_another(self):
        class Profile:
            def snapshot(self):
                return dict(name='Dessa')
        first = GameBridge(Path('.'), Profile(), host_port=40124, visible=False)
        second = GameBridge.beside(first, Profile())
        self.assertIsNone(second.host)
        with self.assertRaises(RuntimeError):
            second.join()                     # no host yet: refused, not a second host on the same port
        first.host, first.engine = object(), dict(name='fork', guest_dir='guest-fork')
        second._start_guest = lambda runtime: 'joined'
        self.assertEqual(second.join(), 'joined')
        self.assertIs(second.host, first.host)


if __name__ == '__main__':
    unittest.main()
