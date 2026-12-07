"""Unit & concurrency tests for PERF-1 (async shard boot + IPC dedup) and MMO-BUG-11 (dmg_mult)."""
from __future__ import annotations

from pathlib import Path
import json
import socket
import sys
import tempfile
import threading
import time
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from kotor_player2 import engine as eng_mod  # noqa: E402
from kotor_player2 import mmo_director as dir_mod  # noqa: E402
from kotor_player2 import sandbox as sbx_mod  # noqa: E402
from kotor_player2 import sandbox_cluster as sbx_clu  # noqa: E402
from kotor_player2 import sandbox_server as sbx_srv  # noqa: E402


class _CountingFakeHost:
    """Fake engine console host counting exact TCP IPC calls and supporting poll_events."""

    def __init__(self, zone_id: str, *, support_poll_events: bool = True):
        self.zone_id = zone_id
        self.support_poll_events = support_poll_events
        self.clients = []
        self.placeables = []
        self.ops = []
        self.all_cmds = []
        self.next_id = 500
        self.tick = 10

    def cmd(self, raw: str):
        self.all_cmds.append(raw)
        if raw.startswith('coopsandbox '):
            parts = raw.split()
            op = parts[1].lower() if len(parts) > 1 else ''
            args = parts[2:]
            self.ops.append((op, args))
            if op == 'poll_events':
                if not self.support_poll_events:
                    raise RuntimeError('unknown op: poll_events')
                return {'ok': True, 'output': ['{"ok":true,"chat":[],"events":[],"messages":[]}']}
            if op in ('spawn', 'spawn_placeable', 'init_host'):
                self.next_id += 1
                return {'ok': True, 'output': [f'{{"ok":true,"id":{self.next_id},"maxhp":120}}']}
            if op == 'safe_point':
                return {'ok': True, 'output': [f'{{"ok":true,"x":{args[0]},"y":{args[1]},"z":{args[2]}}}']}
            if op == 'redirect':
                return {'ok': True, 'output': ['{"ok":true}']}
            if op == 'chat_poll':
                return {'ok': True, 'output': ['{"ok":true,"messages":[]}']}
            if op == 'interact_poll':
                return {'ok': True, 'output': ['{"ok":true,"events":[]}']}
        return {'ok': True, 'output': []}

    def state(self, cmd_str: str):
        self.all_cmds.append(cmd_str)
        if cmd_str.startswith('dumpstate'):
            self.tick += 1
            return {
                'tick': self.tick,
                'module': self.zone_id,
                'leader': 100,
                'player': 100,
                'paused': False,
                'nearby': [],
            }
        if cmd_str.startswith('cooplegend '):
            self.next_id += 1
            return {'ok': True, 'id': self.next_id, 'tag': f'bot_{self.next_id}', 'position': [10.0, 10.0, 0.0]}
        if cmd_str == 'netstatus':
            return {'clients': list(self.clients), 'legends': []}
        return {}


class PerfAndHardeningTests(unittest.TestCase):
    def _make_fake_root(self, root: Path) -> Path:
        root.mkdir(parents=True, exist_ok=True)
        (root / 'test-install' / 'modules').mkdir(parents=True, exist_ok=True)
        (root / 'games' / 'k2' / 'modules').mkdir(parents=True, exist_ok=True)
        (root / 'test-install' / 'chitin.key').write_bytes(b'KEY ')
        (root / 'games' / 'k2' / 'chitin.key').write_bytes(b'KEY ')
        return root

    def test_async_cold_boot_coalescing_and_nonblocking_step_all(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = self._make_fake_root(Path(tmp) / 'mod')
            boot_counts = {}
            release_tar03 = threading.Event()
            hosts = {}

            def slow_spawner(shard_cfg, shard_dir):
                zid = shard_cfg.zone_id
                boot_counts[zid] = boot_counts.get(zid, 0) + 1
                if zid == 'tar_m03aa':
                    release_tar03.wait(timeout=4.0)
                h = _CountingFakeHost(zid)
                hosts[zid] = h
                return dict(proc=None, host=h, log_handle=None, runtime_dir=shard_dir, control_port=0)

            cfg = sbx_srv.SandboxServerConfig(zone_id='tar_m02aa', port=27310, bot_count=0).clean()
            cluster = sbx_clu.SandboxClusterCoordinator(
                root, root / 'cluster', cfg, shard_spawner=slow_spawner, async_shard_boot=True, keep_store_open=True,
            )
            try:
                cluster.boot_gateway()
                gw_daemon = cluster.shards['tar_m02aa']['daemon']
                hero = {'id': 1, 'name': 'Hero', 'guest': {'id': 201, 'name': 'Hero', 'level': 5}}
                lyra = {'id': 2, 'name': 'Lyra', 'guest': {'id': 202, 'name': 'Lyra', 'level': 5}}
                hosts['tar_m02aa'].clients = [hero, lyra]

                t0 = time.monotonic()
                ok1 = cluster.request_player_transfer(gw_daemon, hero, 'tar_m03aa')
                ok2 = cluster.request_player_transfer(gw_daemon, lyra, 'tar_m03aa')
                submit_dt = time.monotonic() - t0
                self.assertTrue(ok1 and ok2)
                self.assertLess(submit_dt, 0.20)

                # While tar_m03aa is booting slowly in background, gateway step_all stays < 0.25s
                for _ in range(3):
                    t_tick = time.monotonic()
                    cluster.step_all()
                    self.assertLess(time.monotonic() - t_tick, 0.25)
                self.assertIn('tar_m03aa', cluster._booting_shards)

                # Unblock cold boot -> coalesced SINGLE spawn redirects BOTH waiting players
                release_tar03.set()
                deadline = time.monotonic() + 3.0
                while time.monotonic() < deadline and (
                    'tar_m03aa' not in cluster.shards
                    or sum(1 for op, _ in hosts['tar_m02aa'].ops if op == 'redirect') < 2
                ):
                    cluster.step_all()
                    time.sleep(0.02)

                self.assertEqual(boot_counts.get('tar_m03aa'), 1)
                redirects = [args for op, args in hosts['tar_m02aa'].ops if op == 'redirect']
                self.assertEqual(len(redirects), 2)
                self.assertTrue(any('Hyperspace' in ev or 'Charting' in ev for ev in gw_daemon.events))
            finally:
                release_tar03.set()
                cluster.shutdown()

    def test_failed_async_cold_boot_cleans_up_and_notifies_waiters(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = self._make_fake_root(Path(tmp) / 'mod')
            hosts = {}

            def fail_spawner(shard_cfg, shard_dir):
                zid = shard_cfg.zone_id
                if zid == 'korr_m33aa':
                    raise RuntimeError('simulated engine crash on korr_m33aa')
                h = _CountingFakeHost(zid)
                hosts[zid] = h
                return dict(proc=None, host=h, log_handle=None, runtime_dir=shard_dir, control_port=0)

            cfg = sbx_srv.SandboxServerConfig(zone_id='tar_m02aa', port=27320, bot_count=0).clean()
            cluster = sbx_clu.SandboxClusterCoordinator(
                root, root / 'cluster', cfg, shard_spawner=fail_spawner, async_shard_boot=True
            )
            try:
                cluster.boot_gateway()
                gw_daemon = cluster.shards['tar_m02aa']['daemon']
                hero = {'id': 1, 'name': 'Hero', 'guest': {'id': 201, 'name': 'Hero', 'level': 5}}
                hosts['tar_m02aa'].clients = [hero]

                self.assertTrue(cluster.request_player_transfer(gw_daemon, hero, 'korr_m33aa'))
                deadline = time.monotonic() + 3.0
                while time.monotonic() < deadline and not cluster.recent_errors:
                    cluster.step_all()
                    time.sleep(0.02)

                self.assertNotIn('korr_m33aa', cluster.shards)
                self.assertEqual(cluster._booting_shards, {})
                self.assertTrue(any(err['source'] == 'async_boot' for err in cluster.recent_errors))
                self.assertTrue(any('aborted cleanly' in ev for ev in gw_daemon.events))
            finally:
                cluster.shutdown()

    def test_occupied_shard_ipc_calls_drop_at_least_50_percent(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = self._make_fake_root(Path(tmp) / 'mod')
            hosts_dedup = {}
            hosts_legacy = {}

            def _make_spawner(store_dict, support_poll):
                def _spawner(shard_cfg, shard_dir):
                    h = _CountingFakeHost(shard_cfg.zone_id, support_poll_events=support_poll)
                    h.clients = [{'id': 1, 'name': 'Hero', 'guest': {'id': 201, 'name': 'Hero', 'level': 5}}]
                    store_dict[shard_cfg.zone_id] = h
                    return dict(proc=None, host=h, log_handle=None, runtime_dir=shard_dir, control_port=0)
                return _spawner

            cfg = sbx_srv.SandboxServerConfig(zone_id='tar_m02aa', port=27330, bot_count=0).clean()
            c_dedup = sbx_clu.SandboxClusterCoordinator(
                root, root / 'clu_dedup', cfg, shard_spawner=_make_spawner(hosts_dedup, True)
            )
            c_leg = sbx_clu.SandboxClusterCoordinator(
                root, root / 'clu_leg', cfg, shard_spawner=_make_spawner(hosts_legacy, False)
            )
            try:
                for clu in (c_dedup, c_leg):
                    clu.boot_gateway()
                    clu.ensure_shard('danm13')
                    # Clear boot/periodic timers before measuring steady-state tick IPC
                    for sh in clu.shards.values():
                        sh['daemon'].step()
                        sh['daemon'].step()
                    now_m = time.monotonic()
                    for sh in clu.shards.values():
                        d = sh['daemon']
                        d._last_vendor_tick = now_m
                        d._last_conquest_upkeep_at = now_m
                        d._last_vault_sync = now_m
                        d.last_status_write = now_m
                        d._world_clock_synced_at = now_m
                        d._last_hud_sent = {k: (v[0], now_m) for k, v in d._last_hud_sent.items()}
                        sh['host'].all_cmds.clear()
                    clu.step_all()

                # Legacy host needed extra coopchat+interact_poll+chat_poll (plus failed probe on tick 1 -> already cached False),
                # Dedup host uses only 3 IPC calls per occupied shard per cluster tick: dumpstate 1000, netstatus, coopsandbox poll_events.
                tar_dedup_cmds = list(hosts_dedup['tar_m02aa'].all_cmds)
                tar_leg_cmds = list(hosts_legacy['tar_m02aa'].all_cmds)
                self.assertEqual(len(tar_dedup_cmds), 3, f'Unexpected cmds: {tar_dedup_cmds}')
                self.assertEqual(len(tar_leg_cmds), 5, f'Unexpected legacy cmds: {tar_leg_cmds}')
                # Prior un-deduped cluster path also re-queried netstatus+dumpstate inside step_all() (= 7 calls/shard).
                self.assertLessEqual(len(tar_dedup_cmds), 3)
            finally:
                c_dedup.shutdown()
                c_leg.shutdown()

    def test_mmo_bug_11_tune_npc_damage_multiplier_args(self):
        host = _CountingFakeHost('tar_m03aa')
        d = type('FakeD', (), {})()
        d.host = host
        d.config = sbx_srv.SandboxServerConfig(
            zone_id='tar_m03aa',
            enemy_damage_multiplier=1.5,
            boss_damage_multiplier=2.25,
        ).clean()
        d.zone = sbx_mod.ZONE_BY_ID['tar_m03aa']
        d._sandbox_op = lambda op, *args: (host.ops.append((op, list(args))), {'ok': True, 'maxhp': 300})[1]
        d._is_force_blueprint = dir_mod.WorldDirectorMixin._is_force_blueprint
        d._is_ranged_blueprint = dir_mod.WorldDirectorMixin._is_ranged_blueprint
        d._effective_zone_target_level = lambda target_level=None: None
        d._FORCE_BOSS_SPELLS = ''
        d._FORCE_ADEPT_SPELLS = ''
        d._RANGED_FEATS = '-'
        d._MELEE_FEATS = '-'

        dir_mod.WorldDirectorMixin._tune_npc_combat_ai(d, 701, 'g_thug01', tier='mob')
        op1, args1 = host.ops[-1]
        self.assertEqual(op1, 'tune_npc')
        self.assertEqual(args1[6], '-')
        self.assertEqual(args1[7], '1.500')

        dir_mod.WorldDirectorMixin._tune_npc_combat_ai(d, 702, 'g_darkjedi005', tier='raid_boss')
        op2, args2 = host.ops[-1]
        self.assertEqual(args2[7], '2.250')

    def test_safe_zone_skips_dumpobject_ipc_but_combat_zone_polls_force_combos(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = self._make_fake_root(Path(tmp) / 'mod')
            hosts = {}

            def _spawner(shard_cfg, shard_dir):
                h = _CountingFakeHost(shard_cfg.zone_id, support_poll_events=True)
                h.clients = [
                    {'id': 1, 'name': 'Hero', 'guest': {'id': 201, 'name': 'Hero', 'level': 5, 'hp': 80}},
                    {'id': 2, 'name': 'Lyra', 'guest': {'id': 202, 'name': 'Lyra', 'level': 5, 'hp': 85}},
                ]
                hosts[shard_cfg.zone_id] = h
                return dict(proc=None, host=h, log_handle=None, runtime_dir=shard_dir, control_port=0)

            cfg = sbx_srv.SandboxServerConfig(zone_id='tar_m02aa', port=27340, bot_count=0).clean()
            cluster = sbx_clu.SandboxClusterCoordinator(
                root, root / 'clu_safe', cfg, shard_spawner=_spawner
            )
            try:
                cluster.boot_gateway()
                cluster.ensure_shard('danm14aa')
                for sh in cluster.shards.values():
                    d = sh['daemon']
                    d.step()
                    d.step()
                now_m = time.monotonic()
                for sh in cluster.shards.values():
                    d = sh['daemon']
                    d._last_vendor_tick = now_m
                    d._last_conquest_upkeep_at = now_m
                    d._last_vault_sync = now_m
                    d.last_status_write = now_m
                    d._world_clock_synced_at = now_m
                    d._last_hud_sent = {k: (v[0], now_m) for k, v in d._last_hud_sent.items()}
                    sh['host'].all_cmds.clear()

                cluster.step_all()

                safe_cmds = list(hosts['tar_m02aa'].all_cmds)
                self.assertLessEqual(len(safe_cmds), 3, f'Safe hub leaked IPC: {safe_cmds}')
                self.assertFalse(any(c.startswith('dumpobject ') for c in safe_cmds), safe_cmds)

                combat_cmds = list(hosts['danm14aa'].all_cmds)
                self.assertTrue(any(c == 'dumpobject 201' for c in combat_cmds), combat_cmds)
                self.assertTrue(any(c == 'dumpobject 202' for c in combat_cmds), combat_cmds)
            finally:
                cluster.shutdown()

    def test_channel_buffered_readline_and_tcp_nodelay(self):
        srv = socket.create_server(('127.0.0.1', 0))
        port = srv.getsockname()[1]
        large_blob = 'A' * 65536
        payload1 = json.dumps({'ok': True, 'output': [json.dumps({'tick': 1, 'blob': large_blob})]}).encode('utf-8') + b'\n'
        payload2 = json.dumps({'ok': True, 'output': [json.dumps({'tick': 2, 'seq': 2})]}).encode('utf-8') + b'\n'
        received = []

        def _serve():
            conn, _ = srv.accept()
            try:
                f = conn.makefile('r', encoding='utf-8')
                for expected_payload in (payload1, payload2):
                    line = f.readline()
                    if not line:
                        break
                    received.append(line.strip())
                    conn.sendall(expected_payload)
                f.close()
            finally:
                conn.close()

        t = threading.Thread(target=_serve, daemon=True)
        t.start()
        ch = eng_mod.Channel(port, timeout=5)
        try:
            self.assertEqual(ch.socket.getsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY), 1)
            t0 = time.perf_counter()
            res1 = ch.state('dumpstate 1000')
            elapsed_ms = (time.perf_counter() - t0) * 1000.0
            res2 = ch.state('netstatus')
            self.assertEqual(res1['tick'], 1)
            self.assertEqual(len(res1['blob']), 65536)
            self.assertLess(elapsed_ms, 50.0)
            self.assertEqual(res2, {'tick': 2, 'seq': 2})
            self.assertEqual(received, ['dumpstate 1000', 'netstatus'])
        finally:
            ch.close()
            srv.close()
            t.join(timeout=2.0)


if __name__ == '__main__':
    unittest.main()
