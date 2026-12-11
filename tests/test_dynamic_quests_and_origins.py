import base64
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
from kotor_player2 import launcher_app, sandbox, settings_page  # noqa: E402
from kotor_player2 import sandbox_server  # noqa: E402
from test_launcher_server import _make_fake_kotor  # noqa: E402
from test_sandbox_server import (  # noqa: E402
    _entry,
    FakeDedicatedHost,
    _make_fake_mod_root,
)
import shutil


class ChatCapableHost(FakeDedicatedHost):
    def __init__(self, module='tar_m02aa'):
        super().__init__(module=module)
        self.chat_lines = []
        self.journal_packets = []
        self.said = []

    def add_client(self, cid, name, pos, credits=500, level=5):
        gid = 200 + int(cid)
        xp = ((level - 1) * level // 2) * 1000
        self.clients = [
            dict(
                id=int(cid),
                name=name,
                guest=dict(
                    id=gid,
                    name=name,
                    level=int(level),
                    xp=xp,
                    credits=int(credits),
                    hp=60,
                    position=list(pos),
                ),
            )
        ]

    def say_from(self, speaker, text):
        self.chat_lines.append(f'{speaker}: {text}')

    def cmd(self, command):
        line = str(command or '').strip()
        if line.startswith('coopchat'):
            return dict(ok=True, output=list(self.chat_lines[-100:]))
        if line.startswith('coopsay '):
            self.said.append(line[len('coopsay '):])
        parts = line.split()
        if len(parts) >= 4 and parts[0] == 'coopsandbox' and parts[1].lower() == 'journal_to':
            self.commands.append(line)
            decoded = json.loads(base64.b64decode(parts[3]).decode('utf-8'))
            self.journal_packets.append((parts[2], decoded))
            return dict(ok=True, output=[json.dumps(dict(ok=True, guest=parts[2]))])
        return super().cmd(command)


class _OfflineAiRouter:
    """Force deterministic offline fallback in unit tests (zero external LLM calls)."""

    def _call_structured(self, *args, **kwargs):
        raise RuntimeError('offline test router')


def _open_murder_case(daemon, host, name):
    """What the job board's 'New Murder Investigation' row runs."""
    lvl = daemon._effective_level(_entry(host, name))
    mq = dq_mod.generate_on_spot_quest(
        daemon.ai_router, daemon.zone, 'murder_investigation', name, lvl, rng=daemon.rng,
        planet_hunting_zone=sandbox.PLANET_HUNTING_ZONE.get(daemon.zone.planet),
    )
    daemon._accept_dynamic_quest(name, _entry(host, name), mq)


def _verdict(daemon, host, name, suspect_idx, mode='accuse'):
    """What a suspect's Accuse or Bribe row runs on the player's open murder case."""
    prec = daemon._ensure_player(name)
    q = next(q for q in prec['active_dynamic_quests'] if not q.get('completed') and q.get('archetype') == 'murder_investigation')
    if mode == 'bribe':
        suspect_idx = int(q.get('culprit_index', 0))
    return daemon._resolve_murder_verdict(name, _entry(host, name), q, suspect_idx, mode=mode)


def _make_daemon(tmp, *, module='tar_m02aa', transfer_cb=None, galaxy_mode='k1'):
    root = _make_fake_mod_root(Path(tmp) / 'mod')
    mod_dir = root / 'test-install' / 'modules'
    mod_dir.mkdir(parents=True, exist_ok=True)
    for zid in (
        'tar_m02aa', 'tar_m03aa', 'danm13', 'danm14aa', 'korr_m33aa',
        'korr_m36aa', 'tat_m17aa', 'tat_m18aa', 'manm26aa', 'manm27aa',
        'kas_m22aa', 'kas_m24aa', 'liv_m99aa', 'unk_m41aa', 'ebo_m12aa',
    ):
        (mod_dir / f'{zid}.rim').write_bytes(b'RIM ')
    if galaxy_mode in ('k2', 'combined'):
        k2_mod_dir = root / 'games' / 'k2' / 'modules'
        k2_mod_dir.mkdir(parents=True, exist_ok=True)
        for zid in ('101per', '201tel', '301nar', '401dxn', '501ond', '601dan', '701kor', '901mal'):
            (k2_mod_dir / f'{zid}.rim').write_bytes(b'RIM ')
    host = ChatCapableHost(module=module)
    host.add_client(11, 'Kaelen', [10.0, 20.0, 0.0], credits=500, level=5)
    cfg = sandbox_server.SandboxServerConfig(
        zone_id=module,
        galaxy_mode=galaxy_mode,
        bot_count=0,
    ).clean()
    daemon = sandbox_server.SandboxServerDaemon(
        root,
        host,
        Path(tmp) / 'srv',
        cfg,
        ai_router=_OfflineAiRouter(),
        seed=13,
        transfer_callback=transfer_cb,
    )
    daemon.initialize_world()
    daemon.step()
    return daemon, host


class DynamicQuestsAndOriginsTests(unittest.TestCase):
    def test_six_starting_worlds_and_hunting_pairs_cover_all_planets(self):
        self.assertEqual(len(sandbox.STARTING_WORLDS), 8)
        self.assertEqual(len(sandbox.K2_STARTING_WORLDS), 8)
        self.assertEqual(len(sandbox.ALL_STARTING_WORLDS), 16)
        for sw in sandbox.ALL_STARTING_WORLDS:
            planet = sw['planet']
            szid = sw['zone_id']
            self.assertIn(szid, sandbox.ZONE_BY_ID)
            self.assertIn(planet, sandbox.PLANET_SPACEPORT)
            self.assertIn(planet, sandbox.PLANET_HUNTING_ZONE)
            hz = sandbox.PLANET_HUNTING_ZONE[planet]
            self.assertEqual(sw['hunting_zone'], hz)
            self.assertIn(hz, sandbox.ZONE_BY_ID)
            self.assertFalse(sandbox.ZONE_BY_ID[hz].is_safe_zone)
            self.assertIn(hz, sandbox_server.CAMP_BLUEPRINTS_BY_ZONE)
            self.assertIn(hz, sandbox_server.BOSS_BY_ZONE)
            self.assertEqual(sandbox.resolve_starting_zone(planet), szid)
            self.assertEqual(sandbox.resolve_starting_zone(szid), szid)
        self.assertIsNone(sandbox.resolve_starting_zone('unknown-planet'))
        self.assertIsNone(sandbox.resolve_starting_zone('k2'))
        self.assertEqual(sandbox.resolve_starting_zone('choose'), 'choose')

    def test_startzone_redirects_fresh_character_and_refuses_returning_reset(self):
        transfers = []

        def fake_transfer(srv, guest_entry, target_zone):
            transfers.append((guest_entry['name'], target_zone))
            return True

        with tempfile.TemporaryDirectory() as tmp:
            daemon, host = _make_daemon(tmp, module='tar_m02aa', transfer_cb=fake_transfer)
            # Negative check: unknown starting zone is rejected cleanly without locking origin
            host.say_from('Kaelen', '!_startzone unknown-coruscant')
            daemon.step()
            self.assertEqual(transfers, [])
            self.assertFalse(daemon._ensure_player('Kaelen').get('origin_chosen', False))

            host.say_from('Kaelen', '!_startzone korr_m33aa')
            daemon.step()
            self.assertEqual(transfers, [('Kaelen', 'korr_m33aa')])
            prec = daemon._ensure_player('Kaelen')
            self.assertTrue(prec['origin_chosen'])
            self.assertEqual(prec['starting_zone'], 'korr_m33aa')
            self.assertEqual(prec['ship_planet'], 'korr_m33aa')

            # Negative check: once origin is chosen, silent re-join must NOT reset or redirect
            transfers.clear()
            host.add_client(11, 'Kaelen', [10.0, 20.0, 0.0], credits=500, level=5)
            host.say_from('Kaelen', '!_startzone danm13')
            daemon.step()
            self.assertEqual(transfers, [])
            self.assertEqual(daemon._ensure_player('Kaelen')['starting_zone'], 'korr_m33aa')

    def test_npc_grounded_quest_inquiry_cites_live_board_without_hallucinating(self):
        with tempfile.TemporaryDirectory() as tmp:
            daemon, host = _make_daemon(tmp, module='korr_m33aa')
            self.assertIsNotNone(daemon.quest_broker)
            self.assertGreaterEqual(len(daemon.board_offers), 3)

            host.say_from('Kaelen', 'Is there anything I can do here?')
            daemon.step()
            said = '\n'.join(host.said)
            npc_names = {daemon.quest_broker['name']} | {r['name'] for r in daemon.hub_legends.values()}
            self.assertTrue(any(n in said for n in npc_names))
            self.assertTrue(
                any(off['title'] in said for off in daemon.board_offers) or 'job board' in said.lower()
            )

    def test_murder_mystery_end_to_end_negative_evidence_guard_conviction_bribe_and_false_accuse(self):
        with tempfile.TemporaryDirectory() as tmp:
            daemon, host = _make_daemon(tmp, module='korr_m33aa')
            _open_murder_case(daemon, host, 'Kaelen')
            daemon.step()

            prec = daemon._ensure_player('Kaelen')
            q = prec['active_dynamic_quests'][0]
            self.assertEqual(q['archetype'], 'murder_investigation')
            qid = q['qid']
            sp = daemon.dq_spawns[qid]
            self.assertTrue(sp['corpse_id'] > 0)
            self.assertTrue(sp['clue_id'] > 0)
            self.assertEqual(len(sp['suspect_ids']), 2)
            self.assertTrue(any(p['plot_id'] == f'dq_{qid}' and not p['completed'] for _, p in host.journal_packets))

            # Negative check: verdict before examining corpse + clue must be rejected
            culprit_idx = int(q['culprit_index'])
            _verdict(daemon, host, 'Kaelen', culprit_idx)
            daemon.step()
            self.assertFalse(q['completed'])
            self.assertTrue(any('inspect BOTH' in s for s in host.said))

            # Inspect physical corpse & evidence case via interact_poll
            host.interactions.append({
                'clientId': 11, 'player': 'Kaelen', 'role': f'dq_corpse_{qid}',
                'targetId': sp['corpse_id'], 'tag': f'dq_corpse_{qid}',
            })
            host.interactions.append({
                'clientId': 11, 'player': 'Kaelen', 'role': f'dq_clue_{qid}',
                'targetId': sp['clue_id'], 'tag': f'dq_clue_{qid}',
            })
            daemon.step()
            self.assertTrue(q['corpse_examined'])
            self.assertTrue(q['evidence_examined'])

            # Interrogate suspect menu opens cleanly
            host.interactions.append({
                'clientId': 11, 'player': 'Kaelen', 'role': f'dq_suspect_{qid}_{culprit_idx}',
                'targetId': sp['suspect_ids'][culprit_idx], 'tag': f'dq_sus_{qid}_{culprit_idx}',
            })
            daemon.step()
            self.assertTrue(host.menus_sent)
            host.say_from('Kaelen', '!_menu 0')
            daemon.step()

            # Deliver righteous verdict
            align_before = prec['alignment']
            xp_before = prec['xp_granted']
            cr_before = prec['credits_granted']
            _verdict(daemon, host, 'Kaelen', culprit_idx)
            daemon.step()
            self.assertTrue(q['completed'])
            self.assertEqual(q['outcome'], 'righteous_conviction')
            self.assertGreater(prec['xp_granted'], xp_before)
            self.assertGreater(prec['credits_granted'], cr_before)
            self.assertGreater(prec['alignment'], align_before)
            self.assertGreater(prec['influence'], 0)
            self.assertGreater(prec['npc_opinions'].get(q['patron_name'], 0), 0)
            self.assertGreater(sum((prec.get('reputation') or {}).values()), 0)
            self.assertIn(q['reward_item'][0].lower(), host.granted_by_who['11'])
            self.assertTrue(any(p['plot_id'] == f'dq_{qid}' and p['completed'] for _, p in host.journal_packets))

            # Second mystery: false accusation penalty (negative outcome)
            q2 = dq_mod.generate_on_spot_quest(daemon.ai_router, daemon.zone, 'murder_investigation', 'Kaelen', 5, rng=daemon.rng)
            daemon._accept_dynamic_quest('Kaelen', host.clients[0], q2)
            q2_live = prec['active_dynamic_quests'][-1]
            q2_live['corpse_examined'] = True
            q2_live['evidence_examined'] = True
            items_before = len(host.granted_by_who['11'])
            align_pre_bad = prec['alignment']
            innocent2 = 1 - int(q2_live['culprit_index'])
            _verdict(daemon, host, 'Kaelen', innocent2)
            daemon.step()
            self.assertEqual(q2_live['outcome'], 'false_verdict')
            self.assertLess(prec['alignment'], align_pre_bad)
            self.assertLess(prec['npc_opinions'][q2_live['patron_name']], 20)
            self.assertEqual(len(host.granted_by_who['11']), items_before)

            # Third mystery: corrupt hush-money bribe
            q3 = dq_mod.generate_on_spot_quest(daemon.ai_router, daemon.zone, 'murder_investigation', 'Kaelen', 5, rng=daemon.rng)
            daemon._accept_dynamic_quest('Kaelen', host.clients[0], q3)
            q3_live = prec['active_dynamic_quests'][-1]
            q3_live['corpse_examined'] = True
            q3_live['evidence_examined'] = True
            cr_pre_bribe = prec['credits_granted']
            _verdict(daemon, host, 'Kaelen', 0, mode='bribe')
            daemon.step()
            self.assertEqual(q3_live['outcome'], 'bribed')
            self.assertGreater(prec['credits_granted'] - cr_pre_bribe, q3_live['credit_reward'])

    def test_remaining_four_dynamic_quest_archetypes_complete_end_to_end(self):
        with tempfile.TemporaryDirectory() as tmp:
            daemon, host = _make_daemon(tmp, module='korr_m36aa')
            prec = daemon._ensure_player('Kaelen')
            guest = host.clients[0]

            # 1. cull_hunt (kills -> trophy drop pickup -> patron turn-in via inventory+take_item)
            q_cull = dq_mod.generate_on_spot_quest(daemon.ai_router, daemon.zone, 'cull_hunt', 'Kaelen', 5, rng=daemon.rng)
            q_cull['stages'][0]['target_count'] = 2
            daemon._accept_dynamic_quest('Kaelen', guest, q_cull)
            q_cull_live = prec['active_dynamic_quests'][-1]
            camp = dict(name='Tukata Pack')
            mob = dict(xp=100, credits=25)
            daemon._on_mob_killed(camp, mob, [guest], host.clients)
            self.assertFalse(q_cull_live['completed'])
            daemon._on_mob_killed(camp, mob, [guest], host.clients)
            c_drop = daemon.dq_spawns[q_cull_live['qid']]['drop_id']
            host.interactions.append({'clientId': 11, 'player': 'Kaelen', 'role': f"dq_drop_{q_cull_live['qid']}", 'targetId': c_drop})
            daemon.step()
            c_pat = daemon.dq_spawns[q_cull_live['qid']]['patron_id']
            host.interactions.append({'clientId': 11, 'player': 'Kaelen', 'role': f"dq_patron_{q_cull_live['qid']}", 'targetId': c_pat})
            daemon.step()
            self.assertTrue(q_cull_live['completed'])

            # 2. salvage_recovery (clear sentry -> loot drop into inventory -> turn-in)
            q_sal = dq_mod.generate_on_spot_quest(daemon.ai_router, daemon.zone, 'salvage_recovery', 'Kaelen', 5, rng=daemon.rng)
            daemon._accept_dynamic_quest('Kaelen', guest, q_sal)
            q_sal_live = prec['active_dynamic_quests'][-1]
            sentry_id = daemon.dq_spawns[q_sal_live['qid']]['champion_id']
            for s in host.spawned:
                if s['id'] == sentry_id:
                    s['hp'] = 0
                    s['dead'] = True
            daemon.step()
            s_drop = daemon.dq_spawns[q_sal_live['qid']]['drop_id']
            host.interactions.append({'clientId': 11, 'player': 'Kaelen', 'role': f"dq_drop_{q_sal_live['qid']}", 'targetId': s_drop})
            daemon.step()
            s_pat = daemon.dq_spawns[q_sal_live['qid']]['patron_id']
            host.interactions.append({'clientId': 11, 'player': 'Kaelen', 'role': f"dq_patron_{q_sal_live['qid']}", 'targetId': s_pat})
            daemon.step()
            self.assertTrue(q_sal_live['completed'])

            # 3. sabotage_sweep (CompPanel 23 x2 -> report completion to patron)
            q_sab = dq_mod.generate_on_spot_quest(daemon.ai_router, daemon.zone, 'sabotage_sweep', 'Kaelen', 5, rng=daemon.rng)
            daemon._accept_dynamic_quest('Kaelen', guest, q_sab)
            q_sab_live = prec['active_dynamic_quests'][-1]
            nids = list(daemon.dq_spawns[q_sab_live['qid']]['node_ids'])
            self.assertEqual(len(nids), 2)
            for idx, oid in enumerate(nids):
                host.interactions.append({
                    'clientId': 11, 'player': 'Kaelen', 'role': f"dq_node_{q_sab_live['qid']}_{idx}",
                    'targetId': oid, 'tag': f"dq_node_{q_sab_live['qid']}_{idx}",
                })
            daemon.step()
            sab_pat = daemon.dq_spawns[q_sab_live['qid']]['patron_id']
            host.interactions.append({'clientId': 11, 'player': 'Kaelen', 'role': f"dq_patron_{q_sab_live['qid']}", 'targetId': sab_pat})
            daemon.step()
            self.assertTrue(q_sab_live['completed'])

            # 4. bounty_execution (fugitive champion death -> proof drop -> turn-in)
            q_bnt = dq_mod.generate_on_spot_quest(daemon.ai_router, daemon.zone, 'bounty_execution', 'Kaelen', 5, rng=daemon.rng)
            daemon._accept_dynamic_quest('Kaelen', guest, q_bnt)
            q_bnt_live = prec['active_dynamic_quests'][-1]
            champ_id = daemon.dq_spawns[q_bnt_live['qid']]['champion_id']
            for s in host.spawned:
                if s['id'] == champ_id:
                    s['hp'] = 0
                    s['dead'] = True
            daemon._update_combat_and_spawns(host.state('netstatus'), host.state('dumpstate'), time.monotonic())
            b_drop = daemon.dq_spawns[q_bnt_live['qid']]['drop_id']
            host.interactions.append({'clientId': 11, 'player': 'Kaelen', 'role': f"dq_drop_{q_bnt_live['qid']}", 'targetId': b_drop})
            daemon.step()
            b_pat = daemon.dq_spawns[q_bnt_live['qid']]['patron_id']
            host.interactions.append({'clientId': 11, 'player': 'Kaelen', 'role': f"dq_patron_{q_bnt_live['qid']}", 'targetId': b_pat})
            daemon.step()
            self.assertTrue(q_bnt_live['completed'])
            self.assertGreaterEqual(prec['dynamic_quests_completed'], 4)

    def test_launcher_connect_sandbox_client_accepts_and_validates_start_zone(self):
        client_launches = []
        with tempfile.TemporaryDirectory() as tmp:
            root = _make_fake_mod_root(Path(tmp) / 'mod')
            retail = _make_fake_kotor(Path(tmp) / 'retail')
            shutil.copytree(retail, root / 'test-install', dirs_exist_ok=True)
            state = launcher_app.LauncherState(
                root,
                balance_fn=lambda: 0.0,
                client_spawner=lambda cmd, info: client_launches.append((cmd, info)) or type('P', (), {'pid': 43210, 'poll': lambda self: None})(),
            )
            out = state.connect_sandbox_client({
                'player_name': 'DarthVex',
                'address': '127.0.0.1:27015',
                'start_zone': 'korr_m33aa',
            })
            self.assertTrue(out['ok'])
            argv, info = client_launches[-1]
            self.assertEqual(info['start_zone'], 'korr_m33aa')
            self.assertIn('--start-zone', argv)
            self.assertIn('korr_m33aa', argv)

            state.game_proc = None
            with self.assertRaises(ValueError):
                state.connect_sandbox_client({
                    'player_name': 'DarthVex',
                    'address': '127.0.0.1:27015',
                    'start_zone': 'bogus_zone_999',
                })

    def test_origin_picker_paginates_all_3_pages_in_combined_mode_and_blocks_post_lock_origin(self):
        transfers = []

        def fake_transfer(srv, guest_entry, target_zone):
            transfers.append((guest_entry['name'], target_zone))
            return True

        def latest_menu_spec(host_obj):
            cmd = next(c for c in reversed(host_obj.commands) if c.startswith('coopsandbox send_menu '))
            spec = json.loads(base64.b64decode(cmd.split()[-1]).decode('utf-8'))
            settings_page._validate_spec(spec)
            return spec

        with tempfile.TemporaryDirectory() as tmp:
            daemon, host = _make_daemon(
                tmp,
                module='manm26aa',
                transfer_cb=fake_transfer,
                galaxy_mode='combined',
            )
            # Page 1/4 (the engine client sends `!_startzone choose` when the module loads)
            host.say_from('Kaelen', '!_startzone choose')
            daemon.step()
            spec0 = latest_menu_spec(host)
            self.assertEqual(spec0['title'], 'CHOOSE STARTING WORLD (1/4)')
            self.assertEqual(spec0['back'], 'Stay (Manaan)')
            self.assertEqual(len(spec0['rows']), 5)
            self.assertIn('More Worlds (Page 2/4)', spec0['rows'][4])

            # Page 2/4
            host.say_from('Kaelen', '!_menu 4')
            daemon.step()
            spec1 = latest_menu_spec(host)
            self.assertEqual(spec1['title'], 'CHOOSE STARTING WORLD (2/4)')
            self.assertTrue(any('unk_m41aa' in row for row in spec1['rows']))
            self.assertIn('More Worlds (Page 3/4)', spec1['rows'][4])

            # Page 3/4 reaches K2 worlds 9..12 including 101per and 401dxn
            host.say_from('Kaelen', '!_menu 4')
            daemon.step()
            spec2 = latest_menu_spec(host)
            self.assertEqual(spec2['title'], 'CHOOSE STARTING WORLD (3/4)')
            self.assertTrue(any('401dxn' in row for row in spec2['rows']))
            self.assertIn('More Worlds (Page 4/4)', spec2['rows'][4])

            # Page 4/4 reaches K2 worlds 13..16 including 901mal and wraps back to 1/4
            host.say_from('Kaelen', '!_menu 4')
            daemon.step()
            spec3 = latest_menu_spec(host)
            self.assertEqual(spec3['title'], 'CHOOSE STARTING WORLD (4/4)')
            self.assertTrue(any('901mal' in row for row in spec3['rows']))
            self.assertIn('More Worlds (Page 1/4)', spec3['rows'][-1])

            # Pick Malachor V (901mal) on Page 4 -> locks origin and transfers to 901mal
            host.say_from('Kaelen', '!_menu 3')
            daemon.step()
            self.assertEqual(transfers, [('Kaelen', '901mal')])
            prec = daemon._ensure_player('Kaelen')
            self.assertTrue(prec['origin_chosen'])
            self.assertEqual(prec['starting_zone'], '901mal')

            # Negative check: the start-zone line after origin_chosen must not reopen the menu or move anyone
            transfers.clear()
            menu_cnt_before = sum(1 for c in host.commands if c.startswith('coopsandbox send_menu '))
            host.say_from('Kaelen', '!_startzone choose')
            daemon.step()
            menu_cnt_after = sum(1 for c in host.commands if c.startswith('coopsandbox send_menu '))
            self.assertEqual(menu_cnt_after, menu_cnt_before)
            self.assertEqual(transfers, [])

    def test_901mal_hub_spawn_override_relocates_vanilla_entry_without_clobbering_midmap_reconnect(self):
        from kotor_player2 import sandbox_server as sbx_srv
        with tempfile.TemporaryDirectory() as tmp:
            tpath = Path(tmp)
            cfg = sbx_srv.SandboxServerConfig(galaxy_mode='combined', zone_id='901mal', bot_count=0).clean()

            class _MalFakeHost:
                def __init__(self):
                    self.commands = []
                    self.clients = []

                def state(self, what=None):
                    if what == 'dumpstate 1000':
                        return {
                            'module': '901mal',
                            'leader': 1,
                            'player': 1,
                            'leaderPos': [84.87, -67.57, 67.46],
                            'nearby': [
                                {'id': 2, 'type': 'waypoint', 'tag': 'sp_baodur', 'pos': [26.93, -15.19, 79.67]},
                                {'id': 3, 'type': 'waypoint', 'tag': 'wp_remote_start', 'pos': [41.97, -15.78, 78.83]},
                            ],
                        }
                    if what == 'netstatus':
                        return {'clients': list(self.clients)}
                    if what == 'chat 0':
                        return {'messages': []}
                    if str(what or '').startswith('cooplegend '):
                        self._next_leg = getattr(self, '_next_leg', 200) + 1
                        return {'id': self._next_leg, 'ok': True}
                    return {'ok': True}

                def cmd(self, text):
                    self.commands.append(text)
                    parts = text.split()
                    if parts[:2] == ['coopsandbox', 'safe_point'] and len(parts) >= 5:
                        return {
                            'ok': True,
                            'output': [
                                json.dumps({
                                    'ok': True,
                                    'x': float(parts[2]),
                                    'y': float(parts[3]),
                                    'z': float(parts[4]),
                                })
                            ],
                        }
                    if parts[:2] == ['coopsandbox', 'spawn'] or parts[:2] == ['coopsandbox', 'spawn_placeable']:
                        return {'ok': True, 'output': [json.dumps({'ok': True, 'id': 100 + len(self.commands)})]}
                    return {'ok': True, 'output': [json.dumps({'ok': True})]}

            host = _MalFakeHost()
            daemon = sbx_srv.SandboxServerDaemon(tpath, host, tpath / 'srv_901mal', cfg, seed=11)
            daemon.initialize_world()
            self.assertEqual(daemon._vanilla_entry_pos, (84.87, -67.57, 67.46))
            self.assertEqual(daemon.districts['hub_plaza'], (21.38, -22.38, 81.16))
            self.assertIn('setposition 21.38 -22.38 81.16', host.commands)

            # Returning K2 player already outfitted who reconnects mid-map (>12m from vanilla entry) must NOT move
            rec = daemon._ensure_player('MidMapExile', mark_dirty=True)
            rec['class_key'] = 'soldier'
            rec['starter_kit_granted'] = True
            rec['granted_kits'] = ['k2:soldier']
            rec['district'] = 'hub_plaza'
            daemon._save_players()

            host.commands.clear()
            host.clients = [
                {
                    'id': 11,
                    'guest': {'id': 201, 'name': 'FreshVanilla', 'pos': [84.90, -67.50, 67.46], 'classes': [{'clazz': 0, 'level': 1}]},
                },
                {
                    'id': 12,
                    'guest': {'id': 202, 'name': 'MidMapExile', 'pos': [10.0, -90.0, 30.0], 'classes': [{'clazz': 0, 'level': 5}]},
                },
            ]
            daemon._provision_new_guests(host.clients)
            moves = [c for c in host.commands if c.startswith('coopsandbox move ')]
            self.assertIn('coopsandbox move 11 21.38 -22.38 81.16', moves)
            self.assertFalse(any(m.startswith('coopsandbox move 12 ') for m in moves))


if __name__ == '__main__':
    unittest.main()
