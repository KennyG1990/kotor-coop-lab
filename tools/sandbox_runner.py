"""CLI entrypoint & runtime host runner for KotOR: Unscripted Galaxy Sandbox Mode."""
import argparse
import json
from pathlib import Path
import socket
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from kotor_player2 import games  # noqa: E402
from kotor_player2.engine import GameBridge, available_port  # noqa: E402
from kotor_player2.profile import ProfileStore  # noqa: E402
from kotor_player2.sandbox import DEFAULT_LOCAL_BOTS, DEFAULT_PLAYER_NAME, DEFAULT_TOTAL_BOTS, SandboxDirector  # noqa: E402


def main(argv=None):
    parser = argparse.ArgumentParser(description='Launch KotOR: Unscripted Galaxy Sandbox Mode.')
    parser.add_argument('--play', action='store_true', help='Show the game window on desktop.')
    parser.add_argument('--headless', action='store_true', help='Run engine headless (testing/automation).')
    parser.add_argument('--config', default='', help='Optional JSON config file saved by the Unified Launcher.')
    parser.add_argument('--name', default='', help='Starting character name.')
    parser.add_argument('--class-key', default='', help='Starting sandbox class key or "random".')
    parser.add_argument('--zone', default='', help='Starting planet/module zone ID or "random".')
    parser.add_argument('--bots', type=int, default=-1, help='Total galaxy bots (0-24).')
    parser.add_argument('--local-bots', type=int, default=DEFAULT_LOCAL_BOTS, help='Max bots active in current zone.')
    parser.add_argument('--state-dir', default='', help='Isolated directory for profile & host runtime when testing.')
    parser.add_argument('--max-seconds', type=float, default=0.0, help='Optional exit timeout for soak runs.')
    args = parser.parse_args(argv)

    cfg = {}
    if args.config and Path(args.config).is_file():
        cfg = json.loads(Path(args.config).read_text(encoding='utf-8'))

    player_name = args.name or cfg.get('player_name') or DEFAULT_PLAYER_NAME
    class_key = args.class_key or cfg.get('class_key') or 'jedi_guardian'
    zone_id = args.zone or cfg.get('zone_id') or 'danm14aa'
    bot_count = args.bots if args.bots >= 0 else int(cfg.get('bot_count', DEFAULT_TOTAL_BOTS))

    k2_dir, k2_ok = games.copied_game_dir(ROOT, 'k2')
    overlay_kw = dict(hud='k2', k2_dir=k2_dir, k2_merge=True) if k2_ok else dict(hud='k1')
    visible = bool(args.play and not args.headless)
    if args.state_dir:
        run_dir = Path(args.state_dir).resolve()
        run_dir.mkdir(parents=True, exist_ok=True)
        host_port = available_port(socket.SOCK_DGRAM)
        profile = ProfileStore(run_dir / 'profile.json')
        bridge = GameBridge(ROOT, profile, host_port=host_port, visible=visible,
                            host_runtime=run_dir / 'host', guest_runtime=run_dir / 'guest',
                            no_story=True, **overlay_kw)
    else:
        profile_path = ROOT / 'local' / 'player2' / 'sandbox-profile.json'
        profile_path.parent.mkdir(parents=True, exist_ok=True)
        profile = ProfileStore(profile_path)
        bridge = GameBridge(ROOT, profile, host_port=27015, visible=visible, no_story=True, **overlay_kw)

    bridge.launch_host(for_companion=False)
    try:
        director = SandboxDirector(
            ROOT, bridge.host, player_name, class_key, zone_id,
            total_bots=bot_count, local_count=args.local_bots, bridge=bridge,
        )
        summary = director.bootstrap_world(new_game=True)
        print(json.dumps(dict(ready=True, player=director.player_name, class_key=director.player_spec.key,
                              zone=director.zone.zone_id, local_spawned=len(summary['spawned']),
                              offworld=summary['offworld']), ensure_ascii=False), flush=True)
        began = time.monotonic()
        while bridge.host_proc is None or bridge.host_proc.poll() is None:
            director.step()
            if args.max_seconds and (time.monotonic() - began) >= args.max_seconds:
                break
            time.sleep(0.45)
    finally:
        bridge.close()
    return 0


if __name__ == '__main__':
    sys.exit(main())
