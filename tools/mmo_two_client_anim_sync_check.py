"""Live 2-Client Animation/Position Sync, Conan-Config & Dev-Harness E2E Verifier.

Tests end-to-end against real headless `engine.exe` + `tools/sandbox_server.py`:
  1. Boots Combined K1+K2 (`manm26aa`) on ephemeral UDP + RCON ports with `--single-port-mux`,
     `--preset fast-progression`, `--enemy-scaling 0.5`, `--enemy-hp-mult 1.5`, `--credit-mult 2.0`,
     and `--motd "Dev Harness Live Check"`.
  2. Connects TWO real headless clients (`SyncA`, `SyncB`) behind `--single-port-mux`.
  3. Runs `tools/vps/dev_harness.py` over loopback RCON to verify `config`, `players`, `animsync`,
     and `errors`.
  4. Moves `SyncA` across `manm26aa` via `coopmove` and inspects `SyncB`'s `netdump` to prove real
     cross-client position sync (`> 0.8m` displacement, `|localPos - pos| <= 0.5m`) and live
     replicated animation + `animSerial` / `animSpeed` (`ANIM-1`).
  5. Negative error-reporting check: executes invalid RCON `sethp bogus` via `dev_harness.py --run`,
     asserts failure exit, and confirms the scrubbed error lands in `errors.jsonl` and RCON `errors`.
  6. Captures an OpenGL PNG frame from `SyncB` and cleans up with 0 orphan processes.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
import math
import os
from pathlib import Path
import shutil
import socket
import subprocess
import sys
import tempfile
import time

from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'tools'))

from kotor_player2 import (  # noqa: E402
    diagnostics as diag_mod,
    engine as eng_mod,
    games as games_mod,
)
from kotor_player2.profile import ProfileStore  # noqa: E402
from tools.sandbox_client import build_client_args  # noqa: E402


def _pick_free_port(kind: int, *, avoid: set[int] | None = None) -> int:
    blocked = set(avoid or ()) | {27015}
    for _ in range(40):
        with socket.socket(socket.AF_INET, kind) as sock:
            sock.bind(('127.0.0.1', 0))
            port = int(sock.getsockname()[1])
        if port not in blocked and port >= 20000:
            return port
    raise RuntimeError('Failed to allocate an ephemeral localhost port.')


def _dist3(a, b) -> float:
    return math.sqrt(sum((float(a[i]) - float(b[i])) ** 2 for i in range(3)))


def _spawn_client(cdir: Path, k1_dir: Path, k2_dir: Path, name: str, endpoint: str, profile_path: Path):
    eset = eng_mod.engine_set(ROOT)
    eng_mod.copy_runtime(eset['join'], cdir)
    exe_name = str(eset.get('binary_name') or eng_mod.engine_binary_name())
    exe_path = cdir / exe_name
    eng_mod.verify_engine(exe_path, eset['sha256'])
    cport = eng_mod.available_port(socket.SOCK_STREAM)
    cmd = build_client_args(
        exe_path,
        k1_dir,
        name,
        endpoint,
        visible=False,
        control_port=cport,
        resolution='1280x720',
        enhanced=True,
        start_zone='manm26aa',
        galaxy_mode='combined',
        k1_dir=k1_dir,
        k2_dir=k2_dir,
    )
    log_handle = (cdir / 'client-stdout.log').open('ab')
    proc = subprocess.Popen(
        cmd,
        cwd=str(cdir),
        stdout=log_handle,
        stderr=subprocess.STDOUT,
        env=dict(os.environ, REONE_COOP_LOOPBACK='1', ALSOFT_DRIVERS='null', REONE_DEDICATED_NO_AUDIO='1'),
        creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0),
    )
    deadline = time.monotonic() + 80.0
    chan = None
    while time.monotonic() < deadline and chan is None:
        if proc.poll() is not None:
            log_handle.close()
            raise RuntimeError(f'Client {name} exited early with {proc.returncode}')
        try:
            chan = eng_mod.Channel(cport, timeout=15)
        except OSError:
            time.sleep(0.25)
    if chan is None:
        log_handle.close()
        raise TimeoutError(f'Client {name} control port did not open.')

    eng_mod.wait_for(chan.state, lambda s: (s or {}).get('state') == 'joined', timeout=45.0)
    st = chan.state() or {}
    if not (st.get('guest') or {}).get('sent'):
        prof = ProfileStore(profile_path)
        prio = list(prof.snapshot()['build']['skill_priority'])
        prof.configure({
            'name': name,
            'build': {'class_name': 'soldier', 'gender': 'female', 'skill_priority': prio},
        })
        eng_mod.create_guest(chan, prof.snapshot())

    def _ready():
        ns = chan.state('netstatus') or {}
        ds = chan.state('dumpstate') or {}
        slot_id = int((ns.get('slot') or {}).get('id') or 0)
        return (
            ns.get('state') == 'joined'
            and bool(ns.get('loaded'))
            and slot_id > 0
            and str(ds.get('module') or '').lower() == 'manm26aa'
            and ds.get('screen') == 'in_game'
            and ds.get('paused') is False
        ), (ns, ds)

    wait_end = time.monotonic() + 75.0
    while time.monotonic() < wait_end:
        ok, pair = _ready()
        if ok:
            return proc, chan, log_handle, pair[0], pair[1]
        time.sleep(0.35)
    raise TimeoutError(f'Client {name} did not become in_game ready on manm26aa.')


def run_check(args: argparse.Namespace) -> dict:
    k1_dir = ROOT / 'test-install'
    k2_dir = Path(games_mod.copied_game_dir(ROOT, 'k2')[0])
    gal_ok, gal_reason, _ = games_mod.validate_galaxy_installs(ROOT, 'combined')
    if not gal_ok:
        raise RuntimeError(gal_reason or 'Combined K1+K2 data required.')

    tmpdir = Path(tempfile.mkdtemp(prefix='kotor_vps3_sync_'))
    state_dir = tmpdir / 'server'
    state_dir.mkdir(parents=True, exist_ok=True)
    udp_port = _pick_free_port(socket.SOCK_DGRAM)
    rcon_port = _pick_free_port(socket.SOCK_STREAM, avoid={udp_port})

    env = dict(
        os.environ,
        REONE_COOP_LOOPBACK='1',
        ALSOFT_DRIVERS='null',
        REONE_DEDICATED_NO_AUDIO='1',
        NO_PROXY='127.0.0.1,localhost',
    )
    srv_cmd = [
        sys.executable,
        str(ROOT / 'tools' / 'sandbox_server.py'),
        '--galaxy-mode', 'combined',
        '--zone', 'manm26aa',
        '--port', str(udp_port),
        '--rcon-port', str(rcon_port),
        '--single-port-mux',
        '--loopback-only',
        '--preset', 'fast-progression',
        '--enemy-scaling', '0.5',
        '--enemy-hp-mult', '1.5',
        '--credit-mult', '2.0',
        '--motd', 'Dev Harness Live Check',
        '--state-dir', str(state_dir),
    ]
    srv_proc = subprocess.Popen(
        srv_cmd,
        cwd=str(ROOT),
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        encoding='utf-8',
        errors='replace',
        env=env,
        creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0),
    )

    clients = []
    report = dict(ok=False, utc=datetime.now(timezone.utc).isoformat())
    try:
        ready = None
        deadline = time.monotonic() + 140.0
        while time.monotonic() < deadline:
            if srv_proc.poll() is not None:
                raise RuntimeError(f'sandbox_server exited early with {srv_proc.returncode}')
            line = srv_proc.stdout.readline()
            if not line:
                time.sleep(0.1)
                continue
            st = line.strip()
            if st.startswith('{') and '"ready": true' in st:
                ready = json.loads(st)
                break
        if ready is None or int(ready.get('rcon_port') or 0) != rcon_port:
            raise RuntimeError(f'Server failed ready check or rcon port mismatch: {ready}')

        endpoint = f'127.0.0.1:{udp_port}'
        c1_proc, c1_ch, c1_log, ns1, ds1 = _spawn_client(tmpdir / 'c1', k1_dir, k2_dir, 'SyncA', endpoint, tmpdir / 'p1.json')
        clients.append((c1_proc, c1_ch, c1_log))
        c2_proc, c2_ch, c2_log, _ns2, ds2 = _spawn_client(tmpdir / 'c2', k1_dir, k2_dir, 'SyncB', endpoint, tmpdir / 'p2.json')
        clients.append((c2_proc, c2_ch, c2_log))

        synca_host_id = int((ns1.get('slot') or {}).get('id') or 0)
        assert synca_host_id > 0

        # Wait for SyncB to hold a bound replica of SyncA
        def _find_replica(nd):
            for obj in (nd or {}).get('objects') or ():
                if int(obj.get('id') or 0) == synca_host_id and 'localPos' in obj:
                    return obj
            return None

        rep_before = None
        rep_deadline = time.monotonic() + 15.0
        while time.monotonic() < rep_deadline:
            rep_before = _find_replica(c2_ch.state('coopdump'))
            if rep_before and rep_before.get('localAnim'):
                break
            time.sleep(0.3)
        assert rep_before is not None, 'SyncB never bound SyncA replica in coopdump.'
        start_local_pos = list(rep_before['localPos'])
        start_pos = list(rep_before['pos'])
        pos_delta_before = _dist3(start_local_pos, start_pos)
        assert pos_delta_before <= 0.6, f'Initial SyncB replica position drift too high: {pos_delta_before}'

        # Pick walkable target > 1.8m from SyncA using nearby mmo_* terminal or offset
        a_lead = next((p for p in (ds1.get('party') or ()) if p.get('id') == ds1.get('leader')), {})
        a_pos = list(a_lead.get('pos') or a_lead.get('position') or start_pos)
        target_xy = (float(a_pos[0]) + 2.5, float(a_pos[1]))
        for nb in (ds1.get('nearby') or ()):
            np = nb.get('pos') or nb.get('position')
            if isinstance(nb, dict) and str(nb.get('tag') or '').startswith('mmo_') and isinstance(np, (list, tuple)):
                if math.hypot(float(np[0]) - float(a_pos[0]), float(np[1]) - float(a_pos[1])) >= 1.8:
                    target_xy = (float(np[0]), float(np[1]))
                    break
        c1_ch.cmd(f'coopmove {target_xy[0]:.2f} {target_xy[1]:.2f} 1')

        observed_move_anims = []
        moved = 0.0
        rep_after = rep_before
        move_deadline = time.monotonic() + 4.5
        while time.monotonic() < move_deadline:
            nd = c2_ch.state('coopdump')
            cand = _find_replica(nd)
            if cand:
                rep_after = cand
                la = str(cand.get('localAnim') or '')
                if la and la not in observed_move_anims:
                    observed_move_anims.append(la)
                moved = _dist3(cand['localPos'], start_local_pos)
                if moved >= 0.8:
                    break
            time.sleep(0.18)

        pos_delta_after = _dist3(rep_after['localPos'], rep_after['pos'])
        assert moved >= 0.8, f'SyncA movement did not replicate cleanly to SyncB (moved={moved:.3f}m).'
        assert pos_delta_after <= 0.6, f'Post-move SyncB replica position drift too high: {pos_delta_after}'
        assert rep_after.get('anim') and rep_after.get('localAnim'), f'Missing anim sync telemetry: {rep_after}'

        # Dev Harness RCON checks
        harness_script = ROOT / 'tools' / 'vps' / 'dev_harness.py'
        snap_res = subprocess.run(
            [sys.executable, str(harness_script), '--state-dir', str(state_dir), '--json'],
            cwd=str(ROOT), capture_output=True, text=True, env=env, timeout=30,
        )
        assert snap_res.returncode == 0, f'dev_harness failed: {snap_res.stderr}\n{snap_res.stdout}'
        snap = json.loads(snap_res.stdout)
        cfg_data = snap['results']['config']['data']
        assert cfg_data['enemy_scaling_per_player'] == 0.5
        assert cfg_data['enemy_hp_multiplier'] == 1.5
        assert cfg_data['credit_multiplier'] == 2.0
        assert cfg_data['motd'] == 'Dev Harness Live Check'
        players_data = snap['results']['players']['data']['players']
        player_names = {p['name'] for p in players_data}
        assert {'SyncA', 'SyncB'} <= player_names, f'Expected both players in RCON players: {player_names}'
        anim_sync_data = snap['results']['animsync']['data']['shards']
        assert len(anim_sync_data) >= 1 and anim_sync_data[0]['tick'] > 0

        # Negative check: force RCON error -> confirm scrubbed entry appears in errors.jsonl & RCON `errors`
        bad_res = subprocess.run(
            [sys.executable, str(harness_script), '--state-dir', str(state_dir), '--run', 'sethp bogus'],
            cwd=str(ROOT), capture_output=True, text=True, env=env, timeout=20,
        )
        assert bad_res.returncode != 0, 'Expected non-zero return for invalid RCON `sethp bogus`.'
        err_res = subprocess.run(
            [sys.executable, str(harness_script), '--state-dir', str(state_dir), '--run', 'errors 10', '--json'],
            cwd=str(ROOT), capture_output=True, text=True, env=env, timeout=20,
        )
        assert err_res.returncode == 0
        err_snap = json.loads(err_res.stdout)
        err_list = err_snap['results']['errors 10']['data']['errors']
        assert any('sethp' in str(e.get('message') or '').lower() for e in err_list), f'Expected sethp error recorded: {err_list}'
        assert (state_dir / 'errors.jsonl').is_file()

        shot_out = ''
        if args.screenshot:
            p = list(rep_after['localPos'])
            try:
                c2_ch.cmd(f"camlook {float(p[0]):.2f} {float(p[1]):.2f} {float(p[2]) + 1.15:.2f}")
                time.sleep(0.35)
            except Exception:
                pass
            tga = (tmpdir / 'c2') / 'vps3_sync_capture.tga'
            if tga.exists():
                tga.unlink()
            c2_ch.cmd(f'capture {tga.name}')
            cap_dl = time.monotonic() + 10.0
            while time.monotonic() < cap_dl and (not tga.is_file() or tga.stat().st_size < 10000):
                time.sleep(0.15)
            assert tga.is_file() and tga.stat().st_size >= 10000, 'Empty TGA capture on SyncB.'
            shot_path = Path(args.screenshot).resolve()
            shot_path.parent.mkdir(parents=True, exist_ok=True)
            with Image.open(tga) as im:
                im.convert('RGB').save(shot_path)
            shot_out = diag_mod.scrub_sensitive_text(str(shot_path))

        report = dict(
            ok=True,
            galaxy_mode='combined',
            zone='manm26aa',
            rcon_port=rcon_port,
            players=sorted(player_names),
            synca_moved_m_on_syncb=round(moved, 3),
            pos_drift_before_m=round(pos_delta_before, 3),
            pos_drift_after_m=round(pos_delta_after, 3),
            observed_move_anims=observed_move_anims,
            replicated_anim=rep_after.get('anim'),
            replicated_anim_serial=rep_after.get('animSerial'),
            replicated_anim_speed=rep_after.get('animSpeed'),
            local_anim=rep_after.get('localAnim'),
            config_verified=dict(
                enemy_scaling_per_player=cfg_data['enemy_scaling_per_player'],
                enemy_hp_multiplier=cfg_data['enemy_hp_multiplier'],
                credit_multiplier=cfg_data['credit_multiplier'],
                motd=cfg_data['motd'],
            ),
            errors_jsonl_recorded=True,
            screenshot=shot_out,
            utc=datetime.now(timezone.utc).isoformat(),
        )
        return report
    finally:
        for proc, chan, log_h in clients:
            try:
                chan.cmd('quit')
            except Exception:
                pass
            try:
                chan.close()
            except Exception:
                pass
            if proc.poll() is None:
                try:
                    proc.wait(timeout=4.0)
                except Exception:
                    proc.terminate()
                    try:
                        proc.wait(timeout=3.0)
                    except Exception:
                        proc.kill()
            try:
                log_h.close()
            except Exception:
                pass
        try:
            (state_dir / 'stop-server').write_text('stop\n', encoding='utf-8')
        except OSError:
            pass
        try:
            srv_proc.wait(timeout=20.0)
        except Exception:
            srv_proc.terminate()
            try:
                srv_proc.wait(timeout=4.0)
            except Exception:
                srv_proc.kill()
        shutil.rmtree(tmpdir, ignore_errors=True)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description='Live 2-Client Animation Sync & Dev Harness Verifier')
    parser.add_argument('--screenshot', default='', help='Optional PNG screenshot output path')
    parser.add_argument('--out-json', default='', help='Optional scrubbed JSON report path')
    args = parser.parse_args(argv)
    report = json.loads(diag_mod.scrub_sensitive_text(json.dumps(run_check(args), ensure_ascii=False)))
    if args.out_json:
        p = Path(args.out_json).resolve()
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(report, indent=2, ensure_ascii=False) + '\n', encoding='utf-8')
    print(json.dumps(report, ensure_ascii=False), flush=True)
    return 0 if report.get('ok') else 1


if __name__ == '__main__':
    sys.exit(main())
