"""Standalone Public MMO Server Directory HTTP Service (`V080-2B`).

Runs a lightweight HTTP JSON registry accepting opt-in dedicated server heartbeats
and serving live active servers (with automatic TTL expiry) to Launchers.
"""
import argparse
import json
from pathlib import Path
import signal
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from kotor_player2.mmo_directory import (  # noqa: E402
    DEFAULT_DIRECTORY_TTL_SEC,
    DirectoryHttpServer,
    DirectoryStore,
)


def main(argv=None):
    parser = argparse.ArgumentParser(description='KotOR: Unscripted Public MMO Server Directory Registry')
    parser.add_argument('--host', default='0.0.0.0', help='HTTP bind address (default: 0.0.0.0).')
    parser.add_argument('--port', type=int, default=8780, help='HTTP listen port (default: 8780).')
    parser.add_argument('--state-file', default='', help='Optional JSON state file for persisting active entries across restarts.')
    parser.add_argument('--ttl', type=int, default=DEFAULT_DIRECTORY_TTL_SEC, help='Default heartbeat TTL seconds (15-300).')
    parser.add_argument('--max-entries', type=int, default=500, help='Maximum concurrent public server entries.')
    parser.add_argument('--max-seconds', type=float, default=0.0, help='Optional clean stop duration for tests.')
    args = parser.parse_args(argv)

    store = DirectoryStore(
        state_path=(Path(args.state_file).resolve() if args.state_file else None),
        max_entries=args.max_entries,
        default_ttl_sec=args.ttl,
    )
    srv = DirectoryHttpServer(host=args.host, port=args.port, store=store)

    stop_flag = {'stop': False}

    def _on_sig(signum, frame):
        stop_flag['stop'] = True

    signal.signal(signal.SIGINT, _on_sig)
    if hasattr(signal, 'SIGTERM'):
        signal.signal(signal.SIGTERM, _on_sig)

    print(json.dumps({'ready': True, 'url': srv.base_url, 'port': srv.port, 'ttl': store.default_ttl_sec}), flush=True)
    began = time.monotonic()
    try:
        while not stop_flag['stop']:
            time.sleep(0.5)
            store.prune_expired()
            if args.max_seconds and (time.monotonic() - began) >= float(args.max_seconds):
                break
    finally:
        srv.stop()
    return 0


if __name__ == '__main__':
    sys.exit(main())
