"""Unit, negative-path, HTTP API, redaction, and live coopserver.py round-trip tests for KJK-T2-6."""
import hashlib
import json
from pathlib import Path
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from urllib.error import HTTPError
from urllib.request import ProxyHandler, Request, build_opener

ROOT = Path(__file__).resolve().parents[1]
_DIRECT_OPENER = build_opener(ProxyHandler({}))


def _urlopen(req_or_url, *, timeout=5):
    return _DIRECT_OPENER.open(req_or_url, timeout=timeout)
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'engine' / 'tools' / 'coopserver'))

import joincode as wire_joincode  # noqa: E402
from kotor_player2 import engine as eng_mod, join_code as jc_mod, launcher_app, preflight  # noqa: E402


def _make_fake_kotor(folder: Path) -> Path:
    folder = Path(folder)
    for name in ('chitin.key', 'dialog.tlk', 'swkotor.exe'):
        (folder / name).parent.mkdir(parents=True, exist_ok=True)
        (folder / name).write_bytes(b'k' * 2048)
    for name in ('data/2da.bif', 'modules/end_m01aa.rim'):
        (folder / name).parent.mkdir(parents=True, exist_ok=True)
        (folder / name).write_bytes(b'd' * 1500)
    return folder


def _make_ready_mod_root(root: Path) -> Path:
    root = Path(root)
    eng = b'engine-binary-kjk-t2-6'
    sha = hashlib.sha256(eng).hexdigest()
    for seat in ('host', 'join'):
        d = root / 'play' / 'fork' / seat
        d.mkdir(parents=True, exist_ok=True)
        (d / eng_mod.engine_binary_name()).write_bytes(eng)
        for dll in preflight.CORE_ENGINE_DLLS + preflight.VC_DLLS:
            (d / dll).write_bytes(b'dll')
    (root / 'play' / 'fork' / 'engine.json').write_text(
        json.dumps(dict(name='test-kjk-t2-6', sha256=sha, source_commit='kjk-t2-6', party_seats=1, guest_brain=True)),
        encoding='utf-8',
    )
    (root / 'player2-game.json').write_text(
        json.dumps(dict(game='KotOR: Unscripted', game_client_id='11111111-2222-3333-4444-555555555555')),
        encoding='utf-8',
    )
    _make_fake_kotor(root / 'test-install')
    return root


class _FakeProc:
    def __init__(self, pid: int):
        self.pid = pid
        self._rc = None

    def poll(self):
        return self._rc

    def terminate(self):
        self._rc = 0

    def kill(self):
        self._rc = -9

    def wait(self, timeout=None):
        _ = timeout
        if self._rc is None:
            self._rc = 0
        return self._rc


class JoinCodeValidationTests(unittest.TestCase):
    def test_alphabet_matches_coopserver_and_valid_codes_normalize(self):
        self.assertEqual(jc_mod.ALPHABET, wire_joincode.ALPHABET)
        self.assertEqual(jc_mod.LENGTH, wire_joincode.LENGTH)

        self.assertEqual(jc_mod.validate_join_code('K7QM-4TXR'), ('K7QM4TXR', 'K7QM-4TXR'))
        self.assertEqual(jc_mod.validate_join_code(' k7qm4txr '), ('K7QM4TXR', 'K7QM-4TXR'))
        self.assertEqual(jc_mod.validate_join_code('2345-6789'), ('23456789', '2345-6789'))

    def test_negative_invalid_and_lookalike_codes_rejected(self):
        bad_cases = (
            '',
            '   ',
            'K7QM-4TX',      # too short
            'K7QM-4TXRA',    # too long
            'K7-QM-4TXR',    # multiple dashes
            '0O1I-L234',     # look-alike chars 0/O/1/I/L
            'K7QM-4TX0',     # zero look-alike
            'K7QM-4TXO',     # letter O look-alike
            'K7QM-4TX1',     # digit 1 look-alike
            'K7QM-4TXI',     # letter I look-alike
            'K7QM-4TXL',     # letter L look-alike
            'K7QM$4TX',      # punctuation
            '--headless',    # flag injection attempt
            'K7QM4TXR' + ' ' * 10,  # > 16 chars
        )
        for bad in bad_cases:
            with self.subTest(bad=bad):
                self.assertIsNone(jc_mod.normalize_join_code(bad))
                with self.assertRaises(jc_mod.JoinCodeValidationError) as ctx:
                    jc_mod.validate_join_code(bad)
                self.assertEqual(ctx.exception.field, 'join_code')

    def test_coop_server_address_validation_positive_and_negative(self):
        self.assertEqual(
            jc_mod.validate_coop_server('coop.kotor-unscripted.net'),
            ('coop.kotor-unscripted.net:27200', 'coop.kotor-unscripted.net', 27200),
        )
        self.assertEqual(
            jc_mod.validate_coop_server('kc://127.0.0.1:27215/'),
            ('127.0.0.1:27215', '127.0.0.1', 27215),
        )
        self.assertEqual(
            jc_mod.validate_coop_server('tcp://[::1]:28000'),
            ('[::1]:28000', '::1', 28000),
        )
        for bad in ('', '   ', '--headless', 'evil host.com', 'host:0', 'host:70000', 'host:abc', '[]', 'host\n--flag'):
            with self.subTest(bad=bad):
                with self.assertRaises(jc_mod.JoinCodeValidationError) as ctx:
                    jc_mod.validate_coop_server(bad)
                self.assertEqual(ctx.exception.field, 'coop_server')

    def test_rejoin_store_inspection_redacts_tokens_and_full_codes(self):
        secret_tok_a = '18446744073709551234'
        secret_tok_b = '99887766554433221100'
        secret_tok_exp = '5555555555555555'
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            now = 1_800_000_000
            store = root / 'local' / 'coop-join' / 'Alice' / 'coop_rejoin.json'
            store.parent.mkdir(parents=True, exist_ok=True)
            store.write_text(json.dumps({
                'code:K7QM4TXR|Alice': {'token': secret_tok_a, 'expires': now + 3600},
                'addr:203.0.113.5:27015|Bob': {'token': secret_tok_b, 'expires': now + 1800},
                'code:ZZ99YY88|Expired': {'token': secret_tok_exp, 'expires': now - 30},
            }), encoding='utf-8')
            report = jc_mod.inspect_rejoin_stores(root, now=now)
            dumped = json.dumps(report)
            self.assertTrue(report['available'])
            self.assertEqual(report['active_count'], 2)
            self.assertEqual(report['expired_count'], 1)
            for secret in (secret_tok_a, secret_tok_b, secret_tok_exp, 'K7QM4TXR', '203.0.113.5', 'ZZ99YY88'):
                self.assertNotIn(secret, dumped)
            hints = {e['session_hint'] for e in report['entries']}
            self.assertIn('code:K7******', hints)
            self.assertIn('addr:***:27015', hints)


class LauncherJoinCodeHttpTests(unittest.TestCase):
    def _post(self, base: str, path: str, body: dict, headers: dict):
        req = Request(
            base + path,
            data=json.dumps(body).encode('utf-8'),
            headers=headers,
            method='POST',
        )
        return _urlopen(req, timeout=5)

    def test_http_api_host_reissue_join_stop_security_and_redaction(self):
        host_spawns = []
        join_spawns = []
        code_seq = ['K7QM-4TXR']

        def _fake_control(port, cmd):
            _ = port
            if cmd == 'coopcode':
                return {'online': True, 'state': 'hosted', 'code': code_seq[-1], 'error': ''}
            if cmd == 'coopreissue':
                code_seq.append('M9NP-3VXZ')
                return {'text': 'coop reissue requested'}
            return {}

        with tempfile.TemporaryDirectory() as tmp:
            root = _make_ready_mod_root(Path(tmp) / 'mod')
            # Write a live coop_rejoin.json with a sentinel secret token to assert zero leakage across HTTP responses
            sentinel_secret = '18446744073709551987'
            rj = root / 'local' / 'coop-join' / 'Bastila' / 'coop_rejoin.json'
            rj.parent.mkdir(parents=True, exist_ok=True)
            rj.write_text(json.dumps({
                'code:K7QM4TXR|Bastila': {'token': sentinel_secret, 'expires': int(time.time()) + 3600},
            }), encoding='utf-8')

            state = launcher_app.LauncherState(
                root,
                sandbox_server_dir=root / 'sbx',
                coop_host_spawner=lambda cmd, meta: host_spawns.append((cmd, meta)) or _FakeProc(61001),
                coop_join_spawner=lambda cmd, meta: join_spawns.append((cmd, meta)) or _FakeProc(61002),
                coop_control_fn=_fake_control,
            )
            server = launcher_app.make_launcher_server(state, port=0)
            threading.Thread(target=server.serve_forever, kwargs=dict(poll_interval=0.05), daemon=True).start()
            base = f'http://127.0.0.1:{server.server_port}'
            good_headers = {'Content-Type': 'application/json', 'X-Launcher-Token': state.csrf_token}
            try:
                # 1. HTML serves new Friends Co-Op UI controls
                html = _urlopen(base + '/', timeout=5).read().decode('utf-8')
                for marker in (
                    'id="coopJoinModal"',
                    'id="openCoopJoinSideBtn"',
                    'id="coopUseLocalRelayChk"',
                    'id="coopHostRelayOnlyChk"',
                    'id="coopJoinCodeInput"',
                    'id="coopJoinCodeError"',
                    'id="coopRejoinCard"',
                    'id="coopStartJoinBtn"',
                ):
                    self.assertIn(marker, html)

                # 2. Security negative checks: missing CSRF token & cross-origin blocked with 403
                with self.assertRaises(HTTPError) as unauth_get:
                    _urlopen(base + '/api/coop/status', timeout=5)
                self.assertEqual(unauth_get.exception.code, 403)

                with self.assertRaises(HTTPError) as unauth_post:
                    self._post(base, '/api/coop/host', {'coop_server': '127.0.0.1:27200'}, {'Content-Type': 'application/json'})
                self.assertEqual(unauth_post.exception.code, 403)

                with self.assertRaises(HTTPError) as cross_origin:
                    self._post(
                        base, '/api/coop/join',
                        {'join_code': 'K7QM-4TXR', 'coop_server': '127.0.0.1:27200'},
                        {**good_headers, 'Origin': 'https://evil.example'},
                    )
                self.assertEqual(cross_origin.exception.code, 403)

                # 3. Pre-spawn validation errors (empty, look-alike, short, missing --coop-server, bad host)
                invalid_joins = (
                    ({'join_code': '', 'coop_server': '127.0.0.1:27200'}, 'join_code'),
                    ({'join_code': '0O1I-L234', 'coop_server': '127.0.0.1:27200'}, 'join_code'),
                    ({'join_code': 'K7QM', 'coop_server': '127.0.0.1:27200'}, 'join_code'),
                    ({'join_code': 'K7QM-4TXR', 'coop_server': ''}, 'coop_server'),
                    ({'join_code': 'K7QM-4TXR', 'coop_server': '--headless'}, 'coop_server'),
                )
                for body, expected_field in invalid_joins:
                    with self.assertRaises(HTTPError) as err:
                        self._post(base, '/api/coop/join', body, good_headers)
                    self.assertEqual(err.exception.code, 400)
                    parsed = json.loads(err.exception.read().decode('utf-8'))
                    self.assertEqual(parsed.get('field'), expected_field)
                self.assertEqual(len(join_spawns), 0)

                # 4. Positive Host launch + `--coop-server` + `--coop-relay-only` + live `coopcode`
                hosted = json.loads(self._post(base, '/api/coop/host', {
                    'coop_server': '127.0.0.1:27200',
                    'coop_mode': 'free',
                    'player_name': 'RevanHost',
                    'relay_only': True,
                }, good_headers).read().decode('utf-8'))
                self.assertTrue(hosted['ok'])
                self.assertEqual(hosted['code'], 'K7QM-4TXR')
                self.assertEqual(hosted['max_players'], 8)
                self.assertTrue(state.has_active_children())
                self.assertEqual(len(host_spawns), 1)
                h_cmd = host_spawns[0][0]
                for required_pair in (('--host', '27015'), ('--coop-server', '127.0.0.1:27200'), ('--coop-mode', 'free')):
                    idx = h_cmd.index(required_pair[0])
                    self.assertEqual(h_cmd[idx + 1], required_pair[1])
                self.assertIn('--coop-relay-only', h_cmd)
                self.assertIn('--control-port', h_cmd)

                # 5. Redacted rejoin status check across `/api/coop/status` and `/api/state`
                st_req = Request(base + '/api/coop/status', headers={'X-Launcher-Token': state.csrf_token})
                st_raw = _urlopen(st_req, timeout=5).read().decode('utf-8')
                self.assertNotIn(sentinel_secret, st_raw)
                st_json = json.loads(st_raw)
                self.assertTrue(st_json['rejoin']['available'])
                self.assertEqual(st_json['rejoin']['entries'][0]['token_redacted'], 'REDACTED')
                self.assertEqual(st_json['host']['code'], 'K7QM-4TXR')

                all_state_raw = _urlopen(base + '/api/state', timeout=5).read().decode('utf-8')
                self.assertNotIn(sentinel_secret, all_state_raw)

                # 6. Code reissue rotates to `M9NP-3VXZ`
                reissued = json.loads(self._post(base, '/api/coop/reissue', {}, good_headers).read().decode('utf-8'))
                self.assertTrue(reissued['ok'])
                self.assertEqual(reissued['code'], 'M9NP-3VXZ')

                # 7. Positive Join launch with lowercase unhyphenated code
                joined = json.loads(self._post(base, '/api/coop/join', {
                    'join_code': 'm9np3vxz',
                    'coop_server': '127.0.0.1:27200',
                    'coop_mode': 'free',
                    'player_name': 'Bastila',
                    'relay_only': True,
                }, good_headers).read().decode('utf-8'))
                self.assertTrue(joined['ok'])
                self.assertEqual(joined['code'], 'M9NP-3VXZ')
                self.assertEqual(len(join_spawns), 1)
                j_cmd = join_spawns[0][0]
                self.assertEqual(j_cmd[j_cmd.index('--join') + 1], 'M9NP-3VXZ')
                self.assertEqual(j_cmd[j_cmd.index('--coop-server') + 1], '127.0.0.1:27200')
                self.assertIn('--coop-relay-only', j_cmd)
                self.assertEqual(joined['status']['join']['code_hint'], 'code:M9******')

                # 8. Stop cleanly resets `has_active_children()` to False
                stopped = json.loads(self._post(base, '/api/coop/stop', {'target': 'all'}, good_headers).read().decode('utf-8'))
                self.assertTrue(stopped['ok'])
                self.assertFalse(state.has_active_children())
            finally:
                state.stop_coop_session('all')
                server.shutdown()
                server.server_close()

    def test_http_api_local_relay_toggle_spawns_relay_and_auto_targets_join(self):
        relay_spawns = []
        host_spawns = []
        join_spawns = []

        with tempfile.TemporaryDirectory() as tmp:
            root = _make_ready_mod_root(Path(tmp) / 'mod')
            state = launcher_app.LauncherState(
                root,
                sandbox_server_dir=root / 'sbx',
                coop_relay_spawner=lambda cmd, meta: relay_spawns.append((cmd, meta)) or _FakeProc(61010),
                coop_host_spawner=lambda cmd, meta: host_spawns.append((cmd, meta)) or _FakeProc(61011),
                coop_join_spawner=lambda cmd, meta: join_spawns.append((cmd, meta)) or _FakeProc(61012),
                coop_control_fn=lambda port, cmd: {'online': True, 'state': 'hosted', 'code': 'WXYZ-2345', 'error': ''} if cmd == 'coopcode' else {},
            )
            server = launcher_app.make_launcher_server(state, port=0)
            threading.Thread(target=server.serve_forever, kwargs=dict(poll_interval=0.05), daemon=True).start()
            base = f'http://127.0.0.1:{server.server_port}'
            good_headers = {'Content-Type': 'application/json', 'X-Launcher-Token': state.csrf_token}
            try:
                hosted = json.loads(self._post(base, '/api/coop/host', {
                    'use_local_relay': True,
                    'coop_mode': 'story',
                    'player_name': 'Carth',
                }, good_headers).read().decode('utf-8'))
                self.assertTrue(hosted['ok'])
                self.assertTrue(hosted['use_local_relay'])
                self.assertEqual(hosted['max_players'], 3)
                self.assertEqual(hosted['code'], 'WXYZ-2345')
                self.assertEqual(len(relay_spawns), 1)
                relay_cmd, relay_meta = relay_spawns[0]
                self.assertIn('--builtin-turn', relay_cmd)
                self.assertIn('--allow-private-peers', relay_cmd)
                self.assertEqual(hosted['coop_server'], relay_meta['address'])

                # Joining with empty coop_server falls back to active local relay address
                joined = json.loads(self._post(base, '/api/coop/join', {
                    'join_code': 'WXYZ-2345',
                    'coop_server': '',
                    'coop_mode': 'story',
                    'player_name': 'Mission',
                }, good_headers).read().decode('utf-8'))
                self.assertTrue(joined['ok'])
                self.assertEqual(joined['coop_server'], relay_meta['address'])
                self.assertTrue(state.has_active_children())

                self._post(base, '/api/coop/stop', {'target': 'all'}, good_headers).read()
                self.assertFalse(state.has_active_children())
            finally:
                state.stop_coop_session('all')
                server.shutdown()
                server.server_close()


class CoopServerLiveWireRoundTripTests(unittest.TestCase):
    def _send_line(self, sock: socket.socket, obj: dict) -> None:
        sock.sendall((json.dumps(obj) + '\n').encode('utf-8'))

    def _read_line(self, reader) -> dict:
        line = reader.readline(65536)
        self.assertTrue(line, 'Expected JSON line from coopserver.py')
        return json.loads(line.decode('utf-8'))

    def test_real_coopserver_host_join_signal_reissue_and_negative_code(self):
        script = ROOT / 'engine' / 'tools' / 'coopserver' / 'coopserver.py'
        self.assertTrue(script.is_file(), f'Missing {script}')

        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s_tcp:
            s_tcp.bind(('127.0.0.1', 0))
            tcp_port = int(s_tcp.getsockname()[1])
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s_udp:
            s_udp.bind(('127.0.0.1', 0))
            udp_port = int(s_udp.getsockname()[1])

        with tempfile.TemporaryDirectory() as tmp:
            log_path = Path(tmp) / 'coopserver.log'
            out_handle = log_path.open('wb')
            proc = subprocess.Popen(
                [
                    sys.executable, str(script),
                    '--listen', f'127.0.0.1:{tcp_port}',
                    '--builtin-turn', f'127.0.0.1:{udp_port}',
                    '--allow-private-peers',
                    '--local-stats',
                ],
                cwd=str(ROOT),
                stdout=out_handle,
                stderr=subprocess.STDOUT,
                close_fds=True,
                creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0),
            )
            out_handle.close()
            socks = []
            try:
                deadline = time.monotonic() + 8.0
                ready = False
                while time.monotonic() < deadline:
                    self.assertIsNone(proc.poll(), f'coopserver exited early: {log_path.read_text(encoding="utf-8", errors="replace")}')
                    if jc_mod.probe_coopserver_ping('127.0.0.1', tcp_port, timeout=0.4):
                        ready = True
                        break
                    time.sleep(0.1)
                self.assertTrue(ready, 'coopserver did not answer ping with pong within 8s')

                host_sock = socket.create_connection(('127.0.0.1', tcp_port), timeout=5.0)
                socks.append(host_sock)
                host_in = host_sock.makefile('rb')
                self._send_line(host_sock, {'op': 'host', 'v': 1, 'id': 'kc-1111222233334444', 'max': 7})
                hosted = self._read_line(host_in)
                self.assertEqual(hosted['op'], 'hosted')
                canonical, display = jc_mod.validate_join_code(hosted['code'])
                self.assertEqual(len(canonical), 8)
                self.assertTrue(hosted['ice']['turn'], 'Expected built-in TURN credentials in hosted ice config')

                # Client connects using normalized code
                join_sock = socket.create_connection(('127.0.0.1', tcp_port), timeout=5.0)
                socks.append(join_sock)
                join_in = join_sock.makefile('rb')
                norm_from_user, _ = jc_mod.validate_join_code(display.lower())
                self._send_line(join_sock, {'op': 'join', 'v': 1, 'id': 'kc-aaaabbbbccccdddd', 'code': norm_from_user})
                joined = self._read_line(join_in)
                peer_notice = self._read_line(host_in)
                self.assertEqual(joined['op'], 'joined')
                self.assertEqual(peer_notice['op'], 'peer')
                self.assertEqual(joined['peer'], peer_notice['peer'])

                # Verify signalling relay passes payload cleanly between host and joined peer
                import base64 as _b64
                sig_b64 = _b64.b64encode(b'ice-offer-test').decode('ascii')
                self._send_line(host_sock, {'op': 'signal', 'peer': joined['peer'], 'data': sig_b64})
                sig_recv = self._read_line(join_in)
                self.assertEqual(sig_recv['op'], 'signal')
                self.assertEqual(_b64.b64decode(sig_recv['data']), b'ice-offer-test')

                # Negative check: unknown / invalid code returns explicit error without session join
                bad_sock = socket.create_connection(('127.0.0.1', tcp_port), timeout=5.0)
                socks.append(bad_sock)
                bad_in = bad_sock.makefile('rb')
                self._send_line(bad_sock, {'op': 'join', 'v': 1, 'id': 'kc-9999888877776666', 'code': 'BAD01OIL'})
                bad_reply = self._read_line(bad_in)
                self.assertEqual(bad_reply['op'], 'error')
                self.assertEqual(bad_reply['error'], 'bad_code')

                # Host reissues code -> old code stops working (`bad_code`)
                self._send_line(host_sock, {'op': 'reissue'})
                reissued = self._read_line(host_in)
                self.assertEqual(reissued['op'], 'hosted')
                self.assertNotEqual(reissued['code'], canonical)

                old_retry = socket.create_connection(('127.0.0.1', tcp_port), timeout=5.0)
                socks.append(old_retry)
                old_in = old_retry.makefile('rb')
                self._send_line(old_retry, {'op': 'join', 'v': 1, 'id': 'kc-fedcfedcfedcfedc', 'code': canonical})
                old_reply = self._read_line(old_in)
                self.assertEqual(old_reply['op'], 'error')
                self.assertEqual(old_reply['error'], 'bad_code')
            finally:
                for sk in socks:
                    try:
                        sk.close()
                    except OSError:
                        pass
                if proc.poll() is None:
                    proc.terminate()
                    try:
                        proc.wait(timeout=5)
                    except subprocess.TimeoutExpired:
                        proc.kill()
                        proc.wait(timeout=2)


if __name__ == '__main__':
    unittest.main()
