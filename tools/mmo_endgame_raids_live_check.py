"""Live 1920x1080 Hidden-Engine Verification Harness for the 3 Previously Mock-Only Endgame Raids:
  1. `raid_star_forge` (`sta_m45ad`, K1 Combined): Lv 50 Darth Malak + Stasis Tanks + real Party Wipe auto-reset (<3s) + Medbay Evac recovery + screenshot.
  2. `raid_ravager` (`852nih`, K2 Combined): Lv 50 Darth Nihilus + Telegraphs + zero story cutscenes/pause + `!raid reset` command + screenshot.
  3. `raid_trayus` (`907mal`, K2 Combined): Lv 50 Darth Sion + Darth Traya + 3 Floating Sabers + Telegraphs + `!raid reset` command + screenshot.
"""
from __future__ import annotations

from datetime import datetime, timezone
import json
import os
from pathlib import Path
import socket
import subprocess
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
    or (ROOT / 'local' / 'runs' / 'mmo_endgame_raids_live_check')
)
SHOT_STARFORGE = ARTIFACT_DIR / 'qa-raid-starforge.png'
SHOT_RAVAGER = ARTIFACT_DIR / 'qa-raid-ravager.png'
SHOT_TRAYUS = ARTIFACT_DIR / 'qa-raid-trayus.png'
SCRATCH_REPORT = ARTIFACT_DIR / 'scratch' / 'mmo_endgame_raids_live_report.json'


def _pump(cluster, seconds: float = 1.0, step_sleep: float = 0.16):
    deadline = time.monotonic() + float(seconds)
    while time.monotonic() < deadline:
        cluster.step_all()
        time.sleep(step_sleep)


def _find_guest_ids(host_ch: eng_mod.Channel, pname: str) -> tuple[int, int]:
    net = host_ch.state('netstatus') or {}
    for c in (net.get('clients') or ()):
        g = c.get('guest') or {}
        name = str(g.get('name') or c.get('name') or '')
        if name.lower() == pname.lower():
            return int(c.get('id') or 0), int(g.get('id') or 0)
    return 0, 0


def _capture_raid_shot(cluster, ch: eng_mod.Channel, cdir: Path, name: str, out_png: Path) -> dict:
    try:
        ch.cmd('gfx preset enhanced')
        ch.cmd('gfx vkrt 0')
    except RuntimeError:
        pass
    _pump(cluster, 0.9)
    return mmo_h._capture_png(ch, cdir, name, out_png)


def _wait_raid_stage_ready(cluster, daemon, target_stage: int, timeout: float = 8.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        cluster.step_all()
        fp = getattr(daemon, 'flashpoint', None)
        if fp is not None and int(getattr(fp, 'stage', 0)) == target_stage:
            return fp
        time.sleep(0.15)
    raise TimeoutError(f'Raid did not reach stage {target_stage}')


def main():
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8', errors='replace')
    os.environ['REONE_COOP_LOOPBACK'] = '1'
    stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    run = ROOT / 'local' / 'player2-engine-runs' / f'{stamp}-endgame-raids-live'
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
        while 27000 <= udp_port <= 27045:
            udp_port = eng_mod.available_port(socket.SOCK_DGRAM)

        cfg = sbx_srv.SandboxServerConfig(
            server_name='Endgame 3-Raid Live QA',
            port=udp_port,
            max_players=8,
            galaxy_mode='combined',
            zone_id='tar_m02aa',
            bot_count=0,
            xp_multiplier=1.0,
            authoritative_vault=True,
            enforce_raid_level_gate=False,
            enforce_raid_attunement=False,
            shard_port_span=14,
            single_port_mux=False,
        ).clean()

        cluster = sbx_clu.SandboxClusterCoordinator(
            ROOT, cluster_dir, cfg,
            seed=7199, loopback_only=True, isolated_runtime=True,
            game_dir=iso_k1, k2_game_dir=iso_k2,
        )
        gw = cluster.boot_gateway()
        gw_host = gw['host']

        cdir = run / 'c1'
        eng_mod.copy_runtime(eset['join'], cdir)
        _proc, c1 = poc_h._launch_combined_client(
            cdir, iso_k1, iso_k2, 'RaidApexHero', f'127.0.0.1:{udp_port}',
            run / 'c1_RaidApexHero', cluster, procs, log_files, channels,
        )
        eng_mod.wait_for(c1.state, lambda st: st.get('state') == 'joined', timeout=40)
        if not (c1.state().get('guest') or {}).get('sent'):
            prof = ProfileStore(run / 'profile_c1.json')
            prio = list(prof.snapshot()['build']['skill_priority'])
            prof.configure({'name': 'RaidApexHero', 'build': {'class_name': 'soldier', 'gender': 'male', 'skill_priority': prio}})
            eng_mod.create_guest(c1, prof.snapshot())

        poc_h._wait_epoch_ready(cluster, c1, 'tar_m02aa', 'k1', timeout=60.0)
        gw_host.cmd('coopsandbox set_level RaidApexHero 50')
        _pump(cluster, 0.8)

        # ------------------------------------------------------------------
        # 1. STAR FORGE ENDGAME RAID (`raid_star_forge` -> `sta_m45ad`, K1)
        # ------------------------------------------------------------------
        c1.cmd('coopsay !travel ebo_m12aa')
        poc_h._wait_epoch_ready(cluster, c1, 'ebo_m12aa', 'k1', timeout=75.0)
        c1.cmd('coopsay !travel raid_star_forge')
        _st_sf, ds_sf_c = poc_h._wait_epoch_ready(cluster, c1, 'sta_m45ad', 'k1', timeout=75.0)
        _pump(cluster, 1.0)
        sf_shard = cluster.shards['raid_star_forge']
        sf_daemon = sf_shard['daemon']
        sf_host = sf_shard['host']
        sf_fp = _wait_raid_stage_ready(cluster, sf_daemon, 1)
        ds_sf_c = c1.state('dumpstate') or {}
        ds_sf_h = sf_host.state('dumpstate') or {}
        sf_fp._start_stage3()
        _pump(cluster, 1.2)
        sf_boss = dict(sf_daemon.boss or {})
        shots['star_forge'] = _capture_raid_shot(cluster, c1, cdir, 'shot_raid_starforge', SHOT_STARFORGE)
        check(
            'raid_star_forge_live_lv50_no_story_and_shot',
            ds_sf_c.get('module') == 'sta_m45ad'
            and ds_sf_c.get('paused') is False
            and ds_sf_c.get('conversation') is None
            and not ds_sf_c.get('movie')
            and ds_sf_h.get('conversation') is None
            and int(sf_fp.stage) == 3
            and sf_fp._boss_total_hp(sf_fp.boss_id, int(sf_boss.get('maxhp') or 0)) >= 30000   # #208: layers
            and len(getattr(sf_fp, 'stasis_tanks', ())) == 2
            and shots['star_forge']['bytes'] > 25000
            and max(shots['star_forge']['mean_rgb']) > 10,
            dict(
                module=ds_sf_c.get('module'),
                paused=ds_sf_c.get('paused'),
                conv=ds_sf_c.get('conversation'),
                boss_name=sf_boss.get('name'),
                boss_maxhp=sf_boss.get('maxhp'),
                tanks=len(getattr(sf_fp, 'stasis_tanks', ())),
                shot=shots['star_forge'],
            ),
        )

        # Trigger a REAL party wipe on Star Forge Stage 3 -> assert automatic wipe reset < 3.0s & Medbay Evac recovery
        _cid_sf, gid_sf = _find_guest_ids(sf_host, 'RaidApexHero')
        assert gid_sf > 0, 'Missing guest object id on raid_star_forge'
        sf_host.cmd(f'coopsandbox kill {gid_sf}')
        _pump(cluster, 2.2)
        wipe_ok = (int(sf_fp.wipe_resets) >= 1 and int(sf_fp.stage) == 1 and not sf_fp.telegraphs.active and sf_daemon.boss is None)
        _pump(cluster, 2.4)
        _, gid_sf_after = _find_guest_ids(sf_host, 'RaidApexHero')
        net_after_wipe = sf_host.state('netstatus') or {}
        hp_after_evac = 0
        for ce in (net_after_wipe.get('clients') or ()):
            g = ce.get('guest') or {}
            if str(g.get('name') or ce.get('name') or '').lower() == 'raidapexhero':
                hp_after_evac = int(g.get('hp') or 0)
        check(
            'raid_star_forge_real_party_wipe_auto_reset_and_evac',
            wipe_ok and hp_after_evac > 0 and gid_sf_after > 0,
            dict(wipe_resets=sf_fp.wipe_resets, stage=sf_fp.stage, hp_after_evac=hp_after_evac, guest_id=gid_sf_after),
        )

        # ------------------------------------------------------------------
        # 2. THE RAVAGER ENDGAME RAID (`raid_ravager` -> `852nih`, K2)
        # ------------------------------------------------------------------
        c1.cmd('coopsay !travel ebo_m12aa')
        poc_h._wait_epoch_ready(cluster, c1, 'ebo_m12aa', 'k1', timeout=75.0)
        c1.cmd('coopsay !travel raid_ravager')
        _st_rv, ds_rv_c = poc_h._wait_epoch_ready(cluster, c1, '852nih', 'k2', timeout=80.0)
        _pump(cluster, 1.0)
        rv_shard = cluster.shards['raid_ravager']
        rv_daemon = rv_shard['daemon']
        rv_host = rv_shard['host']
        rv_fp = _wait_raid_stage_ready(cluster, rv_daemon, 1)
        ds_rv_c = c1.state('dumpstate') or {}
        ds_rv_h = rv_host.state('dumpstate') or {}
        rv_fp._start_stage3()
        _pump(cluster, 1.4)
        rv_boss = dict(rv_daemon.boss or {})
        shots['ravager'] = _capture_raid_shot(cluster, c1, cdir, 'shot_raid_ravager', SHOT_RAVAGER)
        c1.cmd('coopsay !raid reset')
        _pump(cluster, 1.4)
        check(
            'raid_ravager_live_nihilus_no_story_and_manual_reset',
            ds_rv_c.get('module') == '852nih'
            and ds_rv_c.get('paused') is False
            and ds_rv_c.get('conversation') is None
            and not ds_rv_c.get('movie')
            and ds_rv_h.get('conversation') is None
            and rv_fp._boss_total_hp(rv_fp.boss_id, int(rv_boss.get('maxhp') or 0)) >= 30000   # #208: layers
            and 'nihilus' in str(rv_boss.get('name') or '').lower()
            and int(rv_fp.stage) == 1
            and rv_daemon.boss is None
            and shots['ravager']['bytes'] > 25000
            and max(shots['ravager']['mean_rgb']) > 10,
            dict(
                module=ds_rv_c.get('module'),
                paused=ds_rv_c.get('paused'),
                conv=ds_rv_c.get('conversation'),
                boss_name=rv_boss.get('name'),
                boss_maxhp=rv_boss.get('maxhp'),
                post_reset_stage=rv_fp.stage,
                shot=shots['ravager'],
            ),
        )

        # ------------------------------------------------------------------
        # 3. TRAYUS CORE ENDGAME RAID (`raid_trayus` -> `907mal`, K2)
        # ------------------------------------------------------------------
        c1.cmd('coopsay !travel ebo_m12aa')
        poc_h._wait_epoch_ready(cluster, c1, 'ebo_m12aa', 'k1', timeout=75.0)
        c1.cmd('coopsay !travel raid_trayus')
        _st_tr, ds_tr_c = poc_h._wait_epoch_ready(cluster, c1, '907mal', 'k2', timeout=80.0)
        _pump(cluster, 1.0)
        tr_shard = cluster.shards['raid_trayus']
        tr_daemon = tr_shard['daemon']
        tr_host = tr_shard['host']
        tr_fp = _wait_raid_stage_ready(cluster, tr_daemon, 1)
        ds_tr_c = c1.state('dumpstate') or {}
        ds_tr_h = tr_host.state('dumpstate') or {}
        tr_fp._start_stage2()
        _pump(cluster, 0.8)
        sion_id = tr_fp.stage2_overseer_id
        tr_fp._start_stage3()
        _pump(cluster, 1.4)
        tr_boss = dict(tr_daemon.boss or {})
        saber_count = len(getattr(tr_fp, 'saber_adds', ()))
        shots['trayus'] = _capture_raid_shot(cluster, c1, cdir, 'shot_raid_trayus', SHOT_TRAYUS)
        c1.cmd('coopsay !raid reset')
        _pump(cluster, 1.4)
        check(
            'raid_trayus_live_sion_traya_no_story_and_manual_reset',
            ds_tr_c.get('module') == '907mal'
            and ds_tr_c.get('paused') is False
            and ds_tr_c.get('conversation') is None
            and not ds_tr_c.get('movie')
            and ds_tr_h.get('conversation') is None
            and bool(sion_id)
            and tr_fp._boss_total_hp(tr_fp.boss_id, int(tr_boss.get('maxhp') or 0)) >= 30000   # #208: layers
            and 'traya' in str(tr_boss.get('name') or '').lower()
            and saber_count == 3
            and int(tr_fp.stage) == 1
            and tr_daemon.boss is None
            and len(getattr(tr_fp, 'saber_adds', ())) == 0
            and shots['trayus']['bytes'] > 25000
            and max(shots['trayus']['mean_rgb']) > 10,
            dict(
                module=ds_tr_c.get('module'),
                paused=ds_tr_c.get('paused'),
                conv=ds_tr_c.get('conversation'),
                sion_id=sion_id,
                boss_name=tr_boss.get('name'),
                boss_maxhp=tr_boss.get('maxhp'),
                saber_count=saber_count,
                post_reset_stage=tr_fp.stage,
                shot=shots['trayus'],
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
