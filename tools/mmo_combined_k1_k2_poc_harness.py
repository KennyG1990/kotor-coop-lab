"""End-to-End Hidden-Engine PoC Harness for PokeMMO Combined KotOR I + II Galaxy Mode.

Proves across real `--dedicated` K1 & K2 shards + ONE live `1920x1080` headless `engine.exe` client:
  1. Launching ExileFerry against K1 `tar_m02aa` Gateway (`--k2game <k2> --k2merge 1 --hud k2`) renders K1 Taris
     with the unified KotOR II teal HUD (`game_id='k1'`, `k2_merged=True`).
  2. Ferrying from K1 `tar_m02aa` -> K2 `301nar` swaps the engine in-window (`Engine::performEpochSwitch`) with the
     EXACT SAME OS PID (`game_id='k2'`, `module='301nar'`).
  3. Traveling `301nar` -> `ebo_m12aa` (Ebon Hawk) -> `401dxn` (Dxun) works seamlessly across epochs; boosting to
     Level 35 and ascending via `!prestige sith_marauder` grants ClassType=14 + K2 feats 159/190 + K2 robe `a_robe_15`.
  4. Ferrying BACK from K2 `401dxn` -> K1 `tar_m02aa` keeps the EXACT SAME OS PID, preserves Level 35+ (no Lv 20 cap
     clamp!), preserves `Sith Marauder` (class 14), K2 feats, K2 item `a_robe_15`, and HoloChat history in K1 Taris.
"""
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

import mmo_systematic_overhaul_harness as mmo_h  # noqa: E402
from kotor_player2 import (  # noqa: E402
    engine as eng_mod,
    sandbox as sbx_mod,
    sandbox_cluster as sbx_clu,
    sandbox_server as sbx_srv,
)
from kotor_player2.profile import ProfileStore  # noqa: E402
from tools.sandbox_client import build_client_args  # noqa: E402

ARTIFACT_DIR = Path(os.environ.get('KOTOR_ARTIFACT_DIR') or (ROOT / 'local' / 'artifacts'))
SHOT_1_K1_TARIS = ARTIFACT_DIR / 'mmo-combined-1-k1-taris-k2hud.png'
SHOT_2_K2_NAR = ARTIFACT_DIR / 'mmo-combined-2-k2-narshaddaa-ferry.png'
SHOT_3_K2_DXUN = ARTIFACT_DIR / 'mmo-combined-3-k2-dxun-lv35-marauder.png'
SHOT_4_K1_RETURN = ARTIFACT_DIR / 'mmo-combined-4-k1-taris-lv35-marauder-return.png'
SCRATCH_REPORT = ARTIFACT_DIR / 'scratch' / 'mmo_combined_k1_k2_poc_report.json'


def _launch_combined_client(
    cdir: Path,
    k1_dir: Path,
    k2_dir: Path,
    name: str,
    address: str,
    log_path_base: Path,
    cluster,
    procs: list,
    log_files: list,
    channels: list,
    startup_timeout: float = 85.0,
):
    for attempt in range(1, 3):
        cport = eng_mod.available_port(socket.SOCK_STREAM)
        cmd = build_client_args(
            cdir / 'engine.exe',
            k1_dir,
            name,
            address,
            visible=False,
            control_port=cport,
            resolution='1920x1080',
            display_mode='borderless',
            galaxy_mode='combined',
            start_zone='tar_m02aa',
            k1_dir=k1_dir,
            k2_dir=k2_dir,
        )
        clog = Path(f'{log_path_base}_a{attempt}.log').open('ab')
        log_files.append(clog)
        proc = subprocess.Popen(
            cmd,
            cwd=str(cdir),
            stdout=clog,
            stderr=subprocess.STDOUT,
            env=dict(os.environ, REONE_COOP_LOOPBACK='1'),
            creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0),
        )
        procs.append(proc)
        deadline = time.monotonic() + startup_timeout
        while time.monotonic() < deadline:
            cluster.step_all()
            if proc.poll() is not None:
                break
            try:
                ch = eng_mod.Channel(cport)
                channels.append(ch)
                return proc, ch
            except OSError:
                time.sleep(0.30)
        if proc.poll() is None:
            proc.terminate()
    raise RuntimeError(f'Combined client {name} failed to open control port')


def _wait_epoch_ready(cluster, ch: eng_mod.Channel, expected_mod: str, expected_game: str, timeout: float = 70.0):
    deadline = time.monotonic() + timeout
    last_info = {}
    while time.monotonic() < deadline:
        cluster.step_all()
        try:
            st = ch.state() or {}
            ds = ch.state('dumpstate') or {}
        except RuntimeError:
            time.sleep(0.20)
            continue
        mod = str(ds.get('module') or '').strip().lower()
        gid = str(ds.get('game_id') or '').strip().lower()
        slot = st.get('slot') or {}
        last_info = dict(mod=mod, game_id=gid, screen=ds.get('screen'), state=st.get('state'), loaded=st.get('loaded'),
                         valid=(st.get('sheet') or {}).get('valid'), slot=slot)
        if (
            mod == expected_mod.lower()
            and gid == expected_game.lower()
            and st.get('state') == 'joined'
            and st.get('loaded')
            and (st.get('sheet') or {}).get('valid')
            and slot.get('status') == 'guest'
            and int(slot.get('id') or 0) > 0
            and ds.get('screen') == 'in_game'
        ):
            return st, ds
        time.sleep(0.22)
    raise TimeoutError(f'Timed out waiting for {expected_mod} ({expected_game}): last={last_info}')


def main():
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8', errors='replace')
    os.environ['REONE_COOP_LOOPBACK'] = '1'
    stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    run = ROOT / 'local' / 'player2-engine-runs' / f'{stamp}-combined-k1-k2-poc'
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
        while 27000 <= udp_port <= 27030:
            udp_port = eng_mod.available_port(socket.SOCK_DGRAM)

        cfg = sbx_srv.SandboxServerConfig(
            server_name='Combined K1+K2 PokeMMO PoC',
            port=udp_port,
            max_players=8,
            galaxy_mode='combined',
            zone_id='tar_m02aa',
            bot_count=1,
            xp_multiplier=1.0,
            authoritative_vault=True,
            jedi_unlock_level=8,
            shard_port_span=12,
            single_port_mux=False,
        ).clean()

        cluster = sbx_clu.SandboxClusterCoordinator(
            ROOT, cluster_dir, cfg,
            seed=7109, loopback_only=True, isolated_runtime=True,
            game_dir=iso_k1, k2_game_dir=iso_k2,
        )
        gw = cluster.boot_gateway()
        gw_host = gw['host']
        check('k1_and_k2_zones_installed',
              sbx_mod.zone_installed(iso_k1, 'tar_m02aa')
              and sbx_mod.zone_installed(iso_k2, '301nar')
              and sbx_mod.zone_installed(iso_k2, '401dxn'),
              dict(taris=True, nar_shaddaa=True, dxun=True))

        # 1. Boot ONE 1920x1080 client on K1 Taris with --k2merge 1 --hud k2
        cdir = run / 'c1'
        eng_mod.copy_runtime(eset['join'], cdir)
        c1_proc, c1 = _launch_combined_client(
            cdir, iso_k1, iso_k2, 'ExileFerry', f'127.0.0.1:{udp_port}',
            run / 'c1_ExileFerry', cluster, procs, log_files, channels,
        )
        initial_pid = int(c1_proc.pid)
        eng_mod.wait_for(c1.state, lambda st: st.get('state') == 'joined', timeout=35)
        if not (c1.state().get('guest') or {}).get('sent'):
            prof = ProfileStore(run / 'profile_c1.json')
            prio = list(prof.snapshot()['build']['skill_priority'])
            prof.configure({'name': 'ExileFerry', 'build': {'class_name': 'soldier', 'gender': 'male', 'skill_priority': prio}})
            eng_mod.create_guest(c1, prof.snapshot())

        st1, ds1 = _wait_epoch_ready(cluster, c1, 'tar_m02aa', 'k1', timeout=55.0)
        check('k1_taris_boot_with_k2merge',
              ds1.get('game_id') == 'k1' and ds1.get('k2_merged') is True and c1_proc.pid == initial_pid,
              dict(pid=initial_pid, module=ds1.get('module'), game_id=ds1.get('game_id'), k2_merged=ds1.get('k2_merged')))

        marker_line = 'PokeMMO Cross-Epoch Ferry Test Online'
        c1.cmd(f'coopsay {marker_line}')
        mmo_h._pump_cluster(cluster, 1.2)
        c1.cmd('gfx preset enhanced')
        c1.cmd('gfx vkrt 0')
        mmo_h._pump_cluster(cluster, 0.4)
        shots['k1_taris'] = mmo_h._capture_png(c1, cdir, 'shot_1_k1_taris', SHOT_1_K1_TARIS)
        check('shot_1_k1_taris_valid', shots['k1_taris']['bytes'] > 25000 and max(shots['k1_taris']['mean_rgb']) > 10, shots['k1_taris'])

        # 2. Ferry K1 tar_m02aa -> K2 301nar IN THE SAME PROCESS
        c1.cmd('coopsay !travel 301nar')
        st2, ds2 = _wait_epoch_ready(cluster, c1, '301nar', 'k2', timeout=75.0)
        check('ferry_k1_to_k2_nar_shaddaa_same_pid',
              c1_proc.poll() is None and int(c1_proc.pid) == initial_pid and ds2.get('game_id') == 'k2' and ds2.get('module') == '301nar',
              dict(pid=c1_proc.pid, initial_pid=initial_pid, module=ds2.get('module'), game_id=ds2.get('game_id')))

        mmo_h._pump_cluster(cluster, 1.0)
        c1.cmd('gfx preset enhanced')
        c1.cmd('gfx vkrt 0')
        mmo_h._pump_cluster(cluster, 0.4)
        shots['k2_nar'] = mmo_h._capture_png(c1, cdir, 'shot_2_k2_nar', SHOT_2_K2_NAR)
        check('shot_2_k2_nar_valid', shots['k2_nar']['bytes'] > 25000 and max(shots['k2_nar']['mean_rgb']) > 10, shots['k2_nar'])

        # 3. Fly K2 301nar -> Ebon Hawk (ebo_m12aa) -> K2 Dxun (401dxn)
        c1.cmd('coopsay !travel ebo_m12aa')
        _wait_epoch_ready(cluster, c1, 'ebo_m12aa', 'k1', timeout=75.0)
        c1.cmd('coopsay !travel 401dxn')
        st3, ds3 = _wait_epoch_ready(cluster, c1, '401dxn', 'k2', timeout=75.0)
        check('ebon_hawk_route_to_k2_dxun_same_pid',
              c1_proc.poll() is None and int(c1_proc.pid) == initial_pid and ds3.get('module') == '401dxn' and ds3.get('game_id') == 'k2',
              dict(pid=c1_proc.pid, module=ds3.get('module'), game_id=ds3.get('game_id')))

        # Boost to Level 35 & Ascend to Sith Marauder (class 14, feats 159/190, K2 robe a_robe_15) on Dxun!
        dxn = cluster.shards['401dxn']
        dxn_host = dxn['host']
        dxn_host.cmd('coopsandbox set_level ExileFerry 35')
        mmo_h._pump_cluster(cluster, 1.0)
        c1.cmd('coopsay !prestige sith_marauder')
        mmo_h._pump_cluster(cluster, 1.8)
        for eq_cmd in ('coopequip a_robe_15 1', 'coopequip g_w_lghtsbr02 4'):
            try:
                c1.cmd(eq_cmd)
            except RuntimeError:
                pass
        mmo_h._pump_cluster(cluster, 1.2)
        own3 = c1.state('coopsheet') or {}
        classes3 = own3.get('classes') or []
        lvl3 = int(own3.get('level') or 0)
        check('k2_dxun_lv35_sith_marauder_ascension',
              lvl3 >= 35 and any(int(c.get('id', -1)) == 14 for c in classes3),
              dict(total_level=lvl3, classes=classes3, feats_count=len(own3.get('feats') or ())))

        c1.cmd('gfx preset enhanced')
        c1.cmd('gfx vkrt 0')
        mmo_h._pump_cluster(cluster, 0.4)
        shots['k2_dxun'] = mmo_h._capture_png(c1, cdir, 'shot_3_k2_dxun', SHOT_3_K2_DXUN)
        check('shot_3_k2_dxun_valid', shots['k2_dxun']['bytes'] > 25000 and max(shots['k2_dxun']['mean_rgb']) > 10, shots['k2_dxun'])

        # 4. Ferry BACK from K2 401dxn -> K1 tar_m02aa (proves K1 enforces K2 Lv 35 + Class 14 + K2 items & retains chat!)
        c1.cmd('coopsay !travel tar_m02aa')
        st4, ds4 = _wait_epoch_ready(cluster, c1, 'tar_m02aa', 'k1', timeout=75.0)
        mmo_h._pump_cluster(cluster, 1.5)
        st4 = c1.state() or {}
        own4 = c1.state('coopsheet') or {}
        gear4 = c1.state('coopgear') or {}
        sheet4 = st4.get('sheet') or {}
        classes4 = own4.get('classes') or []
        feats4 = {int(f.get('id', -1)) for f in (own4.get('feats') or ()) if isinstance(f, dict)}
        lvl4 = int(own4.get('level') or 0)
        equip4 = {str(k): str(v).lower() for k, v in (sheet4.get('equipment') or {}).items()}
        carried4 = [str(it.get('tpl') or '').lower() for it in (gear4.get('carried') or ())]
        has_robe_15 = (equip4.get('1') == 'a_robe_15') or ('a_robe_15' in carried4)
        chat_after = '\n'.join(c1.cmd('coopchat 80').get('output') or ())
        check('return_to_k1_preserves_pid_lv35_marauder_feats_item_chat',
              c1_proc.poll() is None
              and int(c1_proc.pid) == initial_pid
              and ds4.get('module') == 'tar_m02aa'
              and ds4.get('game_id') == 'k1'
              and ds4.get('k2_merged') is True
              and lvl4 >= 35
              and any(int(c.get('id', -1)) == 14 for c in classes4)
              and 159 in feats4
              and 190 in feats4
              and has_robe_15
              and marker_line in chat_after,
              dict(
                  pid=c1_proc.pid,
                  initial_pid=initial_pid,
                  module=ds4.get('module'),
                  game_id=ds4.get('game_id'),
                  k2_merged=ds4.get('k2_merged'),
                  total_level=lvl4,
                  classes=classes4,
                  has_feat_159=(159 in feats4),
                  has_feat_190=(190 in feats4),
                  has_a_robe_15=has_robe_15,
                  equip_body=equip4.get('1', ''),
                  chat_retained=(marker_line in chat_after),
              ))

        c1.cmd('gfx preset enhanced')
        c1.cmd('gfx vkrt 0')
        mmo_h._pump_cluster(cluster, 0.4)
        shots['k1_return'] = mmo_h._capture_png(c1, cdir, 'shot_4_k1_return', SHOT_4_K1_RETURN)
        check('shot_4_k1_return_valid', shots['k1_return']['bytes'] > 25000 and max(shots['k1_return']['mean_rgb']) > 10, shots['k1_return'])

        report = dict(
            passed=all(c['passed'] for c in checks),
            passed_count=sum(1 for c in checks if c['passed']),
            total_count=len(checks),
            initial_pid=initial_pid,
            checks=checks,
            shots={k: {sk: sv for sk, sv in v.items()} for k, v in shots.items()},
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
