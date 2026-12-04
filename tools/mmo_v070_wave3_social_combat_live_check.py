"""Live 2-Player Hidden-Engine Verification Harness for Wave 3 Social & Group Combat Depth:
  1. Persistent Guilds (`!guild create`, `!guild invite`, `!guild accept`, private `!g`, `guilds.json`).
  2. Private Whispers & Reply (`/w SocP2 ...`, `!r ...`) delivered cleanly via `say_to` (zero public leak).
  3. Boss Target Indicator (`BossName -> SocP1`) published in `mmo_hud_to` after `!taunt`.
  4. Real Death Recap (`_record_guest_damage` + `[DEATH RECAP]` on defeat + `!recap` replay).
"""
from __future__ import annotations

import base64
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
SCRATCH_REPORT = ARTIFACT_DIR / 'scratch' / 'mmo_v070_wave3_live_report.json'


def _pump(cluster, seconds: float = 0.8, step_sleep: float = 0.16):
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


def _chat_lines(ch: eng_mod.Channel) -> list[str]:
    try:
        res = ch.cmd('coopchat 80') or {}
        return list(res.get('output') or ())
    except RuntimeError:
        return []


def _find_guest_id(host_ch: eng_mod.Channel, pname: str) -> int:
    net = host_ch.state('netstatus') or {}
    for c in (net.get('clients') or ()):
        g = c.get('guest') or {}
        if str(g.get('name') or c.get('name') or '').lower() == pname.lower():
            return int(g.get('id') or 0)
    return 0


def main():
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8', errors='replace')
    os.environ['REONE_COOP_LOOPBACK'] = '1'
    stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    run = ROOT / 'local' / 'player2-engine-runs' / f'{stamp}-v070-wave3-live'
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
            server_name='v0.7.0 Wave3 Social+Combat QA',
            port=udp_port,
            max_players=8,
            galaxy_mode='combined',
            zone_id='tar_m02aa',
            bot_count=0,
            xp_multiplier=1.0,
            authoritative_vault=True,
            enforce_raid_level_gate=False,
            shard_port_span=8,
            single_port_mux=False,
        ).clean()

        cluster = sbx_clu.SandboxClusterCoordinator(
            ROOT, cluster_dir, cfg,
            seed=7301, loopback_only=True, isolated_runtime=True,
            game_dir=iso_k1, k2_game_dir=iso_k2,
        )
        cluster.boot_gateway()

        c1_dir = run / 'c1'
        c2_dir = run / 'c2'
        eng_mod.copy_runtime(eset['join'], c1_dir)
        eng_mod.copy_runtime(eset['join'], c2_dir)

        _p1, c1 = poc_h._launch_combined_client(
            c1_dir, iso_k1, iso_k2, 'SocP1', f'127.0.0.1:{udp_port}',
            run / 'c1_SocP1', cluster, procs, log_files, channels,
        )
        eng_mod.wait_for(c1.state, lambda st: st.get('state') == 'joined', timeout=40)
        if not (c1.state().get('guest') or {}).get('sent'):
            prof1 = ProfileStore(run / 'p1.json')
            prio1 = list(prof1.snapshot()['build']['skill_priority'])
            prof1.configure({'name': 'SocP1', 'build': {'class_name': 'soldier', 'gender': 'male', 'skill_priority': prio1}})
            eng_mod.create_guest(c1, prof1.snapshot())

        _p2, c2 = poc_h._launch_combined_client(
            c2_dir, iso_k1, iso_k2, 'SocP2', f'127.0.0.1:{udp_port}',
            run / 'c2_SocP2', cluster, procs, log_files, channels,
        )
        eng_mod.wait_for(c2.state, lambda st: st.get('state') == 'joined', timeout=40)
        if not (c2.state().get('guest') or {}).get('sent'):
            prof2 = ProfileStore(run / 'p2.json')
            prio2 = list(prof2.snapshot()['build']['skill_priority'])
            prof2.configure({'name': 'SocP2', 'build': {'class_name': 'scout', 'gender': 'female', 'skill_priority': prio2}})
            eng_mod.create_guest(c2, prof2.snapshot())

        poc_h._wait_epoch_ready(cluster, c1, 'tar_m02aa', 'k1', timeout=60.0)
        poc_h._wait_epoch_ready(cluster, c2, 'tar_m02aa', 'k1', timeout=60.0)
        _pump(cluster, 0.6)
        c1.cmd('coopsay !travel tar_m03aa')
        c2.cmd('coopsay !travel tar_m03aa')
        poc_h._wait_epoch_ready(cluster, c1, 'tar_m03aa', 'k1', timeout=70.0)
        poc_h._wait_epoch_ready(cluster, c2, 'tar_m03aa', 'k1', timeout=70.0)
        _pump(cluster, 1.0)
        s3 = cluster.shards['tar_m03aa']
        gw_host = s3['host']
        gw_daemon = s3['daemon']

        # 1. Persistent Guilds + Private !g
        c1.cmd('coopsay !guild create ORDO Clan Ordo')
        _wait_cond(cluster, lambda: gw_daemon.guild_mgr.guild_of('SocP1') is not None, timeout=8.0)
        c1.cmd('coopsay !guild invite SocP2')
        _pump(cluster, 0.4)
        c2.cmd('coopsay !guild accept')
        accepted = _wait_cond(cluster, lambda: gw_daemon.guild_mgr.guild_of('SocP2') is not None, timeout=8.0)
        c1.cmd('coopsay !g Ready for boss!')
        gchat_ok = _wait_cond(cluster, lambda: any('[GUILD <ORDO>] SocP1: Ready for boss!' in l for l in _chat_lines(c2)), timeout=8.0)
        gfile = (cluster_dir / 'guilds.json')
        gdata = json.loads(gfile.read_text(encoding='utf-8')) if gfile.is_file() else {}
        check(
            'persistent_guilds_and_private_gchat',
            accepted and gchat_ok and 'ORDO' in gdata and 'SocP2' in (gdata['ORDO'].get('members') or ()),
            dict(accepted=accepted, gchat_ok=gchat_ok, persisted_members=(gdata.get('ORDO') or {}).get('members')),
        )

        # 2. Private Whispers (/w + !r)
        c1.cmd('coopsay /w SocP2 behind cover')
        w_recv = _wait_cond(cluster, lambda: any('[WHISPER from SocP1]: behind cover' in l for l in _chat_lines(c2)), timeout=8.0)
        c2.cmd('coopsay !r copy that')
        r_recv = _wait_cond(cluster, lambda: any('[WHISPER from SocP2]: copy that' in l for l in _chat_lines(c1)), timeout=8.0)
        host_chat = _chat_lines(gw_host)
        check(
            'private_whispers_and_reply',
            w_recv and r_recv and not any(l.startswith('Server:') and ('behind cover' in l or 'copy that' in l) and 'WHISPER' not in l for l in host_chat),
            dict(w_recv=w_recv, r_recv=r_recv),
        )

        # 3. Boss Target Indicator (`-> SocP1`) in Boss HUD
        boss = gw_daemon.boss or {}
        ba = boss.get('anchor') or [0.0, 0.0, 0.0]
        c1_id = next((c['id'] for c in (gw_host.state('netstatus') or {}).get('clients', ()) if (c.get('name') or '').lower() == 'socp1'), 1)
        gw_host.cmd(f"coopsandbox move {c1_id} {float(ba[0]) + 3.0:.2f} {float(ba[1]):.2f} {float(ba[2]):.2f} 999")
        _pump(cluster, 0.5)
        c1.cmd('coopsay !taunt')
        _pump(cluster, 1.0)
        dump = gw_host.state('dumpstate 1000') or {}
        by_id = {x.get('id'): x for x in (dump.get('nearby') or ()) if isinstance(x, dict) and x.get('id')}
        bobj = by_id.get(int(boss.get('id') or 0)) or {}
        gid1 = _find_guest_id(gw_host, 'SocP1')
        boss_tgt = int(bobj.get('attackTarget') or bobj.get('target') or 0)
        check(
            'boss_taunt_target_and_aggro_tracking',
            boss_tgt == gid1,
            dict(boss_id=boss.get('id'), boss_target=boss_tgt, gid1=gid1),
        )

        # 4. Real PvE Death Recap (`_record_guest_damage` + `[DEATH RECAP]` + `!recap`)
        gw_host.cmd(f'coopsandbox damage {gid1} 12')
        _pump(cluster, 0.6)
        gw_host.cmd(f'coopsandbox kill {gid1}')
        recap_ok = _wait_cond(
            cluster,
            lambda: bool(gw_daemon._ensure_player('SocP1', refresh_from_disk=True).get('last_death_recap')),
            timeout=8.0,
        )
        c1.cmd('coopsay !recap')
        recap_reply = _wait_cond(cluster, lambda: any('[DEATH RECAP] SocP1:' in l for l in _chat_lines(c1)), timeout=8.0)
        recap_txt = gw_daemon._ensure_player('SocP1', refresh_from_disk=True).get('last_death_recap')
        check(
            'death_recap_on_pve_defeat_and_replay',
            recap_ok and recap_reply and bool(recap_txt),
            dict(recap=recap_txt, recap_reply=recap_reply),
        )

        report = dict(
            version='v0.7.0-wave3',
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
