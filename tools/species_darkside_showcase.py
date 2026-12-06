"""Live In-Engine OpenGL Visual Showcase & Verifier for RACE-1 (Neutral vs Dark Side).

Launches a headless Combined K1+K2 `--single-port-mux` server + 1 Enhanced 1280x720
client on `manm26aa`, cycles through representative Tier 1 & Tier 2 playable species,
captures front 3/4 close-ups at Neutral (`setalign 50`) vs Full Dark Side (`setalign 0`),
and builds a labeled comparison grid PNG for visual inspection.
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

from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'tools'))

from kotor_player2 import diagnostics as diag_mod, engine as eng_mod, games as games_mod  # noqa: E402
from kotor_player2.profile import ProfileStore  # noqa: E402
from tools.sandbox_client import build_client_args  # noqa: E402


SHOWCASE_SPECIES: tuple[dict, ...] = (
    {'species': 'human', 'skin': 0, 'head': 'pfha01', 'gender': 'female', 'label': 'Human (Vanilla D)', 'z_eye': 1.48, 'dist': 0.62},
    {'species': 'twilek', 'skin': 0, 'head': 'twilek_f', 'gender': 'female', 'label': "Twi'lek Emerald (T1)", 'z_eye': 1.48, 'dist': 0.68},
    {'species': 'chiss', 'skin': 0, 'head': 'pfha01', 'gender': 'female', 'label': 'Chiss Cobalt (T1)', 'z_eye': 1.48, 'dist': 0.62},
    {'species': 'zabrak', 'skin': 1, 'head': 'p_baodurh', 'gender': 'male', 'label': 'Zabrak Crimson (T1)', 'z_eye': 1.54, 'dist': 0.64},
    {'species': 'cathar', 'skin': 0, 'head': 'p_juhanih', 'gender': 'female', 'label': 'Cathar Tawny (T1)', 'z_eye': 1.48, 'dist': 0.62},
    {'species': 'duros', 'skin': 0, 'head': '-', 'gender': 'male', 'label': 'Duros Slate (T2)', 'z_eye': 1.56, 'dist': 0.64},
    {'species': 'wookiee', 'skin': 0, 'head': '-', 'gender': 'female', 'label': 'Wookiee Brown (T2)', 'z_eye': 1.72, 'dist': 0.76},
)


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


def run_showcase(out_png: Path, out_json: Path | None = None) -> dict:
    k1_dir = ROOT / 'test-install'
    k2_dir = Path(games_mod.copied_game_dir(ROOT, 'k2')[0])
    gal_ok, gal_reason, _ = games_mod.validate_galaxy_installs(ROOT, 'combined')
    if not gal_ok:
        raise RuntimeError(gal_reason or 'Combined K1+K2 required.')

    eset = eng_mod.engine_set(ROOT)
    tmpdir = Path(tempfile.mkdtemp(prefix='kotor_race1_showcase_'))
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
            exe_path, k1_dir, 'ShowcasePC', f'127.0.0.1:{udp_port}',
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
            prof.configure({'name': 'ShowcasePC', 'build': {'class_name': 'soldier', 'gender': 'female', 'skill_priority': prio}})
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

        # Verify specieslist returns all 23 species
        sp_list_res = chan.cmd('specieslist') or {}
        sp_list_out = sp_list_res.get('output') or []
        sp_json = json.loads(sp_list_out[0])
        assert sp_json['ok'] and len(sp_json['species']) == 23, f'Unexpected specieslist: {sp_json}'

        lead = next(p for p in (ds.get('party') or ()) if p.get('id') == ds.get('leader'))
        pos0 = list(lead.get('pos') or lead.get('position'))
        # Step slightly South (-Y) so facing aligns consistently toward -Y
        chan.cmd(f'coopmove {float(pos0[0]):.2f} {float(pos0[1]) - 1.2:.2f} 0')
        time.sleep(0.45)

        ds2 = chan.state('dumpstate') or {}
        lead2 = next(p for p in (ds2.get('party') or ()) if p.get('id') == ds2.get('leader'))
        px, py, pz = [float(v) for v in (lead2.get('pos') or lead2.get('position'))]
        tag = str(lead2.get('tag') or 'coop_guest_1')
        # Approximate forward vector from KotOR facing: (-sin(f), cos(f)), fallback -Y
        facing = float(lead2.get('facing') or 0.0)
        fx, fy = -math.sin(facing), math.cos(facing)

        chan.cmd('camera free')
        tiles_top: list[Image.Image] = []
        tiles_bot: list[Image.Image] = []
        results = []

        for idx, entry in enumerate(SHOWCASE_SPECIES):
            sp = entry['species']
            skin = int(entry['skin'])
            head = entry['head']
            ze = float(entry['z_eye'])
            dist = float(entry.get('dist', 0.62))
            # Place camera in front of character's face + slight 3/4 angle
            rx, ry = fy, -fx
            cam_x = px + fx * dist + rx * (dist * 0.22)
            cam_y = py + fy * dist + ry * (dist * 0.22)
            cam_z = pz + ze + 0.04
            chan.cmd(f'campos {cam_x:.2f} {cam_y:.2f} {cam_z:.2f}')
            chan.cmd(f'camlook {px:.2f} {py:.2f} {pz + ze:.2f}')

            # Neutral (50)
            res_set = chan.cmd(f'setspecies {sp} {skin} 0 {head}') or {}
            set_out = json.loads((res_set.get('output') or ['{}'])[0])
            assert set_out.get('ok'), f'setspecies failed for {sp}: {res_set}'
            chan.cmd('setalign 50')
            time.sleep(0.28)
            img_n = _capture_rgb(cdir, chan, f'race_{idx}_n.tga')

            # Full Dark Side Stage 4 (0)
            chan.cmd('setalign 0')
            time.sleep(0.28)
            img_d = _capture_rgb(cdir, chan, f'race_{idx}_d.tga')

            # Crop center portrait-framed 480x480 and scale to 280x280 tiles
            w, h = img_n.size
            cw, ch_box = 480, 480
            left = max(0, (w - cw) // 2)
            top = max(0, (h - ch_box) // 2 - 10)
            crop_n = img_n.crop((left, top, left + cw, top + ch_box)).resize((280, 280), Image.Resampling.LANCZOS)
            crop_d = img_d.crop((left, top, left + cw, top + ch_box)).resize((280, 280), Image.Resampling.LANCZOS)
            tiles_top.append(crop_n)
            tiles_bot.append(crop_d)
            results.append({'species': sp, 'label': entry['label'], 'tier': set_out.get('tier'), 'dark_mode': set_out.get('dark_side_mode')})

        cols = len(SHOWCASE_SPECIES)
        pad = 8
        banner_h = 34
        tile_w, tile_h = 280, 280
        canvas = Image.new('RGB', (cols * tile_w + (cols + 1) * pad, 2 * tile_h + 2 * banner_h + 3 * pad), (18, 22, 28))
        draw = ImageDraw.Draw(canvas)
        for i, entry in enumerate(SHOWCASE_SPECIES):
            x0 = pad + i * (tile_w + pad)
            draw.text((x0 + 6, pad + 6), f"{entry['label']} [Neutral 50]", fill=(190, 235, 225))
            canvas.paste(tiles_top[i], (x0, pad + banner_h))
            y1 = pad * 2 + banner_h + tile_h
            draw.text((x0 + 6, y1 + 6), f"{entry['label']} [Dark Side 0]", fill=(255, 165, 110))
            canvas.paste(tiles_bot[i], (x0, y1 + banner_h))

        out_png.parent.mkdir(parents=True, exist_ok=True)
        canvas.save(out_png)

        payload = {
            'ok': True,
            'utc': datetime.now(timezone.utc).isoformat(),
            'species_count_listed': len(sp_json['species']),
            'showcased': results,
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
    out_json = Path(args.out_json) if args.out_json else None
    rep = run_showcase(Path(args.out_png), out_json)
    print(json.dumps(rep, ensure_ascii=False))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
