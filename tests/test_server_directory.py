"""Tests for V080-2B Opt-In Public MMO Server Directory & Launcher Browser."""
import io
import json
from pathlib import Path
import sys
import tempfile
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

                # Valid live query
                url_ok = f'http://127.0.0.1:{lport}/api/sandbox/directory?url={dir_srv.base_url}'
                data = json.loads(opener.open(url_ok, timeout=3.0).read().decode('utf-8'))
                self.assertTrue(data['ok'])
                self.assertEqual(data['count'], 1)
                self.assertEqual(data['servers'][0]['server_name'], 'Dantooine Praxeum')

                # Offline directory URL degrades cleanly
                url_off = f'http://127.0.0.1:{lport}/api/sandbox/directory?url=http://127.0.0.1:59988'
                off_data = json.loads(opener.open(url_off, timeout=3.0).read().decode('utf-8'))
                self.assertFalse(off_data['ok'])
                self.assertTrue(off_data['offline'])
                self.assertEqual(off_data['servers'], [])

                # Invalid file:// scheme returns 400
                url_bad = f'http://127.0.0.1:{lport}/api/sandbox/directory?url=file:///etc/passwd'
                with self.assertRaises(HTTPError) as ctx:
                    opener.open(url_bad, timeout=3.0)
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
