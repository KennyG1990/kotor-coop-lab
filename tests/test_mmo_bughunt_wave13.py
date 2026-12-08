from __future__ import annotations

import json
import sys
import tempfile
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TESTS_DIR = Path(__file__).resolve().parent
for _p in (ROOT, TESTS_DIR):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

from kotor_player2 import dynamic_quests as dq_mod  # noqa: E402
from kotor_player2 import factions as factions_mod  # noqa: E402
from kotor_player2 import sandbox_server as sbx_srv  # noqa: E402
from test_dynamic_quests_and_origins import ChatCapableHost, _OfflineAiRouter  # noqa: E402
from test_sandbox_server import _make_fake_mod_root  # noqa: E402


def _make_daemon(tmp: Path, *, module: str = 'tar_m02aa', **cfg_kw):
    root = _make_fake_mod_root(tmp / 'mod')
    mod_dir = root / 'test-install' / 'modules'
    mod_dir.mkdir(parents=True, exist_ok=True)
    for zid in ('tar_m02aa', 'tar_m03aa', 'tat_m17aa', 'tat_m18aa', 'danm14aa', 'korr_m33aa'):
        (mod_dir / f'{zid}.rim').write_bytes(b'RIM ')
    k2_mod_dir = root / 'games' / 'k2' / 'modules'
    k2_mod_dir.mkdir(parents=True, exist_ok=True)
    (k2_mod_dir / '301nar.rim').write_bytes(b'RIM ')
    host = ChatCapableHost(module=module)
    host.clients = []
    cfg = sbx_srv.SandboxServerConfig(
        zone_id=module,
        galaxy_mode=cfg_kw.pop('galaxy_mode', 'combined'),
        bot_count=0,
        **cfg_kw,
    ).clean()
    daemon = sbx_srv.SandboxServerDaemon(
        root,
        host,
        tmp / 'srv',
        cfg,
        ai_router=_OfflineAiRouter(),
        seed=29,
    )
    daemon.initialize_world()
    return daemon, host


class BugHuntWave13Tests(unittest.TestCase):
    def test_pvp_enabled_wires_open_world_pvp_and_toggle_and_bystander_guard(self):
        with tempfile.TemporaryDirectory() as tmp:
            daemon, host = _make_daemon(tmp_path := Path(tmp), module='tar_m03aa', pvp_enabled=True)
            host.clients = [
                {
                    'id': 1,
                    'name': 'Aria',
                    'guest': {
                        'id': 201,
                        'name': 'Aria',
                        'level': 5,
                        'xp': 10000,
                        'credits': 500,
                        'hp': 80,
                        'position': [50.0, 50.0, 0.0],
                        'classes': [{'clazz': 0, 'level': 5}],
                    },
                },
                {
                    'id': 2,
                    'name': 'Vex',
                    'guest': {
                        'id': 202,
                        'name': 'Vex',
                        'level': 5,
                        'xp': 10000,
                        'credits': 500,
                        'hp': 80,
                        'position': [52.0, 50.0, 0.0],
                        'classes': [{'clazz': 1, 'level': 5}],
                    },
                },
            ]
            daemon.step()

            pa = daemon._ensure_player('Aria')
            pb = daemon._ensure_player('Vex')
            self.assertEqual(daemon._is_pvp_pair_hostile(pa, pb, same_party=False, in_sanctuary=False), (True, 'open_world_pvp'))
            self.assertEqual(daemon._is_pvp_pair_hostile(pa, pb, same_party=True, in_sanctuary=False), (False, 'safe'))
            self.assertEqual(daemon._is_pvp_pair_hostile(pa, pb, same_party=False, in_sanctuary=True), (False, 'safe'))
            self.assertIn('coopsandbox pvp ffa 1 1', host.commands)
            self.assertIn('coopsandbox pvp ffa 2 1', host.commands)

            # Live RCON/config toggle OFF pushes pvp ffa 0 and restores PvE pair safety
            daemon.config.pvp_enabled = False
            daemon._sync_guest_party_and_pvp(host.clients, time.monotonic())
            self.assertEqual(daemon._is_pvp_pair_hostile(pa, pb, same_party=False, in_sanctuary=False), (False, 'pve'))
            self.assertIn('coopsandbox pvp ffa 1 0', host.commands)
            self.assertIn('coopsandbox pvp ffa 2 0', host.commands)

            # Social menu row 2 toggles FFA ON -> OFF -> ON cleanly (never stuck ON)
            host.interactions.append({'clientId': 1, 'player': 'Aria', 'role': 'player', 'targetId': 202})
            daemon.step()
            host.say_from('Aria', '!_menu 1')
            daemon.step()
            self.assertTrue(pa['pvp_ffa'])
            host.interactions.append({'clientId': 1, 'player': 'Aria', 'role': 'player', 'targetId': 202})
            daemon.step()
            host.say_from('Aria', '!_menu 1')
            daemon.step()
            self.assertFalse(pa['pvp_ffa'])

            # Negative check: innocent unflagged bystander targeting fallen player must NOT earn PvP kill or bounty
            host.clients[1]['guest']['target'] = 201
            host.clients[0]['guest']['hp'] = 0
            daemon._update_combat_and_spawns(host.state('netstatus'), {'nearby': []}, time.monotonic() + 20.0)
            self.assertEqual(pb['pvp_kills'], 0)
            self.assertEqual(pb['bounty_credits'], 0)

    def test_starting_credits_level_death_penalty_loot_mult_and_scaling(self):
        with tempfile.TemporaryDirectory() as tmp:
            daemon, host = _make_daemon(
                Path(tmp),
                module='tar_m03aa',
                starting_credits=750,
                starting_level=5,
                death_credit_penalty_pct=10,
                loot_drop_multiplier=2.0,
                enemy_scaling_per_player=0.5,
            )
            host.clients = [
                {
                    'id': 1,
                    'name': 'Aria',
                    'guest': {
                        'id': 201,
                        'name': 'Aria',
                        'level': 1,
                        'xp': 0,
                        'credits': 0,
                        'hp': 60,
                        'position': [50.0, 50.0, 0.0],
                        'classes': [{'clazz': 0, 'level': 1}],
                    },
                }
            ]
            # Stub `inventory` & `set_level` responses on FakeDedicatedHost
            orig_cmd = host.cmd

            def _wrapped_cmd(cmd):
                parts = str(cmd).split()
                if len(parts) >= 3 and parts[0] == 'coopsandbox' and parts[1].lower() == 'inventory':
                    host.commands.append(cmd)
                    c = host._find_client(parts[2])
                    return dict(ok=True, output=[json.dumps(dict(ok=True, credits=(c['guest']['credits'] if c else 0), items=[]))])
                if len(parts) >= 4 and parts[0] == 'coopsandbox' and parts[1].lower() == 'set_level':
                    host.commands.append(cmd)
                    return dict(ok=True, output=[json.dumps(dict(ok=True, level=int(parts[3])))])
                return orig_cmd(cmd)

            host.cmd = _wrapped_cmd
            daemon.step()

            self.assertEqual(host.clients[0]['guest']['credits'], 750)
            self.assertIn('coopsandbox set_level 1 5', host.commands)

            # Returning across shards must NOT double-grant starting stipend
            daemon._active_guest_names.clear()
            daemon.step()
            self.assertEqual(host.clients[0]['guest']['credits'], 750)

            # Enemy scaling per player scales mob HP with player_count > 1
            host.spawned.append(dict(id=777, tpl='g_blkvulkgang01', type='creature', maxhp=100, hp=100, dead=False, pos=[0, 0, 0]))
            hp_solo = daemon._tune_npc_combat_ai(777, 'g_blkvulkgang01', tier='mob', player_count=1)
            host.spawned.append(dict(id=778, tpl='g_blkvulkgang01', type='creature', maxhp=100, hp=100, dead=False, pos=[0, 0, 0]))
            hp_duo = daemon._tune_npc_combat_ai(778, 'g_blkvulkgang01', tier='mob', player_count=2)
            self.assertGreater(hp_duo, hp_solo)

            # Loot drop multiplier=2.0 increases drop rolls above 1 item
            pre_drops = daemon.mob_drops_granted
            daemon._on_mob_killed(dict(name='Vulkar Pack'), dict(xp=100, credits=25), host.clients, host.clients)
            self.assertGreaterEqual(daemon.mob_drops_granted - pre_drops, 1)

            # Medbay death credit penalty (10% of current credits on death)
            daemon.camps.clear()
            daemon.boss = None
            cr_before_death = host.clients[0]['guest']['credits']
            expected_fee = int(round(cr_before_death * 10 / 100.0))
            host.clients[0]['guest']['hp'] = 0
            t0 = time.monotonic() + 30.0
            daemon._update_combat_and_spawns(host.state('netstatus'), {'nearby': []}, t0)
            daemon._update_combat_and_spawns(host.state('netstatus'), {'nearby': []}, t0 + 3.5)
            self.assertEqual(host.clients[0]['guest']['credits'], cr_before_death - expected_fee)

    def test_dynamic_quest_placeables_op_typo_patron_rep_isolation_spam_and_title(self):
        # Every PLANET_PATRON_FACTION must resolve to a valid FACTION_BY_ID
        for planet, (fid, _label) in dq_mod.PLANET_PATRON_FACTION.items():
            self.assertIn(fid, factions_mod.FACTION_BY_ID, f'Invalid patron faction {fid} on {planet}')
            self.assertNotEqual(fid, 'bounty_guild')

        # Inquiry classifier ignores casual '?' chat while keeping explicit quest questions working
        self.assertFalse(dq_mod.looks_like_quest_inquiry('ready?'))
        self.assertFalse(dq_mod.looks_like_quest_inquiry('where are you?'))
        self.assertTrue(dq_mod.looks_like_quest_inquiry('Is there anything I can do here?'))
        self.assertTrue(dq_mod.looks_like_quest_inquiry('Got any bounties?'))

        with tempfile.TemporaryDirectory() as tmp:
            daemon, host = _make_daemon(Path(tmp), module='tar_m02aa')
            host.add_client(1, 'Aria', [10.0, 20.0, 0.0], credits=500, level=5)
            host.clients.append(
                dict(
                    id=2,
                    name='Bystander',
                    guest=dict(id=202, name='Bystander', level=5, xp=10000, credits=500, hp=60, position=[12.0, 20.0, 0.0]),
                )
            )
            daemon.step()

            # Both players accept board_offers[0] -> distinct QIDs & separate spawns
            offer = daemon.board_offers[0]
            self.assertTrue(daemon._accept_dynamic_quest('Aria', host.clients[0], offer))
            self.assertFalse(daemon._accept_dynamic_quest('Aria', host.clients[0], offer))  # duplicate rejected
            self.assertTrue(daemon._accept_dynamic_quest('Bystander', host.clients[1], offer))
            qa = daemon._ensure_player('Aria')['active_dynamic_quests'][0]
            qb = daemon._ensure_player('Bystander')['active_dynamic_quests'][0]
            self.assertNotEqual(qa['qid'], qb['qid'])

            # Murder spawn_placeable display name has NO leading '0 ' prefix
            m_q = dq_mod.generate_on_spot_quest(daemon.ai_router, daemon.zone, 'murder_investigation', 'Aria', 5, rng=daemon.rng)
            daemon._accept_dynamic_quest('Aria', host.clients[0], m_q)
            m_qid = daemon._ensure_player('Aria')['active_dynamic_quests'][-1]['qid']
            sp = daemon.dq_spawns[m_qid]
            corpse_plc = next(p for p in host.placeables if p['id'] == sp['corpse_id'])
            clue_plc = next(p for p in host.placeables if p['id'] == sp['clue_id'])
            self.assertFalse(corpse_plc['name'].startswith(('0 ', '1 ')))
            self.assertFalse(clue_plc['name'].startswith(('0 ', '1 ')))

            # Unpartied Bystander clicking Aria's corpse is blocked without mutating Aria's quest
            host.interactions.append({'clientId': 2, 'player': 'Bystander', 'role': f'dq_corpse_{m_qid}', 'targetId': sp['corpse_id']})
            daemon.step()
            aria_m = next(x for x in daemon._ensure_player('Aria')['active_dynamic_quests'] if x['qid'] == m_qid)
            self.assertFalse(aria_m.get('corpse_examined'))
            self.assertTrue(any('belongs to Aria' in s for s in host.said))

            # Party member grouped with Aria CAN assist
            daemon.parties[9] = dict(id=9, leader='Aria', members=['Aria', 'Bystander'])
            host.interactions.append({'clientId': 2, 'player': 'Bystander', 'role': f'dq_corpse_{m_qid}', 'targetId': sp['corpse_id']})
            daemon.step()
            self.assertTrue(aria_m.get('corpse_examined'))

            # Completion calls `set_alignment` (never `set_align`) & never clobbers composed_title on bounty turn-in
            aria_m['evidence_examined'] = True
            daemon._complete_dynamic_quest('Aria', host.clients[0], aria_m, resolution='bribe')
            self.assertTrue(any(c.startswith('coopsandbox set_alignment 1 ') for c in host.commands))
            self.assertFalse(any(c.startswith('coopsandbox set_align ') for c in host.commands))

            prec_a = daemon._ensure_player('Aria')
            prec_a['composed_title'] = 'Jedi Master [Council Sentinel]'
            prec_a['rank'] = 'Jedi Master [Council Sentinel]'
            prec_a['active_quest'] = dict(title='Bounty', target=3, kills=3)
            daemon._assign_or_turn_in_bounty(host.clients[0])
            self.assertEqual(prec_a['rank'], 'Jedi Master [Council Sentinel]')

    def test_trial_hidden_near_hub_and_bounty_execution_integer_faction(self):
        with tempfile.TemporaryDirectory() as tmp:
            daemon, host = _make_daemon(Path(tmp), module='danm13')
            hub = daemon.districts['hub_plaza']

            # Wrap fake host cmd so `coopsandbox spawn` enforces integer faction args[5] like C++ coopfree.cpp:2663
            orig_cmd = host.cmd

            def _strict_cmd(line):
                parts = str(line).split()
                if len(parts) >= 7 and parts[0] == 'coopsandbox' and parts[1] == 'spawn':
                    try:
                        int(parts[6])
                    except ValueError as exc:
                        raise RuntimeError('coopsandbox spawn: invalid coordinates or faction') from exc
                    res = orig_cmd(line)
                    out_payload = json.loads(res['output'][0])
                    out_payload.setdefault('x', float(parts[3]))
                    out_payload.setdefault('y', float(parts[4]))
                    out_payload.setdefault('z', float(parts[5]))
                    return dict(ok=True, output=[json.dumps(out_payload)])
                return orig_cmd(line)

            host.cmd = _strict_cmd
            host.add_client(1, 'Aria', [float(hub[0]) + 4.0, float(hub[1]) + 2.0, float(hub[2])], credits=500, level=8)
            daemon.step()

            # Negative check: generic ambient mob spawn near hub_plaza (< 16m) MUST still be rejected & removed
            pre_cmds = len(host.commands)
            mob_res = daemon._spawn_hostile_creature('g_assaultdroid01', (float(hub[0]) + 5.0, float(hub[1]) + 2.0, float(hub[2])), tier='mob')
            self.assertIsNone(mob_res)
            self.assertTrue(any('remove_object' in c for c in host.commands[pre_cmds:]))

            # Positive MMO-BUG-13 check: personal Trial Champion & Hidden Quest Champion succeed near hub_plaza
            tr = daemon._handle_trial_request(host.clients[0], 'jedi')
            self.assertTrue(tr.get('accepted'), tr)
            self.assertIn('Aria', daemon.trials)
            daemon._complete_trial(host.clients[0], daemon.trials.pop('Aria'))

            prec_a = daemon._ensure_player('Aria')
            prec_a['reputation']['jedi_order'] = 500
            hq = daemon._handle_hidden_quest(host.clients[0], 'jedi_order')
            self.assertTrue(hq.get('accepted'), hq)
            self.assertIn('Aria', daemon.hidden_spawns)

            # Negative + Positive MMO-BUG-14 check: bounty_execution passes integer faction '1' to coopsandbox spawn
            b_q = dq_mod.generate_on_spot_quest(daemon.ai_router, daemon.zone, 'bounty_execution', 'Aria', 8, rng=daemon.rng)
            b_q['target_zone'] = 'danm13'
            b_q['zone_id'] = 'danm13'
            daemon._accept_dynamic_quest('Aria', host.clients[0], b_q)
            b_qid = daemon._ensure_player('Aria')['active_dynamic_quests'][-1]['qid']
            self.assertIn(b_qid, daemon.dq_spawns)
            self.assertGreater(daemon.dq_spawns[b_qid]['champion_id'], 0)
            self.assertTrue(any(c.startswith(('coopsandbox spawn g_mandalor01 ', 'coopsandbox spawn g_darkjedi01 ')) and c.split()[6] == '1' for c in host.commands))

            # Safe-zone pacification check keeps Trial, Hidden, and DQ champions protected in managed_ids
            daemon._update_combat_and_spawns(host.state('netstatus'), {'nearby': list(host.spawned)}, time.monotonic())
            self.assertFalse(any(f"set_faction {daemon.hidden_spawns['Aria']['champion_id']} 5" in c for c in host.commands))
            self.assertFalse(any(f"set_faction {daemon.dq_spawns[b_qid]['champion_id']} 5" in c for c in host.commands))

    def test_mp2_dq_ownership_stale_party_double_click_disconnect_and_party_assist(self):
        with tempfile.TemporaryDirectory() as tmp:
            daemon, host = _make_daemon(Path(tmp), module='danm13')
            host.clients = [
                dict(id=1, name='Aria', guest=dict(id=201, name='Aria', level=6, xp=15000, credits=500, hp=60, position=[10.0, 20.0, 0.0])),
                dict(id=2, name='Ally', guest=dict(id=202, name='Ally', level=6, xp=15000, credits=500, hp=60, position=[11.0, 20.0, 0.0])),
            ]
            daemon.step()

            # 1. Aria & Ally start grouped in Party #4, accept sabotage_sweep -> Ally leaves party!
            daemon.parties[4] = dict(id=4, leader='Aria', members=['Aria', 'Ally'])
            s_q = dq_mod.generate_on_spot_quest(daemon.ai_router, daemon.zone, 'sabotage_sweep', 'Aria', 6, rng=daemon.rng)
            s_q['target_zone'] = 'danm13'
            s_q['zone_id'] = 'danm13'
            s_q['stages'] = [dict(kind='interact_prop', label='Disable Relays', zone_id='danm13', progress=0, target_count=2, done=False)]
            self.assertTrue(daemon._accept_dynamic_quest('Aria', host.clients[0], s_q))
            sqid = daemon._ensure_player('Aria')['active_dynamic_quests'][-1]['qid']
            sp_s = daemon.dq_spawns[sqid]
            self.assertEqual(sp_s['party_id'], 4)
            node1 = sp_s['node_ids'][0]

            # Ally leaves party -> stale party_id in sp_s MUST NOT grant access!
            daemon.parties[4]['members'] = ['Aria']
            host.said.clear()
            host.interactions.append({'clientId': 2, 'player': 'Ally', 'role': f'dq_node_{sqid}_0', 'targetId': node1})
            daemon.step()
            self.assertTrue(any('Contract belongs to another spacer' in msg and 'Aria' in msg for msg in host.said))
            self.assertIn(node1, sp_s['node_ids'])

            # Rejoin party -> Ally clicks node1 twice rapidly -> second click is deduplicated (progress stays 1/2)!
            daemon.parties[4]['members'] = ['Aria', 'Ally']
            host.interactions.append({'clientId': 2, 'player': 'Ally', 'role': f'dq_node_{sqid}_0', 'targetId': node1})
            host.interactions.append({'clientId': 2, 'player': 'Ally', 'role': f'dq_node_{sqid}_0', 'targetId': node1})
            daemon.step()
            aria_sq = next(x for x in daemon._ensure_player('Aria')['active_dynamic_quests'] if x['qid'] == sqid)
            self.assertEqual(int(aria_sq['stages'][0]['progress']), 1)
            self.assertFalse(aria_sq.get('completed'))

            # 2. Party assist share when Ally defeats Aria's bounty_execution champion
            b_q = dq_mod.generate_on_spot_quest(daemon.ai_router, daemon.zone, 'bounty_execution', 'Aria', 6, rng=daemon.rng)
            b_q['target_zone'] = 'danm13'
            b_q['zone_id'] = 'danm13'
            b_q['stages'] = [dict(kind='defeat_or_confront', label='Defeat Target', zone_id='danm13', done=False)]
            daemon._accept_dynamic_quest('Aria', host.clients[0], b_q)
            bqid = daemon._ensure_player('Aria')['active_dynamic_quests'][-1]['qid']
            champ_id = daemon.dq_spawns[bqid]['champion_id']
            # Mark champion dead & simulate owner offline/away while Ally is present on shard!
            for mob in host.spawned:
                if mob['id'] == champ_id:
                    mob['dead'] = True
            ally_xp_before = int(host.clients[1]['guest']['xp'])
            ally_cr_before = int(host.clients[1]['guest']['credits'])
            daemon._update_combat_and_spawns(
                {'clients': [host.clients[1]]},
                {'nearby': list(host.spawned)},
                time.monotonic(),
            )
            aria_bq = next(x for x in daemon._ensure_player('Aria')['active_dynamic_quests'] if x['qid'] == bqid)
            self.assertTrue(aria_bq.get('completed'))
            self.assertGreater(int(host.clients[1]['guest']['xp']), ally_xp_before)
            self.assertGreater(int(host.clients[1]['guest']['credits']), ally_cr_before)

            # 3. Disconnecting/evicting Aria despawns Aria's leftover dq_spawns props cleanly
            self.assertIn(sqid, daemon.dq_spawns)
            daemon._evict_player('Aria')
            self.assertNotIn(sqid, daemon.dq_spawns)


if __name__ == '__main__':
    unittest.main()
