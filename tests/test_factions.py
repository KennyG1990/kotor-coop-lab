"""Unit & integration tests for Galaxy Factions, Gangs, HQ NPCs, Reputation, Hidden Quests & Engine Perks."""
import json
from pathlib import Path
import struct
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'tests'))

from kotor_player2 import factions as fac_mod, sandbox as sbx_mod, sandbox_server as sbx_srv  # noqa: E402
from test_launcher_server import _make_fake_mod_root  # noqa: E402
from test_sandbox_server import FakeDedicatedHost  # noqa: E402


def _installed_uti_set(chitin_key: Path) -> set:
    data = chitin_key.read_bytes()
    _, key_cnt, _, key_off = struct.unpack_from('<IIII', data, 8)
    utis = set()
    for i in range(key_cnt):
        base = key_off + i * 22
        rtype = struct.unpack_from('<H', data, base + 16)[0]
        if rtype == 2025:
            utis.add(data[base:base + 16].split(b'\x00', 1)[0].decode('latin1').lower())
    return utis


class FactionCatalogAndIntegrityTests(unittest.TestCase):
    def test_all_twelve_factions_have_valid_zones_npcs_perks_and_blueprints(self):
        self.assertEqual(len(fac_mod.FACTIONS), 12)
        self.assertIn('mandalorians', fac_mod.FACTION_BY_ID)
        self.assertIn('hunters_lodge', fac_mod.FACTION_BY_ID)
        self.assertEqual(fac_mod.FACTION_BY_ID['mandalorians'].hq_zone, 'liv_m99aa')
        self.assertEqual(fac_mod.resolve_faction('bounty_hunters').faction_id, 'hunters_lodge')
        seen_ids = set()
        seen_hqs = set()
        for f in fac_mod.FACTIONS:
            self.assertNotIn(f.faction_id, seen_ids)
            seen_ids.add(f.faction_id)
            self.assertNotIn(f.hq_zone, seen_hqs)
            seen_hqs.add(f.hq_zone)
            self.assertIn(f.hq_zone, sbx_mod.ZONE_BY_ID)
            self.assertGreaterEqual(len(f.npcs), 3)
            roles = {npc.role for npc in f.npcs}
            self.assertTrue({'leader', 'officer', 'secret'}.issubset(roles))
            for npc in f.npcs:
                self.assertIn(npc.class_key, sbx_mod.CLASS_BY_KEY)
            self.assertGreaterEqual(len(f.rank_perks), 3)
            self.assertTrue(f.hidden_quest.reward_items)

        # Verify against real retail install if present on workspace
        chitin = ROOT / 'test-install' / 'chitin.key'
        mods_dir = ROOT / 'test-install' / 'modules'
        if chitin.is_file() and mods_dir.is_dir():
            utis = _installed_uti_set(chitin)
            for f in fac_mod.FACTIONS:
                self.assertTrue((mods_dir / f'{f.hq_zone}.rim').is_file(), f'missing rim {f.hq_zone}')
                for tpl in f.hidden_quest.reward_items:
                    self.assertIn(tpl.lower(), utis, f'missing hidden reward UTI {tpl}')
                for p in f.rank_perks:
                    for tpl in p.items:
                        self.assertIn(tpl.lower(), utis, f'missing rank perk UTI {tpl}')


class FactionDaemonWorkflowTests(unittest.TestCase):
    def test_hq_command_structure_spawns_per_faction_and_routes_npc_talks(self):
        for zone_id, expected_leader in (
            ('danm13', 'Master Vandar Tokare'),
            ('korr_m35aa', 'Master Uthar Wynn'),
            ('tar_m11aa', 'Gadon Thek'),
            ('tar_m10aa', 'Brejik'),
            ('tat_m20aa', 'Tusken Chieftain'),
            ('manm26ab', 'Hulas'),
            ('liv_m99aa', 'Field Marshal Cassus'),
        ):
            with tempfile.TemporaryDirectory() as tmp:
                root = _make_fake_mod_root(Path(tmp) / 'mod')
                cfg = sbx_srv.SandboxServerConfig(zone_id=zone_id, bot_count=0).clean()
                host = FakeDedicatedHost(module=zone_id)
                router = sbx_srv.SandboxAiRouter(root, cfg, explicit_key='')
                daemon = sbx_srv.SandboxServerDaemon(root, host, root / 'srv', cfg, ai_router=router, seed=9)
                summary = daemon.initialize_world()
                self.assertIsNone(summary['boss'])  # HQs skip giant outdoor World Bosses
                names = {rec['name'] for rec in daemon.hub_legends.values()}
                self.assertIn(expected_leader, names)
                for leg in host.legends:
                    # HQ NPCs must be pacified to Faction::Neutral (5)
                    self.assertIn(f"coopsandbox set_faction {leg['id']} 5", host.commands)

    def test_gang_join_rival_conflict_leave_quests_perks_and_hidden_quest(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = _make_fake_mod_root(Path(tmp) / 'mod')
            cfg = sbx_srv.SandboxServerConfig(zone_id='tar_m11aa', bot_count=0).clean()
            host = FakeDedicatedHost(module='tar_m11aa')
            router = sbx_srv.SandboxAiRouter(root, cfg, explicit_key='')
            daemon = sbx_srv.SandboxServerDaemon(root, host, root / 'srv', cfg, ai_router=router, seed=13)
            daemon.initialize_world()
            daemon.step()

            # Negative check: Hidden Quest blocked before joining / below 200 rep
            host.chat_lines.append('Kael: !hidden hidden_beks')
            daemon.step()
            self.assertEqual(daemon.hidden_spawns, {})
            self.assertTrue(any('join Hidden Beks' in e for e in daemon.events))

            # Join Hidden Beks -> Rank 1 + Toughness (84) via atomic coopsandbox perk
            host.chat_lines.append('Kael: !join beks')
            daemon.step()
            prec = daemon.players['Kael']
            self.assertIn('hidden_beks', prec['affiliations'])
            self.assertEqual(prec['reputation']['hidden_beks'], 100)
            self.assertIn('hidden_beks:1', prec['unlocked_perks'])
            self.assertTrue(any(84 in p['feats'] for p in host.perks))

            # Negative check: Rival conflict prevents joining Black Vulkars while in Hidden Beks
            host.chat_lines.append('Kael: !join vulkars')
            daemon.step()
            self.assertNotIn('black_vulkars', prec['affiliations'])
            self.assertTrue(any('RIVAL CONFLICT' in e for e in daemon.events))

            # Negative check: Hidden Quest still blocked at 100 < 200 rep
            host.chat_lines.append('Kael: !hidden')
            daemon.step()
            self.assertEqual(daemon.hidden_spawns, {})
            self.assertTrue(any('HIDDEN LOCKED' in e for e in daemon.events))

            # Click Officer Zaerdra to take dynamic Bek quest, kill camp mobs, turn in via !quest
            zaerdra_leg = next(l for l in host.legends if 'Zaerdra' in l['name'])
            zaerdra_leg['talkRequests'] = 1
            daemon.step()
            fq = prec['active_faction_quest']
            self.assertIsNotNone(fq)
            self.assertEqual(fq['faction_id'], 'hidden_beks')
            fq['progress'] = fq['target']
            host.chat_lines.append('Kael: !quest')
            daemon.step()
            self.assertEqual(prec['reputation']['hidden_beks'], 225)
            # Passive XP/credit bonuses active
            bonuses = fac_mod.passive_bonuses_for_player(prec)
            self.assertGreater(bonuses['xp_mult'], 1.0)

            # Unlock & complete Hidden Quest at rep 225 >= 200 -> 425 rep, Rank 2 perk, hidden items!
            host.chat_lines.append('Kael: !hidden')
            daemon.step()
            self.assertIn('Kael', daemon.hidden_spawns)
            hs_id = daemon.hidden_spawns['Kael']['champion_id']
            # Mark champion dead in host snapshot
            for sp in host.spawned:
                if sp['id'] == hs_id:
                    sp['dead'] = True
            daemon.step()
            self.assertIn('hidden_beks', prec['hidden_completed'])
            self.assertEqual(prec['reputation']['hidden_beks'], 425)
            self.assertIn('hidden_beks:hidden', prec['unlocked_perks'])
            self.assertIn('hidden_beks:2', prec['unlocked_perks'])
            granted = set(host.granted_by_who.get('7', []))
            self.assertTrue({'g_a_class5002', 'g_w_blstrpstl005', 'g_i_belt004'}.issubset(granted))
            self.assertTrue(any(113 in p['feats'] for p in host.perks))

            # Leave Hidden Beks -> rep drops & Black Vulkars join now succeeds
            host.chat_lines.append('Kael: !leave hidden_beks')
            daemon.step()
            self.assertNotIn('hidden_beks', prec['affiliations'])
            self.assertEqual(prec['reputation']['hidden_beks'], 325)
            host.chat_lines.append('Kael: !join black_vulkars')
            daemon.step()
            self.assertIn('black_vulkars', prec['affiliations'])
            self.assertTrue(any(28 in p['feats'] for p in host.perks))

    def test_jedi_and_sith_level8_gate_and_persisted_trial_perks(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = _make_fake_mod_root(Path(tmp) / 'mod')
            srv_dir = root / 'srv'
            cfg = sbx_srv.SandboxServerConfig(zone_id='danm13', bot_count=0, jedi_unlock_level=8).clean()
            host = FakeDedicatedHost(module='danm13')
            router = sbx_srv.SandboxAiRouter(root, cfg, explicit_key='')
            daemon = sbx_srv.SandboxServerDaemon(root, host, srv_dir, cfg, ai_router=router, seed=4)
            daemon.initialize_world()
            daemon.step()

            # Negative check: Lv 1 rejected from !join jedi_order
            host.chat_lines.append('Kael: !join jedi_order')
            daemon.step()
            self.assertNotIn('jedi_order', daemon.players['Kael']['affiliations'])
            self.assertEqual(daemon.trials, {})

            # Grant Lv 8 XP & initiate Jedi Trial -> kill champion -> coopsandbox perk + Padawan
            host.clients[0]['guest']['level'] = 8
            host.chat_lines.append('Kael: !join jedi')
            daemon.step()
            self.assertIn('Kael', daemon.trials)
            champ_id = daemon.trials['Kael']['champion_id']
            for sp in host.spawned:
                if sp['id'] == champ_id:
                    sp['dead'] = True
            daemon.step()
            prec = daemon.players['Kael']
            self.assertIn('jedi_order', prec['affiliations'])
            self.assertEqual(prec['reputation']['jedi_order'], 100)
            self.assertEqual(prec['faction_ranks']['jedi_order'], 'Padawan')
            self.assertTrue(any(116 in p['feats'] and 23 in p['spells'] and p['fp_bonus'] == 60 for p in host.perks))

            # Cross-shard persistence reload check
            host2 = FakeDedicatedHost(module='korr_m35aa')
            cfg2 = sbx_srv.SandboxServerConfig(zone_id='korr_m35aa', bot_count=0, jedi_unlock_level=8).clean()
            daemon2 = sbx_srv.SandboxServerDaemon(root, host2, srv_dir, cfg2, ai_router=router, seed=4)
            daemon2.initialize_world()
            reloaded = daemon2._ensure_player('Kael')
            self.assertIn('jedi_order', reloaded['affiliations'])
            self.assertEqual(reloaded['reputation']['jedi_order'], 100)


class FactionAdversarialTests(unittest.TestCase):
    def test_resolve_faction_rejects_short_substrings(self):
        for bad in ('', 'e', 'a', 'je', 'si', '  x  '):
            self.assertIsNone(fac_mod.resolve_faction(bad), f'Expected None for {bad!r}')
        self.assertEqual(fac_mod.resolve_faction('jedi').faction_id, 'jedi_order')
        self.assertEqual(fac_mod.resolve_faction('sith').faction_id, 'sith_academy')
        self.assertEqual(fac_mod.resolve_faction('hidden beks').faction_id, 'hidden_beks')
        self.assertEqual(fac_mod.resolve_faction('exchange').faction_id, 'the_exchange')

    def test_jedi_and_sith_enforce_rival_conflicts(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = _make_fake_mod_root(Path(tmp) / 'mod')
            cfg = sbx_srv.SandboxServerConfig(zone_id='danm14aa', bot_count=0, jedi_unlock_level=8).clean()
            host = FakeDedicatedHost(module='danm14aa')
            host.clients = [
                dict(id=7, name='Aria', guest=dict(id=200, name='Aria', level=8, xp=30000, credits=200, hp=90, position=[12.0, 12.0, 0.0], classes=[{'clazz': 0, 'level': 8}])),
            ]
            daemon = sbx_srv.SandboxServerDaemon(
                root, host, root / 'srv', cfg,
                ai_router=sbx_srv.SandboxAiRouter(root, cfg, explicit_key=''), seed=5,
            )
            daemon.initialize_world()
            daemon.step()

            # Swear into The Exchange first (rival of Jedi Order)
            host.chat_lines.append('Aria: !join exchange')
            daemon.step()
            self.assertIn('the_exchange', daemon.players['Aria']['affiliations'])

            # Attempting !jedi or direct trial request MUST be blocked cleanly
            host.chat_lines.append('Aria: !jedi')
            daemon.step()
            self.assertNotIn('Aria', daemon.trials)
            self.assertNotIn('jedi_order', daemon.players['Aria']['affiliations'])
            self.assertTrue(any('[RIVAL CONFLICT]' in line for line in daemon.events))

            # Direct _handle_trial_request also refuses rival conflict
            res = daemon._handle_trial_request(host.clients[0], 'jedi')
            self.assertFalse(res.get('accepted', True))
            self.assertEqual(res.get('reason'), 'rival_conflict')

    def test_mandalorians_hq_cleanup_title_composition_and_force_lockout(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = _make_fake_mod_root(Path(tmp) / 'mod')
            cfg = sbx_srv.SandboxServerConfig(zone_id='liv_m99aa', bot_count=0, jedi_unlock_level=8).clean()
            host = FakeDedicatedHost(module='liv_m99aa')
            host.clients = [
                dict(id=7, name='Cander', guest=dict(id=200, name='Cander', level=8, xp=28000, credits=200, hp=90, position=[7.12, -2.11, 8.60], classes=[{'clazz': 0, 'level': 8}])),
            ]
            daemon = sbx_srv.SandboxServerDaemon(
                root, host, root / 'srv', cfg,
                ai_router=sbx_srv.SandboxAiRouter(root, cfg, explicit_key=''), seed=5,
            )
            daemon.initialize_world()
            self.assertTrue(any('coopsandbox open_doors' in c for c in host.commands))
            self.assertTrue(any('Field Marshal Cassus' == r['name'] for r in daemon.hub_legends.values()))

            joined = daemon._join_faction(host.clients[0], 'mandalorians')
            self.assertTrue(joined['joined'])
            self.assertEqual(joined['title'], 'Mandalorian Soldier')

            # Force-awakened player is blocked from joining Mandalorian Clans
            host.clients.append(
                dict(id=8, name='Vrook', guest=dict(id=201, name='Vrook', level=8, xp=28000, credits=200, hp=90, position=[8.0, -2.0, 8.60], classes=[{'clazz': 3, 'level': 8}])),
            )
            daemon.players['Vrook'] = daemon._ensure_player('Vrook')
            daemon.players['Vrook']['awakened'] = True
            blocked = daemon._join_faction(host.clients[1], 'mandalorians')
            self.assertFalse(blocked['joined'])
            self.assertEqual(blocked['reason'], 'force_locked_out')


if __name__ == '__main__':
    unittest.main()
