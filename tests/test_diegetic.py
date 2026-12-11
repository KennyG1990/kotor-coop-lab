"""Tests for GUIDE-1 (typed commands are plain speech; admin tools answer admins only) and the Ebon Hawk
War Map UI from DIEGETIC-1."""
import json
from pathlib import Path
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'tests'))

from kotor_player2 import (  # noqa: E402
    sandbox as sbx_mod,
    sandbox_server as sbx_srv,
    settings_page,
)
from test_launcher_server import _make_fake_mod_root  # noqa: E402
from test_sandbox_server import FakeDedicatedHost  # noqa: E402


class DiegeticEnforcementAndAdminGateTests(unittest.TestCase):
    def _make_daemon(self, root: Path, zone_id: str = 'tar_m02aa', *, admins=()):
        kwargs = dict(zone_id=zone_id, bot_count=0, admin_players=list(admins))
        cfg = sbx_srv.SandboxServerConfig(**kwargs).clean()
        host = FakeDedicatedHost(module=zone_id)
        host.clients = [
            dict(id=7, name='Pilot', guest=dict(id=200, name='Pilot', level=5, xp=8000, credits=500, hp=60, maxHp=60, fp=20, maxFp=20, position=[10.0, 10.0, 0.0], classes=[{'clazz': 0, 'level': 5}])),
            dict(id=8, name='SysAdmin', guest=dict(id=201, name='SysAdmin', level=5, xp=8000, credits=500, hp=60, maxHp=60, fp=20, maxFp=20, position=[12.0, 10.0, 0.0], classes=[{'clazz': 0, 'level': 5}])),
        ]
        transfers = []
        d = sbx_srv.SandboxServerDaemon(
            root,
            host,
            root / 'srv',
            cfg,
            seed=11,
            transfer_callback=lambda sd, ge, dst: (transfers.append((sd.zone.zone_id, dst)), True)[1],
        )
        d.initialize_world()
        return d, host, transfers

    def test_typed_commands_are_plain_speech_for_players_and_admins(self):
        cfg_default = sbx_srv.SandboxServerConfig().clean()
        self.assertFalse(hasattr(cfg_default, 'allow_player_chat_commands'))
        self.assertEqual(cfg_default.admin_players, [])

        with tempfile.TemporaryDirectory() as tmp:
            root = _make_fake_mod_root(Path(tmp) / 'mod')
            d, host, transfers = self._make_daemon(root, 'tar_m02aa', admins=['SysAdmin'])
            d.step()
            events_before = len(d.events)
            menus_before = len(host.menus_sent)

            typed = (
                '!travel korr_m33aa', '!zones', '!shop', '!buy medpac 1', '!sell medpac 1', '!bank', '!craft',
                '!conquest push', '!warmap ui', '!join hidden_beks', '!jedi', '!sith', '!unstuck', '!help', '!comlink',
            )
            for who in ('Pilot', 'SysAdmin'):
                for cmd in typed:
                    host.chat_lines.append(f'{who}: {cmd}')
            d.step()

            self.assertEqual(transfers, [])
            for who in ('Pilot', 'SysAdmin'):
                self.assertEqual(d.players[who].get('affiliations', []), [])
            new_events = d.events[events_before:]
            self.assertFalse([e for e in new_events if '!' in e or '[WORLD]' in e or 'unknown command' in e], new_events)
            self.assertEqual(len(host.menus_sent), menus_before)

            # The game screens' own replies still work
            called = []
            d._pending_menus[7] = [lambda: called.append('menu_ok')]
            host.chat_lines.append('Pilot: !_menu 0')
            d.step()
            self.assertEqual(called, ['menu_ok'])

    def test_admin_tools_answer_only_server_admins(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = _make_fake_mod_root(Path(tmp) / 'mod')
            d, host, _ = self._make_daemon(root, 'tar_m02aa', admins=['SysAdmin'])
            d.step()
            hour_before = float(d.world_hour)
            district_before = d.players['Pilot'].get('district')
            events_before = len(d.events)
            host.chat_lines.append('Pilot: !settime 3')
            host.chat_lines.append('Pilot: !spawn outpost_ridge')
            d.step()
            self.assertAlmostEqual(float(d.world_hour), hour_before, places=4)
            self.assertEqual(d.players['Pilot'].get('district'), district_before)
            self.assertFalse([e for e in d.events[events_before:] if 'WORLD TIME' in e or 'SPAWN' in e])

            host.chat_lines.append('SysAdmin: !settime 22')
            d.step()
            self.assertAlmostEqual(float(d.world_hour), 22.0, places=1)

    def test_ebon_hawk_galaxy_map_and_ramp_open_conquest_war_map(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = _make_fake_mod_root(Path(tmp) / 'mod')
            d, host, _ = self._make_daemon(root, sbx_mod.EBON_HAWK_ZONE_ID)
            d.step()

            # 1. Boarding Ramp includes Row 3 -> Galactic War Map (>Conquest)
            ramp = next(p for p in host.placeables if p['role'] == 'ebon_ramp')
            host.interactions.append(dict(clientId=7, player='Pilot', actorId=200, targetId=ramp['id'], tag=ramp['tag'], role='ebon_ramp'))
            d.step()
            ramp_spec = json.loads(__import__('base64').b64decode(host.menus_sent[-1][1]).decode('utf-8'))
            settings_page._validate_spec(ramp_spec)
            self.assertIn('3. Galactic War Map (>Conquest)', ramp_spec['rows'])
            host.chat_lines.append('Pilot: !_menu 2')
            d.step()
            warmap_spec = json.loads(__import__('base64').b64decode(host.menus_sent[-1][1]).decode('utf-8'))
            settings_page._validate_spec(warmap_spec)
            self.assertIn('GALAXY WAR MAP', warmap_spec['title'])

            # 2. Cockpit Galaxy Map Page 3 (K1) exposes Row 4 -> Galactic War Map
            d._open_galaxy_map_menu(7, 'Pilot', host.clients[0], host.clients, page=3)
            gmap_p3 = json.loads(__import__('base64').b64decode(host.menus_sent[-1][1]).decode('utf-8'))
            settings_page._validate_spec(gmap_p3)
            self.assertIn('4. Galactic War Map (>Conquest)', gmap_p3['rows'])
            host.chat_lines.append('Pilot: !_menu 3')
            d.step()
            warmap_from_cockpit = json.loads(__import__('base64').b64decode(host.menus_sent[-1][1]).decode('utf-8'))
            self.assertIn('GALAXY WAR MAP', warmap_from_cockpit['title'])

    def test_boarding_ebon_hawk_from_taris_persists_ship_planet_even_with_stale_disk_record(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = _make_fake_mod_root(Path(tmp) / 'mod')
            d, host, transfers = self._make_daemon(root, 'tar_m02aa')
            d.step()
            pr = d._ensure_player('Pilot', mark_dirty=True)
            pr['ship_planet'] = 'manm26aa'
            d._save_players()
            ok = d._travel_to_zone('Pilot', sbx_mod.EBON_HAWK_ZONE_ID, guest_entry=host.clients[0])
            self.assertTrue(ok)
            self.assertEqual(transfers[-1], ('tar_m02aa', sbx_mod.EBON_HAWK_ZONE_ID))
            reloaded = d._load_players()['Pilot']
            self.assertEqual(reloaded['ship_planet'], 'tar_m02aa')


if __name__ == '__main__':
    unittest.main()
