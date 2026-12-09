"""Unit & integration tests for ARENA-1 (Combat Practice & Boss Duel Holodeck Terminal)."""
from __future__ import annotations

import base64
import json
from pathlib import Path
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'tests'))

from kotor_player2 import (  # noqa: E402
    mmo_comlink as comlink_mod,
    mmo_raids as raids_mod,
    sandbox_server as sbx_srv,
    settings_page,
)
from test_sandbox_server import FakeDedicatedHost  # noqa: E402


class _ArenaFakeHost(FakeDedicatedHost):
    """FakeDedicatedHost extended with Holodeck C++ ops (`coopduel`, `set_practice`, `combat_stats`, HUD batch)."""

    def __init__(self, module='danm13'):
        super().__init__(module=module)
        self.practice_actors: dict[int, bool] = {}
        self.duel_pairs: set[tuple[int, int]] = set()
        self.combat_stats: dict[int, dict[str, int]] = {}
        self.telegraphs: dict[str, dict] = {}
        self.durability_ops: list[tuple[str, str, int]] = []
        self.hud_by_cid: dict[int, dict] = {}
        self.clients[0]['guest']['maxhp'] = 200
        self.clients[0]['guest']['hp'] = 200
        self.clients[0]['guest']['position'] = [10.0, 10.0, 0.0]

    def cmd(self, command):
        parts = command.split()
        verb = parts[0] if parts else ''
        if verb == 'warp' and len(parts) >= 2:
            self.commands.append(command)
            self.module = parts[1].strip().lower()
            self.spawned.clear()
            self.placeables.clear()
            return dict(ok=True, output=[])
        if verb == 'coopduel' and len(parts) >= 2:
            self.commands.append(command)
            sub = parts[1].lower()
            if sub == 'start' and len(parts) >= 4:
                a, b = int(parts[2]), int(parts[3])
                self.duel_pairs.add((min(a, b), max(a, b)))
            elif sub == 'end':
                if len(parts) >= 4:
                    a, b = int(parts[2]), int(parts[3])
                    self.duel_pairs.discard((min(a, b), max(a, b)))
                else:
                    self.duel_pairs.clear()
            return dict(ok=True, output=[json.dumps(dict(ok=True, count=len(self.duel_pairs)))])
        if verb == 'coopsandbox' and len(parts) >= 2:
            op = parts[1].lower()
            if op == 'set_practice' and len(parts) >= 4:
                self.commands.append(command)
                oid = int(parts[2])
                on = int(parts[3]) == 1
                self.practice_actors[oid] = on
                return dict(ok=True, output=[json.dumps(dict(ok=True, id=oid, practice=on))])
            if op == 'combat_stats' and len(parts) >= 3:
                self.commands.append(command)
                oid = int(parts[2])
                cur = dict(self.combat_stats.get(oid) or dict(
                    damage_dealt=0, damage_taken=0, hits_landed=0, crits_landed=0,
                    shots_deflected=0, attacks_parried=0, bolts_redirected=0,
                ))
                if len(parts) >= 4 and parts[3] == 'reset':
                    self.combat_stats[oid] = {k: 0 for k in cur}
                return dict(ok=True, output=[json.dumps(dict(ok=True, id=oid, **cur))])
            if op == 'telegraph' and len(parts) >= 12:
                self.commands.append(command)
                tid = parts[2]
                self.telegraphs[tid] = dict(
                    id=tid, shape=parts[3], x=float(parts[4]), y=float(parts[5]), z=float(parts[6]),
                    radius=float(parts[7]), facing_deg=float(parts[8]), arc_deg=float(parts[9]),
                )
                return dict(ok=True, output=[json.dumps(dict(ok=True, id=tid))])
            if op == 'telegraph_clear' and len(parts) >= 3:
                self.commands.append(command)
                tid = parts[2]
                if tid == 'all':
                    self.telegraphs.clear()
                else:
                    self.telegraphs.pop(tid, None)
                return dict(ok=True, output=[json.dumps(dict(ok=True, cleared=tid))])
            if op == 'item_durability' and len(parts) >= 6:
                self.commands.append(command)
                self.durability_ops.append((parts[2], parts[3], int(parts[5])))
                return dict(ok=True, output=[json.dumps(dict(ok=True, modified=1))])
            if op == 'mmo_hud_to' and len(parts) >= 4:
                self.commands.append(command)
                cid = int(parts[2])
                payload = json.loads(base64.b64decode(parts[3]).decode('utf-8'))
                self.hud_by_cid[cid] = payload
                self.hud_updates.append(parts[3])
                return dict(ok=True, output=[json.dumps(dict(ok=True, cid=cid))])
            if op == 'mmo_hud_batch' and len(parts) >= 3:
                self.commands.append(command)
                items = json.loads(base64.b64decode(parts[2]).decode('utf-8'))
                sent = 0
                for cid_raw, b64 in items:
                    cid = int(cid_raw)
                    self.hud_by_cid[cid] = json.loads(base64.b64decode(b64).decode('utf-8'))
                    self.hud_updates.append(b64)
                    sent += 1
                return dict(ok=True, output=[json.dumps(dict(ok=True, sent=sent))])
            if op == 'damage' and len(parts) >= 4:
                cid = int(parts[2])
                amt = int(parts[3])
                c = next((cl for cl in self.clients if int((cl.get('guest') or {}).get('id') or 0) == cid), None)
                if c:
                    self.commands.append(command)
                    floor_hp = 1 if any(cid in p for p in self.duel_pairs) else 0
                    c['guest']['hp'] = max(floor_hp, int(c['guest'].get('hp') or 0) - amt)
                    return dict(ok=True, output=[json.dumps(dict(ok=True, id=cid, hp=c['guest']['hp']))])
            if op == 'sethp' and len(parts) >= 4:
                cid = int(parts[2])
                hpv = int(parts[3])
                c = next((cl for cl in self.clients if int((cl.get('guest') or {}).get('id') or 0) == cid), None)
                if c:
                    self.commands.append(command)
                    mhp = max(1, int(c['guest'].get('maxhp') or 200))
                    c['guest']['hp'] = max(1, min(mhp, hpv))
                    return dict(ok=True, output=[json.dumps(dict(ok=True, id=cid, hp=c['guest']['hp'], maxhp=mhp))])
        return super().cmd(command)

    def state(self, query):
        res = super().state(query)
        if query == 'dumpstate':
            nearby = list(res.get('nearby') or ())
            existing_ids = {int(e.get('id') or 0) for e in nearby if isinstance(e, dict)}
            for c in self.clients:
                g = c.get('guest') or {}
                gid = int(g.get('id') or 0)
                if gid > 0 and gid not in existing_ids:
                    pos = list(g.get('position') or (10.0, 10.0, 0.0))
                    nearby.append(dict(
                        id=gid, type='creature', hp=int(g.get('hp') or 0),
                        maxhp=int(g.get('maxhp') or 200), dead=(int(g.get('hp') or 0) <= 0),
                        pos=pos, actions=[],
                    ))
            res['nearby'] = nearby
        return res


class ArenaHolodeckTests(unittest.TestCase):
    def _make_daemon(self, tmp: Path, zone_id: str = 'danm13', host=None):
        host = host or _ArenaFakeHost(module=zone_id)
        cfg = sbx_srv.SandboxServerConfig(zone_id=zone_id, server_name='HolodeckTest', galaxy_mode='k1')
        daemon = sbx_srv.SandboxServerDaemon(ROOT, host, tmp, cfg, seed=1)
        daemon.initialize_world()
        daemon.step()
        return daemon, host

    def test_holodeck_terminal_spawns_and_modmenu_pages_valid(self):
        for zid in ('danm13', 'tar_m02aa', 'ebo_m12aa'):
            with tempfile.TemporaryDirectory() as td:
                daemon, host = self._make_daemon(Path(td), zone_id=zid)
                self.assertIn('holodeck_term', daemon.terminals, f'{zid} missing holodeck_term')
                term_rec = daemon.terminals['holodeck_term']
                host.interactions.append(dict(
                    clientId=7, player='Kael', actorId=200,
                    targetId=term_rec['id'], tag=term_rec['tag'], role='holodeck_term',
                ))
                daemon.step()
                self.assertTrue(host.menus_sent, f'{zid} failed to open holodeck menu')
                _, b64 = host.menus_sent[-1]
                spec = json.loads(base64.b64decode(b64).decode('utf-8'))
                settings_page._validate_spec(spec)
                self.assertEqual('Combat Holodeck', spec['button'])

                # Verify page 2 & Parse sub-menu pass strict C++ ModMenuModel::parse limits
                rows = spec['rows']
                next_idx = next(i for i, r in enumerate(rows) if 'Next Opponents' in r)
                host.chat_lines.append(f'Kael: !_menu {next_idx}')
                daemon.step()
                spec_p2 = json.loads(base64.b64decode(host.menus_sent[-1][1]).decode('utf-8'))
                settings_page._validate_spec(spec_p2)
                self.assertIn('(2/', spec_p2['title'])

                parse_idx = next(i for i, r in enumerate(spec_p2['rows']) if 'Last Combat Parse' in r)
                host.chat_lines.append(f'Kael: !_menu {parse_idx}')
                daemon.step()
                spec_parse = json.loads(base64.b64decode(host.menus_sent[-1][1]).decode('utf-8'))
                settings_page._validate_spec(spec_parse)

    def test_solo_and_squad_bout_parse_force_combo_telegraph_isolation_zero_rewards(self):
        with tempfile.TemporaryDirectory() as td:
            host = _ArenaFakeHost(module='danm13')
            host.clients.append(dict(
                id=8, name='Mara',
                guest=dict(id=201, name='Mara', level=5, xp=500, credits=250, hp=200, maxhp=200, position=[10.5, 10.5, 0.0]),
            ))
            # Bystander outside party/squad standing near boss telegraph
            host.clients.append(dict(
                id=9, name='Bystander',
                guest=dict(id=202, name='Bystander', level=3, xp=100, credits=99, hp=180, maxhp=180, position=[14.8, 10.0, 0.0]),
            ))
            daemon, _ = self._make_daemon(Path(td), zone_id='danm13', host=host)
            daemon._handle_party_command('Kael', host.clients[0], 'invite Mara', host.clients)
            daemon._handle_party_command('Mara', host.clients[1], 'accept', host.clients)
            daemon.step()

            base_kael_xp = int(host.clients[0]['guest']['xp'])
            base_kael_cr = int(host.clients[0]['guest']['credits'])
            base_kael_inv = len(host.granted_by_who.get('200') or ())
            base_mara_xp = int(host.clients[1]['guest']['xp'])
            base_mara_cr = int(host.clients[1]['guest']['credits'])
            base_spawned_ids = {s['id'] for s in host.spawned}

            # Pick Darth Malak Projection via menu page 2 row 0 (malak_proj is index 3 -> page 1 idx 0)
            term = daemon.terminals['holodeck_term']
            host.interactions.append(dict(
                clientId=7, player='Kael', actorId=200,
                targetId=term['id'], tag=term['tag'], role='holodeck_term',
            ))
            daemon.step()
            host.chat_lines.append('Kael: !_menu 3')  # Next Opponents (page 2)
            daemon.step()
            host.chat_lines.append('Kael: !_menu 0')  # Darth Malak Projection
            daemon.step()

            sess = daemon.holodeck_mgr.session
            self.assertIsNotNone(sess)
            self.assertTrue(sess['practice'])
            self.assertTrue(daemon.holodeck_mgr.is_participant('Kael'))
            self.assertTrue(daemon.holodeck_mgr.is_participant('Mara'))
            self.assertFalse(daemon.holodeck_mgr.is_participant('Bystander'))
            self.assertLessEqual(len(sess['mobs']), 8)
            boss_id = next(iter(sess['mobs'].keys()))
            self.assertTrue(host.practice_actors.get(boss_id))
            self.assertIn((200, boss_id), host.duel_pairs)
            self.assertIn((201, boss_id), host.duel_pairs)
            self.assertNotIn((202, boss_id), host.duel_pairs)

            # Concurrency negative check: second bout start rejected cleanly
            ok_dup, msg_dup = daemon.holodeck_mgr.start_bout(daemon, 'Bystander', host.clients[2], 'dps_dummy', clients=host.clients)
            self.assertFalse(ok_dup)
            self.assertIn('Busy', msg_dup)

            # Active Participant-scoped HUD check: Kael sees [PRACTICE], Bystander does NOT
            kael_hud = host.hud_by_cid.get(7) or {}
            byst_hud = host.hud_by_cid.get(9) or {}
            self.assertTrue(kael_hud.get('ba'))
            self.assertIn('[PRACTICE]', kael_hud.get('bn') or '')
            self.assertFalse(byst_hud.get('ba'))

            # Force telegraph centered directly on Bystander + Kael inside radius -> Kael takes damage, Bystander takes ZERO
            host.clients[0]['guest']['position'] = [14.8, 10.0, 0.0]
            t_now = sess['started_at'] + 10.0
            daemon.holodeck_mgr._emit_telegraph(daemon, 'circle', (14.8, 10.0, 0.0), 3.0, 0.0, 360.0, 300, 'danger', 45, t_now)
            daemon.holodeck_mgr.step(daemon, host.clients, {m['id']: m for m in host.spawned}, t_now + 0.5)
            self.assertEqual(155, host.clients[0]['guest']['hp'])
            self.assertEqual(180, host.clients[2]['guest']['hp'])  # Bystander completely untouched!

            # Drop Malak < 70% to trigger Practice Force Ward, then shatter via Thermal Detonator (89) + test 2P Force Combo (0 XP/0 cr/0 counters!)
            host.cmd(f'coopsandbox sethp {boss_id} 1400')
            daemon.holodeck_mgr.step(daemon, host.clients, {m['id']: m for m in host.spawned}, t_now + 0.6)
            self.assertTrue(sess['mobs'][boss_id]['ward_active'])
            warden_hit = daemon.record_force_cast('Kael', 89, boss_id, now=t_now + 0.7, clients=host.clients)
            self.assertTrue(warden_hit)
            self.assertFalse(sess['mobs'][boss_id]['ward_active'])
            # Also exercise 2P Force Primer + Detonator (Force Whirlwind 25 -> Force Lightning/Crush/Push) with 0 XP/cr/counter leak
            self.assertFalse(daemon.record_force_cast('Mara', 25, boss_id, now=t_now + 0.8, clients=host.clients))
            self.assertEqual(0, daemon.wards_shattered)
            self.assertEqual(0, daemon.force_combos_triggered)
            self.assertEqual(base_kael_xp, host.clients[0]['guest']['xp'])
            self.assertEqual(base_kael_cr, host.clients[0]['guest']['credits'])

            # Seed C++ combat_stats telemetry, finish Malak, verify ZERO rewards/progression & full parse
            host.combat_stats[200] = dict(
                damage_dealt=1850, damage_taken=45, hits_landed=12, crits_landed=3,
                shots_deflected=4, attacks_parried=2, bolts_redirected=1,
            )
            host.cmd(f'coopsandbox sethp {boss_id} 1')
            daemon.holodeck_mgr.step(daemon, host.clients, {m['id']: m for m in host.spawned}, t_now + 2.0)

            self.assertIsNone(daemon.holodeck_mgr.session)
            self.assertNotIn(boss_id, {s['id'] for s in host.spawned})
            self.assertEqual(base_spawned_ids, {s['id'] for s in host.spawned})
            self.assertEqual(0, len(host.telegraphs))
            self.assertEqual(0, len(host.duel_pairs))

            # Negative zero-reward / zero-progression checks
            self.assertEqual(base_kael_xp, host.clients[0]['guest']['xp'])
            self.assertEqual(base_kael_cr, host.clients[0]['guest']['credits'])
            self.assertEqual(base_kael_inv, len(host.granted_by_who.get('200') or ()))
            self.assertEqual(base_mara_xp, host.clients[1]['guest']['xp'])
            self.assertEqual(base_mara_cr, host.clients[1]['guest']['credits'])
            kprec = daemon._ensure_player('Kael')
            self.assertEqual(0, int(kprec.get('boss_kills') or 0))
            self.assertEqual(0, int(kprec.get('raid_clears') or 0))

            parse = daemon.holodeck_mgr.last_parse.get('Kael')
            self.assertIsNotNone(parse)
            self.assertTrue(parse['practice'])
            self.assertEqual('Victory', parse['outcome'])
            self.assertGreaterEqual(parse['damage_dealt'], 1850)
            self.assertEqual(3, parse['crits'])
            self.assertEqual(4, parse['deflects'])
            self.assertEqual(1, parse['redirects'])
            self.assertEqual(0, parse['xp_awarded'])
            self.assertEqual(0, parse['credits_awarded'])
            self.assertEqual(0, parse['loot_awarded'])

            # Defensive guard check on raid reward helpers
            self.assertEqual({}, raids_mod.award_raid_rewards(daemon, host.clients[0], 'Kael', 'star_forge', practice=True))
            self.assertEqual({}, raids_mod.award_world_boss_rewards(daemon, host.clients[0], 'Kael', practice=True))

    def test_practice_ko_restores_100pct_at_terminal_with_zero_durability_or_credit_loss(self):
        with tempfile.TemporaryDirectory() as td:
            host = _ArenaFakeHost(module='danm13')
            daemon, _ = self._make_daemon(Path(td), zone_id='danm13', host=host)
            base_credits = int(host.clients[0]['guest']['credits'])
            ok, _ = daemon.holodeck_mgr.start_bout(daemon, 'Kael', host.clients[0], 'sith_duelist', clients=host.clients)
            self.assertTrue(ok)
            term_pos = daemon.holodeck_mgr.session['terminal_pos']

            # Simulate Kael hitting 1 HP floor inside coopduel
            host.clients[0]['guest']['hp'] = 1
            host.clients[0]['guest']['position'] = [term_pos[0] + 5.0, term_pos[1], term_pos[2]]
            daemon.step()

            # Restored cleanly to 100% HP at terminal, 0 durability wear, 0 credit loss, 0 downed evac
            self.assertIsNone(daemon.holodeck_mgr.session)
            self.assertEqual(200, host.clients[0]['guest']['hp'])
            self.assertEqual(base_credits, host.clients[0]['guest']['credits'])
            self.assertEqual([], host.durability_ops)
            self.assertEqual({}, daemon._downed_players)
            parse = daemon.holodeck_mgr.last_parse.get('Kael')
            self.assertIsNotNone(parse)
            self.assertEqual('Defeat', parse['outcome'])

    def test_mob_cap_and_cleanup_on_evict_and_warp(self):
        with tempfile.TemporaryDirectory() as td:
            host = _ArenaFakeHost(module='danm13')
            daemon, _ = self._make_daemon(Path(td), zone_id='danm13', host=host)
            base_spawned_ids = {s['id'] for s in host.spawned}

            # Every preset strictly stays <= MAX_PRACTICE_MOBS (8) per wave
            for pid, preset in raids_mod.HOLODECK_PRESET_BY_ID.items():
                for wave in preset['waves']:
                    self.assertLessEqual(len(wave), raids_mod.HolodeckPracticeManager.MAX_PRACTICE_MOBS, pid)

            # Evict / disconnect cleans up active bout & duels
            ok, _ = daemon.holodeck_mgr.start_bout(daemon, 'Kael', host.clients[0], 'mando_squad', clients=host.clients)
            self.assertTrue(ok)
            practice_ids = set(daemon.holodeck_mgr.session['mobs'].keys())
            self.assertEqual(3, len(practice_ids))
            daemon._evict_player('Kael', transferring=False)
            self.assertIsNone(daemon.holodeck_mgr.session)
            self.assertTrue(practice_ids.isdisjoint({s['id'] for s in host.spawned}))
            self.assertEqual(base_spawned_ids, {s['id'] for s in host.spawned})
            self.assertEqual(0, len(host.duel_pairs))

            # Warp cleanup also despawns active bout cleanly
            ok2, _ = daemon.holodeck_mgr.start_bout(daemon, 'Kael', host.clients[0], 'revan_proj', clients=host.clients)
            self.assertTrue(ok2)
            self.assertEqual(3, len(daemon.holodeck_mgr.session['mobs']))
            self.assertTrue(daemon._travel_to_zone('Kael', 'danm14aa', guest_entry=host.clients[0]))
            self.assertIsNone(daemon.holodeck_mgr.session)
            self.assertEqual(0, len(host.telegraphs))


if __name__ == '__main__':
    unittest.main()
