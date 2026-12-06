"""Remote Dev Diagnostic Harness (Loopback / SSH-Tunneled RCON Client).

Pulls live cluster health, shards, player net stats, config knobs, recent errors (`errors.jsonl`),
and animation/position sync state from a running `SandboxClusterCoordinator` RCON HTTP endpoint
without ever exposing RCON beyond `127.0.0.1`.

Usage over SSH tunnel from Hetzner or PC2:
  ssh -N -L 27099:127.0.0.1:27099 user@your-server-ip
  python tools/vps/dev_harness.py --rcon-url http://127.0.0.1:27099/rcon --token <TOKEN>
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import sys
import time
from urllib.parse import urlparse
import urllib.error
import urllib.request

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from kotor_player2 import diagnostics as diag_mod  # noqa: E402

DEFAULT_COMMANDS = ('status', 'health', 'shards', 'players', 'config', 'errors', 'animsync')


def validate_rcon_url(url: str, *, allow_remote: bool = False) -> str:
    parsed = urlparse(str(url or '').strip())
    if parsed.scheme not in ('http', 'https') or not parsed.hostname:
        raise ValueError(f'Invalid --rcon-url {url!r}: expected http://127.0.0.1:<port>/rcon')
    host = parsed.hostname.lower()
    if not allow_remote and host not in ('127.0.0.1', 'localhost', '::1'):
        raise ValueError(
            f'Refusing non-loopback RCON host {host!r} (tunnel via SSH `-L` to 127.0.0.1 or pass --allow-remote-rcon).'
        )
    if not parsed.path or parsed.path == '/':
        return url.rstrip('/') + '/rcon'
    return url


def resolve_endpoint_and_token(args: argparse.Namespace) -> tuple[str, str]:
    token = str(args.token or os.environ.get('KOTOR_RCON_TOKEN') or '').strip()
    url = str(args.rcon_url or '').strip()
    if args.state_dir:
        rcon_file = Path(args.state_dir).resolve() / 'rcon.json'
        if not rcon_file.is_file():
            raise FileNotFoundError(f'RCON descriptor not found: {rcon_file}')
        meta = json.loads(rcon_file.read_text(encoding='utf-8'))
        if not url:
            url = f"http://{meta.get('host', '127.0.0.1')}:{int(meta['port'])}/rcon"
        if not token:
            token = str(meta.get('token') or '').strip()
    if not url:
        raise ValueError('Provide --rcon-url (e.g. http://127.0.0.1:27099/rcon) or --state-dir <cluster_dir>.')
    url = validate_rcon_url(url, allow_remote=bool(args.allow_remote_rcon))
    return url, token


def post_rcon(url: str, token: str, command: str, timeout: float = 15.0) -> dict:
    if not token:
        raise ValueError('Missing RCON token (--token, KOTOR_RCON_TOKEN, or <state-dir>/rcon.json).')
    req = urllib.request.Request(
        url,
        data=json.dumps({'command': command}).encode('utf-8'),
        headers={'Content-Type': 'application/json', 'X-Rcon-Token': token},
        method='POST',
    )
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with opener.open(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode('utf-8'))
    except urllib.error.HTTPError as err:
        raw = err.read().decode('utf-8', 'replace')
        try:
            payload = json.loads(raw)
            if isinstance(payload, dict):
                return payload
        except ValueError:
            pass
        return dict(ok=False, command=command, http_status=err.code, error=raw)


def collect_snapshot(url: str, token: str, commands: list[str], *, timeout: float = 15.0) -> dict:
    results = {}
    ok_all = True
    for cmd in commands:
        res = post_rcon(url, token, cmd, timeout=timeout)
        results[cmd] = res
        if not res.get('ok'):
            ok_all = False
    raw_report = dict(
        ok=ok_all,
        utc=datetime.now(timezone.utc).isoformat(),
        commands=commands,
        results=results,
    )
    scrubbed_text = diag_mod.scrub_sensitive_text(json.dumps(raw_report, ensure_ascii=False), extra_secrets=(token,))
    return json.loads(scrubbed_text)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description='SSH-Tunneled Loopback RCON Dev Diagnostic Harness')
    parser.add_argument('--rcon-url', default='', help='Loopback RCON URL (e.g. http://127.0.0.1:27099/rcon)')
    parser.add_argument('--state-dir', default='', help='Local server state dir containing rcon.json (auto-fills URL+token)')
    parser.add_argument('--token', default='', help='RCON bearer token (or set KOTOR_RCON_TOKEN)')
    parser.add_argument('--commands', default=','.join(DEFAULT_COMMANDS), help='Comma-separated RCON commands to collect')
    parser.add_argument('--run', default='', help='Run a single arbitrary RCON command instead of the full diagnostic sweep')
    parser.add_argument('--include-diag', action='store_true', help='Also trigger `diag` crash-bundle snapshot on server')
    parser.add_argument('--watch', type=float, default=0.0, help='Poll repeatedly every N seconds until Ctrl-C')
    parser.add_argument('--allow-remote-rcon', action='store_true', help='Allow non-loopback RCON host (not recommended)')
    parser.add_argument('--out', default='', help='Write scrubbed JSON snapshot to this file')
    parser.add_argument('--json', action='store_true', help='Emit full JSON to stdout instead of compact text summary')
    parser.add_argument('--dry-run', action='store_true', help='Validate URL/commands without sending network traffic')
    args = parser.parse_args(argv)

    if args.run:
        commands = [args.run.strip()]
    else:
        commands = [c.strip() for c in str(args.commands or '').split(',') if c.strip()]
        if args.include_diag and 'diag' not in commands:
            commands.append('diag')

    try:
        if args.dry_run:
            target = args.rcon_url or ('from:' + args.state_dir if args.state_dir else 'http://127.0.0.1:27099/rcon')
            validated = validate_rcon_url(target, allow_remote=bool(args.allow_remote_rcon)) if not args.state_dir else target
            out = dict(ok=True, dry_run=True, rcon_url=validated, commands=commands, utc=datetime.now(timezone.utc).isoformat())
            print(json.dumps(out, ensure_ascii=False))
            return 0
        url, token = resolve_endpoint_and_token(args)
    except Exception as exc:
        err_payload = dict(ok=False, error=diag_mod.scrub_sensitive_text(f'{type(exc).__name__}: {exc}'))
        print(json.dumps(err_payload, ensure_ascii=False))
        return 2

    while True:
        snap = collect_snapshot(url, token, commands)
        if args.out:
            out_p = Path(args.out).resolve()
            out_p.parent.mkdir(parents=True, exist_ok=True)
            out_p.write_text(json.dumps(snap, indent=2, ensure_ascii=False) + '\n', encoding='utf-8')
        if args.json:
            print(json.dumps(snap, indent=2, ensure_ascii=False), flush=True)
        else:
            for cmd in commands:
                res = snap['results'].get(cmd) or {}
                print(f'=== rcon> {cmd} (ok={bool(res.get("ok"))}) ===')
                print(str(res.get('output_text') or res.get('error') or '(no output)'))
        if args.watch <= 0.0:
            return 0 if snap.get('ok') else 1
        time.sleep(max(1.0, float(args.watch)))


if __name__ == '__main__':
    sys.exit(main())
