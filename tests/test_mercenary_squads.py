from __future__ import annotations

import base64
import json
from pathlib import Path
import tempfile
import unittest

from kotor_player2 import (
    factions as factions_mod,
    mmo_comlink as comlink_mod,
    mmo_mercenaries as merc_mod,
    sandbox_server as srv_mod,
    settings_page,
)


ROOT = Path(__file__).resolve().parents[1]


class _MercFakeHost:
    def __init__(self):
        self.commands: list[str] = []
        self.say_to_log: list[tuple[str, str]] = []
        self.clients: list[dict] = []
        self.wallets: dict[int, int] = {}
        self.hp_by_id: dict[int, int] = {}
        self.nearby: list[dict] = []
        self.next_spawn_id = 9001

    def add_player(self, name: str, cid: int, *, gid: int, credits: int = 2000, hp: int = 80, maxhp: int = 120, pos=(10.0, 10.0, 0.0)):
        self.wallets[cid] = int(credits)
        self.hp_by_id[gid] = int(hp)
        self.clients.append({
            'id': cid,
            'name': name,
            'guest': {
                'id': gid,
                'name': name,
                'level': 6,
                'xp': 15000,
                'hp': hp,
                'maxHp': maxhp,
                'credits': credits,
                'position': list(pos),
            },
        })

    def cmd(self, text: str) -> dict:
        s = str(text)
        self.commands.append(s)
        if s.startswith('coopsandbox spawn '):
            mid = self.next_spawn_id
            self.next_spawn_id += 1
            parts = s.split()
            x, y, z = float(parts[3]), float(parts[4]), float(parts[5])
            hpv = int(parts[7]) if len(parts) > 7 else 150
            self.hp_by_id[mid] = hpv
            self.nearby.append({'id': mid, 'type': 'creature', 'dead': False, 'hp': hpv, 'maxhp': hpv, 'pos': [x, y, z], 'hostile': False, 'faction': 2})
            return {'ok': True, 'output': [json.dumps({'ok': True, 'id': mid, 'x': x, 'y': y, 'z': z})]}
        if s.startswith('coopsandbox inventory '):
            tok = int(s.split()[2])
            return {'ok': True, 'output': [json.dumps({'ok': True, 'credits': self.wallets.get(tok, 0), 'items': []})]}
        if s.startswith('coopsandbox grant '):
            parts = s.split()
            tok = int(parts[2])
            cr_d = int(parts[4])
            self.wallets[tok] = max(0, self.wallets.get(tok, 0) + cr_d)
            for c in self.clients:
                if c['id'] == tok:
                    c['guest']['credits'] = self.wallets[tok]
            return {'ok': True, 'output': [json.dumps({'ok': True, 'credits': self.wallets[tok]})]}
        if s.startswith('coopsandbox sethp '):
            parts = s.split()
            oid, hpv = int(parts[2]), int(parts[3])
            self.hp_by_id[oid] = hpv
            for c in self.clients:
                if c['guest']['id'] == oid:
                    c['guest']['hp'] = hpv
            return {'ok': True, 'output': [json.dumps({'ok': True, 'id': oid, 'hp': hpv})]}
        if s.startswith('coopsandbox remove_object '):
            oid = int(s.split()[2])
            self.nearby = [o for o in self.nearby if int(o.get('id') or 0) != oid]
            return {'ok': True, 'output': [json.dumps({'ok': True})]}
        if s.startswith('coopsandbox say_to '):
            rest = s[len('coopsandbox say_to '):]
            tref, _, body = rest.partition(' ')
            self.say_to_log.append((tref, body))
            return {'ok': True, 'output': [json.dumps({'ok': True})]}
        if s.startswith('coopsandbox '):
            return {'ok': True, 'output': [json.dumps({'ok': True})]}
        return {'ok': True}

    def state(self, what: str) -> dict:
        if what == 'netstatus':
            return {'clients': list(self.clients)}
        if str(what).startswith('dumpstate'):
            return {'leader': 1, 'player': 1, 'paused': False, 'conversation': None, 'movie': None, 'nearby': list(self.nearby)}
        return {}


class MercenarySquadTests(unittest.TestCase):
    def _make_daemon(self, tmpdir: Path, *, seed: int = 19):
        host = _MercFakeHost()
        host.add_player('Carth', 1, gid=501, credits=5000, hp=40, maxhp=120, pos=(10.0, 10.0, 0.0))
        host.add_player('Bastila', 2, gid=502, credits=2500, hp=100, maxhp=120, pos=(12.0, 10.0, 0.0))
        cfg = srv_mod.SandboxServerConfig(
            zone_id='tar_m03aa',
            server_name='MercTest',
            galaxy_mode='k1',
            allow_player_chat_commands=True,
        )
        daemon = srv_mod.SandboxServerDaemon(ROOT, host, tmpdir, cfg, seed=seed)
        say_log: list[str] = []
        daemon._say = lambda msg: say_log.append(msg)
        return host, daemon, say_log

    def test_four_slot_human_priority_auto_eviction_and_clean_dismiss(self) -> None:
        self.assertEqual(merc_mod.max_mercs_for_group(1), 3)
        self.assertEqual(merc_mod.max_mercs_for_group(2), 2)
        self.assertEqual(merc_mod.max_mercs_for_group(3), 1)
        self.assertEqual(merc_mod.max_mercs_for_group(4), 0)
        self.assertEqual(merc_mod.max_mercs_for_group(6), 0)

        with tempfile.TemporaryDirectory() as td:
            host, daemon, say_log = self._make_daemon(Path(td))
            g_carth = host.clients[0]
            g_bast = host.clients[1]

            # Solo hires 3 mercs cleanly (1 + 3 = 4 slots)
            self.assertTrue(daemon.merc_mgr.hire_merc(daemon, g_carth, 'Carth', 'tank', now=100.0)[0])
            self.assertTrue(daemon.merc_mgr.hire_merc(daemon, g_carth, 'Carth', 'healer', now=101.0)[0])
            self.assertTrue(daemon.merc_mgr.hire_merc(daemon, g_carth, 'Carth', 'ranged', now=102.0)[0])
            self.assertEqual(len(daemon.merc_mgr.mercs_for_owner('Carth')), 3)

            # Negative: 4th merc exceeds 4-slot cap and is rejected cleanly without charging credits
            cr_before = host.wallets[1]
            ok4, msg4, _ = daemon.merc_mgr.hire_merc(daemon, g_carth, 'Carth', 'melee', now=103.0)
            self.assertFalse(ok4)
            self.assertIn('4-slot cap', msg4)
            self.assertEqual(host.wallets[1], cr_before)

            # Second human joins party -> newest merc ('ranged') automatically evicted to keep 2 + 2 = 4!
            daemon._handle_party_command('Carth', g_carth, 'invite Bastila', host.clients)
            daemon._handle_party_command('Bastila', g_bast, 'accept', host.clients)
            remaining = [m['key'] for m in daemon.merc_mgr.mercs_for_owner('Carth')]
            self.assertEqual(remaining, ['tank', 'healer'])
            self.assertTrue(any('stepped down' in s for s in say_log))

            # Evict player disconnects -> all remaining mercs despawn cleanly
            daemon._evict_player('Carth', transferring=False)
            self.assertEqual(len(daemon.merc_mgr.mercs_for_owner('Carth')), 0)
            remove_cmds = [c for c in host.commands if c.startswith('coopsandbox remove_object ')]
            self.assertGreaterEqual(len(remove_cmds), 3)

    def test_faction_gating_rival_rejection_and_insufficient_credits(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            host, daemon, _ = self._make_daemon(Path(td))
            g_carth = host.clients[0]

            # Unranked player cannot hire Sith Acolyte (requires 100 rep)
            ok, msg, _ = daemon.merc_mgr.hire_merc(daemon, g_carth, 'Carth', 'sith_acolyte', now=10.0)
            self.assertFalse(ok)
            self.assertIn('100+', msg)

            # Joining Jedi Order blocks Sith Acolyte via FACTION-1 rival lock even with rep
            prec = daemon._ensure_player('Carth')
            prec['affiliations'] = ['jedi_order']
            prec['reputation'] = {'sith_academy': 150, 'jedi_order': 150}
            ok_rival, msg_rival, _ = daemon.merc_mgr.hire_merc(daemon, g_carth, 'Carth', 'sith_acolyte', now=11.0)
            self.assertFalse(ok_rival)
            self.assertIn('rival', msg_rival.lower())

            # Allied Jedi Sentinel succeeds cleanly
            ok_jedi, _, rec_jedi = daemon.merc_mgr.hire_merc(daemon, g_carth, 'Carth', 'jedi_sentinel', now=12.0)
            self.assertTrue(ok_jedi)
            self.assertIsNotNone(rec_jedi)

            # Broke player cannot hire cantina merc
            host.wallets[2] = 50
            host.clients[1]['guest']['credits'] = 50
            ok_broke, msg_broke, _ = daemon.merc_mgr.hire_merc(daemon, host.clients[1], 'Bastila', 'tank', now=13.0)
            self.assertFalse(ok_broke)
            self.assertIn('300 cr', msg_broke)

    def test_zero_joule_healer_pulse_combat_assist_upkeep_and_comlink_spec(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            host, daemon, _ = self._make_daemon(Path(td))
            daemon.merc_mgr.upkeep_interval_sec = 30.0
            g_carth = host.clients[0]

            ok_h, _, rec_h = daemon.merc_mgr.hire_merc(daemon, g_carth, 'Carth', 'healer', now=100.0)
            self.assertTrue(ok_h)
            mid = rec_h['id']

            # Add nearby hostile enemy -> merc engages + healer pulse restores Carth HP from 40 -> 64
            host.nearby.append({'id': 8801, 'type': 'creature', 'dead': False, 'hp': 100, 'maxhp': 100, 'pos': [15.0, 10.0, 0.0], 'hostile': True, 'faction': 1})
            by_id = {o['id']: o for o in host.nearby}
            by_id[501] = {'id': 501, 'type': 'creature', 'dead': False, 'hp': 40, 'maxhp': 120, 'pos': [10.0, 10.0, 0.0]}
            daemon.merc_mgr.step(daemon, host.clients, by_id, now=105.0)

            self.assertGreater(host.hp_by_id[501], 40)
            self.assertTrue(any(f'attack 8801 @{mid}' in c for c in host.commands))
            self.assertTrue(any('sethp 501 ' in c for c in host.commands))

            # Comlink Mercenary Squad menu validates ModMenuModel hard limits
            self.assertTrue(comlink_mod.open_mercenary_menu(daemon, 1, 'Carth', g_carth, page=0))
            menu_cmd = next(c for c in reversed(host.commands) if c.startswith('coopsandbox send_menu '))
            spec_raw = json.loads(base64.b64decode(menu_cmd.split()[-1]).decode('utf-8'))
            settings_page._validate_spec(spec_raw)

            # Upkeep drains wallet -> expired upkeep dismisses merc cleanly
            host.wallets[1] = 10
            daemon.merc_mgr.step(daemon, host.clients, by_id, now=135.0)
            self.assertEqual(len(daemon.merc_mgr.mercs_for_owner('Carth')), 0)


if __name__ == '__main__':
    unittest.main()
