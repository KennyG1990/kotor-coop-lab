"""Real End-to-End 2-Player QA Harness for KotOR: Unscripted.

Tests the REAL shipping pipeline without mocks:
  1. Real Launcher HTTP backend (`launcher_app.py`) starts `tools/sandbox_server.py`
     with `single_port_mux=True` (Single-Port UDP Shield) and `galaxy_mode='combined'`.
  2. Two real headless `engine.exe` clients (`QAA`, `QAB`) connect from `127.0.0.1`
     to the single muxed UDP port and spawn cleanly on `tar_m02aa`.
  3. Zero-Pause Enforcement: `QAA` spamming `Space` & `cooppause 1` cannot pause
     either player; `QAB` continues moving freely across the walkmesh.
  4. Independent Travel / Zero-Tethering over `single_port_mux=True`: `QAA` boards
     the Ebon Hawk (`!board`) -> jumps to `korr_m33aa` while `QAB` stays untouched
     on `tar_m02aa` (same IP `127.0.0.1`, zero eviction, zero story cutscenes/dialogs).
  5. OpenGL frame captures (`qa-playera-korriban.png` & `qa-playerb-taris.png`) for visual inspection.
  6. QoL commands (`!status`, `!where`, `!rest`, `!unstuck`, `!echoes`, `!factions`, `!jobs`),
     negative check (`!travel bogus_planet_999`), clean disconnect + reconnect persistence,
     clean Launcher stop, and zero orphan `engine.exe` verification.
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
import threading
import time
import urllib.error
import urllib.request

from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'tools'))

import mmo_systematic_overhaul_harness as mmo_h  # noqa: E402
from kotor_player2 import (  # noqa: E402
    engine as eng_mod,
    launcher_app,
    sandbox_server as sbx_srv,
)
from kotor_player2.profile import ProfileStore  # noqa: E402
from tools.sandbox_client import build_client_args  # noqa: E402

ARTIFACT_DIR = Path(
    os.environ.get('KOTOR_ARTIFACT_DIR')
    or r'C:\Users\Moshi\.gemini\antigravity\brain\c1eab47f-b606-4466-bfe0-00e2542f8193'
)
SHOT_QAA_KOR = ARTIFACT_DIR / 'qa-playera-korriban.png'
SHOT_QAB_TARIS = ARTIFACT_DIR / 'qa-playerb-taris.png'
SHOT_QAA_NAR_K2 = ARTIFACT_DIR / 'qa-playera-narshaddaa-k2.png'
VALIDATION_PATH = ROOT / 'validation' / '2026-12-03-dedicated-host-stealth-cross-epoch-mux-and-packaging.json'
SCRATCH_REPORT = ARTIFACT_DIR / 'scratch' / 'mmo_full_qa_report.json'


def _no_proxy_opener():
    return urllib.request.build_opener(urllib.request.ProxyHandler({}))


def _http_get(base_url: str, path: str, timeout: float = 15.0) -> dict:
    req = urllib.request.Request(f'{base_url}{path}', method='GET')
    with _no_proxy_opener().open(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode('utf-8'))


def _http_post(base_url: str, path: str, payload: dict, csrf_token: str, timeout: float = 30.0) -> dict:
    req = urllib.request.Request(
        f'{base_url}{path}',
        data=json.dumps(payload).encode('utf-8'),
        headers={
            'Content-Type': 'application/json',
            'Origin': base_url,
            'X-Launcher-Token': csrf_token,
        },
        method='POST',
    )
    try:
        with _no_proxy_opener().open(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode('utf-8'))
    except urllib.error.HTTPError as err:
        raw = err.read().decode('utf-8', 'replace')
        try:
            return json.loads(raw)
        except ValueError:
            return dict(ok=False, http_status=err.code, error=raw)


def _leader_entry(ds: dict) -> dict:
    lid = ds.get('leader')
    pool = list(ds.get('party') or ()) + list(ds.get('nearby') or ())
    for obj in pool:
        if isinstance(obj, dict) and (lid is None or obj.get('id') == lid):
            return obj
    return pool[0] if pool and isinstance(pool[0], dict) else {}


def _pos_of_leader(ds: dict):
    obj = _leader_entry(ds)
    p = obj.get('pos') or obj.get('position')
    if isinstance(p, (list, tuple)) and len(p) >= 3:
        return (float(p[0]), float(p[1]), float(p[2]))
    return None


def _client_ready(ch: eng_mod.Channel, expected_mod: str, expected_game: str = '') -> bool:
    try:
        st = ch.state() or {}
        ds = ch.state('dumpstate') or {}
    except RuntimeError:
        return False
    mod = str(ds.get('module') or '').strip().lower()
    gid = str(ds.get('game_id') or '').strip().lower()
    slot = st.get('slot') or {}
    return bool(
        mod == expected_mod.lower()
        and (not expected_game or gid == expected_game.lower())
        and st.get('state') == 'joined'
        and st.get('loaded')
        and (st.get('sheet') or {}).get('valid')
        and slot.get('status') == 'guest'
        and int(slot.get('id') or 0) > 0
        and ds.get('screen') == 'in_game'
    )


def _wait_client_ready(ch: eng_mod.Channel, expected_mod: str, expected_game: str = '', timeout: float = 90.0):
    deadline = time.monotonic() + timeout
    last = {}
    while time.monotonic() < deadline:
        try:
            st = ch.state() or {}
            ds = ch.state('dumpstate') or {}
            last = dict(
                mod=ds.get('module'),
                gid=ds.get('game_id'),
                state=st.get('state'),
                loaded=st.get('loaded'),
                valid=(st.get('sheet') or {}).get('valid'),
                slot=st.get('slot'),
                screen=ds.get('screen'),
            )
            if _client_ready(ch, expected_mod, expected_game):
                return st, ds
        except RuntimeError:
            pass
        time.sleep(0.30)
    raise TimeoutError(f'Timed out waiting for client in {expected_mod} ({expected_game}): last={last}')


def _launch_headless_client(
    cdir: Path,
    iso_k1: Path,
    iso_k2: Path,
    name: str,
    address: str,
    log_path: Path,
    procs: list,
    log_files: list,
    channels: list,
    *,
    profile_path: Path,
    start_zone: str = 'tar_m02aa',
    startup_timeout: float = 85.0,
):
    cport = eng_mod.available_port(socket.SOCK_STREAM)
    cmd = build_client_args(
        cdir / 'engine.exe',
        iso_k1,
        name,
        address,
        visible=False,
        control_port=cport,
        resolution='1280x720',
        display_mode='windowed',
        start_zone=start_zone,
        galaxy_mode='combined',
        k1_dir=iso_k1,
        k2_dir=iso_k2,
    )
    clog = log_path.open('ab')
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
    ch = None
    while time.monotonic() < deadline:
        if proc.poll() is not None:
            raise RuntimeError(f'Client {name} exited early with code {proc.returncode}')
        try:
            ch = eng_mod.Channel(cport)
            channels.append(ch)
            break
        except OSError:
            time.sleep(0.30)
    if ch is None:
        raise TimeoutError(f'Client {name} control port did not open in {startup_timeout}s')

    eng_mod.wait_for(ch.state, lambda s: (s or {}).get('state') == 'joined', timeout=45.0)
    st = ch.state() or {}
    if not (st.get('guest') or {}).get('sent'):
        prof = ProfileStore(profile_path)
        prio = list(prof.snapshot()['build']['skill_priority'])
        prof.configure({
            'name': name,
            'build': {'class_name': 'soldier', 'gender': 'female', 'skill_priority': prio},
        })
        eng_mod.create_guest(ch, prof.snapshot())
    return proc, ch


def _count_engine_processes() -> int:
    if os.name != 'nt':
        return 0
    try:
        res = subprocess.run(
            ['tasklist', '/FI', 'IMAGENAME eq engine.exe', '/NH'],
            capture_output=True, text=True, timeout=10,
            creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0),
        )
        return sum(1 for ln in (res.stdout or '').splitlines() if 'engine.exe' in ln.lower())
    except Exception:
        return -1


def main() -> int:
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8', errors='replace')
    os.environ['REONE_COOP_LOOPBACK'] = '1'
    stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    run = ROOT / 'local' / 'player2-engine-runs' / f'{stamp}-full-qa'
    server_dir = run / 'server'
    server_dir.mkdir(parents=True, exist_ok=True)

    checks = []
    shots = {}

    def check(name: str, passed: bool, detail=None):
        ok = bool(passed)
        checks.append(dict(name=name, passed=ok, detail=detail))
        print(f"[{'PASS' if ok else 'FAIL'}] {name}: {json.dumps(detail, ensure_ascii=False)[:320]}", flush=True)
        return ok

    procs = []
    log_files = []
    channels = []
    httpd = None
    http_thread = None
    state = None

    try:
        eset = eng_mod.engine_set(ROOT)
        iso_k1 = mmo_h._build_isolated_game_dir(ROOT / 'test-install', run / 'iso-k1')
        iso_k2 = mmo_h._build_isolated_game_dir(ROOT / 'games' / 'k2', run / 'iso-k2')

        # Avoid default 27015 and reserved cluster span
        mux_port = eng_mod.available_port(socket.SOCK_DGRAM)
        while 27000 <= mux_port <= 27050:
            mux_port = eng_mod.available_port(socket.SOCK_DGRAM)

        state = launcher_app.LauncherState(
            ROOT,
            sandbox_server_dir=server_dir,
            sandbox_loopback_only=True,
        )
        httpd = launcher_app.make_launcher_server(state, port=0)
        http_port = int(httpd.server_port)
        base_url = f'http://127.0.0.1:{http_port}'
        http_thread = threading.Thread(target=httpd.serve_forever, kwargs=dict(poll_interval=0.1), daemon=True)
        http_thread.start()

        # 1. Start Dedicated Server via REAL Launcher HTTP API with single_port_mux=True
        start_res = _http_post(
            base_url,
            '/api/sandbox/start-server',
            dict(
                server_name='QA Live Test Server',
                port=mux_port,
                max_players=4,
                galaxy_mode='combined',
                zone_id='tar_m02aa',
                bot_count=0,
                single_port_mux=True,
                xp_multiplier=1.0,
                enforce_raid_level_gate=False,
            ),
            state.csrf_token,
            timeout=30.0,
        )
        srv_snap = {}
        boot_deadline = time.monotonic() + 140.0
        while time.monotonic() < boot_deadline:
            srv_snap = _http_get(base_url, '/api/sandbox/server-status')
            shards = [str(s.get('zone') or '') for s in (srv_snap.get('active_shards') or ())]
            if srv_snap.get('running') and srv_snap.get('rcon_ready') and 'tar_m02aa' in shards:
                break
            if srv_snap.get('exit_code') not in (None, 0):
                raise RuntimeError(f"Launcher-started server exited early: {srv_snap.get('exit_code')} tail={srv_snap.get('log_tail')}")
            time.sleep(0.5)
        else:
            raise TimeoutError(f'Launcher-started server timed out booting: {srv_snap}')

        rcon_status = _http_post(base_url, '/api/sandbox/rcon', dict(command='status'), state.csrf_token)
        rcon_health = _http_post(base_url, '/api/sandbox/rcon', dict(command='health'), state.csrf_token)
        check(
            'launcher_boots_real_single_port_mux_server',
            bool(start_res.get('ok'))
            and srv_snap.get('running')
            and srv_snap.get('rcon_ready')
            and bool((srv_snap.get('config') or {}).get('single_port_mux'))
            and bool(rcon_status.get('ok'))
            and bool(rcon_health.get('ok')),
            dict(
                mux_port=mux_port,
                shards=[s.get('zone') for s in (srv_snap.get('active_shards') or ())],
                rcon_ok=rcon_status.get('ok'),
                health_ok=rcon_health.get('ok'),
            ),
        )

        # 2. Launch TWO real clients (QAA and QAB) against single mux UDP port from 127.0.0.1
        c1_dir = run / 'c1'
        c2_dir = run / 'c2'
        eng_mod.copy_runtime(eset['join'], c1_dir)
        eng_mod.copy_runtime(eset['join'], c2_dir)

        addr = f'127.0.0.1:{mux_port}'
        c1_proc, c1 = _launch_headless_client(
            c1_dir, iso_k1, iso_k2, 'QAA', addr, run / 'qaa_1.log',
            procs, log_files, channels, profile_path=run / 'prof_qaa.json',
        )
        c2_proc, c2 = _launch_headless_client(
            c2_dir, iso_k1, iso_k2, 'QAB', addr, run / 'qab_1.log',
            procs, log_files, channels, profile_path=run / 'prof_qab.json',
        )
        st1, ds1 = _wait_client_ready(c1, 'tar_m02aa', 'k1', timeout=80.0)
        st2, ds2 = _wait_client_ready(c2, 'tar_m02aa', 'k1', timeout=80.0)
        # Allow server daemon step (0.45s) + replication to apply auto-equipped starter kits to both clients
        eq_deadline = time.monotonic() + 8.0
        eq1 = {}
        eq2 = {}
        while time.monotonic() < eq_deadline:
            st1 = c1.state() or st1
            st2 = c2.state() or st2
            ds1 = c1.state('dumpstate') or ds1
            ds2 = c2.state('dumpstate') or ds2
            eq1 = (st1.get('sheet') or {}).get('equipment') or _leader_entry(ds1).get('equipped') or {}
            eq2 = (st2.get('sheet') or {}).get('equipment') or _leader_entry(ds2).get('equipped') or {}
            if len(eq1) >= 1 and len(eq2) >= 1:
                break
            time.sleep(0.35)
        rcon_both = _http_post(base_url, '/api/sandbox/rcon', dict(command='status'), state.csrf_token)
        rcon_both_data = rcon_both.get('data') or {}
        players_online = list(rcon_both_data.get('online_players') or [])
        pos1 = _pos_of_leader(ds1)
        pos2 = _pos_of_leader(ds2)
        lead1 = _leader_entry(ds1)
        lead2 = _leader_entry(ds2)
        hp1 = int(lead1.get('maxhp') or 0)
        hp2 = int(lead2.get('maxhp') or 0)
        check(
            'two_clients_join_single_port_mux_same_ip',
            ds1.get('module') == 'tar_m02aa'
            and ds2.get('module') == 'tar_m02aa'
            and ds1.get('paused') is False
            and ds2.get('paused') is False
            and pos1 is not None
            and pos2 is not None
            and hp1 > 0
            and hp2 > 0
            and len(eq1) >= 1
            and len(eq2) >= 1
            and len(players_online) >= 2,
            dict(
                online_count=len(players_online),
                online_names=[p.get('name') for p in players_online if isinstance(p, dict)],
                qaa_hp=hp1,
                qab_hp=hp2,
                qaa_eq=eq1,
                qab_eq=eq2,
            ),
        )

        # 2b. Dedicated host dummy must be hidden / non-selectable on both clients
        non_lead_1 = [obj for obj in (ds1.get('party') or ()) if isinstance(obj, dict) and obj.get('id') != ds1.get('leader')]
        non_lead_2 = [obj for obj in (ds2.get('party') or ()) if isinstance(obj, dict) and obj.get('id') != ds2.get('leader')]
        check(
            'dedicated_host_dummy_hidden_and_unselectable',
            all(obj.get('selectable') is False for obj in non_lead_1)
            and all(obj.get('selectable') is False for obj in non_lead_2),
            dict(
                qaa_non_leader_party=[dict(id=o.get('id'), selectable=o.get('selectable')) for o in non_lead_1],
                qab_non_leader_party=[dict(id=o.get('id'), selectable=o.get('selectable')) for o in non_lead_2],
            ),
        )

        # 3. Zero-Pause Enforcement across both players (replicated client coopmove while peer spams Space + cooppause 1)
        qab_start = pos2
        # Pick a guaranteed walkable destination near a hub terminal if visible, else fallback offset
        walk_target = (qab_start[0] + 2.5, qab_start[1])
        for nb in (ds2.get('nearby') or ()):
            if isinstance(nb, dict) and str(nb.get('tag') or '').startswith('mmo_'):
                nbp = nb.get('pos') or nb.get('position')
                if isinstance(nbp, (list, tuple)) and len(nbp) >= 2:
                    dist_nb = math.hypot(float(nbp[0]) - qab_start[0], float(nbp[1]) - qab_start[1])
                    if dist_nb > 1.2:
                        walk_target = (float(nbp[0]), float(nbp[1]))
                        break
        try:
            c2.cmd(f'coopmove {walk_target[0]:.2f} {walk_target[1]:.2f} 1')
        except RuntimeError:
            pass
        for _ in range(4):
            for cmd in ('key Space', 'cooppause 1'):
                try:
                    c1.cmd(cmd)
                except RuntimeError:
                    pass
            time.sleep(0.40)
        ds1_p = c1.state('dumpstate') or {}
        ds2_p = c2.state('dumpstate') or {}
        qab_after_move = _pos_of_leader(ds2_p) or qab_start
        moved_dist = math.hypot(qab_after_move[0] - qab_start[0], qab_after_move[1] - qab_start[1])
        check(
            'zero_pause_enforced_across_clients',
            ds1_p.get('paused') is False
            and ds2_p.get('paused') is False
            and moved_dist > 0.15,
            dict(
                qaa_paused=ds1_p.get('paused'),
                qab_paused=ds2_p.get('paused'),
                qab_moved_m=round(moved_dist, 3),
                walk_target=[round(walk_target[0], 2), round(walk_target[1], 2)],
            ),
        )

        # 4. Independent Travel / Zero-Tethering over single_port_mux=True (SAME IP 127.0.0.1!)
        qab_before_pos = _pos_of_leader(c2.state('dumpstate') or {})
        c1.cmd('coopsay !board')
        _st1_ship, ds1_ship = _wait_client_ready(c1, 'ebo_m12aa', 'k1', timeout=95.0)
        ds2_during_board = c2.state('dumpstate') or {}

        c1.cmd('coopsay !travel korr_m33aa')
        _st1_kor, ds1_kor = _wait_client_ready(c1, 'korr_m33aa', 'k1', timeout=95.0)
        time.sleep(1.5)
        ds2_after_kor = c2.state('dumpstate') or {}
        st2_after_kor = c2.state() or {}
        qab_after_pos = _pos_of_leader(ds2_after_kor)
        drift_m = (
            math.hypot(qab_after_pos[0] - qab_before_pos[0], qab_after_pos[1] - qab_before_pos[1])
            if (qab_before_pos and qab_after_pos) else 999.0
        )

        # OpenGL visual captures on separate planets simultaneously!
        for ch_x in (c1, c2):
            try:
                ch_x.cmd('gfx preset enhanced')
                ch_x.cmd('gfx vkrt 0')
            except RuntimeError:
                pass
        time.sleep(0.5)
        shots['qaa_korriban'] = mmo_h._capture_png(c1, c1_dir, 'qa_playera_korriban', SHOT_QAA_KOR)
        shots['qab_taris'] = mmo_h._capture_png(c2, c2_dir, 'qa_playerb_taris', SHOT_QAB_TARIS)

        check(
            'independent_planet_travel_zero_tether_under_single_port_mux',
            ds1_ship.get('module') == 'ebo_m12aa'
            and ds1_kor.get('module') == 'korr_m33aa'
            and ds2_during_board.get('module') == 'tar_m02aa'
            and ds2_after_kor.get('module') == 'tar_m02aa'
            and st2_after_kor.get('state') == 'joined'
            and ds2_after_kor.get('paused') is False
            and ds1_kor.get('conversation') is None
            and ds2_after_kor.get('conversation') is None
            and not ds1_kor.get('movie')
            and not ds2_after_kor.get('movie')
            and drift_m < 1.5
            and shots['qaa_korriban']['bytes'] > 15000
            and max(shots['qaa_korriban']['mean_rgb']) > 8
            and shots['qab_taris']['bytes'] > 15000
            and max(shots['qab_taris']['mean_rgb']) > 8,
            dict(
                qaa_ship=ds1_ship.get('module'),
                qaa_dest=ds1_kor.get('module'),
                qab_during=ds2_during_board.get('module'),
                qab_after=ds2_after_kor.get('module'),
                qab_drift_m=round(drift_m, 3),
                qaa_conv=ds1_kor.get('conversation'),
                qab_conv=ds2_after_kor.get('conversation'),
                shots=shots,
            ),
        )

        # 4b. Cross-Epoch K1 (korr_m33aa) -> K2 (301nar) Ferry with SAME OS PID under single_port_mux=True while QAB stays on K1 Taris
        qaa_pid = int(c1_proc.pid)
        c1.cmd('coopsay !travel 301nar')
        _st1_nar, ds1_nar = _wait_client_ready(c1, '301nar', 'k2', timeout=95.0)
        time.sleep(1.2)
        ds2_after_nar = c2.state('dumpstate') or {}
        st2_after_nar = c2.state() or {}
        qab_pos_nar = _pos_of_leader(ds2_after_nar)
        drift_nar_m = (
            math.hypot(qab_pos_nar[0] - qab_before_pos[0], qab_pos_nar[1] - qab_before_pos[1])
            if (qab_before_pos and qab_pos_nar) else 999.0
        )
        try:
            c1.cmd('gfx preset enhanced')
            c1.cmd('gfx vkrt 0')
        except RuntimeError:
            pass
        time.sleep(0.5)
        shots['qaa_narshaddaa_k2'] = mmo_h._capture_png(c1, c1_dir, 'qa_playera_nar_k2', SHOT_QAA_NAR_K2)
        check(
            'cross_epoch_k1_to_k2_ferry_under_single_port_mux',
            c1_proc.poll() is None
            and int(c1_proc.pid) == qaa_pid
            and ds1_nar.get('module') == '301nar'
            and ds1_nar.get('game_id') == 'k2'
            and ds1_nar.get('paused') is False
            and ds1_nar.get('conversation') is None
            and not ds1_nar.get('movie')
            and ds2_after_nar.get('module') == 'tar_m02aa'
            and ds2_after_nar.get('game_id') == 'k1'
            and st2_after_nar.get('state') == 'joined'
            and drift_nar_m < 1.5
            and shots['qaa_narshaddaa_k2']['bytes'] > 15000
            and max(shots['qaa_narshaddaa_k2']['mean_rgb']) > 8,
            dict(
                qaa_pid=qaa_pid,
                qaa_mod=ds1_nar.get('module'),
                qaa_game_id=ds1_nar.get('game_id'),
                qab_mod=ds2_after_nar.get('module'),
                qab_game_id=ds2_after_nar.get('game_id'),
                qab_drift_m=round(drift_nar_m, 3),
                shot=shots['qaa_narshaddaa_k2'],
            ),
        )

        # 5. QoL commands + Negative-path invalid travel + Clean Disconnect & Reconnect persistence
        for qol_cmd in ('!status', '!where', '!rest', '!unstuck', '!echoes', '!factions', '!jobs', '!travel bogus_planet_999'):
            c2.cmd(f'coopsay {qol_cmd}')
            time.sleep(0.35)
        time.sleep(1.0)
        ds2_qol = c2.state('dumpstate') or {}
        st2_qol = c2.state() or {}
        check(
            'qol_commands_and_negative_invalid_travel',
            ds2_qol.get('module') == 'tar_m02aa'
            and st2_qol.get('state') == 'joined'
            and ds2_qol.get('paused') is False
            and ds2_qol.get('screen') == 'in_game',
            dict(module=ds2_qol.get('module'), state=st2_qol.get('state'), paused=ds2_qol.get('paused')),
        )

        # Clean disconnect QAB and reconnect in fresh process using same client dir (persisted vault & owner_token)
        try:
            c2.cmd('quit')
        except Exception:
            pass
        channels.remove(c2)
        c2_proc.wait(timeout=12)
        time.sleep(1.5)
        srv_after_quit = _http_get(base_url, '/api/sandbox/server-status')
        online_names_mid = [
            p.get('name') for p in ((srv_after_quit.get('status') or {}).get('online_players') or ())
            if isinstance(p, dict)
        ]

        c2_re_proc, c2_re = _launch_headless_client(
            c2_dir, iso_k1, iso_k2, 'QAB', addr, run / 'qab_2_rejoin.log',
            procs, log_files, channels, profile_path=run / 'prof_qab.json',
        )
        st2_re, ds2_re = _wait_client_ready(c2_re, 'tar_m02aa', 'k1', timeout=80.0)
        rejoin_deadline = time.monotonic() + 8.0
        online_rejoined = []
        eq2_re = {}
        while time.monotonic() < rejoin_deadline:
            rcon_re = _http_post(base_url, '/api/sandbox/rcon', dict(command='status'), state.csrf_token)
            rcon_re_data = rcon_re.get('data') or {}
            online_rejoined = [
                p.get('name')
                for p in (rcon_re_data.get('online_players') or ())
                if isinstance(p, dict)
            ]
            st2_re = c2_re.state() or st2_re
            ds2_re = c2_re.state('dumpstate') or ds2_re
            eq2_re = (st2_re.get('sheet') or {}).get('equipment') or _leader_entry(ds2_re).get('equipped') or {}
            if 'QAB' in online_rejoined and 'QAA' in online_rejoined and len(eq2_re) >= 1:
                break
            time.sleep(0.45)
        check(
            'disconnect_and_reconnect_no_ghost_duplicate',
            'QAA' in online_names_mid
            and ds2_re.get('module') == 'tar_m02aa'
            and ds2_re.get('paused') is False
            and (st2_re.get('sheet') or {}).get('valid')
            and len(eq2_re) >= 1
            and online_rejoined.count('QAB') == 1
            and 'QAA' in online_rejoined,
            dict(online_mid=online_names_mid, online_rejoined=online_rejoined, qab_rejoined_eq=eq2_re),
        )

        # 6. Clean client exit + Launcher stop-server + zero orphan check
        for ch_x in list(channels):
            try:
                ch_x.cmd('quit')
            except Exception:
                pass
        channels.clear()
        for p in procs:
            if p.poll() is None:
                try:
                    p.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    p.terminate()
                    try:
                        p.wait(timeout=4)
                    except Exception:
                        p.kill()

        stop_res = _http_post(base_url, '/api/sandbox/stop-server', {}, state.csrf_token, timeout=30.0)
        stop_deadline = time.monotonic() + 20.0
        post_stop_snap = _http_get(base_url, '/api/sandbox/server-status')
        while post_stop_snap.get('running') and time.monotonic() < stop_deadline:
            time.sleep(0.35)
            post_stop_snap = _http_get(base_url, '/api/sandbox/server-status')
        time.sleep(0.8)
        orphan_count = _count_engine_processes()
        check(
            'launcher_clean_shutdown_zero_orphans',
            bool(stop_res.get('ok'))
            and not post_stop_snap.get('running')
            and orphan_count == 0,
            dict(
                stop_ok=stop_res.get('ok'),
                running_after_stop=post_stop_snap.get('running'),
                exit_code=post_stop_snap.get('exit_code'),
                orphan_engine_count=orphan_count,
            ),
        )

        report = dict(
            date='2026-12-03',
            lane='QA-E2E-Real',
            galaxy_mode='combined',
            single_port_mux=True,
            passed=all(c['passed'] for c in checks),
            passed_count=sum(1 for c in checks if c['passed']),
            total_count=len(checks),
            checks=checks,
        )
        VALIDATION_PATH.parent.mkdir(parents=True, exist_ok=True)
        VALIDATION_PATH.write_text(json.dumps(report, indent=2) + '\n', encoding='utf-8')
        SCRATCH_REPORT.parent.mkdir(parents=True, exist_ok=True)
        SCRATCH_REPORT.write_text(json.dumps(report, indent=2) + '\n', encoding='utf-8')
        print(json.dumps(report, indent=2), flush=True)
        return 0 if report['passed'] else 1
    finally:
        for ch_x in channels:
            try:
                ch_x.cmd('quit')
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
        if state is not None and state.sandbox_server_proc is not None and state.sandbox_server_proc.poll() is None:
            try:
                state.stop_sandbox_server()
            except Exception:
                pass
        if httpd is not None:
            try:
                httpd.shutdown()
                httpd.server_close()
            except Exception:
                pass
        for lf in log_files:
            try:
                lf.close()
            except Exception:
                pass


if __name__ == '__main__':
    rc = 1
    try:
        rc = main()
    finally:
        sys.stdout.flush()
        sys.stderr.flush()
    os._exit(rc)
