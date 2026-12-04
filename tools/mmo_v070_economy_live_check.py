"""Live 2-Player Hidden-Engine Verification Harness for Wave 1 (v0.7.0) Economy & Galactic Comlink:
  1. Unified Galactic Comlink (`!menu`) opens ModMenuScreen + visual frame capture `qa-v070-comlink.png`.
  2. Verified Vendor `!buy medpac 2` & `!sell` + fail-closed refusal of equipped gear sale.
  3. Atomic 2-Player `!trade` credit & item swap on shared K1 `tar_m02aa` shard.
  4. Credit-funded `!respec confirm` keeping XP & gear while resetting to Level 1.
  5. Live `coopsandbox taunt` (`!taunt`) pulling hostile NPC target onto `EcoP1`.
  6. Persistent Cross-Epoch `!bank` (deposit in K1 `tar_m02aa`, ferry via `ebo_m12aa` to K2 `301nar`, withdraw in K2).
"""
from __future__ import annotations

from datetime import datetime, timezone
import json
import os
from pathlib import Path
import socket
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'tools'))

import mmo_combined_k1_k2_poc_harness as poc_h  # noqa: E402
import mmo_systematic_overhaul_harness as mmo_h  # noqa: E402
from kotor_player2 import (  # noqa: E402
    engine as eng_mod,
    sandbox_cluster as sbx_clu,
    sandbox_server as sbx_srv,
)
from kotor_player2.profile import ProfileStore  # noqa: E402

ARTIFACT_DIR = Path(
    os.environ.get('KOTOR_ARTIFACT_DIR')
    or r'C:\Users\Moshi\.gemini\antigravity\brain\c1eab47f-b606-4466-bfe0-00e2542f8193'
)
SHOT_COMLINK = ARTIFACT_DIR / 'qa-v070-comlink.png'
SCRATCH_REPORT = ARTIFACT_DIR / 'scratch' / 'mmo_v070_economy_live_report.json'


def _pump(cluster, seconds: float = 1.0, step_sleep: float = 0.16):
    deadline = time.monotonic() + float(seconds)
    while time.monotonic() < deadline:
        cluster.step_all()
        time.sleep(step_sleep)


def _wait_cond(cluster, fn, timeout: float = 12.0, step_sleep: float = 0.15):
    deadline = time.monotonic() + float(timeout)
    while time.monotonic() < deadline:
        cluster.step_all()
        if fn():
            return True
        time.sleep(step_sleep)
    return False


def _host_json(host_ch: eng_mod.Channel, cmd_text: str) -> dict:
    res = host_ch.cmd(cmd_text) or {}
    out = res.get('output') or []
    if not out:
        return {}
    try:
        parsed = json.loads(out[-1])
        return parsed if isinstance(parsed, dict) else {}
    except (ValueError, TypeError):
        return {}


def _inv(host_ch: eng_mod.Channel, who: str) -> tuple[int, list[dict]]:
    res = _host_json(host_ch, f'coopsandbox inventory {who}')
    return int(res.get('credits') or 0), [x for x in (res.get('items') or ()) if isinstance(x, dict)]


def _bag_count(items: list[dict], resref: str) -> int:
    rr = resref.lower()
    return sum(int(it.get('stack') or 1) for it in items if not it.get('equipped') and str(it.get('resref') or '').lower() == rr)


def _find_guest_ids(host_ch: eng_mod.Channel, pname: str) -> tuple[int, int]:
    net = host_ch.state('netstatus') or {}
    for c in (net.get('clients') or ()):
        g = c.get('guest') or {}
        name = str(g.get('name') or c.get('name') or '')
        if name.lower() == pname.lower():
            return int(c.get('id') or 0), int(g.get('id') or 0)
    return 0, 0


def main():
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8', errors='replace')
    os.environ['REONE_COOP_LOOPBACK'] = '1'
    stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    run = ROOT / 'local' / 'player2-engine-runs' / f'{stamp}-v070-economy-live'
    cluster_dir = run / 'cluster-state'
    cluster_dir.mkdir(parents=True, exist_ok=True)

    checks = []

    def check(name, passed, detail=None):
        ok = bool(passed)
        checks.append(dict(name=name, passed=ok, detail=detail))
        print(f"[{'PASS' if ok else 'FAIL'}] {name}: {json.dumps(detail, ensure_ascii=False)[:320]}", flush=True)
        return ok

    procs, log_files, channels = [], [], []
    cluster = None
    try:
        eset = eng_mod.engine_set(ROOT)
        iso_k1 = mmo_h._build_isolated_game_dir(ROOT / 'test-install', run / 'isolated-k1')
        iso_k2 = mmo_h._build_isolated_game_dir(ROOT / 'games' / 'k2', run / 'isolated-k2')

        udp_port = eng_mod.available_port(socket.SOCK_DGRAM)
        while 27000 <= udp_port <= 27045:
            udp_port = eng_mod.available_port(socket.SOCK_DGRAM)

        cfg = sbx_srv.SandboxServerConfig(
            server_name='v0.7.0 Economy Live QA',
            port=udp_port,
            max_players=8,
            galaxy_mode='combined',
            zone_id='tar_m02aa',
            bot_count=0,
            xp_multiplier=1.0,
            authoritative_vault=True,
            enforce_raid_level_gate=False,
            shard_port_span=14,
            single_port_mux=False,
        ).clean()

        cluster = sbx_clu.SandboxClusterCoordinator(
            ROOT, cluster_dir, cfg,
            seed=7107, loopback_only=True, isolated_runtime=True,
            game_dir=iso_k1, k2_game_dir=iso_k2,
        )
        gw = cluster.boot_gateway()
        gw_host = gw['host']
        gw_daemon = gw['daemon']

        c1_dir = run / 'c1'
        c2_dir = run / 'c2'
        eng_mod.copy_runtime(eset['join'], c1_dir)
        eng_mod.copy_runtime(eset['join'], c2_dir)

        _p1, c1 = poc_h._launch_combined_client(
            c1_dir, iso_k1, iso_k2, 'EcoP1', f'127.0.0.1:{udp_port}',
            run / 'c1_EcoP1', cluster, procs, log_files, channels,
        )
        eng_mod.wait_for(c1.state, lambda st: st.get('state') == 'joined', timeout=40)
        if not (c1.state().get('guest') or {}).get('sent'):
            prof1 = ProfileStore(run / 'profile_c1.json')
            prio1 = list(prof1.snapshot()['build']['skill_priority'])
            prof1.configure({'name': 'EcoP1', 'build': {'class_name': 'soldier', 'gender': 'male', 'skill_priority': prio1}})
            eng_mod.create_guest(c1, prof1.snapshot())

        _p2, c2 = poc_h._launch_combined_client(
            c2_dir, iso_k1, iso_k2, 'EcoP2', f'127.0.0.1:{udp_port}',
            run / 'c2_EcoP2', cluster, procs, log_files, channels,
        )
        eng_mod.wait_for(c2.state, lambda st: st.get('state') == 'joined', timeout=40)
        if not (c2.state().get('guest') or {}).get('sent'):
            prof2 = ProfileStore(run / 'profile_c2.json')
            prio2 = list(prof2.snapshot()['build']['skill_priority'])
            prof2.configure({'name': 'EcoP2', 'build': {'class_name': 'scout', 'gender': 'female', 'skill_priority': prio2}})
            eng_mod.create_guest(c2, prof2.snapshot())

        poc_h._wait_epoch_ready(cluster, c1, 'tar_m02aa', 'k1', timeout=60.0)
        poc_h._wait_epoch_ready(cluster, c2, 'tar_m02aa', 'k1', timeout=60.0)
        _pump(cluster, 1.0)

        # 1. Unified Galactic Comlink (!menu) + OpenGL Screenshot Capture
        before_menus = int(gw_daemon.menus_opened)
        c1.cmd('coopsay !menu')
        opened = _wait_cond(cluster, lambda: int(gw_daemon.menus_opened) > before_menus, timeout=10.0)
        _pump(cluster, 1.0)
        shot_info = mmo_h._capture_png(c1, c1_dir, 'shot_v070_comlink', SHOT_COMLINK)
        ds_menu = c1.state('dumpstate') or {}
        try:
            c1.cmd('click BTN_BACK')
        except RuntimeError:
            pass
        _pump(cluster, 0.5)
        check(
            'galactic_comlink_menu_open_and_visual_frame',
            opened and shot_info['bytes'] > 25000 and max(shot_info['mean_rgb']) > 10,
            dict(menus_opened=gw_daemon.menus_opened, screen=ds_menu.get('screen'), shot=shot_info),
        )

        # 2. Vendor !buy & !sell + Equipped Protection
        gw_host.cmd('coopsandbox grant EcoP1 0 1000 -')
        _pump(cluster, 0.5)
        cr0, items0 = _inv(gw_host, 'EcoP1')
        eq_item = next((it for it in items0 if it.get('equipped')), None)
        eq_rr = str((eq_item or {}).get('resref') or 'g_a_clothes01')
        med0 = _bag_count(items0, 'g_i_medeqpmnt01')

        c1.cmd('coopsay !buy medpac 2')
        _wait_cond(cluster, lambda: _bag_count(_inv(gw_host, 'EcoP1')[1], 'g_i_medeqpmnt01') >= med0 + 2, timeout=10.0)
        cr_buy, items_buy = _inv(gw_host, 'EcoP1')

        # Attempt to sell equipped item -> fail closed (credits unchanged, equipped kept)
        c1.cmd(f'coopsay !sell {eq_rr} 1')
        _pump(cluster, 0.9)
        cr_eq_try, items_eq_try = _inv(gw_host, 'EcoP1')
        eq_kept = any(it.get('equipped') and str(it.get('resref') or '').lower() == eq_rr.lower() for it in items_eq_try)

        # Sell 1 unequipped medpac -> -1 medpac, +20 cr
        c1.cmd('coopsay !sell medpac 1')
        _wait_cond(cluster, lambda: _bag_count(_inv(gw_host, 'EcoP1')[1], 'g_i_medeqpmnt01') == med0 + 1, timeout=10.0)
        cr_sell, items_sell = _inv(gw_host, 'EcoP1')
        check(
            'vendor_buy_sell_and_equipped_refusal',
            cr_buy == cr0 - 80
            and _bag_count(items_buy, 'g_i_medeqpmnt01') == med0 + 2
            and cr_eq_try == cr_buy
            and eq_kept
            and cr_sell == cr_buy + 20
            and _bag_count(items_sell, 'g_i_medeqpmnt01') == med0 + 1,
            dict(cr0=cr0, cr_buy=cr_buy, cr_sell=cr_sell, med_sell=_bag_count(items_sell, 'g_i_medeqpmnt01')),
        )

        # 3. Atomic 2-Player !trade (EcoP1 gives 100cr + 1 medpac, EcoP2 gives 50cr)
        gw_host.cmd('coopsandbox grant EcoP2 0 500 -')
        _pump(cluster, 0.5)
        p1_cr0, p1_it0 = _inv(gw_host, 'EcoP1')
        p2_cr0, p2_it0 = _inv(gw_host, 'EcoP2')
        c1.cmd('coopsay !trade EcoP2')
        _pump(cluster, 0.5)
        c1.cmd('coopsay !trade credits 100')
        _pump(cluster, 0.4)
        c1.cmd('coopsay !trade add medpac 1')
        _pump(cluster, 0.4)
        c2.cmd('coopsay !trade credits 50')
        _pump(cluster, 0.4)
        c1.cmd('coopsay !trade confirm')
        _pump(cluster, 0.4)
        c2.cmd('coopsay !trade confirm')
        _wait_cond(cluster, lambda: gw_daemon.trade_mgr.get_session('EcoP1') is None, timeout=10.0)
        _pump(cluster, 0.4)
        p1_cr1, p1_it1 = _inv(gw_host, 'EcoP1')
        p2_cr1, p2_it1 = _inv(gw_host, 'EcoP2')
        check(
            'two_player_atomic_trade',
            p1_cr1 == p1_cr0 - 50
            and p2_cr1 == p2_cr0 + 50
            and _bag_count(p1_it1, 'g_i_medeqpmnt01') == _bag_count(p1_it0, 'g_i_medeqpmnt01') - 1
            and _bag_count(p2_it1, 'g_i_medeqpmnt01') == _bag_count(p2_it0, 'g_i_medeqpmnt01') + 1,
            dict(p1_cr=(p1_cr0, p1_cr1), p2_cr=(p2_cr0, p2_cr1), p2_med=_bag_count(p2_it1, 'g_i_medeqpmnt01')),
        )

        # 4. Credit-Funded !respec confirm
        gw_host.cmd('coopsandbox set_level EcoP1 5')
        gw_host.cmd('coopsandbox grant EcoP1 0 2000 -')
        _pump(cluster, 0.6)
        cr_pre_respec, _ = _inv(gw_host, 'EcoP1')
        c1.cmd('coopsay !respec confirm')
        def _respec_done():
            net = gw_host.state('netstatus') or {}
            for c in (net.get('clients') or ()):
                g = c.get('guest') or {}
                if (g.get('name') or c.get('name') or '').lower() == 'ecop1':
                    return int(g.get('level') or 0) == 1
            return False
        respec_lv1 = _wait_cond(cluster, _respec_done, timeout=10.0)
        cr_post_respec, items_post_respec = _inv(gw_host, 'EcoP1')
        net_after_respec = gw_host.state('netstatus') or {}
        xp_after_respec = 0
        for ce in (net_after_respec.get('clients') or ()):
            g = ce.get('guest') or {}
            if (g.get('name') or ce.get('name') or '').lower() == 'ecop1':
                xp_after_respec = int(g.get('xp') or 0)
        check(
            'credit_respec_preserves_xp_and_gear',
            respec_lv1
            and cr_post_respec == cr_pre_respec - 1250
            and xp_after_respec >= 10000
            and any(it.get('equipped') for it in items_post_respec),
            dict(respec_lv1=respec_lv1, cr=(cr_pre_respec, cr_post_respec), xp=xp_after_respec),
        )

        # 5. Live coopsandbox taunt + !taunt
        _cid1, gid1 = _find_guest_ids(gw_host, 'EcoP1')
        p1_pos = next(
            ((c.get('guest') or {}).get('position') for c in (net_after_respec.get('clients') or ())
             if ((c.get('guest') or {}).get('name') or c.get('name') or '').lower() == 'ecop1'),
            [0.0, 0.0, 0.0],
        )
        sp_res = _host_json(
            gw_host,
            f'coopsandbox spawn g_blkvulkgang01 {float(p1_pos[0]) + 4.0:.2f} {float(p1_pos[1]):.2f} {float(p1_pos[2]):.2f} 1 120',
        )
        npc_id = int(sp_res.get('id') or 0)
        taunt_res = _host_json(gw_host, f'coopsandbox taunt EcoP1 {npc_id}') if npc_id > 0 else {}
        if npc_id > 0:
            gw_daemon.camps.append({'name': 'TauntTarget', 'anchor': list(p1_pos), 'mobs': {npc_id: {'hp': 120}}, 'slots': [], 'templates': []})
            c1.cmd('coopsay !taunt')
            _pump(cluster, 0.6)
        check(
            'live_coopsandbox_taunt_pull',
            npc_id > 0 and bool(taunt_res.get('ok')) and int(taunt_res.get('target_cid') or 0) == gid1,
            dict(npc_id=npc_id, gid1=gid1, taunt_res=taunt_res),
        )

        # 6. Persistent Cross-Epoch !bank (Deposit on K1 -> Ferry to K2 301nar -> Withdraw on K2)
        c1.cmd('coopsay !buy medpac 1')
        _wait_cond(cluster, lambda: _bag_count(_inv(gw_host, 'EcoP1')[1], 'g_i_medeqpmnt01') >= 1, timeout=10.0)
        c1.cmd('coopsay !bank deposit 200')
        _wait_cond(cluster, lambda: int(gw_daemon._ensure_player('EcoP1').get('bank_credits') or 0) == 200, timeout=10.0)
        c1.cmd('coopsay !bank deposit medpac 1')
        _wait_cond(cluster, lambda: len(gw_daemon._ensure_player('EcoP1').get('bank_items') or ()) == 1, timeout=10.0)

        c1.cmd('coopsay !travel ebo_m12aa')
        poc_h._wait_epoch_ready(cluster, c1, 'ebo_m12aa', 'k1', timeout=75.0)
        c1.cmd('coopsay !travel 301nar')
        poc_h._wait_epoch_ready(cluster, c1, '301nar', 'k2', timeout=85.0)
        _pump(cluster, 1.0)
        nar_shard = cluster.shards['301nar']
        nar_host = nar_shard['host']
        nar_daemon = nar_shard['daemon']

        k2_cr0, k2_it0 = _inv(nar_host, 'EcoP1')
        k2_med0 = _bag_count(k2_it0, 'g_i_medeqpmnt01')
        c1.cmd('coopsay !bank')
        _pump(cluster, 0.4)
        c1.cmd('coopsay !bank withdraw 100')
        _wait_cond(cluster, lambda: int(nar_daemon._ensure_player('EcoP1').get('bank_credits') or 0) == 100, timeout=10.0)
        c1.cmd('coopsay !bank withdraw medpac 1')
        _wait_cond(cluster, lambda: len(nar_daemon._ensure_player('EcoP1').get('bank_items') or ()) == 0, timeout=10.0)
        k2_cr1, k2_it1 = _inv(nar_host, 'EcoP1')
        k2_med1 = _bag_count(k2_it1, 'g_i_medeqpmnt01')
        check(
            'cross_epoch_k1_to_k2_persistent_bank',
            k2_cr1 == k2_cr0 + 100
            and k2_med1 == k2_med0 + 1
            and int(nar_daemon._ensure_player('EcoP1').get('bank_credits') or 0) == 100,
            dict(k2_cr=(k2_cr0, k2_cr1), k2_med=(k2_med0, k2_med1)),
        )

        report = dict(
            version='v0.7.0-wave1',
            timestamp_utc=datetime.now(timezone.utc).isoformat(),
            passed=all(c['passed'] for c in checks),
            checks=checks,
        )
        SCRATCH_REPORT.parent.mkdir(parents=True, exist_ok=True)
        SCRATCH_REPORT.write_text(json.dumps(report, indent=2), encoding='utf-8')
        print(json.dumps(report, indent=2), flush=True)
        if not report['passed']:
            raise SystemExit(1)
    finally:
        for ch in channels:
            try:
                ch.cmd('quit')
            except Exception:
                pass
        for p in procs:
            try:
                if p.poll() is None:
                    p.terminate()
                    p.wait(timeout=4)
            except Exception:
                try:
                    p.kill()
                except Exception:
                    pass
        for lf in log_files:
            try:
                lf.close()
            except Exception:
                pass
        if cluster is not None:
            try:
                cluster.shutdown()
            except Exception:
                pass


if __name__ == '__main__':
    main()
    os._exit(0)
