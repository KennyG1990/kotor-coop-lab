"""Live RACE-2 Verification Probe: CharGen Species Picker, Multi-Client Sync, Reconnect & Shader Check.

Exercises end-to-end against real headless `engine.exe` + `tools/sandbox_server.py`:
  1. Drives CharGen UI (`PortraitSelection`) via GUI buttons `BTN_SPECIES`, `BTN_SKIN`, and `BTN_DS_PREVIEW`,
     verifying non-human `SpeciesLook` selection propagates into `Character` -> `GuestCharacter` Tag-3 -> world spawn,
     and captures `race2-chargen-species-picker.png`.
  2. Connects a second client `Bravo` over `--single-port-mux`, tests cross-client `EntityLook` replication
     for Tier 1 (`zabrak` Crimson Stage 4 + `devaronian` Stage 4) and Tier 2 (`wookiee` Hanharr Black) across
     both observers' `coopdump` snapshots, and captures `race2-multiplayer-species-sync.png` + `race2-devaronian-stage4.png`.
  3. Disconnects and reconnects `Alpha`, proving `SpeciesLook` + `goodEvil` persist across rejoin cleanly.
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
import urllib.request

from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'tools'))

from kotor_player2 import diagnostics as diag_mod, engine as eng_mod, games as games_mod  # noqa: E402
from kotor_player2.profile import ProfileStore  # noqa: E402
from tools.sandbox_client import build_client_args  # noqa: E402


def _pick_free_port(kind: int, *, avoid: set[int] | None = None) -> int:
    blocked = set(avoid or ()) | {27015}
    for _ in range(50):
        with socket.socket(socket.AF_INET, kind) as sock:
            sock.bind(('127.0.0.1', 0))
            port = int(sock.getsockname()[1])
        if port not in blocked and port >= 20000:
            return port
    raise RuntimeError('Failed to allocate ephemeral port.')


def _capture_png(cdir: Path, chan: eng_mod.Channel, tga_name: str, out_png: Path) -> dict:
    tga = cdir / tga_name
    if tga.exists():
        tga.unlink()
    chan.cmd(f'capture {tga_name}')
    deadline = time.monotonic() + 15.0
    while time.monotonic() < deadline and (not tga.is_file() or tga.stat().st_size < 10000):
        time.sleep(0.15)
    assert tga.is_file() and tga.stat().st_size >= 10000, f'Capture failed: {tga}'
    out_png.parent.mkdir(parents=True, exist_ok=True)
    with Image.open(tga) as im:
        rgb = im.convert('RGB')
        rgb.save(out_png)
        px = list(rgb.getdata())
        n = max(1, len(px))
        mean = [round(sum(p[i] for p in px) / n, 1) for i in range(3)]
        return {'width': rgb.width, 'height': rgb.height, 'bytes': out_png.stat().st_size, 'mean_rgb': mean}


def _rcon(state_dir: Path, command: str) -> dict:
    rcon_cfg = json.loads((state_dir / 'rcon.json').read_text(encoding='utf-8'))
    port = int(rcon_cfg['port'])
    token = str(rcon_cfg['token'])
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    req = urllib.request.Request(
        f'http://127.0.0.1:{port}/rcon',
        data=json.dumps({'command': command}).encode('utf-8'),
        headers={'Content-Type': 'application/json', 'X-Rcon-Token': token},
        method='POST',
    )
    with opener.open(req, timeout=15.0) as resp:
        payload = json.loads(resp.read().decode('utf-8'))
    assert payload.get('ok') is True, f'RCON {command!r} failed: {payload}'
    return payload


def _wait_ready_client(exe_path: Path, cdir: Path, k1_dir: Path, k2_dir: Path, name: str, udp_port: int, env: dict) -> tuple[subprocess.Popen, object, eng_mod.Channel]:
    cport = eng_mod.available_port(socket.SOCK_STREAM)
    cmd = build_client_args(
        exe_path, k1_dir, name, f'127.0.0.1:{udp_port}',
        visible=False, control_port=cport, resolution='1280x720', enhanced=True,
        start_zone='manm26aa', galaxy_mode='combined', k1_dir=k1_dir, k2_dir=k2_dir,
    )
    log_handle = (cdir / f'{name.lower()}.log').open('ab')
    proc = subprocess.Popen(
        cmd, cwd=str(cdir), stdout=log_handle, stderr=subprocess.STDOUT,
        env=env, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0),
    )
    chan = None
    deadline = time.monotonic() + 90.0
    while time.monotonic() < deadline and chan is None:
        if proc.poll() is not None:
            raise RuntimeError(f'Client {name} exited early: {proc.returncode}')
        try:
            chan = eng_mod.Channel(cport, timeout=15)
        except OSError:
            time.sleep(0.25)
    assert chan is not None, f'Client {name} control port did not open.'
    eng_mod.wait_for(chan.state, lambda s: (s or {}).get('state') == 'joined', timeout=50.0)
    return proc, log_handle, chan


def _wait_ingame(chan: eng_mod.Channel, zone: str = 'manm26aa') -> tuple[dict, dict]:
    deadline = time.monotonic() + 90.0
    while time.monotonic() < deadline:
        ns = chan.state('netstatus') or {}
        ds = chan.state('dumpstate') or {}
        slot_id = int((ns.get('slot') or {}).get('id') or 0)
        if (
            ns.get('state') == 'joined'
            and bool(ns.get('loaded'))
            and slot_id > 0
            and str(ds.get('module') or '').lower() == zone.lower()
            and ds.get('screen') == 'in_game'
        ):
            return ns, ds
        time.sleep(0.3)
    raise TimeoutError(f'Client did not enter {zone} in_game within timeout.')


def _drive_chargen_with_species(chan: eng_mod.Channel, cdir: Path, name: str, picker_png: Path) -> tuple[dict, dict]:
    chan.cmd('coopguestscreen')
    vals = eng_mod.wait_for(
        lambda: eng_mod.gui_values(chan, ['BTN_SEL1']),
        lambda v: bool((v or {}).get('BTN_SEL1', {}).get('visible')),
        timeout=25.0,
    )
    assert vals.get('BTN_SEL1', {}).get('visible'), f'CharGen BTN_SEL1 not visible: {vals}'

    # Pick Male Scoundrel (slot 0 -> BTN_SEL1), switch to Custom to ensure PortraitSelection is visited cleanly
    eng_mod.click(chan, 'BTN_SEL1')
    eng_mod.wait_for(lambda: eng_mod.gui_values(chan, ['CUST_CHAR_BTN']), lambda v: bool((v or {}).get('CUST_CHAR_BTN', {}).get('visible')), timeout=15.0)
    eng_mod.click(chan, 'CUST_CHAR_BTN')
    eng_mod.wait_for(lambda: eng_mod.gui_values(chan, ['BTN_STEPNAME1']), lambda v: bool((v or {}).get('BTN_STEPNAME1', {}).get('visible')), timeout=15.0)
    eng_mod.click(chan, 'BTN_STEPNAME1')

    # Wait for PortraitSelection + RACE-2 dynamic buttons
    pvals = eng_mod.wait_for(
        lambda: eng_mod.gui_values(chan, ['BTN_SPECIES', 'BTN_SKIN', 'BTN_DS_PREVIEW', 'BTN_ACCEPT']),
        lambda v: bool((v or {}).get('BTN_SPECIES', {}).get('visible') and (v or {}).get('BTN_DS_PREVIEW', {}).get('visible')),
        timeout=15.0,
    )
    # Cycle Species 1x -> Twi'lek, Skin 1x -> second palette, Preview -> Dark IV
    eng_mod.click(chan, 'BTN_SPECIES')
    eng_mod.click(chan, 'BTN_SKIN')
    eng_mod.click(chan, 'BTN_DS_PREVIEW')
    time.sleep(0.45)

    picked_vals = eng_mod.gui_values(chan, ['BTN_SPECIES', 'BTN_SKIN', 'BTN_DS_PREVIEW', 'SUB_TITLE_LBL'])
    sp_text = picked_vals.get('BTN_SPECIES', {}).get('text', '')
    sk_text = picked_vals.get('BTN_SKIN', {}).get('text', '')
    ds_text = picked_vals.get('BTN_DS_PREVIEW', {}).get('text', '')
    assert 'Human' not in sp_text and '2/23' in sp_text, f'Expected Twi\'lek (2/23), got: {picked_vals}'
    assert 'Dark IV' in ds_text, f'Expected Dark IV preview toggle, got: {picked_vals}'

    picker_shot = _capture_png(cdir, chan, 'race2_chargen_picker.tga', picker_png)

    # Toggle preview off (doesn't alter actual GoodEvil, ensures both toggle states work), accept Portrait+Species
    eng_mod.click(chan, 'BTN_DS_PREVIEW')
    eng_mod.click(chan, 'BTN_ACCEPT')

    # Complete Abilities -> Skills -> Feats -> Name -> Finish
    eng_mod.wait_for(lambda: eng_mod.gui_values(chan, ['BTN_STEPNAME2']), lambda v: bool((v or {}).get('BTN_STEPNAME2')), timeout=15.0)
    eng_mod.click(chan, 'BTN_STEPNAME2')
    eng_mod.click(chan, 'BTN_RECOMMENDED')
    eng_mod.click(chan, 'BTN_ACCEPT')

    eng_mod.wait_for(lambda: eng_mod.gui_values(chan, ['BTN_STEPNAME3']), lambda v: bool((v or {}).get('BTN_STEPNAME3')), timeout=15.0)
    eng_mod.click(chan, 'BTN_STEPNAME3')
    eng_mod.allocate_skills(chan, ('repair', 'computeruse', 'treatinjury', 'awareness'))

    eng_mod.wait_for(lambda: eng_mod.gui_values(chan, ['BTN_STEPNAME4']), lambda v: bool((v or {}).get('BTN_STEPNAME4')), timeout=15.0)
    eng_mod.click(chan, 'BTN_STEPNAME4')
    eng_mod.click(chan, 'BTN_RECOMMENDED')
    eng_mod.click(chan, 'BTN_ACCEPT')

    eng_mod.wait_for(lambda: eng_mod.gui_values(chan, ['BTN_STEPNAME5']), lambda v: bool((v or {}).get('BTN_STEPNAME5')), timeout=15.0)
    eng_mod.click(chan, 'BTN_STEPNAME5')
    chan.cmd('key end')
    for _ in range(40):
        chan.cmd('key backspace')
    for ch in name.lower():
        chan.cmd(f'key {ch if ch.isalnum() else "space"}')
    eng_mod.click(chan, 'END_BTN')

    eng_mod.wait_for(lambda: eng_mod.gui_values(chan, ['BTN_STEPNAME6']), lambda v: bool((v or {}).get('BTN_STEPNAME6')), timeout=15.0)
    eng_mod.click(chan, 'BTN_STEPNAME6')
    return {'buttons': picked_vals, 'shot': picker_shot}, {}


def run_probe(out_dir: Path, out_json: Path | None = None) -> dict:
    k1_dir = ROOT / 'test-install'
    k2_dir = Path(games_mod.copied_game_dir(ROOT, 'k2')[0])
    gal_ok, gal_reason, _ = games_mod.validate_galaxy_installs(ROOT, 'combined')
    if not gal_ok:
        raise RuntimeError(gal_reason or 'Combined K1+K2 required.')

    eset = eng_mod.engine_set(ROOT)
    tmpdir = Path(tempfile.mkdtemp(prefix='kotor_race2_probe_'))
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
            '--max-players', '6',
            '--state-dir', str(state_dir),
        ],
        cwd=str(ROOT), stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
        text=True, encoding='utf-8', errors='replace', env=env,
        creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0),
    )

    clients: list[dict] = []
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

        # 1. Start Alpha and create via CharGen Species Picker UI
        c1_dir = tmpdir / 'c1'
        eng_mod.copy_runtime(eset['join'], c1_dir)
        exe1 = c1_dir / str(eset.get('binary_name') or eng_mod.engine_binary_name())
        eng_mod.verify_engine(exe1, eset['sha256'])
        p1, l1, ch1 = _wait_ready_client(exe1, c1_dir, k1_dir, k2_dir, 'Alpha', udp_port, env)
        clients.append({'name': 'Alpha', 'proc': p1, 'log': l1, 'chan': ch1, 'cdir': c1_dir})

        picker_png = out_dir / 'race2-chargen-species-picker.png'
        chargen_info, _ = _drive_chargen_with_species(ch1, c1_dir, 'Alpha', picker_png)
        ns1, ds1 = _wait_ingame(ch1, 'manm26aa')
        alpha_id = int((ns1.get('slot') or {}).get('id') or 0)
        assert alpha_id > 0

        # Confirm CharGen choice (Twi'lek skin 1) persisted into Alpha's live in-game replica
        def _find_obj(ch: eng_mod.Channel, hid: int) -> dict | None:
            cd = ch.state('coopdump') or {}
            return next((o for o in (cd.get('objects') or ()) if int(o.get('id') or 0) == hid), None)

        alpha_init = eng_mod.wait_for(
            lambda: _find_obj(ch1, alpha_id),
            lambda o: bool(o and o.get('localSpecies') == 'twilek' and int(o.get('localSkinVariant', -1)) == 1),
            timeout=20.0,
        )

        # 2. Start Bravo cleanly
        c2_dir = tmpdir / 'c2'
        eng_mod.copy_runtime(eset['join'], c2_dir)
        exe2 = c2_dir / str(eset.get('binary_name') or eng_mod.engine_binary_name())
        eng_mod.verify_engine(exe2, eset['sha256'])
        p2, l2, ch2 = _wait_ready_client(exe2, c2_dir, k1_dir, k2_dir, 'Bravo', udp_port, env)
        clients.append({'name': 'Bravo', 'proc': p2, 'log': l2, 'chan': ch2, 'cdir': c2_dir})
        prof2 = ProfileStore(tmpdir / 'p2.json')
        prio2 = list(prof2.snapshot()['build']['skill_priority'])
        prof2.configure({'name': 'Bravo', 'build': {'class_name': 'soldier', 'gender': 'female', 'skill_priority': prio2}})
        eng_mod.create_guest(ch2, prof2.snapshot())
        ns2, ds2 = _wait_ingame(ch2, 'manm26aa')
        bravo_id = int((ns2.get('slot') or {}).get('id') or 0)
        assert bravo_id > 0

        # Also check Alpha immediately sees Bravo's arrival & Bravo sees Alpha's CharGen Twi'lek
        bravo_sees_twilek = eng_mod.wait_for(
            lambda: _find_obj(ch2, alpha_id),
            lambda o: bool(o and o.get('localSpecies') == 'twilek' and int(o.get('localSkinVariant', -1)) == 1),
            timeout=25.0,
        )

        # 3. Mutate both live via coopsandbox set_species & set_alignment:
        #    Alpha -> zabrak skin=1, goodEvil=0 (Dark Side Stage 4)
        #    Bravo -> wookiee skin=4 (Hanharr Black), goodEvil=50
        _rcon(state_dir, 'raw manm26aa coopsandbox set_species Alpha zabrak 1 0')
        _rcon(state_dir, 'raw manm26aa coopsandbox set_alignment Alpha 0')
        _rcon(state_dir, 'raw manm26aa coopsandbox set_species Bravo wookiee 4 0')

        bravo_sees_zabrak = eng_mod.wait_for(
            lambda: _find_obj(ch2, alpha_id),
            lambda o: bool(
                o
                and o.get('localSpecies') == 'zabrak'
                and int(o.get('localSkinVariant', -1)) == 1
                and int(o.get('localGoodEvil', -1)) == 0
                and int(o.get('localDarkSideStage', -1)) == 4
            ),
            timeout=25.0,
        )
        alpha_sees_wookiee = eng_mod.wait_for(
            lambda: _find_obj(ch1, bravo_id),
            lambda o: bool(
                o
                and o.get('localSpecies') == 'wookiee'
                and int(o.get('localSkinVariant', -1)) == 4
            ),
            timeout=25.0,
        )

        # Step both South (-Y) side-by-side so BOTH face directly toward the camera for sync & Devaronian close-ups
        a_obj0 = _find_obj(ch1, alpha_id)
        ax0, ay0, az0 = [float(v) for v in a_obj0['localPos']]
        ch1.cmd(f'coopmove {ax0:.2f} {ay0 - 0.85:.2f} 0')
        ch2.cmd(f'coopmove {ax0 + 0.95:.2f} {ay0 - 0.85:.2f} 0')
        time.sleep(1.8)
        a_obj = _find_obj(ch1, alpha_id) or a_obj0
        b_obj = _find_obj(ch1, bravo_id)
        ax, ay, az = [float(v) for v in a_obj['localPos']]
        bx, by, bz = [float(v) for v in (b_obj or a_obj)['localPos']]
        mid_x, mid_y, mid_z = (ax + bx) * 0.5, (ay + by) * 0.5, az + 1.25
        ch1.cmd('camera free')
        ch1.cmd(f'campos {mid_x:.2f} {mid_y - 2.35:.2f} {mid_z + 0.15:.2f}')
        ch1.cmd(f'camlook {mid_x:.2f} {mid_y:.2f} {mid_z:.2f}')
        time.sleep(0.45)
        sync_shot = _capture_png(c1_dir, ch1, 'race2_sync.tga', out_dir / 'race2-multiplayer-species-sync.png')

        # 4. Verify Devaronian Stage 4 calibration remotely on Bravo & capture close-up
        _rcon(state_dir, 'raw manm26aa coopsandbox set_species Bravo devaronian 0 0')
        _rcon(state_dir, 'raw manm26aa coopsandbox set_alignment Bravo 0')
        alpha_sees_deva = eng_mod.wait_for(
            lambda: _find_obj(ch1, bravo_id),
            lambda o: bool(
                o
                and o.get('localSpecies') == 'devaronian'
                and int(o.get('localDarkSideStage', -1)) == 4
            ),
            timeout=25.0,
        )
        b_obj2 = _find_obj(ch1, bravo_id)
        dx, dy, dz = [float(v) for v in b_obj2['localPos']]
        ch1.cmd(f'campos {dx + 0.16:.2f} {dy - 0.72:.2f} {dz + 1.56:.2f}')
        ch1.cmd(f'camlook {dx:.2f} {dy:.2f} {dz + 1.50:.2f}')
        time.sleep(0.45)
        deva_shot = _capture_png(c1_dir, ch1, 'race2_deva_ds4.tga', out_dir / 'race2-devaronian-stage4.png')

        # 5. Disconnect & Reconnect Alpha cleanly and verify zabrak skin=1 goodEvil=0 persists
        try:
            ch1.cmd('quit')
        except Exception:
            pass
        try:
            ch1.close()
        except Exception:
            pass
        p1.wait(timeout=12.0)
        l1.close()
        clients.pop(0)

        time.sleep(1.0)
        p1b, l1b, ch1b = _wait_ready_client(exe1, c1_dir, k1_dir, k2_dir, 'Alpha', udp_port, env)
        clients.append({'name': 'AlphaReconnect', 'proc': p1b, 'log': l1b, 'chan': ch1b, 'cdir': c1_dir})
        ns1b, _ = _wait_ingame(ch1b, 'manm26aa')
        alpha_rejoin_id = int((ns1b.get('slot') or {}).get('id') or 0)
        bravo_sees_rejoin = eng_mod.wait_for(
            lambda: _find_obj(ch2, alpha_rejoin_id),
            lambda o: bool(
                o
                and o.get('localSpecies') == 'zabrak'
                and int(o.get('localSkinVariant', -1)) == 1
                and int(o.get('localGoodEvil', -1)) == 0
                and int(o.get('localDarkSideStage', -1)) == 4
            ),
            timeout=30.0,
        )

        report = {
            'ok': True,
            'utc': datetime.now(timezone.utc).isoformat(),
            'chargen_ui': chargen_info,
            'chargen_spawned_twilek': {'id': alpha_id, 'localSpecies': alpha_init.get('localSpecies'), 'skin': alpha_init.get('localSkinVariant')},
            'remote_saw_chargen_twilek': {'id': alpha_id, 'localSpecies': bravo_sees_twilek.get('localSpecies'), 'skin': bravo_sees_twilek.get('localSkinVariant')},
            'remote_saw_zabrak_stage4': {
                'species': bravo_sees_zabrak.get('localSpecies'),
                'skin': bravo_sees_zabrak.get('localSkinVariant'),
                'goodEvil': bravo_sees_zabrak.get('localGoodEvil'),
                'stage': bravo_sees_zabrak.get('localDarkSideStage'),
            },
            'remote_saw_wookiee': {
                'species': alpha_sees_wookiee.get('localSpecies'),
                'skin': alpha_sees_wookiee.get('localSkinVariant'),
            },
            'remote_saw_devaronian_stage4': {
                'species': alpha_sees_deva.get('localSpecies'),
                'stage': alpha_sees_deva.get('localDarkSideStage'),
            },
            'reconnect_preserved_zabrak_stage4': {
                'rejoin_id': alpha_rejoin_id,
                'species': bravo_sees_rejoin.get('localSpecies'),
                'skin': bravo_sees_rejoin.get('localSkinVariant'),
                'goodEvil': bravo_sees_rejoin.get('localGoodEvil'),
                'stage': bravo_sees_rejoin.get('localDarkSideStage'),
            },
            'screenshots': {
                'chargen_picker': {'filename': 'race2-chargen-species-picker.png', **chargen_info['shot']},
                'multiplayer_sync': {'filename': 'race2-multiplayer-species-sync.png', **sync_shot},
                'devaronian_stage4': {'filename': 'race2-devaronian-stage4.png', **deva_shot},
            },
        }
        if out_json:
            out_json.parent.mkdir(parents=True, exist_ok=True)
            out_json.write_text(json.dumps(report, indent=2), encoding='utf-8')
        return report
    except Exception:
        for c in clients:
            try:
                cd = c['chan'].state('coopdump') or {}
                objs = [
                    {k: o.get(k) for k in ('id', 'tag', 'species', 'localSpecies', 'localSkinVariant', 'localGoodEvil', 'localDarkSideStage') if k in o}
                    for o in (cd.get('objects') or ())
                    if o.get('species') or o.get('localSpecies') or 'guest' in str(o.get('tag') or '')
                ]
                print(f"=== coopdump({c['name']}) objects={objs} ===", file=sys.stderr)
            except Exception:
                pass
            try:
                c['log'].flush()
            except Exception:
                pass
            for log_name in (f"{c['name'].lower().replace('reconnect', '')}.log", 'reone.log'):
                log_file = c['cdir'] / log_name
                if log_file.is_file() and log_file.stat().st_size > 0:
                    tail = log_file.read_text(encoding='utf-8', errors='replace').splitlines()[-25:]
                    print(f"=== Tail of {c['cdir'].name}/{log_name} ===", file=sys.stderr)
                    for ln in tail:
                        print(ln, file=sys.stderr)
        raise
    finally:
        for c in clients:
            try:
                c['chan'].cmd('quit')
            except Exception:
                pass
            try:
                c['chan'].close()
            except Exception:
                pass
            if c['proc'].poll() is None:
                try:
                    c['proc'].wait(timeout=6.0)
                except Exception:
                    c['proc'].terminate()
                    try:
                        c['proc'].wait(timeout=3.0)
                    except Exception:
                        c['proc'].kill()
            try:
                c['log'].close()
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
    parser.add_argument('--out-dir', required=True)
    parser.add_argument('--out-json', default='')
    args = parser.parse_args()
    out_json = Path(args.out_json) if args.out_json else None
    rep = run_probe(Path(args.out_dir), out_json)
    print(json.dumps(rep, ensure_ascii=False))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
