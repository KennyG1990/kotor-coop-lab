"""Bot check, in hidden games, with no Player2 call: what they have set their heart on, end to end (goal.py).

Each kind of goal is played in a hidden game of its own, on a free UDP port, in disposable copies, from the start of
the Endar Spire. A companion joins. Chance is fixed so that the goal is the one under test; a scripted mind gives the
reason and the line they say when it is done. Everything else is the game's:

  reach   Code gives them "reach Tatooine". The game is moved to Taris with its own test command: nothing must be
          done. It is then moved to Tatooine: the goal must be met by the game's own report of where they are, they
          must owe their partner for it, the player must be told on the game's notice bar, and they must speak of
          it once.
  stand   Code gives them "five fights beside you, neither falling". Fights are staged, one enemy each (a Sith
          soldier of the area, spawned and turned hostile). In the first the companion's character is ended with the
          game's own command: it must not be counted. In the rest both are kept on their feet. Each fight they were there
          for must be counted from the witness's own account and told on the notice bar; the fifth must finish it,
          earn trust with its cause, and they must speak of it once. (The first room's lesson keeps starting, and
          while it plays the game takes their body out of the world: a fight fought meanwhile is not theirs, is not
          counted, and is reported as such.)

  python tools/goal_bot_check.py [reach|stand]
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
sys.path.insert(0, str(ROOT / 'tests'))
from smoke_reone import advance_dialogue, gameplay  # noqa: E402
from companion_launch_bot_check import Soft  # noqa: E402
from test_character_sheet import sheet as persona  # noqa: E402
from kotor_player2 import goal as goals  # noqa: E402
from kotor_player2.controller import GOAL_OWED, GOAL_TRUST, Controller  # noqa: E402
from kotor_player2.engine import GameBridge, available_port, engine_set  # noqa: E402
from kotor_player2.profile import ProfileStore, debt  # noqa: E402
from kotor_player2.record import planet_of  # noqa: E402

GAME_ID = '12345678-1234-4234-8234-123456789abc'   # for the scripted mind: never sent anywhere
ENEMIES = ('n_sithsoldier001', 'n_sithsoldier002', 'end_bridgesith1')   # creature templates of the first area
HOSTILE = 1                                         # the game's first hostile faction
ELSEWHERE, THERE = 'tar_m02aa', 'tat_m17aa'         # Taris, then Tatooine: the game's own module names
WHY = dict(reach='My brother talked of the dunes his whole last leave. I want to see what he saw.',
           stand='Everyone I have fought beside went down while I was still standing. Not this time.')
SAID = 'That is the thing I wanted, then. I did not think I would get it.'
PICKS = dict(reach=('reach', 'Tatooine'), stand=('stand', 5))


class Picks:
    """Stands in for chance: gives the prepared picks in turn, and keeps what each was chosen from."""
    def __init__(self, *picks):
        self.picks, self.offered = list(picks), []

    def choice(self, options):
        self.offered.append(list(options))
        return self.picks.pop(0)


class Dreamer:
    """Stands in for Player2: a word and no action to anything said, the reason for the goal code chose, and one
    line when it is done."""
    last_model = 'scripted (no model)'
    asked, spoken = [], []

    def __init__(self, game_id):
        pass

    def health(self):
        return 'scripted'

    def embed(self, texts):
        return [[1.0] + [0.0] * 255 for _ in texts]

    def decide(self, profile, message, context, memory=None, talk=False):
        return dict(reply='Right.', intent=dict(kind='keep', target_id=None, skill=None), then=[], task=None, build=None, remember=[])

    def state_goal(self, profile, chosen):
        Dreamer.asked.append(dict(chosen))
        return WHY[chosen['kind']]

    def speak_first(self, profile, occasion, recent=(), partner=''):
        Dreamer.spoken.append(occasion)
        return SAID


def play(kind, stamp):
    run = ROOT / 'local/player2-engine-runs' / f'{stamp}-goal-{kind}-bot'
    run.mkdir(parents=True)
    checks, faults, notes, shown = [], [], [], []
    detail = dict(run=str(run), kind=kind, measured=notes, shown=shown)
    Dreamer.asked, Dreamer.spoken = [], []

    def check(name, passed, info=None):
        checks.append(dict(name=name, passed=bool(passed), detail=info))
        print(f"[{'PASS' if passed else 'FAIL'}] {name}: {json.dumps(info, ensure_ascii=False)[:900]}", flush=True)
        return bool(passed)

    def note(text, info=None):
        notes.append(dict(what=text, detail=info))
        print(f'[MEASURED] {text}: {json.dumps(info, ensure_ascii=False)[:900]}', flush=True)

    controller = bridge = None
    try:
        chosen = engine_set(ROOT)
        detail.update(engine=chosen['name'], engine_sha256=chosen['sha256'])
        udp = available_port(socket.SOCK_DGRAM)
        if udp == 27015:
            raise RuntimeError('Refusing the play port.')
        profile = ProfileStore(run / 'profile.json')
        profile.configure({'game_client_id': GAME_ID})
        profile.set_sheet(persona())
        profile.mark_introduced()
        profile.set_nature(dict(temperament='steady', why=''))
        name = profile.snapshot()['name']
        bridge = GameBridge(ROOT, profile, host_port=udp, visible=False, host_runtime=run / 'host', guest_runtime=run / 'guest')
        controller = Controller(ROOT, profile, bridge=bridge, client_factory=Dreamer)
        controller.chance = lambda: 0.99                     # they take no other opening to speak during this check
        controller.last_life = float('inf')                  # and their life is not written during it
        controller.goal_rng = rng = Picks(*PICKS[kind])
        real_hint = bridge.hint

        def hinted(text, seconds=14):
            went = real_hint(text, seconds)
            shown.append(dict(text=text, on_the_bar=bool(went), at=round(time.monotonic(), 1)))
            return went
        bridge.hint = hinted
        bridge.launch_host()
        host = Soft(bridge.host)
        host.cmd('newgame 0 GoalHost')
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
            start = time.monotonic()
            while time.monotonic() - start < seconds:
                advance_dialogue(host)
                tick()
                if done():
                    return round(time.monotonic() - start, 1)
                time.sleep(0.15)
            return None

        def context():
            return controller.snapshot()['context']

        def goal():
            return profile.snapshot().get('goal')

        def told(text):
            return [line for line in shown if line['text'] == text and line['on_the_bar']]

        def frame(label):
            """The player's screen as it is now, kept as a picture beside the report."""
            host.cmd(f'capture goal_{label}.tga')
            time.sleep(1.2)
            found = list(run.rglob(f'goal_{label}.tga'))
            if not found:
                return None
            try:
                from PIL import Image
                Image.open(found[0]).save(run / f'goal_{label}.png')
                return str(run / f'goal_{label}.png')
            except Exception:
                return str(found[0])

        run_until(lambda: context().get('connected') and bool(context().get('nearby')), 150)
        leader = (context().get('leader') or {}).get('name')

        waited = run_until(lambda: bool(goal()), 60)
        given = goal() or {}
        want = dict(kind=PICKS[kind][0], place=PICKS[kind][1] if kind == 'reach' else None, count=PICKS[kind][1] if kind == 'stand' else None)
        check('code chose it from what the game can offer here, and they were asked once why',
              Dreamer.asked == [want] and given.get('why') == WHY[kind] and not given.get('done')
              and rng.offered[0] == list(goals.KINDS) and rng.offered[1] == list(goals.REACH_PLACES if kind == 'reach' else goals.STAND_COUNTS),
              dict(waited=waited, goal=given, offered=rng.offered, standing_on=planet_of(context().get('module'))))
        waited = run_until(lambda: bool(told(goals.given_notice(name, given))) if given else False, 40)
        check('the player was told of it on the game\'s notice bar', waited is not None, dict(waited=waited, shown=[s['text'] for s in shown]))
        if given:
            time.sleep(1.0)
            note('the notice as the game drew it', frame('given'))

        if kind == 'reach' and given:
            host.cmd('warp ' + ELSEWHERE)
            gameplay(host)
            moved = run_until(lambda: context().get('connected') and context().get('module') == ELSEWHERE, 120)
            run_until(lambda: False, 6)
            check('brought to another world, nothing was done: Taris is not Tatooine',
                  moved is not None and not goal()['done'] and not Dreamer.spoken,
                  dict(moved_after=moved, module=context().get('module'), connected=context().get('connected'), goal=goal()))
            host.cmd('warp ' + THERE)
            gameplay(host)
            moved = run_until(lambda: context().get('connected') and context().get('module') == THERE, 120)
            done = run_until(lambda: goal()['done'], 30)
            arrivals = [e['text'] for e in controller._memory().select(kinds=('arrival',), newest_first=False)]
            check('brought to Tatooine, it was met, by the game\'s own report of where they stand',
                  moved is not None and done is not None,
                  dict(moved_after=moved, done_after=done, module=context().get('module'), arrivals=arrivals, goal=goal()))
            owed = debt(profile.snapshot()['bond'])
            check('they owe their partner for it, with its cause',
                  owed['balance'] == GOAL_OWED and owed['to_partner'] == [goals.done_cause(goal())], owed)
        elif given:
            def seen(object_id):
                state = host.state('dumpstate 80')
                return next((x for x in state.get('nearby', []) + state.get('party', []) if x.get('id') == object_id), None)

            def end(object_id):
                host.cmd('selectobjectbyid ' + str(object_id))
                host.cmd('kill')
                host.cmd('selectleader')

            def enemy():
                before = {x.get('id') for x in host.state('dumpstate 80').get('nearby', [])}
                for template in ENEMIES:
                    host.cmd('spawncreature ' + template)
                    time.sleep(0.8)
                    made = [x for x in host.state('dumpstate 80').get('nearby', [])
                            if x.get('id') not in before and x.get('type') == 'creature' and not x.get('dead')]
                    for blank in (x for x in made if not x.get('maxhp')):   # a template the game does not have gives an empty creature
                        end(blank['id'])
                        before.add(blank['id'])
                    new = [x for x in made if x.get('maxhp')]
                    if new:
                        host.cmd('selectobjectbyid ' + str(new[0]['id']))
                        host.cmd('setfaction ' + str(HOSTILE))
                        host.cmd('selectleader')
                        return new[0]['id']
                raise RuntimeError('No enemy could be made from ' + ', '.join(ENEMIES))

            def fight(seconds=60, fall=False):
                """One fight against one enemy. Both of them are kept on their feet; an enemy still standing at the
                end of the time is ended by the test, and that is said. fall: the companion is not kept on their
                feet: once the game shows the fight as theirs, their character is ended with the game's own command."""
                run_until(lambda: context().get('connected') and context().get('actions_allowed') and not controller.pending
                          and not context().get('fighting') and not host.state('dumpstate').get('conversation'), 120)
                enemy_id, began, by_test, away, felled = enemy(), time.monotonic(), True, [], False
                while time.monotonic() - began < seconds:
                    advance_dialogue(host)
                    if not context().get('connected'):
                        away.append((host.state('dumpstate').get('conversation') or {}).get('dialog') or 'no conversation on screen')
                    own = (context().get('own') or {}).get('id')
                    if own and fall and not felled and context().get('fighting'):
                        host.cmd('selectobjectbyid ' + str(own))
                        host.cmd('kill')
                        felled = True
                        for _ in range(8):                   # the fight is left on long enough for it to be seen
                            host.cmd('selectleader')
                            host.cmd('setvitals hp=400')
                            tick()
                            time.sleep(0.3)
                    elif own and not fall:
                        host.cmd('selectobjectbyid ' + str(own))
                        host.cmd('setvitals hp=400')         # the game allows no more than full health: full health it is
                    host.cmd('selectleader')
                    host.cmd('setvitals hp=400')
                    tick()
                    target = seen(enemy_id)
                    if target is None or target.get('dead') or (isinstance(target.get('hp'), (int, float)) and target['hp'] <= 0):
                        by_test = False
                        break
                    time.sleep(0.2)
                if by_test:
                    end(enemy_id)
                return dict(lasted=round(time.monotonic() - began, 1), ended_by_the_test=by_test, there_throughout=not away,
                            body_out_of_the_world_during=sorted(set(away)), felled=felled)

            def record():
                return [dict(text=e['text'], facts=e['source']) for e in controller._memory().select(kinds=('fight',), newest_first=False)]

            # First, a fight they go down in. It must not be counted.
            fallen = fight(fall=True)
            run_until(lambda: bool(record()), 30)
            run_until(lambda: False, 4)
            lost = record()
            check('a fight they went down in was not counted, and it was written with their own name',
                  fallen['felled'] and goal()['progress'] == 0 and len(lost) == 1 and lost[0]['facts'].get('fell') == [name],
                  dict(fight=fallen, record=lost, progress=goal()['progress']))
            back = run_until(lambda: context().get('connected') and ((context().get('own') or {}).get('hp') or 0) > 0, 90)
            note('they were on their feet again after', dict(seconds=back, own=context().get('own')))

            rows = []
            while goal()['progress'] < given['count'] and not goal()['done'] and len(rows) < 16:
                stood, fought = goal()['progress'], fight()
                counted = run_until(lambda: goal()['progress'] > stood or goal()['done'], 20)
                rows.append(dict(fight=len(rows) + 1, **fought, counted_after=counted, progress=goal()['progress']))
                print(f'  [fight {len(rows)}] {json.dumps(rows[-1])}', flush=True)
            fights = record()[len(lost):]
            missed = [row for row in rows if row['counted_after'] is None]
            check('every fight they were there for was counted, from the witness\'s own account of it',
                  goal()['progress'] == given['count'] and not [row for row in missed if row['there_throughout']],
                  dict(staged=len(rows), counted=goal()['progress'], not_counted=missed, fights=rows))
            if missed:
                note('fights not counted, each fought while the game had their body out of the world', missed)
            told_right = [f for f in fights if f['facts'].get('enemies') == 1 and f['facts'].get('defeated') == 1 and 'Remains' not in f['text']]
            check('each was written down as it was: one Sith soldier, beaten, and nobody of theirs fallen',
                  len(fights) == goal()['progress'] and len(told_right) == len(fights) and not any(f['facts'].get('fell') for f in fights),
                  fights[-given['count']:])
            run_until(lambda: len([s for s in shown if 'fights come through beside you' in s['text']]) >= given['count'] - 1, 60)
            counts = [s['text'] for s in shown if 'fights come through beside you' in s['text']]
            check('the player was told the count on the notice bar as it rose, and the last was told as done instead',
                  counts == [goals.progress_notice(name, dict(given, progress=n)) for n in range(1, given['count'])], counts)
            done = run_until(lambda: goal()['done'], 20)
            bond = profile.snapshot()['bond']
            earned = [m for m in bond['moves'] if m['cause'] == goals.done_cause(goal())]
            check('the last of them finished it and earned trust, with its cause',
                  done is not None and len(earned) == 1 and earned[0]['now'] - earned[0]['was'] == GOAL_TRUST,
                  dict(goal=goal(), earned=earned, trust=bond['trust']))

        if given and goal()['done']:
            waited = run_until(lambda: bool(told(goals.done_notice(name, goal()))), 60)
            check('the player was told on the notice bar that it is done', waited is not None,
                  dict(waited=waited, shown=[s['text'] for s in shown]))
            time.sleep(1.0)
            note('the notice as the game drew it', frame('done'))
            waited = run_until(lambda: bool(Dreamer.spoken) and not controller.pending, 60)
            run_until(lambda: False, 3)
            history = profile.snapshot()['history']
            check('they were given the opening to speak of it, once, and what they said was said and kept',
                  len(Dreamer.spoken) == 1 and bool(history) and history[-1]['content'] == SAID
                  and (goal().get('place') or 'side by side') in Dreamer.spoken[0] and (leader or '') in Dreamer.spoken[0],
                  dict(waited=waited, opening=Dreamer.spoken[:2], said=history[-1:] if history else None, partner=leader))
            noted = [e['text'] for e in controller._memory().select(kinds=('noted',), newest_first=False)]
            check('it is in their record of the journey', goals.done_record(goal(), name, leader or 'their partner') in noted, noted[-3:])
            run_until(lambda: False, 8)
            note('the screen some seconds later', frame('later'))
            check('it stays done, once: nothing more moved or was said',
                  len(Dreamer.spoken) == 1 and len(told(goals.done_notice(name, goal()))) == 1,
                  dict(spoken=len(Dreamer.spoken), shown=[s['text'] for s in shown]))
        check('the companion kept running through all of it', not faults and not controller.snapshot()['error'],
              dict(error=controller.snapshot()['error'], faults=faults[:3]))
    except Exception as error:  # report, never hide
        check('run completed without a harness error', False, repr(error)[:600])
    finally:
        if controller is not None:
            try:
                controller._handle('mode', 'off')
            except Exception:
                pass
        if bridge is not None:
            host_proc = bridge.host_proc
            if bridge.host:
                try:
                    Soft(bridge.host).cmd('quit')  # a test host is ours to stop
                except Exception:
                    pass
            bridge.close()
            if host_proc:
                try:
                    host_proc.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    host_proc.terminate()
        if controller is not None:
            for pool in (controller.executor, controller.early_executor, controller.health_executor, controller.memory_executor,
                         controller.life_executor):
                pool.shutdown(wait=False, cancel_futures=True)
            controller.close_memory()
        detail.update(checks=checks, faults=faults, passed=sum(c['passed'] for c in checks), of=len(checks))
        (run / 'report.json').write_text(json.dumps(detail, indent=2, ensure_ascii=False), encoding='utf-8')
        print(f"\n[{kind}] {detail['passed']} of {detail['of']} passed. No model was called. Faults: {len(faults)} {faults[:4]}\n"
              f"Report: {run / 'report.json'}\n", flush=True)
    return checks


def main():
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8', errors='replace')
    kinds = [k for k in sys.argv[1:] if k in PICKS] or list(PICKS)
    stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    checks = [c for kind in kinds for c in play(kind, stamp)]
    print(f"{sum(c['passed'] for c in checks)} of {len(checks)} passed in all.", flush=True)
    return 0 if checks and all(c['passed'] for c in checks) else 1


if __name__ == '__main__':
    sys.exit(main())
