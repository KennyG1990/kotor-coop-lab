"""Unit & integration tests for `QUEST-1` (multi-step stage graphs + inventory checks),
`QUEST-2` (12 archetypes x 16 planets + anti-repeat), and `FACTION-2` (all 12 Lore Inductions).
"""
import base64
import json
from pathlib import Path
import random
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
TESTS_DIR = Path(__file__).resolve().parent
for _p in (ROOT, TESTS_DIR):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

from kotor_player2 import (  # noqa: E402
    dynamic_quests as dq_mod,
    factions as fac_mod,
    mmo_director,
    mmo_economy as econ_mod,
    sandbox as sbx_mod,
    sandbox_server as sbx_srv,
)
from test_dynamic_quests_and_origins import ChatCapableHost, _OfflineAiRouter  # noqa: E402
from test_sandbox_server import _make_fake_mod_root  # noqa: E402


def _make_zone_daemon(tmp: Path, zone_id: str, *, galaxy_mode: str = 'k1', level: int = 8):
    root = _make_fake_mod_root(tmp / 'mod')
    mod_dir = root / 'test-install' / 'modules'
    mod_dir.mkdir(parents=True, exist_ok=True)
    for zid in (zone_id, 'tar_m02aa', 'danm13', 'korr_m35aa', 'liv_m99aa'):
        (mod_dir / f'{zid}.rim').write_bytes(b'RIM ')
    host = ChatCapableHost(module=zone_id)
    host.add_client(7, 'Aria', [10.0, 20.0, 0.0], credits=500, level=level)
    cfg = sbx_srv.SandboxServerConfig(
        zone_id=zone_id,
        galaxy_mode=galaxy_mode,
        bot_count=0,
        jedi_unlock_level=8,
        allow_player_chat_commands=True,
    ).clean()
    daemon = sbx_srv.SandboxServerDaemon(
        root, host, tmp / 'srv', cfg, ai_router=_OfflineAiRouter(), seed=17,
    )
    daemon.initialize_world()
    daemon.step()
    return daemon, host


class QuestMatrixAndAntiRepeatTests(unittest.TestCase):
    def test_12_archetypes_x_16_planets_all_build_valid_multistep_non_unique_quests(self):
        self.assertEqual(len(dq_mod.QUEST_ARCHETYPES), 12)
        self.assertEqual(len(dq_mod.ALL_16_PLANETS), 16)
        rng = random.Random(42)
        base_k1 = sbx_mod.ZONE_BY_ID['tar_m02aa']
        base_k2 = sbx_mod.ZONE_BY_ID['301nar']
        combos = 0
        for planet in dq_mod.ALL_16_PLANETS:
            zspec = base_k2 if planet in dq_mod.K2_PLANETS else base_k1
            for arch in dq_mod.QUEST_ARCHETYPES:
                q = dq_mod.build_deterministic_quest(
                    zspec, arch, player_level=8, rng=rng, planet_override=planet,
                )
                self.assertEqual(q['archetype'], arch)
                self.assertEqual(q['planet'], planet)
                self.assertIsInstance(q['stages'], list)
                self.assertGreaterEqual(len(q['stages']), 2)
                self.assertEqual(q['stage_index'], 0)
                reward_tpl = q['reward_item'][0]
                self.assertFalse(mmo_director.is_unique_item(reward_tpl), f'{planet}/{arch} unique reward {reward_tpl}')
                self.assertFalse(econ_mod.is_raid_restricted(reward_tpl), f'{planet}/{arch} restricted {reward_tpl}')
                if q.get('required_item_tpl'):
                    self.assertFalse(mmo_director.is_unique_item(q['required_item_tpl']))
                    self.assertFalse(econ_mod.is_raid_restricted(q['required_item_tpl']))
                    self.assertNotEqual(str(reward_tpl).lower(), str(q['required_item_tpl']).lower())
                j_payload = dq_mod.format_dynamic_quest_journal(q)
                self.assertLessEqual(len(j_payload['text']), 3500)
                self.assertFalse(j_payload['completed'])
                self.assertLess(j_payload['state'], 100)
                combos += 1
        self.assertEqual(combos, 192)

    def test_consecutive_board_refreshes_respect_anti_repeat_window(self):
        rng = random.Random(99)
        zspec = sbx_mod.ZONE_BY_ID['manm26aa']
        recent = []
        lead_sequence = []
        for _ in range(12):
            offers = dq_mod.generate_board_offers(None, zspec, rng=rng, player_level=6, recent_archetypes=recent)
            self.assertEqual(len(offers), 3)
            lead_arch = offers[0]['archetype']
            if lead_sequence:
                self.assertNotEqual(lead_arch, lead_sequence[-1])
            lead_sequence.append(lead_arch)
            recent = (recent + [lead_arch])[-4:]
        self.assertGreaterEqual(len(set(lead_sequence)), 6)


class StolenHeirloomAndMultiStepLoopTests(unittest.TestCase):
    def test_stolen_heirloom_full_inventory_loop_negative_guards_and_shard_reload(self):
        with tempfile.TemporaryDirectory() as tmp:
            daemon, host = _make_zone_daemon(Path(tmp), 'tar_m02aa', level=5)
            guest = host.clients[0]
            q = dq_mod.build_deterministic_quest(daemon.zone, 'stolen_heirloom_recovery', player_level=5, rng=daemon.rng)
            self.assertTrue(daemon._accept_dynamic_quest('Aria', guest, q))
            live_q = daemon._ensure_player('Aria')['active_dynamic_quests'][0]
            qid = live_q['qid']
            req_tpl = live_q['required_item_tpl']
            self.assertEqual(req_tpl, 'g_a_clothes05')
            self.assertIn('thief_id', daemon.dq_spawns[qid])

            # Negative 1: turn-in BEFORE resolving thief / picking up robe MUST be rejected cleanly
            ok_early, msg_early = daemon._handle_dynamic_quest_turnin('Aria', guest, live_q)
            self.assertFalse(ok_early)
            self.assertFalse(live_q['completed'])
            self.assertIn('TURN-IN BLOCKED', msg_early)

            # Click thief -> ModMenuScreen opens -> persuade return (row 1) -> advances to loot_pickup!
            thief_id = daemon.dq_spawns[qid]['thief_id']
            host.interactions.append({'clientId': 7, 'player': 'Aria', 'role': f'dq_thief_{qid}', 'targetId': thief_id})
            daemon.step()
            self.assertTrue(host.menus_sent)
            host.say_from('Aria', '!_menu 1')
            daemon.step()
            self.assertEqual(dq_mod.current_stage(live_q)['kind'], 'loot_pickup')
            self.assertIn('drop_id', daemon.dq_spawns[qid])

            # Shard reload recovery: fresh daemon reloads players.json & restores Stage 1 drop bag!
            host2 = ChatCapableHost(module='tar_m02aa')
            host2.add_client(7, 'Aria', [10.0, 20.0, 0.0], credits=500, level=5)
            daemon2 = sbx_srv.SandboxServerDaemon(
                daemon.root, host2, daemon.server_dir, daemon.config, ai_router=_OfflineAiRouter(), seed=17,
            )
            daemon2.initialize_world()
            daemon2.step()
            self.assertIn('drop_id', daemon2.dq_spawns[qid])

            # Click drop bag -> real item enters engine inventory -> advances to return_turnin
            drop_id = daemon2.dq_spawns[qid]['drop_id']
            host2.interactions.append({'clientId': 7, 'player': 'Aria', 'role': f'dq_drop_{qid}', 'targetId': drop_id})
            daemon2.step()
            live_q2 = daemon2._ensure_player('Aria')['active_dynamic_quests'][0]
            self.assertEqual(dq_mod.current_stage(live_q2)['kind'], 'return_turnin')
            self.assertIn(req_tpl, host2.granted_by_who.get('7', []))

            # Double-click same drop container fails safely ('already emptied')
            host2.interactions.append({'clientId': 7, 'player': 'Aria', 'role': f'dq_drop_{qid}', 'targetId': drop_id})
            daemon2.step()
            self.assertEqual(host2.granted_by_who.get('7', []).count(req_tpl), 1)

            # Negative 2: simulate player dropping/banking the robe before talking to patron -> turn-in MUST fail!
            host2.granted_by_who['7'].remove(req_tpl)
            patron_id = daemon2.dq_spawns[qid]['patron_id']
            host2.interactions.append({'clientId': 7, 'player': 'Aria', 'role': f'dq_patron_{qid}', 'targetId': patron_id})
            daemon2.step()
            self.assertFalse(live_q2['completed'])
            self.assertTrue(any('MISSING ITEM' in s for s in host2.said))

            # Restore real item into engine inventory & click patron -> take_item consumes it & completes Journal!
            host2.granted_by_who['7'].append(req_tpl)
            host2.interactions.append({'clientId': 7, 'player': 'Aria', 'role': f'dq_patron_{qid}', 'targetId': patron_id})
            daemon2.step()
            self.assertTrue(live_q2['completed'])
            self.assertNotIn(req_tpl, host2.granted_by_who.get('7', []))
            self.assertNotIn(qid, daemon2.dq_spawns)
            self.assertTrue(any(p['plot_id'] == f'dq_{qid}' and p['completed'] and p['state'] == 100 for _, p in host2.journal_packets))

            # Attack path + !abandon cleanup leaves zero orphan NPCs/placeables
            q_atk = dq_mod.build_deterministic_quest(daemon2.zone, 'stolen_heirloom_recovery', player_level=5, rng=daemon2.rng)
            daemon2._accept_dynamic_quest('Aria', host2.clients[0], q_atk)
            qid_a = daemon2._ensure_player('Aria')['active_dynamic_quests'][-1]['qid']
            tid_a = daemon2.dq_spawns[qid_a]['thief_id']
            host2.say_from('Aria', '!abandon')
            daemon2.step()
            self.assertNotIn(qid_a, daemon2.dq_spawns)
            self.assertFalse(any(sp['id'] == tid_a for sp in host2.spawned))

    def test_other_new_multistep_archetypes_and_k2_support(self):
        with tempfile.TemporaryDirectory() as tmp:
            daemon, host = _make_zone_daemon(Path(tmp), '301nar', galaxy_mode='k2', level=10)
            guest = host.clients[0]
            prec = daemon._ensure_player('Aria')

            # 1. droid_repair_fetch (diagnose -> loot spare regulator -> install via real inventory check)
            qd = dq_mod.build_deterministic_quest(daemon.zone, 'droid_repair_fetch', player_level=10, rng=daemon.rng)
            daemon._accept_dynamic_quest('Aria', guest, qd)
            qd_live = prec['active_dynamic_quests'][-1]
            qid_d = qd_live['qid']
            host.interactions.append({'clientId': 7, 'player': 'Aria', 'role': f'dq_prop_{qid_d}', 'targetId': daemon.dq_spawns[qid_d]['prop_id']})
            daemon.step()
            self.assertEqual(dq_mod.current_stage(qd_live)['kind'], 'loot_pickup')
            host.interactions.append({'clientId': 7, 'player': 'Aria', 'role': f'dq_drop_{qid_d}', 'targetId': daemon.dq_spawns[qid_d]['drop_id']})
            daemon.step()
            self.assertEqual(dq_mod.current_stage(qd_live)['kind'], 'deliver_item')
            host.interactions.append({'clientId': 7, 'player': 'Aria', 'role': f'dq_prop_{qid_d}', 'targetId': daemon.dq_spawns[qid_d]['prop_id']})
            daemon.step()
            self.assertTrue(qd_live['completed'])

            # 2. dark_nexus_purification in 303nar hunting sector (guardian defeat -> Light cleanse vs Dark siphon -> return)
            daemon.zone = sbx_mod.ZONE_BY_ID['303nar']
            qn = dq_mod.build_deterministic_quest(daemon.zone, 'dark_nexus_purification', player_level=10, rng=daemon.rng)
            daemon._accept_dynamic_quest('Aria', guest, qn)
            qn_live = prec['active_dynamic_quests'][-1]
            qid_n = qn_live['qid']
            cid_n = daemon.dq_spawns[qid_n]['champion_id']
            for sp in host.spawned:
                if sp['id'] == cid_n:
                    sp['dead'] = True
            daemon.step()
            self.assertEqual(dq_mod.current_stage(qn_live)['kind'], 'moral_choice_nexus')
            nid = daemon.dq_spawns[qid_n]['nexus_id']
            host.interactions.append({'clientId': 7, 'player': 'Aria', 'role': f'dq_nexus_{qid_n}', 'targetId': nid})
            daemon.step()
            host.say_from('Aria', '!_menu 1')  # Dark siphon choice
            daemon.step()
            self.assertLess(prec['alignment'], 50)
            self.assertEqual(dq_mod.current_stage(qn_live)['kind'], 'return_turnin')
            host.interactions.append({'clientId': 7, 'player': 'Aria', 'role': f'dq_patron_{qid_n}', 'targetId': daemon.dq_spawns[qid_n]['patron_id']})
            daemon.step()
            self.assertTrue(qn_live['completed'])

    def test_vip_courier_hostage_and_mediation_multistep_archetypes(self):
        with tempfile.TemporaryDirectory() as tmp:
            daemon, host = _make_zone_daemon(Path(tmp), 'tar_m02aa', level=9)
            guest = host.clients[0]
            prec = daemon._ensure_player('Aria')

            # 1. smuggler_courier_run (loot dead-drop parcel -> deliver_item consumes real item via take_item)
            qc = dq_mod.build_deterministic_quest(daemon.zone, 'smuggler_courier_run', player_level=9, rng=daemon.rng)
            daemon._accept_dynamic_quest('Aria', guest, qc)
            qc_live = prec['active_dynamic_quests'][-1]
            qid_c = qc_live['qid']
            req_c = qc_live['required_item_tpl']
            host.interactions.append({'clientId': 7, 'player': 'Aria', 'role': f'dq_drop_{qid_c}', 'targetId': daemon.dq_spawns[qid_c]['drop_id']})
            daemon.step()
            self.assertEqual(dq_mod.current_stage(qc_live)['kind'], 'deliver_item')
            self.assertIn(req_c, host.granted_by_who.get('7', []))
            # Negative check: dropping parcel blocks courier turn-in
            host.granted_by_who['7'].remove(req_c)
            host.interactions.append({'clientId': 7, 'player': 'Aria', 'role': f'dq_courier_{qid_c}', 'targetId': daemon.dq_spawns[qid_c]['courier_id']})
            daemon.step()
            self.assertFalse(qc_live['completed'])
            # Restore item -> courier delivery completes quest & consumes item
            host.granted_by_who['7'].append(req_c)
            host.interactions.append({'clientId': 7, 'player': 'Aria', 'role': f'dq_courier_{qid_c}', 'targetId': daemon.dq_spawns[qid_c]['courier_id']})
            daemon.step()
            self.assertTrue(qc_live['completed'])
            self.assertNotIn(req_c, host.granted_by_who.get('7', []))

            # 2. faction_diplomacy_mediation (talk_npc x2 disputants -> interact charter -> moral_choice_nexus ruling)
            qm = dq_mod.build_deterministic_quest(daemon.zone, 'faction_diplomacy_mediation', player_level=9, rng=daemon.rng)
            daemon._accept_dynamic_quest('Aria', guest, qm)
            qm_live = prec['active_dynamic_quests'][-1]
            qid_m = qm_live['qid']
            dids = list(daemon.dq_spawns[qid_m]['disputant_ids'])
            self.assertEqual(len(dids), 2)
            host.interactions.append({'clientId': 7, 'player': 'Aria', 'role': f'dq_disp_{qid_m}_0', 'targetId': dids[0]})
            daemon.step()
            self.assertEqual(dq_mod.current_stage(qm_live)['kind'], 'talk_npc')
            host.interactions.append({'clientId': 7, 'player': 'Aria', 'role': f'dq_disp_{qid_m}_1', 'targetId': dids[1]})
            daemon.step()
            self.assertEqual(dq_mod.current_stage(qm_live)['kind'], 'interact_prop')
            host.interactions.append({'clientId': 7, 'player': 'Aria', 'role': f'dq_prop_{qid_m}', 'targetId': daemon.dq_spawns[qid_m]['prop_id']})
            daemon.step()
            self.assertEqual(dq_mod.current_stage(qm_live)['kind'], 'moral_choice_nexus')
            host.interactions.append({'clientId': 7, 'player': 'Aria', 'role': f'dq_nexus_{qid_m}', 'targetId': daemon.dq_spawns[qid_m]['nexus_id']})
            daemon.step()
            host.say_from('Aria', '!_menu 0')  # Broker Mutual Truce (+Light)
            daemon.step()
            self.assertTrue(qm_live['completed'])

            # 3. vip_escort_extraction (single-zone talk VIP -> defeat ambusher -> escort beacon -> return_turnin)
            qv = dq_mod.build_deterministic_quest(daemon.zone, 'vip_escort_extraction', player_level=9, rng=daemon.rng, planet_hunting_zone='tar_m02aa')
            daemon._accept_dynamic_quest('Aria', guest, qv)
            qv_live = prec['active_dynamic_quests'][-1]
            qid_v = qv_live['qid']
            host.interactions.append({'clientId': 7, 'player': 'Aria', 'role': f'dq_vip_{qid_v}', 'targetId': daemon.dq_spawns[qid_v]['vip_id']})
            daemon.step()
            self.assertEqual(dq_mod.current_stage(qv_live)['kind'], 'defeat_or_confront')
            cid_v = daemon.dq_spawns[qid_v]['champion_id']
            for sp in host.spawned:
                if sp['id'] == cid_v:
                    sp['dead'] = True
            daemon.step()
            self.assertEqual(dq_mod.current_stage(qv_live)['kind'], 'escort_vip')
            host.interactions.append({'clientId': 7, 'player': 'Aria', 'role': f'dq_extract_{qid_v}', 'targetId': daemon.dq_spawns[qid_v]['extract_id']})
            daemon.step()
            self.assertEqual(dq_mod.current_stage(qv_live)['kind'], 'return_turnin')
            host.interactions.append({'clientId': 7, 'player': 'Aria', 'role': f'dq_patron_{qid_v}', 'targetId': daemon.dq_spawns[qid_v]['patron_id']})
            daemon.step()
            self.assertTrue(qv_live['completed'])

            # 4. hostage_rescue (defeat warden -> free hostage -> return_turnin)
            qh = dq_mod.build_deterministic_quest(daemon.zone, 'hostage_rescue', player_level=9, rng=daemon.rng, planet_hunting_zone='tar_m02aa')
            daemon._accept_dynamic_quest('Aria', guest, qh)
            qh_live = prec['active_dynamic_quests'][-1]
            qid_h = qh_live['qid']
            cid_h = daemon.dq_spawns[qid_h]['champion_id']
            for sp in host.spawned:
                if sp['id'] == cid_h:
                    sp['dead'] = True
            daemon.step()
            self.assertEqual(dq_mod.current_stage(qh_live)['kind'], 'talk_npc')
            host.interactions.append({'clientId': 7, 'player': 'Aria', 'role': f'dq_hostage_{qid_h}', 'targetId': daemon.dq_spawns[qid_h]['hostage_id']})
            daemon.step()
            self.assertEqual(dq_mod.current_stage(qh_live)['kind'], 'return_turnin')
            host.interactions.append({'clientId': 7, 'player': 'Aria', 'role': f'dq_patron_{qid_h}', 'targetId': daemon.dq_spawns[qid_h]['patron_id']})
            daemon.step()
            self.assertTrue(qh_live['completed'])


class AllTwelveLoreFactionInductionTests(unittest.TestCase):
    def test_every_faction_lore_induction_works_and_instant_join_stays_retired(self):
        for fspec in fac_mod.FACTIONS:
            with tempfile.TemporaryDirectory() as tmp:
                daemon, host = _make_zone_daemon(Path(tmp), fspec.hq_zone, level=8)
                guest = host.clients[0]

                # Instant !join MUST fail with [LORE GATE]
                host.say_from('Aria', f'!join {fspec.faction_id}')
                daemon.step()
                prec = daemon._ensure_player('Aria')
                self.assertNotIn(fspec.faction_id, prec['affiliations'], fspec.faction_id)
                self.assertTrue(any('[LORE GATE]' in line for line in daemon.events), fspec.faction_id)

                # Start induction through HQ Leader
                res = daemon._start_faction_induction(guest, fspec.faction_id)
                self.assertTrue(res.get('started'), (fspec.faction_id, res))
                qid = res['qid']
                q = next(x for x in prec['active_dynamic_quests'] if x['qid'] == qid)

                # Handle Code Trial if Jedi / Sith (test negative wrong answer first!)
                if dq_mod.current_stage(q)['kind'] == 'moral_choice_nexus':
                    nid = daemon.dq_spawns[qid]['nexus_id']
                    host.interactions.append({'clientId': 7, 'player': 'Aria', 'role': f'dq_nexus_{qid}', 'targetId': nid})
                    daemon.step()
                    host.say_from('Aria', '!_menu 1')  # wrong answer
                    daemon.step()
                    self.assertEqual(dq_mod.current_stage(q)['kind'], 'moral_choice_nexus')
                    host.interactions.append({'clientId': 7, 'player': 'Aria', 'role': f'dq_nexus_{qid}', 'targetId': nid})
                    daemon.step()
                    host.say_from('Aria', '!_menu 0')  # right answer
                    daemon.step()

                # Defeat challenger (or attack confrontable target)
                self.assertEqual(dq_mod.current_stage(q)['kind'], 'defeat_or_confront')
                sp = daemon.dq_spawns[qid]
                if sp.get('thief_id'):
                    host.interactions.append({'clientId': 7, 'player': 'Aria', 'role': f'dq_thief_{qid}', 'targetId': sp['thief_id']})
                    daemon.step()
                    host.say_from('Aria', '!_menu 1')
                    daemon.step()
                else:
                    cid_ch = sp['champion_id']
                    for ent in host.spawned:
                        if ent['id'] == cid_ch:
                            ent['dead'] = True
                    daemon.step()

                # Collect physical proof item into live inventory
                self.assertEqual(dq_mod.current_stage(q)['kind'], 'loot_pickup')
                did = daemon.dq_spawns[qid]['drop_id']
                host.interactions.append({'clientId': 7, 'player': 'Aria', 'role': f'dq_drop_{qid}', 'targetId': did})
                daemon.step()
                self.assertEqual(dq_mod.current_stage(q)['kind'], 'return_turnin')

                # Turn in at HQ Leader -> official affiliation + >=100 rep + Rank 1 perk
                ok_ti, _ = daemon._handle_dynamic_quest_turnin('Aria', guest, q)
                self.assertTrue(ok_ti, fspec.faction_id)
                self.assertIn(fspec.faction_id, prec['affiliations'], fspec.faction_id)
                self.assertGreaterEqual(prec['reputation'][fspec.faction_id], 100)
                if q.get('required_item_tpl') and q.get('reward_item'):
                    self.assertNotEqual(str(q['reward_item'][0]).lower(), str(q['required_item_tpl']).lower())


class QuestHardeningRegressionTests(unittest.TestCase):
    def test_clip_control_chars_stage_index_bounds_journal_and_suspect_bool_guards(self):
        # 1. Control chars stripped cleanly by _clip
        cleaned = dq_mod._clip("Hello\x00\x1b[31m World\n\tAlert!", 64)
        self.assertEqual(cleaned, 'Hello [31m World Alert!')
        self.assertFalse(any(ord(ch) < 32 or ord(ch) == 127 for ch in cleaned))

        # 2. Corrupt/negative stage_index clamps to stage 0 (never jumps to final stage or leaves negative stage_index)
        stages = [
            dq_mod._make_stage(0, 'defeat_or_confront', 'Stage Zero'),
            dq_mod._make_stage(1, 'return_turnin', 'Final Stage'),
        ]
        for bad_idx in (-5, 'bad', float('nan'), True):
            q = {'completed': False, 'stage_index': bad_idx, 'stages': [dict(s) for s in stages]}
            st = dq_mod.current_stage(q)
            self.assertIsNotNone(st)
            self.assertEqual(st['idx'], 0, bad_idx)
            changed, all_done = dq_mod.advance_stage(q)
            self.assertTrue(changed)
            self.assertFalse(all_done)
            self.assertEqual(q['stage_index'], 1)

        # 3. Journal formatting survives target_count=None, stage_index='bad', and over-max legacy progress
        q_bad = {
            'qid': 'bad1',
            'title': 'Corrupt Contract',
            'planet': 'Taris',
            'patron_name': 'Garren',
            'patron_label': 'Upper City',
            'target_zone_label': 'Lower City',
            'briefing': 'Check status.',
            'stage_index': 'bad',
            'stages': [{'idx': 0, 'kind': 'cull_hunt', 'label': 'Cull', 'progress': 5, 'target_count': None, 'done': False}],
        }
        j1 = dq_mod.format_dynamic_quest_journal(q_bad)
        self.assertLessEqual(j1['state'], 90)
        q_legacy = dict(q_bad)
        q_legacy.pop('stages')
        q_legacy['progress'] = 999
        q_legacy['target_count'] = 3
        j2 = dq_mod.format_dynamic_quest_journal(q_legacy)
        self.assertEqual(j2['state'], 90)
        self.assertIn('Progress: 3/3', j2['text'])

        # 4. interrogate_suspect rejects bool suspect_idx and survives corrupt culprit_index
        murder_q = {
            'victim_name': 'V',
            'culprit_index': 'bad',
            'clues_found': [],
            'suspects': [
                {'name': 'S0', 'title': 'Guard', 'alibi': 'On post.'},
                {'name': 'S1', 'title': 'Slicer', 'alibi': 'At bar.'},
            ],
        }
        self.assertEqual(dq_mod.interrogate_suspect(None, murder_q, True, 'alibi', 'Aria', 'Taris'), 'The suspect says nothing.')
        self.assertIn('On post.', dq_mod.interrogate_suspect(None, murder_q, 0, 'alibi', 'Aria', 'Taris'))

        # 5. answer_npc_with_quest_board rejects bool suggested_offer_index=True
        class _BoolIdxRouter:
            def _call_structured(self, messages, name, schema, check, **kw):
                return check({'reply': 'Look at the board.', 'suggested_offer_index': True}), 'mock', 0.0

        offers = [{'qid': 'q0', 'archetype': 'cull_hunt', 'title': 'Cull', 'target_zone_label': 'Undercity', 'briefing': 'Clear pests.'}]
        ans = dq_mod.answer_npc_with_quest_board(_BoolIdxRouter(), 'Garren', 'Arbiter', 'Aria', 5, 'Spacer', 'any work?', 'Taris', offers, [])
        self.assertEqual(ans['suggested_offer_index'], 0)


if __name__ == '__main__':
    unittest.main()
