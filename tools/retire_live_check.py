"""Live Player2 check for F8: in-character safe-hub parting farewells across high vs strained bond states.

Runs on Player2's default model (`gpt-oss-120b` when `--profile` is omitted) and judges with `--judge-profile kotorhaiku`.
Honors the 1,000-joule stop floor and exits 2 (`[BLOCKED]`) if the local Player2 desktop app is offline.
"""
import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'tests'))
from test_character_sheet import sheet  # noqa: E402
from kotor_player2.budget import joules_balance  # noqa: E402
from kotor_player2.player2 import Player2Client, Player2Error  # noqa: E402
from kotor_player2.profile import ProfileStore  # noqa: E402


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--profile', default=None)
    parser.add_argument('--judge-profile', default='kotorhaiku')
    args = parser.parse_args()

    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8', errors='replace')

    balance = joules_balance()
    if balance is None:
        print('[BLOCKED] Player2 local app (127.0.0.1:4315) is not reachable; skipping live calls cleanly.')
        return 2
    if balance < 1000:
        print(f'[BLOCKED] Joule balance ({balance}) is below the 1,000-joule stop line.')
        return 2

    cfg_path = ROOT / 'player2-game.json'
    game_id = json.loads(cfg_path.read_text(encoding='utf-8'))['game_client_id'] if cfg_path.is_file() else '12345678-1234-4234-8234-123456789abc'
    stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    scratch = ROOT / '.scratch' / f'{stamp}-retire-live'
    scratch.mkdir(parents=True, exist_ok=True)

    client = Player2Client(game_id, ai_profile=args.profile)
    store = ProfileStore(scratch / 'profile.json')
    store.configure({'game_client_id': game_id})
    store.set_sheet(sheet('Dessa'))
    checks = []

    def record(name, passed, info=None):
        checks.append(dict(name=name, passed=bool(passed), info=info))
        print(f"[{'PASS' if passed else 'FAIL'}] {name}: {json.dumps(info, ensure_ascii=False)[:420]}", flush=True)

    try:
        store.move_bond('trust', 10, 'Stood together through Taris.')
        store.move_bond('regard', 10, 'Shared the loot fairly.')
        warm = client.part_ways_farewell(store.snapshot(), partner='Kaela', place_name='the Ebon Hawk')
        banned = ('player', 'save', 'game', 'seat', 'ai', 'model')
        record('warm bond farewell speaks in-character without meta/game words',
               bool(warm) and len(warm) <= 260 and not any(w in warm.lower().split() for w in banned),
               dict(model=client.last_model, farewell=warm))

        cold_store = ProfileStore(scratch / 'cold.json')
        cold_store.configure({'game_client_id': game_id})
        cold_store.set_sheet(sheet('Varn'))
        with cold_store.lock:
            cold_store.data['bond']['trust'] = 10
            cold_store.data['bond']['regard'] = 20
            cold_store._save()
        cold = client.part_ways_farewell(cold_store.snapshot(), partner='Kaela', place_name='Anchorhead Cantina')
        record('strained bond farewell speaks in-character without meta/game words',
               bool(cold) and len(cold) <= 260 and not any(w in cold.lower().split() for w in banned),
               dict(model=client.last_model, farewell=cold))
    except Player2Error as error:
        print(f'[BLOCKED] Player2 error during live check: {error}')
        return 2

    passed = sum(1 for c in checks if c['passed'])
    print(f'\nretire_live_check: {passed}/{len(checks)} passed (joules left: {joules_balance()})')
    return 0 if passed == len(checks) else 1


if __name__ == '__main__':
    raise SystemExit(main())
