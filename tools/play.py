"""Launch the isolated KotOR co-op candidate with an explicit game path."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import subprocess

ROOT = Path(__file__).resolve().parents[1]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('role', choices=('host', 'join'))
    parser.add_argument('address', nargs='?')
    parser.add_argument('--name', default='HostPlayer')
    parser.add_argument('--describe', action='store_true', help='print the launch without running the game')
    args = parser.parse_args()
    if args.role == 'join' and (not args.address or not re.fullmatch(r'[A-Za-z0-9.\-:\[\]]{1,253}', args.address)):
        parser.error('join requires a host IP or hostname, optionally followed by :port')
    if not args.name or len(args.name) > 24 or any(ord(c) < 32 for c in args.name):
        parser.error('name must contain 1 to 24 printable characters')
    runtime = ROOT / 'play' / args.role
    engine = runtime / 'engine.exe'
    game = ROOT / 'test-install'
    if not engine.is_file() or not (game / 'chitin.key').is_file():
        parser.error('The prepared candidate or isolated game copy is missing')
    packages = json.loads((ROOT / 'local/package-review.json').read_text(encoding='utf-8'))
    package = next(p for p in packages if p['project'] == 'McChaffeeFAF/kotor-coop')
    expected = next(m['sha256'] for m in package['members'] if m['path'].endswith('/engine.exe'))
    with engine.open('rb') as handle:
        if hashlib.file_digest(handle, 'sha256').hexdigest() != expected:
            parser.error('The engine differs from the verified v0.5.2 package')
    command = [str(engine), '--game', str(game), '--hud', 'k1', '--coop-mode', 'free',
               '--coop-name', args.name, '--headless', '0', '--fullscreen', '0',
               '--borderless', '0', '--width', '1024', '--height', '768', '--run-unfocused', '1']
    if args.role == 'host':
        command += ['--host', '27015', '--coop-ask-join', '1']
    else:
        command += ['--join', args.address]
    if args.describe:
        print(json.dumps(dict(command=command, cwd=str(runtime), control_port=0,
                              mode='free', network='UDP 27015; host firewall rule verified; router and outside connectivity unverified'), indent=2))
        return
    process = subprocess.Popen(command, cwd=runtime, creationflags=subprocess.CREATE_NO_WINDOW)
    print(f'KotOR Co-op v0.5.2 Free Mode launched (PID {process.pid}).')
    print('Your original game installation and saves are not used for writing.')


if __name__ == '__main__':
    main()
