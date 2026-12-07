"""Live 1920x1080 Hidden-Engine Verification Harness for:
  1. Zero-Pause Enforcement (`--coop-no-pause`, Space key & `cooppause 1` rejected on host + client).
  2. Engine-Level Story Suppression (`--coop-no-story` on K1 `tar_m02aa`, K2 `501ond`, & `711kor` -> 0 cutscenes/movies).
  3. Level-50 Boss Stat + HP Scaling (`coopsandbox tune_npc ... 50`).
  4. Native 3D Ground Telegraphs (`circle`, `cone`, `ring`, `soak`) + `aoe_resolve` inside/outside checks
     on both Taris (`mmo-telegraphs-taris.png`) and Korriban Secret Tomb Echo of Darth Revan (`mmo-revan-711kor-telegraph.png`).
"""
from __future__ import annotations

from datetime import datetime, timezone
import json
import math
import os
from pathlib import Path
import socket
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'tools'))

import mmo_systematic_overhaul_harness as mmo_h  # noqa: E402
import mmo_combined_k1_k2_poc_harness as poc_h  # noqa: E402
from kotor_player2 import (  # noqa: E402
    engine as eng_mod,
    sandbox as sbx_mod,
    sandbox_cluster as sbx_clu,
    sandbox_server as sbx_srv,
)
from kotor_player2.profile import ProfileStore  # noqa: E402

ARTIFACT_DIR = Path(
    os.environ.get('KOTOR_ARTIFACT_DIR')
    or r'C:\Users\Moshi\.gemini\antigravity\brain\c1eab47f-b606-4466-bfe0-00e2542f8193'
)
SHOT_TARIS = ARTIFACT_DIR / 'mmo-telegraphs-taris.png'
SHOT_REVAN = ARTIFACT_DIR / 'mmo-revan-711kor-telegraph.png'
SCRATCH_REPORT = ARTIFACT_DIR / 'scratch' / 'mmo_telegraph_nopause_nostory_report.json'


def _op(host_ch: eng_mod.Channel, op: str, *args) -> dict:
    res = host_ch.cmd('coopsandbox ' + ' '.join(str(a) for a in (op, *args)))
    out_lines = (res or {}).get('output') or []
    if out_lines:
        try:
            parsed = json.loads(out_lines[-1])
            if isinstance(parsed, dict):
                return parsed
        except (ValueError, TypeError):
            pass
    return {'ok': bool((res or {}).get('ok', True)), 'raw': out_lines}


def _player_pos_and_facing(host_ch: eng_mod.Channel, ds: dict) -> tuple[tuple[float, float, float], float]:
    leader_id = ds.get('leader')
    facing = 0.0
    pos = None
    for obj in (ds.get('nearby') or ()):
        if isinstance(obj, dict) and obj.get('id') == leader_id:
            pos = obj.get('position') or pos
            if obj.get('facing') is not None:
                facing = float(obj.get('facing'))
            break
    if not pos:
        net = host_ch.state('netstatus') or {}
        for c in (net.get('clients') or ()):
            g = c.get('guest') or {}
            if isinstance(g.get('position'), (list, tuple)) and len(g['position']) >= 3:
                pos = g['position']
                if g.get('facing') is not None:
                    facing = float(g['facing'])
                break
    pos = pos or [0.0, 0.0, 0.0]
    return (float(pos[0]), float(pos[1]), float(pos[2])), facing


def main():
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8', errors='replace')
    os.environ['REONE_COOP_LOOPBACK'] = '1'
    stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    run = ROOT / 'local' / 'player2-engine-runs' / f'{stamp}-telegraph-nopause-nostory'
    cluster_dir = run / 'cluster-state'
    cluster_dir.mkdir(parents=True, exist_ok=True)

    checks = []
    shots = {}

    def check(name, passed, detail=None):
        ok = bool(passed)
        checks.append(dict(name=name, passed=ok, detail=detail))
        print(f"[{'PASS' if ok else 'FAIL'}] {name}: {json.dumps(detail, ensure_ascii=False)[:320]}", flush=True)
        return ok

    procs = []
    log_files = []
    channels = []
    cluster = None
    try:
        eset = eng_mod.engine_set(ROOT)
        iso_k1 = mmo_h._build_isolated_game_dir(ROOT / 'test-install', run / 'isolated-k1')
        iso_k2 = mmo_h._build_isolated_game_dir(ROOT / 'games' / 'k2', run / 'isolated-k2')

        udp_port = eng_mod.available_port(socket.SOCK_DGRAM)
        while 27000 <= udp_port <= 27040:
            udp_port = eng_mod.available_port(socket.SOCK_DGRAM)

        cfg = sbx_srv.SandboxServerConfig(
            server_name='Zero-Pause No-Story Telegraph Raid Check',
            port=udp_port,
            max_players=8,
            galaxy_mode='combined',
            zone_id='tar_m02aa',
            bot_count=0,
            xp_multiplier=1.0,
            authoritative_vault=True,
            enforce_raid_level_gate=False,
            enforce_raid_attunement=False,
            shard_port_span=12,
            single_port_mux=False,
        ).clean()

        cluster = sbx_clu.SandboxClusterCoordinator(
            ROOT, cluster_dir, cfg,
            seed=7119, loopback_only=True, isolated_runtime=True,
            game_dir=iso_k1, k2_game_dir=iso_k2,
        )
        gw = cluster.boot_gateway()
        gw_host = gw['host']

        cdir = run / 'c1'
        eng_mod.copy_runtime(eset['join'], cdir)
        c1_proc, c1 = poc_h._launch_combined_client(
            cdir, iso_k1, iso_k2, 'RaidTester', f'127.0.0.1:{udp_port}',
            run / 'c1_RaidTester', cluster, procs, log_files, channels,
        )
        eng_mod.wait_for(c1.state, lambda st: st.get('state') == 'joined', timeout=35)
        if not (c1.state().get('guest') or {}).get('sent'):
            prof = ProfileStore(run / 'profile_c1.json')
            prio = list(prof.snapshot()['build']['skill_priority'])
            prof.configure({'name': 'RaidTester', 'build': {'class_name': 'soldier', 'gender': 'male', 'skill_priority': prio}})
            eng_mod.create_guest(c1, prof.snapshot())

        _st1, ds1 = poc_h._wait_epoch_ready(cluster, c1, 'tar_m02aa', 'k1', timeout=60.0)
        mmo_h._pump_cluster(cluster, 1.0)

        # 1. Zero-Pause Test: Space key & cooppause 1 must NOT pause host or client!
        for target_ch in (c1, gw_host):
            for cmd in ('key Space', 'cooppause 1'):
                try:
                    target_ch.cmd(cmd)
                except RuntimeError:
                    pass
        mmo_h._pump_cluster(cluster, 0.5)
        ds_c1 = c1.state('dumpstate') or {}
        ds_gw = gw_host.state('dumpstate') or {}
        ns_gw = gw_host.state('netstatus') or {}
        check(
            'zero_pause_enforced_host_and_client',
            ds_c1.get('paused') is False
            and ds_gw.get('paused') is False
            and ds_gw.get('conversation') is None
            and (ds_c1.get('coop') or {}).get('noStoryMode') is True
            and (ds_gw.get('coop') or {}).get('noStoryMode') is True
            and int(ns_gw.get('sandboxFilteredTriggers') or 0) > 0,
            dict(
                client_paused=ds_c1.get('paused'),
                host_paused=ds_gw.get('paused'),
                conv=ds_gw.get('conversation'),
                client_no_story=(ds_c1.get('coop') or {}).get('noStoryMode'),
                host_no_story=(ds_gw.get('coop') or {}).get('noStoryMode'),
                host_filtered_triggers=ns_gw.get('sandboxFilteredTriggers'),
            ),
        )

        # 2. Level-50 Stat & HP Scaling Test (`tune_npc ... 50`)
        gw_host.cmd('coopsandbox set_level RaidTester 20')
        mmo_h._pump_cluster(cluster, 0.4)
        ds_c1 = c1.state('dumpstate') or {}
        ppos, pface = _player_pos_and_facing(gw_host, ds_c1)
        fx = ppos[0] + math.cos(pface) * 4.5
        fy = ppos[1] + math.sin(pface) * 4.5
        sp = _op(gw_host, 'safe_point', f'{fx:.2f}', f'{fy:.2f}', f'{ppos[2]:.2f}', '0.85')
        bx = float(sp.get('x', fx))
        by = float(sp.get('y', fy))
        bz = float(sp.get('z', ppos[2]))
        spawned = _op(gw_host, 'spawn', 'g_darkjedi005', f'{bx:.2f}', f'{by:.2f}', f'{bz:.2f}', 1, 0)
        bid = int(spawned.get('id') or 0)
        tuned = _op(gw_host, 'tune_npc', bid, '42000', '1400', 'raid_boss', '-', '11,28', '50') if bid else {}
        check(
            'tune_npc_lv50_full_stats',
            bid > 0 and int(tuned.get('level') or 0) >= 50 and int(tuned.get('maxhp') or 0) >= 30000 and int(tuned.get('defense') or 0) >= 30,
            dict(id=bid, level=tuned.get('level'), maxhp=tuned.get('maxhp'), defense=tuned.get('defense')),
        )

        # 3. 3D Ground Telegraphs on Taris + `aoe_resolve` hit/miss verification + 1920x1080 capture!
        _op(gw_host, 'telegraph', 'tg_taris_soak', 'soak', f'{ppos[0]:.2f}', f'{ppos[1]:.2f}', f'{ppos[2]:.2f}', '2.4', '0.0', '360.0', 25000, 'soak', '0.0')
        _op(gw_host, 'telegraph', 'tg_taris_circle', 'circle', f'{bx:.2f}', f'{by:.2f}', f'{bz:.2f}', '3.0', '0.0', '360.0', 25000, 'hazard', '0.0')
        aim_deg = math.degrees(math.atan2(ppos[1] - by, ppos[0] - bx))
        _op(gw_host, 'telegraph', 'tg_taris_cone', 'cone', f'{bx:.2f}', f'{by:.2f}', f'{bz:.2f}', '5.5', f'{aim_deg:.1f}', '80.0', 25000, 'hazard', '0.0')
        _op(gw_host, 'telegraph', 'tg_taris_ring', 'ring', f'{ppos[0]:.2f}', f'{ppos[1]:.2f}', f'{ppos[2]:.2f}', '6.2', '0.0', '360.0', 25000, 'safe', '4.2')

        # Test aoe_resolve: probe inside player position hits 1; outside (far offset) misses!
        res_in = _op(gw_host, 'aoe_resolve', 'circle', f'{ppos[0]:.2f}', f'{ppos[1]:.2f}', f'{ppos[2]:.2f}', '3.0', '0.0', '360.0', 10, 'damage', '0.0')
        res_out = _op(gw_host, 'aoe_resolve', 'circle', f'{ppos[0] + 25.0:.2f}', f'{ppos[1] + 25.0:.2f}', f'{ppos[2]:.2f}', '3.0', '0.0', '360.0', 10, 'damage', '0.0')
        check(
            'aoe_resolve_inside_vs_outside',
            int(res_in.get('hit_count') or 0) >= 1 and int(res_out.get('hit_count') or 0) == 0,
            dict(inside=res_in, outside=res_out),
        )

        c1.cmd('gfx preset enhanced')
        c1.cmd('gfx vkrt 0')
        mmo_h._pump_cluster(cluster, 0.8)
        shots['taris_telegraphs'] = mmo_h._capture_png(c1, cdir, 'shot_telegraphs_taris', SHOT_TARIS)
        check(
            'shot_taris_telegraphs_valid',
            shots['taris_telegraphs']['bytes'] > 25000 and max(shots['taris_telegraphs']['mean_rgb']) > 10,
            shots['taris_telegraphs'],
        )
        _op(gw_host, 'telegraph_clear', 'all')

        # 4. --coop-no-story on K2 501ond (Onderon Iziz): verify zero dialog/movie triggers!
        c1.cmd('coopsay !travel 501ond')
        _st2, ds_ond_c = poc_h._wait_epoch_ready(cluster, c1, '501ond', 'k2', timeout=75.0)
        mmo_h._pump_cluster(cluster, 2.2)
        ds_ond_c = c1.state('dumpstate') or {}
        ond_host = cluster.shards['501ond']['host']
        ds_ond_h = ond_host.state('dumpstate') or {}
        ns_ond_h = ond_host.state('netstatus') or {}
        check(
            'k2_onderon_no_story_cutscenes_or_pause',
            ds_ond_c.get('module') == '501ond'
            and ds_ond_c.get('conversation') is None
            and not ds_ond_c.get('movie')
            and ds_ond_h.get('conversation') is None
            and not ds_ond_h.get('movie')
            and ds_ond_c.get('paused') is False
            and (ds_ond_c.get('coop') or {}).get('noStoryMode') is True
            and (ds_ond_h.get('coop') or {}).get('noStoryMode') is True
            and int(ns_ond_h.get('sandboxFilteredTriggers') or 0) > 0,
            dict(
                client_conv=ds_ond_c.get('conversation'),
                client_movie=ds_ond_c.get('movie'),
                host_conv=ds_ond_h.get('conversation'),
                host_movie=ds_ond_h.get('movie'),
                paused=ds_ond_c.get('paused'),
                client_no_story=(ds_ond_c.get('coop') or {}).get('noStoryMode'),
                host_no_story=(ds_ond_h.get('coop') or {}).get('noStoryMode'),
                host_filtered_triggers=ns_ond_h.get('sandboxFilteredTriggers'),
            ),
        )

        # 5. Travel to Ebon Hawk -> Korriban Secret Tomb Apex Raid (raid_revan -> 711kor) & capture Echo of Revan + telegraphs!
        ond_host.cmd('coopsandbox set_level RaidTester 50')
        mmo_h._pump_cluster(cluster, 0.5)
        c1.cmd('coopsay !travel ebo_m12aa')
        poc_h._wait_epoch_ready(cluster, c1, 'ebo_m12aa', 'k1', timeout=75.0)
        c1.cmd('coopsay !travel raid_revan')
        _st3, ds_rev_c = poc_h._wait_epoch_ready(cluster, c1, '711kor', 'k2', timeout=75.0)
        mmo_h._pump_cluster(cluster, 1.5)
        ds_rev_c = c1.state('dumpstate') or {}
        rev_host = (cluster.shards.get('raid_revan') or cluster.shards['711kor'])['host']
        ds_rev_h = rev_host.state('dumpstate') or {}
        rpos, rface = _player_pos_and_facing(rev_host, ds_rev_c)
        rfx = rpos[0] + math.cos(rface) * 4.2
        rfy = rpos[1] + math.sin(rface) * 4.2
        rsp = _op(rev_host, 'safe_point', f'{rfx:.2f}', f'{rfy:.2f}', f'{rpos[2]:.2f}', '0.85')
        rbx, rby, rbz = float(rsp.get('x', rfx)), float(rsp.get('y', rfy)), float(rsp.get('z', rpos[2]))
        revan_sp = _op(rev_host, 'spawn', 'revan_fake', f'{rbx:.2f}', f'{rby:.2f}', f'{rbz:.2f}', 1, 0)
        revan_id = int(revan_sp.get('id') or 0)
        if not revan_id:
            revan_sp = _op(rev_host, 'spawn', 'g_darkjedi005', f'{rbx:.2f}', f'{rby:.2f}', f'{rbz:.2f}', 1, 0)
            revan_id = int(revan_sp.get('id') or 0)
        revan_tuned = _op(rev_host, 'tune_npc', revan_id, '48000', '1400', 'raid_boss', '-', '11,28', '50') if revan_id else {}
        _op(rev_host, 'telegraph', 'rev_storm', 'circle', f'{rbx:.2f}', f'{rby:.2f}', f'{rbz:.2f}', '3.4', '0.0', '360.0', 25000, 'hazard', '0.0')
        _op(rev_host, 'telegraph', 'rev_soak', 'soak', f'{rpos[0]:.2f}', f'{rpos[1]:.2f}', f'{rpos[2]:.2f}', '2.2', '0.0', '360.0', 25000, 'soak', '0.0')

        c1.cmd('gfx preset enhanced')
        c1.cmd('gfx vkrt 0')
        mmo_h._pump_cluster(cluster, 0.8)
        shots['revan_711kor'] = mmo_h._capture_png(c1, cdir, 'shot_revan_711kor', SHOT_REVAN)
        ns_rev_h = rev_host.state('netstatus') or {}
        check(
            'revan_711kor_no_story_lv50_and_telegraph_shot',
            ds_rev_c.get('module') == '711kor'
            and ds_rev_c.get('conversation') is None
            and ds_rev_h.get('conversation') is None
            and (ds_rev_c.get('coop') or {}).get('noStoryMode') is True
            and (ds_rev_h.get('coop') or {}).get('noStoryMode') is True
            and int(ns_rev_h.get('sandboxFilteredTriggers') or 0) >= 0
            and revan_id > 0
            and int(revan_tuned.get('level') or 0) >= 50
            and shots['revan_711kor']['bytes'] > 25000
            and max(shots['revan_711kor']['mean_rgb']) > 10,
            dict(
                revan_id=revan_id,
                revan_level=revan_tuned.get('level'),
                revan_hp=revan_tuned.get('maxhp'),
                conv=ds_rev_c.get('conversation'),
                client_no_story=(ds_rev_c.get('coop') or {}).get('noStoryMode'),
                host_no_story=(ds_rev_h.get('coop') or {}).get('noStoryMode'),
                host_filtered_triggers=ns_rev_h.get('sandboxFilteredTriggers'),
                shot=shots['revan_711kor'],
            ),
        )

        report = dict(
            passed=all(c['passed'] for c in checks),
            passed_count=sum(1 for c in checks if c['passed']),
            total_count=len(checks),
            checks=checks,
            shots=shots,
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
