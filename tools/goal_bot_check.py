"""Bot check, in hidden games, with no Player2 call: wants born from play and counted by the game (goal.py).

Each run is a hidden game of its own, on a free UDP port, in disposable copies, from the start of the Endar Spire. A
companion joins. Chance is fixed (every roll passes, and of the kinds on offer the one under test is taken); a scripted
mind gives the reason and the line they say when a want is met. Everything else is the game's.

  fights  Nothing is handed out at the start. A fight is staged (a Sith soldier of the area, spawned and turned
          hostile): a want must be born of it, filled in from it ("see six more Sith Soldiers go down"), and they must
          be asked why with the fight as it was written down. More fights are staged, three soldiers each: each
          soldier beaten in a fight of theirs must be counted, by name, and told on the notice bar; the sixth must
          finish it, earn trust with its cause, and they must speak of it once. Their clock is then moved past the
          rest. A fight in which the companion's character is ended with the game's own command must give rise to
          another want, of a kind they have not had ("fights with neither falling"), and must not be counted toward
          it; two clean fights then must be.
  worlds  Nothing at the start. The game is moved to Taris with its own test command: a want must be born of the
          arrival ("two worlds they have never seen"), Taris itself not counted. Moved to Tatooine: one of two.
          Back to Taris: nothing. To Dantooine: done, they owe their partner for it, and they speak of it once.

(The first room's lesson keeps starting, and while it plays the game takes their body out of the world: a fight
fought meanwhile is not theirs, is not counted, and is reported as such.)

  python tools/goal_bot_check.py [fights|worlds]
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
from kotor_player2.controller import GOAL_OWED, GOAL_REST_MINUTES, GOAL_TRUST, Controller  # noqa: E402
from kotor_player2.engine import GameBridge, available_port, engine_set  # noqa: E402
from kotor_player2.player2 import Player2Error  # noqa: E402
from kotor_player2.profile import ProfileStore, debt  # noqa: E402

GAME_ID = '12345678-1234-4234-8234-123456789abc'   # for the scripted mind: never sent anywhere
ENEMIES = ('n_sithsoldier001', 'n_sithsoldier002', 'end_bridgesith1')   # creature templates of the first area
HOSTILE = 1                                         # the game's first hostile faction
TARIS, TATOOINE, DANTOOINE = 'tar_m02aa', 'tat_m17aa', 'danm13'   # the game's own module names
WHY = 'I have had enough of watching and counting. I want to see it through this time.'
SAID = 'That is the thing I wanted, then. I did not think I would get it.'
TAKEN = dict(fights=('foe', 'stand', 6, 5), worlds=('worlds', 2))   # of what is on offer, what the run takes


class Picks:
    """Stands in for chance: every roll passes, and of what is on offer the first that the run is after is taken
    (else the first there is). Keeps what each choice was made from."""
    def __init__(self, *taken):
        self.taken, self.offered = taken, []

    def random(self):
        return 0.0

    def choice(self, options):
        self.offered.append(list(options))
        return next((want for want in self.taken if want in options), options[0])


class Dreamer:
    """Stands in for Player2: a word and no action to anything said, the reason for the want code chose, and one
    line when it is met."""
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

    def state_goal(self, profile, chosen, born=''):
        Dreamer.asked.append(dict(chosen=dict(chosen), born=born))
        return WHY

    def speak_first(self, profile, occasion, recent=(), partner=''):
        Dreamer.spoken.append(occasion)
        return SAID

    def choose_level(self, profile, opts, recent=(), asked=()):
        raise Player2Error('the scripted mind makes no choice')   # so they level on the game's own picks

    def choose_gear(self, profile, gear_now, recent=(), asked=()):
        raise Player2Error('the scripted mind makes no choice')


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
        controller.goal_rng = rng = Picks(*TAKEN[kind])
        real_hint = bridge.hint

        def hinted(text, seconds=14):
            went = real_hint(text, seconds)
            shown.append(dict(text=text, on_the_bar=bool(went)))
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
            return profile.snapshot().get('goal') or {}

        def told(text):
            return [line for line in shown if line['text'] == text and line['on_the_bar']]

        def texts():
            return [line['text'] for line in shown]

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

        def met_and_said(cause_moves):
            """What must follow a want being met, whatever its kind."""
            done = goal()
            waited = run_until(lambda: bool(told(goals.done_notice(name, done))), 60)
            check('the player was told on the notice bar that it is done', waited is not None, dict(waited=waited, shown=texts()[-4:]))
            said = len(Dreamer.spoken)
            run_until(lambda: len(Dreamer.spoken) > 0 and not controller.pending, 60)
            run_until(lambda: False, 3)
            history = profile.snapshot()['history']
            check('they were given the opening to speak of it, once, and what they said was said and kept',
                  len(Dreamer.spoken) == max(1, said) and bool(history) and history[-1]['content'] == SAID
                  and 'What you had set your heart on has just come about' in Dreamer.spoken[-1] and (leader or 'x') in Dreamer.spoken[-1],
                  dict(opening=Dreamer.spoken[-1:], said=history[-1:] if history else None))
            noted = [e['text'] for e in controller._memory().select(kinds=('noted',), newest_first=False)]
            check('it is in their record of the journey, by name', goals.done_record(done, name, leader or 'their partner') in noted, noted[-2:])
            check('what it moved between them was kept with its cause', cause_moves(done), dict(cause=goals.done_cause(done)))

        run_until(lambda: context().get('connected') and bool(context().get('nearby')), 150)
        leader = (context().get('leader') or {}).get('name')
        run_until(lambda: False, 12)
        check('nothing is handed out at the start: they have set their heart on nothing yet',
              not goal() and not Dreamer.asked and not [t for t in texts() if 'want' in t or 'heart' in t], dict(shown=texts(), asked=Dreamer.asked))

        if kind == 'worlds':
            host.cmd('warp ' + TARIS)
            gameplay(host)
            moved = run_until(lambda: context().get('connected') and context().get('module') == TARIS, 120)
            born = run_until(lambda: bool(goal()), 40)
            check('arriving on a new world gave rise to a want, and they were asked why with the arrival as it was',
                  moved is not None and born is not None and goal().get('kind') == 'worlds' and goal().get('count') == 2
                  and len(Dreamer.asked) == 1 and Dreamer.asked[0]['born'] == f'You have just arrived on Taris with {leader}.',
                  dict(moved_after=moved, born_after=born, goal=goal(), asked=Dreamer.asked, offered=rng.offered))
            check('the world they stood on when it came to them is not one of the new ones', goal().get('seen') == ['Taris'] and goal().get('progress') == 0, goal())
            waited = run_until(lambda: bool(told(goals.given_notice(name, goal()))), 40)
            check('the player was told of it on the game\'s notice bar', waited is not None, texts())
            host.cmd('warp ' + TATOOINE)
            gameplay(host)
            run_until(lambda: context().get('connected') and context().get('module') == TATOOINE, 120)
            counted = run_until(lambda: goal().get('progress') == 1, 30)
            waited = run_until(lambda: bool(told(f'{name}: 1 of 2 new worlds seen.')), 40)
            check('a new world, by the game\'s own report of where they stand, was counted and told',
                  counted is not None and waited is not None and goal().get('seen') == ['Taris', 'Tatooine'], dict(goal=goal(), shown=texts()[-3:]))
            host.cmd('warp ' + TARIS)
            gameplay(host)
            run_until(lambda: context().get('connected') and context().get('module') == TARIS, 120)
            run_until(lambda: False, 6)
            check('a world they had seen already was not counted again', goal().get('progress') == 1 and not goal().get('done'), goal())
            host.cmd('warp ' + DANTOOINE)
            gameplay(host)
            moved = run_until(lambda: context().get('connected') and context().get('module') == DANTOOINE, 120)
            done = run_until(lambda: goal().get('done'), 30)
            arrivals = [e['text'] for e in controller._memory().select(kinds=('arrival',), newest_first=False)]
            check('the second new world finished it', moved is not None and done is not None and goal().get('seen') == ['Taris', 'Tatooine', 'Dantooine'],
                  dict(moved_after=moved, done_after=done, goal=goal(), arrivals=arrivals))
            if goal().get('done'):
                met_and_said(lambda done_goal: debt(profile.snapshot()['bond'])['to_partner'] == [goals.done_cause(done_goal)]
                             and debt(profile.snapshot()['bond'])['balance'] == GOAL_OWED)
        else:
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

            def gone(object_id):
                target = seen(object_id)
                return target is None or target.get('dead') or (isinstance(target.get('hp'), (int, float)) and target['hp'] <= 0)

            def fight(enemies=1, seconds=75, fall=False):
                """One fight. Both of them are kept on their feet; enemies still standing at the end of the time are
                ended by the test, and that is said. fall: the companion is not kept on their feet: once the game
                shows the fight as theirs, their character is ended with the game's own command."""
                run_until(lambda: context().get('connected') and context().get('actions_allowed') and not controller.pending
                          and not context().get('fighting') and not host.state('dumpstate').get('conversation'), 120)
                ids, began, away, felled = [enemy() for _ in range(enemies)], time.monotonic(), [], False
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
                    if all(gone(i) for i in ids):
                        break
                    time.sleep(0.2)
                left = [i for i in ids if not gone(i)]
                for i in left:
                    end(i)
                return dict(enemies=enemies, lasted=round(time.monotonic() - began, 1), ended_by_the_test=len(left),
                            there_throughout=not away, body_out_of_the_world_during=sorted(set(away)), felled=felled)

            def record():
                return [dict(text=e['text'], facts=e['source']) for e in controller._memory().select(kinds=('fight',), newest_first=False)]

            # A want born of a fight.
            first = None
            for attempt in range(4):                         # one fought while their body was out of the world gives nothing
                first = fight()
                if run_until(lambda: bool(goal()), 25) is not None:
                    break
            written = record()
            check('a fight just ended gave rise to a want filled in from it, and they were asked why with the fight as it was written',
                  goal().get('kind') == 'foe' and goal().get('detail') == 'Sith Soldier' and goal().get('count') == 6 and goal().get('progress') == 0
                  and len(Dreamer.asked) == 1 and bool(written) and Dreamer.asked[0]['born'] == 'A fight has just ended. ' + written[-1]['text'][:140],
                  dict(fight=first, goal=goal(), asked=Dreamer.asked, offered=rng.offered, record=written[-1:]))
            waited = run_until(lambda: bool(told(goals.given_notice(name, goal()))) if goal() else False, 40)
            check('the player was told of it on the game\'s notice bar', waited is not None, texts())
            time.sleep(1.0)
            note('the notice as the game drew it', frame('given'))

            rows, before = [], len(record())
            while goal() and not goal().get('done') and len(rows) < 8:
                stood, fought = goal()['progress'], fight(enemies=3)
                counted = run_until(lambda: goal()['progress'] > stood or goal()['done'], 20)
                rows.append(dict(fight=len(rows) + 1, **fought, counted_after=counted, progress=goal()['progress']))
                print(f'  [fight {len(rows)}] {json.dumps(rows[-1])}', flush=True)
            fights = record()[before:]
            beaten = sum((f['facts'].get('beaten') or {}).get('Sith Soldier', 0) for f in fights)
            check('each Sith soldier beaten in a fight of theirs was counted by name, from the witness\'s own account, and the sixth finished it',
                  goal().get('done') and beaten >= 6 and not [r for r in rows if r['counted_after'] is None and r['there_throughout']],
                  dict(staged=len(rows), beaten_in_their_record=beaten, fights=rows, record=fights))
            counts = [t for t in texts() if 'Sith Soldiers seen to go down' in t]
            check('the player was told the count on the notice bar as it rose', bool(counts) and all(t.startswith(name + ': ') for t in counts), counts)
            if goal().get('done'):
                met_and_said(lambda done_goal: [m for m in profile.snapshot()['bond']['moves'] if m['cause'] == goals.done_cause(done_goal)
                                                and m['now'] - m['was'] == GOAL_TRUST] != [])

                # After a rest, another, of a kind they have not had; and born of a fall.
                fight()
                run_until(lambda: False, 6)
                check('with one just behind them, a fight gave rise to nothing', goal().get('kind') == 'foe' and len(Dreamer.asked) == 1,
                      dict(goal=goal().get('kind'), asked=len(Dreamer.asked)))
                profile.add_played(GOAL_REST_MINUTES * 60)
                note('their clock was moved on by the test, past the rest after a want is met', dict(minutes=GOAL_REST_MINUTES))
                before, fallen = len(record()), None
                for attempt in range(4):
                    fallen = fight(fall=True)
                    if run_until(lambda: goal().get('kind') == 'stand', 25) is not None:
                        break
                lost = record()[before:]
                check('a fight they went down in gave rise to another want, of a kind they had not had, and was not counted toward it',
                      goal().get('kind') == 'stand' and goal().get('progress') == 0 and bool(lost) and lost[-1]['facts'].get('fell') == [name]
                      and rng.offered[-3] == ['stand'] * 4 and 'fell during it' in Dreamer.asked[-1]['born'],
                      dict(fight=fallen, goal=goal(), kinds_on_offer=rng.offered[-3:], born=Dreamer.asked[-1]['born'], record=lost[-1:],
                           behind_them=[g['kind'] for g in profile.snapshot()['goal_past']]))
                back = run_until(lambda: context().get('connected') and ((context().get('own') or {}).get('hp') or 0) > 0, 90)
                note('they were on their feet again after', dict(seconds=back))
                rows = []
                while goal().get('progress', 0) < 2 and len(rows) < 8:
                    stood, fought = goal()['progress'], fight()
                    counted = run_until(lambda: goal()['progress'] > stood, 20)
                    rows.append(dict(fight=len(rows) + 1, **fought, counted_after=counted, progress=goal()['progress']))
                    print(f'  [stand {len(rows)}] {json.dumps(rows[-1])}', flush=True)
                check('fights they then came through side by side were counted toward the new one',
                      goal().get('progress') == 2 and not [r for r in rows if r['counted_after'] is None and r['there_throughout']],
                      dict(fights=rows, shown=texts()[-3:]))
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
    kinds = [k for k in sys.argv[1:] if k in TAKEN] or list(TAKEN)
    stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    checks = [c for kind in kinds for c in play(kind, stamp)]
    print(f"{sum(c['passed'] for c in checks)} of {len(checks)} passed in all.", flush=True)
    return 0 if checks and all(c['passed'] for c in checks) else 1


if __name__ == '__main__':
    sys.exit(main())
