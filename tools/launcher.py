"""Unified Wabbajack-style Setup, Pre-Launch AI Verifier & Daily Launcher (`tools/launcher.py`).

  python tools/launcher.py                    # open the chromeless desktop Launcher app window
  python tools/launcher.py --no-browser       # serve on localhost and print URL (used by tests / native host)
  python tools/launcher.py --verify-json      # run deterministic 5-point preflight (with --deep-ai) and exit
"""
import argparse
import json
import os
from pathlib import Path
import sys
import threading
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from kotor_player2.launcher_app import LauncherState, make_launcher_server, open_launcher_window  # noqa: E402
from kotor_player2.preflight import run_preflight  # noqa: E402


def _wait_for_ui_idle(
    state: LauncherState,
    *,
    initial_grace_sec: float = 30.0,
    idle_timeout_sec: float = 15.0,
    poll_sec: float = 0.5,
    clock=time.monotonic,
    sleeper=time.sleep,
) -> str:
    """Block until the browser tab stops heartbeating with zero active child processes."""
    start = clock()
    while True:
        now = clock()
        if not getattr(state, 'ui_seen', False):
            if (now - start) >= initial_grace_sec and not state.has_active_children():
                return 'never_opened_idle'
        else:
            last_hb = float(getattr(state, 'last_ui_heartbeat', start))
            if (now - last_hb) >= idle_timeout_sec and not state.has_active_children():
                return 'ui_closed_idle'
        sleeper(poll_sec)


def main(argv=None):
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8', errors='replace')
    parser = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    parser.add_argument('--port', type=int, default=0, help='localhost port (0 picks an open port)')
    parser.add_argument('--no-browser', action='store_true', help='do not open the desktop window automatically')
    parser.add_argument('--verify-json', action='store_true', help='run the 5-point preflight check as JSON and exit')
    parser.add_argument('--deep-ai', action='store_true', help='include a live LLM structured smoke call in --verify-json')
    args = parser.parse_args(argv)

    if args.verify_json:
        report = run_preflight(ROOT, deep_ai=args.deep_ai)
        print(json.dumps(report, indent=2))
        return 0 if report['thumbs_up'] else 1

    state = LauncherState(ROOT)
    server = make_launcher_server(state, port=args.port)
    url = f'http://127.0.0.1:{server.server_port}/'
    state_file = ROOT / 'local' / 'player2'
    state_file.mkdir(parents=True, exist_ok=True)
    (state_file / 'launcher-server.json').write_text(
        json.dumps(dict(url=url, pid=os.getpid()), indent=2),
        encoding='utf-8',
    )
    print(f'KotOR: Unscripted Launcher ready at {url}', flush=True)
    app_proc = None
    if not args.no_browser:
        app_proc = open_launcher_window(url)
    try:
        if app_proc is not None:
            threading.Thread(target=server.serve_forever, kwargs=dict(poll_interval=0.3), daemon=True).start()
            t0 = time.monotonic()
            app_proc.wait()
            if time.monotonic() - t0 < 4.0:
                # Edge handed off --app to an existing browser process: shut down cleanly once tab heartbeat stops.
                _wait_for_ui_idle(state)
                server.shutdown()
        else:
            server.serve_forever(poll_interval=0.3)
    except KeyboardInterrupt:
        pass
    finally:
        state.stop_coop_session('all')
        server.server_close()
    return 0


if __name__ == '__main__':
    sys.exit(main())
