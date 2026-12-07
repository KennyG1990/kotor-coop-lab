"""Tests for DIEGETIC-1 zero-player-!command enforcement, admin gating, and Ebon Hawk War Map UI."""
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
    def _make_daemon(self, root: Path, zone_id: str = 'tar_m02aa', *, allow_chat: bool | None = None, admins=()):
        kwargs = dict(zone_id=zone_id, bot_count=0, admin_players=list(admins))
        if allow_chat is not None:
            kwargs['allow_player_chat_commands'] = allow_chat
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

    def test_default_production_blocks_player_chat_commands_and_enforces_admin_only(self):
        cfg_default = sbx_srv.SandboxServerConfig().clean()
        self.assertFalse(cfg_default.allow_player_chat_commands)
        self.assertEqual(cfg_default.admin_players, [])

        with tempfile.TemporaryDirectory() as tmp:
            root = _make_fake_mod_root(Path(tmp) / 'mod')
            d, host, transfers = self._make_daemon(root, 'tar_m02aa', admins=['SysAdmin'])
            d.step()
            hour_before = float(d.world_hour)

            blocked_cmds = (
                '!travel korr_m33aa',
                '!zones',
                '!shop',
                '!buy medpac 1',
                '!sell medpac 1',
                '!bank',
                '!craft',
                '!conquest push',
                '!warmap ui',
                '!join hidden_beks',
                '!jedi',
                '!sith',
                '!unstuck',
                '!settime 22',
                '!spawn hub_plaza',
            )
            for cmd in blocked_cmds:
                host.chat_lines.append(f'Pilot: {cmd}')
            d.step()

            self.assertEqual(transfers, [])
            self.assertEqual(d.players['Pilot'].get('affiliations', []), [])
            self.assertAlmostEqual(float(d.world_hour), hour_before, places=4)
            self.assertTrue(any('Ebon Hawk' in ev for ev in d.events))
            self.assertTrue(any('Admins / RCON' in ev for ev in d.events))

            # Admin can run gated admin command; internal !_menu still works cleanly
            host.chat_lines.append('SysAdmin: !settime 22')
            called = []
            d._pending_menus[7] = [lambda: called.append('menu_ok')]
            host.chat_lines.append('Pilot: !_menu 0')
            d.step()
            self.assertAlmostEqual(float(d.world_hour), 22.0, places=1)
            self.assertEqual(called, ['menu_ok'])

    def test_admin_commands_remain_blocked_for_players_even_if_legacy_chat_enabled(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = _make_fake_mod_root(Path(tmp) / 'mod')
            d, host, _ = self._make_daemon(root, 'tar_m02aa', allow_chat=True, admins=['SysAdmin'])
            d.step()
            hour_before = float(d.world_hour)
            host.chat_lines.append('Pilot: !settime 3')
            host.chat_lines.append('Pilot: !spawn hub_plaza')
            d.step()
            self.assertAlmostEqual(float(d.world_hour), hour_before, places=4)
            self.assertEqual(sum(1 for e in d.events if 'restricted to Server Admins / RCON' in e), 2)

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
