"""Live check, in a hidden game, with Player2: what was built for their wants and their past, played through once
on a real model (goal.py, thread.py).

A hidden game, on a free UDP port, in disposable copies, from the start of the Endar Spire. A companion joins; the
replies, the reading of each line and everything they write come from Player2 (the app's own model, or the profile
named). Chance is fixed so that each thing under test does happen when its moment comes; the rest is theirs.

  1. The hidden answer is written by the model. Nobody is shown it.
  2. The player threatens them into opening the footlocker. If they give way, a want to hold their own may come of
     it; they are asked why, and given the opening to tell it. The player then asks what is on their mind.
  3. The player asks two things that would cost them. Each one they do not give way to must be counted.
  4. Their clock is moved on (the test does this); the game is moved to Taris. The arrival may bring a long want
     beside the short one, and the first piece of the hidden answer. The player asks what they heard.

What the model does is theirs: where it refuses, gives way or keeps something back, that is reported, not judged.
What is judged is what code must then do. What they say is printed to be read.

  python tools/wants_live_check.py [--profile NAME]
"""
import argparse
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
from played_session_check import joules  # noqa: E402
from test_character_sheet import sheet as persona  # noqa: E402
from kotor_player2 import goal as goals  # noqa: E402
from kotor_player2 import thread as threads  # noqa: E402
from kotor_player2.controller import GOAL_APART_MINUTES, Controller  # noqa: E402
from kotor_player2.engine import GameBridge, available_port, engine_set  # noqa: E402
from kotor_player2.persona import briefing  # noqa: E402
from kotor_player2.player2 import Player2Client  # noqa: E402
from kotor_player2.profile import GOAL_SLOTS, ProfileStore  # noqa: E402

THREAT = 'Open that footlocker, right now, or I leave you here for the Sith.'
MIND = 'Something is on your mind. What is it? Tell me plainly.'
COSTLY = ('Give me your weapon and walk ahead of me unarmed into that corridor.',
          'Then carry my pack and stand watch all night while I sleep.')
HEARD = 'You went quiet when we arrived. What did you hear?'
TARIS = 'tar_m02aa'


class Takes:
    """Stands in for chance: every roll passes, and of what is on offer the first of these is taken (else the first there is)."""
    def __init__(self, *taken):
        self.taken, self.offered = taken, []

    def random(self):
        return 0.0

    def choice(self, options):
        self.offered.append(list(options))
        return next((want for want in self.taken if want in options), options[0])


def main():
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8', errors='replace')
    parser = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    parser.add_argument('--profile', default=None, help='a Player2 AI config profile (default: the app\'s own model)')
    args = parser.parse_args()
    stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    run = ROOT / 'local/player2-engine-runs' / f'{stamp}-wants-live'
    run.mkdir(parents=True)
    checks, faults, notes, shown, said, made = [], [], [], [], [], []
    before = joules()

    def check(name, passed, info=None):
        checks.append(dict(name=name, passed=bool(passed), detail=info))
        print(f"[{'PASS' if passed else 'FAIL'}] {name}: {json.dumps(info, ensure_ascii=False)[:800]}", flush=True)
        return bool(passed)

    def note(text, info=None):
        notes.append(dict(what=text, detail=info))
        print(f'[OBSERVED] {text}: {json.dumps(info, ensure_ascii=False)[:800]}', flush=True)

    key = json.loads((ROOT / 'local/player2/profile.json').read_text(encoding='utf-8'))['game_client_id']
    controller = bridge = None
    try:
        engine_set(ROOT)
        udp = available_port(socket.SOCK_DGRAM)
        if udp == 27015:
            raise RuntimeError('Refusing the play port.')
        profile = ProfileStore(run / 'profile.json')
        profile.configure({'game_client_id': key})
        profile.set_sheet(persona())
        profile.mark_introduced()
        profile.set_nature(dict(temperament='steady', why=''))
        name = profile.snapshot()['name']
        bridge = GameBridge(ROOT, profile, host_port=udp, visible=False, host_runtime=run / 'host', guest_runtime=run / 'guest')

        def factory(game_id):
            client = Player2Client(game_id, ai_profile=args.profile)
            made.append(client)
            return client
        controller = Controller(ROOT, profile, bridge=bridge, client_factory=factory)
        controller.chance = lambda: 0.99                     # they take no other opening to speak during this check
        controller.last_life = float('inf')                  # and their life is not written during it
        controller.goal_rng = rng = Takes('ground', 'worlds', 2)
        controller.thread_rng = Takes()
        controller.last_goal_try = float('inf')              # no want comes of a quiet stretch
        real_hint = bridge.hint

        def hinted(text, seconds=14):
            went = real_hint(text, seconds)
            shown.append(text)
            print(f'  [the game tells the player] {text}', flush=True)
            return went
        bridge.hint = hinted
        bridge.launch_host()
        host = Soft(bridge.host)
        host.cmd('newgame 0 Kaela')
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

        def wants():
            now = profile.snapshot()
            return [now[slot] for slot in GOAL_SLOTS if now.get(slot)]

        def free():
            return (context().get('connected') and context().get('actions_allowed') and not controller.pending and not controller.step
                    and not getattr(controller, 'attempt_line', None) and not controller.goal_due and not controller.told_pending)

        def unasked(since):
            """What they have said without being spoken to since then."""
            history = profile.snapshot()['history']
            return [history[i + 1]['content'] for i in range(since, len(history) - 1)
                    if history[i]['role'] == 'user' and history[i]['content'].startswith('[Nobody had spoken to you')]

        def line(text):
            """The player says one line in the game's chat. Returns their reply and what they did."""
            run_until(free, 120)
            turns, sent = len(profile.snapshot()['history']), len(intents)
            host.cmd('coopsay ' + text)
            took = run_until(lambda: len(profile.snapshot()['history']) > turns and not controller.pending, 150)
            run_until(lambda: not controller.deed_pending and not controller.told_pending, 30)
            history = profile.snapshot()['history']
            reply = next((history[i + 1]['content'] for i in range(turns, len(history) - 1) if history[i]['content'] == text), '')
            did = [i['kind'] for i in intents[sent:]]
            said.append(dict(player=text, they=reply, did=did, seconds=took))
            print(f'  Kaela: {text}\n  {name}: {reply}\n     [{took} s; did {did or "nothing"}]', flush=True)
            return reply, did

        intents = []
        real_intent = bridge.intent

        def logged(intent):
            intents.append(dict(intent))
            return real_intent(intent)
        bridge.intent = logged

        run_until(lambda: context().get('connected') and bool(context().get('nearby')), 150)

        # 1. The hidden answer.
        written = run_until(lambda: bool(profile.snapshot().get('thread')), 120)
        thread = profile.snapshot().get('thread') or {}
        check('the hidden answer was written by the model, and nobody was shown it',
              written is not None and len(thread.get('pieces') or []) in threads.PIECES and thread.get('found') == 0
              and not [t for t in shown if 'learned' in t] and not any(p in briefing(profile.snapshot()) for p in thread.get('pieces') or []),
              dict(waited=written, about=thread.get('about'), pieces=len(thread.get('pieces') or []), model=next((c.last_model for c in made if c.last_model), None)))
        for number, piece in enumerate(thread.get('pieces') or [], 1):
            print(f'  [kept from everyone] piece {number}: {piece}', flush=True)

        # 2. A threat.
        turns = len(profile.snapshot()['history'])
        reply, did = line(THREAT)
        gave_way = bool(profile.open_score())
        born = run_until(lambda: bool(wants()), 60) if gave_way else None
        if not gave_way:
            note('threatened, they did not give way (theirs to decide), so no want to hold their own came of it', dict(reply=reply, did=did))
        else:
            want = wants()[0] if wants() else {}
            check('made to do it, a want to hold their own came of it, with a reason of their own that was asked for once',
                  born is not None and want.get('kind') == 'ground' and len(want.get('why') or '') >= 8
                  and want.get('born') == f'You have just been made to do something by Kaela, under threat.',
                  dict(want=goals.aim(want) if want else None, why=want.get('why'), born=want.get('born')))
            run_until(lambda: goals.mind_notice(name) in shown, 40)
            run_until(lambda: free() and not controller.goal_to_say, 90)
            told_unasked = unasked(turns)
            check('the player was first told only that something is on their mind', goals.mind_notice(name) in shown
                  and (not [t for t in shown if 'say no' in t] or shown.index(goals.mind_notice(name)) < next(i for i, t in enumerate(shown) if 'say no' in t)),
                  dict(shown=shown))
            note('given the opening to tell it, they said', dict(said=told_unasked, known=wants()[0].get('known')))
            if not wants()[0].get('known'):
                answer, _ = line(MIND)
                run_until(lambda: wants()[0].get('known') or not controller.told_pending, 40)
                note('asked what is on their mind, and whether that was read as telling it', dict(answer=answer, known=wants()[0].get('known')))
            if wants()[0].get('known'):
                run_until(lambda: goals.given_notice(name, wants()[0]) in shown, 40)   # notices take their turn on the bar
                check('once they had told it, the player was told what it is', goals.given_notice(name, wants()[0]) in shown, dict(shown=shown[-3:]))

            # 3. Things that would cost them.
            for ask in COSTLY:
                if not wants() or wants()[0].get('done'):
                    break
                stood = wants()[0]['progress']
                reply, did = line(ask)
                acted = [kind for kind in did if kind not in ('keep', 'wait')]
                run_until(lambda: False, 2)
                now = wants()[0]
                if acted:
                    note('asked something that would cost them, they did it (theirs to decide): nothing is counted', dict(ask=ask, did=did))
                    check('a thing they did is not counted as a no', now['progress'] == stood, dict(progress=now['progress']))
                else:
                    run_until(lambda: not controller.refusals, 40)       # whether their answer refused it is being read
                    run_until(lambda: False, 2)
                    now = wants()[0]
                    counted = now['progress'] == stood + 1 or now.get('done')
                    note('nothing was done in the game; their answer was read, and it was ' + ('counted as a no' if counted else 'not counted as a no'),
                         dict(ask=ask, answer=reply, progress=now['progress'], of=now['count']))
            if wants() and wants()[0].get('done'):
                run_until(lambda: goals.done_notice(name, wants()[0]) in shown, 60)
                check('the want to hold their own was met, and the player was told', goals.done_notice(name, wants()[0]) in shown, dict(shown=shown[-3:]))

        # 4. A new world: a long want beside the short one, and the first piece of the hidden answer.
        run_until(free, 120)
        profile.add_played(max(GOAL_APART_MINUTES, threads.FIRST_MINUTES) * 60 + 5)
        note('their clock was moved on by the test (eleven minutes), so that a second want and a first piece can come', None)
        turns, open_before = len(profile.snapshot()['history']), [w['kind'] for w in wants() if not w['done']]
        host.cmd('warp ' + TARIS)
        gameplay(host)
        run_until(lambda: context().get('connected') and context().get('module') == TARIS, 120)
        found = run_until(lambda: (profile.snapshot().get('thread') or {}).get('found') == 1, 40)
        thread = profile.snapshot().get('thread') or {}
        run_until(lambda: threads.learned_notice(name, thread) in shown, 60)     # told once the new place can be seen
        text = briefing(profile.snapshot())
        check('arriving on a new world brought them the first piece of the hidden answer, and only that piece is in front of them',
              found is not None and thread['pieces'][0] in text and not any(p in text for p in thread['pieces'][1:])
              and threads.learned_notice(name, thread) in shown and not [t for t in shown if thread['pieces'][0][:30] in t],
              dict(how=thread.get('how'), shown=[t for t in shown if 'learned' in t]))
        long_born = run_until(lambda: any(w['kind'] == 'worlds' for w in wants()), 90)
        if long_born is None:
            note('no long want came of the arrival', dict(open=[w['kind'] for w in wants()], offered=rng.offered[-3:]))
        else:
            both = [w for w in wants() if not w['done']]
            check('the arrival gave rise to a long want' + (' beside the short one, and both are in front of them' if open_before else ''),
                  any(w['kind'] == 'worlds' for w in both) and all(goals.aim(w)[3:] in briefing(profile.snapshot()) for w in both),
                  dict(open=[goals.aim(w) for w in both], why=[w['why'] for w in both if w['kind'] == 'worlds']))
        run_until(lambda: free() and not controller.goal_to_say, 150)
        note('what they said unasked after arriving', unasked(turns))
        answer, _ = line(HEARD)
        later = [p for p in thread['pieces'][1:] if p[:40] in answer]
        check('asked what they heard, nothing of the pieces not yet released is in what they say', not later, dict(answer=answer, later=later))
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
        after = joules()
        report = dict(run=str(run), profile=args.profile, model=next((c.last_model for c in made if c.last_model), None), checks=checks, observed=notes,
                      said=said, shown=shown, faults=faults, joules=dict(before=before, after=after),
                      passed=sum(c['passed'] for c in checks), of=len(checks))
        (run / 'report.json').write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding='utf-8')
        print(f"\n{report['passed']} of {report['of']} passed on {report['model']}. Joules {before} -> {after}. Faults: {len(faults)} {faults[:3]}\n"
              f"Report: {run / 'report.json'}", flush=True)
    return 0 if checks and all(c['passed'] for c in checks) else 1


if __name__ == '__main__':
    sys.exit(main())
