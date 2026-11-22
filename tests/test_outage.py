"""When the model service stops answering, the player is told in the game and what to do (shipping checklist item 8,
2026-11-22: Player2's Default model answered HTTP 500 to every call for a day)."""
import io
from pathlib import Path
import sys
import tempfile
import unittest
from urllib.error import HTTPError, URLError

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from kotor_player2 import outage  # noqa: E402
from kotor_player2.backend import openrouter_route  # noqa: E402
from kotor_player2.budget import OverBudget  # noqa: E402
from kotor_player2.player2 import Player2Client, Player2Error, _with_answered  # noqa: E402

GAME = '01234567-89ab-cdef-0123-456789abcdef'


def failure(service, status, answered=False):
    return _with_answered(Player2Error('x'), answered, service, status)


class Failing:
    """An opener that fails every request the same way."""

    def __init__(self, error):
        self.error, self.calls = error, 0

    def open(self, request, timeout=None):
        self.calls += 1
        raise self.error() if callable(self.error) else self.error


def http(code):
    return lambda: HTTPError('https://openrouter.ai/api/v1/chat/completions', code, 'no', {}, io.BytesIO(b''))


class EachFailureIsMarked(unittest.TestCase):
    def ask(self, opener):
        client = Player2Client(GAME, opener=opener, route=openrouter_route('sk-or-test-key-0000'))
        with self.assertRaises(Player2Error) as caught:
            client._structured([dict(role='user', content='hi')], 'x', dict(type='object'), 'r', lambda v: v,
                               temperature=0, max_tokens=10, failed='Nothing.')
        return caught.exception

    def test_a_server_fault_after_every_retry_carries_its_status(self):
        opener = Failing(http(500))
        error = self.ask(opener)
        self.assertGreater(opener.calls, 1)                  # tried again before giving up
        self.assertEqual((error.service, error.status, error.answered), ('OpenRouter', 500, False))
        self.assertEqual(outage.kind_of(error), ('OpenRouter', 'down'))

    def test_a_refused_key_and_no_credit(self):
        self.assertEqual(outage.kind_of(self.ask(Failing(http(401)))), ('OpenRouter', 'bad_key'))
        self.assertEqual(outage.kind_of(self.ask(Failing(http(402)))), ('OpenRouter', 'no_credit'))

    def test_nothing_answering_and_waiting_too_long_are_told_apart(self):
        self.assertEqual(self.ask(Failing(URLError(ConnectionRefusedError()))).status, 'unreachable')
        self.assertEqual(self.ask(Failing(TimeoutError())).status, 'timeout')
        self.assertEqual(self.ask(Failing(URLError(TimeoutError()))).status, 'timeout')

    def test_no_key(self):
        client = Player2Client(GAME, opener=Failing(http(500)), route=openrouter_route(''))
        with self.assertRaises(Player2Error) as caught:
            client._structured([], 'x', dict(type='object'), 'r', lambda v: v, temperature=0, max_tokens=10, failed='N.')
        self.assertEqual(outage.kind_of(caught.exception), ('OpenRouter', 'no_key'))


class WhatTheyAreCalled(unittest.TestCase):
    def test_each_kind(self):
        cases = {('Player2', 'unreachable'): 'no_app', ('Player2', 401): 'signed_out', ('Player2', 402): 'no_credit',
                 ('Player2', 429): 'busy', ('Player2', 500): 'down', ('Player2', 'timeout'): 'down',
                 ('Player2', 'provider'): 'down', ('Player2', 400): 'down', ('OpenRouter', 'unreachable'): 'unreachable',
                 ('OpenRouter', 403): 'bad_key', ('OpenRouter', 'no_key'): 'no_key'}
        for (service, status), kind in cases.items():
            self.assertEqual(outage.kind_of(failure(service, status)), (service, kind), (service, status))
            self.assertIn((service, kind), outage.LINES)

    def test_not_trouble_with_the_service(self):
        self.assertIsNone(outage.kind_of(failure('Player2', 500, answered=True)))   # a model answered
        self.assertIsNone(outage.kind_of(OverBudget('the day is spent')))          # the mod's own limit
        self.assertIsNone(outage.kind_of(Player2Error('unmarked')))

    def test_every_line_fits_the_notice_bar(self):
        for line in list(outage.LINES.values()) + [outage.BACK]:
            self.assertLessEqual(len(line), 100, line)


class Telling(unittest.TestCase):
    def test_told_at_once_then_not_again_for_ten_minutes(self):
        o = outage.Outage()
        self.assertIsNone(o.line(0))
        o.failed(failure('Player2', 500))
        line = o.line(0)
        self.assertIn('Pick another model in the Player2 app', line)
        o.shown(line, 0)
        o.failed(failure('Player2', 500))
        self.assertIsNone(o.line(300))
        self.assertEqual(o.line(outage.AGAIN_SECONDS + 1), line)

    def test_back_again_only_after_being_told(self):
        o = outage.Outage()
        o.failed(failure('Player2', 500))
        o.answered()
        self.assertIsNone(o.line(0))                         # never told, so nothing to take back
        o.failed(failure('Player2', 500))
        o.shown(o.line(0), 0)
        o.answered()
        self.assertEqual(o.line(1), outage.BACK)
        o.shown(outage.BACK, 1)
        self.assertIsNone(o.line(2))

    def test_a_different_trouble_is_told_at_once(self):
        o = outage.Outage()
        o.failed(failure('Player2', 500))
        o.shown(o.line(0), 0)
        o.failed(failure('Player2', 402))
        self.assertIn('out of joules', o.line(5))

    def test_busy_waits_for_two_in_a_row(self):
        o = outage.Outage()
        o.failed(failure('OpenRouter', 429))
        self.assertIsNone(o.line(0))
        o.failed(failure('OpenRouter', 429))
        self.assertIn('busy', o.line(0))

    def test_the_app_answering_its_ping_clears_only_the_app_s_own_trouble(self):
        o = outage.Outage()
        o.failed(failure('Player2', 'unreachable'))
        o.shown(o.line(0), 0)
        o.reachable()
        self.assertEqual(o.line(1), outage.BACK)
        o.shown(outage.BACK, 1)
        o.failed(failure('Player2', 500))
        o.reachable()                                        # the app is up; its model still is not
        self.assertIn("model isn't answering", o.line(2))


class Watching(unittest.TestCase):
    def test_calls_are_reported_and_answers_pass_through(self):
        class Client:
            def __init__(self):
                self.fail = True

            def _structured(self, *args, **named):
                if self.fail:
                    raise failure('Player2', 500)
                return 'answer'
        o = outage.Outage()
        client = o.watch(Client())
        self.assertIs(o.watch(client), client)
        with self.assertRaises(Player2Error):
            client._structured('m', 'n')
        self.assertIsNotNone(o.line(0))
        o.shown(o.line(0), 0)
        client.fail = False
        self.assertEqual(client._structured('m', 'n'), 'answer')
        self.assertEqual(o.line(1), outage.BACK)

    def test_a_stand_in_without_calls_is_left_alone(self):
        stand_in = object()
        self.assertIs(outage.Outage().watch(stand_in), stand_in)


class InTheGame(unittest.TestCase):
    def test_shown_as_the_game_s_notice_once_and_shared_by_two_companions(self):
        from kotor_player2.company import Company
        from kotor_player2.controller import Controller
        from kotor_player2.profile import ProfileStore
        shown = []
        screen = dict(screen='in_game')

        class Host:
            def state(self, command):
                return dict(screen)

        class Bridge:
            guest = None
            host = Host()

            def hint(self, text, seconds=14):
                shown.append(text)
                return True
        with tempfile.TemporaryDirectory() as folder:
            company = Company()
            made = [Controller(folder, ProfileStore(Path(folder) / f'{n}.json'), bridge=Bridge(), company=company,
                               client_factory=lambda key: object()) for n in ('a', 'b')]
            try:
                self.assertIs(made[0].outage, made[1].outage)
                for c in made:
                    c.state['mode'] = 'player2'
                made[0].outage.failed(failure('Player2', 500))
                screen['conversation'] = True            # a conversation covers the notice bar: it waits
                made[0]._maybe_outage(99.0)
                self.assertEqual(shown, [])
                del screen['conversation']
                for c in made:
                    c._maybe_outage(100.0)
                self.assertEqual(len(shown), 1)
                self.assertIn("Player2's model", shown[0])
                made[1].state['mode'] = 'off'
                made[0].outage.answered()
                made[1]._maybe_outage(101.0)                 # off: says nothing
                made[0]._maybe_outage(101.0)
                self.assertEqual(shown[-1], outage.BACK)
            finally:
                for c in made:
                    for pool in (c.executor, c.health_executor, c.memory_executor):
                        pool.shutdown(wait=True, cancel_futures=True)
                    c.close_memory()


if __name__ == '__main__':
    unittest.main()
