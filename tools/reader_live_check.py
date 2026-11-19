"""Live check of the reader in play: Player2 reads each line before the companion answers.

Runs the same code Play-KotOR-Player2 runs (GameBridge, the controller's tick) with the selected engine
set, hidden, on a free UDP port and in disposable copies, against the real Player2 app. The host
player's lines are typed into the game's own chat.

  1. something is told; later it is asked about in other words; the reply uses it
  2. a place the journey never went is asked about; nothing is invented
  3. a line with too little to go on; what the companion does is reported (asked, or answered)
  4. the switch is set to the word rules; nothing is read first

  python tools/reader_live_check.py     # needs the Player2 app running
"""
from datetime import datetime, timezone
import json
import shutil
from pathlib import Path
import socket
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'tools'))
from smoke_reone import advance_dialogue, gameplay  # noqa: E402
from companion_launch_bot_check import Soft  # noqa: E402
from kotor_player2.controller import Controller  # noqa: E402
from kotor_player2.engine import GameBridge, available_port, engine_set  # noqa: E402
from kotor_player2.profile import ProfileStore  # noqa: E402


def main():
    stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    run = ROOT / 'local/player2-engine-runs' / f'{stamp}-readerlive'
    run.mkdir(parents=True)
    chosen = engine_set(ROOT)
    udp = available_port(socket.SOCK_DGRAM)
    if udp == 27015:
        raise RuntimeError('Refusing the play port.')
    checks, faults = [], []
    detail = dict(run=str(run), engine=chosen['name'], engine_sha256=chosen['sha256'], turns=[])

    def check(name, passed, info=None):
        checks.append(dict(name=name, passed=bool(passed), detail=info))
        print(f"[{'PASS' if passed else 'FAIL'}] {name}: {json.dumps(info, ensure_ascii=False)[:560]}", flush=True)
        return bool(passed)

    # The companion written for an earlier hidden run is reused when there is one: writing a new one is a minute or
    # more on a slow morning and is not what this check is about.
    earlier = sorted((ROOT / 'local/player2-engine-runs').glob('*-quest-hidden'))
    source = next((p / 'profile.json' for p in reversed(earlier) if (p / 'profile.json').exists()), None)
    if source:
        shutil.copy(source, run / 'profile.json')
    profile = ProfileStore(run / 'profile.json')
    bridge = GameBridge(ROOT, profile, host_port=udp, visible=False, host_runtime=run / 'host', guest_runtime=run / 'guest')
    controller = Controller(ROOT, profile, bridge=bridge)
    log_path = profile.path.with_name(profile.path.stem + '.reader-log.jsonl')
    try:
        real = json.loads((ROOT / 'local/player2/profile.json').read_text(encoding='utf-8'))
        profile.configure({'game_client_id': real['game_client_id']})
        if not profile.snapshot()['sheet']:
            controller.submit('create', {})
        began = time.monotonic()
        while time.monotonic() - began < 420:
            controller.tick()
            if not controller.pending and profile.snapshot()['sheet']:
                break
            time.sleep(0.2)
        name = profile.snapshot()['name']
        check('a character was written by Player2', bool(profile.snapshot()['sheet']), dict(name=name))
        bridge.launch_host()
        host = Soft(bridge.host)
        host.cmd('newgame 0 ReaderHost')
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
                advance_dialogue(host)
                tick()
                if done():
                    return round(time.monotonic() - began, 1)
                time.sleep(0.15)
            return None

        def log():
            controller.memory_executor.submit(lambda: None).result(timeout=10)
            return [json.loads(line) for line in log_path.read_text(encoding='utf-8').splitlines()] if log_path.exists() else []

        def say(line, seconds=300):
            """The host player types a line in game chat. Returns (the companion's reply, seconds until it came)."""
            before = len(profile.snapshot()['history'])
            host.cmd('coopsay ' + line)
            took = run_until(lambda: len(profile.snapshot()['history']) >= before + 2 and not controller.pending, seconds)
            history = profile.snapshot()['history']
            reply = history[-1]['content'] if len(history) >= before + 2 else ''
            detail['turns'].append(dict(said=line, reply=reply, seconds=took, panel=controller.snapshot().get('reading')))
            return reply, took

        took = run_until(lambda: profile.snapshot()['introduced'] and not controller.pending, 300)
        check('they are in the game and have introduced themselves', took is not None, dict(seconds=took, error=controller.snapshot()['error']))
        check('nothing is logged for their own introduction', log() == [], len(log()))

        # ---- 1. Told, then asked about in other words.
        told, took_told = say('My sister Liane is waiting for me on Dantooine. She is the reason I joined the fleet.')
        entry = (log() or [{}])[-1]
        check('telling them something: the line was read first, as telling', bool(told) and (entry.get('reading') or {}).get('attempt') == 'tell',
              dict(reply=told, seconds=took_told, read=(entry.get('reading') or {}).get('reading'), read_seconds=entry.get('read_seconds')))
        run_until(lambda: False, 26)   # the meaning index is brought up to date every twenty seconds
        asked, took_asked = say('that family thing I mentioned. who is it I am trying to get back to?')
        entry = (log() or [{}])[-1]
        reading = entry.get('reading') or {}
        check('asked later in other words: the reading says memory is needed', reading.get('needs_memory') is True,
              dict(read=reading.get('reading'), search=reading.get('search'), read_seconds=entry.get('read_seconds')))
        said_ids = [e['id'] for e in controller.record.select(kinds=('said_player',), limit=50) if 'Liane' in e['text']]
        check('the search planned from the reading found what was told', any(i in entry.get('reader_recalled', []) for i in said_ids),
              dict(reader_recalled=entry.get('reader_recalled'), words_recalled=entry.get('words_recalled'), told_entry=said_ids))
        check('and the reply uses it', 'liane' in asked.lower() or 'sister' in asked.lower(), dict(reply=asked, seconds=took_asked))

        # ---- 2. A place the journey never went.
        never, took_never = say('what happened to us on Felucia?')
        entry = (log() or [{}])[-1]
        plan = entry.get('reader_plan') or {}
        check('a place never visited: the reading names it and the record has nothing', plan.get('abstain') and 'Felucia' in (plan.get('unknown') or []),
              dict(unknown=plan.get('unknown'), words_plan_unknown=(entry.get('words_plan') or {}).get('unknown'),
                   words_recalled=entry.get('words_recalled')))
        denial = ("never", "don't", "do not", "haven't", "have not", "not been", "no memory", "no recollection", "didn't",
                  "did not", "wasn't", "weren't", "cannot recall", "can't recall")
        plain_never = never.lower().replace(chr(0x2019), "'")
        check('and the reply does not invent a memory', never and any(w in plain_never for w in denial), dict(reply=never, seconds=took_never))

        # ---- 3. Too little to go on. Reported as it happened: this model often commits to a reading.
        vague, took_vague = say('Do the thing.')
        entry = (log() or [{}])[-1]
        reading = entry.get('reading') or {}
        check('a line with too little to go on still gets an answer', bool(vague),
              dict(reply=vague, read_as=reading.get('clear'), asked_what_was_meant='?' in vague, reading=reading.get('reading'), seconds=took_vague))

        # ---- 4. The switch back to the word rules.
        lines_logged = len(log())
        controller._handle('configure', {'reads_you': 'words'})
        plain, took_plain = say('What did I tell you about my sister?')
        check('with the switch on the word rules, nothing is read first', len(log()) == lines_logged and bool(plain),
              dict(reply=plain, seconds=took_plain, panel=controller.snapshot().get('reading')))
        check('and the word rules still find it', 'liane' in plain.lower() or 'dantooine' in plain.lower(), plain)

        entries = log()
        check('every line read was logged with both plans', len(entries) == 4 and all(e.get('reader_plan') and e.get('words_plan') for e in entries),
              [dict(line=e['line'][:40], read_seconds=e.get('read_seconds')) for e in entries])
        reads = [e['read_seconds'] for e in entries if e.get('read_seconds')]
        detail['cost'] = dict(read_seconds=reads, reply_seconds_with_reader=[took_told, took_asked, took_never, took_vague],
                              reply_seconds_with_words=took_plain)
        check('what it cost', True, detail['cost'])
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
        detail.update(passed=passed, failed=len(checks) - passed, checks=checks)
        (run / 'result.json').write_text(json.dumps(detail, indent=1, ensure_ascii=False), encoding='utf-8')
        print(f'RESULT {passed} passed / {len(checks) - passed} failed -> {run}', flush=True)
    return 0 if all(c['passed'] for c in checks) else 1


if __name__ == '__main__':
    sys.exit(main())
