"""Unit tests for AILIVE-3: 4X Faction Councils, Probabilistic Roll, Autonomy Modes & Influence Book."""
from __future__ import annotations

import base64
import json
from pathlib import Path
import random
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'tests'))
sys.path.insert(0, str(ROOT / 'tools'))

import sandbox_server as cli_srv  # noqa: E402
from kotor_player2 import (  # noqa: E402
    ailive_councils as coun_mod,
    conquest as cq_mod,
    mmo_comlink as comlink_mod,
    mmo_economy as econ,
    sandbox_cluster as sbx_clu,
    sandbox_server as sbx_srv,
    settings_page,
)
from test_launcher_server import _make_fake_mod_root  # noqa: E402
from test_sandbox_server import FakeDedicatedHost  # noqa: E402


class _MockCouncilAiRouter(sbx_srv.SandboxAiRouter):
    def __init__(self, root: Path, cfg: sbx_srv.SandboxServerConfig, *, force_proposal: dict | None = None):
        super().__init__(root, cfg, explicit_key='')
        self.force_proposal = force_proposal
        self.sitting_calls = 0

    def has_live_backend(self) -> bool:
        return True

    def run_council_sitting(self, picture: dict, legal_moves: list[dict], *, fallback: dict, **kwargs) -> dict:
        self.sitting_calls += 1
        if self.force_proposal is not None:
            return dict(self.force_proposal, source='mock_llm')
        top = legal_moves[0]
        return {
            'chosen_move': top['move'],
            'target_zone': top['target_zone'],
            'target_faction': top['target_faction'],
            'casus_belli': f"{picture['short_name']} strikes decisively on {top['target_zone'] or 'the frontier'}.",
            'source': 'mock_llm',
        }


class AILiveCouncilsAndInfluenceBookTests(unittest.TestCase):
    def test_idle_galaxy_spends_zero_llm_calls_and_bannerlord_roll_clears_pressure(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = _make_fake_mod_root(Path(tmp) / 'mod')
            cmgr = cq_mod.ConquestManager(root / 'srv', galaxy_mode='k1')
            cfg = sbx_srv.SandboxServerConfig(galaxy_mode='k1', council_enabled=True, council_cadence_minutes=1).clean()
            router = _MockCouncilAiRouter(root, cfg)
            try:
                cmgr_coun = coun_mod.CouncilManager(
                    root / 'srv', conquest_mgr=cmgr, config=cfg, ai_router=router, rng=random.Random(7),
                )
                # Idle galaxy with zero hostilities / zero claims -> 0 sittings, 0 LLM calls across repeated censuses
                for idx in range(5):
                    entries = cmgr_coun.maybe_tick_census(now=1000.0 + idx * 120.0, force=True)
                    self.assertEqual(entries, [])
                self.assertEqual(router.sitting_calls, 0)

                # Bannerlord probabilistic roll selects active factions and ignores 0-pressure ones
                picked = coun_mod.probabilistic_council_roll(
                    {'sith_academy': 100, 'jedi_order': 0, 'mandalorians': 100},
                    max_sittings=2,
                    rng=random.Random(1),
                )
                self.assertEqual(set(picked), {'mandalorians', 'sith_academy'})

                # Active grievance event triggers probabilistic Council sitting & clears sitter pressure
                cmgr_coun.record_world_event({
                    'kind': 'beacon_loss',
                    'faction_id': 'jedi_order',
                    'aggressor_faction': 'sith_academy',
                    'severity': 100,
                })
                cmgr_coun.record_world_event({
                    'kind': 'beacon_loss',
                    'faction_id': 'sith_academy',
                    'aggressor_faction': 'jedi_order',
                    'severity': 100,
                })
                new_entries = cmgr_coun.maybe_tick_census(now=2000.0, force=True)
                self.assertTrue(len(new_entries) >= 1)
                self.assertEqual(router.sitting_calls, len(new_entries))
                snap = cmgr_coun.summary_snapshot()
                for e in new_entries:
                    self.assertEqual(snap['pressure'][e['faction_id']], 0)
            finally:
                router.shutdown()

    def test_autonomy_modes_immutable_hq_rejection_and_spec409_offline_fallback(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = _make_fake_mod_root(Path(tmp) / 'mod')
            cmgr = cq_mod.ConquestManager(root / 'srv', galaxy_mode='combined')
            cmgr.apply_beacon_action('tar_m03aa', 'Scout', 'sith_academy', delta=100.0, bypass_cooldown=True)
            census = coun_mod.run_zero_llm_census(
                cmgr,
                events=[{'kind': 'beacon_loss', 'faction_id': 'jedi_order', 'aggressor_faction': 'sith_academy', 'severity': 50}],
                galaxy_mode='combined',
            )
            self.assertEqual(census['llm_calls'], 0)
            jedi_pic = census['dossiers']['jedi_order']
            self.assertIn('Faction=Jedi Order', jedi_pic['strat_picture_text'])
            # SPEC-409 §1b: Plain factual dossier, zero pre-scored recommendations
            self.assertNotIn('RECOMMENDED:', jedi_pic['strat_picture_text'])

            # Negative 1: directives_only blocks both launch_conquest_push and raise_rival_tariff
            bad_push = coun_mod.validate_council_move(
                {'chosen_move': 'launch_conquest_push', 'target_zone': 'tar_m03aa', 'target_faction': 'sith_academy'},
                jedi_pic, conquest_mgr=cmgr, autonomy_mode='directives_only', galaxy_mode='combined',
            )
            self.assertFalse(bad_push['ok'])
            bad_tariff = coun_mod.validate_council_move(
                {'chosen_move': 'raise_rival_tariff', 'target_zone': 'tar_m03aa', 'target_faction': 'sith_academy'},
                jedi_pic, conquest_mgr=cmgr, autonomy_mode='directives_only', galaxy_mode='combined',
            )
            self.assertFalse(bad_tariff['ok'])

            # Negative 2: Even full_autonomous REJECTS targeting an immutable HQ or locked zone
            hq_target = coun_mod.validate_council_move(
                {'chosen_move': 'launch_conquest_push', 'target_zone': 'korr_m35aa', 'target_faction': 'sith_academy'},
                jedi_pic, conquest_mgr=cmgr, autonomy_mode='full_autonomous', galaxy_mode='combined',
            )
            self.assertFalse(hq_target['ok'])
            self.assertIn('immutable', hq_target['reason'].lower())

            locked_target = coun_mod.validate_council_move(
                {'chosen_move': 'launch_conquest_push', 'target_zone': 'tar_m03aa', 'target_faction': 'sith_academy'},
                jedi_pic, conquest_mgr=cmgr, autonomy_mode='full_autonomous', galaxy_mode='combined',
            )
            self.assertFalse(locked_target['ok'])
            self.assertIn('locked', locked_target['reason'].lower())

            # autonomous_skirmishes allows raise_rival_tariff on unlocked contestable zone against rival
            ok_tariff = coun_mod.validate_council_move(
                {'chosen_move': 'raise_rival_tariff', 'target_zone': 'danm14aa', 'target_faction': 'sith_academy'},
                jedi_pic, conquest_mgr=cmgr, autonomy_mode='autonomous_skirmishes', galaxy_mode='combined',
            )
            self.assertTrue(ok_tariff['ok'])

            # Offline SPEC-409 Stage 1 scorer + illegal LLM logging in Influence Book without mutating state
            cfg = sbx_srv.SandboxServerConfig(
                galaxy_mode='combined', council_autonomy_mode='autonomous_skirmishes',
            ).clean()
            illegal_router = _MockCouncilAiRouter(
                root, cfg,
                force_proposal={
                    'chosen_move': 'launch_conquest_push',
                    'target_zone': 'korr_m35aa',
                    'target_faction': 'sith_academy',
                    'casus_belli': 'Attack their home academy directly!',
                },
            )
            try:
                mgr = coun_mod.CouncilManager(
                    root / 'srv', conquest_mgr=cmgr, config=cfg, ai_router=illegal_router, rng=random.Random(2),
                )
                mgr.record_world_event({'kind': 'beacon_loss', 'faction_id': 'jedi_order', 'aggressor_faction': 'sith_academy', 'severity': 100})
                logged = mgr.maybe_tick_census(now=3000.0, force=True)
                self.assertTrue(logged)
                self.assertFalse(logged[0]['accepted'])
                self.assertIn('rejected', logged[0]['outcome'])
                # Immutable HQ untouched
                self.assertIsNone(cmgr.get_territory('korr_m35aa'))

                # Disabling AI engages deterministic offline fallback cleanly
                mgr_off = coun_mod.CouncilManager(
                    root / 'srv_off', conquest_mgr=cmgr, config=cfg, ai_router=None, rng=random.Random(2),
                )
                mgr_off.record_world_event({'kind': 'beacon_loss', 'faction_id': 'jedi_order', 'aggressor_faction': 'sith_academy', 'severity': 100})
                off_entries = mgr_off.maybe_tick_census(now=4000.0, force=True)
                self.assertTrue(off_entries)
                self.assertTrue(off_entries[0]['accepted'])
                self.assertEqual(off_entries[0]['source'], 'stage1_offline')
                # Verify reload persistence of influence_book.json
                mgr_reload = coun_mod.CouncilManager(root / 'srv_off', conquest_mgr=cmgr, config=cfg)
                self.assertGreaterEqual(len(mgr_reload.recent_book_entries()), 1)
            finally:
                illegal_router.shutdown()

    def test_cluster_rcon_comlink_influence_book_and_cli_config_integration(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = _make_fake_mod_root(Path(tmp) / 'mod')
            cfg = sbx_srv.SandboxServerConfig(
                zone_id='tar_m02aa',
                port=27410,
                council_enabled=True,
                council_autonomy_mode='autonomous_skirmishes',
                council_cadence_minutes=5,
                council_max_llm_calls_per_hour=6,
                max_llm_calls_per_hour=30,
            ).clean()

            # Verify RCON config/set/councils & Comlink Influence Book UI
            cluster = sbx_clu.SandboxClusterCoordinator(
                root, root / 'cluster', cfg, keep_store_open=False,
            )
            host = FakeDedicatedHost(module='tar_m02aa')
            host.clients = [dict(id=7, name='Pilot', guest=dict(id=200, name='Pilot', level=5, hp=60))]
            d = sbx_srv.SandboxServerDaemon(
                root, host, root / 'cluster', cfg,
                ai_router=cluster.ai_router, conquest_mgr=cluster.conquest_mgr,
                cluster_store=cluster.cluster_store, npc_cards=cluster.npc_cards, council_mgr=cluster.council_mgr,
            )
            d.initialize_world()
            cluster.shards['tar_m02aa'] = {'daemon': d, 'host': host, 'port': 27410, 'last_occupied_at': 0.0, 'is_gateway': True}

            try:
                cluster.council_mgr.record_world_event({
                    'kind': 'beacon_loss', 'faction_id': 'sith_academy', 'aggressor_faction': 'jedi_order', 'severity': 60,
                })
                cluster.council_mgr.record_world_event({
                    'kind': 'spy_exposed', 'faction_id': 'sith_academy', 'aggressor_faction': 'jedi_order', 'severity': 60,
                })
                entries = cluster.council_mgr.maybe_tick_census(now=5000.0, force=True)
                self.assertTrue(entries)

                # RCON set updates council_autonomy_mode cleanly across cluster + shards
                r_set = cluster.execute_rcon('set council_autonomy_mode full_autonomous')
                self.assertTrue(r_set['ok'])
                self.assertEqual(cluster.config.council_autonomy_mode, 'full_autonomous')
                self.assertEqual(d.config.council_autonomy_mode, 'full_autonomous')

                with self.assertRaises(ValueError):
                    cluster.execute_rcon('set council_autonomy_mode bogus_mode')

                r_coun = cluster.execute_rcon('councils')
                self.assertIn('full_autonomous', r_coun['output_text'])
                status = cluster.write_cluster_status()
                self.assertIn('councils', status)
                self.assertIn('ailive', status)

                # Comlink Influence Book UI passes strict ModMenuModel validation
                ok_menu = comlink_mod.open_influence_book_menu(d, 7, 'Pilot', host.clients[0], page=0)
                self.assertTrue(ok_menu)
                menu_cmd = next(c for c in reversed(host.commands) if c.startswith('coopsandbox send_menu '))
                spec_raw = json.loads(base64.b64decode(menu_cmd.split()[-1]).decode('utf-8'))
                settings_page._validate_spec(spec_raw)
                self.assertIn('INFLUENCE BOOK', spec_raw['title'])

                # Legacy !councils respects DIEGETIC-1 player gate
                host.chat_lines.append('Pilot: !councils')
                d.step()
                self.assertTrue(any('Ebon Hawk Ramp' in ev or 'Comlink' in ev for ev in d.events))

                # CLI flags --council-mode / --no-councils / --max-llm-calls parse cleanly without mutating ROOT
                captured = {}
                orig_ping = cli_srv.ping_ai_backend
                cli_srv.ping_ai_backend = lambda r, p: (captured.update(p), {'ok': True})[1]
                try:
                    rc = cli_srv.main(['--ping-ai', '--council-mode', 'full_autonomous', '--council-max-llm', '0', '--max-llm-calls', '10'])
                finally:
                    cli_srv.ping_ai_backend = orig_ping
                self.assertEqual(rc, 0)
                self.assertEqual(captured.get('council_autonomy_mode'), 'full_autonomous')
                self.assertEqual(captured.get('council_max_llm_calls_per_hour'), 0)
                self.assertEqual(captured.get('max_llm_calls_per_hour'), 10)
            finally:
                cluster.shutdown()

    def test_council_tariff_modifies_quartermaster_price_above_sell_floor(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = _make_fake_mod_root(Path(tmp) / 'mod')
            cmgr = cq_mod.ConquestManager(root / 'srv', galaxy_mode='k1')
            cmgr.apply_beacon_action('tar_m03aa', 'Tester', 'hidden_beks', delta=100.0, bypass_cooldown=True)
            cfg = sbx_srv.SandboxServerConfig(
                galaxy_mode='k1', council_enabled=True, council_autonomy_mode='autonomous_skirmishes',
            ).clean()
            mgr = coun_mod.CouncilManager(root / 'srv', conquest_mgr=cmgr, config=cfg)
            mgr._apply_legal_decree('hidden_beks', 'raise_rival_tariff', 'tar_m03aa', 'exchange', 1000.0)
            delta = mgr.get_tariff_modifier('tar_m03aa', 'exchange', now=1010.0)
            self.assertAlmostEqual(delta, 0.10, places=3)

            item = econ.tier_items(2, game_id='k1')[0]
            base_p, st0, _ = econ.field_quartermaster_price(
                item, zone_owner='hidden_beks', player_faction='exchange', is_safe_or_hq=False, game_id='k1',
            )
            tar_p, st1, note1 = econ.field_quartermaster_price(
                item, zone_owner='hidden_beks', player_faction='exchange', is_safe_or_hq=False, game_id='k1',
                council_tariff_delta=delta,
            )
            sell_v = econ.sell_value_for(item.resref, game_id='k1')
            self.assertEqual(st0, 'neutral_tariff')
            self.assertEqual(st1, 'neutral_tariff')
            self.assertGreater(tar_p, base_p)
            self.assertGreater(tar_p, sell_v * 2)
            self.assertIn('+Council +10%', note1)

    def test_arch1_async_council_nonblocking_dedup_tariff_cap_and_word_clip(self):
        import time

        class _SlowAsyncCouncilRouter(_MockCouncilAiRouter):
            def __init__(self, root_p: Path, c_cfg: sbx_srv.SandboxServerConfig, sleep_sec: float = 2.0):
                super().__init__(root_p, c_cfg)
                self.sleep_sec = float(sleep_sec)

            def run_council_sitting(self, picture: dict, legal_moves: list[dict], *, fallback: dict, **kwargs) -> dict:
                if self.sleep_sec > 0.0:
                    time.sleep(self.sleep_sec)
                return super().run_council_sitting(picture, legal_moves, fallback=fallback, **kwargs)

        with tempfile.TemporaryDirectory() as tmp:
            root = _make_fake_mod_root(Path(tmp) / 'mod')
            host = FakeDedicatedHost('tar_m02aa')
            host.clients = [{'id': 7, 'name': 'Pilot', 'guest': {'id': 707, 'name': 'Pilot', 'level': 8, 'credits': 1000}}]
            cfg = sbx_srv.SandboxServerConfig(
                zone_id='tar_m02aa',
                port=27366,
                bot_count=0,
                galaxy_mode='k1',
                council_enabled=True,
                council_autonomy_mode='autonomous_skirmishes',
                council_cadence_minutes=1,
            ).clean()

            def _spawner(scfg, sdir):
                return dict(proc=None, host=host, log_handle=None, runtime_dir=sdir, control_port=0)

            cluster = sbx_clu.SandboxClusterCoordinator(
                root, root / 'cluster', cfg, shard_spawner=_spawner, async_shard_boot=False, keep_store_open=True,
            )
            slow_router = _SlowAsyncCouncilRouter(root, cfg, sleep_sec=2.0)
            try:
                old_router = cluster.ai_router
                cluster.ai_router = slow_router
                cluster.council_mgr.ai_router = slow_router
                old_router.shutdown(wait=False)
                cluster.boot_gateway()
                cluster.conquest_mgr.apply_beacon_action('tar_m03aa', 'Scout', 'sith_academy', delta=100.0, bypass_cooldown=True)
                cluster.council_mgr.record_world_event({
                    'kind': 'beacon_loss',
                    'faction_id': 'jedi_order',
                    'aggressor_faction': 'sith_academy',
                    'severity': 100,
                })
                cluster.council_mgr._state['last_census_at'] = 0.0

                # step_all() must dispatch council LLM asynchronously and return in < 0.10s even while LLM sleeps 2.0s
                t0 = time.monotonic()
                cluster.step_all()
                step_dt = time.monotonic() - t0
                self.assertLess(step_dt, 0.10, f'step_all stalled on blocking council LLM: {step_dt:.3f}s')
                self.assertTrue(cluster.council_mgr._inflight_factions)
                calls_after_first = slow_router.sitting_calls

                # Re-ticking while in-flight must NOT double-dispatch the same in-flight faction
                cluster.council_mgr.record_world_event({
                    'kind': 'beacon_loss',
                    'faction_id': 'jedi_order',
                    'aggressor_faction': 'sith_academy',
                    'severity': 100,
                })
                dup_out = cluster.council_mgr.maybe_tick_census(now=time.time(), force=True, async_dispatch=True)
                self.assertEqual(dup_out, [])

                # Wait for 2.0s LLM worker to finish -> next step_all() drains decree + autonomy_mode cleanly
                deadline = time.monotonic() + 6.0
                while time.monotonic() < deadline and (not cluster.council_mgr.recent_book_entries() or cluster.council_mgr._inflight_factions):
                    time.sleep(0.05)
                    cluster.step_all()
                entries = cluster.council_mgr.recent_book_entries()
                self.assertTrue(len(entries) >= 1)
                self.assertEqual(entries[0]['autonomy_mode'], 'autonomous_skirmishes')
                self.assertEqual(calls_after_first, 0)  # first synchronous call wasn't started until background worker ran
                self.assertEqual(slow_router.sitting_calls, len(cluster.council_mgr.recent_book_entries()))
                self.assertFalse(cluster.council_mgr._inflight_factions)

                # Tariff cap + expiry pruning bounds active_tariffs to MAX_ACTIVE_TARIFFS (32)
                for idx in range(40):
                    cluster.council_mgr._apply_legal_decree(
                        'hidden_beks', 'raise_rival_tariff', 'tar_m03aa', f'fac_{idx}', 5000.0 + idx,
                    )
                self.assertLessEqual(len(cluster.council_mgr._state['active_tariffs']), coun_mod.MAX_ACTIVE_TARIFFS)
                self.assertEqual(cluster.council_mgr.get_tariff_modifier('tar_m03aa', 'fac_39', now=5050.0), 0.10)
                self.assertEqual(cluster.council_mgr.get_tariff_modifier('tar_m03aa', 'fac_39', now=9000.0), 0.0)
                self.assertEqual(cluster.council_mgr._state['active_tariffs'], [])

                # Influence Book menu shows >= 80 chars and clips > 140-char casus_belli at word boundary
                mid_reason = 'Sector conquest reinforcements deployed across Tarisan undercity corridors now'
                long_reason = ' '.join([
                    'Sector', 'conquest', 'reinforcements', 'from', 'the', 'Outer', 'Rim', 'war', 'fleets',
                    'are', 'now', 'rapidly', 'advancing', 'across', 'Tarisan', 'undercity', 'industrial',
                    'corridors', 'under', 'emergency', 'warrant', 'orders', 'tonight',
                ])
                cluster.council_mgr._state['entries'].append({
                    'ts': 5999.0,
                    'faction_id': 'republic_fleet',
                    'short_name': 'Republic',
                    'chosen_move': 'reinforce_garrison',
                    'casus_belli': mid_reason,
                    'outcome': 'garrison reinforced',
                    'accepted': True,
                })
                cluster.council_mgr._state['entries'].append({
                    'ts': 6000.0,
                    'faction_id': 'jedi_order',
                    'short_name': 'Jedi',
                    'chosen_move': 'post_war_contracts',
                    'casus_belli': long_reason,
                    'outcome': 'contract posted',
                    'accepted': True,
                })
                host.commands.clear()
                self.assertTrue(comlink_mod.open_influence_book_menu(cluster.shards['tar_m02aa']['daemon'], 7, 'Pilot', host.clients[0], page=0))
                menu_cmd = next(c for c in reversed(host.commands) if c.startswith('coopsandbox send_menu '))
                spec_raw = json.loads(base64.b64decode(menu_cmd.split()[-1]).decode('utf-8'))
                desc_flat = spec_raw['text'].replace('\n', ' ')
                self.assertIn('corridors', desc_flat)
                self.assertIn('...', desc_flat)
                self.assertNotIn('tonight', desc_flat)
                clipped = comlink_mod._clip_words('alpha bravo charlie delta echo foxtrot golf hotel india juliet kilo lima', 64)
                self.assertLessEqual(len(clipped), 64)
                self.assertTrue(clipped.endswith('...'))
                self.assertNotIn('jul', clipped)
            finally:
                slow_router.shutdown(wait=False)
                cluster.shutdown()


if __name__ == '__main__':
    unittest.main()
