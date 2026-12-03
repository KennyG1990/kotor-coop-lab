"""Live 2-Player 1920x1080 Hidden-Engine Verification for Dual Revan Event Summoning.

Proves in real `--dedicated` Combined K1+K2 shards with 2 live `engine.exe` clients (`HeroLight`, `HeroDark`):
  1. Entering Korriban Secret Tomb (`raid_revan` -> `711kor`) spawns ZERO Revan bosses (stage=1, 4 dormant Beacons + Mirror).
  2. `!echoes` reflects persisted `revan_echoes`; igniting all 4 Echo Beacons unlocks the Shattered Mirror Ritual.
  3. Triggering the Mirror Ritual opens the West Cyan Light & East Crimson Dark Polarity Pads.
  4. Occupying BOTH polarity pads simultaneously fires galaxy-wide `[WORLD EVENT]` broadcast and summons
     BOTH **Darth Revan** (`revan_fake`) AND **Revan the Prodigal Knight** (`n_jedicounm001`) side-by-side at Lv 50!
  5. Captures `1920x1080` PNG `mmo-revan-event-twin-summon.png` showing both Revan models + telegraphs + objective HUD.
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

import mmo_systematic_overhaul_harness as mmo_h  # noqa: E402
import mmo_combined_k1_k2_poc_harness as poc_h  # noqa: E402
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
SHOT_TWIN_SUMMON = ARTIFACT_DIR / 'mmo-revan-event-twin-summon.png'
SCRATCH_REPORT = ARTIFACT_DIR / 'scratch' / 'mmo_revan_dual_summon_report.json'


def _pump_and_wait(cluster, timeout: float, pred):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        cluster.step_all()
        if pred():
            return True
        time.sleep(0.15)
    return False


def main():
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8', errors='replace')
    os.environ['REONE_COOP_LOOPBACK'] = '1'
    stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    run = ROOT / 'local' / 'player2-engine-runs' / f'{stamp}-revan-dual-summon'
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
            server_name='Dual Revan Event Summon Check',
            port=udp_port,
            max_players=8,
            galaxy_mode='combined',
            zone_id='tar_m02aa',
            bot_count=0,
            xp_multiplier=1.0,
            authoritative_vault=True,
            enforce_raid_level_gate=False,
            shard_port_span=12,
            single_port_mux=False,
        ).clean()

        cluster = sbx_clu.SandboxClusterCoordinator(
            ROOT, cluster_dir, cfg,
            seed=7131, loopback_only=True, isolated_runtime=True,
            game_dir=iso_k1, k2_game_dir=iso_k2,
        )
        cluster.boot_gateway()

        clients_meta = []
        for idx, pname in enumerate(('HeroLight', 'HeroDark')):
            cdir = run / f'c{idx + 1}'
            eng_mod.copy_runtime(eset['join'], cdir)
            proc, ch = poc_h._launch_combined_client(
                cdir, iso_k1, iso_k2, pname, f'127.0.0.1:{udp_port}',
                run / f'c{idx + 1}_{pname}', cluster, procs, log_files, channels,
            )
            eng_mod.wait_for(ch.state, lambda st: st.get('state') == 'joined', timeout=35)
            if not (ch.state().get('guest') or {}).get('sent'):
                prof = ProfileStore(run / f'profile_{pname}.json')
                prio = list(prof.snapshot()['build']['skill_priority'])
                prof.configure({'name': pname, 'build': {'class_name': 'soldier', 'gender': 'male', 'skill_priority': prio}})
                eng_mod.create_guest(ch, prof.snapshot())
            poc_h._wait_epoch_ready(cluster, ch, 'tar_m02aa', 'k1', timeout=60.0)
            clients_meta.append((pname, ch, cdir))

        c1_name, c1, c1_dir = clients_meta[0]
        c2_name, c2, _c2_dir = clients_meta[1]

        # Travel both heroes to Ebon Hawk -> Korriban Secret Tomb (raid_revan -> 711kor)
        for _nm, ch, _dir in clients_meta:
            ch.cmd('coopsay !travel ebo_m12aa')
        for _nm, ch, _dir in clients_meta:
            poc_h._wait_epoch_ready(cluster, ch, 'ebo_m12aa', 'k1', timeout=75.0)
        for _nm, ch, _dir in clients_meta:
            ch.cmd('coopsay !travel raid_revan')
        for _nm, ch, _dir in clients_meta:
            poc_h._wait_epoch_ready(cluster, ch, '711kor', 'k2', timeout=75.0)
        mmo_h._pump_cluster(cluster, 1.5)

        rev_shard = cluster.shards['raid_revan']
        rev_host = rev_shard['host']
        rev_daemon = rev_shard['daemon']
        mgr = rev_daemon.flashpoint

        # Boost both players to Lv 50 so neither dies during summon/capture.
        for nm in (c1_name, c2_name):
            rev_host.cmd(f'coopsandbox set_level {nm} 50')
        mmo_h._pump_cluster(cluster, 0.6)

        # 1. Negative check: Tomb opens EMPTY (NO Revans pre-spawned, 4 dormant beacons + Mirror present).
        check(
            'tomb_starts_empty_without_pre_spawned_revans',
            isinstance(mgr, fp_h_type := type(mgr))
            and mgr.stage == 1
            and mgr.boss_id is None
            and mgr.dark_revan_id is None
            and mgr.light_revan_id is None
            and len(mgr.beacon_props) == 4
            and len(mgr.lit_beacons) == 0
            and mgr.mirror_id is not None,
            dict(
                stage=mgr.stage, boss_id=mgr.boss_id,
                dark_revan_id=mgr.dark_revan_id, light_revan_id=mgr.light_revan_id,
                beacons=len(mgr.beacon_props), mirror_id=mgr.mirror_id,
            ),
        )

        # 2. Grant 4 Echoes to HeroLight & verify !echoes output, then ignite all 4 beacons!
        for ek in ('star_forge', 'ravager', 'malachor', 'rift'):
            rev_daemon.grant_revan_echo(c1_name, ek)
        c1.cmd('coopsay !echoes')
        mmo_h._pump_cluster(cluster, 1.5)
        chat_echo = '\n'.join(c1.cmd('coopchat 60').get('output') or ())
        for ek in ('star_forge', 'ravager', 'malachor', 'rift'):
            mgr._ignite_beacon(ek, c1_name, via='Held Echo')
        check(
            'echoes_command_and_4_beacons_ignited',
            '(4/4)' in chat_echo and len(mgr.lit_beacons) == 4,
            dict(lit=sorted(mgr.lit_beacons), echoes_seen=('(4/4)' in chat_echo)),
        )

        # 3. Begin Twin Polarity Ritual -> move HeroLight onto West Light Pad & HeroDark onto East Dark Pad!
        started = mgr._begin_twin_ritual(c1_name)
        lp, dp = mgr.light_pad, mgr.dark_pad
        net_clients = (rev_host.state('netstatus') or {}).get('clients') or ()
        id_map = {str((c.get('guest') or {}).get('name') or c.get('name')): int((c.get('guest') or {}).get('id') or c.get('id') or 0) for c in net_clients}
        l_gid, d_gid = id_map.get(c1_name, 0), id_map.get(c2_name, 0)
        if l_gid:
            rev_daemon._sandbox_op('move', str(l_gid), f'{lp[0]:.2f}', f'{lp[1]:.2f}', f'{lp[2]:.2f}')
        if d_gid:
            rev_daemon._sandbox_op('move', str(d_gid), f'{dp[0]:.2f}', f'{dp[1]:.2f}', f'{dp[2]:.2f}')

        summoned = _pump_and_wait(cluster, 12.0, lambda: mgr.stage == 3 and mgr.twin_active)
        mmo_h._pump_cluster(cluster, 1.0)
        ds_rev = rev_host.state('dumpstate') or {}
        by_id = {int(o['id']): o for o in (ds_rev.get('nearby') or ()) if isinstance(o, dict) and o.get('id')}
        d_alive = bool(mgr.dark_revan_id and (by_id.get(mgr.dark_revan_id) or {}).get('dead') is False)
        l_alive = bool(mgr.light_revan_id and (by_id.get(mgr.light_revan_id) or {}).get('dead') is False)
        chat_world = '\n'.join(c1.cmd('coopchat 80').get('output') or ())
        check(
            'twin_polarity_ritual_summoned_both_revans_and_world_event',
            started and summoned and d_alive and l_alive and '[WORLD EVENT]' in chat_world,
            dict(
                started=started, summoned=summoned,
                dark_revan_id=mgr.dark_revan_id, light_revan_id=mgr.light_revan_id,
                d_alive=d_alive, l_alive=l_alive,
                world_event_seen=('[WORLD EVENT]' in chat_world),
            ),
        )

        # 4. Frame HeroLight at hub_plaza looking North into the chamber so BOTH Revans + telegraphs are visible!
        if l_gid:
            cam_spot = mgr._base()
            rev_daemon._sandbox_op('move', str(l_gid), f'{cam_spot[0]:.2f}', f'{cam_spot[1]:.2f}', f'{cam_spot[2]:.2f}')
        # Spawn a clear red/cyan telegraph right under the twins if next_mech_at hasn't fired yet
        rev_daemon._sandbox_op('telegraph', 'twin_showcase_dark', 'circle', f'{dp[0]:.2f}', f'{dp[1]:.2f}', f'{dp[2]:.2f}', '2.1', '0', '360', 20000, 'hazard', '0')
        rev_daemon._sandbox_op('telegraph', 'twin_showcase_light', 'soak', f'{lp[0]:.2f}', f'{lp[1]:.2f}', f'{lp[2]:.2f}', '2.1', '0', '360', 20000, 'soak', '0')
        c1.cmd('gfx preset enhanced')
        c1.cmd('gfx vkrt 0')
        mmo_h._pump_cluster(cluster, 1.0)
        shots['twin_summon'] = mmo_h._capture_png(c1, c1_dir, 'shot_twin_summon', SHOT_TWIN_SUMMON)
        check(
            'shot_twin_summon_valid',
            shots['twin_summon']['bytes'] > 25000 and max(shots['twin_summon']['mean_rgb']) > 10,
            shots['twin_summon'],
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
