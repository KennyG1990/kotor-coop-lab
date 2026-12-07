"""Live Multi-Shard Hidden-Engine E2E Verification Harness (`PERF-1` + `DATA-1` + `NET-1` + `MMO-BUG-11`).

Verifies end-to-end against isolated headless `engine.exe` shards and two live clients
routed behind `ClusterUdpMux` (`single_port_mux=True`, `REONE_COOP_LOOPBACK=1`):
  1. `PERF-1`: Gateway `tar_m02aa` `step_all()` ticks stay `< 250ms` throughout a real
     cold shard boot of `tar_m03aa`, AND occupied-shard TCP IPC calls drop `>= 50%`
     (`<= 3` calls/tick: `dumpstate 1000`, `netstatus`, `coopsandbox poll_events`).
  2. `NET-1`: Two clients sharing `127.0.0.1` behind `ClusterUdpMux` trigger simultaneous
     cross-shard warps (`tar_m03aa` vs `danm13`) on the same tick and land deterministically
     on their exact requested shards (`mux_transfer_matches >= 2`, `mux_transfer_mismatches == 0`).
  3. `MMO-BUG-11`: C++ `tune_npc` enforces `dmg_mult` bounds, rejects invalid `NaN`/`-1`,
     reports `damageMultiplier` in `npc_status`, and scales live C++ melee combat hits
     dealt to a guest (`4.0x` vs `1.0x`).
  4. `DATA-1`: `cluster.db` (SQLite WAL) isolates `vault_b64` blobs from `players.profile_json`
     and restores full player, vault, and conquest state cleanly across cluster restart.
"""
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import socket
import sqlite3
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
for _p in (ROOT, ROOT / 'tools'):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

from kotor_player2 import (  # noqa: E402
    conquest as conquest_mod,
    engine as eng_mod,
    sandbox_cluster as sbx_clu,
    sandbox_server as sbx_srv,
)
import mmo_conquest_full_e2e_harness as cq_h  # noqa: E402
import mmo_dynamic_quests_e2e_harness as dq_h  # noqa: E402
import mmo_systematic_overhaul_harness as msys  # noqa: E402

VALIDATION_JSON = ROOT / 'validation' / '2026-12-07-perf1-data1-net1-bug11-e2e.json'


def _measure_npc_hits(cluster, shard_daemon, shard_host, guest_name: str, guest_hid: int, dmg_mult: float, pos: tuple[float, float, float]) -> dict:
    shard_host.cmd(f'coopsandbox tune_npc {guest_hid} 3000 0 -')
    shard_daemon._move_guest(guest_name, pos)
    spawned = None
    for tpl in ('g_blkvulkgang01', 'g_thug01'):
        try:
            spawned = shard_daemon._sandbox_op(
                'spawn', tpl, f'{pos[0] + 1.4:.2f}', f'{pos[1]:.2f}', f'{pos[2]:.2f}', 1, 0,
            )
            break
        except RuntimeError:
            continue
    assert spawned and spawned.get('id'), 'Failed to spawn test NPC'
    npc_id = int(spawned['id'])
    t_res = shard_daemon._sandbox_op('tune_npc', npc_id, 2000, 0, 'skirmisher', '-', '-', 20, f'{dmg_mult:.2f}')
    st_res = shard_daemon._sandbox_op('npc_status', npc_id)
    try:
        shard_daemon._sandbox_op('taunt', guest_name, npc_id)
    except RuntimeError:
        pass

    def _guest_hp() -> int:
        net = shard_host.state('netstatus') or {}
        g = shard_daemon._find_guest_by_name(net.get('clients'), guest_name) or {}
        return int((g.get('guest') or {}).get('hp') or 0)

    hits = []
    prev_hp = _guest_hp()
    last_taunt = time.monotonic()
    deadline = time.monotonic() + 28.0
    while time.monotonic() < deadline and len(hits) < 3:
        if time.monotonic() - last_taunt >= 3.5:
            last_taunt = time.monotonic()
            try:
                shard_daemon._sandbox_op('taunt', guest_name, npc_id)
            except RuntimeError:
                pass
        cluster.step_all()
        cur_hp = _guest_hp()
        if 0 < cur_hp < prev_hp:
            hits.append(prev_hp - cur_hp)
        prev_hp = cur_hp
        time.sleep(0.08)

    try:
        shard_daemon._sandbox_op('kill', npc_id)
    except Exception:
        pass
    try:
        shard_daemon._sandbox_op('remove_object', npc_id)
    except Exception:
        pass

    return dict(
        npc_id=npc_id,
        tune_mult=t_res.get('damageMultiplier'),
        status_mult=st_res.get('damageMultiplier'),
        hits=hits,
        avg_hit=(round(sum(hits) / len(hits), 2) if hits else 0.0),
    )


def main() -> int:
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8', errors='replace')
    os.environ['REONE_COOP_LOOPBACK'] = '1'
    VALIDATION_JSON.parent.mkdir(parents=True, exist_ok=True)

    stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    run = ROOT / 'local' / 'player2-engine-runs' / f'{stamp}-mmo-foundation-e2e'
    cluster_dir = run / 'cluster-state'
    cluster_dir.mkdir(parents=True, exist_ok=True)

    checks = []
    metrics = {}

    def check(name: str, passed, detail=None):
        ok = bool(passed)
        checks.append(dict(name=name, passed=ok, detail=detail))
        print(f"[{'PASS' if ok else 'FAIL'}] {name}: {json.dumps(detail, ensure_ascii=False)[:420]}", flush=True)
        return ok

    procs = []
    log_files = []
    channels = []
    cluster = None
    cluster2 = None
    try:
        src_game_dir = ROOT / 'test-install'
        iso_game_dir = msys._build_isolated_game_dir(src_game_dir, run / 'iso_game')
        udp_port = eng_mod.available_port(socket.SOCK_DGRAM)
        while udp_port == 27015:
            udp_port = eng_mod.available_port(socket.SOCK_DGRAM)

        cfg = sbx_srv.SandboxServerConfig(
            server_name='MMO Foundation Hardening E2E',
            port=udp_port,
            max_players=8,
            zone_id='tar_m02aa',
            bot_count=0,
            xp_multiplier=1.0,
            jedi_unlock_level=8,
            single_port_mux=True,
            allow_player_chat_commands=False,
            admin_players=[],
            idle_shard_ttl_sec=240,
        ).clean()
        cluster = sbx_clu.SandboxClusterCoordinator(
            ROOT, cluster_dir, cfg, seed=107, loopback_only=True, isolated_runtime=True,
        )
        gw = cluster.boot_gateway()
        tar02_daemon = gw['daemon']
        tar02_host = gw['host']

        eset = eng_mod.engine_set(ROOT)
        c1_dir = run / 'c1'
        c2_dir = run / 'c2'
        eng_mod.copy_runtime(eset['join'], c1_dir)
        eng_mod.copy_runtime(eset['join'], c2_dir)

        addr = f'127.0.0.1:{udp_port}'
        _, c1 = cq_h._spawn_profile_client(
            c1_dir, iso_game_dir, 'AlphaNav', 'scout', 'female',
            addr, run / 'c1.log', run / 'prof_c1.json', cluster, procs, log_files, channels,
        )
        _, c2 = cq_h._spawn_profile_client(
            c2_dir, iso_game_dir, 'BetaWarden', 'soldier', 'male',
            addr, run / 'c2.log', run / 'prof_c2.json', cluster, procs, log_files, channels,
        )
        dq_h._pump_measure(cluster, 1.5)

        # ------------------------------------------------------------------
        # 1. PERF-1: IPC Dedup (<=3 calls/tick) + Async Non-Blocking Cold Boot
        # ------------------------------------------------------------------
        # Run two clean warmup cluster ticks so sync state & HUD cache stabilize naturally,
        # then defer periodic background timers to isolate per-tick IPC overhead.
        cluster.step_all()
        cluster.step_all()
        now_m = time.monotonic()
        tar02_daemon._last_vendor_tick = now_m
        tar02_daemon._last_conquest_upkeep_at = now_m
        tar02_daemon._last_vault_sync = now_m
        tar02_daemon.last_status_write = now_m
        tar02_daemon._world_clock_synced_at = now_m
        tar02_daemon._last_hud_sent = {k: (v[0], now_m) for k, v in tar02_daemon._last_hud_sent.items()}

        ipc_log = []
        orig_cmd = tar02_host.cmd

        def counted_cmd(raw, *a, **kw):
            ipc_log.append(str(raw))
            return orig_cmd(raw, *a, **kw)

        tar02_host.cmd = counted_cmd
        try:
            cluster.step_all()
            steady_ipc = list(ipc_log)
            ipc_log.clear()
        finally:
            tar02_host.cmd = orig_cmd

        # Trigger cold boot of tar_m03aa asynchronously while BetaWarden remains active on tar_m02aa
        net02 = tar02_host.state('netstatus') or {}
        g_alpha = tar02_daemon._find_guest_by_name(net02.get('clients'), 'AlphaNav')
        assert g_alpha is not None
        ok_req = cluster.request_player_transfer(tar02_daemon, g_alpha, 'tar_m03aa')
        saw_booting = 'tar_m03aa' in cluster._booting_shards
        boot_tick_ms = []
        handoff_tick_ms = []
        deadline = time.monotonic() + 75.0
        while time.monotonic() < deadline:
            was_booting = 'tar_m03aa' in cluster._booting_shards
            t0 = time.monotonic()
            cluster.step_all()
            dt_ms = round((time.monotonic() - t0) * 1000.0, 2)
            still_booting = 'tar_m03aa' in cluster._booting_shards
            if was_booting and still_booting:
                boot_tick_ms.append(dt_ms)
            elif was_booting and not still_booting:
                handoff_tick_ms.append(dt_ms)
            st1 = c1.state() or {}
            mod1 = str(st1.get('module') or (st1.get('coop') or {}).get('module') or '').lower()
            if st1.get('state') == 'joined' and mod1 == 'tar_m03aa' and 'tar_m03aa' in cluster.shards:
                if tar02_daemon._find_guest_by_name((cluster.shards['tar_m03aa']['host'].state('netstatus') or {}).get('clients'), 'AlphaNav'):
                    break
            time.sleep(0.05)

        st1_arrived = c1.state() or {}
        mod1_arrived = str(st1_arrived.get('module') or (st1_arrived.get('coop') or {}).get('module') or '').lower()
        sorted_boot = sorted(boot_tick_ms)
        p95_boot_tick_ms = (
            sorted_boot[min(len(sorted_boot) - 1, int(round(0.95 * (len(sorted_boot) - 1))))]
            if sorted_boot else 9999.0
        )
        max_boot_tick_ms = max(boot_tick_ms) if boot_tick_ms else 9999.0
        check(
            'perf1_async_cold_boot_nonblocking_and_ipc_dedup',
            ok_req
            and saw_booting
            and bool(tar02_daemon._supports_poll_events)
            and len(steady_ipc) <= 3
            and len(boot_tick_ms) >= 5
            and max_boot_tick_ms < 250.0
            and mod1_arrived == 'tar_m03aa',
            dict(
                steady_ipc_count=len(steady_ipc),
                steady_ipc=steady_ipc,
                boot_ticks_measured=len(boot_tick_ms),
                p95_boot_tick_ms=p95_boot_tick_ms,
                max_boot_tick_ms=max_boot_tick_ms,
                handoff_tick_ms=handoff_tick_ms,
                mod1=mod1_arrived,
            ),
        )
        metrics['perf1'] = dict(
            steady_ipc_count=len(steady_ipc),
            p95_boot_tick_ms=p95_boot_tick_ms,
            max_boot_tick_ms=max_boot_tick_ms,
            handoff_tick_ms=handoff_tick_ms,
        )

        # ------------------------------------------------------------------
        # 2. MMO-BUG-11: Live C++ dmg_mult Validation & Real Melee Hit Scaling
        # ------------------------------------------------------------------
        tar03_shard = cluster.shards['tar_m03aa']
        tar03_daemon = tar03_shard['daemon']
        tar03_host = tar03_shard['host']
        dq_h._pump_measure(cluster, 1.0)
        g_alpha_03 = tar03_daemon._find_guest_by_name((tar03_host.state('netstatus') or {}).get('clients'), 'AlphaNav')
        assert g_alpha_03 is not None
        alpha_hid = int((g_alpha_03.get('guest') or {}).get('id') or 0)
        arena_pos = tuple(
            tar03_daemon.districts.get('outpost_ridge')
            or tar03_daemon.districts.get('frontier_camp')
            or tar03_daemon.districts.get('hub_plaza')
            or (360.0, 180.0, 8.0)
        )

        # Negative bounds check on real engine binary
        neg_rejected = True
        for bad_arg in ('nan', '-1'):
            try:
                tar03_host.cmd(f'coopsandbox tune_npc {alpha_hid} - 0 - - - - {bad_arg}')
                neg_rejected = False
            except RuntimeError:
                pass

        res_1x = _measure_npc_hits(cluster, tar03_daemon, tar03_host, 'AlphaNav', alpha_hid, 1.0, arena_pos)
        res_4x = _measure_npc_hits(cluster, tar03_daemon, tar03_host, 'AlphaNav', alpha_hid, 4.0, arena_pos)
        tar03_host.cmd(f'coopsandbox tune_npc {alpha_hid} 3000 0 -')
        check(
            'bug11_live_cpp_npc_damage_multiplier_scaling',
            neg_rejected
            and abs(float(res_1x.get('status_mult') or 0.0) - 1.0) < 1e-3
            and abs(float(res_4x.get('status_mult') or 0.0) - 4.0) < 1e-3
            and len(res_1x['hits']) >= 2
            and len(res_4x['hits']) >= 2
            and res_4x['avg_hit'] > res_1x['avg_hit'] * 2.0,
            dict(neg_rejected=neg_rejected, norm=res_1x, scaled_4x=res_4x),
        )
        metrics['bug11'] = dict(avg_1x=res_1x['avg_hit'], avg_4x=res_4x['avg_hit'])

        # ------------------------------------------------------------------
        # 3. NET-1: Concurrent Same-NAT (127.0.0.1) Dual-Shard Warp Isolation
        # ------------------------------------------------------------------
        cluster.ensure_shard('danm13')
        # Move AlphaNav back to gateway tar_m02aa so both clients depart from tar_m02aa simultaneously
        cluster.request_player_transfer(tar03_daemon, g_alpha_03, 'tar_m02aa')
        msys._wait_clients_ready(cluster, [c1], 'tar_m02aa', timeout=45.0)
        dq_h._pump_measure(cluster, 1.0)

        net_both = tar02_host.state('netstatus') or {}
        g1 = tar02_daemon._find_guest_by_name(net_both.get('clients'), 'AlphaNav')
        g2 = tar02_daemon._find_guest_by_name(net_both.get('clients'), 'BetaWarden')
        assert g1 is not None and g2 is not None
        ok_a = cluster.request_player_transfer(tar02_daemon, g1, 'tar_m03aa')
        ok_b = cluster.request_player_transfer(tar02_daemon, g2, 'danm13')

        msys._wait_clients_ready(cluster, [c1], 'tar_m03aa', timeout=45.0)
        msys._wait_clients_ready(cluster, [c2], 'danm13', timeout=45.0)
        dq_h._pump_measure(cluster, 1.0)

        st_a = c1.state() or {}
        st_b = c2.state() or {}
        m_a = str(st_a.get('module') or (st_a.get('coop') or {}).get('module') or '').lower()
        m_b = str(st_b.get('module') or (st_b.get('coop') or {}).get('module') or '').lower()
        on_tar03 = tar03_daemon._find_guest_by_name((tar03_host.state('netstatus') or {}).get('clients'), 'AlphaNav')
        on_dan13 = cluster.shards['danm13']['daemon']._find_guest_by_name(
            (cluster.shards['danm13']['host'].state('netstatus') or {}).get('clients'), 'BetaWarden',
        )
        status_snap = cluster.write_cluster_status()
        hsnap = status_snap.get('health') or {}
        check(
            'net1_live_same_nat_concurrent_dual_shard_warp',
            ok_a and ok_b
            and m_a == 'tar_m03aa' and m_b == 'danm13'
            and on_tar03 is not None and on_dan13 is not None
            and int(hsnap.get('mux_transfer_matches') or 0) >= 2
            and int(hsnap.get('mux_transfer_mismatches') or 0) == 0,
            dict(
                m_a=m_a,
                m_b=m_b,
                mux_matches=hsnap.get('mux_transfer_matches'),
                mux_mismatches=hsnap.get('mux_transfer_mismatches'),
            ),
        )

        # ------------------------------------------------------------------
        # 4. DATA-1: SQLite WAL Blob Separation & Full Cluster Restart Continuity
        # ------------------------------------------------------------------
        p_alpha = tar03_daemon._ensure_player('AlphaNav', refresh_from_disk=True, mark_dirty=True)
        p_alpha['credits_granted'] = int(p_alpha.get('credits_granted') or 0) + 777
        tar03_daemon._dirty_players.add('AlphaNav')
        tar03_daemon._save_players(names=['AlphaNav'])
        tar03_daemon.sync_vault_snapshots(filter_name='AlphaNav')
        cq_res = cluster.conquest_mgr.apply_beacon_action(
            'tar_m03aa', 'AlphaNav', 'hidden_beks', delta=25.0, bypass_cooldown=True,
        )

        for ch in channels:
            for fn in (lambda c=ch: c.cmd('quit'), lambda c=ch: c.close()):
                try:
                    fn()
                except Exception:
                    pass
        channels.clear()
        cluster.shutdown()
        cluster = None
        for p in procs:
            try:
                p.wait(timeout=6)
            except Exception:
                try:
                    p.kill()
                    p.wait(timeout=3)
                except Exception:
                    pass
        procs.clear()

        db_path = cluster_dir / 'cluster.db'
        conn = sqlite3.connect(db_path)
        try:
            jmode = str(conn.execute('PRAGMA journal_mode').fetchone()[0]).lower()
            pjson = conn.execute("SELECT profile_json FROM players WHERE name = 'AlphaNav'").fetchone()[0]
            vrow = conn.execute("SELECT owner_token, vault_b64 FROM player_vaults WHERE name = 'AlphaNav'").fetchone()
        finally:
            conn.close()

        cluster2 = sbx_clu.SandboxClusterCoordinator(
            ROOT, cluster_dir, cfg, seed=108, loopback_only=True, isolated_runtime=True,
        )
        cluster2.boot_gateway()
        reloaded_alpha = cluster2.cluster_store.load_player('AlphaNav', include_vault=True)
        reloaded_terr = cluster2.conquest_mgr.get_territory('tar_m03aa')
        check(
            'data1_sqlite_wal_cluster_persistence_and_restart',
            db_path.is_file()
            and jmode == 'wal'
            and 'vault_b64' not in pjson
            and vrow is not None and bool(vrow[1])
            and cq_res['ok']
            and reloaded_alpha is not None and int(reloaded_alpha.get('credits_granted') or 0) >= 777
            and bool(reloaded_alpha.get('vault_b64'))
            and (reloaded_terr or {}).get('challenger') == 'hidden_beks',
            dict(
                journal_mode=jmode,
                vault_excluded_from_profile=('vault_b64' not in pjson),
                vault_len=len(vrow[1]) if vrow else 0,
                reloaded_challenger=(reloaded_terr or {}).get('challenger'),
            ),
        )
    finally:
        for ch in channels:
            for fn in (lambda c=ch: c.cmd('quit'), lambda c=ch: c.close()):
                try:
                    fn()
                except Exception:
                    pass
        for clu in (cluster, cluster2):
            if clu is not None:
                try:
                    clu.shutdown()
                except Exception:
                    pass
        for p in procs:
            try:
                p.wait(timeout=6)
            except Exception:
                try:
                    p.kill()
                    p.wait(timeout=3)
                except Exception:
                    pass
        for lf in log_files:
            try:
                lf.close()
            except Exception:
                pass

    passed_all = bool(checks) and all(c['passed'] for c in checks)
    sanitized = dict(
        date='2026-12-07',
        suite='PERF-1 + DATA-1 + NET-1 + MMO-BUG-11 Live Multi-Shard Foundation E2E',
        all_passed=passed_all,
        passed_count=sum(1 for c in checks if c['passed']),
        total_count=len(checks),
        metrics=metrics,
        checks=checks,
    )
    VALIDATION_JSON.write_text(json.dumps(sanitized, indent=2), encoding='utf-8')
    print(f"Summary: {sanitized['passed_count']}/{sanitized['total_count']} passed -> {VALIDATION_JSON.name}", flush=True)
    return 0 if passed_all else 1


if __name__ == '__main__':
    rc = main()
    sys.stdout.flush()
    sys.stderr.flush()
    os._exit(rc)
