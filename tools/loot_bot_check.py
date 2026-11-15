"""Bot check: what the companion opens goes to the player, and the player hands them a thing in the game.

Runs the same code Play-KotOR-Companion runs (GameBridge, the controller's tick), hidden, on a free UDP port and in
disposable copies. The companion's words come from a script here, so no Player2 call is made: what is under test is
the game's own answer (the engine fork's takefrom) and the conversation screen.

  1. asked to open a container, they open it; what the game held in it is in the player's inventory, the container
     is empty, they are told exactly what was there, it is in their record, and the player is shown it
  2. opened again, it is told as empty, and nothing is invented
  3. the game refuses a container nobody has opened, one that is not a container, and a guest's own call
  4. the conversation screen offers to give them something; the player's pack is listed; a thing chosen is in their
     bag and out of the player's
  5. where the player chooses what they wear, a thing handed over is put on

  python tools/loot_bot_check.py [--engine-dir <folder holding host/ and join/ of a build not yet staged>]
"""
import argparse
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import socket
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'tools'))
sys.path.insert(0, str(ROOT / 'tests'))
from smoke_reone import gameplay  # noqa: E402
from companion_launch_bot_check import Soft  # noqa: E402
from test_character_sheet import sheet  # noqa: E402
from kotor_player2 import engine as engines  # noqa: E402
from kotor_player2 import loot, talk  # noqa: E402
from kotor_player2.controller import Controller  # noqa: E402
from kotor_player2.engine import GameBridge, available_port, engine_set  # noqa: E402
from kotor_player2.profile import ProfileStore  # noqa: E402

GAME_ID = '12345678-1234-4234-8234-123456789abc'   # not a real game: the scripted mind below never calls Player2
MEDPAC, PISTOL, BLADE = 'g_i_medeqpmnt01', 'g_w_blstrpstl001', 'g_w_shortswrd01'
OPEN_IT = 'Open that container and tell me what is in it.'


class Scripted:
    """Stands in for Player2. Asked to open the container, it means to use the nearest one; told what happened, it
    only repeats what it was told, so that what reached it can be read."""
    asked, target = [], None

    def __init__(self, game_id):
        pass

    def decide(self, profile, message, context, memory=None, talk=False):
        Scripted.asked.append(message)
        intent = dict(kind='keep', target_id=None, skill=None)
        if message == OPEN_IT:
            box = next((x for x in context.get('nearby', []) if x.get('id') == Scripted.target), None)
            if box:
                intent = dict(kind='interact', target_id=box['id'], skill=None)
        decision = dict(reply='Heard: ' + message[:150], intent=intent, build=None, remember=[])
        if talk:
            decision['options'] = []
        return decision

    def choose_gear(self, profile, gear_now, recent=(), asked=(), own=None):
        return dict(changes=[], why='')


def use_build(folder):
    """Run a build that is not staged for play: host/ and join/ under the folder, as play/fork holds them."""
    folder = Path(folder).resolve()
    sha = hashlib.file_digest((folder / 'host/engine.exe').open('rb'), 'sha256').hexdigest()
    chosen = dict(engine_set(ROOT), name='build under test', host=folder / 'host', join=folder / 'join', sha256=sha)
    engines.engine_set = lambda root: dict(chosen)
    return chosen


def main():
    parser = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    parser.add_argument('--engine-dir', default=None)
    args = parser.parse_args()
    stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    run = ROOT / 'local/player2-engine-runs' / f'{stamp}-loot'
    run.mkdir(parents=True)
    chosen = use_build(args.engine_dir) if args.engine_dir else engine_set(ROOT)
    udp = available_port(socket.SOCK_DGRAM)
    if udp == 27015:
        raise RuntimeError('Refusing the play port.')
    checks, faults, shown = [], [], []
    detail = dict(run=str(run), engine=chosen['name'], engine_sha256=chosen['sha256'])

    def check(name, passed, info=None):
        checks.append(dict(name=name, passed=bool(passed), detail=info))
        print(f"[{'PASS' if passed else 'FAIL'}] {name}: {json.dumps(info, ensure_ascii=False)[:520]}", flush=True)
        return bool(passed)

    profile = ProfileStore(run / 'profile.json')
    profile.configure({'game_client_id': GAME_ID, 'long_memory': 'keyword', 'reads_you': 'words'})
    profile.set_sheet(sheet())
    profile.mark_introduced()
    bridge = GameBridge(ROOT, profile, host_port=udp, visible=False, host_runtime=run / 'host', guest_runtime=run / 'guest')
    hint = bridge.hint
    bridge.hint = lambda text, seconds=14: (shown.append(text), hint(text, seconds))[1]
    controller = Controller(ROOT, profile, bridge=bridge, client_factory=Scripted)
    try:
        name = profile.snapshot()['name']
        bridge.launch_host()
        host = Soft(bridge.host)
        host.cmd('newgame 0 LootHost')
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

        def things(kind='placeable'):
            return [x for x in host.state('dumpstate 200').get('nearby', []) if x.get('type') == kind]

        def pack():
            return host.state('coopbag')

        def count(tpl):
            return sum(i.get('stack', 1) for i in pack() if i['tpl'].lower() == tpl)

        def noted():
            return [e['text'] for e in controller._memory().select(kinds=('noted',), newest_first=False)]

        run_until(lambda: controller.snapshot()['connected'] and seat().get('talkable'), 40)
        gameplay(host)
        boxes = [x for x in things() if x.get('hasInventory') and not x.get('locked')]
        check('there is a container to open here', bool(boxes), [dict(tag=x.get('tag'), name=x.get('name'), items=x.get('itemCount'), open=x.get('open')) for x in things()][:8])
        box = boxes[0]
        Scripted.target = box['id']

        # ---- 3 (first part). Nobody has opened it yet.
        reply = host.cmd(f"takefrom {box['id']}")
        check('the game gives nothing from a container nobody has opened', not reply.get('ok') and 'has not been opened' in ' '.join(reply.get('output', [])), reply.get('output'))
        door = next(iter(things('door')), None)
        if door:
            reply = host.cmd(f"takefrom {door['id']}")
            check('and nothing from what is not a container', not reply.get('ok') and 'not a container' in ' '.join(reply.get('output', [])), reply.get('output'))
        reply = Soft(bridge.guest).cmd(f"takefrom {box['id']}")
        check('and a guest cannot take for the player', not reply.get('ok'), reply.get('output'))

        # ---- 1. Asked to open it. Two things of the player's are put in it first, so that what it holds is known.
        for tpl in (MEDPAC, MEDPAC, BLADE):
            host.cmd('additem ' + tpl)
        time.sleep(0.5)
        put = [host.cmd(f"containergive {tpl} {box['tag']}") for tpl in (MEDPAC, BLADE)]
        before = dict(medpac=count(MEDPAC), blade=count(BLADE), held=next((x.get('itemCount') for x in things() if x['id'] == box['id']), None))
        check('the container holds things and the player does not yet have them', before['held'] and before['held'] >= 2 and before['blade'] == 0,
              dict(before, put=[p.get('output') for p in put]))
        seen = run_until(lambda: any(x.get('id') == box['id'] for x in controller.snapshot().get('context', {}).get('nearby', [])), 60)
        check('they are in the room and can see it', seen is not None, dict(seconds=seen))
        controller._handle('chat', OPEN_IT)
        took = run_until(lambda: any('In it, by the game' in text for text in noted()), 60)
        record = next((text for text in noted() if 'In it, by the game' in text), None)
        check('they opened it and the game said what was in it', took is not None, dict(seconds=took, record=record, last=controller.snapshot()['last_action'],
                                                                                    attempt=getattr(bridge, 'last_attempt', None), faults=faults[:2]))
        after = dict(medpac=count(MEDPAC), blade=count(BLADE), held=next((x.get('itemCount') for x in things() if x['id'] == box['id']), None))
        check('what was in it is in the player\'s inventory, and the container is empty',
              after['blade'] >= 1 and after['medpac'] > before['medpac'] and after['held'] == 0, dict(before=before, after=after))
        check('their record names what the game gave, and where it went', bool(record) and 'Medpac' in record and "'s pack." in record, record)
        run_until(lambda: any(m.startswith('[What happened') and 'In it, by the game' in m for m in Scripted.asked), 30)
        told = next((m for m in Scripted.asked if m.startswith('[What happened') and 'In it, by the game' in m), None)
        check('they are told the same, as what happened and not as a new command', bool(told) and 'Medpac' in told, told)
        run_until(lambda: any('Now in your inventory' in text for text in shown), 40)
        check('the player is shown what reached them, on the game\'s own notice bar', any('Now in your inventory' in text for text in shown), shown[-3:])
        check('their own view of the container is closed', not next((c.get('viewing') for c in host.state().get('clients', []) if c.get('name') == name), 0),
              [dict(name=c.get('name'), viewing=c.get('viewing')) for c in host.state().get('clients', [])])

        # ---- 2. Opened again: empty, and told as empty.
        said = len(noted())
        controller._handle('chat', OPEN_IT)
        run_until(lambda: any('There was nothing in it.' in text for text in noted()[said:]), 60)
        check('opened again, it is told as empty', any('There was nothing in it.' in text for text in noted()[said:]), noted()[said:])

        # ---- 4. Handing them something on the conversation screen.
        def labels():
            return [r['text'] for r in (host.state('dumpstate').get('conversation') or {}).get('replies', [])]

        def pick(label_start):
            """Click the row that starts so, going on through further screens of the pack when it is not on this one."""
            for _ in range(6):
                run_until(lambda: labels() and all(labels()), 20)
                rows = labels()
                row = next((i for i, text in enumerate(rows) if text.startswith(label_start)), None)
                if row is not None:
                    return host.cmd(f'pickreply {row}')
                more = next((i for i, text in enumerate(rows) if text == talk.GIVE_MORE), None)
                if more is None:
                    break
                shown = list(rows)
                host.cmd(f'pickreply {more}')
                run_until(lambda: labels() and all(labels()) and labels() != shown, 20)   # the next screen, its rows drawn
            raise RuntimeError(f'no row starting {label_start!r} in {labels()}')

        def line():
            return (host.state('dumpstate').get('conversation') or {}).get('text', '')

        def carried():
            return {i['tpl'].lower(): i for i in (bridge.gear() or {}).get('bag', [])}

        host.cmd('additem ' + PISTOL)
        pistols_before = None
        run_until(lambda: any(i['tpl'].lower() == PISTOL for i in controller.snapshot().get('host_items') or []), 20)
        body = seat()['id']
        host.cmd(f'click {body} now')
        run_until(lambda: talk.GIVE in labels(), 30)
        check('the conversation offers to give them something', talk.GIVE in labels(), labels())
        pick(talk.GIVE)
        run_until(lambda: line() == f'(What do you hand {name}?)' and bool(labels()), 20)
        rows = labels()
        check('the player\'s pack is listed on the game\'s own screen, by name', line() == f'(What do you hand {name}?)' and any(r.startswith('Blaster Pistol') for r in rows)
              and rows[-2:] == [talk.BACK, talk.LEAVE], dict(line=line(), rows=rows))
        time.sleep(1.5)
        host.cmd('capture give-list.tga')            # a frame of the pack on the game's own screen, for a person to look at
        pistols_before = count(PISTOL)
        pick('Blaster Pistol')
        run_until(lambda: PISTOL in carried() and line().startswith('(You handed'), 25)
        check('one thing chosen is in their bag, and one fewer in the player\'s', PISTOL in carried() and count(PISTOL) == (pistols_before or 1) - 1,
              dict(theirs=sorted(carried()), players_before=pistols_before, players_after=count(PISTOL), line=line()))
        check('the screen says so, and offers the pack again', line() == f'(You handed {name} Blaster Pistol. Anything else?)', dict(line=line(), rows=labels()))
        check('it is in their record', any('handed ' + name + ' Blaster Pistol' in text for text in noted()), noted()[-3:])
        worn = lambda: {str(s['slot']): s['item']['tpl'] for s in (bridge.gear() or {}).get('slots', []) if s.get('item')}  # noqa: E731
        check('left to themselves, they are not made to put it on', PISTOL not in [str(v).lower() for v in worn().values()], worn())

        # ---- 5. Where the player chooses what they wear, handing a thing over is choosing it.
        profile.configure({'equipment': 'player'})
        pick('Short Sword')
        run_until(lambda: line().startswith('(You handed ' + name + ' Short Sword'), 25)
        check('where the player chooses what they wear, the screen says a thing handed over will be put on',
              line() == f'(You handed {name} Short Sword. They will put it on. Anything else?)', line())
        pick(talk.BACK)
        run_until(lambda: talk.GIVE in labels(), 20)
        time.sleep(1.5)
        host.cmd('capture talk-rows.tga')
        pick(talk.HOW_WE_WORK)
        run_until(lambda: any(r.startswith('In a fight') for r in labels()), 20)
        time.sleep(1.5)
        host.cmd('capture settings.tga')
        pick(talk.BACK)
        run_until(lambda: talk.GIVE in labels(), 20)
        check('back returns to the conversation', talk.GIVE in labels(), dict(line=line(), rows=labels()))
        pick(talk.LEAVE)
        run_until(lambda: host.state('dumpstate').get('screen') == 'in_game', 20)
        check('leaving ends it', host.state('dumpstate').get('screen') == 'in_game', host.state('dumpstate').get('screen'))
        run_until(lambda: BLADE in [str(v).lower() for v in worn().values()], 25)
        check('and once the conversation is over, it is on them', BLADE in [str(v).lower() for v in worn().values()],
              dict(worn=worn(), last=controller.snapshot()['last_action']))
        net = bridge.guest.state()
        check('replication clean on the companion', net.get('unmatched') == 0 and net.get('violations') == 0,
              dict(unmatched=net.get('unmatched'), violations=net.get('violations')))
        check('the companion program ran through all of it without a fault', not controller.snapshot()['error'] and not faults,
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
        detail.update(passed=passed, failed=len(checks) - passed, checks=checks, asked=Scripted.asked, shown=shown, loot_rule=loot.RULE)
        (run / 'result.json').write_text(json.dumps(detail, indent=1, ensure_ascii=False), encoding='utf-8')
        print(f'RESULT {passed} passed / {len(checks) - passed} failed -> {run}', flush=True)
    return 0 if all(c['passed'] for c in checks) else 1


if __name__ == '__main__':
    sys.exit(main())
