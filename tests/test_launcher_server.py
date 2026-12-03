"""Integration & negative-path tests for `kotor_player2/launcher_app.py` and native `KotOR Unscripted.exe` self-unpacker."""
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from urllib.error import HTTPError
from urllib.request import Request, urlopen
import zipfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from kotor_player2 import launcher_app, preflight  # noqa: E402
from kotor_player2.player2 import Player2Error  # noqa: E402
from tools.launcher_exe import build_exe  # noqa: E402


def _make_fake_kotor(folder):
    folder = Path(folder)
    for name in ('chitin.key', 'dialog.tlk', 'swkotor.exe'):
        (folder / name).parent.mkdir(parents=True, exist_ok=True)
        (folder / name).write_bytes(b'k' * 2048)
    for name in ('data/2da.bif', 'modules/end_m01aa.rim'):
        (folder / name).parent.mkdir(parents=True, exist_ok=True)
        (folder / name).write_bytes(b'd' * 1500)
    return folder


def _make_fake_mod_root(root):
    root = Path(root)
    eng = b'engine-binary-bytes-wave6'
    sha = hashlib.sha256(eng).hexdigest()
    for seat in ('host', 'join'):
        d = root / 'play' / 'fork' / seat
        d.mkdir(parents=True, exist_ok=True)
        (d / 'engine.exe').write_bytes(eng)
        for dll in preflight.CORE_ENGINE_DLLS + preflight.VC_DLLS:
            (d / dll).write_bytes(b'dll')
    (root / 'play' / 'fork' / 'engine.json').write_text(
        json.dumps(dict(name='test', sha256=sha, source_commit='4966840', party_seats=1, guest_brain=True)),
        encoding='utf-8',
    )
    (root / 'player2-game.json').write_text(
        json.dumps(dict(game='KotOR: Unscripted', game_client_id='11111111-2222-3333-4444-555555555555')),
        encoding='utf-8',
    )
    return root


class LauncherHttpServerTests(unittest.TestCase):
    def test_end_to_end_copy_verify_and_negative_launch_guard(self):
        ai_alive = {'up': False}

        class ToggleClient:
            last_model = 'openai/gpt-oss-120b'

            def __init__(self, gid, root=None):
                pass

            def health(self):
                if not ai_alive['up']:
                    raise Player2Error('Player2 app is not reachable.')
                return '0.2.19'

            def _structured_call(self, messages, name, schema, resource, check, **kwargs):
                if not ai_alive['up']:
                    raise Player2Error('Player2 app is not reachable.')
                return check(dict(ready=True, line='Hyperdrive online, partner.'))

        class FakeVoices:
            def list_voices(self, gid):
                return [dict(id='v1', name='Amelia', gender='female', language='en_GB')]

            def speak(self, gid, text, **kw):
                return 'ZmFrZS1hdWRpbw=='

        with tempfile.TemporaryDirectory() as tmp:
            root = _make_fake_mod_root(Path(tmp) / 'mod')
            retail = _make_fake_kotor(Path(tmp) / 'retail-kotor')
            state = launcher_app.LauncherState(
                root,
                client_factory=ToggleClient,
                balance_fn=lambda: 5000.0,
                voice_client_factory=FakeVoices,
                folder_picker=lambda initial_dir='': str(retail),
            )
            server = launcher_app.make_launcher_server(state, port=0)
            threading.Thread(target=server.serve_forever, kwargs=dict(poll_interval=0.05), daemon=True).start()
            base = f'http://127.0.0.1:{server.server_port}'
            try:
                # 1. Serve HTML & slides
                html = urlopen(base + '/').read().decode('utf-8')
                self.assertIn('KOTOR: UNSCRIPTED', html)
                slide1 = urlopen(base + '/slides/slide-01-hero-ramp.jpg').read()
                self.assertGreater(len(slide1), 10_000)

                # 2. Initial state: game not copied yet, AI down -> thumbs_up False
                st0 = json.loads(urlopen(base + '/api/state').read())
                self.assertFalse(st0['preflight']['game_installed'])
                self.assertFalse(st0['preflight']['thumbs_up'])
                self.assertEqual(len(st0['slides']), 16)

                # 3. Native folder picker hook returns valid retail folder
                req = Request(base + '/api/browse-folder', data=b'{}', headers={'Content-Type': 'application/json'}, method='POST')
                picked = json.loads(urlopen(req).read())
                self.assertTrue(picked['valid'])
                self.assertEqual(picked['path'], str(retail))

                # 4. Start background SHA-256 game copy
                copy_req = Request(
                    base + '/api/start-copy',
                    data=json.dumps(dict(source=str(retail), game_id='k1')).encode('utf-8'),
                    headers={'Content-Type': 'application/json'},
                    method='POST',
                )
                started = json.loads(urlopen(copy_req).read())
                self.assertTrue(started['started'])
                deadline = time.monotonic() + 10.0
                while time.monotonic() < deadline:
                    st = json.loads(urlopen(base + '/api/state').read())
                    if st['copy_job']['state'] in ('done', 'error'):
                        break
                    time.sleep(0.05)
                self.assertEqual(st['copy_job']['state'], 'done')
                self.assertTrue(st['preflight']['game_installed'])

                # 5. Negative check: launching while AI is offline is blocked cleanly with 400 + reason
                launch_req = Request(base + '/api/launch', data=b'{}', headers={'Content-Type': 'application/json'}, method='POST')
                with self.assertRaises(HTTPError) as blocked:
                    urlopen(launch_req)
                self.assertEqual(blocked.exception.code, 400)
                err_payload = json.loads(blocked.exception.read())
                self.assertIn('AI service is not reachable', err_payload['error'])

                # 6. Bring AI online -> deep verify flips Thumbs Up to True!
                ai_alive['up'] = True
                ver_req = Request(
                    base + '/api/verify',
                    data=json.dumps(dict(deep=True)).encode('utf-8'),
                    headers={'Content-Type': 'application/json'},
                    method='POST',
                )
                verified = json.loads(urlopen(ver_req).read())
                self.assertTrue(verified['preflight']['thumbs_up'])

                # 7. Negative URL security gate: unapproved external URL is refused
                bad_url_req = Request(
                    base + '/api/open-url',
                    data=json.dumps(dict(url='https://evil.example.com')).encode('utf-8'),
                    headers={'Content-Type': 'application/json'},
                    method='POST',
                )
                with self.assertRaises(HTTPError) as url_blocked:
                    urlopen(bad_url_req)
                self.assertEqual(url_blocked.exception.code, 400)

                # 8. Mod & Companion Settings API: GET defaults, POST atomic updates, negative rejection, and reset
                ms0 = json.loads(urlopen(base + '/api/mod-settings').read())
                self.assertTrue(ms0['ok'])
                self.assertEqual(len(ms0['schema']['companion']), 11)
                self.assertEqual(len(ms0['schema']['global_settings']), 4)
                self.assertEqual(ms0['companion']['equipment'], 'companion')
                self.assertEqual(ms0['global_settings']['joules_per_day'], 200)

                save_req = Request(
                    base + '/api/mod-settings',
                    data=json.dumps(
                        dict(
                            companion=dict(
                                equipment='player',
                                level_ups='player',
                                fights=False,
                                heals=False,
                                speaks_first='never',
                                tts=False,
                                stt=True,
                                thoughts=False,
                                notices=False,
                                background=False,
                                joules_cap=50,
                            ),
                            global_settings=dict(
                                joules_per_day=300,
                                calls_per_minute=10,
                                background_share=0.25,
                                joule_floor=1000,
                            ),
                        )
                    ).encode('utf-8'),
                    headers={'Content-Type': 'application/json'},
                    method='POST',
                )
                saved_ms = json.loads(urlopen(save_req).read())
                self.assertTrue(saved_ms['ok'])
                self.assertEqual(saved_ms['mod_settings']['companion']['equipment'], 'player')
                self.assertEqual(saved_ms['mod_settings']['companion']['stt'], True)
                self.assertEqual(saved_ms['mod_settings']['companion']['joules_cap'], 50)
                self.assertEqual(saved_ms['mod_settings']['global_settings']['joules_per_day'], 300)

                # Negative check: invalid companion value returns 400 and does NOT partially overwrite global_settings
                bad_ms_req = Request(
                    base + '/api/mod-settings',
                    data=json.dumps(
                        dict(
                            global_settings=dict(joules_per_day=500),
                            companion=dict(equipment='droid_brain'),
                        )
                    ).encode('utf-8'),
                    headers={'Content-Type': 'application/json'},
                    method='POST',
                )
                with self.assertRaises(HTTPError) as bad_ms:
                    urlopen(bad_ms_req)
                self.assertEqual(bad_ms.exception.code, 400)
                self.assertEqual(json.loads(urlopen(base + '/api/mod-settings').read())['global_settings']['joules_per_day'], 300)

                # Reset restores both global and companion defaults
                reset_req = Request(
                    base + '/api/mod-settings',
                    data=json.dumps(dict(reset=True)).encode('utf-8'),
                    headers={'Content-Type': 'application/json'},
                    method='POST',
                )
                reset_ms = json.loads(urlopen(reset_req).read())
                self.assertTrue(reset_ms['ok'])
                self.assertEqual(reset_ms['mod_settings']['companion']['equipment'], 'companion')
                self.assertEqual(reset_ms['mod_settings']['global_settings']['joules_per_day'], 200)

                # 9. Budget status indicator: clean by default, reports background_paused at >=50% soft cap
                self.assertFalse(reset_ms['mod_settings']['budget_status']['background_paused'])
                self.assertEqual(reset_ms['mod_settings']['budget_status']['note'], '')
                from datetime import date as _date
                day_path = root / 'local' / 'player2' / 'joules-today.json'
                day_path.parent.mkdir(parents=True, exist_ok=True)
                day_path.write_text(json.dumps(dict(date=_date.today().isoformat(), start=5000, calls=220)), encoding='utf-8')
                paused_ms = json.loads(urlopen(base + '/api/mod-settings').read())
                self.assertTrue(paused_ms['budget_status']['background_paused'])
                self.assertFalse(paused_ms['budget_status']['daily_exhausted'])
                self.assertIn('Background lore is paused for today', paused_ms['budget_status']['note'])
            finally:
                server.shutdown()
                server.server_close()


class NativeSelfExtractingExeTests(unittest.TestCase):
    def test_self_extracting_setup_unpacks_and_rejects_crc_tampering(self):
        if build_exe.find_vcvars64() is None:
            self.skipTest('MSVC vcvars64 not installed')
        with tempfile.TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)
            stub = build_exe.compile_launcher_exe(tmp_dir / 'stub.exe')
            payload_zip = tmp_dir / 'payload.zip'
            with zipfile.ZipFile(payload_zip, 'w', compression=zipfile.ZIP_DEFLATED) as zf:
                zf.writestr('KotOR-Unscripted-test/README.txt', 'Hello Old Republic!' * 100)
                zf.writestr('KotOR-Unscripted-test/tools/launcher.py', 'print("ok")\n')
            setup_exe = build_exe.make_self_extracting_setup(stub, payload_zip, tmp_dir / 'Setup.exe')

            out_dir = tmp_dir / 'unpacked'
            res = subprocess.run([str(setup_exe), '--unpack-to', str(out_dir), '--no-launch'], timeout=20)
            self.assertEqual(res.returncode, 0)
            self.assertEqual((out_dir / 'README.txt').read_text(encoding='utf-8'), 'Hello Old Republic!' * 100)
            self.assertTrue((out_dir / 'KotOR Unscripted.exe').is_file())
            # Stripped installed launcher must NOT carry the appended zip payload
            self.assertEqual((out_dir / 'KotOR Unscripted.exe').stat().st_size, stub.stat().st_size)

            # Negative check: flip 1 byte inside compressed ZIP payload -> CRC-32 check MUST fail with non-zero exit
            corrupt_exe = tmp_dir / 'CorruptSetup.exe'
            raw = bytearray(setup_exe.read_bytes())
            # Flip a byte inside the compressed data of the first local file entry
            zip_off = stub.stat().st_size
            raw[zip_off + 68] ^= 0xFF
            corrupt_exe.write_bytes(bytes(raw))
            bad_out = tmp_dir / 'bad-unpacked'
            bad_res = subprocess.run([str(corrupt_exe), '--unpack-to', str(bad_out), '--no-launch'], timeout=20)
            self.assertNotEqual(bad_res.returncode, 0)


class SandboxLauncherConfigTests(unittest.TestCase):
    def test_sandbox_start_server_persists_boss_hp_and_patrol_respawn_config(self):
        from kotor_player2 import sandbox_server as sbx_srv

        class FakeProc:
            pid = 42424

            def poll(self):
                return None

            def wait(self, timeout=None):
                return 0

            def terminate(self):
                pass

        with tempfile.TemporaryDirectory() as tmp:
            root = _make_fake_mod_root(Path(tmp) / 'mod')
            retail = _make_fake_kotor(Path(tmp) / 'retail-kotor')
            spawned_cmds = []

            def fake_spawner(cmd, cfg_path):
                spawned_cmds.append((cmd, Path(cfg_path)))
                return FakeProc()

            state = launcher_app.LauncherState(root, server_spawner=fake_spawner)
            server = launcher_app.make_launcher_server(state, port=0)
            port = server.server_port
            thread = threading.Thread(target=server.serve_forever, kwargs=dict(poll_interval=0.05), daemon=True)
            thread.start()
            base = f'http://127.0.0.1:{port}'
            try:
                copy_req = Request(
                    base + '/api/start-copy',
                    data=json.dumps(dict(source=str(retail), game_id='k1')).encode('utf-8'),
                    headers={'Content-Type': 'application/json'},
                    method='POST',
                )
                urlopen(copy_req).read()
                deadline = time.monotonic() + 25.0
                while time.monotonic() < deadline:
                    st = json.loads(urlopen(base + '/api/state').read())
                    if st['copy_job']['state'] in ('done', 'error'):
                        break
                    time.sleep(0.05)
                self.assertEqual(st['copy_job']['state'], 'done')

                req = Request(
                    base + '/api/sandbox/start-server',
                    data=json.dumps(
                        dict(
                            zone_id='danm14aa',
                            boss_hp_multiplier=4.5,
                            patrol_respawn_sec=120.0,
                            npc_respawn_sec=25.0,
                            idle_shard_ttl_sec=90.0,
                            public_host='play.example.net',
                        )
                    ).encode('utf-8'),
                    headers={'Content-Type': 'application/json'},
                    method='POST',
                )
                res = json.loads(urlopen(req).read())
                self.assertTrue(res['ok'])
                self.assertEqual(len(spawned_cmds), 1)
                saved = sbx_srv.load_server_config(root)
                self.assertAlmostEqual(saved.boss_hp_multiplier, 4.5)
                self.assertAlmostEqual(saved.patrol_respawn_sec, 120.0)
                self.assertAlmostEqual(saved.npc_respawn_sec, 25.0)
                self.assertAlmostEqual(saved.idle_shard_ttl_sec, 90.0)
                self.assertEqual(saved.public_host, 'play.example.net')
            finally:
                state.stop_sandbox_server()
                server.shutdown()
                server.server_close()


if __name__ == '__main__':
    unittest.main()
