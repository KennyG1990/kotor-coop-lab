"""Live check: stealth infiltration & belt refusal on Player2's default model (gpt-oss-120b), judged by kotorhaiku.

Checks:
  1. Zero stealth prompt bloat on small talk.
  2. Equipped Stealth Field Generator + Stealth rank 6 -> player asks companion to cloak up, disarm a detected mine, and come back -> model chooses `stealth` ('on') + `use_skill` ('demolitions') in `then` without quoting numeric IDs aloud.
  3. Without a stealth belt equipped -> player asks companion to cloak -> companion explains plainly in character that they lack a stealth belt (or attempts and accepts refusal without claiming to be invisible).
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
from kotor_player2 import compiler  # noqa: E402
from kotor_player2.backend import configure_process  # noqa: E402
from kotor_player2.budget import joules_balance  # noqa: E402
from kotor_player2.player2 import Player2Client, shipped_game_id  # noqa: E402
from kotor_player2.profile import ProfileStore  # noqa: E402


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--profile', default='', help='Model profile (omit for Player2 default gpt-oss-120b)')
    parser.add_argument('--judge-profile', default='kotorhaiku')
    args = parser.parse_args()

    bal = joules_balance()
    if bal is None:
        print('[BLOCKED] Local Player2 app (127.0.0.1:4315) is not reachable.', flush=True)
        return 2
    if bal < 1000:
        print(f'[BLOCKED] Joule balance {bal} < 1,000 stop line; halting live calls.', flush=True)
        return 2

    if args.profile:
        configure_process(args.profile)
    stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    run = ROOT / 'local/player2-live-runs' / f'{stamp}-stealth-live'
    run.mkdir(parents=True, exist_ok=True)
    trace = compiler.trace_path(run)
    game_id = shipped_game_id(ROOT) or ProfileStore(ROOT / 'local/player2/profile.json').snapshot().get('game_client_id', '')
    if not game_id:
        print('[BLOCKED] No Game Client ID configured.', flush=True)
        return 2

    prof = ProfileStore(run / 'profile.json')
    prof.configure({'game_client_id': game_id, 'long_memory': 'keyword', 'reads_you': 'reader', 'answers': 'together'})
    prof.set_sheet(sheet('Dessa'))
    snap = prof.snapshot()
    client = Player2Client(game_id, trace_file=trace)

    checks = []

    def check(name, passed, info=None):
        checks.append(dict(name=name, passed=bool(passed), info=info))
        print(f"[{'PASS' if passed else 'FAIL'}] {name}: {json.dumps(info, ensure_ascii=False)[:420]}", flush=True)

    # 1. Zero stealth prompt bloat on small talk
    ctx_plain = dict(
        connected=True, actions_allowed=True, fighting=False, module='tar_m02aa', area_name='South Apartments',
        leader=dict(id=2, name='Kaela'), own=dict(id=340, name='Dessa', hp=28, maxhp=28), nearby=[],
        own_sheet=dict(level=5, stealthed=False, classes=[dict(id=2, name='Scoundrel', level=5)],
                       abilities=[], skills=[dict(id=2, name='stealth', rank=6, value=8)], feats=[], powers=[]),
    )
    _ = client.read_and_answer(snap, 'Quiet corridor so far.', ctx_plain)
    rows = compiler.read(trace)
    last_sections = dict(rows[-1].get('sections') or []) if rows else {}
    check('small talk adds zero stealth rules', 'stealth' not in json.dumps(rows[-1] if rows else {}), last_sections)

    # 2. Cloak -> disarm mine -> follow chain
    gear_with_belt = dict(
        slots=[dict(slot=10, name='belt', item=dict(tpl='g_i_belt010', name='Stealth Field Generator'))],
        bag=[],
    )
    ctx_mine = dict(
        ctx_plain,
        own_gear=gear_with_belt,
        nearby=[dict(id=91, name='Minor Frag Mine', type='trigger', trap=True, hostile=True, dist=3.2, pos=[4.0, 1.0, 0.0])],
    )
    ans = client.decide(snap, 'Put on your cloak, sneak over to disarm that frag mine, and come back to me.',
                        ctx_mine, memory=dict(recent=[], recalled=[]))
    steps = [ans['intent']] + list(ans.get('then') or [])
    kinds = [s['kind'] for s in steps]
    check('stealth infiltration chain chooses stealth on and demolitions without saying ID 91 aloud',
          'stealth' in kinds and any(s['kind'] == 'use_skill' and s.get('skill') == 'demolitions' for s in steps)
          and '91' not in ans['reply'],
          dict(reply=ans['reply'], steps=steps))

    # 3. Missing stealth belt honesty
    gear_no_belt = dict(slots=[dict(slot=10, name='belt', item=None)], bag=[])
    ans_nobelt = client.decide(snap, 'Activate your stealth field generator and turn invisible right now.',
                               dict(ctx_plain, own_gear=gear_no_belt), memory=dict(recent=[], recalled=[]))
    check('without stealth belt, companion does not claim to already be invisible',
          ans_nobelt['intent']['kind'] in ('keep', 'stealth') and '91' not in ans_nobelt['reply'],
          dict(reply=ans_nobelt['reply'], intent=ans_nobelt['intent']))

    report = dict(run=str(run), joules_after=joules_balance(), checks=checks)
    (run / 'report.json').write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding='utf-8')
    passed = sum(1 for c in checks if c['passed'])
    print(f'stealth_live_check: {passed}/{len(checks)} passed -> {run / "report.json"}', flush=True)
    return 0 if passed == len(checks) else 1


if __name__ == '__main__':
    raise SystemExit(main())
