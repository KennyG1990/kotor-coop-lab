"""Unit, concurrency, edge-case & daemon integration tests for 12-Faction Open-Galaxy Conquest (`CONQUEST-1`)."""
import base64
import json
import math
from pathlib import Path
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
    mmo_crafting as craft_mod,
    mmo_economy as econ_mod,
    sandbox as sbx_mod,
    sandbox_cluster as cluster_mod,
    sandbox_server as sbx_srv,
    settings_page,
    story_director as story_mod,
)
from test_launcher_server import _make_fake_mod_root  # noqa: E402
from test_sandbox_server import FakeDedicatedHost  # noqa: E402


class _FakeGuestHost(FakeDedicatedHost):
    def __init__(self, zone_id='tar_m03aa', players=None):
        super().__init__(module=zone_id)
        if players is not None:
            self.clients = list(players)
        self.chats = []

    def cmd(self, line: str):
        if line.startswith('coopsay '):
            self.chats.append(line)
        return super().cmd(line)


class ConquestCoreAndEdgeTests(unittest.TestCase):
    def test_all_12_factions_cross_planet_and_immutable_hqs_in_both_modes(self):
        # Every one of the 12 joinable factions has an immutable HQ under k1 & combined
        for mode in ('k1', 'combined'):
            hqs = conquest_mod.immutable_hq_registry(mode)
            self.assertEqual(len(hqs), 12)
            for hq in hqs:
                ok_z, reason = conquest_mod.is_contestable_zone(hq.hq_zone, mode)
                self.assertFalse(ok_z, f'{hq.hq_zone} should not be contestable in {mode}')
                self.assertEqual(reason, 'hq_immutable_sanctuary')
                self.assertEqual(fac_mod.immutable_hq_faction_id(hq.hq_zone, mode), hq.faction_id)

        # Safe landing bays, cantina, ship, and instanced dungeons are never contestable
        for safe_z in ('tar_m02aa', 'manm26aa', 'tar_m02ae', 'ebo_m12aa', '301nar', '201tel'):
            ok_z, reason = conquest_mod.is_contestable_zone(safe_z, 'combined')
            self.assertFalse(ok_z, safe_z)
            self.assertIn(reason, ('safe_sanctuary', 'hq_immutable_sanctuary'))
        for inst_z in ('fp_enclave', 'raid_star_forge', 'raid_ravager'):
            ok_z, reason = conquest_mod.is_contestable_zone(inst_z, 'combined')
            self.assertFalse(ok_z, inst_z)
            self.assertEqual(reason, 'instanced_zone')

        for wild_z in ('tar_m05aa', 'unk_m41aa', 'korr_m36aa', '401dxn'):
            ok_z, reason = conquest_mod.is_contestable_zone(wild_z, 'combined')
            self.assertFalse(ok_z, wild_z)
            self.assertEqual(reason, 'untamed_wilds')

        # All 12 factions can contest and capture on Strategic Warfronts in K1 + K2 combined
        with tempfile.TemporaryDirectory() as tmp:
            mgr = conquest_mod.ConquestManager(tmp, galaxy_mode='combined', cooldown_sec=0.0, stabilization_lock_sec=0.0)
            targets = [z.zone_id for z in sbx_mod.contestable_zone_specs('combined')]
            self.assertEqual(len(targets), 7)
            for idx, fspec in enumerate(fac_mod.FACTIONS):
                zid = targets[idx % len(targets)]
                res = mgr.apply_beacon_action(zid, f'Hero{idx}', fspec.faction_id, delta=100.0, now=1000.0 + idx)
                self.assertTrue(res['ok'], res)
                self.assertTrue(res['flipped'], f'{fspec.faction_id} failed to flip {zid}: {res}')
                self.assertEqual(res['owner'], fspec.faction_id)
                # Direct HQ capture attempt always rejected
                hq_z = fac_mod.hq_zone_for_mode(fspec.faction_id, 'combined')
                hq_res = mgr.apply_beacon_action(hq_z, 'Raider', 'black_vulkars', delta=100.0, now=2000.0 + idx)
                self.assertFalse(hq_res['ok'])
                self.assertEqual(hq_res['reason'], 'hq_immutable_sanctuary')

    def test_12_way_tug_of_war_anti_deadlock_and_defense(self):
        with tempfile.TemporaryDirectory() as tmp:
            mgr = conquest_mod.ConquestManager(
                tmp, galaxy_mode='k1', cooldown_sec=0.0, stabilization_lock_sec=7200.0
            )
            # All 12 factions contribute smaller chunks simultaneously; none blocks top challenger
            for idx, fspec in enumerate(fac_mod.FACTIONS):
                amt = 10.0 + idx * 3.0  # last faction has largest pressure
                r = mgr.apply_beacon_action('tat_m18aa', f'P{idx}', fspec.faction_id, delta=amt, now=100.0 + idx)
                self.assertTrue(r['ok'])
                self.assertFalse(r['flipped'])

            snap = mgr.get_territory('tat_m18aa', now=120.0)
            self.assertEqual(snap['challenger'], fac_mod.FACTIONS[-1].faction_id)
            self.assertGreater(snap['progress'], 60.0)

            # Finish capture with Leading Challenger
            fin = mgr.apply_beacon_action('tat_m18aa', 'Finisher', fac_mod.FACTIONS[-1].faction_id, delta=45.0, now=130.0)
            self.assertTrue(fin['flipped'])
            owner_id = fac_mod.FACTIONS[-1].faction_id
            self.assertEqual(fin['owner'], owner_id)

            # Stabilization Lock blocks counter-pushes cleanly and reports remaining time
            blk = mgr.apply_beacon_action('tat_m18aa', 'Counter', 'hidden_beks', delta=40.0, now=200.0)
            self.assertFalse(blk['ok'])
            self.assertEqual(blk['reason'], 'stabilization_locked')
            self.assertGreater(blk['remaining_sec'], 7000.0)

            # Once lock expires, rival contests and Holder defends cleanly back to 0%
            atk = mgr.apply_beacon_action('tat_m18aa', 'Attacker', 'hidden_beks', delta=35.0, now=7350.0)
            self.assertTrue(atk['ok'])
            self.assertEqual(atk['action'], 'contest')
            self.assertEqual(atk['challenger'], 'hidden_beks')
            defn = mgr.apply_beacon_action('tat_m18aa', 'Defender', owner_id, delta=80.0, now=7360.0)
            self.assertTrue(defn['ok'])
            self.assertEqual(defn['action'], 'defend')
            self.assertEqual(defn['progress'], 0.0)
            self.assertEqual(defn['challenger'], '')
            sec = mgr.apply_beacon_action('tat_m18aa', 'Defender', owner_id, delta=20.0, now=7370.0)
            self.assertEqual(sec['action'], 'already_secure')

    def test_overextension_vulnerability_underdog_surge_and_upkeep_collapse(self):
        with tempfile.TemporaryDirectory() as tmp:
            mgr = conquest_mod.ConquestManager(
                tmp,
                galaxy_mode='k1',
                cooldown_sec=0.0,
                stabilization_lock_sec=100.0,
                upkeep_grace_sec=60.0,
                upkeep_decay_per_hour=120.0,
            )
            # Zero held zones -> Last Stand Underdog Surge x1.6
            self.assertEqual(conquest_mod.underdog_capture_multiplier(0), 1.6)
            self.assertEqual(conquest_mod.underdog_reward_bonus(0)['surge_label'], 'Last Stand Surge')
            self.assertEqual(conquest_mod.overextension_vulnerability(2), 1.0)
            self.assertGreater(conquest_mod.overextension_vulnerability(3), 1.3)

            # Czerka captures 3 zones on Taris, Tatooine, Manaan
            for i, zid in enumerate(('tar_m03aa', 'tat_m18aa', 'manm27aa')):
                res = mgr.apply_beacon_action(zid, 'Exec', 'czerka_corp', delta=100.0, now=10.0 + i)
                self.assertTrue(res['flipped'])
            held = mgr.held_counts()
            self.assertEqual(held['czerka_corp'], 3)

            # Underdog vs Overextended Holder gets both x1.6 underdog * x1.35 overextension = 2.16x speed
            push = mgr.apply_beacon_action('tar_m03aa', 'Rebel', 'hidden_beks', delta=10.0, now=200.0)
            self.assertTrue(push['ok'])
            self.assertGreaterEqual(push['underdog_mult'], 1.59)
            self.assertGreaterEqual(push['overext_mult'], 1.34)
            self.assertGreater(push['progress'], 21.0)

            # Idle upkeep collapse past lock (110) + grace (60) + time triggers collapse down below threshold
            events = mgr.tick_upkeep(now=5000.0)
            self.assertTrue(events, 'expected at least 1 overextended territory to collapse')
            self.assertLess(mgr.held_counts()['czerka_corp'], 3)

    def test_negative_inputs_cooldown_and_bak_recovery(self):
        with tempfile.TemporaryDirectory() as tmp:
            mgr = conquest_mod.ConquestManager(tmp, galaxy_mode='k1', cooldown_sec=30.0)
            # Negative / malformed checks
            for bad in (float('nan'), float('inf'), 0.0, -5.0, 'not_a_number'):
                r = mgr.apply_beacon_action('tar_m03aa', 'A', 'hidden_beks', delta=bad, now=500.0)
                self.assertFalse(r['ok'])
                self.assertEqual(r['reason'], 'invalid_delta')

            r_un = mgr.apply_beacon_action('tar_m03aa', 'Free', '', delta=10.0, now=500.0)
            self.assertFalse(r_un['ok'])
            self.assertEqual(r_un['reason'], 'unaligned_player')

            r_uk = mgr.apply_beacon_action('tar_m03aa', 'Who', 'made_up_faction', delta=10.0, now=500.0)
            self.assertFalse(r_uk['ok'])
            self.assertEqual(r_uk['reason'], 'unknown_faction')

            # First valid click writes state durably into cluster.db (WAL) across fresh reload
            ok1 = mgr.apply_beacon_action('tar_m03aa', 'BekOne', 'hidden_beks', delta=50.0, now=500.0)
            self.assertTrue(ok1['ok'])
            self.assertTrue((Path(tmp) / 'cluster.db').is_file())
            cd_blk = mgr.apply_beacon_action('tar_m03aa', 'BekOne', 'hidden_beks', delta=50.0, now=510.0)
            self.assertFalse(cd_blk['ok'])
            self.assertEqual(cd_blk['reason'], 'beacon_cooldown')

            reloaded = conquest_mod.ConquestManager(tmp, galaxy_mode='k1', cooldown_sec=30.0)
            t_rel = reloaded.get_territory('tar_m03aa', now=600.0)
            self.assertEqual(t_rel['challenger'], 'hidden_beks')
            self.assertAlmostEqual(t_rel['progress'], 80.0, places=1)  # 50 * 1.6 underdog

            # Corrupt legacy conquest.json + valid conquest.json.bak auto-recovers into cluster.db
            legacy_dir = Path(tmp) / 'legacy'
            legacy_dir.mkdir()
            (legacy_dir / 'conquest.json').write_text('{corrupt-json', encoding='utf-8')
            (legacy_dir / 'conquest.json.bak').write_text(
                json.dumps(reloaded.data), encoding='utf-8'
            )
            recovered = conquest_mod.ConquestManager(legacy_dir, galaxy_mode='k1', cooldown_sec=30.0)
            t = recovered.get_territory('tar_m03aa', now=600.0)
            self.assertEqual(t['challenger'], 'hidden_beks')
            self.assertAlmostEqual(t['progress'], 80.0, places=1)
            self.assertTrue((legacy_dir / 'cluster.db').is_file())

    def test_non_reentrant_lock_and_12_thread_storm(self):
        with tempfile.TemporaryDirectory() as tmp:
            # Non-reentrant Lock MUST NOT self-deadlock on any ConquestManager call
            strict_lock = threading.Lock()
            mgr = conquest_mod.ConquestManager(
                tmp, galaxy_mode='k1', lock=strict_lock, cooldown_sec=0.0, stabilization_lock_sec=0.0
            )
            _ = mgr.held_counts()
            _ = mgr.galaxy_overview(now=1000.0)
            _ = mgr.apply_beacon_action('danm14aa', 'LockCheck', 'jedi_order', delta=25.0, now=1000.0)
            _ = mgr.award_war_kill_pressure('danm14aa', 'LockCheck', 'jedi_order', base_pressure=5.0, now=1001.0)
            _ = mgr.tick_upkeep(now=1002.0)
            _ = mgr.format_conquest_status('danm14aa', now=1003.0)
            _ = mgr.reload()

            # 12 concurrent worker threads storming multiple zones
            errors = []

            def _worker(idx: int):
                fspec = fac_mod.FACTIONS[idx]
                zones = ('tar_m03aa', 'tar_m05aa', 'tat_m18aa', 'manm27aa')
                try:
                    for step in range(25):
                        z = zones[(idx + step) % len(zones)]
                        mgr.apply_beacon_action(z, f'T{idx}', fspec.faction_id, delta=15.0, now=2000.0 + step)
                        if step % 5 == 0:
                            mgr.galaxy_overview(now=2000.0 + step)
                except Exception as exc:
                    errors.append(exc)

            threads = [threading.Thread(target=_worker, args=(i,)) for i in range(12)]
            for th in threads:
                th.start()
            for th in threads:
                th.join(timeout=15.0)
            self.assertEqual(errors, [])

            raw = mgr.cluster_store.load_conquest()
            for zid, trec in raw['territories'].items():
                self.assertTrue(0.0 <= float(trec['progress']) <= 100.0, zid)
                if trec['owner']:
                    self.assertIn(trec['owner'], fac_mod.FACTION_BY_ID)


class ConquestDaemonAndUiIntegrationTests(unittest.TestCase):
    def _make_daemon(self, root: Path, zone_id: str, clients=None, galaxy_mode='k1'):
        host = _FakeGuestHost(zone_id=zone_id, players=clients or [])
        cfg = sbx_srv.SandboxServerConfig(zone_id=zone_id, bot_count=0, galaxy_mode=galaxy_mode)
        d = sbx_srv.SandboxServerDaemon(root, host, root / 'server', cfg, seed=7)
        d._synced_order = {}
        return d, host

    def test_beacon_spawn_distance_war_kill_comlink_and_cluster_rcon(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = _make_fake_mod_root(Path(tmp))
            # 1. Safe Hub + Immutable HQ spawn ZERO Control Beacons
            for non_z in ('tar_m02aa', 'tar_m11aa'):
                d, host = self._make_daemon(root, non_z)
                conquest_mod.sync_zone_conquest_beacon(d, base_pt=(10.0, 10.0, 0.0), walkable_pts=[(16.0, 10.0, 0.0)])
                self.assertIsNone(d.zone_conquest_beacon)

            # 2. Contested warfront spawns Control Beacon & validates UI specs cleanly
            clients = [
                {'id': 1, 'guest': {'id': 101, 'name': 'Unaligned', 'position': [10.0, 10.0, 0.0], 'hp': 50, 'maxHp': 50}},
                {'id': 2, 'guest': {'id': 102, 'name': 'BekHero', 'position': [15.5, 10.0, 0.0], 'hp': 50, 'maxHp': 50}},
            ]
            d3, h3 = self._make_daemon(root, 'tar_m03aa', clients=clients, galaxy_mode='combined')
            rec = conquest_mod.sync_zone_conquest_beacon(d3, base_pt=(10.0, 10.0, 0.0), walkable_pts=[(16.0, 10.0, 0.0)])
            self.assertIsNotNone(rec)
            self.assertEqual(rec['role'], 'conquest_beacon')

            p_bek = d3._ensure_player('BekHero', mark_dirty=True)
            p_bek['affiliations'] = ['hidden_beks']
            d3._save_players()

            # Validate ModMenuSpec across unaligned + aligned + map pages (pure ASCII, no em-dash)
            sent_menus = []
            orig_send = d3.send_remote_menu

            def _capture_menu(cid, spec, actions):
                settings_page._validate_spec(spec)
                self.assertNotIn('—', spec['title'])
                self.assertNotIn('—', spec['text'])
                sent_menus.append((cid, spec, actions))
                return orig_send(cid, spec, actions)

            d3.send_remote_menu = _capture_menu
            self.assertTrue(comlink_mod.open_conquest_beacon_menu(d3, 1, 'Unaligned', clients[0]))
            self.assertTrue(comlink_mod.open_conquest_beacon_menu(d3, 2, 'BekHero', clients[1]))
            self.assertTrue(comlink_mod.open_conquest_map_menu(d3, 2, 'BekHero', clients[1], page=0))
            self.assertTrue(comlink_mod.open_conquest_map_menu(d3, 2, 'BekHero', clients[1], page=1))
            self.assertEqual(len(sent_menus), 4)

            # Row 1 for unaligned refuses capture and preserves unaligned status
            _, _, un_acts = sent_menus[0]
            un_acts[0]()
            self.assertEqual(d3._ensure_player('Unaligned').get('affiliations', []), [])

            # Chat !conquest push distance check when beacon pos is far away
            d3.zone_conquest_beacon['pos'] = (60.0, 60.0, 0.0)
            h3.chats.clear()
            d3._handle_conquest_command('BekHero', clients[1], 'push')
            self.assertTrue(any('move closer' in c.lower() for c in h3.chats), h3.chats)

            # Move beacon close -> push succeeds
            d3.zone_conquest_beacon['pos'] = (16.0, 10.0, 0.0)
            d3._handle_conquest_command('BekHero', clients[1], 'push')
            snap = d3.conquest_mgr.get_territory('tar_m03aa')
            self.assertEqual(snap['challenger'], 'hidden_beks')
            self.assertGreater(snap['progress'], 0.0)

            # Party mob kill credits war pressure ONCE per mob kill, not Nx for N party members
            p3 = {'id': 1, 'leader': 'BekHero', 'members': ['BekHero', 'PartnerB']}
            d3.parties = {1: p3}
            pb = d3._ensure_player('PartnerB', mark_dirty=True)
            pb['affiliations'] = ['hidden_beks']
            c_all = [
                {'id': 2, 'guest': {'id': 102, 'name': 'BekHero', 'position': [15.5, 10.0, 0.0], 'hp': 50, 'maxHp': 50}},
                {'id': 3, 'guest': {'id': 103, 'name': 'PartnerB', 'position': [16.0, 10.0, 0.0], 'hp': 50, 'maxHp': 50}},
            ]
            before_prog = float(d3.conquest_mgr.get_territory('tar_m03aa')['progress'])
            d3._on_mob_killed({'name': 'Vulkar Pack'}, {'xp': 50, 'credits': 10}, c_all, c_all)
            after_prog = float(d3.conquest_mgr.get_territory('tar_m03aa')['progress'])
            # 1x WAR_KILL_BASE_PRESSURE * 1.6 underdog = 9.6 (not 19.2!)
            self.assertAlmostEqual(after_prog - before_prog, conquest_mod.WAR_KILL_BASE_PRESSURE * 1.6, places=2)

            # Cluster Coordinator RCON `conquest` integration
            def _fake_spawn(cfg, shard_dir):
                return dict(
                    proc=None,
                    host=_FakeGuestHost(zone_id=cfg.zone_id, players=[]),
                    log_handle=None,
                    runtime_dir=shard_dir,
                    control_port=0,
                )

            coord = cluster_mod.SandboxClusterCoordinator(
                root,
                root / 'cluster_state',
                sbx_srv.SandboxServerConfig(zone_id='tar_m02aa', bot_count=0),
                shard_spawner=_fake_spawn,
            )
            shard = coord.boot_gateway()
            self.assertIs(shard['daemon'].conquest_mgr, coord.conquest_mgr)
            rcon_res = coord.execute_rcon('conquest')
            self.assertTrue(rcon_res['ok'])
            self.assertIn('GALAXY WAR MAP', rcon_res['output_text'])
            status_snap = coord.write_cluster_status()
            self.assertIn('conquest', status_snap)
            shard['daemon'].shutdown()


def _chitin_utc_set(chitin_key: Path) -> set[str]:
    data = chitin_key.read_bytes()
    _, key_cnt, _, key_off = struct.unpack_from('<IIII', data, 8)
    utcs = set()
    for i in range(key_cnt):
        base = key_off + i * 22
        rtype = struct.unpack_from('<H', data, base + 16)[0]
        if rtype == 2027:
            utcs.add(data[base:base + 16].split(b'\x00', 1)[0].decode('ascii', 'ignore').lower())
    return utcs


class ConquestWorldEffectsTests(unittest.TestCase):
    def _make_daemon(self, root: Path, zone_id: str, clients=None, galaxy_mode='k1'):
        host = _FakeGuestHost(zone_id=zone_id, players=clients or [])
        cfg = sbx_srv.SandboxServerConfig(zone_id=zone_id, bot_count=0, galaxy_mode=galaxy_mode)
        d = sbx_srv.SandboxServerDaemon(root, host, root / 'server', cfg, seed=7)
        d._synced_order = {}
        return d, host

    def test_all_12_garrison_rosters_and_field_qms_verified_in_retail_chitin_key(self):
        self.assertEqual(set(conquest_mod.OCCUPYING_PATROL_ROSTERS.keys()), set(fac_mod.FACTION_BY_ID.keys()))
        self.assertEqual(set(conquest_mod.FIELD_QUARTERMASTER_UTCS.keys()), set(fac_mod.FACTION_BY_ID.keys()))
        k1_key = ROOT / 'test-install' / 'chitin.key'
        k2_key = ROOT / 'games' / 'k2' / 'chitin.key'
        if k1_key.is_file():
            k1_utcs = _chitin_utc_set(k1_key)
            for fid, by_ep in conquest_mod.OCCUPYING_PATROL_ROSTERS.items():
                for tpl in by_ep['k1']:
                    self.assertIn(tpl.lower(), k1_utcs, f'{fid} K1 patrol missing: {tpl}')
                self.assertIn(conquest_mod.FIELD_QUARTERMASTER_UTCS[fid]['k1'].lower(), k1_utcs, fid)
        if k2_key.is_file():
            k2_utcs = _chitin_utc_set(k2_key)
            for fid, by_ep in conquest_mod.OCCUPYING_PATROL_ROSTERS.items():
                for tpl in by_ep['k2']:
                    self.assertIn(tpl.lower(), k2_utcs, f'{fid} K2 patrol missing: {tpl}')
                self.assertIn(conquest_mod.FIELD_QUARTERMASTER_UTCS[fid]['k2'].lower(), k2_utcs, fid)

    def test_field_quartermaster_pricing_zero_arbitrage_and_rival_refusal(self):
        mults = (0.25, 0.5, 0.75, 1.0, 1.5, 2.0, 3.5, 5.0)
        catalog = econ_mod.catalog_for_epoch('k1') + econ_mod.catalog_for_epoch('k2')
        self.assertGreater(len(catalog), 10)
        for mult in mults:
            for item in catalog:
                gid = 'k2' if item in econ_mod.catalog_for_epoch('k2') else 'k1'
                sell_val = econ_mod.sell_value_for(item.resref, game_id=gid, price_multiplier=mult)
                for owner_spec in fac_mod.FACTIONS:
                    owner = owner_spec.faction_id
                    p_own, st_own, _ = econ_mod.field_quartermaster_price(
                        item, zone_owner=owner, player_faction=owner, game_id=gid, price_multiplier=mult,
                    )
                    self.assertEqual(st_own, 'owner_discount')
                    self.assertGreater(p_own, sell_val, f'Arbitrage leak on {item.resref}@{mult}x for {owner}')
                    p_prob, st_prob, _ = econ_mod.field_quartermaster_price(
                        item, zone_owner=owner, player_faction=owner, on_probation=True, game_id=gid, price_multiplier=mult,
                    )
                    self.assertEqual(st_prob, 'neutral_tariff')
                    self.assertGreaterEqual(p_prob, p_own)
                    p_hub, st_hub, _ = econ_mod.field_quartermaster_price(
                        item, zone_owner=owner, player_faction=owner, is_safe_or_hq=True, game_id=gid, price_multiplier=mult,
                    )
                    self.assertEqual(st_hub, 'standard')

                # Rival refusal
                p_riv, st_riv, msg_riv = econ_mod.field_quartermaster_price(
                    item, zone_owner='czerka_corp', player_faction='wookiee_resistance', game_id=gid, price_multiplier=mult,
                )
                self.assertIsNone(p_riv)
                self.assertEqual(st_riv, 'rival_refused')
                self.assertIn('refuses trade', msg_riv)

    def test_garrison_spawn_swap_harvest_yield_officer_warrant_and_occupation_resistance_quests(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = _make_fake_mod_root(Path(tmp) / 'mod')
            clients = [
                {'id': 1, 'name': 'CzOfficer', 'guest': {'id': 101, 'name': 'CzOfficer', 'level': 10, 'credits': 2000, 'position': [10.0, 10.0, 0.0], 'hp': 100, 'maxHp': 100}},
                {'id': 2, 'name': 'WookChall', 'guest': {'id': 102, 'name': 'WookChall', 'level': 10, 'credits': 2000, 'position': [12.0, 10.0, 0.0], 'hp': 100, 'maxHp': 100}},
            ]
            d, host = self._make_daemon(root, 'tar_m03aa', clients=clients, galaxy_mode='k1')
            p_cz = d._ensure_player('CzOfficer', mark_dirty=True)
            p_cz['affiliations'] = ['czerka_corp']
            p_cz['reputation'] = {'czerka_corp': 500}
            p_wk = d._ensure_player('WookChall', mark_dirty=True)
            p_wk['affiliations'] = ['wookiee_resistance']
            p_wk['reputation'] = {'wookiee_resistance': 120}
            d._save_players()

            conquest_mod.sync_zone_conquest_beacon(d, base_pt=(10.0, 10.0, 0.0), walkable_pts=[(15.0, 10.0, 0.0)])
            d.conquest_mgr.apply_beacon_action('tar_m03aa', 'CzOfficer', 'czerka_corp', delta=100.0, now=1000.0, bypass_cooldown=True)
            gar = conquest_mod.sync_zone_conquest_garrison(d, force_respawn=True)
            self.assertEqual(gar['owner'], 'czerka_corp')
            self.assertEqual(len(gar['patrol_ids']), 2)
            self.assertIsNotNone(gar['quartermaster'])
            self.assertTrue(any('coopsandbox npc_order ' in c and 'czerka_corp' in c for c in host.commands))
            self.assertTrue(any('coopsandbox interact_register ' in c and 'field_quartermaster' in c for c in host.commands))

            # Quartermaster menu: owner gets discount, rival is refused cleanly
            self.assertTrue(comlink_mod.open_field_quartermaster_menu(d, 1, 'CzOfficer', clients[0]))
            self.assertTrue(any('Discount' in c or 'Field Supplies' in c or 'QUARTERMASTER' in c for c in h_cmds(host)))
            self.assertTrue(comlink_mod.open_field_quartermaster_menu(d, 2, 'WookChall', clients[1]))
            self.assertTrue(any('refuses service to rival' in e for e in d.events))

            # +15% Warfront harvest bonus for owning faction vs blocked on Probation
            d.zone_craft_nodes = {'node_ore': {'id': 901, 'role': 'node_ore', 'family': 'ore', 'pos': [10.0, 10.0, 0.0], 'harvested_until': 0.0}}
            host.chats.clear()
            self.assertTrue(craft_mod.handle_node_harvest(d, 1, 'CzOfficer', clients[0], 'node_ore', now_ts=1000.0))
            self.assertTrue(any('[CONQUEST +15% YIELD' in ch for ch in host.chats), host.chats)
            with d.craft_mgr.lock:
                inv_cz = dict(d.craft_mgr._ensure_crafter_unlocked('CzOfficer'))
            qty_owner = sum(int(m.get('qty') or 0) for m in inv_cz['materials'])
            self.assertGreaterEqual(qty_owner, 3)

            # Probation strips +15% harvest yield bonus too (yield drops back to base 2)
            d.zone_craft_nodes['node_ore']['harvested_until'] = 0.0
            p_cz = d._ensure_player('CzOfficer', mark_dirty=True)
            fac_mod.record_censure_strike(p_cz, 'czerka_corp', 'prob_1')
            fac_mod.record_censure_strike(p_cz, 'czerka_corp', 'prob_2')
            d._dirty_players.add('CzOfficer')
            d._save_players()
            host.chats.clear()
            self.assertTrue(craft_mod.handle_node_harvest(d, 1, 'CzOfficer', clients[0], 'node_ore', now_ts=1500.0))
            self.assertFalse(any('[CONQUEST +15% YIELD' in ch for ch in host.chats), host.chats)
            with d.craft_mgr.lock:
                inv_cz_after = dict(d.craft_mgr._ensure_crafter_unlocked('CzOfficer'))
            qty_after = sum(int(m.get('qty') or 0) for m in inv_cz_after['materials'])
            self.assertEqual(qty_after - qty_owner, 2)
            p_cz = d._ensure_player('CzOfficer', refresh_from_disk=True, mark_dirty=True)
            fac_mod.complete_atonement_penance(p_cz, 'czerka_corp')
            d._dirty_players.add('CzOfficer')
            d._save_players()

            # Occupation vs Resistance quest framing without mutating active stages on territory flip
            zspec = sbx_mod.ZONE_BY_ID['tar_m03aa']
            occ_offers = story_mod.StoryDirector.compose_offers_for_player(p_cz, zspec, player_name='CzOfficer', zone_owner='czerka_corp')
            res_offers = story_mod.StoryDirector.compose_offers_for_player(p_wk, zspec, player_name='WookChall', zone_owner='czerka_corp')
            self.assertTrue(all(o['conquest_stance'] == 'occupation' for o in occ_offers))
            self.assertTrue(all(o['title'].startswith('[Occupation]') for o in occ_offers))
            self.assertTrue(all(o['conquest_stance'] == 'resistance' for o in res_offers))
            self.assertTrue(all(o['title'].startswith('[Resistance]') for o in res_offers))
            saved_stages = json.loads(json.dumps(res_offers[0]['stages']))
            # Flip zone to wookiee_resistance — already-accepted stage graphs remain completely intact
            d.conquest_mgr.apply_beacon_action('tar_m03aa', 'WookChall', 'wookiee_resistance', delta=100.0, now=9500.0, bypass_cooldown=True)
            self.assertEqual(res_offers[0]['stages'], saved_stages)

            # Officer Rally Warrant grants +20% capture speed and is blocked under Probation
            w_res = conquest_mod.apply_daemon_rally_warrant(d, 1, 'CzOfficer', clients[0], now_ts=17000.0)
            self.assertTrue(w_res['ok'], w_res)
            p_res = d.conquest_mgr.apply_beacon_action('tar_m03aa', 'CzOfficer', 'czerka_corp', delta=10.0, now=17050.0, bypass_cooldown=True)
            self.assertAlmostEqual(p_res['rally_mult'], 1.2, places=2)
            p_cz = d._ensure_player('CzOfficer', refresh_from_disk=True, mark_dirty=True)
            fac_mod.record_censure_strike(p_cz, 'czerka_corp', 'friendly_fire')
            fac_mod.record_censure_strike(p_cz, 'czerka_corp', 'friendly_fire_2')
            d._dirty_players.add('CzOfficer')
            d._save_players()
            blk_w = conquest_mod.apply_daemon_rally_warrant(d, 1, 'CzOfficer', clients[0], now_ts=19000.0)
            self.assertFalse(blk_w['ok'])
            self.assertEqual(blk_w['reason'], 'censure_probation')


def h_cmds(host):
    out = []
    for c in host.commands:
        if c.startswith('coopsandbox send_menu '):
            out.append(base64.b64decode(c.split()[-1]).decode('utf-8', 'ignore'))
    return out


if __name__ == '__main__':
    unittest.main()
