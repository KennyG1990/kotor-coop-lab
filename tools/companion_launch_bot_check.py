"""Bot check of the real companion launch path, end to end.

Runs the same code Play-KotOR-Player2 runs (GameBridge.launch_host, GameBridge.join, the
controller's tick) with whichever engine set is selected, but hidden, on a free UDP port
and in disposable copies, so the play folders, saves and port 27015 are not touched. No
Player2 call is made.

  python tools/companion_launch_bot_check.py
"""
from datetime import datetime, timezone
import json
from pathlib import Path
import re
import socket
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'tools'))
from smoke_reone import advance_dialogue, gameplay  # noqa: E402
from kotor_player2.controller import Controller  # noqa: E402
from kotor_player2.engine import TYPOGRAPHY, GameBridge, available_port, engine_set  # noqa: E402
from kotor_player2.profile import ProfileStore  # noqa: E402


class Soft:
    """The harness helpers expect cmd() to return a reply rather than raise on a refusal."""
    role = 'HostPlayer'

    def __init__(self, channel):
        self.channel = channel

    def cmd(self, command):
        try:
            return self.channel.cmd(command)
        except RuntimeError as error:
            return dict(ok=False, output=[str(error)])

    def state(self, command='netstatus'):
        return self.channel.state(command)


def gui(peer, *tags):
    result = {}
    for line in peer.cmd('guidump ' + ' '.join(tags)).get('output', []):
        match = re.match(r'(\S+) at=\S+ size=\S+ visible=(\d) text="(.*)"$', line)
        if match:
            result[match.group(1)] = dict(visible=match.group(2) == '1', text=match.group(3))
    return result


def main():
    stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    run = ROOT / 'local/player2-engine-runs' / f'{stamp}-launchpath'
    run.mkdir(parents=True)
    chosen = engine_set(ROOT)
    udp = available_port(socket.SOCK_DGRAM)
    if udp == 27015:
        raise RuntimeError('Refusing the play port.')
    checks = []
    detail = dict(run=str(run), engine=chosen['name'], engine_sha256=chosen['sha256'], host_args=chosen['host_args'])

    def check(name, passed, info=None):
        checks.append(dict(name=name, passed=bool(passed), detail=info))
        print(f"[{'PASS' if passed else 'FAIL'}] {name}: {json.dumps(info)[:260]}", flush=True)
        return bool(passed)

    profile = ProfileStore(run / 'profile.json')
    bridge = GameBridge(ROOT, profile, host_port=udp, visible=False,
                        host_runtime=run / 'host', guest_runtime=run / 'guest')
    controller = Controller(ROOT, profile, bridge=bridge)
    live = '--live-persona' in sys.argv[1:]
    try:
        if live:
            # The whole first-meeting flow against the real Player2 app: a random person is written,
            # their body is made to match, and they introduce themselves in game chat.
            real = json.loads((ROOT / 'local/player2/profile.json').read_text(encoding='utf-8'))
            profile.configure({'game_client_id': real['game_client_id']})
            controller.submit('create', {})
            began = time.monotonic()
            while time.monotonic() - began < 120:
                controller.tick()
                if not controller.pending and profile.snapshot()['sheet']:
                    break
                time.sleep(0.2)
            written = profile.snapshot()
            check('a random character was written by Player2', bool(written['sheet']) and not controller.snapshot()['error'],
                  dict(name=written['name'], build=written['build'], seconds=round(time.monotonic() - began, 1),
                       occupation=(written['sheet'] or {}).get('identity', {}).get('occupation'),
                       error=controller.snapshot()['error']))
        bridge.launch_host()
        check('host launched from the selected engine set', bridge.engine['name'] == chosen['name'] and bridge.host is not None,
              dict(engine=bridge.engine['name'], args=bridge.engine['host_args']))
        host = Soft(bridge.host)
        seats_wanted = int(chosen['host_args'][1]) if chosen['host_args'] else 0
        options = host.state().get('options', {})
        check('host runs with the party seats the set asks for', options.get('partySeats', 0) == seats_wanted,
              dict(wanted=seats_wanted, got=options.get('partySeats')))
        host.cmd('newgame 0 LaunchHost')
        gameplay(host)

        message = bridge.join()
        check('companion connects through the launcher code', message.startswith('Companion connected'), message)
        snapshot = profile.snapshot()
        actual = snapshot.get('actual_build') or {}
        sheet_class = (actual.get('character_sheet') or {}).get('LBL_CLASS1', {}).get('text', '')
        check('character was created with the chosen class', sheet_class.lower() == snapshot['build']['class_name'],
              dict(chosen=snapshot['build'], sheet=sheet_class, level=actual.get('level')))

        gameplay(host)
        controller._handle('mode', 'scripted')
        began = time.monotonic()
        while time.monotonic() - began < 10:
            advance_dialogue(host)
            controller.tick()
            time.sleep(0.15)
        state = controller.snapshot()
        check('controller observes and follows without an error', state['connected'] and not state['error'],
              dict(connected=state['connected'], error=state['error'], last_action=state['last_action']))

        status = host.state()
        seats = status.get('partySeats', {})
        hud = gui(host, 'LBL_CHAR1', 'LBL_CHAR2', 'PB_VIT2')
        if seats_wanted:
            check('the companion holds the party seat', seats.get('taken') == 1 and len(seats.get('present', [])) == 1
                  and seats['portraits'][1]['seat'], seats)
            check('its portrait and health bar show in the party row', hud.get('LBL_CHAR2', {}).get('visible')
                  and hud.get('PB_VIT2', {}).get('visible'), hud)
        else:
            check('upstream set: no party portrait for the companion', not hud.get('LBL_CHAR2', {}).get('visible'), hud)
        net = bridge.guest.state()
        check('replication clean on the companion', net.get('unmatched') == 0 and net.get('violations') == 0,
              dict(unmatched=net.get('unmatched'), violations=net.get('violations')))

        if live:
            guest_name = net.get('guest', {}).get('name')
            check('the body in the game carries the written name and class', guest_name == snapshot['name']
                  and sheet_class.lower() == snapshot['build']['class_name'],
                  dict(sheet_name=snapshot['name'], in_game=guest_name, class_name=sheet_class))
            gameplay(host)
            controller._handle('mode', 'player2')
            began = time.monotonic()
            while time.monotonic() - began < 90 and not profile.snapshot()['introduced']:
                advance_dialogue(host)
                controller.tick()
                time.sleep(0.15)
            for _ in range(20):  # let the chat lines reach the host
                controller.tick()
                time.sleep(0.15)
            said = profile.snapshot()['history'][-1]['content'] if profile.snapshot()['history'] else ''
            check('they introduced themselves', profile.snapshot()['introduced'] and bool(said),
                  dict(seconds=round(time.monotonic() - began, 1), said=said, error=controller.snapshot()['error']))
            heard = [line for line in host.cmd('coopchat 30').get('output', []) if line.startswith(snapshot['name'] + ':')]
            check('the introduction arrived in the host player\'s game chat, whole', heard
                  and all(len(line.encode('utf-8')) <= 230 for line in heard)
                  and said.translate(TYPOGRAPHY).split()[0].strip('.,') in ' '.join(heard), heard)

            # Memory: what happens and what is said is recorded, and can be asked about later.
            faults = []

            def tick():
                try:  # as the companion's own loop does: a fault is reported, the loop goes on
                    controller.tick()
                except Exception as error:
                    faults.append(repr(error)[:200])

            def say_and_wait(line, seconds=75):
                """The host player types a line in game chat; wait for the companion's answer."""
                before = len(profile.snapshot()['history'])
                host.cmd('coopsay ' + line)
                began = time.monotonic()
                while time.monotonic() - began < seconds and len(profile.snapshot()['history']) < before + 2:
                    advance_dialogue(host)
                    tick()
                    time.sleep(0.15)
                history = profile.snapshot()['history']
                return history[-1]['content'] if len(history) >= before + 2 else ''

            def travel(module):
                host.cmd('warp ' + module)
                began = time.monotonic()
                while time.monotonic() - began < 90:
                    advance_dialogue(host)
                    tick()
                    state = host.state('dumpstate')
                    if state.get('module') == module and state.get('screen') == 'in_game' and controller.snapshot()['connected']:
                        break
                    time.sleep(0.3)
                for _ in range(25):
                    tick()
                    time.sleep(0.2)

            travel('tar_m02ac')
            told = say_and_wait('My sister Liane is waiting for me on Dantooine. She is the reason I joined the fleet.')
            travel('tar_m02ab')
            for _ in range(150):  # the meaning index is brought up to date every twenty seconds
                tick()
                time.sleep(0.15)
            asked = say_and_wait('What did I tell you about my sister?')
            never = say_and_wait('What did we do together on Korriban?')
            record = controller.record
            arrivals = [e['text'] for e in record.select(kinds=('arrival',), newest_first=False)]
            check('arrivals were written with the game\'s own area names', len(arrivals) >= 3
                  and all(e['planet'] for e in record.select(kinds=('arrival',))), arrivals)
            times = [e['played'] for e in record.select(newest_first=False, limit=500)]
            check('entries carry the campaign\'s played time, in order', times == sorted(times) and times[-1] > 0,
                  dict(first=times[0], last=times[-1], entries=len(times)))
            kept = [e['text'] for e in record.select(kinds=('said_player',), newest_first=False)]
            check('what the player said was kept word for word', any('Liane is waiting for me on Dantooine' in t for t in kept), kept)
            indexed = record.db.execute('SELECT COUNT(*) FROM vectors').fetchone()[0]
            check('memories were indexed by meaning with Player2', indexed > 0, dict(indexed=indexed, of=record.count()))
            check('asked later, they recall what they were told', told and ('liane' in asked.lower() or 'dantooine' in asked.lower()),
                  dict(reply_when_told=told, reply_when_asked=asked))
            denial = ("never", "don't", "do not", "haven't", "have not", "not been", "no memory", "didn't", "did not", "wasn't")
            check('asked about a place never visited, they do not invent a memory', never and any(w in never.lower() for w in denial), never)
            check('the companion kept running through all of it', not controller.snapshot()['error'],
                  dict(error=controller.snapshot()['error'], faults=faults[:3], memory=controller.snapshot()['memory']))
    except Exception as error:  # report, never hide
        check('run completed without a harness error', False, repr(error)[:600])
    finally:
        controller.executor.shutdown(wait=False, cancel_futures=True)
        controller.health_executor.shutdown(wait=False, cancel_futures=True)
        controller.memory_executor.shutdown(wait=True, cancel_futures=True)
        controller.close_memory()
        host_proc = bridge.host_proc
        if bridge.host:
            Soft(bridge.host).cmd('quit')  # play leaves the visible host running; a test host is ours to stop
        bridge.close()
        if host_proc:
            try:
                host_proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                host_proc.terminate()
        passed = sum(1 for c in checks if c['passed'])
        detail.update(passed=passed, failed=len(checks) - passed, checks=checks)
        (run / 'result.json').write_text(json.dumps(detail, indent=1))
        print(f'RESULT {passed} passed / {len(checks) - passed} failed -> {run}', flush=True)
    return 0 if all(c['passed'] for c in checks) else 1


if __name__ == '__main__':
    sys.exit(main())
