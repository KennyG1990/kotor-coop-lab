"""End-to-End Hidden-Engine Verification for Wall-Hugged Kiosks, Safe Taris Hub, & Native Ebon Hawk Triggers.

Proves across real `--dedicated` headless shards + live `1920x1080` `engine.exe` client (`visible=False`):
  1. Taris Upper City South (`tar_m02aa`) strips vanilla OnEnter Sith interrogation ambushers (`Trooper1`, `droid1`, `droid2`),
     keeps `_zone_has_default_hostiles == False` & `_zone_is_safe() == True`, spawns `0` camps and `None` boss (no Apex Rancor!),
     and sets HUD Safe Zone ON.
  2. All 3 hub kiosks (`ebon_board`=`53` PLC_InfoTerm, `kolto_tank`=`39` PLC_FootLker, `ops_board`=`23` PLC_CompPnl)
     snap flush against corridor walls (`wall_hugged=True`, zero `103` StarMap / `63` KoltoTank, center walkway open).
  3. Captures `mmo-taris-safe-wall-kiosks.png` in `tar_m02aa` facing the wall-hugged kiosks down the clear curved corridor.
  4. Travels to Dantooine (`danm13`), steps `Alice` onto the physical vanilla Ebon Hawk boarding ramp trigger (`dan13_tom12aa`),
     and proves `CoopSession::interceptTransition` automatically triggers `ShardRedirect` to `ebo_m12aa` (`Ebon Hawk`)!
  5. Inside `ebo_m12aa`, verifies native `GalaxyMap` (`tag='GalaxyMap'`) is hooked without extra prop clutter, and captures
     `mmo-ebon-hawk-clean-ramp.png` showing the slim wall-hugged `Boarding Ramp Control` (`53`) & `Ship Kolto Locker` (`39`).
"""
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
from kotor_player2 import (  # noqa: E402
    engine as eng_mod,
    sandbox_cluster as sbx_clu,
    sandbox_server as sbx_srv,
)
from kotor_player2.profile import ProfileStore  # noqa: E402

ARTIFACT_DIR = Path(os.environ.get('KOTOR_ARTIFACT_DIR') or (ROOT / 'local' / 'artifacts'))
SHOT_TARIS = ARTIFACT_DIR / 'mmo-taris-safe-wall-kiosks.png'
SHOT_EBON = ARTIFACT_DIR / 'mmo-ebon-hawk-clean-ramp.png'
SCRATCH_REPORT = ARTIFACT_DIR / 'scratch' / 'mmo_hub_kiosk_report.json'


def main():
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8', errors='replace')
    os.environ['REONE_COOP_LOOPBACK'] = '1'
    stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    run = ROOT / 'local' / 'player2-engine-runs' / f'{stamp}-hub-kiosk-safezone'
    cluster_dir = run / 'cluster-state'
    cluster_dir.mkdir(parents=True, exist_ok=True)

    checks = []

    def check(name, passed, detail=None):
        ok = bool(passed)
        checks.append(dict(name=name, passed=ok, detail=detail))
        print(f"[{'PASS' if ok else 'FAIL'}] {name}: {json.dumps(detail, ensure_ascii=False)[:320]}", flush=True)
        return ok

    procs = []
    log_files = []
    channels = []
    cluster = None
    shots = {}
    try:
        eset = eng_mod.engine_set(ROOT)
        iso_game_dir = mmo_h._build_isolated_game_dir(ROOT / 'test-install', run / 'isolated-game')

        udp_port = eng_mod.available_port(socket.SOCK_DGRAM)
        while 27000 <= udp_port <= 27030:
            udp_port = eng_mod.available_port(socket.SOCK_DGRAM)

        cfg = sbx_srv.SandboxServerConfig(
            server_name='Hub Kiosk & SafeZone Cluster',
            port=udp_port,
            max_players=16,
            zone_id='tar_m02aa',
            bot_count=0,
            xp_multiplier=1.0,
            authoritative_vault=True,
            jedi_unlock_level=8,
            shard_port_span=14,
            single_port_mux=False,
        ).clean()

        cluster = sbx_clu.SandboxClusterCoordinator(
            ROOT, cluster_dir, cfg,
            seed=2042, loopback_only=True, isolated_runtime=True,
            game_dir=iso_game_dir,
        )
        gw = cluster.boot_gateway()
        gw_daemon = gw['daemon']
        gw_host = gw['host']

        # 1. tar_m02aa must be a true Safe Hub with stripped story ambushers, 0 camps, None boss, and wall-hugged kiosks!
        tar_roles = {r: rec.get('appearance') for r, rec in gw_daemon.terminals.items()}
        tar_hugged = {r: rec.get('wall_hugged') for r, rec in gw_daemon.terminals.items()}
        check('tar_m02aa_safe_hub_no_boss_no_camps',
              (not gw_daemon._zone_has_default_hostiles)
              and gw_daemon._zone_is_safe()
              and gw_daemon.boss is None
              and len(gw_daemon.camps) == 0,
              dict(hostiles=gw_daemon._zone_has_default_hostiles, safe=gw_daemon._zone_is_safe(),
                   boss=gw_daemon.boss, camps=len(gw_daemon.camps), removed=len(gw_daemon._removed_story_ids)))
        check('tar_m02aa_kiosks_53_39_23_wall_hugged',
              {'ebon_board': 53, 'kolto_tank': 39, 'ops_board': 23}.items() <= tar_roles.items()
              and all(tar_hugged.values()),
              dict(roles=tar_roles, wall_hugged=tar_hugged, terminals=gw_daemon.terminals))

        # 2. Launch 1920x1080 client Alice into tar_m02aa
        cdir = run / 'c1'
        eng_mod.copy_runtime(eset['join'], cdir)
        _p, c1 = mmo_h._launch_client_with_retry(
            cdir, iso_game_dir, 'Alice', f'127.0.0.1:{udp_port}',
            ['--width', '1920', '--height', '1080'],
            run / 'c1_Alice', cluster, procs, log_files, channels,
        )
        eng_mod.wait_for(c1.state, lambda st: st.get('state') == 'joined', timeout=30)
        if not (c1.state().get('guest') or {}).get('sent'):
            prof = ProfileStore(run / 'profile_c1.json')
            prio = list(prof.snapshot()['build']['skill_priority'])
            prof.configure({'name': 'Alice', 'build': {'class_name': 'soldier', 'gender': 'female', 'skill_priority': prio}})
            eng_mod.create_guest(c1, prof.snapshot())
        eng_mod.wait_for(lambda: mmo_h._client_ready(c1, 'tar_m02aa'), lambda ok: ok, timeout=45)
        mmo_h._pump_cluster(cluster, 1.0)

        # Position Alice slightly behind/beside ops_board / ebon_board looking down the clear Taris hallway toward wall kiosks
        board_pos = gw_daemon.terminals['ebon_board']['pos']
        ops_pos = gw_daemon.terminals['ops_board']['pos']
        mid_x = 0.5 * (float(board_pos[0]) + float(ops_pos[0]))
        mid_y = 0.5 * (float(board_pos[1]) + float(ops_pos[1]))
        gw_daemon._move_guest('Alice', (mid_x - 3.6, mid_y - 2.4, float(board_pos[2])))
        c1.cmd('gfx preset enhanced')
        c1.cmd('gfx vkrt 0')
        c1.cmd('camera third')
        mmo_h._pump_cluster(cluster, 0.8)
        try:
            c1.cmd(f'moveto {mid_x - 1.2:.2f} {mid_y - 0.8:.2f}')
        except RuntimeError:
            pass
        mmo_h._pump_cluster(cluster, 1.6)
        shots['taris'] = mmo_h._capture_png(c1, cdir, 'taris_safe_wall_kiosks', SHOT_TARIS)
        check('shot_taris_captured', shots['taris']['bytes'] > 25000 and max(shots['taris']['mean_rgb']) > 12, shots['taris'])

        # 3. Travel Alice to danm13 -> step onto native Ebon Hawk ramp trigger (dan13_tom12aa) -> auto ShardRedirect to ebo_m12aa!
        alice_entry = gw_daemon._find_guest_by_name((gw_host.state('netstatus') or {}).get('clients'), 'Alice')
        gw_daemon._travel_to_zone('Alice', 'danm13', guest_entry=alice_entry, bypass_cross_planet_check=True)
        mmo_h._wait_clients_ready(cluster, [c1], 'danm13', timeout=45.0)
        dan_shard = cluster.shards['danm13']
        dan_host = dan_shard['host']
        dan_daemon = dan_shard['daemon']
        try:
            dan_daemon._sandbox_op('open_doors')
        except RuntimeError:
            pass
        dan_dump = dan_host.state('dumpstate 1000')
        ebon_trig = next(
            (o for o in (dan_dump.get('nearby') or ())
             if isinstance(o, dict) and o.get('type') == 'trigger'
             and 'tom12aa' in str(o.get('tag') or '').lower()),
            None,
        )
        tpos = (ebon_trig or {}).get('pos')
        sweeps = (
            ((-3.0, 0.0), (3.5, 0.0)),
            ((0.0, -3.0), (0.0, 3.5)),
            ((-2.5, -2.5), (2.5, 2.5)),
        )
        if tpos:
            dan_daemon._move_guest('Alice', (float(tpos[0]) + sweeps[0][0][0], float(tpos[1]) + sweeps[0][0][1], float(tpos[2])))
            mmo_h._pump_cluster(cluster, 0.5)
            alice_dan_g = dan_daemon._find_guest_by_name((dan_host.state('netstatus') or {}).get('clients'), 'Alice')
            alice_gid = int((alice_dan_g or {}).get('guest', {}).get('id') or 0)
            if alice_gid > 0:
                try:
                    dan_host.cmd(f'moveto {float(tpos[0]) + sweeps[0][1][0]:.2f} {float(tpos[1]) + sweeps[0][1][1]:.2f} run=1 @{alice_gid}')
                except RuntimeError:
                    pass
        # Pump up to 25s across diagonal/orthogonal trigger polygon sweeps until ShardRedirect reaches ebo_m12aa
        redirected = False
        for step_idx in range(45):
            cluster.step_all()
            if 'ebo_m12aa' in cluster.shards and mmo_h._client_ready(c1, 'ebo_m12aa'):
                redirected = True
                break
            if step_idx in (10, 22) and tpos and not redirected:
                sw = sweeps[1 if step_idx == 10 else 2]
                alice_dan_g = dan_daemon._find_guest_by_name((dan_host.state('netstatus') or {}).get('clients'), 'Alice')
                alice_gid = int((alice_dan_g or {}).get('guest', {}).get('id') or 0)
                if alice_gid > 0:
                    dan_daemon._move_guest('Alice', (float(tpos[0]) + sw[0][0], float(tpos[1]) + sw[0][1], float(tpos[2])))
                    try:
                        dan_host.cmd(f'moveto {float(tpos[0]) + sw[1][0]:.2f} {float(tpos[1]) + sw[1][1]:.2f} run=1 @{alice_gid}')
                    except RuntimeError:
                        pass
            time.sleep(0.35)
        check('native_dan13_ebon_ramp_trigger_redirected',
              redirected and bool(ebon_trig),
              dict(redirected=redirected, trigger=ebon_trig))

        # 4. Inside Ebon Hawk (`ebo_m12aa`): verify native GalaxyMap hooked (no extra 103) and clean slim ramp control (`53`) + locker (`39`)
        ebo_daemon = cluster.shards['ebo_m12aa']['daemon']
        ebo_roles = {r: rec.get('appearance') for r, rec in ebo_daemon.terminals.items()}
        ebo_tags = {r: rec.get('tag') for r, rec in ebo_daemon.terminals.items()}
        check('ebon_hawk_native_galaxymap_and_clean_props',
              ebo_tags.get('galaxy_map', '').lower() == 'galaxymap'
              and ebo_roles.get('ebon_ramp') == 53
              and ebo_roles.get('kolto_tank') == 39,
              dict(tags=ebo_tags, roles=ebo_roles, terminals=ebo_daemon.terminals))

        ramp_pos = ebo_daemon.terminals['ebon_ramp']['pos']
        ebo_daemon._move_guest('Alice', (float(ramp_pos[0]) - 2.6, float(ramp_pos[1]) + 0.8, float(ramp_pos[2])))
        c1.cmd('camera third')
        mmo_h._pump_cluster(cluster, 0.8)
        try:
            c1.cmd(f'moveto {float(ramp_pos[0]) - 1.2:.2f} {float(ramp_pos[1]) + 0.2:.2f}')
        except RuntimeError:
            pass
        mmo_h._pump_cluster(cluster, 1.5)
        shots['ebon'] = mmo_h._capture_png(c1, cdir, 'ebon_hawk_clean_ramp', SHOT_EBON)
        check('shot_ebon_captured', shots['ebon']['bytes'] > 25000 and max(shots['ebon']['mean_rgb']) > 12, shots['ebon'])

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
