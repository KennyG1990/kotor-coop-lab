"""Hidden game, Player2 answering: their own quest (quest.py, approved idea 8) followed through the game.

  1. A fresh companion is made and introduced; the hidden answer of their life is written by the controller, as in play.
  2. The player goes to two places on Taris after the first and a fight is staged there, so that their record holds
     places to go back to and an enemy seen to go down.
  3. Staged by the harness: the first piece comes to them, and they are given the thought of going after the rest
     (in play a piece does this by chance, quest.CHANCE). From here everything is the controller's, in the game: the
     choosing call, the notice, what they say of it.
  4. Each lead they chose is then proved by the game, as a player would: going back to a place, setting foot on a
     world, more of an enemy going down. For each: the lead is marked done by the game's own event, the next piece
     goes into their record, the player is told, and what they say is printed.
  5. Every lead done: the quest is done, what it changed in them is asked of the model, and they are asked about it.

  python tools/quest_hidden_check.py [--profile NAME]
"""
import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import socket
import sys
import time
import traceback

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'tools'))
from smoke_reone import advance_dialogue, gameplay  # noqa: E402
from companion_launch_bot_check import Soft  # noqa: E402
from played_session_check import joules  # noqa: E402
from kotor_player2 import quest as quests, thread as threads  # noqa: E402
from kotor_player2.controller import Controller  # noqa: E402
from kotor_player2.engine import GameBridge, available_port  # noqa: E402
from kotor_player2.player2 import Player2Client  # noqa: E402
from kotor_player2.profile import ProfileStore  # noqa: E402
from kotor_player2.record import planet_of  # noqa: E402

FLOOR = 1000
HOSTILE = 1
TARIS = ('tar_m02aa', 'tar_m02ac', 'tar_m03aa')   # the last is where the quest is begun
ENEMY = 'g_sithtroop01'
WORLD_PLACE = dict(Dantooine='danm13', Tatooine='tat_m17aa', Kashyyyk='kas_m22aa', Manaan='manm26aa', Korriban='korr_m33aa')
CHANGED = 'Now that you know, has it changed anything for you?'


def main():
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, 'reconfigure'):
            stream.reconfigure(encoding='utf-8', errors='replace')
    parser = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    parser.add_argument('--profile', default=None, help='a Player2 AI config profile (default: the app\'s own model)')
    args = parser.parse_args()
    stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    out = ROOT / 'local/player2-engine-runs' / f'{stamp}-quest-hidden'
    out.mkdir(parents=True)
    key = json.loads((ROOT / 'local/player2/profile.json').read_text(encoding='utf-8'))['game_client_id']
    checks, spoken, told, calls, faults = [], [], [], [], []
    before = joules()

    def check(name, passed, info=None):
        checks.append(dict(name=name, passed=bool(passed), detail=info))
        print(f"[{'PASS' if passed else 'FAIL'}] {name}: {json.dumps(info, ensure_ascii=False, default=str)[:600]}", flush=True)

    def mind(game_id):
        client = Player2Client(game_id, ai_profile=args.profile)
        real = client._structured

        def traced(messages, name, *rest, **named):
            try:
                got = real(messages, name, *rest, **named)
            except Exception as error:
                calls.append(dict(name=name, error=repr(error)[:200]))
                print(f'[CALL] {name}: refused or failed: {repr(error)[:200]}', flush=True)
                raise
            calls.append(dict(name=name, model=client.last_model))
            print(f'[CALL] {name} on {client.last_model}', flush=True)
            return got
        client._structured = traced
        return client

    udp = available_port(socket.SOCK_DGRAM)
    if udp == 27015:
        raise RuntimeError('Refusing the play port.')
    profile = ProfileStore(out / 'profile.json')
    profile.configure({'game_client_id': key, 'speaks_first': 'sometimes', 'thoughts': False, 'level_ups': 'companion'})
    bridge = GameBridge(ROOT, profile, host_port=udp, visible=False, host_runtime=out / 'host', guest_runtime=out / 'guest')
    controller = Controller(ROOT, profile, bridge=bridge, client_factory=mind)
    real_tell = controller._tell

    def telling(text):
        told.append(text)
        print(f'[TOLD] {text}', flush=True)
        return real_tell(text)
    controller._tell = telling
    host = None
    try:
        controller.submit('create', {'class_name': 'scout', 'gender': 'random'})
        began = time.monotonic()
        while time.monotonic() - began < 420 and not (profile.snapshot()['sheet'] and not controller.pending):
            controller.tick()
            time.sleep(0.2)
        profile.mark_introduced()
        name = profile.snapshot()['name']
        print(f'===== {name} =====', flush=True)
        bridge.launch_host()
        host = Soft(bridge.host)
        host.cmd('newgame 0 QuestCheck')
        gameplay(host)
        controller._handle('mode', 'player2')
        controller._handle('connect', None)
        gameplay(host)
        sent = bridge.guest.cmd

        def listening(command):
            if command.startswith('coopsay '):
                spoken.append(command[8:])
                print(f'[SAID] {command[8:]}', flush=True)
            return sent(command)
        bridge.guest.cmd = listening

        def keep_up():
            host.cmd('selectleader')
            host.cmd('setvitals hp=400')

        def run_until(done, seconds):
            began = time.monotonic()
            while time.monotonic() - began < seconds:
                advance_dialogue(host)
                keep_up()
                try:
                    controller.tick()
                except Exception as error:
                    faults.append(repr(error)[:300])
                if done():
                    return round(time.monotonic() - began, 1)
                time.sleep(0.15)
            return None

        def context():
            return controller.snapshot().get('context') or {}

        def here():
            return host.state('dumpstate 10')

        def quest():
            return profile.snapshot().get('quest')

        def noted():
            return [e['text'] for e in controller._memory().select(kinds=('noted',), newest_first=False)]

        def nearby(radius=80):
            return here() and host.state(f'dumpstate {radius}').get('nearby', [])

        def find(object_id):
            return next((x for x in nearby(200) if x.get('id') == object_id), None)

        def go(place):
            left = here().get('module')
            host.cmd('warp ' + place)
            took = run_until(lambda: here().get('module') not in (None, left) and here().get('screen') == 'in_game'
                             and context().get('module') == here().get('module') and context().get('connected'), 180)
            run_until(lambda: context().get('actions_allowed') and context().get('own') and not controller.pending, 300)
            print(f"[PLACE] {here().get('module')} ({planet_of(here().get('module'))}) after {took}s", flush=True)
            return took

        def fight(template, count):
            before_ids = {x.get('id') for x in nearby()}
            made = []
            for _ in range(count):
                host.cmd('spawncreature ' + template)
                time.sleep(0.8)
                new = [x for x in nearby() if x.get('id') not in before_ids and x.get('type') == 'creature'
                       and not x.get('dead') and x.get('maxhp') and x.get('name') != 'Remains']
                if new:
                    host.cmd('selectobjectbyid ' + str(new[0]['id']))
                    host.cmd('setfaction ' + str(HOSTILE))
                    host.cmd('selectleader')
                    made.append(new[0])
                    before_ids.add(new[0]['id'])
            ids = {m['id'] for m in made}
            run_until(lambda: all((find(i) or {}).get('dead') or not find(i) for i in ids), 80)
            for i in ids:
                if not (find(i) or {}).get('dead'):
                    host.cmd('selectobjectbyid ' + str(i))
                    host.cmd('kill')
                    host.cmd('selectleader')
            run_until(lambda: not context().get('fighting'), 30)
            return [m.get('name') for m in made]

        # ---- 1. their own answer, written as in play
        written = run_until(lambda: profile.snapshot().get('thread'), 240)
        thread = profile.snapshot().get('thread')
        check('the hidden answer is written by the controller in the game', thread,
              dict(seconds=written, about=(thread or {}).get('about'), pieces=len((thread or {}).get('pieces') or [])))
        if not thread:
            raise RuntimeError('no hidden answer was written')

        # ---- 2. places and a fight on Taris
        for place in TARIS:
            if go(place) is None:
                raise RuntimeError('never arrived at ' + place)
        foe_names = fight(ENEMY, 2)
        # The fight goes into their record a little after it ends; the leads are gathered from the record.
        run_until(lambda: controller._memory().select(kinds=('fight',), limit=1), 90)
        print(f'[FIGHT] {foe_names}', flush=True)
        foe_template = {n: ENEMY for n in foe_names if n}

        # ---- 3. staged: the first piece, and the thought of going after the rest
        partner = (context().get('leader') or {}).get('name') or ''
        controller._thread_release('from talk you caught in the Lower City', context(), time.monotonic(), partner)
        controller._quest_offer(context(), time.monotonic())
        offered = (controller.quest_due or [[]])[0]
        for lead in offered:
            print(f"[OFFERED] {lead['id']}: {quests.lead_words(lead)}", flush=True)
        check('the game offers leads from their own record', offered, [l['id'] + ' ' + l['kind'] for l in offered])
        mark = len(spoken)
        began = run_until(lambda: quests.is_open(quest()), 360)
        q = quest()
        check('they choose their quest in the game (the controller asks the model)', q,
              dict(seconds=began, title=(q or {}).get('title'),
                   leads=[(quests.lead_words(l), l.get('why')) for l in (q or {}).get('leads', [])]))
        if not q:
            raise RuntimeError('no quest was begun')
        run_until(lambda: len(spoken) > mark and not controller.pending, 90)
        check('they speak of it unasked', spoken[mark:], spoken[mark:])
        check('the player is told of it', any(q['title'] in t or name in t for t in told[-4:]), told[-4:])

        # ---- 4. each lead proved by the game
        order = sorted(range(len(q['leads'])), key=lambda i: ('place', 'foe', 'world').index(q['leads'][i]['kind']))
        for index in order:
            lead = quest()['leads'][index]
            words = quests.lead_words(lead)
            print(f'\n--- lead: {words}', flush=True)
            found, mark, heard = profile.snapshot()['thread']['found'], len(spoken), len(noted())
            if lead['kind'] == 'place':
                if here().get('module') == lead['module']:
                    go(TARIS[0] if lead['module'] != TARIS[0] else TARIS[1])
                go(lead['module'])
            elif lead['kind'] == 'world':
                go(WORLD_PLACE[lead['planet']])
            else:
                template = foe_template.get(lead['name'])
                if not template:
                    check(f'lead "{words}": an enemy of that name could be made', False, lead['name'])
                    continue
                fight(template, lead['count'] - lead['progress'])
            # A fight goes into their record a while after it ends (seen on gpt-oss-120b: counted only on the next warp).
            run_until(lambda: quest()['leads'][index]['done'], 180)
            run_until(lambda: len(spoken) > mark and not controller.pending, 120)
            now_lead = quest()['leads'][index]
            thread = profile.snapshot()['thread']
            check(f'lead "{words}": the game marks it done', now_lead['done'], now_lead)
            check(f'lead "{words}": the next piece is theirs and in their record',
                  thread['found'] > found and len(noted()) > heard, dict(found=[found, thread['found']], noted=noted()[heard:]))
            check(f'lead "{words}": they say something of it', spoken[mark:], spoken[mark:])

        # ---- 5. the end of it
        run_until(lambda: (quest() or {}).get('changed'), 120)
        q, thread = quest(), profile.snapshot()['thread']
        check('every lead done: the quest is done and all of it is theirs', q['done'] and threads.done(thread),
              dict(done=q['done'], found=thread['found'], of=len(thread['pieces'])))
        check('what it changed in them is kept, quoting no piece whole',
              q.get('changed') and not any(p in q['changed'] for p in thread['pieces']), q.get('changed'))
        run_until(lambda: not controller.pending and not controller.unanswered, 60)
        mark = len(spoken)
        controller._handle('chat', CHANGED)
        run_until(lambda: len(spoken) > mark and not controller.pending and not controller.unanswered, 90)
        print(f'   YOU: {CHANGED}', flush=True)
        check('asked about it, they answer', spoken[mark:], spoken[mark:])
    except Exception as error:  # report, never hide
        traceback.print_exc()
        check('ran without a fault', False, repr(error)[:400])
    finally:
        for pool in ('executor', 'early_executor', 'health_executor', 'life_executor', 'table_executor', 'memory_executor'):
            if getattr(controller, pool, None):
                getattr(controller, pool).shutdown(wait=pool == 'memory_executor', cancel_futures=True)
        try:
            controller.close_memory()
        except Exception:
            pass
        host_proc = bridge.host_proc
        if bridge.host:
            Soft(bridge.host).cmd('quit')
        bridge.close()
        if host_proc:
            try:
                host_proc.wait(timeout=10)
            except Exception:
                host_proc.kill()
    check('no fault in the companion program', not faults, faults[:5])
    after = joules()
    models = sorted({c['model'] for c in calls if c.get('model')})
    report = dict(models=models, profile=args.profile, checks=checks, spoken=spoken, told=told, quest=profile.snapshot().get('quest'),
                  thread=profile.snapshot().get('thread'), joules=dict(before=before, after=after),
                  passed=sum(c['passed'] for c in checks), of=len(checks))
    (out / 'report.json').write_text(json.dumps(report, indent=2, ensure_ascii=False, default=str), encoding='utf-8')
    print(f"\n{report['passed']} of {report['of']} passed on {', '.join(models) or 'no model'}. Joules {before} -> {after}.\n"
          f"Report: {out / 'report.json'}", flush=True)
    return 0 if checks and all(c['passed'] for c in checks) else 1


if __name__ == '__main__':
    if joules() is not None and joules() < FLOOR:
        print('[STOP] below the joule floor', flush=True)
        sys.exit(2)
    sys.exit(main())
