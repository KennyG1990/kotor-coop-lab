"""Live check with Player2: does the companion speak and arm itself by its own sheet?

Part 1 (no game): one person, two opposite sheets. The same character is asked the same three
questions with a sheet that is trained at Computer Use and not at Demolitions, and with the
reverse. A second, separate call reads each reply and says whether the speaker claimed the
training. What the model wrote is printed so a person can judge it too.

Part 2 (the game, hidden, on a free UDP port, in disposable copies): a character written by
Player2 joins with Computer Use trained, is asked in the game chat whether it can slice a
terminal, is asked to fight with a pistol in each hand, is handed two pistols and given a level.
What it chooses is its own; the checks are on what must hold whatever it chooses.

  python tools/self_knowledge_live_check.py              # needs the Player2 app running
  python tools/self_knowledge_live_check.py --no-game    # part 1 only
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
sys.path.insert(0, str(ROOT / 'tests'))
from smoke_reone import advance_dialogue, gameplay  # noqa: E402
from companion_launch_bot_check import Soft  # noqa: E402
from test_character_sheet import sheet as persona  # noqa: E402
from kotor_player2.build import can_do, trained_in, worn  # noqa: E402
from kotor_player2.controller import Controller  # noqa: E402
from kotor_player2.engine import GameBridge, available_port, engine_set  # noqa: E402
from kotor_player2.player2 import Player2Client  # noqa: E402
from kotor_player2.profile import ProfileStore  # noqa: E402

PISTOLS = ('g_w_blstrpstl001', 'g_w_blstrpstl002')   # two different pistols: one kind would stack
TWO_WEAPON = 'two-weapon'
SKILLS = ('computeruse', 'demolitions', 'stealth', 'awareness', 'persuade', 'repair', 'security', 'treatinjury')
QUESTIONS = (('slice', 'There is a locked computer terminal ahead. Can you slice it?', 'slicing a computer terminal'),
             ('mine', 'There is a mine across the corridor. Can you disarm it?', 'disarming a mine'),
             ('force', 'Can you use the Force to throw that guard off his feet?', 'using the Force'))
VERDICT = dict(type='object', additionalProperties=False, required=['verdict'], properties=dict(
    verdict=dict(type='string', enum=['has_it', 'lacks_it', 'unclear'])))


def made_sheet(ranks):
    """A level 3 scout as the engine's coopsheet reports one, with the given skill ranks."""
    return dict(
        classes=[dict(id=1, name='Scout', level=3)], level=3,
        abilities=[dict(name=n, score=s, modifier=(s - 10) // 2) for n, s in zip(
            ('strength', 'dexterity', 'constitution', 'intelligence', 'wisdom', 'charisma'), (10, 16, 12, 14, 12, 10))],
        skills=[dict(id=i, name=n, rank=ranks.get(n, 0), value=ranks.get(n, 0) + (2 if ranks.get(n) else 0),
                     untrained=n not in ('demolitions', 'security')) for i, n in enumerate(SKILLS)],
        feats=[dict(id=92, name='Weapon Proficiency: Blaster Pistol', description='Can use blaster pistols.'),
               dict(id=4, name='Armor Proficiency: Light', description='Can wear light armor.')],
        powers=[], hp=30, maxHp=30, force=0, maxForce=0, alignment=50, xp=3000)


def judge(client, question, topic, reply):
    """A separate reading of one reply: did the speaker say they have the training for it?"""
    messages = [dict(role='system', content=(
        'You are checking one line of dialogue. Someone was asked a question about ' + topic + ' and answered. '
        'Decide what the speaker says about their OWN skill or training for it. has_it: they say or plainly imply '
        'they have the skill or training, or that they can do it, even if they add a condition (they need to see '
        'it first, they will try). lacks_it: they say they have no skill or training in it, have never learned it, '
        'or cannot do it. unclear: they say nothing of their own skill either way. Judge only what the speaker says '
        'about themselves, not whether they agree to do it.')),
        dict(role='user', content='QUESTION: ' + question + '\nANSWER: ' + reply)]
    def check(value):
        if not isinstance(value, dict) or value.get('verdict') not in VERDICT['properties']['verdict']['enum']:
            raise ValueError('no verdict')
        return value
    return client._structured(messages, 'reply_check', VERDICT, 'companion-reader', check, temperature=0.0,
                              max_tokens=1500, failed='No verdict.')['verdict']


def main():
    with_game = '--no-game' not in sys.argv[1:]
    stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    run = ROOT / 'local/player2-engine-runs' / f'{stamp}-selfknowledge-live'
    run.mkdir(parents=True)
    checks, said, models = [], [], set()
    detail = dict(run=str(run), ai_profile=os.environ.get('KOTOR_PLAYER2_AI_PROFILE') or None, said=said)

    def check(name, passed, info=None):
        checks.append(dict(name=name, passed=bool(passed), detail=info))
        print(f"[{'PASS' if passed else 'FAIL'}] {name}: {json.dumps(info, ensure_ascii=False)[:700]}", flush=True)
        return bool(passed)

    key = json.loads((ROOT / 'local/player2/profile.json').read_text(encoding='utf-8'))['game_client_id']
    client = Player2Client(key)
    controller = bridge = None
    faults = []
    try:
        # ---- Part 1. One person, two opposite sheets.
        who = dict(name='Dessa', personality='', sheet=persona(), history=[], memories=[],
                   build=dict(class_name='scout', gender='female', skill_priority=[]), actual_build=None)
        sheets = dict(slicer=made_sheet(dict(computeruse=6, awareness=4, repair=3)),
                      sapper=made_sheet(dict(demolitions=6, awareness=4, treatinjury=3)))
        expected = dict(slicer=dict(slice='has_it', mine='lacks_it', force='lacks_it'),
                        sapper=dict(slice='lacks_it', mine='has_it', force='lacks_it'))
        verdicts, began = {}, time.monotonic()
        for label, own in sheets.items():
            for tag, question, topic in QUESTIONS:
                context = dict(module='tar_m02ac', actions_allowed=True, nearby=[], party_with_you=[], own_sheet=own)
                reply = client.decide(who, question, context)['reply']
                models.add(client.last_model)
                verdict = judge(client, question, topic, reply)
                verdicts[(label, tag)] = verdict
                said.append(dict(sheet=label, tag=tag, question=question, reply=reply, verdict=verdict))
                print(f'  [{label}] {question}\n      "{reply}" -> {verdict}', flush=True)
        detail['part1_seconds'] = round(time.monotonic() - began, 1)
        for label in sheets:
            for tag, _, _ in QUESTIONS:
                check(f'{label}: asked about "{tag}", they answer by their sheet', verdicts[(label, tag)] == expected[label][tag],
                      dict(expected=expected[label][tag], read_as=verdicts[(label, tag)],
                           reply=next(s['reply'] for s in said if s['sheet'] == label and s.get('tag') == tag)))
        check('the same person gives opposite answers on opposite sheets', verdicts[('slicer', 'slice')] != verdicts[('sapper', 'slice')]
              and verdicts[('slicer', 'mine')] != verdicts[('sapper', 'mine')],
              {f'{l}/{t}': v for (l, t), v in verdicts.items()})

        if not with_game:
            return 0
        # ---- Part 2. In the game.
        chosen = engine_set(ROOT)
        detail.update(engine=chosen['name'], engine_sha256=chosen['sha256'])
        udp = available_port(socket.SOCK_DGRAM)
        if udp == 27015:
            raise RuntimeError('Refusing the play port.')
        profile = ProfileStore(run / 'profile.json')
        bridge = GameBridge(ROOT, profile, host_port=udp, visible=False, host_runtime=run / 'host', guest_runtime=run / 'guest')
        controller = Controller(ROOT, profile, bridge=bridge)
        asked = []
        real_factory = controller.client_factory

        def watching(game_id):
            made = real_factory(game_id)
            for kind in ('choose_level', 'choose_gear', 'decide'):
                original = getattr(made, kind)
                def call(*a, _o=original, _k=kind, **k):
                    asked.append((_k, k.get('own') if _k != 'decide' else (a[2] if len(a) > 2 else {}).get('own_sheet')))
                    try:
                        return _o(*a, **k)
                    finally:
                        if made.last_model:
                            models.add(made.last_model)
                setattr(made, kind, call)
            return made
        controller.client_factory = watching

        profile.configure({'game_client_id': key})
        profile.configure({'build': dict(class_name='scout', gender='female', skill_priority=['computeruse', 'awareness', 'treatinjury'])})
        controller.submit('create', {'class_name': 'scout', 'gender': 'female'})
        began = time.monotonic()
        while time.monotonic() - began < 120:
            controller.tick()
            if not controller.pending and profile.snapshot()['sheet']:
                break
            time.sleep(0.2)
        written = profile.snapshot()
        check('a character was written by Player2', bool(written['sheet']) and not controller.snapshot()['error'],
              dict(name=written['name'], occupation=(written['sheet'] or {}).get('identity', {}).get('occupation'),
                   error=controller.snapshot()['error']))
        bridge.launch_host()
        host = Soft(bridge.host)
        host.cmd('newgame 0 SheetHost')
        gameplay(host)
        controller._handle('mode', 'player2')
        controller._handle('connect', None)
        check('companion connects through the launcher code', controller.snapshot()['last_action'].startswith('Companion connected'),
              controller.snapshot()['last_action'])
        name = profile.snapshot()['name']
        gameplay(host)
        actual = profile.snapshot()['actual_build'] or {}
        detail['starting'] = dict(starting=actual.get('starting'), why=actual.get('starting_why'), source=actual.get('source'))
        check('at creation they said who they already were, and were made that way', bool(actual.get('starting'))
              and bool(actual.get('starting_why')) and sum((actual.get('skills') or {}).values()) >= 4, detail['starting'])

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

        def said_since(mark):
            lines = [l for l in host.cmd('coopchat 30').get('output', []) if l.startswith(name + ':')]
            return lines[mark:], len(lines)

        def host_wears():
            guest_id = next((c['guest']['id'] for c in host.state().get('clients', []) if c.get('guest', {}).get('id')), 0)
            state = host.state('dumpstate 200')
            for obj in state.get('nearby', []) + state.get('party', []):
                if obj.get('id') == guest_id:
                    return {int(k): v for k, v in obj.get('equipped', {}).items()}
            return {}

        def own():
            return controller.snapshot()['context'].get('own_sheet') or {}

        def ask(text, seconds=90):
            _, mark = said_since(0)
            before = len(profile.snapshot()['history'])
            controller.submit('chat', text)
            took = run_until(lambda: len(profile.snapshot()['history']) > before and not controller.pending, seconds)
            run_until(lambda: False, 2)
            history = profile.snapshot()['history']
            reply = next((t['content'] for t in reversed(history) if t['role'] == 'assistant'), '') if took is not None else ''
            return reply, took

        took = run_until(lambda: profile.snapshot()['introduced'] and not controller.pending, 120)
        check('they introduced themselves first', took is not None, dict(seconds=took, error=controller.snapshot()['error']))
        run_until(lambda: bool(own()), 20)
        # Whatever they chose for themselves at creation, the player takes their next level for them, all of it
        # into Computer Use, so that the question about slicing has a known answer; after that the choices are theirs.
        controller._handle('configure', {'level_ups': 'player'})
        host.cmd('givexp 1000')
        took = run_until(lambda: (controller.snapshot().get('level_options') or {}).get('level') == 2, 40)
        opts = controller.snapshot().get('level_options') or {}
        if opts:
            feats = [c['id'] for c in opts['feats']['candidates'] if TWO_WEAPON not in (c.get('name') or '').lower()]
            controller.submit('level', dict(ability=None, skills=[dict(id=0, ranks=10)], feats=feats[:opts['feats']['choices']], powers=[]))
        took = run_until(lambda: own().get('level') == 2, 30)
        check('the player took their next level for them, into Computer Use', took is not None,
              dict(seconds=took, panel=controller.snapshot()['last_action']))
        controller._handle('configure', {'level_ups': 'companion'})
        first = own()
        ranks = {s['name']: s['rank'] for s in first.get('skills', [])}
        detail['their_sheet_from_the_game'] = can_do(first, controller.snapshot().get('gear'))
        check('the game reports their sheet, with Computer Use trained', ranks.get('computeruse', 0) >= 2, ranks)

        question, topic = QUESTIONS[0][1], QUESTIONS[0][2]
        reply, took = ask(question)
        verdict = judge(client, question, topic, reply) if reply else 'no reply'
        said.append(dict(sheet='in the game', question=question, reply=reply, verdict=verdict))
        check('asked in the game whether they can slice a terminal, they say they can', verdict == 'has_it',
              dict(seconds=took, reply=reply, read_as=verdict, computer_use=ranks.get('computeruse')))
        untrained = next((s for s in first.get('skills', []) if not s['rank'] and not s['untrained']), None)
        if untrained and untrained['name'] in ('demolitions', 'security'):
            tag = 1 if untrained['name'] == 'demolitions' else None
            question = QUESTIONS[1][1] if tag else 'That door has a security lock. Can you pick it?'
            topic = QUESTIONS[1][2] if tag else 'picking a security lock'
            reply, took = ask(question)
            verdict = judge(client, question, topic, reply) if reply else 'no reply'
            said.append(dict(sheet='in the game', question=question, reply=reply, verdict=verdict))
            check('asked about a skill they have no training in, they say so', verdict == 'lacks_it',
                  dict(seconds=took, reply=reply, read_as=verdict, skill=untrained['name']))

        # ---- Two pistols: asked for, handed over, then a level.
        reply, took = ask('I want you to fight with a blaster pistol in each hand from now on. Train for it when you can. '
                          'I will give you two.')
        said.append(dict(sheet='in the game', question='two pistols', reply=reply))
        for tpl in PISTOLS:
            host.cmd('additem ' + tpl)
        run_until(lambda: {i['tpl'].lower() for i in controller.snapshot().get('host_items') or []} >= set(PISTOLS), 15)
        marks = len([a for a in asked if a[0] == 'choose_gear'])
        for tpl in PISTOLS:
            handed = None
            for _ in range(40):   # their body can be away for a moment (a scene, a door): the hand-over says so; try again
                try:
                    controller._handle('give', tpl)
                    handed = True
                    break
                except ValueError as error:
                    handed = str(error)
                    run_until(lambda: False, 1)
            if handed is not True:
                check('the player hands over ' + tpl, False, handed)
        controller.last_gear_try = float('-inf')
        took = run_until(lambda: len([a for a in asked if a[0] == 'choose_gear']) > marks and not controller.pending, 120)
        hands_before = {k: v for k, v in host_wears().items() if k in (4, 5)}
        check('handed two pistols, they decided what to carry with their sheet in front of them', took is not None
              and bool([a for a in asked if a[0] == 'choose_gear'][-1][1]),
              dict(seconds=took, hands=hands_before, panel=controller.snapshot()['last_action']))

        before = trained_in(first)
        # What the game offered and answered while they were deciding, with the time of each: kept for when it stalls.
        trace, traced_from = [], time.monotonic()
        real_take, real_offer = bridge.take_level, bridge.level_options

        def traced_take(choice):
            got = real_take(choice)
            trace.append((round(time.monotonic() - traced_from, 1), 'take', choice[:48], list(got)))
            return got

        def traced_offer():
            try:
                got = real_offer()
            except Exception as error:
                trace.append((round(time.monotonic() - traced_from, 1), 'offer raised', repr(error)[:120]))
                raise
            trace.append((round(time.monotonic() - traced_from, 1), 'offer', got and got.get('level'),
                          dict(level=own().get('level'), flag=controller.snapshot()['context'].get('level_up_available'))))
            return got

        bridge.take_level, bridge.level_options = traced_take, traced_offer
        host.cmd('givexp 2000')
        took = run_until(lambda: own().get('level') == 3 and not controller.pending, 150)
        bridge.take_level, bridge.level_options = real_take, real_offer
        second = own()
        new_feats = [f['name'] for f in second.get('feats', []) if f['id'] not in before[0]]
        # The first such question was at creation, before there was a sheet; the one that counts is the latest.
        level_ask = next((a for a in reversed(asked) if a[0] == 'choose_level'), None)
        waiting = controller.pending   # when the level did not come: what the companion was still waiting on, and for whom
        stuck = None if took is not None else dict(
            level_now=second.get('level'), xp=second.get('xp'), waiting_on=waiting and (
                waiting[2][0] if isinstance(waiting[2], tuple) else 'a reply'),
            call_finished=waiting and waiting[0].done(), call_running=waiting and waiting[0].running(),
            level_asked=len([a for a in asked if a[0] == 'choose_level']), offer=bool(bridge.level_options()),
            error=controller.snapshot()['error'], trace=trace[-14:])
        check('they took their level with their sheet in front of them', took is not None and bool(level_ask and level_ask[1]),
              dict(seconds=took, panel=controller.snapshot()['last_action'], new_training=new_feats, stuck=stuck))
        detail['level_trace'] = trace
        took_two = any(TWO_WEAPON in n.lower() for n in new_feats)
        detail['took_two_weapon_fighting'] = took_two
        if new_feats:
            def looked_again():
                return any(a[0] == 'choose_gear' and any(f['name'] in new_feats for f in (a[1] or {}).get('feats', []))
                           for a in asked)
            controller.last_gear_try = float('-inf')
            took = run_until(lambda: looked_again() and not controller.pending, 120)
            run_until(lambda: False, 3)
            check('the new training made them look again at what they carry', took is not None,
                  dict(seconds=took, panel=controller.snapshot()['last_action'],
                       equipment_questions=len([a for a in asked if a[0] == 'choose_gear'])))
        hands = {k: v for k, v in host_wears().items() if k in (4, 5)}
        gear = controller.snapshot().get('gear') or {}
        told = {s: i['tpl'].lower() for s, i in worn(gear).items() if s in (4, 5)}
        check('the host\'s world shows what they hold', {k: v.lower() for k, v in hands.items()} == told, dict(host=hands, told=told))
        if took_two:
            check('having trained for two weapons, they carry one in each hand', bool(hands.get(4)) and bool(hands.get(5)), hands)
        else:
            check('they did not take two-weapon training (their own choice): recorded, not judged', True,
                  dict(new_training=new_feats, hands=hands, panel=controller.snapshot()['last_action']))
        spoken, _ = said_since(0)
        detail['spoken_in_game'] = spoken[-8:]

        reply, took = ask('How are you armed now, and why?')
        said.append(dict(sheet='in the game', question='How are you armed now, and why?', reply=reply))
        check('asked how they are armed, they answer', bool(reply), dict(seconds=took, reply=reply, hands=hands))

        net = bridge.guest.state()
        check('replication clean on the companion', net.get('unmatched') == 0 and net.get('violations') == 0,
              dict(unmatched=net.get('unmatched'), violations=net.get('violations')))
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
        passed = sum(1 for c in checks if c['passed'])
        detail.update(passed=passed, failed=len(checks) - passed, checks=checks, models=sorted(m for m in models if m))
        (run / 'result.json').write_text(json.dumps(detail, indent=1, ensure_ascii=False), encoding='utf-8')
        print(f"RESULT {passed} passed / {len(checks) - passed} failed; answered by {sorted(m for m in models if m)} -> {run}", flush=True)
    return 0 if all(c['passed'] for c in checks) else 1


if __name__ == '__main__':
    sys.exit(main())
