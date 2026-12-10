"""Tests for V080-2B Opt-In Public MMO Server Directory & Launcher Browser."""
import io
import json
from pathlib import Path
import socket
import sys
import tempfile
import time
import unittest
from urllib.error import HTTPError, URLError
import urllib.request

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from kotor_player2 import (  # noqa: E402
    launcher_app,
    mmo_directory as dir_mod,
    sandbox_cluster as cluster_mod,
    sandbox_server as sbx_srv,
)
from tools import package as pkg_mod, sandbox_server as cli_mod  # noqa: E402


class _SpyOpener:
    """Records all outbound HTTP URLs opened through urllib."""

    def __init__(self, response_obj=None, exc=None):
        self.calls = []
        self.response_obj = response_obj or {'ok': True}
        self.exc = exc

    def open(self, req, timeout=None):  # noqa: ARG002
        self.calls.append((req.get_method(), req.full_url, req.data))
        if self.exc is not None:
            raise self.exc
        raw = json.dumps(self.response_obj).encode('utf-8')
        return io.BytesIO(raw)


class DirectoryValidationAndPrivacyTests(unittest.TestCase):
    def test_config_defaults_private_and_cleans_unsafe_url(self):
        cfg = sbx_srv.SandboxServerConfig().clean()
        self.assertFalse(cfg.public_listing)
        self.assertEqual(cfg.directory_url, dir_mod.DEFAULT_DIRECTORY_URL)

        dirty_cfg = sbx_srv.SandboxServerConfig(
            public_listing=False,
            directory_url='file:///etc/passwd',
        ).clean()
        self.assertEqual(dirty_cfg.directory_url, '')

    def test_validate_directory_url_rejects_non_http_and_empty_hosts(self):
        for bad in (
            '',
            'file:///C:/Windows/win.ini',
            'ftp://example.com/dir',
            'javascript:alert(1)',
            'http:///missing-host',
            'https://example.com/has space',
        ):
            with self.subTest(bad=bad):
                with self.assertRaises(ValueError):
                    dir_mod.validate_directory_url(bad)

        self.assertEqual(
            dir_mod.validate_directory_url('https://directory.example.org/'),
            'https://directory.example.org',
        )
        self.assertEqual(
            dir_mod.validate_directory_url('http://127.0.0.1:8780/'),
            'http://127.0.0.1:8780',
        )

    def test_private_server_publisher_makes_zero_outbound_http_calls(self):
        spy = _SpyOpener()
        cfg = sbx_srv.SandboxServerConfig(
            public_listing=False,
            directory_url='http://127.0.0.1:8780',
            password='top-secret-password',
        ).clean()
        pub = dir_mod.DirectoryPublisher(lambda: cfg, status_getter=lambda: {'players': 4}, opener=spy)
        res = pub.maybe_publish(now=100.0, force=True)
        self.assertIsNone(res)
        self.assertEqual(spy.calls, [])
        self.assertFalse(pub.unregister())
        self.assertEqual(spy.calls, [])

    def test_payload_strips_raw_password_and_sets_has_password(self):
        cfg = sbx_srv.SandboxServerConfig(
            public_listing=True,
            public_host='203.0.113.10',
            port=27016,
            password='do-not-leak-password',
            motd='Welcome settlers',
        ).clean()
        pub = dir_mod.DirectoryPublisher(lambda: cfg, status_getter=lambda: {'players': 3, 'zone_id': 'korr_m33aa'})
        payload = pub.build_payload()
        self.assertTrue(payload['has_password'])
        self.assertNotIn('password', payload)
        self.assertNotIn('do-not-leak-password', json.dumps(payload))
        self.assertEqual(payload['address'], '203.0.113.10:27016')
        self.assertEqual(payload['players'], 3)


class DirectoryStoreAndHttpEndToEndTests(unittest.TestCase):
    def test_store_ttl_expiration_filtering_and_token_protection(self):
        store = dir_mod.DirectoryStore(default_ttl_sec=60)
        e1, tok1 = store.register(
            {'server_name': 'Republic Hub', 'address': '198.51.100.2:27016', 'galaxy_mode': 'combined', 'players': 5, 'ttl_sec': 30},
            now=1000.0,
        )
        _e2, _tok2 = store.register(
            {'server_name': 'Sith Enclave', 'address': '198.51.100.9:27016', 'galaxy_mode': 'k2', 'players': 1, 'has_password': True, 'ttl_sec': 120},
            now=1000.0,
        )

        all_now = store.list_servers(now=1010.0)
        self.assertEqual([s['server_name'] for s in all_now], ['Republic Hub', 'Sith Enclave'])
        self.assertEqual(store.list_servers(now=1010.0, galaxy_mode='k2')[0]['server_name'], 'Sith Enclave')
        self.assertEqual(store.list_servers(now=1010.0, search='republic')[0]['server_id'], e1['server_id'])

        with self.assertRaises(PermissionError):
            store.register({'server_id': e1['server_id'], 'server_name': 'Hijack', 'address': '198.51.100.2:27016'}, token='wrong', now=1015.0)
        with self.assertRaises(PermissionError):
            store.unregister(e1['server_id'], token='wrong', now=1015.0)

        # Past 30s TTL: Republic Hub expires automatically while Sith Enclave stays active
        after_ttl = store.list_servers(now=1040.0)
        self.assertEqual([s['server_name'] for s in after_ttl], ['Sith Enclave'])

    def test_http_directory_register_heartbeat_fetch_and_unregister(self):
        srv = dir_mod.DirectoryHttpServer(host='127.0.0.1', port=0)
        try:
            cfg = sbx_srv.SandboxServerConfig(
                server_name='Taris Outer Rim',
                port=27022,
                galaxy_mode='combined',
                public_host='127.0.0.1',
                public_listing=True,
                directory_url=srv.base_url,
            ).clean()
            pub = dir_mod.DirectoryPublisher(lambda: cfg, status_getter=lambda: {'players': 6, 'zone_id': 'tar_m02aa'})
            pub_res = pub.maybe_publish(now=10.0, force=True)
            self.assertTrue(pub_res['ok'])

            fetched = dir_mod.fetch_directory(srv.base_url)
            self.assertTrue(fetched['ok'])
            self.assertFalse(fetched['offline'])
            self.assertEqual(fetched['count'], 1)
            self.assertEqual(fetched['servers'][0]['server_name'], 'Taris Outer Rim')
            self.assertEqual(fetched['servers'][0]['players'], 6)

            self.assertTrue(pub.unregister())
            after = dir_mod.fetch_directory(srv.base_url)
            self.assertEqual(after['count'], 0)
        finally:
            srv.stop()

    def test_offline_directory_degrades_gracefully_without_raising(self):
        with self.assertRaises(ValueError):
            dir_mod.fetch_directory('file:///etc/hosts')

        # Unreachable loopback port degrades to ok=False, offline=True, servers=[]
        res = dir_mod.fetch_directory('http://127.0.0.1:59987', timeout=0.6)
        self.assertFalse(res['ok'])
        self.assertTrue(res['offline'])
        self.assertEqual(res['servers'], [])
        self.assertTrue(res['error'])


class ClusterLauncherAndCliIntegrationTests(unittest.TestCase):
    def test_cluster_coordinator_privacy_and_opt_in_lifecycle(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            # Default private cluster never calls network
            priv_cfg = sbx_srv.SandboxServerConfig(zone_id='manm26aa', port=28100, bot_count=0, public_listing=False).clean()
            priv_cluster = cluster_mod.SandboxClusterCoordinator(root, root / 'priv', priv_cfg)
            spy = _SpyOpener()
            priv_cluster.directory_publisher._opener = spy
            priv_cluster.step_all(now=10.0)
            self.assertEqual(spy.calls, [])
            priv_cluster.shutdown()
            self.assertEqual(spy.calls, [])

            # Opt-in public cluster registers & unregisters on shutdown
            dir_srv = dir_mod.DirectoryHttpServer(host='127.0.0.1', port=0)
            try:
                pub_cfg = sbx_srv.SandboxServerConfig(
                    server_name='Manaan OptIn Cluster',
                    zone_id='manm26aa',
                    port=28120,
                    bot_count=0,
                    public_host='127.0.0.1',
                    public_listing=True,
                    directory_url=dir_srv.base_url,
                ).clean()
                pub_cluster = cluster_mod.SandboxClusterCoordinator(root, root / 'pub', pub_cfg)
                pub_cluster.step_all(now=10.0)
                listed = dir_mod.fetch_directory(dir_srv.base_url)
                self.assertEqual(listed['count'], 1)
                self.assertEqual(listed['servers'][0]['server_name'], 'Manaan OptIn Cluster')
                pub_cluster.shutdown()
                listed_after = dir_mod.fetch_directory(dir_srv.base_url)
                self.assertEqual(listed_after['count'], 0)
            finally:
                dir_srv.stop()

    def test_launcher_http_directory_route_and_rejects_bad_scheme(self):
        dir_srv = dir_mod.DirectoryHttpServer(host='127.0.0.1', port=0)
        dir_srv.store.register(
            {'server_name': 'Dantooine Praxeum', 'address': '198.51.100.44:27016', 'galaxy_mode': 'k1', 'players': 2, 'max_players': 8},
        )
        httpd = None
        try:
            with tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                (root / 'test-install').mkdir()
                state = launcher_app.LauncherState(root, sandbox_server_dir=root / 'srv', sandbox_loopback_only=True)
                httpd = launcher_app.make_launcher_server(state, port=0)
                lport = httpd.server_address[1]
                import threading
                th = threading.Thread(target=httpd.serve_forever, kwargs=dict(poll_interval=0.05), daemon=True)
                th.start()
                opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))

                # Valid live query (with X-Launcher-Token)
                tok_headers = {'X-Launcher-Token': state.csrf_token}
                url_ok = f'http://127.0.0.1:{lport}/api/sandbox/directory?url={dir_srv.base_url}'
                data = json.loads(opener.open(urllib.request.Request(url_ok, headers=tok_headers), timeout=3.0).read().decode('utf-8'))
                self.assertTrue(data['ok'])
                self.assertEqual(data['count'], 1)
                self.assertEqual(data['servers'][0]['server_name'], 'Dantooine Praxeum')

                # Negative: missing X-Launcher-Token returns 403
                with self.assertRaises(HTTPError) as tok_ctx:
                    opener.open(url_ok, timeout=3.0)
                self.assertEqual(tok_ctx.exception.code, 403)

                # Offline directory URL degrades cleanly
                url_off = f'http://127.0.0.1:{lport}/api/sandbox/directory?url=http://127.0.0.1:59988'
                off_data = json.loads(opener.open(urllib.request.Request(url_off, headers=tok_headers), timeout=3.0).read().decode('utf-8'))
                self.assertFalse(off_data['ok'])
                self.assertTrue(off_data['offline'])
                self.assertEqual(off_data['servers'], [])

                # Invalid file:// scheme returns 400
                url_bad = f'http://127.0.0.1:{lport}/api/sandbox/directory?url=file:///etc/passwd'
                with self.assertRaises(HTTPError) as ctx:
                    opener.open(urllib.request.Request(url_bad, headers=tok_headers), timeout=3.0)
                self.assertEqual(ctx.exception.code, 400)
        finally:
            if httpd is not None:
                httpd.shutdown()
                httpd.server_close()
            dir_srv.stop()

    def test_cli_rejects_invalid_directory_scheme_and_package_includes_directory_cli(self):
        rc = cli_mod.main(['--public', '--directory-url', 'file:///etc/passwd'])
        self.assertEqual(rc, 2)
        self.assertIn('tools/server_directory.py', pkg_mod.FILES)

    def test_sec2_directory_anti_squatting_spoof_guards_and_slowloris_timeout(self):
        # 1. Non-squattable random server_id (unknown caller-proposed server_id ignored; duplicate names get distinct IDs)
        store = dir_mod.DirectoryStore(default_ttl_sec=60)
        e1, _t1 = store.register({'server_id': 'squat-target', 'server_name': 'Same', 'address': '198.51.100.10:27016'}, now=100.0)
        e2, _t2 = store.register({'server_id': 'squat-target', 'server_name': 'Same', 'address': '198.51.100.10:27016'}, now=100.0)
        self.assertNotEqual(e1['server_id'], 'squat-target')
        self.assertNotEqual(e1['server_id'], e2['server_id'])

        # 2. Public remote_addr cannot register loopback or RFC1918 private addresses
        for spoof_addr in ('127.0.0.1:27016', 'localhost:27016', '192.168.1.50:27016', '10.0.0.5:27016'):
            with self.subTest(spoof_addr=spoof_addr):
                with self.assertRaises(ValueError):
                    store.register(
                        {'server_name': 'Spoofed', 'address': spoof_addr},
                        remote_addr='203.0.113.99',
                        now=100.0,
                    )

        # 3. Userinfo in URL rejected immediately
        with self.assertRaises(ValueError):
            dir_mod.validate_directory_url('https://admin@directory.example.org')

        # 4. DirectoryHttpServer Slowloris partial HTTP socket times out cleanly (~5s)
        dir_srv = dir_mod.DirectoryHttpServer(host='127.0.0.1', port=0)
        try:
            sock = socket.create_connection(('127.0.0.1', dir_srv.port), timeout=2.0)
            try:
                sock.sendall(b'POST /servers/register HTTP/1.1\r\nHost: 127.0.0.1\r\nContent-Length: 100\r\n\r\n{"incomplete":')
                sock.settimeout(8.0)
                t0 = time.monotonic()
                chunk = sock.recv(1024)
                elapsed = time.monotonic() - t0
                # Server closes/times out stalled socket well before 8s rather than hanging indefinitely
                self.assertTrue(chunk == b'' or b'408' in chunk or b'400' in chunk)
                self.assertLess(elapsed, 7.5)
            finally:
                sock.close()
        finally:
            dir_srv.stop()

    def test_decoupled_galaxy_and_zone_player_caps(self):
        norm = dir_mod.normalize_directory_entry(
            {
                'server_name': 'Persistent Sector',
                'address': '198.51.100.77:27016',
                'players': 40,
                'max_players': 64,
                'max_players_per_zone': 32,
            }
        )
        self.assertEqual(norm['players'], 40)
        self.assertEqual(norm['max_players'], 64)
        self.assertEqual(norm['max_players_per_zone'], 32)

        clamped = dir_mod.normalize_directory_entry(
            {
                'server_name': 'OverCap',
                'address': '198.51.100.78:27016',
                'players': 200,
                'max_players': 999,
                'max_players_per_zone': 99,
            }
        )
        self.assertEqual(clamped['max_players'], 128)
        self.assertEqual(clamped['players'], 128)
        self.assertEqual(clamped['max_players_per_zone'], 32)

        cfg = sbx_srv.SandboxServerConfig(
            max_players=24,
            max_galaxy_players=96,
            public_host='198.51.100.77',
            public_listing=True,
        ).clean()
        pub = dir_mod.DirectoryPublisher(lambda: cfg, lambda: {'players': 40, 'zone_id': 'tar_m02aa'})
        payload = pub.build_payload()
        self.assertEqual(payload['max_players'], 96)
        self.assertEqual(payload['max_players_per_zone'], 24)

    def test_ssrf_noncanonical_ip_port_bounds_and_nonfinite_json_hardening(self):
        # 1. Negative: non-canonical IPv4 literals, metadata, CGNAT, trailing-dot IPs, bad ports, control chars
        for bad_url in (
            'http://2852039166/latest/meta-data',
            'http://0x7f000001/',
            'http://0177.0.0.1/',
            'http://127.1/',
            'http://169.254.43518/',
            'https://127.0.0.1./',
            'https://100.64.0.1/servers',
            'https://[::ffff:100.64.0.1]/',
            'https://[::ffff:169.254.169.254]/',
            'https://example.com:99999/servers',
            'https://example.com:0/servers',
            'https://example.com:abc/servers',
            'https://example.com:/servers',
            'https://example.com/servers\n',
            'https://example.com/servers\r\n',
            'https://example.com/servers\x00',
        ):
            with self.subTest(bad_url=bad_url):
                with self.assertRaises(ValueError):
                    dir_mod.validate_directory_url(bad_url)

        for loopback_url in ('https://[::ffff:127.0.0.1]/', 'https://sub.localhost./'):
            with self.subTest(loopback_url=loopback_url):
                with self.assertRaises(ValueError):
                    dir_mod.validate_directory_url(loopback_url, allow_loopback=False)

        # Positive: trimmed public URL, loopback URL (when allowed), non-numeric hostname with hex-like label
        self.assertEqual(
            dir_mod.validate_directory_url('  https://directory.example.org:443/  '),
            'https://directory.example.org:443',
        )
        self.assertEqual(
            dir_mod.validate_directory_url('http://127.0.0.1:8780/'),
            'http://127.0.0.1:8780',
        )
        self.assertEqual(
            dir_mod.validate_directory_url('https://0xdeadbeef.example.com/'),
            'https://0xdeadbeef.example.com',
        )

        # 2. Public DirectoryStore rejects spoofed non-canonical / CGNAT IP addresses
        store = dir_mod.DirectoryStore(default_ttl_sec=60)
        for spoof in ('2852039166:27016', '0x7f000001:27016', '0177.0.0.1:27016', '127.1:27016', '100.64.0.1:27016'):
            with self.subTest(spoof=spoof):
                with self.assertRaises(ValueError):
                    store.register(
                        {'server_name': 'Spoofed', 'address': spoof},
                        remote_addr='203.0.113.99',
                        now=100.0,
                    )

        # 3. Entry normalization parses string booleans accurately & rejects bool/NaN/Inf ints
        norm = dir_mod.normalize_directory_entry({
            'server_name': 'String Bools',
            'address': '198.51.100.79:27016',
            'has_password': 'false',
            'pvp_enabled': '0',
        })
        self.assertFalse(norm['has_password'])
        self.assertFalse(norm['pvp_enabled'])

        for bad_payload in (
            {'address': '198.51.100.79:27016', 'port': True},
            {'address': '198.51.100.79:27016', 'players': float('nan')},
            {'address': '198.51.100.79:27016', 'max_players': float('inf')},
            {'address': '198.51.100.79:27016', 'ttl_sec': True},
        ):
            with self.subTest(bad_payload=bad_payload):
                with self.assertRaises(ValueError):
                    dir_mod.normalize_directory_entry(bad_payload)

        # 4. Live DirectoryHttpServer returns HTTP 400 (never 500) on NaN / Infinity JSON constants
        dir_srv = dir_mod.DirectoryHttpServer(host='127.0.0.1', port=0)
        try:
            opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
            for bad_json in (
                b'{"server_name":"X","address":"198.51.100.80:27016","players":NaN}',
                b'{"server_name":"X","address":"198.51.100.80:27016","max_players":Infinity}',
            ):
                req = urllib.request.Request(
                    f'{dir_srv.base_url}/servers/register',
                    data=bad_json,
                    headers={'Content-Type': 'application/json'},
                    method='POST',
                )
                with self.assertRaises(HTTPError) as http_ctx:
                    opener.open(req, timeout=3.0)
                self.assertEqual(http_ctx.exception.code, 400)
        finally:
            dir_srv.stop()
