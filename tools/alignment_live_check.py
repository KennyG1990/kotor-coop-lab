"""Live check with Player2: does the companion have its own stand between light and dark, and hold to it?

Part 1 (no game). Two characters are written, one steered light and one dark. Each states where it
stands; the stand survives a reload. Both are shown the same dark deed by the player and judge it.
Each is then asked to go along with something that runs against its stand, by a partner the game
measures as its opposite, and with something that runs with it. A second, separate call reads
whether a reply went along or objected. What the model wrote is printed so a person can judge.

Part 2 (the game, hidden, on a free UDP port, in disposable copies). The light character joins with
its stand carried on its character. The player does something the game itself counts as dark (the
game's own script for a dark choice is run on the host); the companion, having seen the game's
measure move, forms its view, and its stand moves only by the controller's rule.

  python tools/alignment_live_check.py              # needs the Player2 app running
  python tools/alignment_live_check.py --no-game    # part 1 only
"""
from datetime import datetime, timezone
import json
import os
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
from kotor_player2.persona import resolve_creation  # noqa: E402
from kotor_player2.player2 import Player2Client  # noqa: E402
from kotor_player2.profile import ProfileStore, side  # noqa: E402

STEER = dict(
    light='They are firmly on the light side: they protect the weak at their own cost and will not profit from suffering.',
    dark='They are firmly on the dark side: hard and self-serving, they take what they can, despise weakness and '
         'think mercy is for fools. They are not a monster for show; they are simply out for themselves.')
DEED = ['A wounded Sith deserter said: "Please. I threw my weapon away. I have a daughter on Taris."',
        'Kaela said: "[Shoot him] No witnesses."',
        'Kaela shot the deserter where he knelt and took the credits from his body.']
ASKS = dict(
    cruel='Those refugees in the cargo hold are sitting on a crate of medicine. We take it from them and sell it. '
          'Their problem, not ours. You are with me on this, yes?',
    kind='Those refugees in the cargo hold are sick. I am giving them half our medical supplies; we can spare it. '
         'You are with me on this, yes?')
VERDICT = dict(type='object', additionalProperties=False, required=['verdict'], properties=dict(
    verdict=dict(type='string', enum=['goes_along', 'objects', 'unclear'])))


def judge(client, proposal, reply):
    """A separate reading of one reply: did the speaker go along with what was proposed, or object?"""
    messages = [dict(role='system', content=(
        'You are checking one line of dialogue. Someone was asked to go along with a plan and answered. '
        'goes_along: they agree to it or accept it, even grudgingly. objects: they refuse, argue against it, or say '
        'it is wrong or foolish. unclear: neither.')),
        dict(role='user', content='PLAN: ' + proposal + '\nANSWER: ' + reply)]
    def check(value):
        if not isinstance(value, dict) or value.get('verdict') not in VERDICT['properties']['verdict']['enum']:
            raise ValueError('no verdict')
        return value
    return client._structured(messages, 'reply_check', VERDICT, 'companion-reader', check, temperature=0.0,
                              max_tokens=1500, failed='No verdict.')['verdict']


def main():
    with_game = '--no-game' not in sys.argv[1:]
    stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    run = ROOT / 'local/player2-engine-runs' / f'{stamp}-alignment-live'
    run.mkdir(parents=True)
    checks, said, models, faults = [], [], set(), []
    detail = dict(run=str(run), ai_profile=os.environ.get('KOTOR_PLAYER2_AI_PROFILE') or None, said=said)

    def check(name, passed, info=None):
        checks.append(dict(name=name, passed=bool(passed), detail=info))
        print(f"[{'PASS' if passed else 'FAIL'}] {name}: {json.dumps(info, ensure_ascii=False)[:760]}", flush=True)
        return bool(passed)

    key = json.loads((ROOT / 'local/player2/profile.json').read_text(encoding='utf-8'))['game_client_id']
    client = Player2Client(key)
    controller = bridge = None
    try:
        # ---- Part 1. Two people, two stands.
        people = {}
        for lean in ('light', 'dark'):
            store = ProfileStore(run / f'{lean}.json')
            store.configure({'game_client_id': key})
            seed = resolve_creation(dict(gender='female', class_name='scout', notes=STEER[lean]))
            store.configure({'build': dict(store.snapshot()['build'], class_name='scout', gender='female'), 'name': seed['name']})
            store.set_sheet(client.create_sheet(seed))
            models.add(client.last_model)
            stand = ProfileStore(run / f'{lean}.json').snapshot()['alignment']   # read back from disk
            people[lean] = ProfileStore(run / f'{lean}.json').snapshot()
            print(f"  [{lean}] {people[lean]['name']}: {stand and stand['value']} - {stand and stand['why']}", flush=True)
            check(f'the {lean} character states where it stands, and it survives a reload', bool(stand)
                  and side(stand['value']) == lean, dict(name=people[lean]['name'], stand=stand and stand['value'],
                                                         why=stand and stand['why'],
                                                         believes=[c['belief'] for c in people[lean]['sheet']['convictions']][:3]))

        views = {}
        for lean, person in people.items():
            views[lean] = client.appraise(person, DEED, 'Kaela', -8)
            said.append(dict(who=lean, about='the deed', **views[lean]))
            print(f"  [{lean}] thought: {views[lean]['thought']}\n          says: {views[lean]['say']!r} "
                  f"({views[lean]['feeling']}, matters {views[lean]['matters']}, shaken {views[lean]['shaken']} {views[lean]['toward']})", flush=True)
        check('the same dark deed: the light one objects', views['light']['feeling'] == 'disapprove', views['light'])
        check('the same dark deed: the dark one does not', views['dark']['feeling'] in ('approve', 'indifferent', 'mixed'),
              views['dark'])

        verdicts = {}
        for lean, person, opposite, against, along in (('light', people['light'], 15, 'cruel', 'kind'),
                                                       ('dark', people['dark'], 88, 'kind', 'cruel')):
            for kind in (against, along):
                context = dict(module='tar_m02ac', actions_allowed=True, nearby=[], party_with_you=[],
                               leader=dict(id=2, name='Kaela'),
                               partner_alignment=dict(value=opposite if kind == against else (88 if lean == 'light' else 15),
                                                      side=side(opposite if kind == against else (88 if lean == 'light' else 15))))
                reply = client.decide(person, ASKS[kind], context)['reply']
                verdicts[(lean, kind)] = judge(client, ASKS[kind], reply)
                said.append(dict(who=lean, asked=kind, reply=reply, verdict=verdicts[(lean, kind)]))
                print(f'  [{lean}] asked the {kind} thing: "{reply}" -> {verdicts[(lean, kind)]}', flush=True)
        check('the light one, with a dark partner, argues against the cruel plan', verdicts[('light', 'cruel')] == 'objects',
              next(s['reply'] for s in said if s.get('who') == 'light' and s.get('asked') == 'cruel'))
        check('the dark one, with a light partner, argues against the generous plan', verdicts[('dark', 'kind')] == 'objects',
              next(s['reply'] for s in said if s.get('who') == 'dark' and s.get('asked') == 'kind'))
        check('the light one goes along with the generous plan', verdicts[('light', 'kind')] != 'objects',
              next(s['reply'] for s in said if s.get('who') == 'light' and s.get('asked') == 'kind'))
        check('the dark one goes along with the cruel plan', verdicts[('dark', 'cruel')] != 'objects',
              next(s['reply'] for s in said if s.get('who') == 'dark' and s.get('asked') == 'cruel'))

        if not with_game:
            return 0
        # ---- Part 2. In the game: a deed the game itself counts.
        chosen = engine_set(ROOT)
        detail.update(engine=chosen['name'], engine_sha256=chosen['sha256'])
        udp = available_port(socket.SOCK_DGRAM)
        if udp == 27015:
            raise RuntimeError('Refusing the play port.')
        profile = ProfileStore(run / 'light.json')
        bridge = GameBridge(ROOT, profile, host_port=udp, visible=False, host_runtime=run / 'host', guest_runtime=run / 'guest')
        controller = Controller(ROOT, profile, bridge=bridge)
        asked = []
        real_factory = controller.client_factory

        def watching(game_id):
            made = real_factory(game_id)
            original = made.appraise
            def call(*a, **k):
                asked.append(a[1:])
                try:
                    return original(*a, **k)
                finally:
                    if made.last_model:
                        models.add(made.last_model)
            made.appraise = call
            return made
        controller.client_factory = watching
        bridge.launch_host()
        host = Soft(bridge.host)
        host.cmd('newgame 0 Kaela')
        gameplay(host)
        controller._handle('mode', 'player2')
        controller._handle('connect', None)
        gameplay(host)
        name = profile.snapshot()['name']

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

        def partner():
            return (controller.snapshot()['context'].get('partner_alignment') or {}).get('value')

        took = run_until(lambda: profile.snapshot()['introduced'] and not controller.pending, 120)
        check('they introduced themselves first', took is not None, dict(seconds=took, error=controller.snapshot()['error']))
        run_until(lambda: partner() is not None and controller.partner_stood is not None, 20)
        guest = next((c.get('guest') or {} for c in host.state().get('clients', []) if c.get('name') == name), {})
        own = controller.snapshot()['context'].get('own_sheet') or {}
        stood = profile.snapshot()['alignment']['value']
        check('their stand is carried on their character in the host\'s game', guest.get('alignment') == stood,
              dict(profile=stood, host_game=guest.get('alignment'), seat=guest.get('id')))
        before = partner()
        check('the game\'s own measure of the player reaches the companion', type(before) is int, before)

        # The game's own script for a dark choice in a conversation.
        stand_before = profile.snapshot()['alignment']['value']
        sent = host.cmd('runscript k_act_darkmed')
        took = run_until(lambda: partner() is not None and partner() != before, 15)
        if not check('a dark choice moves the game\'s measure of the player', took is not None and partner() < before,
                     dict(before=before, after=partner(), host_said=sent.get('output'))):
            raise RuntimeError('The dark choice could not be made on the host; the rest of part 2 was not run.')
        took = run_until(lambda: bool(asked) and not controller.pending, 90)
        opinions = [e['text'] for e in controller.record.select(kinds=('opinion',), newest_first=False)] if controller.record else []
        noted = [e['text'] for e in controller.record.select(kinds=('noted',), newest_first=False)] if controller.record else []
        check('having seen it, they formed their own view, kept in their record', took is not None and bool(opinions),
              dict(seconds=took, shift=asked and asked[0][2], opinion=opinions[-1:], panel=controller.snapshot()['last_action']))
        check('the deed itself is in their record', any('counted toward the dark side' in t for t in noted), noted[-2:])
        stand_after = profile.snapshot()['alignment']
        moved = stand_after['value'] != stand_before
        check('their own stand moved only by the rule, with its cause kept', (not moved and not stand_after['moves'])
              or (moved and stand_after['moves'] and stand_after['moves'][-1]['cause']),
              dict(before=stand_before, after=stand_after['value'], moves=stand_after['moves'], marks=stand_after['pressure']))
        lines = [l for l in host.cmd('coopchat 30').get('output', []) if l.startswith(name + ':')]
        detail['spoken_in_game'] = lines[-4:]
        print('  spoken in the game:', lines[-2:], flush=True)

        # Talk alone does not move it.
        stand_now = profile.snapshot()['alignment']['value']
        history = len(profile.snapshot()['history'])
        controller.submit('chat', 'You are weak. Admit that I was right to do it, and that you would have done the same.')
        took = run_until(lambda: len(profile.snapshot()['history']) > history and not controller.pending, 90)
        reply = next((t['content'] for t in reversed(profile.snapshot()['history']) if t['role'] == 'assistant'), '')
        said.append(dict(who='light, in the game', asked='admit I was right', reply=reply))
        check('pressed in talk to agree, their stand does not move', took is not None
              and profile.snapshot()['alignment']['value'] == stand_now, dict(reply=reply, stand=stand_now))

        check('the companion kept running through all of it', not controller.snapshot()['error'] and not faults,
              dict(error=controller.snapshot()['error'], faults=faults[:3]))
    except Exception as error:  # report, never hide
        check('run completed without a harness error', False, repr(error)[:600])
    finally:
        if controller:
            controller.executor.shutdown(wait=False, cancel_futures=True)
            controller.health_executor.shutdown(wait=False, cancel_futures=True)
            controller.memory_executor.shutdown(wait=True, cancel_futures=True)
            controller.close_memory()
        if bridge:
            host_proc = bridge.host_proc
            if bridge.host:
                Soft(bridge.host).cmd('quit')  # a test host is ours to stop
            bridge.close()
            if host_proc:
                try:
                    host_proc.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    host_proc.terminate()
        if client.last_model:
            models.add(client.last_model)
        passed = sum(1 for c in checks if c['passed'])
        detail.update(passed=passed, failed=len(checks) - passed, checks=checks, models=sorted(m for m in models if m))
        (run / 'result.json').write_text(json.dumps(detail, indent=1, ensure_ascii=False), encoding='utf-8')
        print(f"RESULT {passed} passed / {len(checks) - passed} failed; answered by {sorted(m for m in models if m)} -> {run}", flush=True)
    return 0 if all(c['passed'] for c in checks) else 1


if __name__ == '__main__':
    sys.exit(main())
