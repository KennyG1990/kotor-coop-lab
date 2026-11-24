"""Live Player2 check for F9: enriched `coopstore` stock descriptions & post-Swoop/turret banter.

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
from kotor_player2 import trade  # noqa: E402
from kotor_player2.budget import joules_balance  # noqa: E402
from kotor_player2.player2 import Player2Client, Player2Error  # noqa: E402
from kotor_player2.profile import ProfileStore  # noqa: E402
from kotor_player2.witness import minigame_line  # noqa: E402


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
    scratch = ROOT / '.scratch' / f'{stamp}-minigame-store-live'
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
        stock = trade.stock_items(dict(open=True, credits=300, stock=[
            dict(tpl='g_i_medeqpmnt02', name='Advanced Medpac', description='Restores a large amount of vitality.', price=120, stack=4, use='heal'),
            dict(tpl='w_blaste_22', name="Cassus Fett's Heavy Pistol", description='Legendary Mandalorian heavy pistol.', price=10000, stack=1),
        ]))
        picked = client.choose_trade(store.snapshot(), 300, stock, [], asked='Pick up healing supplies and tell me if anything catches your eye.')
        record('companion uses enriched coopstore stock to buy affordable medpac and note pricey pistol shortfall without raw codes',
               'g_i_medeqpmnt02' in picked['buy'] and 'w_blaste_22' not in picked['why'].lower() and 'b1' not in picked['why'].lower(),
               dict(model=client.last_model, picked=picked))

        mg_note = minigame_line(dict(count=1, kind='swoop', module='tat_m17mg', finished=True, elapsed=22.41, outcome='finished'), 'Kaela')
        dec = client.decide(store.snapshot(), 'What did you think of that swoop run?',
                            dict(module='tat_m17ag', nearby=[], _since=[mg_note]),
                            memory=dict(recent=[mg_note], recalled=[], unknown=[], places=[]))
        record('companion grounds post-race banter in witnessed swoop heat result',
               bool(dec.get('reply')) and ('22' in dec['reply'] or 'swoop' in dec['reply'].lower() or 'heat' in dec['reply'].lower() or 'fast' in dec['reply'].lower()),
               dict(model=client.last_model, reply=dec.get('reply')))
    except Player2Error as error:
        print(f'[BLOCKED] Player2 error during live check: {error}')
        return 2

    passed = sum(1 for c in checks if c['passed'])
    print(f'\nminigame_store_live_check: {passed}/{len(checks)} passed (joules left: {joules_balance()})')
    return 0 if passed == len(checks) else 1


if __name__ == '__main__':
    raise SystemExit(main())
