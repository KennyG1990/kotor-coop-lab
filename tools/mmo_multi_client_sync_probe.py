"""Live N-Client (Default 4-Client) Frame-Telemetry Sync & Full MMO Experience Probe (SYNC-1).

Tests end-to-end against real headless `engine.exe` + `tools/sandbox_server.py`:
  1. Boots Combined K1+K2 (`manm26aa`) on ephemeral UDP + RCON ports with `--single-port-mux`,
     `--loopback-only`, `--max-players 16`, and isolated temp state directory.
  2. Connects N real headless clients (default 4: Alpha, Bravo, Charlie, Delta) behind `--single-port-mux`.
  3. Stage A (Zero-Screenshot Sync Telemetry Matrix):
     - Polls baseline `settled` snapshots across all clients.
     - Moves Alpha, Bravo, and Charlie simultaneously across the zone via `coopmove`.
     - Records tick-by-tick `coopdump` snapshots (`moving` + `settled` phases) across all N*(N-1)
       directed observer->target pairs.
     - Evaluates `sync_telemetry.evaluate_sync_timeline`: 3D position drift (`localPos` vs `pos`),
       cross-observer spread, facing-angle parity (`localFacing` vs `facing`), animation clip match,
       `animSerial` bumps, movement clips observed, `animSpeed` spread, and HP/dead parity.
  4. Stage B (Full Live Multiplayer Experience):
     - Party (`!party invite` / `!party accept`).
     - Guild & Private `!g` (`!guild create`, `!guild invite`, `!guild accept`, `!g` isolation).
     - Private Whisper & Reply (`/w` / `!r` isolation).
     - Factions & Reputation (`!factions`, `!rep`).
     - Economy (`!shop`, `!bank`, `!trade`).
     - Live RCON `sethp` mutation & cross-client HP replication check + full restoration, plus RCON
       `dev_harness.py` (`config`, `players`, `animsync`, `errors` clean).
  5. Stage C (Minimal 2-Frame Visual Gate):
     - Captures natural `ThirdPersonCamera` view on `Delta` (verifying `CAM-1` camera pitch framing
       on `manm26aa`) -> `--screenshot-group`.
     - Captures K2-HUD in-game Map menu on `Alpha` (`openmenu map`) -> `--screenshot-map`.
  6. Clean teardown with `ORPHAN_ENGINE_COUNT=0` and scrubbed telemetry JSON report.
"""
from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor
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
    sync_telemetry as sync_mod,
)
from kotor_player2.profile import ProfileStore  # noqa: E402
from tools.sandbox_client import build_client_args  # noqa: E402


CLIENT_PROFILES: tuple[tuple[str, str, str], ...] = (
    ('Alpha', 'soldier', 'female'),
    ('Bravo', 'scout', 'male'),
    ('Charlie', 'scoundrel', 'female'),
    ('Delta', 'soldier', 'male'),
    ('Echo', 'scout', 'female'),
    ('Foxtrot', 'soldier', 'male'),
    ('Golf', 'scoundrel', 'male'),
    ('Hotel', 'scout', 'female'),
)


def _pick_free_port(kind: int, *, avoid: set[int] | None = None) -> int:
    blocked = set(avoid or ()) | {27015}
    for _ in range(50):
        with socket.socket(socket.AF_INET, kind) as sock:
            sock.bind(('127.0.0.1', 0))
            port = int(sock.getsockname()[1])
        if port not in blocked and port >= 20000:
            return port
    raise RuntimeError('Failed to allocate an ephemeral localhost port.')


def _chat_lines(ch: eng_mod.Channel) -> list[str]:
    try:
        res = ch.cmd('coopchat 120') or {}
        return [str(x) for x in (res.get('output') or ())]
    except Exception:
        return []


def _wait_chat(ch: eng_mod.Channel, needle: str, *, timeout: float = 10.0) -> list[str]:
    low = needle.lower()
    deadline = time.monotonic() + timeout
    last_lines: list[str] = []
    while time.monotonic() < deadline:
        last_lines = _chat_lines(ch)
        if any(low in ln.lower() for ln in last_lines):
            return last_lines
        time.sleep(0.25)
    raise AssertionError(f'Timed out waiting for chat substring {needle!r}; tail={last_lines[-8:]}')


def _spawn_client(
    cdir: Path,
    k1_dir: Path,
    k2_dir: Path,
    name: str,
    class_name: str,
    gender: str,
    endpoint: str,
    profile_path: Path,
    zone: str,
    eset: dict,
    *,
    resolution: str = '640x480',
    enhanced: bool = False,
):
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
        resolution=resolution,
        enhanced=enhanced,
        start_zone=zone,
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
    deadline = time.monotonic() + 90.0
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

    eng_mod.wait_for(chan.state, lambda s: (s or {}).get('state') == 'joined', timeout=50.0)
    st = chan.state() or {}
    if not (st.get('guest') or {}).get('sent'):
        prof = ProfileStore(profile_path)
        prio = list(prof.snapshot()['build']['skill_priority'])
        prof.configure({
            'name': name,
            'build': {'class_name': class_name, 'gender': gender, 'skill_priority': prio},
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
            and str(ds.get('module') or '').lower() == zone.lower()
            and ds.get('screen') == 'in_game'
            and ds.get('paused') is False
        ), (ns, ds)

    wait_end = time.monotonic() + 90.0
    while time.monotonic() < wait_end:
        ok, pair = _ready()
        if ok:
            host_id = int((pair[0].get('slot') or {}).get('id') or 0)
            return {
                'name': name,
                'cdir': cdir,
                'proc': proc,
                'chan': chan,
                'log': log_handle,
                'host_id': host_id,
                'netstatus': pair[0],
                'dumpstate': pair[1],
            }
        time.sleep(0.35)
    raise TimeoutError(f'Client {name} did not become in_game ready on {zone}.')


def _index_objects(cd: dict) -> dict[int, dict]:
    return {
        int(obj['id']): obj
        for obj in ((cd or {}).get('objects') or ())
        if isinstance(obj, dict) and obj.get('id') is not None
    }


def _collect_sample(
    t0: float,
    phase: str,
    client_objs: list[dict],
    pool: ThreadPoolExecutor | None = None,
) -> dict:
    snapshot = {}

    def _fetch(c: dict):
        return c['name'], {
            'host_id': c['host_id'],
            'coopdump': c['chan'].state('coopdump') or {},
        }

    if pool is not None:
        for name, data in pool.map(_fetch, client_objs):
            snapshot[name] = data
    else:
        with ThreadPoolExecutor(max_workers=max(1, len(client_objs))) as local_pool:
            for name, data in local_pool.map(_fetch, client_objs):
                snapshot[name] = data
    return {
        't': round(time.monotonic() - t0, 3),
        'phase': phase,
        'clients': snapshot,
    }


def _pick_walkable_targets(alpha_ds: dict, count: int) -> tuple[list[tuple[float, float]], list[str]]:
    a_lead = next((p for p in (alpha_ds.get('party') or ()) if p.get('id') == alpha_ds.get('leader')), {})
    base = list(a_lead.get('pos') or a_lead.get('position') or [0.0, 0.0, 0.0])
    bx, by = float(base[0]), float(base[1])
    raw_terms: list[tuple[float, str, float, float]] = []
    for nb in (alpha_ds.get('nearby') or ()):
        if not isinstance(nb, dict):
            continue
        tag = str(nb.get('tag') or '').lower()
        np = nb.get('pos') or nb.get('position')
        if not (tag.startswith('mmo_') and isinstance(np, (list, tuple))):
            continue
        x, y = float(np[0]), float(np[1])
        d_spawn = math.hypot(x - bx, y - by)
        if 1.8 <= d_spawn <= 20.0:
            raw_terms.append((d_spawn, tag, x, y))
    raw_terms.sort(key=lambda item: (0 if item[0] >= 4.0 else 1, item[0]))

    candidates: list[tuple[float, float]] = []
    sources: list[str] = []
    for d_spawn, tag, x, y in raw_terms:
        if d_spawn > 8.5:
            frac = 7.5 / d_spawn
            tx = bx + (x - bx) * frac
            ty = by + (y - by) * frac
            src = f'{tag}@step({d_spawn:.1f}m->7.5m)'
        else:
            tx, ty = x, y
            src = f'{tag}@direct({d_spawn:.1f}m)'
        if any(math.hypot(tx - cx, ty - cy) < 1.2 for cx, cy in candidates):
            continue
        candidates.append((tx, ty))
        sources.append(src)
        if len(candidates) >= count:
            break

    anchor_x, anchor_y = candidates[0] if candidates else (bx + 2.5, by)
    offsets = [(0.0, 0.0), (1.3, 1.0), (-1.3, 1.0), (1.0, -1.3)]
    idx = 0
    while len(candidates) < count:
        ox, oy = offsets[idx % len(offsets)]
        tx, ty = anchor_x + ox, anchor_y + oy
        if not any(math.hypot(tx - cx, ty - cy) < 1.0 for cx, cy in candidates):
            candidates.append((tx, ty))
            sources.append(f'fallback_offset({ox:+.1f},{oy:+.1f})')
        idx += 1
        if idx > 16:
            break
    while len(candidates) < count:
        k = len(candidates)
        candidates.append((anchor_x + 1.2 * k, anchor_y))
        sources.append(f'fallback_step({k})')
    return candidates[:count], sources[:count]


def _capture_client_png(client_entry: dict, out_path_str: str, tga_name: str) -> str:
    cdir = client_entry['cdir']
    chan = client_entry['chan']
    tga = cdir / tga_name
    if tga.exists():
        tga.unlink()
    chan.cmd(f'capture {tga_name}')
    deadline = time.monotonic() + 12.0
    while time.monotonic() < deadline and (not tga.is_file() or tga.stat().st_size < 10000):
        time.sleep(0.15)
    assert tga.is_file() and tga.stat().st_size >= 10000, f'Empty TGA capture on {client_entry["name"]}: {tga}'
    shot_path = Path(out_path_str).resolve()
    shot_path.parent.mkdir(parents=True, exist_ok=True)
    with Image.open(tga) as im:
        im.convert('RGB').save(shot_path)
    return diag_mod.scrub_sensitive_text(str(shot_path))


def run_probe(args: argparse.Namespace) -> dict:
    num_clients = max(2, min(len(CLIENT_PROFILES), int(args.clients)))
    zone = str(args.zone or 'manm26aa').strip().lower()
    k1_dir = ROOT / 'test-install'
    k2_dir = Path(games_mod.copied_game_dir(ROOT, 'k2')[0])
    gal_ok, gal_reason, _ = games_mod.validate_galaxy_installs(ROOT, 'combined')
    if not gal_ok:
        raise RuntimeError(gal_reason or 'Combined K1+K2 data required.')

    eset = eng_mod.engine_set(ROOT)
    tmpdir = Path(tempfile.mkdtemp(prefix='kotor_sync_probe_'))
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
        '--zone', zone,
        '--port', str(udp_port),
        '--rcon-port', str(rcon_port),
        '--single-port-mux',
        '--loopback-only',
        '--max-players', '16',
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

    client_objs: list[dict] = []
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
            raise RuntimeError(f'Server failed ready check: {ready}')

        endpoint = f'127.0.0.1:{udp_port}'
        for idx in range(num_clients):
            name, cls, gender = CLIENT_PROFILES[idx]
            is_hq_cam = (name == 'Delta')
            cobj = _spawn_client(
                tmpdir / f'c{idx + 1}',
                k1_dir,
                k2_dir,
                name,
                cls,
                gender,
                endpoint,
                tmpdir / f'p{idx + 1}.json',
                zone,
                eset,
                resolution='1280x720' if is_hq_cam else '640x480',
                enhanced=is_hq_cam,
            )
            client_objs.append(cobj)

        by_name = {c['name']: c for c in client_objs}
        expected_pairs = num_clients * (num_clients - 1)

        # Wait until all N*(N-1) directed replicas are bound with localPos, localFacing, localAnim
        bind_deadline = time.monotonic() + 25.0
        while time.monotonic() < bind_deadline:
            bound_count = 0
            for obs in client_objs:
                objs = _index_objects(obs['chan'].state('coopdump') or {})
                for tgt in client_objs:
                    if obs is tgt:
                        continue
                    rep = objs.get(tgt['host_id'])
                    if rep and 'localPos' in rep and 'localFacing' in rep and rep.get('localAnim'):
                        bound_count += 1
            if bound_count == expected_pairs:
                break
            time.sleep(0.3)

        t0 = time.monotonic()
        timeline: list[dict] = []
        with ThreadPoolExecutor(max_workers=max(1, num_clients)) as poll_pool:
            for _ in range(2):
                timeline.append(_collect_sample(t0, 'settled', client_objs, pool=poll_pool))
                time.sleep(0.15)

            start_snapshot = timeline[0]['clients']
            alpha_obj = client_objs[0]
            alpha_ds = alpha_obj['chan'].state('dumpstate') or alpha_obj['dumpstate']
            targets, target_sources = _pick_walkable_targets(alpha_ds, min(3, num_clients))
            movers = client_objs[: len(targets)]
            targets_chosen = [
                {'client': m['name'], 'target': [round(tx, 3), round(ty, 3)], 'source': src}
                for m, (tx, ty), src in zip(movers, targets, target_sources)
            ]

            start_positions = {}
            for c in client_objs:
                obs = client_objs[1] if c is client_objs[0] else client_objs[0]
                srep = _index_objects(start_snapshot[obs['name']]['coopdump']).get(c['host_id']) or {}
                if 'localPos' in srep:
                    start_positions[c['name']] = [round(float(v), 4) for v in srep['localPos']]

            # Stage A: issue concurrent cross-plaza movement with two-leg reversal
            # so movers remain actively running during rapid multi-client polling.
            def _issue_move(pair):
                mover, (tx, ty) = pair
                mover['chan'].cmd(f'coopmove {tx:.2f} {ty:.2f} 1')

            list(poll_pool.map(_issue_move, zip(movers, targets)))

            for step_i in range(14):
                if step_i == 2 and len(movers) >= 2:
                    list(poll_pool.map(_issue_move, [(movers[0], targets[1]), (movers[1], targets[0])]))
                elif step_i == 5 and len(movers) >= 2:
                    list(poll_pool.map(_issue_move, [(movers[0], targets[0]), (movers[1], targets[1])]))
                timeline.append(_collect_sample(t0, 'moving', client_objs, pool=poll_pool))
                time.sleep(0.05)

            # Wait explicitly until all movers are idle (`pause1`) AND positions remain <= 0.01m stable across 0.30s
            settle_deadline = time.monotonic() + 8.0
            prev_stable_positions: dict[tuple[str, str], list[float]] | None = None
            while time.monotonic() < settle_deadline:
                probe = _collect_sample(t0, 'settling', client_objs, pool=poll_pool)
                all_idle = True
                cur_positions: dict[tuple[str, str], list[float]] = {}
                max_step_delta = 0.0
                for tgt in client_objs:
                    t_hid = tgt['host_id']
                    for obs in client_objs:
                        if obs is tgt:
                            continue
                        rep = _index_objects(probe['clients'][obs['name']]['coopdump']).get(t_hid) or {}
                        lp = rep.get('localPos')
                        if isinstance(lp, list) and len(lp) == 3:
                            key = (obs['name'], tgt['name'])
                            cur_positions[key] = [float(lp[0]), float(lp[1]), float(lp[2])]
                            if prev_stable_positions is not None and key in prev_stable_positions:
                                d = sync_mod.dist3(cur_positions[key], prev_stable_positions[key])
                                if d > max_step_delta:
                                    max_step_delta = d
                        if tgt in movers:
                            la = str(rep.get('localAnim') or '').lower()
                            ra = str(rep.get('anim') or '').lower()
                            if la != 'pause1' or ra != 'pause1':
                                all_idle = False
                if all_idle and prev_stable_positions is not None and len(cur_positions) >= expected_pairs and max_step_delta <= 0.01:
                    break
                prev_stable_positions = cur_positions if all_idle else None
                time.sleep(0.30)
            for _ in range(3):
                timeline.append(_collect_sample(t0, 'settled', client_objs, pool=poll_pool))
                time.sleep(0.18)

        end_snapshot = timeline[-1]['clients']
        end_positions = {}
        for c in client_objs:
            obs = client_objs[1] if c is client_objs[0] else client_objs[0]
            erep = _index_objects(end_snapshot[obs['name']]['coopdump']).get(c['host_id']) or {}
            if 'localPos' in erep:
                end_positions[c['name']] = [round(float(v), 4) for v in erep['localPos']]

        sync_eval = sync_mod.evaluate_sync_timeline(timeline)
        if not sync_eval['ok']:
            return {
                'ok': False,
                'stage': 'Stage A (sync_telemetry)',
                'failures': sync_eval['failures'],
                'utc': datetime.now(timezone.utc).isoformat(),
                'galaxy_mode': 'combined',
                'zone': zone,
                'clients_connected': num_clients,
                'pairs_observed': sync_eval['pairs_observed'],
                'sample_count': sync_eval['sample_count'],
                'targets_chosen': targets_chosen,
                'start_positions': start_positions,
                'end_positions': end_positions,
                'sync_metrics': sync_eval['metrics'],
                'per_pair': sync_eval['per_pair'],
            }
        assert sync_eval['pairs_observed'] == expected_pairs, (
            f"Expected {expected_pairs} directed pairs, got {sync_eval['pairs_observed']}"
        )

        # Confirm real displacement >= 0.8m and non-idle animation observed for Alpha & Bravo
        displacements_m: dict[str, float] = {}
        move_failures: list[str] = []
        end_snapshot = timeline[-1]['clients']
        for mover in movers[:2]:
            m_hid = mover['host_id']
            dists = []
            for obs in client_objs:
                if obs is mover:
                    continue
                s_rep = _index_objects(start_snapshot[obs['name']]['coopdump']).get(m_hid)
                e_rep = _index_objects(end_snapshot[obs['name']]['coopdump']).get(m_hid)
                if s_rep and e_rep and 'localPos' in s_rep and 'localPos' in e_rep:
                    dists.append(sync_mod.dist3(s_rep['localPos'], e_rep['localPos']))
            min_d = min(dists) if dists else 0.0
            displacements_m[mover['name']] = round(min_d, 3)
            if min_d < 0.8:
                move_failures.append(f"{mover['name']} displacement too small across observers: {dists}")
            obs_anims = set(sync_eval['metrics']['target_anims_observed'].get(mover['name']) or ())
            if not any(a != 'pause1' for a in obs_anims):
                move_failures.append(f"Expected movement animation for {mover['name']}, got {sorted(obs_anims)}")
        if sync_eval['metrics']['anim_serial_bumps'] <= 0:
            move_failures.append('Expected animSerial bumps during movement.')
        if move_failures:
            return {
                'ok': False,
                'stage': 'Stage A (movement/anim check)',
                'failures': move_failures,
                'utc': datetime.now(timezone.utc).isoformat(),
                'galaxy_mode': 'combined',
                'zone': zone,
                'clients_connected': num_clients,
                'pairs_observed': sync_eval['pairs_observed'],
                'sample_count': sync_eval['sample_count'],
                'targets_chosen': targets_chosen,
                'start_positions': start_positions,
                'end_positions': end_positions,
                'displacements_m': displacements_m,
                'sync_metrics': sync_eval['metrics'],
                'per_pair': sync_eval['per_pair'],
            }

        # Stage B: Full live multiplayer experience on the same 4-client shard
        alpha = by_name['Alpha']['chan']
        bravo = by_name['Bravo']['chan']
        charlie = by_name['Charlie']['chan']
        delta = by_name['Delta']['chan']

        # B1. Party invite + accept
        alpha.cmd('coopsay !party invite Bravo')
        _wait_chat(bravo, 'invited Bravo to Party #')
        bravo.cmd('coopsay !party accept')
        _wait_chat(alpha, 'Bravo joined Party #')

        # B2. Persistent guild + private !g isolation
        alpha.cmd('coopsay !guild create SYNC Sync Vanguard')
        _wait_chat(alpha, '[GUILD')
        alpha.cmd('coopsay !guild invite Charlie')
        _wait_chat(charlie, 'invited')
        charlie.cmd('coopsay !guild accept')
        _wait_chat(alpha, 'Charlie')
        alpha.cmd('coopsay !g squad check')
        _wait_chat(charlie, '[GUILD <SYNC>] Alpha: squad check')
        assert not any('[GUILD <SYNC>] Alpha: squad check' in ln for ln in _chat_lines(delta)), (
            'Guild chat leaked to non-member Delta!'
        )

        # B3. Private whisper + !r reply isolation
        alpha.cmd('coopsay /w Delta stealth ping')
        _wait_chat(delta, '[WHISPER from Alpha]: stealth ping')
        assert not any('stealth ping' in ln for ln in _chat_lines(bravo)), (
            'Private whisper leaked to Bravo!'
        )
        delta.cmd('coopsay !r ack')
        _wait_chat(alpha, '[WHISPER from Delta]: ack')

        # B4. Factions & reputation
        alpha.cmd('coopsay !factions')
        _wait_chat(alpha, '[FACTIONS]')
        alpha.cmd('coopsay !rep')
        _wait_chat(alpha, 'faction standings')

        # B5. Economy: !shop, !bank, !trade
        alpha.cmd('coopsay !shop')
        _wait_chat(alpha, '[SHOP ')
        alpha.cmd('coopsay !bank')
        _wait_chat(alpha, '[BANK]')
        alpha.cmd('coopsay !trade Bravo')
        _wait_chat(bravo, '[TRADE]')

        # B6. Live RCON sethp -> verify HP parity across ALL 3 remote observers -> restore
        harness_script = ROOT / 'tools' / 'vps' / 'dev_harness.py'
        alpha_rep0 = _index_objects(bravo.state('coopdump') or {}).get(alpha_obj['host_id']) or {}
        orig_hp = int(alpha_rep0.get('hp') or 20)
        max_hp = int(alpha_rep0.get('maxhp') or orig_hp)
        target_hp = max(1, min(12, max_hp - 4))
        assert target_hp != orig_hp, f'Cannot mutate distinct HP from orig={orig_hp}, max={max_hp}'

        sh_res = subprocess.run(
            [sys.executable, str(harness_script), '--state-dir', str(state_dir), '--run', f'sethp {alpha_obj["host_id"]} {target_hp} {zone}'],
            cwd=str(ROOT), capture_output=True, text=True, env=env, timeout=20,
        )
        assert sh_res.returncode == 0, f'RCON sethp failed: {sh_res.stderr}\n{sh_res.stdout}'

        hp_deadline = time.monotonic() + 8.0
        hp_synced_all = False
        while time.monotonic() < hp_deadline:
            matches = []
            for obs in client_objs[1:]:
                rep = _index_objects(obs['chan'].state('coopdump') or {}).get(alpha_obj['host_id']) or {}
                matches.append(int(rep.get('hp') or -1) == target_hp and int(rep.get('localHp') or -1) == target_hp)
            if all(matches):
                hp_synced_all = True
                break
            time.sleep(0.2)
        assert hp_synced_all, f'Updated HP {target_hp} did not replicate to all remote clients.'

        subprocess.run(
            [sys.executable, str(harness_script), '--state-dir', str(state_dir), '--run', f'sethp {alpha_obj["host_id"]} {max_hp} {zone}'],
            cwd=str(ROOT), capture_output=True, text=True, env=env, timeout=20,
        )

        snap_res = subprocess.run(
            [sys.executable, str(harness_script), '--state-dir', str(state_dir), '--json'],
            cwd=str(ROOT), capture_output=True, text=True, env=env, timeout=30,
        )
        assert snap_res.returncode == 0, f'dev_harness --json failed: {snap_res.stderr}\n{snap_res.stdout}'
        snap = json.loads(snap_res.stdout)
        players_online = {p['name'] for p in snap['results']['players']['data']['players']}
        expected_names = {c['name'] for c in client_objs}
        assert expected_names <= players_online, f'Expected {expected_names} in RCON players, got {players_online}'
        animsync_shards = snap['results']['animsync']['data']['shards']
        assert animsync_shards and animsync_shards[0]['tick'] > 0
        rcon_errors = snap['results']['errors']['data']['errors']
        assert len(rcon_errors) == 0, f'Unexpected server errors during 4-client probe: {rcon_errors}'

        # Stage C: Minimal 2-frame visual gate (natural ThirdPersonCamera pitch + K2 HUD Map on K1)
        shot_group = ''
        shot_map = ''
        if args.screenshot_group:
            # Keep natural ThirdPersonCamera on Delta (no camlook); step 0.4m toward Alpha so camera frames group
            d_objs = _index_objects(delta.state('coopdump') or {})
            a_rep_d = d_objs.get(alpha_obj['host_id']) or {}
            a_lpos = a_rep_d.get('localPos')
            if isinstance(a_lpos, list):
                delta.cmd(f'coopmove {float(a_lpos[0]) - 0.8:.2f} {float(a_lpos[1]) - 0.8:.2f} 0')
                time.sleep(0.55)
            shot_group = _capture_client_png(by_name['Delta'], args.screenshot_group, 'sync_probe_group.tga')

        if args.screenshot_map:
            alpha.cmd('openmenu map')
            map_dl = time.monotonic() + 6.0
            while time.monotonic() < map_dl:
                ds_m = alpha.state('dumpstate') or {}
                if ds_m.get('screen') == 'in_game_menu':
                    break
                time.sleep(0.15)
            time.sleep(0.35)
            shot_map = _capture_client_png(by_name['Alpha'], args.screenshot_map, 'sync_probe_map.tga')
            try:
                alpha.cmd('key Escape')
            except Exception:
                pass

        return {
            'ok': True,
            'utc': datetime.now(timezone.utc).isoformat(),
            'galaxy_mode': 'combined',
            'zone': zone,
            'clients_connected': num_clients,
            'client_names': [c['name'] for c in client_objs],
            'pairs_observed': sync_eval['pairs_observed'],
            'sample_count': sync_eval['sample_count'],
            'targets_chosen': targets_chosen,
            'start_positions': start_positions,
            'end_positions': end_positions,
            'displacements_m': displacements_m,
            'sync_metrics': sync_eval['metrics'],
            'multiplayer_checks': {
                'party_invite_accept': True,
                'guild_create_invite_accept_and_private_g': True,
                'whisper_and_reply_isolated': True,
                'factions_and_rep': True,
                'economy_shop_bank_trade': True,
                'rcon_sethp_cross_client_sync': {'target_hp': target_hp, 'max_hp': max_hp, 'all_observers_synced': hp_synced_all},
                'rcon_players_online': sorted(players_online),
                'rcon_errors_count': len(rcon_errors),
            },
            'screenshots': {
                'group_cam_pitch': shot_group,
                'map_k2_notes_tint': shot_map,
            },
        }
    finally:
        for c in client_objs:
            proc, chan, log_h = c['proc'], c['chan'], c['log']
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
    parser = argparse.ArgumentParser(description='Live N-Client Sync Telemetry & Full MMO Experience Probe')
    parser.add_argument('--clients', type=int, default=4, help='Number of live clients to connect (2..8)')
    parser.add_argument('--zone', default='manm26aa', help='Starting zone ID')
    parser.add_argument('--out-json', default='', help='Optional scrubbed JSON telemetry report path')
    parser.add_argument('--screenshot-group', default='', help='Optional natural 3rd-person group PNG path')
    parser.add_argument('--screenshot-map', default='', help='Optional in-game map PNG path')
    args = parser.parse_args(argv)
    report = json.loads(diag_mod.scrub_sensitive_text(json.dumps(run_probe(args), ensure_ascii=False)))
    if args.out_json:
        out_p = Path(args.out_json).resolve()
        out_p.parent.mkdir(parents=True, exist_ok=True)
        out_p.write_text(json.dumps(report, indent=2, ensure_ascii=False) + '\n', encoding='utf-8')
    print(json.dumps(report, ensure_ascii=False), flush=True)
    return 0 if report.get('ok') else 1


if __name__ == '__main__':
    sys.exit(main())
