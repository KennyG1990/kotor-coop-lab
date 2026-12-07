"""Live All-23-Species Stress Sweep & Remaining-16 Dark Side Contact Sheet Verifier.

Boots a headless Combined K1+K2 `--single-port-mux` server + 1 Enhanced 1280x720 client
on `manm26aa`, cycles through EVERY species in `specieslist` (10 Tier 1 + 13 Tier 2),
verifies live swaps across Neutral (50), Dark Side (0), secondary skin palette (skin=1),
and locomotion (`coopmove`), checks RGB frame health (non-black mean luma & stddev),
and renders a labeled 4x4 contact sheet PNG for the 16 previously unshown species.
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

from PIL import Image, ImageDraw, ImageStat

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'tools'))

from kotor_player2 import diagnostics as diag_mod, engine as eng_mod, games as games_mod  # noqa: E402
from kotor_player2.profile import ProfileStore  # noqa: E402
from tools.sandbox_client import build_client_args  # noqa: E402


SHOWCASED_7 = frozenset({'human', 'twilek', 'chiss', 'zabrak', 'cathar', 'duros', 'wookiee'})

SPECIES_CAMERA_Z = {
    'mirialan': 1.48,
    'echani': 1.48,
    'rattataki': 1.48,
    'miraluka': 1.48,
    'devaronian': 1.54,
    'rodian': 1.50,
    'trandoshan': 1.56,
    'tusken': 1.52,
    'rakata': 1.52,
    'aqualish': 1.50,
    'weequay': 1.52,
    'bith': 1.52,
    'quarren': 1.52,
    'gand': 1.46,
    'gran': 1.50,
    'sullustan': 1.42,
    'wookiee': 1.72,
    'duros': 1.56,
    'zabrak': 1.54,
}


def _pick_free_port(kind: int, *, avoid: set[int] | None = None) -> int:
    blocked = set(avoid or ()) | {27015}
    for _ in range(50):
        with socket.socket(socket.AF_INET, kind) as sock:
            sock.bind(('127.0.0.1', 0))
            port = int(sock.getsockname()[1])
        if port not in blocked and port >= 20000:
            return port
    raise RuntimeError('Failed to allocate ephemeral port.')


def _capture_rgb(cdir: Path, chan: eng_mod.Channel, tga_name: str) -> Image.Image:
    tga = cdir / tga_name
    if tga.exists():
        tga.unlink()
    chan.cmd(f'capture {tga_name}')
    deadline = time.monotonic() + 12.0
    while time.monotonic() < deadline and (not tga.is_file() or tga.stat().st_size < 10000):
        time.sleep(0.15)
    assert tga.is_file() and tga.stat().st_size >= 10000, f'Capture failed: {tga}'
    with Image.open(tga) as im:
        return im.convert('RGB')


def run_all23_stress(out_png: Path, out_json: Path | None = None) -> dict:
    k1_dir = ROOT / 'test-install'
    k2_dir = Path(games_mod.copied_game_dir(ROOT, 'k2')[0])
    gal_ok, gal_reason, _ = games_mod.validate_galaxy_installs(ROOT, 'combined')
    if not gal_ok:
        raise RuntimeError(gal_reason or 'Combined K1+K2 required.')

    eset = eng_mod.engine_set(ROOT)
    tmpdir = Path(tempfile.mkdtemp(prefix='kotor_race23_stress_'))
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
    srv_proc = subprocess.Popen(
        [
            sys.executable, str(ROOT / 'tools' / 'sandbox_server.py'),
            '--galaxy-mode', 'combined',
            '--zone', 'manm26aa',
            '--port', str(udp_port),
            '--rcon-port', str(rcon_port),
            '--single-port-mux',
            '--loopback-only',
            '--max-players', '4',
            '--state-dir', str(state_dir),
        ],
        cwd=str(ROOT),
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        encoding='utf-8',
        errors='replace',
        env=env,
        creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0),
    )

    cli_proc = None
    cli_log = None
    chan = None
    try:
        deadline = time.monotonic() + 140.0
        ready = False
        while time.monotonic() < deadline:
            if srv_proc.poll() is not None:
                raise RuntimeError(f'sandbox_server exited early: {srv_proc.returncode}')
            line = srv_proc.stdout.readline()
            if line.strip().startswith('{') and '"ready": true' in line:
                ready = True
                break
        if not ready:
            raise TimeoutError('sandbox_server did not become ready.')

        cdir = tmpdir / 'c1'
        eng_mod.copy_runtime(eset['join'], cdir)
        exe_path = cdir / str(eset.get('binary_name') or eng_mod.engine_binary_name())
        eng_mod.verify_engine(exe_path, eset['sha256'])
        cport = eng_mod.available_port(socket.SOCK_STREAM)
        cmd = build_client_args(
            exe_path, k1_dir, 'StressPC', f'127.0.0.1:{udp_port}',
            visible=False, control_port=cport, resolution='1280x720', enhanced=True,
            start_zone='manm26aa', galaxy_mode='combined', k1_dir=k1_dir, k2_dir=k2_dir,
        )
        cli_log = (cdir / 'client.log').open('ab')
        cli_proc = subprocess.Popen(
            cmd, cwd=str(cdir), stdout=cli_log, stderr=subprocess.STDOUT,
            env=env, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0),
        )
        t_end = time.monotonic() + 90.0
        while time.monotonic() < t_end and chan is None:
            try:
                chan = eng_mod.Channel(cport, timeout=15)
            except OSError:
                time.sleep(0.25)
        assert chan is not None, 'Client control port did not open.'

        eng_mod.wait_for(chan.state, lambda s: (s or {}).get('state') == 'joined', timeout=50.0)
        st = chan.state() or {}
        if not (st.get('guest') or {}).get('sent'):
            prof = ProfileStore(tmpdir / 'p1.json')
            prio = list(prof.snapshot()['build']['skill_priority'])
            prof.configure({'name': 'StressPC', 'build': {'class_name': 'soldier', 'gender': 'female', 'skill_priority': prio}})
            eng_mod.create_guest(chan, prof.snapshot())

        wait_ready = time.monotonic() + 90.0
        ds = None
        while time.monotonic() < wait_ready:
            ns = chan.state('netstatus') or {}
            ds = chan.state('dumpstate') or {}
            if ns.get('state') == 'joined' and ns.get('loaded') and str(ds.get('module') or '').lower() == 'manm26aa' and ds.get('screen') == 'in_game':
                break
            time.sleep(0.35)
        assert ds and str(ds.get('module') or '').lower() == 'manm26aa'

        sp_res = chan.cmd('specieslist') or {}
        sp_json = json.loads((sp_res.get('output') or ['{}'])[0])
        catalog = list(sp_json.get('species') or ())
        assert sp_json.get('ok') and len(catalog) == 23, f'Expected 23 species, got {len(catalog)}'

        lead = next(p for p in (ds.get('party') or ()) if p.get('id') == ds.get('leader'))
        pos0 = list(lead.get('pos') or lead.get('position'))
        chan.cmd(f'coopmove {float(pos0[0]):.2f} {float(pos0[1]) - 1.2:.2f} 0')
        time.sleep(0.45)

        ds2 = chan.state('dumpstate') or {}
        lead2 = next(p for p in (ds2.get('party') or ()) if p.get('id') == ds2.get('leader'))
        px, py, pz = [float(v) for v in (lead2.get('pos') or lead2.get('position'))]
        facing = float(lead2.get('facing') or 0.0)
        fx, fy = -math.sin(facing), math.cos(facing)
        rx, ry = fy, -fx

        chan.cmd('camera free')
        results = []
        remaining_tiles: list[tuple[str, Image.Image]] = []

        for idx, entry in enumerate(catalog):
            sp_id = str(entry['id'])
            name = str(entry.get('name') or sp_id)
            tier = int(entry.get('tier') or 1)
            ze = float(SPECIES_CAMERA_Z.get(sp_id, 1.50))
            dist = 0.72 if sp_id != 'wookiee' else 0.78
            cam_x = px + fx * dist + rx * (dist * 0.22)
            cam_y = py + fy * dist + ry * (dist * 0.22)
            cam_z = pz + ze + 0.04
            chan.cmd(f'campos {cam_x:.2f} {cam_y:.2f} {cam_z:.2f}')
            chan.cmd(f'camlook {px:.2f} {py:.2f} {pz + ze:.2f}')

            # Exercise secondary palette (skin=1) + Neutral(50), then default skin (0) + DarkSide(0)
            s1_res = chan.cmd(f'setspecies {sp_id} 1 0 -') or {}
            s1_json = json.loads((s1_res.get('output') or ['{}'])[0])
            assert s1_json.get('ok'), f'setspecies {sp_id} skin=1 failed: {s1_res}'
            chan.cmd('setalign 50')
            time.sleep(0.10)

            s0_res = chan.cmd(f'setspecies {sp_id} 0 0 -') or {}
            s0_json = json.loads((s0_res.get('output') or ['{}'])[0])
            assert s0_json.get('ok'), f'setspecies {sp_id} skin=0 failed: {s0_res}'
            chan.cmd('setalign 0')
            time.sleep(0.22)

            # Verify tiny locomotion step keeps engine & scene alive without crashing
            dx = 0.12 if (idx % 2 == 0) else -0.12
            chan.cmd(f'coopmove {px + dx:.2f} {py:.2f} 0')
            time.sleep(0.10)
            chan.cmd(f'coopmove {px:.2f} {py:.2f} 0')
            time.sleep(0.12)

            img = _capture_rgb(cdir, chan, f'all23_{idx}.tga')
            stat = ImageStat.Stat(img.convert('L'))
            mean_luma = float(stat.mean[0])
            std_luma = float(stat.stddev[0])
            assert mean_luma > 5.0 and std_luma > 3.0, f'{sp_id} produced blank frame ({mean_luma:.1f}, {std_luma:.1f})'

            ds_now = chan.state('dumpstate') or {}
            assert ds_now.get('screen') == 'in_game', f'{sp_id} left in_game screen: {ds_now.get("screen")}'

            results.append({
                'id': sp_id,
                'name': name,
                'tier': tier,
                'mean_luma': round(mean_luma, 2),
                'std_luma': round(std_luma, 2),
                'dark_side_stage': s0_json.get('dark_side_stage'),
                'good_evil': s0_json.get('good_evil'),
            })
            if sp_id not in SHOWCASED_7:
                w, h = img.size
                cw, ch_box = 480, 480
                left = max(0, (w - cw) // 2)
                top = max(0, (h - ch_box) // 2 - 10)
                crop = img.crop((left, top, left + cw, top + ch_box)).resize((260, 260), Image.Resampling.LANCZOS)
                remaining_tiles.append((f'{name} (T{tier})', crop))

        assert len(remaining_tiles) == 16, f'Expected 16 remaining species tiles, got {len(remaining_tiles)}'
        cols, rows = 4, 4
        pad, banner_h, tw, th = 8, 28, 260, 260
        canvas = Image.new(
            'RGB',
            (cols * tw + (cols + 1) * pad, rows * (th + banner_h) + (rows + 1) * pad),
            (18, 22, 28),
        )
        draw = ImageDraw.Draw(canvas)
        for i, (lbl, tile) in enumerate(remaining_tiles):
            r, c = divmod(i, cols)
            x0 = pad + c * (tw + pad)
            y0 = pad + r * (th + banner_h + pad)
            draw.text((x0 + 6, y0 + 6), f'{lbl} [Dark Side 0]', fill=(255, 175, 115))
            canvas.paste(tile, (x0, y0 + banner_h))
        out_png.parent.mkdir(parents=True, exist_ok=True)
        canvas.save(out_png)

        payload = {
            'ok': True,
            'utc': datetime.now(timezone.utc).isoformat(),
            'species_swept': len(results),
            'remaining_16_grid': len(remaining_tiles),
            'results': results,
            'screenshot': diag_mod.scrub_sensitive_text(str(out_png)),
        }
        if out_json:
            out_json.parent.mkdir(parents=True, exist_ok=True)
            out_json.write_text(json.dumps(payload, indent=2), encoding='utf-8')
        return payload
    finally:
        if chan is not None:
            try:
                chan.cmd('quit')
            except Exception:
                pass
            try:
                chan.close()
            except Exception:
                pass
        if cli_proc is not None and cli_proc.poll() is None:
            try:
                cli_proc.wait(timeout=5.0)
            except Exception:
                cli_proc.terminate()
                try:
                    cli_proc.wait(timeout=3.0)
                except Exception:
                    cli_proc.kill()
        if cli_log is not None:
            try:
                cli_log.close()
            except Exception:
                pass
        try:
            (state_dir / 'stop-server').write_text('stop\n', encoding='utf-8')
        except OSError:
            pass
        if srv_proc.poll() is None:
            try:
                srv_proc.wait(timeout=20.0)
            except Exception:
                srv_proc.terminate()
                try:
                    srv_proc.wait(timeout=4.0)
                except Exception:
                    srv_proc.kill()
        shutil.rmtree(tmpdir, ignore_errors=True)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument('--out-png', required=True)
    parser.add_argument('--out-json', default='')
    args = parser.parse_args()
    rep = run_all23_stress(Path(args.out_png), Path(args.out_json) if args.out_json else None)
    print(json.dumps(rep, ensure_ascii=False))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
