"""Live Hidden-Engine 16-World Starting Spawn & Landing-Pad Sweep (`START-2`).

Boots isolated Combined Galaxy dedicated servers (`visible=False`, ephemeral UDP/TCP
ports != 27015, `REONE_COOP_LOOPBACK=1`), spawns fresh isolated headless `engine.exe`
clients (`1280x720`, `--coop-start-zone <zid>`) across all 16 KotOR I + KotOR II
starting worlds (`8 K1 + 8 K2`), and verifies:
  1. Gateway/cross-game redirect settles on exact requested `module`, `screen == 'in_game'`,
     `paused == False`, `conversation is None`, `not movie`, and no black fade.
  2. Finite walkable arrival coordinates (`safe_point` snap <= 12m).
  3. Live Planetary Quest Broker and Rapid Transit / Hub Terminal on target shard.
  4. Non-black OpenGL FBO capture (`max(mean_rgb) > 12.0`).
  5. Stitched 4x4 labeled contact sheet PNG + sanitized JSON + zero orphan `engine.exe`.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
import math
import os
from pathlib import Path
import socket
import subprocess
import sys
import time

from PIL import Image, ImageDraw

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
from sandbox_client import build_client_args  # noqa: E402

ARTIFACT_DIR = Path(
    os.environ.get('KOTOR_ARTIFACT_DIR')
    or r'C:\Users\Moshi\.gemini\antigravity\brain\c1eab47f-b606-4466-bfe0-00e2542f8193'
)
CONTACT_SHEET_PATH = ARTIFACT_DIR / 'start2-all-16-worlds-contact-sheet.png'
SCRATCH_REPORT = ARTIFACT_DIR / 'scratch' / 'start2_sweep_raw.json'


def _count_engine_processes() -> int:
    if os.name == 'nt':
        res = subprocess.run(['tasklist', '/FI', 'IMAGENAME eq engine.exe', '/NH'], capture_output=True, text=True, check=False)
        return sum(1 for ln in res.stdout.splitlines() if 'engine.exe' in ln.lower())
    res = subprocess.run(['pgrep', '-x', 'engine'], capture_output=True, text=True, check=False)
    return len([ln for ln in res.stdout.splitlines() if ln.strip()])


def _pick_free_udp_span(span: int = 12, exclude: set[int] | None = None) -> int:
    bad = set(exclude or ()) | set(range(27000, 27046))
    for _ in range(120):
        base = eng_mod.available_port(socket.SOCK_DGRAM)
        if any((base + k) in bad for k in range(span)):
            continue
        sockets = []
        ok = True
        try:
            for k in range(span):
                s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
                try:
                    s.bind(('127.0.0.1', base + k))
                    sockets.append(s)
                except OSError:
                    ok = False
                    break
        finally:
            for s in sockets:
                s.close()
        if ok:
            return base
    return eng_mod.available_port(socket.SOCK_DGRAM)


def _tail_text(path: Path, max_lines: int = 25) -> str:
    if not path.is_file():
        return ''
    try:
        lines = path.read_text(encoding='utf-8', errors='replace').splitlines()
        return '\n'.join(lines[-max_lines:])
    except Exception:
        return ''


def _client_arrived(ch: eng_mod.Channel, want_mod: str, want_game: str = '') -> tuple[bool, dict, dict]:
    try:
        st = ch.state() or {}
        ds = ch.state('dumpstate') or {}
    except RuntimeError:
        return False, {}, {}
    mod = str(ds.get('module') or '').strip().lower()
    gid = str(ds.get('game_id') or '').strip().lower()
    slot = st.get('slot') or {}
    ok = bool(
        mod == want_mod
        and (not want_game or gid == want_game)
        and st.get('state') == 'joined'
        and st.get('loaded')
        and (st.get('sheet') or {}).get('valid')
        and slot.get('status') == 'guest'
        and int(slot.get('id') or 0) > 0
        and ds.get('screen') == 'in_game'
        and int(ds.get('tick') or 0) >= 5
        and ds.get('paused') is False
    )
    return ok, st, ds


def _build_contact_sheet(results: list[dict], out_path: Path) -> None:
    cols = 4
    rows = max(1, (len(results) + cols - 1) // cols)
    tw, th = 480, 270
    canvas = Image.new('RGB', (cols * tw, rows * th), (14, 18, 26))
    draw = ImageDraw.Draw(canvas)
    for idx, r in enumerate(results):
        cx = (idx % cols) * tw
        cy = (idx // cols) * th
        png_str = r.get('png_path')
        if png_str and Path(png_str).is_file():
            try:
                with Image.open(png_str) as im:
                    thumb = im.convert('RGB').resize((tw, th), Image.Resampling.LANCZOS)
                canvas.paste(thumb, (cx, cy))
            except Exception:
                pass
        ok = bool(r.get('passed'))
        banner_col = (14, 68, 36) if ok else (120, 22, 22)
        draw.rectangle([cx, cy, cx + tw - 1, cy + 24], fill=banner_col)
        rgb = r.get('mean_rgb') or [0.0, 0.0, 0.0]
        tag = 'PASS' if ok else 'FAIL'
        label = f"[{tag}] {r['zone_id']} ({r['game_id'].upper()}) rgb={rgb[0]:.0f},{rgb[1]:.0f},{rgb[2]:.0f}"
        if not ok and r.get('failures'):
            label += f" | {r['failures'][0][:30]}"
        draw.text((cx + 6, cy + 5), label, fill=(245, 248, 255))
        draw.rectangle([cx, cy, cx + tw - 1, cy + th - 1], outline=(55, 70, 95), width=1)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    canvas.save(out_path, format='PNG')


def _sweep_world(
    cluster: sbx_clu.SandboxClusterCoordinator,
    gw_port: int,
    eset: dict,
    world: dict,
    wave_dir: Path,
    shots_dir: Path,
    iso_k1: Path,
    iso_k2: Path,
) -> dict:
    zid = world['zone_id']
    game_id = world.get('game_id', 'k1')
    want_mod = (sbx_mod.ZONE_BY_ID[zid].module_name or zid).lower()
    t0 = time.monotonic()
    failures: list[str] = []
    detail: dict = dict(
        zone_id=zid,
        planet=world.get('planet', ''),
        label=world.get('label', ''),
        game_id=game_id,
        expected_module=want_mod,
        passed=False,
    )

    cdir = wave_dir / f'cli_{zid}'
    eng_mod.copy_runtime(eset['join'], cdir)
    prof = ProfileStore(wave_dir / f'profiles_{zid}.json')
    prio = list(prof.snapshot()['build']['skill_priority'])
    prof.configure({
        'name': f'Hero_{zid}',
        'build': {'class_name': 'soldier', 'gender': 'female', 'skill_priority': prio},
    })
    cport = eng_mod.available_port(socket.SOCK_STREAM)
    client_game_dir = iso_k1
    cmd = build_client_args(
        cdir / 'engine.exe',
        client_game_dir,
        f'Hero_{zid}',
        f'127.0.0.1:{gw_port}',
        visible=False,
        control_port=cport,
        resolution='1280x720',
        display_mode='borderless',
        enhanced=True,
        start_zone=zid,
        galaxy_mode='combined',
        k1_dir=iso_k1,
        k2_dir=iso_k2,
    )
    log_path = wave_dir / f'cli_{zid}.log'
    clog = log_path.open('wb')
    proc = None
    ch = None
    try:
        proc = subprocess.Popen(
            cmd,
            cwd=str(cdir),
            stdout=clog,
            stderr=subprocess.STDOUT,
            env=dict(os.environ, REONE_COOP_LOOPBACK='1'),
            creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0),
        )
        ctrl_deadline = time.monotonic() + 75.0
        while time.monotonic() < ctrl_deadline and ch is None:
            if proc.poll() is not None:
                failures.append(f'client exited prematurely rc={proc.returncode}')
                break
            ch = mmo_h._try_channel(cport)
            cluster.step_all()
            if ch is None:
                time.sleep(0.25)

        if ch is None and not failures:
            failures.append('client control port timeout')

        joined = False
        if ch is not None and not failures:
            join_deadline = time.monotonic() + 45.0
            while time.monotonic() < join_deadline:
                if proc.poll() is not None:
                    failures.append(f'client exited during join rc={proc.returncode}')
                    break
                cluster.step_all()
                st_now = ch.state() or {}
                if st_now.get('state') == 'joined':
                    joined = True
                    break
                time.sleep(0.25)
            if not joined and not failures:
                failures.append(f'client did not reach joined state: {ch.state()}')

        if joined and ch is not None and not failures:
            st_pre = ch.state() or {}
            if not (st_pre.get('guest') or {}).get('sent'):
                eng_mod.create_guest(ch, prof.snapshot())

        arrived = False
        last_st, last_ds = {}, {}
        if joined and ch is not None and not failures:
            arr_deadline = time.monotonic() + 105.0
            while time.monotonic() < arr_deadline:
                if proc.poll() is not None:
                    failures.append(f'client exited during redirect rc={proc.returncode}')
                    break
                cluster.step_all()
                arrived, last_st, last_ds = _client_arrived(ch, want_mod, game_id)
                if arrived:
                    break
                # Wait patiently while redirect completes; never spam clicks
                time.sleep(0.25)
            if not arrived and not failures:
                failures.append(
                    f"arrival timeout: module={last_ds.get('module')!r} game_id={last_ds.get('game_id')!r} "
                    f"screen={last_ds.get('screen')!r} paused={last_ds.get('paused')!r} state={last_st.get('state')!r}"
                )

        if arrived and ch is not None:
            # Allow target shard daemon settle & broker/terminal sync
            mmo_h._pump_cluster(cluster, seconds=2.0, step_sleep=0.20)
            ds = ch.state('dumpstate') or {}
            detail['module'] = ds.get('module')
            detail['actual_game_id'] = str(ds.get('game_id') or '').strip().lower()
            detail['screen'] = ds.get('screen')
            detail['paused'] = ds.get('paused')
            detail['conversation'] = ds.get('conversation')
            detail['movie'] = ds.get('movie')
            detail['tick'] = ds.get('tick')

            if str(ds.get('module') or '').lower() != want_mod:
                failures.append(f"wrong module after settle: {ds.get('module')!r}")
            if detail['actual_game_id'] != game_id:
                failures.append(f"wrong game_id after settle: {detail['actual_game_id']!r} (expected {game_id!r})")
            if ds.get('screen') != 'in_game':
                failures.append(f"screen={ds.get('screen')!r}")
            if ds.get('paused') is not False:
                failures.append(f"paused={ds.get('paused')!r}")
            if ds.get('conversation') is not None:
                failures.append(f"conversation={ds.get('conversation')!r}")
            if ds.get('movie'):
                failures.append(f"movie={ds.get('movie')!r}")
            if 'fadeAlpha' in ds and float(ds.get('fadeAlpha') or 0.0) >= 0.5:
                failures.append(f"fadeAlpha={ds.get('fadeAlpha')}")

            pos = ((ds.get('party') or [{}])[0].get('pos')) or ds.get('leaderPos')
            if not (isinstance(pos, (list, tuple)) and len(pos) >= 3 and all(math.isfinite(float(v)) for v in pos[:3])):
                failures.append(f'invalid player position: {pos!r}')
            else:
                detail['pos'] = [round(float(v), 2) for v in pos[:3]]

            shard = cluster.shards.get(zid)
            daemon = shard.get('daemon') if shard else None
            if daemon is None:
                failures.append(f'missing active shard daemon for {zid}')
            else:
                if 'pos' in detail:
                    try:
                        sp = daemon._sandbox_op(
                            'safe_point',
                            f"{detail['pos'][0]:.2f}",
                            f"{detail['pos'][1]:.2f}",
                            f"{detail['pos'][2]:.2f}",
                            '0.75',
                        )
                        if not sp.get('ok'):
                            failures.append(f'safe_point rejected: {sp}')
                        else:
                            dist = math.hypot(float(sp['x']) - detail['pos'][0], float(sp['y']) - detail['pos'][1])
                            detail['safe_point_dist'] = round(dist, 2)
                            if dist > 12.0:
                                failures.append(f'unwalkable spawn drift {dist:.1f}m')
                    except Exception as err:
                        failures.append(f'safe_point error: {err}')
                broker = getattr(daemon, 'quest_broker', None) or {}
                detail['quest_broker'] = broker.get('name') if int(broker.get('id') or 0) > 0 else None
                if not detail['quest_broker']:
                    failures.append('missing live quest_broker on target shard')
                terms = getattr(daemon, 'terminals', {}) or {}
                live_terms = [k for k, v in terms.items() if int((v or {}).get('id') or 0) > 0]
                detail['terminals'] = sorted(live_terms)
                if not any(k in live_terms for k in ('local_transit', 'ebon_board', 'ops_board')):
                    failures.append(f'missing transit/hub terminal (found={live_terms})')

            png_path = shots_dir / f'{zid}.png'
            try:
                shot = mmo_h._capture_png(ch, cdir, f'start2_{zid}', png_path)
                detail['png_path'] = str(png_path)
                detail['resolution'] = [shot['width'], shot['height']]
                detail['mean_rgb'] = shot['mean_rgb']
                if max(shot['mean_rgb']) <= 12.0:
                    failures.append(f"black capture mean_rgb={shot['mean_rgb']}")
            except Exception as err:
                failures.append(f'capture failed: {err}')
    except Exception as err:
        failures.append(f'exception: {err}')
    finally:
        if ch is not None:
            try:
                ch.cmd('quit')
            except Exception:
                pass
            try:
                ch.close()
            except Exception:
                pass
        if proc is not None and proc.poll() is None:
            try:
                proc.wait(timeout=4)
            except Exception:
                proc.terminate()
                try:
                    proc.wait(timeout=4)
                except Exception:
                    proc.kill()
        try:
            clog.close()
        except Exception:
            pass

    if failures:
        detail['client_log_tail'] = _tail_text(log_path, 25)
        detail['engine_log_tail'] = _tail_text(cdir / 'engine.log', 35)
    detail['elapsed_s'] = round(time.monotonic() - t0, 2)
    detail['failures'] = failures
    detail['passed'] = len(failures) == 0
    return detail


def main() -> int:
    parser = argparse.ArgumentParser(description='START-2 Live 16-World Starting Landing Zone Sweep')
    parser.add_argument('--zones', default='', help='Optional comma-separated zone_id subset')
    args = parser.parse_args()

    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8', errors='replace')
    os.environ['REONE_COOP_LOOPBACK'] = '1'

    if args.zones.strip():
        want = {x.strip().lower() for x in args.zones.split(',') if x.strip()}
        targets = [w for w in sbx_mod.ALL_STARTING_WORLDS if w['zone_id'].lower() in want]
    else:
        targets = list(sbx_mod.ALL_STARTING_WORLDS)

    stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    run_dir = ROOT / 'local' / 'player2-engine-runs' / f'{stamp}-start2-16worlds-sweep'
    run_dir.mkdir(parents=True, exist_ok=True)
    shots_dir = run_dir / 'shots'
    shots_dir.mkdir(parents=True, exist_ok=True)

    eset = eng_mod.engine_set(ROOT)
    iso_k1 = mmo_h._build_isolated_game_dir(ROOT / 'test-install', run_dir / 'isolated-k1')
    iso_k2 = mmo_h._build_isolated_game_dir(ROOT / 'games' / 'k2', run_dir / 'isolated-k2')

    results: list[dict] = []
    used_ports: set[int] = set()
    chunk_size = 4
    waves = [targets[i:i + chunk_size] for i in range(0, len(targets), chunk_size)]

    for widx, chunk in enumerate(waves, start=1):
        wave_dir = run_dir / f'wave_{widx}'
        wave_dir.mkdir(parents=True, exist_ok=True)
        udp_port = _pick_free_udp_span(12, exclude=used_ports)
        for p in range(udp_port, udp_port + 12):
            used_ports.add(p)

        cfg = sbx_srv.SandboxServerConfig(
            server_name=f'Start2-Wave{widx}',
            port=udp_port,
            max_players=4,
            galaxy_mode='combined',
            zone_id='tar_m02aa',
            bot_count=0,
            xp_multiplier=1.0,
            authoritative_vault=True,
            enforce_raid_level_gate=False,
            shard_port_span=12,
            single_port_mux=False,
        ).clean()
        cluster = None
        try:
            cluster = sbx_clu.SandboxClusterCoordinator(
                ROOT,
                wave_dir / 'cluster',
                cfg,
                seed=9100 + widx,
                loopback_only=True,
                isolated_runtime=True,
                game_dir=iso_k1,
                k2_game_dir=iso_k2,
            )
            cluster.boot_gateway()
            for world in chunk:
                res = _sweep_world(cluster, udp_port, eset, world, wave_dir, shots_dir, iso_k1, iso_k2)
                results.append(res)
                tag = 'PASS' if res['passed'] else 'FAIL'
                rgb = res.get('mean_rgb') or [0.0, 0.0, 0.0]
                print(
                    f"[{len(results):02d}/{len(targets):02d}] {tag} {res['zone_id']:12s} ({res['game_id'].upper()}) "
                    f"{res['elapsed_s']:.1f}s rgb={rgb} "
                    f"{'' if res['passed'] else '-> ' + '; '.join(res['failures'])}",
                    flush=True,
                )
        finally:
            if cluster is not None:
                try:
                    cluster.shutdown()
                except Exception:
                    pass

    _build_contact_sheet(results, CONTACT_SHEET_PATH)
    orphans = _count_engine_processes()
    passed_cnt = sum(1 for r in results if r['passed'])
    all_passed = bool(len(results) == len(targets) and passed_cnt == len(targets) and orphans == 0)

    report = dict(
        timestamp_utc=datetime.now(timezone.utc).isoformat(),
        total=len(results),
        passed_count=passed_cnt,
        failed_count=len(results) - passed_cnt,
        orphan_engine_count=orphans,
        contact_sheet_png=str(CONTACT_SHEET_PATH),
        all_passed=all_passed,
        worlds=results,
    )
    SCRATCH_REPORT.parent.mkdir(parents=True, exist_ok=True)
    SCRATCH_REPORT.write_text(json.dumps(report, indent=2), encoding='utf-8')
    print(
        f"\n[START-2 SUMMARY] {passed_cnt}/{len(results)} PASS | orphans={orphans} | "
        f"contact_sheet={CONTACT_SHEET_PATH.name} | all_passed={all_passed}",
        flush=True,
    )
    return 0 if all_passed else 1


if __name__ == '__main__':
    rc = main()
    os._exit(rc)
