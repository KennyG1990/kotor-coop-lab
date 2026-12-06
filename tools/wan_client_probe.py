"""Headless WAN / Remote Dedicated Server Verification Probe.

Verifies that a local Windows client (`play/fork/join/engine.exe`) can connect over UDP
to a remote `--single-port-mux` server (Hetzner VPS, second home PC, or local loopback),
verifies cross-OS build compatibility and module load state, fast-fails on handshake
rejections (`BuildMismatch`, `FilesMismatchK1`, `BadPassword`), captures an OpenGL
screenshot if requested, and tears down cleanly with 0 orphan processes.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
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
    sandbox as sandbox_mod,
)
from kotor_player2.profile import ProfileStore  # noqa: E402
from tools.sandbox_client import build_client_args  # noqa: E402

_HOST_PORT_RE = re.compile(r'^(\[[0-9a-fA-F:]+\]|[A-Za-z0-9_.-]+):(\d{1,5})$')
_LOG_REJECT_RE = re.compile(
    r'Reject(?:ed|ion)?\s*(?:reason=|:\s*)([A-Za-z0-9_]+)?[: ]*(.*)',
    re.IGNORECASE,
)


def parse_target_endpoint(raw_host: str) -> tuple[str, int]:
    """Validate and split `host:port` (rejects empty hosts, missing ports, and invalid ports)."""
    text = str(raw_host or '').strip()
    if '|' in text:
        text = text.split('|', 1)[0].strip()
    match = _HOST_PORT_RE.fullmatch(text)
    if not match:
        raise ValueError(f'Invalid --host endpoint {raw_host!r}: expected host:port (e.g. 203.0.113.10:27016).')
    host = match.group(1)
    port = int(match.group(2))
    if not (1 <= port <= 65535):
        raise ValueError(f'Invalid --host port {port}: must be 1..65535.')
    return host, port


def _extract_log_rejection(log_path: Path) -> str:
    if not log_path.is_file():
        return ''
    try:
        lines = log_path.read_text(encoding='utf-8', errors='replace').splitlines()[-80:]
    except OSError:
        return ''
    for line in reversed(lines):
        low = line.lower()
        for token in (
            'build_mismatch', 'buildmismatch',
            'files_mismatch_k1', 'filesmismatchk1',
            'bad_password', 'badpassword',
            'protocol_mismatch', 'protocolmismatch',
            'mode_mismatch', 'modemismatch',
        ):
            if token in low:
                return line.strip()[:220]
        m = _LOG_REJECT_RE.search(line)
        if m and 'rejected' in low:
            return line.strip()[:220]
    return ''


def run_probe(args: argparse.Namespace) -> dict:
    host_only, port = parse_target_endpoint(args.host)
    endpoint = f'{host_only}:{port}'
    mode = sandbox_mod.normalize_galaxy_mode(args.galaxy_mode)
    player_name = sandbox_mod.sanitize_player_name(args.name)
    eset = eng_mod.engine_set(ROOT)
    k1_dir = ROOT / 'test-install'
    k2_dir = Path(args.k2_dir).resolve() if args.k2_dir else Path(games_mod.copied_game_dir(ROOT, 'k2')[0])
    gal_ok, gal_reason, _ = games_mod.validate_galaxy_installs(ROOT, mode)
    if not gal_ok:
        if not (mode == 'k2' and args.k2_dir and games_mod.find_child_ci(k2_dir, 'chitin.key')):
            raise RuntimeError(gal_reason or f'Required retail game files missing for mode={mode}.')
    start_spec = sandbox_mod.ZONE_BY_ID.get(str(args.zone or '').strip().lower())
    boot_k2 = (mode == 'k2') or (mode == 'combined' and start_spec is not None and start_spec.game_id == 'k2')
    game_dir = k2_dir if boot_k2 else k1_dir

    if args.dry_run:
        return dict(
            ok=True,
            dry_run=True,
            endpoint=endpoint,
            galaxy_mode=mode,
            expected_zone=args.zone or '',
            player_name=player_name,
            binary_name=eset.get('binary_name') or eng_mod.engine_binary_name(),
            engine_sha256_prefix=str(eset.get('sha256') or '')[:16],
            utc=datetime.now(timezone.utc).isoformat(),
        )

    tmpdir = Path(tempfile.mkdtemp(prefix='kotor_wan_probe_'))
    cdir = tmpdir / 'client'
    eng_mod.copy_runtime(eset['join'], cdir)
    exe_name = str(eset.get('binary_name') or eng_mod.engine_binary_name())
    exe_path = cdir / exe_name
    eng_mod.verify_engine(exe_path, eset['sha256'])
    ctrl_port = eng_mod.available_port(socket.SOCK_STREAM)
    cmd = build_client_args(
        exe_path,
        game_dir,
        player_name,
        endpoint,
        password=args.password,
        visible=False,
        control_port=ctrl_port,
        resolution=args.resolution,
        enhanced=True,
        start_zone=args.zone or '',
        galaxy_mode=mode,
        k1_dir=k1_dir,
        k2_dir=k2_dir,
    )

    out_handle = (tmpdir / 'probe-stdout.log').open('ab')
    proc = subprocess.Popen(
        cmd,
        cwd=str(cdir),
        stdout=out_handle,
        stderr=subprocess.STDOUT,
        env=dict(os.environ, ALSOFT_DRIVERS='null', REONE_DEDICATED_NO_AUDIO='1'),
        creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0),
    )
    chan = None
    report = dict(
        ok=False,
        endpoint=endpoint,
        galaxy_mode=mode,
        expected_zone=args.zone or '',
        build='',
        module='',
        screen='',
        paused=None,
        reject_reason='',
        reject_detail='',
        failure='',
        screenshot='',
        utc=datetime.now(timezone.utc).isoformat(),
    )
    try:
        deadline = time.monotonic() + float(args.timeout)
        while time.monotonic() < deadline and chan is None:
            if proc.poll() is not None:
                raise RuntimeError(f'Probe client exited early (code={proc.returncode}).')
            try:
                chan = eng_mod.Channel(ctrl_port, timeout=10)
            except OSError:
                time.sleep(0.25)
        if chan is None:
            raise TimeoutError(f'Probe client control port did not open within {args.timeout}s.')

        guest_created = False
        while time.monotonic() < deadline:
            if proc.poll() is not None:
                raise RuntimeError(f'Probe client exited during connect (code={proc.returncode}).')
            ns = chan.state('netstatus')
            ds = chan.state('dumpstate')
            report['build'] = str(ns.get('build') or '')
            report['module'] = str(ds.get('module') or ns.get('module') or '')
            report['screen'] = str(ds.get('screen') or '')
            report['paused'] = ds.get('paused')

            cstate = str(ns.get('state') or '')
            progress = str(ns.get('progress') or '')
            rej = ns.get('reject')
            if cstate == 'rejected' or isinstance(rej, dict):
                rej_obj = rej if isinstance(rej, dict) else {}
                report['reject_reason'] = str(rej_obj.get('reason') or 'Rejected')
                report['reject_detail'] = str(rej_obj.get('detail') or '')
                report['failure'] = f"{report['reject_reason']}: {report['reject_detail']}".strip(': ')
                return report
            if progress == 'failed' or ns.get('failure'):
                report['failure'] = str(ns.get('failure') or 'Join failed')
                log_rej = _extract_log_rejection(cdir / 'engine.log')
                if log_rej:
                    report['reject_reason'] = log_rej
                return report
            log_rej = _extract_log_rejection(cdir / 'engine.log')
            if log_rej:
                report['reject_reason'] = log_rej
                report['failure'] = log_rej
                return report

            if cstate == 'joined' and not guest_created:
                if not (ns.get('guest') or {}).get('sent'):
                    prof = ProfileStore(tmpdir / 'probe_profile.json')
                    prio = list(prof.snapshot()['build']['skill_priority'])
                    prof.configure({
                        'name': player_name,
                        'build': {'class_name': 'soldier', 'gender': 'female', 'skill_priority': prio},
                    })
                    eng_mod.create_guest(chan, prof.snapshot())
                guest_created = True

            zone_ok = (not args.zone) or (report['module'].lower() == str(args.zone).strip().lower())
            loaded_ok = bool(ns.get('loaded')) and int((ns.get('slot') or {}).get('id') or 0) > 0
            if cstate == 'joined' and progress == 'joined' and loaded_ok and report['screen'] == 'in_game' and zone_ok:
                if args.screenshot:
                    time.sleep(0.4)
                    tga_name = 'wan_probe_capture.tga'
                    tga_path = cdir / tga_name
                    if tga_path.exists():
                        tga_path.unlink()
                    chan.cmd(f'capture {tga_name}')
                    cap_deadline = time.monotonic() + 12.0
                    while time.monotonic() < cap_deadline and (not tga_path.is_file() or tga_path.stat().st_size < 10000):
                        time.sleep(0.15)
                    if not tga_path.is_file() or tga_path.stat().st_size < 10000:
                        raise RuntimeError('OpenGL frame capture produced an empty/missing TGA.')
                    shot_path = Path(args.screenshot).resolve()
                    shot_path.parent.mkdir(parents=True, exist_ok=True)
                    with Image.open(tga_path) as img:
                        img.convert('RGB').save(shot_path)
                    report['screenshot'] = diag_mod.scrub_sensitive_text(str(shot_path))
                report['ok'] = (report['paused'] is False)
                if report['paused'] is not False:
                    report['failure'] = f'Expected paused=False on multiplayer client, got {report["paused"]!r}'
                return report
            time.sleep(0.35)

        report['failure'] = f'Timed out after {args.timeout}s waiting for joined in_game state (last state={report["screen"]}).'
        return report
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
        if proc.poll() is None:
            try:
                proc.wait(timeout=5.0)
            except Exception:
                proc.terminate()
                try:
                    proc.wait(timeout=3.0)
                except Exception:
                    proc.kill()
                    try:
                        proc.wait(timeout=2.0)
                    except Exception:
                        pass
        out_handle.close()
        shutil.rmtree(tmpdir, ignore_errors=True)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description='Headless WAN Client Probe for KotOR: Unscripted Dedicated Servers')
    parser.add_argument('--host', required=True, help='Remote server ip:port (e.g. 203.0.113.10:27016)')
    parser.add_argument('--galaxy-mode', choices=('combined', 'k1', 'k2'), default='combined',
                        help='Expected universe ruleset (default: combined).')
    parser.add_argument('--name', default='WanProbe', help='Client character name.')
    parser.add_argument('--password', default='', help='Optional server password.')
    parser.add_argument('--zone', default='', help='Optional expected module resref (e.g. manm26aa).')
    parser.add_argument('--k2-dir', default='', help='Optional KotOR II installation override.')
    parser.add_argument('--resolution', default='1280x720', help='Headless capture resolution (default: 1280x720).')
    parser.add_argument('--timeout', type=float, default=90.0, help='Connect timeout in seconds (default: 90).')
    parser.add_argument('--screenshot', default='', help='Optional output PNG path for OpenGL capture.')
    parser.add_argument('--out-json', default='', help='Optional scrubbed JSON report path.')
    parser.add_argument('--dry-run', action='store_true', help='Validate arguments & local assets without launching engine.')
    args = parser.parse_args(argv)

    try:
        report = run_probe(args)
    except Exception as exc:
        report = dict(
            ok=False,
            host=str(args.host),
            error=diag_mod.scrub_sensitive_text(f'{type(exc).__name__}: {exc}'),
            utc=datetime.now(timezone.utc).isoformat(),
        )

    scrubbed = json.loads(diag_mod.scrub_sensitive_text(json.dumps(report, ensure_ascii=False)))
    if args.out_json:
        out_p = Path(args.out_json).resolve()
        out_p.parent.mkdir(parents=True, exist_ok=True)
        out_p.write_text(json.dumps(scrubbed, indent=2, ensure_ascii=False) + '\n', encoding='utf-8')
    print(json.dumps(scrubbed, ensure_ascii=False), flush=True)
    return 0 if scrubbed.get('ok') else 1


if __name__ == '__main__':
    sys.exit(main())
