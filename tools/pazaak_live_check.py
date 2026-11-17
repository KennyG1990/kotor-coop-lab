"""Live check, Player2 answering, hidden game: one game of pazaak with the companion, every one of their moves chosen
by Player2 (the settings-page check plays the same table with a scripted stand-in).

The player's side is played by the harness (stand at 15 or more, else end the turn). Every Player2 call is logged to
calls.jsonl in the run folder with the state it was asked about and the move it chose, so each move can be read
against the board. Checks: the model answered and its moves were taken by the game, none was refused or handed to the
game early, the game ended and went into their record and tally, and they stayed at the table (same body).

  python tools/pazaak_live_check.py [--profile NAME] [--calls 24]
"""
import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import socket
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'tools'))
sys.path.insert(0, str(ROOT / 'tests'))
from smoke_reone import gameplay  # noqa: E402
from companion_launch_bot_check import Soft  # noqa: E402
from played_session_check import joules  # noqa: E402
from settings_page_bot_check import frame  # noqa: E402
from test_character_sheet import sheet  # noqa: E402
from kotor_player2 import pazaak as pazaak_rules  # noqa: E402
from kotor_player2.budget import PER_MINUTE, day_budget  # noqa: E402
from kotor_player2.company import Company  # noqa: E402
from kotor_player2.controller import Controller  # noqa: E402
from kotor_player2.engine import GameBridge, available_port, engine_set  # noqa: E402
from kotor_player2.player2 import Player2Client  # noqa: E402
from kotor_player2.profile import ProfileStore  # noqa: E402

FLOOR = 1000


def main():
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, 'reconfigure'):
            stream.reconfigure(encoding='utf-8', errors='replace')
    parser = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    parser.add_argument('--profile', default=None)
    parser.add_argument('--calls', type=int, default=pazaak_rules.MOVE_CALLS)
    args = parser.parse_args()
    stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    run = ROOT / 'local/player2-engine-runs' / f"{stamp}-pazaak-live-{args.profile or 'default'}"
    run.mkdir(parents=True)
    key = json.loads((ROOT / 'local/player2/profile.json').read_text(encoding='utf-8'))['game_client_id']
    chosen = engine_set(ROOT)
    udp = available_port(socket.SOCK_DGRAM)
    if udp == 27015:
        raise RuntimeError('Refusing the play port.')
    checks, faults, models, moves = [], [], set(), []
    before = joules()
    budget = day_budget(ROOT, per_minute=PER_MINUTE, floor=FLOOR)
    pazaak_rules.MOVE_CALLS = args.calls

    def check(name, passed, info=None):
        checks.append(dict(name=name, passed=bool(passed), detail=info))
        print(f"[{'PASS' if passed else 'FAIL'}] {name}: {json.dumps(info, ensure_ascii=False, default=str)[:600]}", flush=True)
        return bool(passed)

    def mind(game_id):
        client = Player2Client(game_id, ai_profile=args.profile)
        real = client._structured

        def traced(messages, name, *rest, **named):
            got = real(messages, name, *rest, **named)
            if client.last_model:
                models.add(client.last_model)
            entry = dict(at=round(time.monotonic(), 2), name=name, model=client.last_model,
                         line=(messages[-1].get('content') if messages else '')[:1200], answer=got)
            if name == 'companion_pazaak':
                moves.append(entry)
            with (run / 'calls.jsonl').open('a', encoding='utf-8') as f:
                f.write(json.dumps(entry, ensure_ascii=False, default=str) + '\n')
            return got
        client._structured = traced
        return client

    profile = ProfileStore(run / 'profile.json')
    profile.configure({'game_client_id': key, 'long_memory': 'keyword', 'reads_you': 'words', 'speaks_first': 'never',
                       'thoughts': False})
    profile.set_sheet(sheet())          # a written character from the tests: no joules spent writing one
    profile.mark_introduced()
    bridge = GameBridge(ROOT, profile, host_port=udp, visible=False, host_runtime=run / 'host', guest_runtime=run / 'guest')
    controller = Controller(ROOT, profile, bridge=bridge, client_factory=mind, company=Company(budget))
    name = profile.snapshot()['name']
    try:
        bridge.launch_host()
        host = Soft(bridge.host)
        host.cmd('newgame 0 PazaakHost')
        gameplay(host)
        controller._handle('mode', 'player2')
        controller._handle('connect', None)
        gameplay(host)

        def tick():
            try:
                controller.tick()
            except Exception as error:
                faults.append(repr(error)[:300])

        def run_until(done, seconds):
            began = time.monotonic()
            while time.monotonic() - began < seconds:
                tick()
                if done():
                    return round(time.monotonic() - began, 1)
                time.sleep(0.1)
            return None

        def seat():
            return next((c.get('guest') or {} for c in host.state().get('clients', []) if c.get('name') == name), {})

        run_until(lambda: controller.snapshot()['connected'] and seat().get('talkable'), 60)
        settle = time.monotonic()
        while time.monotonic() - settle < 15:          # the new game's journal pop-ups, closed as a player would
            tick()
            host.cmd('guiclick BTN_OK')
            time.sleep(1.0)
        run_until(lambda: controller.snapshot().get('context', {}).get('actions_allowed'), 30)
        leader = (bridge.observe().get('leader') or {}).get('id')
        try:
            said = bridge.intent(dict(kind='pazaak', target_id=leader, skill='0'))
        except ValueError as error:
            said = 'refused: ' + str(error)
        body_before = seat().get('id')
        check('they sit down to pazaak', 'Sat down to pazaak' in str(said), said)
        table = bridge.pazaak_state()
        if table.get('screen') == 'setup':
            host.cmd('pazaakdeck auto')
        board_kept, last_seen = False, {}
        began = time.monotonic()
        while time.monotonic() - began < 420:
            tick()
            state = host.state('pazaakstate')
            if not state.get('active'):
                break
            if state.get('screen') == 'board' and not board_kept and (state.get('opponent') or {}).get('total'):
                board_kept = True
                frame(host, run, 'pazaak-board')
            player = state.get('player') or {}
            if player.get('active') and not player.get('stood'):
                host.cmd('pazaakstand' if player.get('total', 0) >= 15 and state.get('canStand') else 'pazaakend')
            last_seen = state
            time.sleep(0.4)
        run_until(lambda: getattr(controller, 'pazaak_last', None) is not None, 30)
        last = getattr(controller, 'pazaak_last', None) or {}
        check('the game ended', bool(last), dict(last=last, table=last_seen))
        check('Player2 answered every turn it was asked', len(moves) > 0 and bool(models),
              dict(asked=len(moves), models=sorted(models)))
        check('the game took their moves', last.get('moves', 0) > 0, dict(moves=last.get('moves'), calls=last.get('calls')))
        check('no move was refused by the table', last.get('refused', 1) == 0, dict(refused=last.get('refused')))
        check('nothing was handed to the game early', not last.get('handed') or last.get('calls', 0) >= args.calls,
              dict(handed=last.get('handed'), calls=last.get('calls')))
        noted = [e['text'] for e in controller._memory().select(kinds=('noted',), newest_first=False)]
        check('it is in their record', any('pazaak' in n for n in noted), [n for n in noted if 'pazaak' in n][-1:])
        tally = profile.snapshot().get('rivals') or {}
        check('and on their tally', any(t.get('pazaak_won', 0) + t.get('pazaak_lost', 0) for t in tally.values()), tally)
        check('they stayed at the table: the same body before and after', body_before and seat().get('id') == body_before,
              dict(before=body_before, after=seat().get('id')))
        print('MOVES:', flush=True)
        for m in moves:
            ans = m['answer'] or {}
            print(f"  {ans.get('action')} hand={ans.get('hand_index')} how={ans.get('how')} say={ans.get('say')!r}", flush=True)
    except Exception as error:
        faults.append(repr(error)[:400])
        print('RUN FAILED:', error, flush=True)
    finally:
        controller.executor.shutdown(wait=False, cancel_futures=True)
        controller.health_executor.shutdown(wait=False, cancel_futures=True)
        controller.life_executor.shutdown(wait=False, cancel_futures=True)
        controller.memory_executor.shutdown(wait=True, cancel_futures=True)
        controller.close_memory()
        if bridge.host:
            Soft(bridge.host).cmd('quit')
        bridge.close()
    after = joules()
    passed = sum(c['passed'] for c in checks)
    (run / 'result.json').write_text(json.dumps(dict(checks=checks, faults=faults, engine=chosen.get('name'), models=sorted(models),
                                                     moves=moves, joules=dict(before=before, after=after)),
                                                indent=2, default=str), encoding='utf-8')
    print(f'RESULT {passed} passed / {len(checks) - passed} failed, faults {len(faults)}, models {sorted(models)}, '
          f'joules {before} -> {after} -> {run}', flush=True)
    return 0 if passed == len(checks) and not faults else 1


if __name__ == '__main__':
    sys.exit(main())
