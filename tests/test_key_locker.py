"""The key locker (locker.py): keys kept encrypted on this PC and used for a call without being handed to the program
making it, as a card terminal adds the card's secret to a payment the shop never sees. Pinned here: the file holds
no key; a passphrase is needed when set; keys come only from a keyboard; the locker sends a key only to the service
it was stored for, never follows a redirect, blanks an echoed key and serves only this run's caller; the companion's
own requests carry no key; and Player2 and the plain-file key keep working."""
import io
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest import mock
from urllib.error import HTTPError
from urllib.request import ProxyHandler, Request, build_opener

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_any_model import GOOD, reply  # noqa: E402
from test_character_sheet import GAME_ID  # noqa: E402

from kotor_player2 import backend, locker  # noqa: E402
from kotor_player2.player2 import Player2Client, Player2Error  # noqa: E402
from kotor_player2.settings_page import page  # noqa: E402
from kotor_player2 import settings as mod  # noqa: E402

KEY = 'sk-or-v1-feedfacecafe0123456789'
CLEAN = {k: '' for k in ('KOTOR_PLAYER2_BACKEND', 'OPENROUTER_API_KEY', 'KOTOR_OPENROUTER_MODEL')}
WINDOWS = sys.platform == 'win32'


class Upstream:
    """Stands in for OpenRouter behind the locker: records what reached it and answers in turn."""

    def __init__(self, *answers):
        self.answers, self.sent = list(answers), []

    def open(self, request, timeout):
        self.sent.append(dict(url=request.full_url, method=request.get_method(),
                              headers={k.lower(): v for k, v in request.header_items()},
                              payload=json.loads(request.data) if request.data else None))
        answer = self.answers.pop(0)
        if isinstance(answer, BaseException):
            raise answer
        return _Response(json.dumps(answer).encode())


class _Response(io.BytesIO):
    status = 200
    headers = {'Content-Type': 'application/json'}

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def http(code, body):
    return HTTPError('https://openrouter.ai', code, 'error', {}, io.BytesIO(body.encode()))


def call(port, path, *, token, method='POST', body=b'{}', extra=None):
    """A request to the locker as a program on this PC makes it; (status, parsed body)."""
    headers = {'Content-Type': 'application/json', **({locker.TOKEN_HEADER: token} if token else {}), **(extra or {})}
    request = Request(f'http://127.0.0.1:{port}/{path}', body if method == 'POST' else None, headers, method=method)
    try:
        with build_opener(ProxyHandler({})).open(request, timeout=10) as response:
            return response.status, json.loads(response.read())
    except HTTPError as error:
        return error.code, json.loads(error.read() or b'null')


@unittest.skipUnless(WINDOWS, 'the locker uses Windows Data Protection')
class TheLockerFile(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp()
        self.box = locker.Locker(self.root)

    def test_the_file_holds_no_key_and_says_what_it_holds(self):
        self.box.put('openrouter', KEY)
        text = self.box.path.read_text(encoding='utf-8')
        self.assertNotIn(KEY, text)
        self.assertNotIn(KEY[8:20], text)
        self.assertEqual(self.box.held()['openrouter']['ends'], KEY[-4:])
        self.assertFalse(self.box.locked())
        keys = self.box.open()
        self.assertEqual(keys.get('openrouter'), KEY)
        self.assertNotIn(KEY, repr(keys))

    def test_a_passphrase_is_needed_when_set(self):
        self.box.put('openrouter', KEY, new_passphrase='blue harvest')
        self.assertTrue(self.box.locked())
        self.assertTrue(self.box.has('openrouter'))                 # what it holds is known without opening it
        with self.assertRaises(locker.LockerError):
            self.box.open()
        with self.assertRaises(locker.LockerError):
            self.box.open('red harvest')
        self.assertEqual(self.box.open('blue harvest').get('openrouter'), KEY)
        with self.assertRaises(locker.LockerError):
            self.box.put('openrouter', KEY[:-1] + 'X', 'wrong')         # changing it needs the passphrase too
        self.box.put('openrouter', KEY[:-1] + 'X', 'blue harvest')
        self.assertEqual(self.box.held()['openrouter']['ends'], KEY[-4:-1] + 'X')

    def test_another_account_or_pc_cannot_open_it(self):
        self.box.put('openrouter', KEY)
        kept = json.loads(self.box.path.read_text(encoding='utf-8'))
        kept['data'] = kept['data'][:-8] + 'AAAAAAA='                   # damaged, as a copy made elsewhere reads here
        self.box.path.write_text(json.dumps(kept), encoding='utf-8')
        with self.assertRaises(locker.LockerError):
            self.box.open()

    def test_what_is_not_a_key_is_refused(self):
        for bad in ('short', 'sk-or with space', 'sk-or\r\nX-Evil: 1'):
            with self.assertRaises(locker.LockerError):
                self.box.put('openrouter', bad)
        self.assertFalse(self.box.exists())

    def test_remove(self):
        self.box.put('openrouter', KEY)
        self.box.remove('openrouter')
        self.assertFalse(self.box.has('openrouter'))
        self.assertEqual(self.box.open().names(), [])


@unittest.skipUnless(WINDOWS, 'the locker uses Windows Data Protection')
class AtTheKeyboard(unittest.TestCase):
    def test_keys_come_only_from_a_keyboard(self):
        root, out = tempfile.mkdtemp(), io.StringIO()
        piped = io.StringIO(KEY + '\n')                                  # a program or a pipe typing for the player
        self.assertEqual(locker.main(['--root', root, 'add', 'openrouter'], stdin=piped, out=out), 1)
        self.assertIn('from a keyboard', out.getvalue())
        self.assertFalse(locker.Locker(root).exists())

    def test_typed_at_a_keyboard_it_is_stored_and_never_printed(self):
        root, out = tempfile.mkdtemp(), io.StringIO()
        keyboard = mock.Mock(isatty=lambda: True)
        with mock.patch('getpass.getpass', side_effect=[KEY, '']):
            self.assertEqual(locker.main(['--root', root, 'add', 'openrouter'], stdin=keyboard, out=out), 0)
        self.assertEqual(locker.main(['--root', root, 'list'], out=out), 0)
        self.assertNotIn(KEY, out.getvalue())
        self.assertIn('openrouter: ending ' + KEY[-4:], out.getvalue())


@unittest.skipUnless(WINDOWS, 'the locker uses Windows Data Protection')
class TheCardTerminal(unittest.TestCase):
    def start(self, *answers):
        self.upstream = Upstream(*answers)
        broker = locker.Broker(locker.Keys(dict(openrouter=KEY)), opener=self.upstream).start()
        self.addCleanup(broker.stop)
        return broker

    def test_the_locker_adds_the_key_and_sends_it_only_to_the_service(self):
        broker = self.start(dict(ok=True))
        status, _ = call(broker.port, 'openrouter/chat/completions', token=broker.token, body=b'{"messages": []}')
        self.assertEqual(status, 200)
        sent = self.upstream.sent[0]
        self.assertEqual(sent['url'], 'https://openrouter.ai/api/v1/chat/completions')
        self.assertEqual(sent['headers']['authorization'], 'Bearer ' + KEY)
        self.assertEqual(sent['payload'], dict(messages=[]))

    def test_a_caller_cannot_choose_where_the_key_goes(self):
        broker = self.start()
        for path in ('openrouter/../evil', 'openrouter/https://evil.example/x', 'openrouter/auth/keys',
                     'evil/chat/completions', 'openrouter//chat/completions'):
            self.assertEqual(call(broker.port, path, token=broker.token)[0], 404, path)
        self.assertEqual(call(broker.port, 'openrouter/chat/completions', token=broker.token, method='GET')[0], 404)
        self.assertEqual(self.upstream.sent, [])

    def test_only_this_runs_caller_and_no_web_page(self):
        broker = self.start()
        self.assertEqual(call(broker.port, 'openrouter/chat/completions', token=None)[0], 403)
        self.assertEqual(call(broker.port, 'openrouter/chat/completions', token='guess')[0], 403)
        self.assertEqual(call(broker.port, 'openrouter/chat/completions', token=broker.token,
                              extra={'Origin': 'https://evil.example'})[0], 403)
        self.assertEqual(self.upstream.sent, [])

    def test_an_echoed_key_is_blanked_and_errors_pass_through(self):
        broker = self.start(dict(said='your key is ' + KEY), http(401, '{"error":{"message":"bad ' + KEY + '"}}'))
        status, body = call(broker.port, 'openrouter/chat/completions', token=broker.token)
        self.assertEqual((status, body['said']), (200, 'your key is [key]'))
        status, body = call(broker.port, 'openrouter/chat/completions', token=broker.token)
        self.assertEqual((status, body['error']['message']), (401, 'bad [key]'))

    def test_a_redirect_is_never_followed(self):
        opener = locker.Broker(locker.Keys({})).opener
        self.assertTrue(any(isinstance(h, locker._NoRedirect) for h in opener.handlers))
        self.assertIsNone(locker._NoRedirect().redirect_request(None, None, 302, 'Found', {}, 'https://evil.example'))

    def test_nothing_shows_the_key(self):
        broker = self.start()
        self.assertNotIn(KEY, repr(broker))


@unittest.skipUnless(WINDOWS, 'the locker uses Windows Data Protection')
class TheCompanionThroughTheLocker(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp()
        path = Path(self.root) / backend.OPENROUTER_FILE
        path.parent.mkdir(parents=True)
        path.write_text(json.dumps(dict(use=True, model='openai/gpt-oss-120b')), encoding='utf-8')
        self.addCleanup(locker.stop_inside)
        env = mock.patch.dict(os.environ, CLEAN)
        env.start()
        self.addCleanup(env.stop)

    def test_a_call_goes_through_the_locker_and_the_companion_never_holds_the_key(self):
        locker.Locker(self.root).put('openrouter', KEY)
        route = backend.active(self.root)
        self.assertEqual((route.provider, route.auth, route.has_key), ('openrouter', 'locker', True))
        self.assertTrue(route.chat_url.startswith('http://127.0.0.1:'))
        self.assertNotIn(KEY, json.dumps(route.headers(GAME_ID)) + repr(route) + json.dumps(vars(route)))
        upstream = Upstream(reply(GOOD, model='openai/gpt-oss-120b'))
        broker = locker._inside[str(locker.Locker(self.root).path)][0]
        broker.opener = upstream
        got = Player2Client(GAME_ID, route=route).read_line('Dessa', 'What did we do on Tatooine?', places=['Tatooine'])
        self.assertEqual(got['places'], ['Tatooine'])
        self.assertEqual(upstream.sent[0]['headers']['authorization'], 'Bearer ' + KEY)
        self.assertEqual(upstream.sent[0]['payload']['model'], 'openai/gpt-oss-120b')
        self.assertNotIn('player2-game-key', upstream.sent[0]['headers'])

    def test_a_refused_key_reads_the_same_through_the_locker(self):
        locker.Locker(self.root).put('openrouter', KEY)
        route = backend.active(self.root)
        locker._inside[str(locker.Locker(self.root).path)][0].opener = Upstream(http(401, '{"error":{}}'))
        with self.assertRaisesRegex(Player2Error, 'OpenRouter refused the key'):
            Player2Client(GAME_ID, route=route).read_line('Dessa', 'Hello.')

    def test_with_a_passphrase_and_no_window_open_it_says_how_to_open_it(self):
        locker.Locker(self.root).put('openrouter', KEY, new_passphrase='blue harvest')
        route = backend.active(self.root)
        self.assertFalse(route.has_key)
        with self.assertRaisesRegex(Player2Error, 'key_locker.py serve'):
            Player2Client(GAME_ID, route=route).read_line('Dessa', 'Hello.')
        self.assertTrue(backend.openrouter_key_set(self.root))
        self.assertIn('Your key is set.', page(mod.DEFAULTS, service='openrouter',
                                               has_key=backend.openrouter_key_set(self.root))['text'])

    def test_an_open_window_is_used_and_a_stale_one_is_not(self):
        locker.Locker(self.root).put('openrouter', KEY, new_passphrase='blue harvest')
        session = Path(self.root) / locker.SESSION_FILE
        session.write_text(json.dumps(dict(port=1, token='t' * 20, pid=os.getpid())), encoding='utf-8')
        route = backend.active(self.root)
        self.assertEqual((route.chat_url, route.has_key), ('http://127.0.0.1:1/openrouter/chat/completions', True))
        session.write_text(json.dumps(dict(port=1, token='t' * 20, pid=2 ** 31 - 2)), encoding='utf-8')
        self.assertFalse(backend.active(self.root).has_key)          # its window was closed without tidying up

    def test_a_key_changed_in_the_locker_is_used_from_the_next_call(self):
        box = locker.Locker(self.root)
        box.put('openrouter', KEY)
        backend.active(self.root)
        box.put('openrouter', KEY[:-1] + 'Z')
        backend.active(self.root)
        self.assertEqual(locker._inside[str(box.path)][0]._keys.get('openrouter'), KEY[:-1] + 'Z')

    def test_without_a_locker_key_nothing_changes(self):
        self.assertEqual(backend.active(self.root).auth, 'bearer')         # the file's key, as before (none here)
        with mock.patch.dict(os.environ, dict(KOTOR_PLAYER2_BACKEND='player2')):
            self.assertEqual(backend.active(self.root).provider, 'player2')
        locker.Locker(self.root).put('openrouter', KEY)
        with mock.patch.dict(os.environ, dict(OPENROUTER_API_KEY='sk-or-v1-from-the-test-tools')):
            self.assertEqual(backend.active(self.root).auth, 'bearer')     # the test tools' key comes first


if __name__ == '__main__':
    unittest.main()
