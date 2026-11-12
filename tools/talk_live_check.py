"""Live check: a conversation with the companion on the game's own screen, with Player2 writing both the
companion's lines and the options the player may pick.

Runs the same code Play-KotOR-Player2 runs, hidden, on a free UDP port and in disposable copies, against
the real Player2 app. What the model wrote is printed so a person can judge it; the checks are on what
must hold whatever it writes.

  python tools/talk_live_check.py     # needs the Player2 app running
"""
from datetime import datetime, timezone
import json
from pathlib import Path
import socket
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'tools'))
from smoke_reone import gameplay  # noqa: E402
from companion_launch_bot_check import Soft  # noqa: E402
from kotor_player2 import talk  # noqa: E402
from kotor_player2.controller import Controller  # noqa: E402
from kotor_player2.engine import GameBridge, available_port, engine_set  # noqa: E402
from kotor_player2.profile import ProfileStore  # noqa: E402


def main():
    stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    run = ROOT / 'local/player2-engine-runs' / f'{stamp}-talklive'
    run.mkdir(parents=True)
    chosen = engine_set(ROOT)
    udp = available_port(socket.SOCK_DGRAM)
    if udp == 27015:
        raise RuntimeError('Refusing the play port.')
    checks, faults, exchanges = [], [], []
    detail = dict(run=str(run), engine=chosen['name'], engine_sha256=chosen['sha256'], exchanges=exchanges)

    def check(name, passed, info=None):
        checks.append(dict(name=name, passed=bool(passed), detail=info))
        print(f"[{'PASS' if passed else 'FAIL'}] {name}: {json.dumps(info, ensure_ascii=False)[:700]}", flush=True)
        return bool(passed)

    profile = ProfileStore(run / 'profile.json')
    bridge = GameBridge(ROOT, profile, host_port=udp, visible=False, host_runtime=run / 'host', guest_runtime=run / 'guest')
    controller = Controller(ROOT, profile, bridge=bridge)
    models = set()
    real_factory = controller.client_factory

    def watching(game_id):
        client = real_factory(game_id)
        original = client._structured
        def structured(*a, **k):
            try:
                return original(*a, **k)
            finally:
                if client.last_model:
                    models.add(client.last_model)
        client._structured = structured
        return client
    controller.client_factory = watching
    try:
        real = json.loads((ROOT / 'local/player2/profile.json').read_text(encoding='utf-8'))
        profile.configure({'game_client_id': real['game_client_id']})
        controller.submit('create', {})
        began = time.monotonic()
        while time.monotonic() - began < 120:
            controller.tick()
            if not controller.pending and profile.snapshot()['sheet']:
                break
            time.sleep(0.2)
        name = profile.snapshot()['name']
        bridge.launch_host()
        host = Soft(bridge.host)
        host.cmd('newgame 0 TalkHost')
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

        def conversation():
            return host.state('dumpstate').get('conversation') or {}

        def choosing(opened):
            state = host.state('talkstate')
            return state.get('opened') == opened and state.get('choosing')

        def shown(opened, seconds=90):
            """Wait for exchange number `opened` to be on screen; note what the model wrote."""
            took = run_until(lambda: choosing(opened), seconds)
            now = conversation()
            rows = (controller.talk or {}).get('rows') or []
            written = [dict(label=r['option']['label'], line=r['option']['line'], attempt=r['option']['attempt'], hard=r['option']['hard'])
                       for r in rows if r['kind'] == 'option']
            exchanges.append(dict(seconds=took, companion=now.get('text'), on_screen=[r['text'] for r in now.get('replies', [])], written=written))
            return took, now, written

        def pick(label_start):
            rows = [r['text'] for r in conversation().get('replies', [])]
            host.cmd(f'pickreply {next(i for i, text in enumerate(rows) if text.startswith(label_start))}')

        took = run_until(lambda: profile.snapshot()['introduced'] and not controller.pending and seat().get('talkable'), 150)
        check('the companion is in the game and can be talked to', took is not None, dict(name=name, seconds=took))
        run_until(lambda: not controller.pending, 60)   # let them finish looking over what they carry

        host.cmd(f"click {seat()['id']} now")
        took, now, written = shown(1)
        check('clicking them opens the conversation screen with their own words', took is not None and now.get('dialog') == 'p2talk'
              and bool(now.get('text')), dict(seconds=took, says=now.get('text')))
        check('three or four options were written, each a short label with a full line behind it', 3 <= len(written) <= 4
              and all(len(o['label']) <= 70 and len(o['line']) > len(o['label']) * 0.6 and o['line'].lower() != o['label'].lower() for o in written),
              written)
        check('the list ends with a way to type and a way to leave', [r['text'] for r in now.get('replies', [])][-2:] == [talk.SAY_SOMETHING_ELSE, talk.LEAVE],
              [r['text'] for r in now.get('replies', [])])

        first = written[0]
        pick(talk.TAG.get(first['attempt'], '') + first['label'][:20])
        took, now, written2 = shown(2)
        history = profile.snapshot()['history']
        check('the picked option was said as its full line and answered on the screen', took is not None
              and any(m['role'] == 'user' and m['content'] == first['line'] for m in history) and bool(now.get('text')),
              dict(seconds=took, said=first['line'], answered=now.get('text')))
        check('new options were written for the new moment', bool(written2) and [o['label'] for o in written2] != [o['label'] for o in written],
              [o['label'] for o in written2])

        # An attempt, if the model offered one that this character can make: the game rules on it.
        attempt = next((o for ex in (written2, written) for o in ex if o['attempt'] in ('persuade', 'lie')), None)
        opened = 2
        if attempt and attempt in written2:
            pick(talk.TAG[attempt['attempt']])
            opened = 3
            took, now, _ = shown(3)
            notes = [e['text'] for e in controller.record.select(kinds=('noted',), newest_first=False)]
            ruling = next((t for t in notes if 'It worked.' in t or 'It did not work.' in t), '')
            check('an attempt was ruled by the game and the companion answered to the ruling', took is not None and bool(ruling),
                  dict(tried=attempt['label'], hard=attempt['hard'], ruling=ruling[-40:], answered=now.get('text'),
                       stats=host.state('conversationstats')))
        else:
            check('no attempt was offered in the second exchange (nothing to rule on this time)', True, [o['attempt'] for o in written2])

        pick(talk.SAY_SOMETHING_ELSE)
        run_until(lambda: (controller.talk or {}).get('phase') == 'typing', 15)
        host.cmd('coopsay What worries you most about what comes next?')
        took, now, _ = shown(opened + 1)
        check('a typed line is answered on the screen too', took is not None and bool(now.get('text')), dict(seconds=took, answered=now.get('text')))

        pick(talk.LEAVE)
        took = run_until(lambda: controller.talk is None and host.state('dumpstate').get('screen') == 'in_game', 20)
        check('leaving ends the conversation', took is not None, dict(seconds=took))
        check('which model wrote it', bool(models), sorted(models))
        net = bridge.guest.state()
        check('replication clean on the companion', net.get('unmatched') == 0 and net.get('violations') == 0,
              dict(unmatched=net.get('unmatched'), violations=net.get('violations')))
        check('the companion kept running through all of it', not controller.snapshot()['error'] and not faults,
              dict(error=controller.snapshot()['error'], faults=faults[:3]))
    except Exception as error:  # report, never hide
        check('run completed without a harness error', False, repr(error)[:600])
    finally:
        controller.executor.shutdown(wait=False, cancel_futures=True)
        controller.health_executor.shutdown(wait=False, cancel_futures=True)
        controller.memory_executor.shutdown(wait=True, cancel_futures=True)
        controller.close_memory()
        host_proc = bridge.host_proc
        if bridge.host:
            Soft(bridge.host).cmd('quit')
        bridge.close()
        if host_proc:
            try:
                host_proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                host_proc.terminate()
        passed = sum(1 for c in checks if c['passed'])
        detail.update(passed=passed, failed=len(checks) - passed, checks=checks, models=sorted(models))
        (run / 'result.json').write_text(json.dumps(detail, indent=1, ensure_ascii=False), encoding='utf-8')
        print(f'RESULT {passed} passed / {len(checks) - passed} failed -> {run}', flush=True)
    return 0 if all(c['passed'] for c in checks) else 1


if __name__ == '__main__':
    sys.exit(main())
