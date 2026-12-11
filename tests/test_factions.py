"""Unit & integration tests for Galaxy Factions, Gangs, HQ NPCs, Reputation, Hidden Quests & Engine Perks."""
import base64
import json
from pathlib import Path
import random
import struct
import sys
import tempfile
import threading
import time
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'tests'))

from kotor_player2 import (  # noqa: E402
    conquest as conquest_mod,
    dynamic_quests as dq_mod,
    factions as fac_mod,
    mmo_comlink as comlink_mod,
    sandbox as sbx_mod,
    sandbox_server as sbx_srv,
    settings_page,
    story_director as story_mod,
)
from test_launcher_server import _make_fake_mod_root  # noqa: E402
from test_sandbox_server import FakeDedicatedHost  # noqa: E402

factions_mod = fac_mod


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
            daemon._handle_hidden_quest(host.clients[0], 'hidden_beks')
            daemon.step()
            self.assertEqual(daemon.hidden_spawns, {})
            self.assertTrue(any('Hidden Beks' in e for e in daemon.events))

            # Negative Lore Gate check: instant `!join beks` refuses membership cleanly
            daemon._join_faction(host.clients[0], 'beks')
            daemon.step()
            prec = daemon.players['Kael']
            self.assertNotIn('hidden_beks', prec['affiliations'])
            self.assertTrue(any('[LORE GATE]' in e for e in daemon.events))

            # Positive Lore Induction via HQ Leader Gadon Thek -> kill challenger -> loot proof -> turn in!
            gadon = next(l for l in host.legends if 'Gadon' in l['name'])
            gadon['talkRequests'] = 1
            daemon.step()
            self.assertTrue(host.menus_sent)
            host.chat_lines.append('Kael: !_menu 0')
            daemon.step()
            ind_q = next(q for q in prec['active_dynamic_quests'] if q.get('faction_induction_id') == 'hidden_beks')
            qid = ind_q['qid']
            champ_id = daemon.dq_spawns[qid]['champion_id']
            for sp in host.spawned:
                if sp['id'] == champ_id:
                    sp['dead'] = True
            daemon.step()
            did = daemon.dq_spawns[qid]['drop_id']
            host.interactions.append({'clientId': 7, 'player': 'Kael', 'role': f'dq_drop_{qid}', 'targetId': did})
            daemon.step()
            gadon['talkRequests'] = 2
            daemon.step()
            host.chat_lines.append('Kael: !_menu 0')
            daemon.step()
            self.assertIn('hidden_beks', prec['affiliations'])
            self.assertEqual(prec['reputation']['hidden_beks'], 100)
            self.assertIn('hidden_beks:1', prec['unlocked_perks'])
            self.assertTrue(any(84 in p['feats'] for p in host.perks))

            # Negative check: Rival conflict prevents joining or starting Black Vulkars while in Hidden Beks
            daemon._join_faction(host.clients[0], 'vulkars')
            daemon.step()
            self.assertNotIn('black_vulkars', prec['affiliations'])
            self.assertTrue(any('RIVAL CONFLICT' in e for e in daemon.events))
            blk_vulkar = daemon._start_faction_induction(host.clients[0], 'black_vulkars')
            self.assertEqual(blk_vulkar.get('reason'), 'rival_conflict')

            # Negative check: Hidden Quest still blocked at 100 < 200 rep
            daemon._handle_hidden_quest(host.clients[0], '')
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
            daemon._assign_or_turn_in_faction_quest(host.clients[0], '')
            daemon.step()
            self.assertEqual(prec['reputation']['hidden_beks'], 225)
            # Passive XP/credit bonuses active
            bonuses = fac_mod.passive_bonuses_for_player(prec)
            self.assertGreater(bonuses['xp_mult'], 1.0)

            # Unlock & complete Hidden Quest at rep 225 >= 200 -> 425 rep, Rank 2 perk, hidden items!
            daemon._handle_hidden_quest(host.clients[0], '')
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

            # Leave Hidden Beks (forges Nemesis) -> rep drops & Black Vulkars Lore Induction at tar_m10aa now succeeds
            daemon._leave_faction(host.clients[0], 'hidden_beks')
            daemon.step()
            self.assertNotIn('hidden_beks', prec['affiliations'])
            self.assertEqual(prec['reputation']['hidden_beks'], 325)
            self.assertTrue(prec['chronicle']['nemeses'])
            daemon.zone = sbx_mod.ZONE_BY_ID['tar_m10aa']
            bv_res = daemon._start_faction_induction(host.clients[0], 'black_vulkars')
            self.assertTrue(bv_res['started'])
            bv_qid = bv_res['qid']
            bv_champ = daemon.dq_spawns[bv_qid]['champion_id']
            for sp in host.spawned:
                if sp['id'] == bv_champ:
                    sp['dead'] = True
            daemon.step()
            bv_drop = daemon.dq_spawns[bv_qid]['drop_id']
            host.interactions.append({'clientId': 7, 'player': 'Kael', 'role': f'dq_drop_{bv_qid}', 'targetId': bv_drop})
            daemon.step()
            ok_bv, _ = daemon._handle_dynamic_quest_turnin('Kael', host.clients[0], next(q for q in prec['active_dynamic_quests'] if q['qid'] == bv_qid))
            self.assertTrue(ok_bv)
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

            # Negative check: Lv 1 rejected from !join jedi_order and from HQ induction
            daemon._join_faction(host.clients[0], 'jedi_order')
            daemon.step()
            self.assertNotIn('jedi_order', daemon.players['Kael']['affiliations'])
            lv1_ind = daemon._start_faction_induction(host.clients[0], 'jedi_order')
            self.assertEqual(lv1_ind.get('reason'), 'level_too_low')

            # Promote to Lv 8, talk to Master Vandar -> pass Code Pillar + defeat Trial Arbiter + return Crystal
            host.clients[0]['guest']['level'] = 8
            vandar = next(l for l in host.legends if 'Vandar' in l['name'])
            vandar['talkRequests'] = 1
            daemon.step()
            host.chat_lines.append('Kael: !_menu 0')
            daemon.step()
            qid = next(q['qid'] for q in daemon.players['Kael']['active_dynamic_quests'] if q.get('faction_induction_id') == 'jedi_order')
            nid = daemon.dq_spawns[qid]['nexus_id']
            host.interactions.append({'clientId': 7, 'player': 'Kael', 'role': f'dq_nexus_{qid}', 'targetId': nid})
            daemon.step()
            host.chat_lines.append('Kael: !_menu 0')
            daemon.step()
            champ_id = daemon.dq_spawns[qid]['champion_id']
            for sp in host.spawned:
                if sp['id'] == champ_id:
                    sp['dead'] = True
            daemon.step()
            did = daemon.dq_spawns[qid]['drop_id']
            host.interactions.append({'clientId': 7, 'player': 'Kael', 'role': f'dq_drop_{qid}', 'targetId': did})
            daemon.step()
            vandar['talkRequests'] = 2
            daemon.step()
            host.chat_lines.append('Kael: !_menu 0')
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

            # Swear into The Exchange first via lore induction (rival of Jedi Order)
            exch = daemon._complete_faction_induction(host.clients[0], fac_mod.FACTION_BY_ID['the_exchange'], daemon._ensure_player('Aria'))
            self.assertTrue(exch['joined'])
            self.assertIn('the_exchange', daemon.players['Aria']['affiliations'])

            # Attempting !jedi, HQ Jedi induction, or direct trial request MUST be blocked cleanly
            daemon._join_faction(host.clients[0], 'jedi_order')
            daemon.step()
            self.assertNotIn('Aria', daemon.trials)
            self.assertNotIn('jedi_order', daemon.players['Aria']['affiliations'])
            self.assertTrue(any('[RIVAL CONFLICT]' in line for line in daemon.events))
            self.assertEqual(daemon._start_faction_induction(host.clients[0], 'jedi_order').get('reason'), 'rival_conflict')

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

            # Negative Lore Gate check: instant chat !join mandalorians never works
            daemon._join_faction(host.clients[0], 'mandalorians')
            daemon.step()
            self.assertNotIn('mandalorians', daemon.players['Cander']['affiliations'])

            # Complete Mandalorian Rite of the Resol'nare via HQ Leader
            m_ind = daemon._start_faction_induction(host.clients[0], 'mandalorians')
            self.assertTrue(m_ind['started'])
            mqid = m_ind['qid']
            mcid = daemon.dq_spawns[mqid]['champion_id']
            for sp in host.spawned:
                if sp['id'] == mcid:
                    sp['dead'] = True
            daemon.step()
            mdrop = daemon.dq_spawns[mqid]['drop_id']
            host.interactions.append({'clientId': 7, 'player': 'Cander', 'role': f'dq_drop_{mqid}', 'targetId': mdrop})
            daemon.step()
            ok_ti, _ = daemon._handle_dynamic_quest_turnin('Cander', host.clients[0], daemon.players['Cander']['active_dynamic_quests'][0])
            self.assertTrue(ok_ti)
            self.assertEqual(daemon.players['Cander']['composed_title'], 'Mandalorian Soldier')

            # Force-awakened player is blocked from Mandalorian induction
            host.clients.append(
                dict(id=8, name='Vrook', guest=dict(id=201, name='Vrook', level=8, xp=28000, credits=200, hp=90, position=[8.0, -2.0, 8.60], classes=[{'clazz': 3, 'level': 8}])),
            )
            daemon.players['Vrook'] = daemon._ensure_player('Vrook')
            daemon.players['Vrook']['awakened'] = True
            blocked = daemon._start_faction_induction(host.clients[1], 'mandalorians')
            self.assertFalse(blocked['started'])
            self.assertEqual(blocked['reason'], 'force_locked_out')


class FactionCouplingTest(unittest.TestCase):
    """Tests for FACTION-1: symmetric antagonist reputation coupling & feature gating across all 12 factions."""

    def test_all_factions_symmetrically_deduct_50pct_on_positive_gains(self):
        self.assertEqual(len(factions_mod.FACTIONS), 12)
        for spec in factions_mod.FACTIONS:
            fid = spec.faction_id
            rivals = factions_mod.effective_rivals(fid)
            for rid in rivals:
                self.assertIn(fid, factions_mod.effective_rivals(rid))
            prec = {
                'reputation': {r: 200 for r in rivals},
                'unlocked_perks': [f'{r}:1' for r in rivals] + [f'{r}:2' for r in rivals],
                'faction_ranks': {},
            }
            res = factions_mod.apply_reputation_delta(prec, fid, 120)
            self.assertTrue(res['ok'])
            self.assertEqual(prec['reputation'][fid], 120)
            for rid in rivals:
                self.assertEqual(prec['reputation'][rid], 140)

    def test_rank_drop_revokes_gated_perks_and_allows_redemption_switch(self):
        prec = {
            'reputation': {'jedi_order': 260, 'sith_academy': 0},
            'unlocked_perks': ['jedi_order:1', 'jedi_order:2'],
            'faction_ranks': {'jedi_order': 'Jedi Knight'},
        }
        ok_j, _ = factions_mod.can_access_faction_feature(prec, 'jedi_order', min_rep=250)
        self.assertTrue(ok_j)

        # Gaining Sith standing drops Jedi below Rank 2 (250) -> revokes jedi_order:2
        factions_mod.apply_reputation_delta(prec, 'sith_academy', 120)
        self.assertEqual(prec['reputation']['sith_academy'], 120)
        self.assertEqual(prec['reputation']['jedi_order'], 200)
        self.assertNotIn('jedi_order:2', prec['unlocked_perks'])
        self.assertIn('jedi_order:1', prec['unlocked_perks'])

        # Rival conflict >= 100 locks BOTH factions' exclusive features until resolved
        ok_j2, msg_j2 = factions_mod.can_access_faction_feature(prec, 'jedi_order', min_rep=100)
        self.assertFalse(ok_j2)
        self.assertIn('Sith Academy', msg_j2)

        # Switching back cleanly reduces Sith below 100 and restores Jedi access
        factions_mod.apply_reputation_delta(prec, 'jedi_order', 100)
        self.assertEqual(prec['reputation']['jedi_order'], 300)
        self.assertEqual(prec['reputation']['sith_academy'], 70)
        ok_j3, _ = factions_mod.can_access_faction_feature(prec, 'jedi_order', min_rep=250)
        self.assertTrue(ok_j3)

    def test_negative_penalties_clamp_at_zero_never_buff_rivals_and_unknown_fails_closed(self):
        prec = {'reputation': {'republic_fleet': 25, 'sith_academy': 40, 'the_exchange': 10}, 'unlocked_perks': []}
        res = factions_mod.apply_reputation_delta(prec, 'republic_fleet', -40)
        self.assertTrue(res['ok'])
        self.assertEqual(prec['reputation']['republic_fleet'], 0)
        self.assertEqual(prec['reputation']['sith_academy'], 40)
        self.assertEqual(prec['reputation']['the_exchange'], 10)
        self.assertEqual(res['rival_changes'], {})

        bad = factions_mod.apply_reputation_delta(prec, 'nonexistent_order', 500)
        self.assertFalse(bad['ok'])
        self.assertNotIn('nonexistent_order', prec['reputation'])

        bad_empty = factions_mod.apply_reputation_delta(prec, '', 100)
        self.assertFalse(bad_empty['ok'])

    def test_concurrent_reputation_writes_and_quartermaster_hidden_gating(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = _make_fake_mod_root(Path(tmp) / 'mod')
            host = FakeDedicatedHost(module='danm13')
            host.clients = [dict(id=7, name='Vex', guest=dict(id=200, name='Vex', level=10, xp=45000, credits=500, hp=140, position=[10.0, 10.0, 0.0]))]
            cfg = sbx_srv.SandboxServerConfig(zone_id='danm13', bot_count=0).clean()
            shared_lock = threading.RLock()
            d1 = sbx_srv.SandboxServerDaemon(root, host, Path(tmp) / 'srv', cfg, shared_players_lock=shared_lock, seed=3)
            d1.initialize_world()

            # Concurrent workers saving paired reputation deltas holding shared lock
            def worker(idx):
                with shared_lock:
                    pr = d1._ensure_player('Vex', refresh_from_disk=True, mark_dirty=True)
                    factions_mod.apply_reputation_delta(pr, 'jedi_order', 20)
                    d1._save_players()

            threads = [threading.Thread(target=worker, args=(i,)) for i in range(6)]
            for t in threads:
                t.start()
            for t in threads:
                t.join()
            self.assertEqual(d1._ensure_player('Vex', refresh_from_disk=True)['reputation']['jedi_order'], 120)

            # Rival conflict blocks Jedi hidden quest & quartermaster even with >=250 Jedi rep
            pr = d1._ensure_player('Vex', mark_dirty=True)
            pr['affiliations'] = ['jedi_order']
            pr['reputation'] = {'jedi_order': 300, 'sith_academy': 120}
            d1._save_players()
            hq_res = d1._handle_hidden_quest(host.clients[0], 'jedi_order')
            self.assertFalse(hq_res['accepted'])
            self.assertEqual(hq_res['reason'], 'rival_conflict')

            qm = {'faction_id': 'jedi_order', 'role': 'quartermaster', 'name': 'Talia', 'title': 'Keeper', 'greeting': 'Hi'}
            qm_res = d1._talk_to_hq_npc(host.clients[0], qm)
            self.assertFalse(qm_res['quartermaster'])
            self.assertEqual(qm_res['reason'], 'rival_conflict')

            # Comlink Factions UI validates strictly within ModMenuModel bounds & wraps cleanly
            comlink_mod.open_factions_menu(d1, 7, 'Vex', host.clients[0])
            menu_cmd = next(c for c in reversed(host.commands) if c.startswith('coopsandbox send_menu '))
            spec_raw = json.loads(base64.b64decode(menu_cmd.split()[-1]).decode('utf-8'))
            settings_page._validate_spec(spec_raw)
            self.assertIn('Jedi:', spec_raw['text'])


class FactionCareerDoctrineAndCensureTests(unittest.TestCase):
    """Tests for FACTION-3: 5 career stages, Prestige Chapters, 6 doctrines, and censure 1->2->3 + penance."""

    def test_all_12_factions_map_to_6_doctrines_5_stages_and_endless_prestige_without_stat_creep(self):
        self.assertEqual(len(fac_mod.FACTIONS_DOCTRINES), 6)
        mapped = {fid for d in fac_mod.FACTIONS_DOCTRINES for fid in d.faction_ids}
        self.assertEqual(mapped, set(fac_mod.FACTION_BY_ID.keys()))

        for spec in fac_mod.FACTIONS:
            fid = spec.faction_id
            # Stage 1: Aspirant before induction
            snap1 = fac_mod.career_snapshot_for_player({'affiliations': [], 'reputation': {fid: 0}}, fid)
            self.assertEqual(snap1['stage_num'], 1)
            self.assertEqual(snap1['stage_name'], 'Aspirant')
            self.assertFalse(snap1['can_use_officer_warrant'])

            # Stages 2..5
            for min_rep, exp_stage in ((0, 2), (250, 3), (450, 4), (700, 5)):
                sn = fac_mod.career_snapshot_for_player({'affiliations': [fid], 'reputation': {fid: min_rep}}, fid)
                self.assertEqual(sn['stage_num'], exp_stage)
                self.assertEqual(sn['can_use_officer_warrant'], exp_stage >= 4)

            # Endless Prestige Chapters past 1200 (+500 steps) with zero combat/passive stat creep past Rank 5
            base_bonus = fac_mod.passive_bonuses_for_player({'affiliations': [fid], 'reputation': {fid: 700}})
            for rep_val, exp_ch, exp_rom in ((1200, 1, 'I'), (1700, 2, 'II'), (2200, 3, 'III')):
                psn = fac_mod.career_snapshot_for_player({'affiliations': [fid], 'reputation': {fid: rep_val}}, fid)
                self.assertEqual(psn['prestige_chapter'], exp_ch)
                self.assertEqual(psn['prestige_roman'], exp_rom)
                self.assertIn(f'Chapter {exp_rom}', psn['prestige_title'])
                self.assertEqual(fac_mod.passive_bonuses_for_player({'affiliations': [fid], 'reputation': {fid: rep_val}}), base_bonus)

    def test_doctrine_weighting_favored_resolution_bonus_and_censure_lifecycle(self):
        # Verify doctrine weighting biases archetype selection without starving variety
        jedi_doc = fac_mod.doctrine_for_faction('jedi_order')
        chosen = dq_mod.select_next_archetypes([], count=3, rng=random.Random(42), preferred_archetypes=jedi_doc.preferred_archetypes)
        self.assertTrue(any(a in jedi_doc.preferred_archetypes for a in chosen))

        # Censure progression 1 -> Warning -> 2 -> Probation -> Penance clears; 3 -> Excommunicated + Cooldown
        prec = {'affiliations': ['czerka_corp'], 'reputation': {'czerka_corp': 600}, 'active_conquest_faction': 'czerka_corp'}
        t0 = 10000.0
        s1 = fac_mod.record_censure_strike(prec, 'czerka_corp', 'warn_test', now=t0)
        self.assertEqual(s1['status'], 'warning')
        s2 = fac_mod.record_censure_strike(prec, 'czerka_corp', 'prob_test', now=t0 + 10)
        self.assertEqual(s2['status'], 'probation')
        self.assertFalse(fac_mod.career_snapshot_for_player(prec, 'czerka_corp', now=t0 + 20)['can_use_officer_warrant'])
        ok_pen, _ = fac_mod.complete_atonement_penance(prec, 'czerka_corp', now=t0 + 30)
        self.assertTrue(ok_pen)
        self.assertTrue(fac_mod.career_snapshot_for_player(prec, 'czerka_corp', now=t0 + 40)['can_use_officer_warrant'])

        for i in range(3):
            s_out = fac_mod.record_censure_strike(prec, 'czerka_corp', f'betray_{i}', now=t0 + 100 + i)
        self.assertEqual(s_out['status'], 'excommunicated')
        self.assertNotIn('czerka_corp', prec['affiliations'])
        ok_re, _ = fac_mod.can_reinduct_after_excommunication(prec, 'czerka_corp', now=t0 + 200)
        self.assertFalse(ok_re)
        ok_re_after, _ = fac_mod.can_reinduct_after_excommunication(prec, 'czerka_corp', now=t0 + 100 + fac_mod.EXCOMMUNICATION_COOLDOWN_SEC + 5)
        self.assertTrue(ok_re_after)

        # Doctrine resolution bonus granted ONCE in _complete_dynamic_quest + HQ Leader Penance UI
        with tempfile.TemporaryDirectory() as tmp:
            root = _make_fake_mod_root(Path(tmp) / 'mod')
            host = FakeDedicatedHost(module='danm13')
            guest = dict(id=7, name='Kira', guest=dict(id=200, name='Kira', level=10, xp=45000, credits=500, hp=140, position=[10.0, 10.0, 0.0]))
            host.clients = [guest]
            cfg = sbx_srv.SandboxServerConfig(zone_id='danm13', bot_count=0).clean()
            d = sbx_srv.SandboxServerDaemon(root, host, Path(tmp) / 'srv', cfg, seed=7)
            d.initialize_world()
            pr = d._ensure_player('Kira', mark_dirty=True)
            pr['affiliations'] = ['jedi_order']
            pr['reputation'] = {'jedi_order': 250}
            q = dq_mod.build_deterministic_quest(sbx_mod.ZONE_BY_ID['danm13'], 'faction_diplomacy_mediation', player_level=10, rng=random.Random(1))
            q['faction_id'] = 'jedi_order'
            q['rep_reward'] = 100
            q['credit_reward'] = 500
            d._complete_dynamic_quest('Kira', guest, q, resolution='diplomatic')
            # +20% doctrine mastery bonus -> +120 rep (instead of +100)
            self.assertEqual(pr['reputation']['jedi_order'], 370)
            self.assertTrue(q['doctrine_bonus_applied'])

            # Probation shows Penance action cleanly on HQ Leader menu (no dead !tags)
            fac_mod.record_censure_strike(pr, 'jedi_order', 'strike1')
            fac_mod.record_censure_strike(pr, 'jedi_order', 'strike2')
            d._save_players()
            vandar = next(v for v in d.hub_legends.values() if v.get('role') == 'leader')
            d._open_faction_leader_menu(7, 'Kira', guest, vandar, fac_mod.FACTION_BY_ID['jedi_order'])
            menu_cmd = next(c for c in reversed(host.commands) if c.startswith('coopsandbox send_menu '))
            spec_raw = json.loads(base64.b64decode(menu_cmd.split()[-1]).decode('utf-8'))
            settings_page._validate_spec(spec_raw)
            self.assertIn('Atonement Penance', spec_raw['rows'][1])
            self.assertFalse(any('(!' in r for r in spec_raw['rows']))

    def test_reputation_and_conquest_pressure_reject_bool_nan_inf_safely(self):
        # 1. Negative: award_reputation rejects bool, NaN, Inf, -Inf, None, non-numeric without mutating or raising
        for bad_delta in (True, False, float('nan'), float('inf'), -float('inf'), None, 'bad'):
            prec = {'reputation': {'jedi_order': 50}}
            res = fac_mod.award_reputation(prec, 'jedi_order', bad_delta)
            self.assertFalse(res['ok'], f'Expected failure for delta={bad_delta!r}')
            self.assertEqual(res['old'], 50)
            self.assertEqual(res['new'], 50)
            self.assertEqual(prec['reputation']['jedi_order'], 50)

        # Positive: valid +100 reputation deducts 50% from rivals cleanly
        prec_ok = {'affiliations': ['jedi_order'], 'reputation': {'jedi_order': 50, 'sith_academy': 120}}
        ok_res = fac_mod.award_reputation(prec_ok, 'jedi_order', 100)
        self.assertTrue(ok_res['ok'])
        self.assertEqual(prec_ok['reputation']['jedi_order'], 150)
        self.assertEqual(prec_ok['reputation']['sith_academy'], 70)

        # 2. Query helpers survive corrupt NaN/None reputation entries without raising
        corrupt_prec = {'affiliations': ['jedi_order'], 'reputation': {'jedi_order': float('nan'), 'sith_academy': None}}
        self.assertIsInstance(fac_mod.passive_bonuses_for_player(corrupt_prec), dict)
        self.assertEqual(fac_mod.active_rival_conflicts(corrupt_prec, 'jedi_order'), [])
        ok_acc, _ = fac_mod.can_access_faction_feature(corrupt_prec, 'jedi_order', min_rep=100)
        self.assertFalse(ok_acc)

        # 3. ConquestManager rejects boolean base_pressure cleanly while accepting positive finite float pressure
        with tempfile.TemporaryDirectory() as tmp:
            cm = conquest_mod.ConquestManager(Path(tmp))
            bad_c = cm.award_war_kill_pressure('danm14aa', 'Pilot', 'jedi_order', base_pressure=True)
            self.assertFalse(bad_c['ok'])
            self.assertEqual(bad_c['reason'], 'invalid_delta')
            ok_c = cm.award_war_kill_pressure('danm14aa', 'Pilot', 'jedi_order', base_pressure=12.5)
            self.assertTrue(ok_c['ok'])


if __name__ == '__main__':
    unittest.main()
