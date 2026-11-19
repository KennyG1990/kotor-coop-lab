"""Live gate for the model service in use (backend.py): one key check, one real structured call (the reader's, on a
vague line) and one memory-by-meaning call, through whichever service is chosen. Run it after setting up OpenRouter
(local/player2/openrouter.json, or KOTOR_PLAYER2_BACKEND=openrouter with OPENROUTER_API_KEY) to see that the
companion's calls go through and which model answered. Prints no key.

  python tools/openrouter_gate.py [--backend player2|openrouter] [--model NAME]
"""
import argparse
import json
import os
from pathlib import Path
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from kotor_player2 import backend  # noqa: E402
from kotor_player2.player2 import EMBED_DIMS, Player2Client, Player2Error  # noqa: E402


def main():
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8', errors='replace')
    parser = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    parser.add_argument('--backend', choices=backend.PROVIDERS)
    parser.add_argument('--model')
    args = parser.parse_args()
    if args.backend:
        os.environ['KOTOR_PLAYER2_BACKEND'] = args.backend
    if args.model:
        os.environ['KOTOR_OPENROUTER_MODEL'] = args.model
    route = backend.active(ROOT)
    held = ('in the key locker, used by the locker' if route.auth == 'locker' and route.has_key else
            'set' if route.has_key else 'none')
    print(f'service: {route.name}; model: {route.model or "(the account or app default)"}; key: {held}'
          if route.provider == 'openrouter' else f'service: {route.name}')
    profile = json.loads((ROOT / 'local/player2/profile.json').read_text(encoding='utf-8'))
    client = Player2Client(profile['game_client_id'], route=route)
    results = []

    def step(name, call):
        began = time.monotonic()
        try:
            got = call()
            results.append(True)
            print(f'[PASS] {name} ({time.monotonic() - began:.1f} s): {got}')
        except Player2Error as error:
            results.append(False)
            print(f'[FAIL] {name} ({time.monotonic() - began:.1f} s): {error}')

    step('reachable', client.health)

    def reading():
        got = client.read_line('Dessa', 'Do the thing.', places=['Taris'])
        return f"attempt={got.get('attempt')!r}; answered by {client.last_model}; usage {client.last_usage}"
    step('a structured call (the reader, on "Do the thing.")', reading)

    def meaning():
        vectors = client.embed(['My sister Liane waits on Dantooine.', 'that family thing I mentioned'])
        dot = sum(a * b for a, b in zip(*vectors))
        return f'{len(vectors)} vectors of {len(vectors[0])} (wanted {EMBED_DIMS}); likeness {dot:.2f}'
    step('memory by meaning', meaning)
    print(f'RESULT {sum(results)} of {len(results)} through {route.name}')
    return 0 if all(results) else 1


if __name__ == '__main__':
    sys.exit(main())
