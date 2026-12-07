"""Unit & integration tests for Galaxy Sandbox Mode & 16-bot GTA autonomous director."""
import base64
import json
from pathlib import Path
import sys
import tempfile
import threading
import unittest
from urllib.error import HTTPError
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'tests'))

from kotor_player2 import launcher_app, sandbox, talk as talking  # noqa: E402
from kotor_player2.player2 import Player2Error  # noqa: E402
from test_launcher_server import _make_fake_kotor, _make_fake_mod_root  # noqa: E402


class FakeHostChannel:
    """In-memory host console double that validates `selectleader` discipline & `talkopen` wire specs."""

    def __init__(self, *, reject_first_armor=False):
        self.commands = []
        self.selected = 1
        self.next_id = 100
        self.tick = 10
        self.module = 'end_m01aa'
        self.reject_first_armor = reject_first_armor
        self.rejected_once = False
        self.legends = []
        self.open_talks = []
        self.talk_state = dict(opened=0, running=False, node='end', option=-1)

    def cmd(self, command):
        self.commands.append(command)
        parts = command.split()
        verb = parts[0] if parts else ''
        if verb == 'selectobjectbyid':
            self.selected = int(parts[1])
        elif verb == 'selectleader':
            self.selected = 1
        elif verb == 'warp':
            self.module = parts[1]
        elif verb == 'equipslot':
            tpl = parts[1]
            if self.reject_first_armor and tpl == 'g_a_kghtrobe01' and not self.rejected_once:
                self.rejected_once = True
                raise RuntimeError('Command failed: equipslot: cannot go in body')
        elif verb == 'talkopen':
            raw = base64.b64decode(parts[2]).decode('utf-8')
            spec = json.loads(raw)
            self.open_talks.append(spec)
            self.talk_state = dict(opened=len(self.open_talks), running=True, node='waiting', option=-1)
            return dict(ok=True, output=[json.dumps(dict(opened=len(self.open_talks)))])
        return dict(ok=True, output=[])

    def state(self, command='netstatus'):
        if command == 'netstatus':
            return dict(legends=list(self.legends))
        if command.startswith('dumpstate'):
            self.tick += 1
            return dict(
                module=self.module,
                screen='in_game',
                movie=False,
                conversation=None,
                paused=False,
                tick=self.tick,
                leader=1,
                leaderPos=[10.0, 20.0, 0.0],
                party=[dict(id=1, name='Wanderer', pos=[10.0, 20.0, 0.0])],
                nearby=[
                    dict(id=leg['id'], name=leg['name'], tag=leg['tag'], pos=[12.0 + i * 2.0, 20.0, 0.0], hp=120)
                    for i, leg in enumerate(self.legends)
                ],
            )
        if command.startswith('cooplegend '):
            spec = json.loads(base64.b64decode(command.split(' ', 1)[1]).decode('utf-8'))
            self.next_id += 1
            entry = dict(id=self.next_id, tag=spec['tag'], name=spec['name'], talkRequests=0, position=[11.0, 21.0, 0.0])
            self.legends.append(entry)
            return dict(id=self.next_id, tag=spec['tag'], name=spec['name'], duplicate=False, position=[11.0, 21.0, 0.0])
        if command == 'talkstate':
            return dict(self.talk_state)
        return {}


class SandboxLogicTests(unittest.TestCase):
    def test_classes_zones_and_random_resolution(self):
        self.assertEqual([c.key for c in sandbox.SANDBOX_CLASSES], ['guardian', 'consular', 'sentinel', 'soldier', 'scoundrel', 'scout'])
        cls, zone = sandbox.resolve_player_selection('random', 'random', seed=42)
        self.assertIn(cls, sandbox.SANDBOX_CLASSES)
        self.assertIn(zone, sandbox.SANDBOX_ZONES)
        cls2, zone2 = sandbox.resolve_player_selection('sith_apprentice', 'korr_m33aa')
        self.assertEqual(cls2.key, 'guardian')
        self.assertEqual(zone2.zone_id, 'korr_m33aa')
        self.assertEqual(sandbox.compose_player_title(['mandalorians'], 'Commando'), 'Mandalorian Commando')
        self.assertEqual(sandbox.compose_player_title(['sith_academy'], 'Consular'), 'Sith Consular')
        self.assertIn('liv_m99aa', sandbox.ZONE_BY_ID)
        self.assertIn('raid_leviathan', sandbox.ZONE_BY_ID)
        self.assertIn('raid_star_forge', sandbox.ZONE_BY_ID)
        self.assertEqual(sandbox.sanitize_player_name('  Darth; <Rev@n>!  '), 'Darth Revn')
        self.assertEqual(sandbox.sanitize_player_name(''), 'Wanderer')

    def test_16_bot_galaxy_roster_split_and_faction_mix(self):
        roster = sandbox.generate_galaxy_roster(16, 'danm14aa', local_count=8, seed=7)
        self.assertEqual(len(roster), 16)
        local = [b for b in roster if b['is_local']]
        offworld = [b for b in roster if not b['is_local']]
        self.assertEqual(len(local), 8)
        self.assertEqual(len(offworld), 8)
        self.assertTrue(all(b['zone_id'] == 'danm14aa' for b in local))
        self.assertTrue(all(b['zone_id'] != 'danm14aa' for b in offworld))
        self.assertIn('jedi', {b['faction'] for b in local})
        self.assertIn('sith', {b['faction'] for b in local})
        self.assertEqual(len({b['name'] for b in roster}), 16)
        self.assertEqual(len({b['tag'] for b in roster}), 16)

    def test_equip_restores_selectleader_and_handles_armor_fallback(self):
        host = FakeHostChannel(reject_first_armor=True)
        gear = sandbox.equip_player_sandbox(host, 99, sandbox.CLASS_BY_KEY['guardian'])
        self.assertEqual(host.selected, 1)  # `selectleader` restored even after selectobjectbyid 99
        self.assertEqual(gear['armor'], 'g_a_jedirobe01')
        self.assertEqual(gear['weapon'], 'g_w_lghtsbr01')
        self.assertIn('addfeat 116', host.commands)
        self.assertIn('addspell 23', host.commands)
        self.assertIn('selectleader', host.commands)

    def test_director_bootstrap_duel_and_talkopen_rules(self):
        host = FakeHostChannel()
        director = sandbox.SandboxDirector(
            ROOT, host, 'Cal', 'guardian', 'danm14aa', total_bots=16, local_count=8, seed=11
        )
        summary = director.bootstrap_world(new_game=True)
        self.assertEqual(len(summary['spawned']), 8)
        self.assertEqual(summary['offworld'], 8)
        self.assertIn('newgame 0 Cal', host.commands)
        self.assertIn('warp danm14aa', host.commands)
        self.assertIn('autoskipenable 0', host.commands)
        # Ensure initial GTA `moveto` spread issued for spawned bots
        self.assertGreaterEqual(sum(c.startswith('moveto ') for c in host.commands), 8)

        # Force rival duel start and clean end
        started = director.try_start_rival_duel(force=True)
        self.assertTrue(started)
        self.assertIsNotNone(director.active_duel)
        self.assertTrue(any(c.startswith('coopduel start ') for c in host.commands))
        director.active_duel['ends_at'] = 0.0
        director.step()
        self.assertIsNone(director.active_duel)
        self.assertTrue(any(c.startswith('coopduel end ') for c in host.commands))

        # Trigger click-to-talk on a legend bot and verify KotOR talk rules (<=7 rows, non-empty line)
        host.legends[0]['talkRequests'] = 1
        director.step()
        self.assertIsNotNone(director.active_talk)
        last_wire = host.open_talks[-1]['options']
        self.assertLessEqual(len(last_wire), talking.ROWS)
        self.assertTrue(all(str(o.get('line') or '').strip() for o in last_wire))

        # Open `[Shuttle to another planet]` submenu and check <=7 rows & Back/Leave
        host.talk_state = dict(opened=len(host.open_talks), running=True, node='said', option=3)
        director.step()
        transit_wire = host.open_talks[-1]['options']
        self.assertLessEqual(len(transit_wire), talking.ROWS)
        self.assertTrue(any('[Back]' in o['label'] for o in transit_wire))
        self.assertTrue(all(str(o.get('line') or '').strip() for o in transit_wire))


class LauncherSandboxHttpTests(unittest.TestCase):
    def test_snapshot_and_launch_sandbox_endpoint(self):
        class OfflineClient:
            last_model = 'openai/gpt-oss-120b'

            def __init__(self, gid, root=None):
                pass

            def health(self):
                raise Player2Error('Player2 app is not reachable.')

            def _structured_call(self, *a, **kw):
                raise Player2Error('offline')

        spawned_calls = []

        class FakeProc:
            pid = 42424

            def poll(self):
                return None

        def fake_spawner(cmd, cfg):
            spawned_calls.append((cmd, cfg))
            return FakeProc()

        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            root = _make_fake_mod_root(tmp_path / 'mod')
            # Without KotOR install -> sandbox endpoint MUST fail with 400
            state = launcher_app.LauncherState(
                root,
                client_factory=OfflineClient,
                balance_fn=lambda: 0.0,
                sandbox_spawner=fake_spawner,
            )
            server = launcher_app.make_launcher_server(state, port=0)
            threading.Thread(target=server.serve_forever, kwargs=dict(poll_interval=0.05), daemon=True).start()
            base = f'http://127.0.0.1:{server.server_port}'
            try:
                snap = json.loads(urlopen(base + '/api/state').read())
                self.assertIn('sandbox', snap)
                self.assertTrue(any(c['key'] == 'guardian' for c in snap['sandbox']['classes']))
                self.assertTrue(any(z['id'] == 'danm14aa' for z in snap['sandbox']['zones']))

                bad_req = Request(
                    base + '/api/launch-sandbox',
                    data=json.dumps(dict(player_name='Tester', class_key='guardian', zone_id='danm14aa')).encode('utf-8'),
                    headers={'Content-Type': 'application/json', 'X-Launcher-Token': state.csrf_token},
                    method='POST',
                )
                with self.assertRaises(HTTPError) as err:
                    urlopen(bad_req)
                self.assertEqual(err.exception.code, 400)

                # Now provide retail test-install (even with AI offline, sandbox launches cleanly!)
                retail = _make_fake_kotor(tmp_path / 'retail')
                state._folder_picker = lambda initial_dir='': str(retail)
                copy_res = json.loads(urlopen(Request(
                    base + '/api/start-copy',
                    data=json.dumps(dict(source=str(retail), game_id='k1')).encode('utf-8'),
                    headers={'Content-Type': 'application/json', 'X-Launcher-Token': state.csrf_token},
                    method='POST',
                )).read())
                self.assertTrue(copy_res['ok'])
                # Wait briefly for background copy
                for _ in range(40):
                    st = json.loads(urlopen(base + '/api/state').read())
                    if st['copy_job']['state'] == 'done':
                        break
                    threading.Event().wait(0.05)

                good_req = Request(
                    base + '/api/launch-sandbox',
                    data=json.dumps(dict(
                        player_name='Revan',
                        class_key='sith_apprentice',
                        zone_id='tat_m17aa',
                        bot_count=16,
                    )).encode('utf-8'),
                    headers={'Content-Type': 'application/json', 'X-Launcher-Token': state.csrf_token},
                    method='POST',
                )
                res = json.loads(urlopen(good_req).read())
                self.assertTrue(res['ok'])
                self.assertEqual(res['pid'], 42424)
                self.assertEqual(res['resolved']['class_key'], 'guardian')
                self.assertEqual(res['resolved']['zone_id'], 'tat_m17aa')
                self.assertEqual(len(spawned_calls), 1)
                self.assertIn('sandbox_runner.py', spawned_calls[0][0][1])
                cfg_on_disk = json.loads((root / 'local' / 'player2' / 'sandbox-config.json').read_text(encoding='utf-8'))
                self.assertEqual(cfg_on_disk['player_name'], 'Revan')
                self.assertEqual(cfg_on_disk['bot_count'], 16)
            finally:
                server.shutdown()
                server.server_close()


if __name__ == '__main__':
    unittest.main()
