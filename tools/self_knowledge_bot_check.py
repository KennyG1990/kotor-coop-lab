"""Bot check: the companion knows its own sheet from the game, and what it learns changes how it is armed.

Runs the code Play-KotOR-Player2 runs (GameBridge, the controller's tick) with the selected engine
set, hidden, on a free UDP port and in disposable copies. Player2 is not called: a scripted mind
stands in for the model, so the check is about the game and the wiring, not about a model.

  they are made with skills and a first feat of their own choosing -> the game reports their sheet
  -> they level and take Two-Weapon Fighting -> the game reports the new training -> that reopens
  what they carry -> they end with a weapon in each hand.

  python tools/self_knowledge_bot_check.py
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
from test_character_sheet import GAME_ID, sheet as persona  # noqa: E402
from kotor_player2.build import can_do, trained_in, wearable, worn  # noqa: E402
from kotor_player2.controller import Controller  # noqa: E402
from kotor_player2.engine import GameBridge, available_port, engine_set  # noqa: E402
from kotor_player2.profile import ProfileStore  # noqa: E402

PISTOLS = ('g_w_blstrpstl001', 'g_w_blstrpstl002')   # two different pistols: one kind would stack
TWO_WEAPON = 'Two-Weapon Fighting'


def pistol(tpl):
    return (tpl or '').lower().startswith('g_w_blstrpstl')


def has(own, feat):
    return any(feat.lower() in (f.get('name') or '').lower() for f in (own or {}).get('feats', []))


class Mind:
    """Stands in for Player2. It wants a pistol in each hand, and only takes the second one up
    once the game's record of it says it has trained for that."""
    seen = []

    def __init__(self, game_id):
        pass

    def health(self):
        return 'scripted'

    def embed(self, texts):
        return [[1.0] + [0.0] * 255 for _ in texts]

    def decide(self, profile, message, context, memory=None, talk=False):
        Mind.seen.append(('decide', bool(context.get('own_sheet')), message[:260]))
        return dict(reply='Understood.', intent=dict(kind='keep', target_id=None, skill=None), build=None, remember=[])

    def choose_level(self, profile, options, recent=(), asked=(), own=None, gear=None, start=False):
        if start:
            # Who they already were: a slicer, and not yet someone who fights with two weapons.
            Mind.seen.append(('start', options))
            plain = [c['id'] for c in options['feats']['candidates'] if TWO_WEAPON.lower() not in (c.get('name') or '').lower()]
            return dict(ability=None, skills=[dict(id=0, ranks=4), dict(id=7, ranks=2)], feats=plain[:1], powers=[],
                        why='I kept the comm arrays alive on three ships. Machines I understand.')
        Mind.seen.append(('level', own, gear))
        wanted = [c['id'] for c in options['feats']['candidates'] if TWO_WEAPON.lower() in (c.get('name') or '').lower()]
        skill = next(s for s in options['skills']['list'] if s['cost'] == 1 and s['rank'] < s['cap'])
        return dict(ability=None, skills=[dict(id=skill['id'], ranks=10)], feats=wanted[:1], powers=[],
                    why='A pistol in each hand. I mean to learn it properly.')

    def choose_gear(self, profile, gear, recent=(), asked=(), own=None):
        Mind.seen.append(('gear', own))
        carried = [n for n, item in enumerate(wearable(gear), 1) if pistol(item['tpl'])]
        hands = [slot for slot in (4, 5) if not pistol(worn(gear).get(slot, {}).get('tpl'))]   # hands without a pistol
        if not has(own, TWO_WEAPON):
            hands = [h for h in hands if h == 4]
        changes = [dict(slot=slot, item=number) for slot, number in zip(hands, carried)]
        if not changes:
            return dict(changes=[], why='')
        return dict(changes=changes, why='One in each hand, as I trained.' if has(own, TWO_WEAPON) else
                    'One pistol. I have not trained for two.')


def main():
    stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    run = ROOT / 'local/player2-engine-runs' / f'{stamp}-selfknowledge'
    run.mkdir(parents=True)
    chosen = engine_set(ROOT)
    udp = available_port(socket.SOCK_DGRAM)
    if udp == 27015:
        raise RuntimeError('Refusing the play port.')
    checks = []
    detail = dict(run=str(run), engine=chosen['name'], engine_sha256=chosen['sha256'])

    def check(name, passed, info=None):
        checks.append(dict(name=name, passed=bool(passed), detail=info))
        print(f"[{'PASS' if passed else 'FAIL'}] {name}: {json.dumps(info, ensure_ascii=False)[:520]}", flush=True)
        return bool(passed)

    profile = ProfileStore(run / 'profile.json')
    profile.configure({'game_client_id': GAME_ID})
    profile.set_sheet(persona())
    profile.mark_introduced()
    bridge = GameBridge(ROOT, profile, host_port=udp, visible=False, host_runtime=run / 'host', guest_runtime=run / 'guest')
    controller = Controller(ROOT, profile, bridge=bridge, client_factory=Mind)
    faults = []
    try:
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

        # ---- 0. Who they already were: chosen by them when their body was made.
        actual = profile.snapshot()['actual_build'] or {}
        started = next((c[1] for c in Mind.seen if c[0] == 'start'), None)
        check('at creation they were asked what a new character may choose', bool(started) and started['level'] == 1
              and started['skills']['points'] >= 4 and started['feats']['choices'] >= 1, started and dict(
                  cls=started['className'], points=started['skills']['points'], feats=started['feats']['choices'],
                  caps=sorted({s['cap'] for s in started['skills']['list']}), recommended=started['recommended']))
        check('their body was made with what they chose', actual.get('source') == 'quick creation with a chosen first level'
              and (actual.get('skills') or {}).get('Computer Use') == 4, dict(starting=actual.get('starting'), why=actual.get('starting_why')))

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

        def host_wears():
            guest_id = next((c['guest']['id'] for c in host.state().get('clients', []) if c.get('guest', {}).get('id')), 0)
            state = host.state('dumpstate 200')
            for obj in state.get('nearby', []) + state.get('party', []):
                if obj.get('id') == guest_id:
                    return {int(k): v for k, v in obj.get('equipped', {}).items()}
            return {}

        def own():
            return controller.snapshot()['context'].get('own_sheet')

        # ---- 1. The game reports what they are.
        took = run_until(lambda: bool(own()), 30)
        first = own() or {}
        ranks = {s['name']: s['rank'] for s in first.get('skills', [])}
        check('the game\'s own record shows the skills they started with', ranks.get('computeruse') == 4 and ranks.get('treatinjury', 0) >= 2
              and sum(ranks.values()) >= 6, ranks)
        check('every point a new character has was spent, none beyond', bool(started) and sum(
            r * next(s['cost'] for s in started['skills']['list'] if s['name'] == n) for n, r in ranks.items()) == started['skills']['points'],
            dict(points=started and started['skills']['points'], ranks=ranks))
        record = [e['text'] for e in controller.record.select(kinds=('level',), newest_first=False)] if controller.record else []
        check('how they came by it is in their record', any('came into this journey already able' in t and 'Machines I understand' in t
                                                           for t in record), record[:1])
        check('the game reports their sheet to the companion', took is not None, dict(
            seconds=took, classes=first.get('classes'), level=first.get('level'),
            abilities={a['name']: a['score'] for a in first.get('abilities', [])},
            skills={s['name']: [s['rank'], s['value'], s['untrained']] for s in first.get('skills', [])}))
        check('in the game\'s own names: a class, six abilities, eight skills, feats', bool(first) and first['classes'][0]['name']
              and first['level'] == 1 and len(first['abilities']) == 6 and len(first['skills']) == 8 and len(first['feats']) >= 3
              and all(f['name'] for f in first['feats']), [f['name'] for f in first.get('feats', [])])
        told = bridge.guest.state().get('sheet', {})
        check('it is the sheet the host sent: the same level', told.get('level') == first.get('level'),
              dict(host_sent=told.get('level'), reported=first.get('level')))
        reply = host.cmd('coopsheet')
        check('the command is the guest seat\'s own: a host has none', not reply.get('ok'), reply.get('output'))
        check('the stale creation-time build is no longer what they are told', 'classes_and_skills' not in controller.snapshot()['context'])
        text = can_do(first, controller.snapshot().get('gear'))
        detail['what_they_are_told_at_level_1'] = text
        check('as the model reads it: ranks against the most possible at their level', '4 is the most anyone of your experience can have' in text
              and 'Computer Use: 4, as trained as anyone of your experience can be' in text
              and 'TRAINING YOU HAVE' in text and not has(first, TWO_WEAPON), text[:420])
        check('what cannot be tried untrained is said from the game\'s own table', any(
            not s['untrained'] for s in first['skills']), [s['name'] for s in first['skills'] if not s['untrained']])

        # ---- 2. Handed two pistols before they have trained for two.
        for tpl in PISTOLS:
            host.cmd('additem ' + tpl)
        run_until(lambda: {i['tpl'].lower() for i in controller.snapshot().get('host_items') or []} >= set(PISTOLS), 15)
        for tpl in PISTOLS:
            controller._handle('give', tpl)
        controller.last_gear_try = float('-inf')
        took = run_until(lambda: pistol(host_wears().get(4)) and not controller.pending, 60)
        gear_calls = [c for c in Mind.seen if c[0] == 'gear']
        check('untrained for two, they take up one pistol', took is not None and host_wears().get(5, '') == '',
              dict(seconds=took, host_world=host_wears(), panel=controller.snapshot()['last_action']))
        check('the choice was made with their sheet in front of them', bool(gear_calls) and bool(gear_calls[-1][1])
              and not has(gear_calls[-1][1], TWO_WEAPON), dict(calls=len(gear_calls)))
        run_until(lambda: False, 22)   # longer than their own pacing
        check('nothing new: they do not think about it again', len([c for c in Mind.seen if c[0] == 'gear']) == len(gear_calls),
              len([c for c in Mind.seen if c[0] == 'gear']))

        # ---- 3. They level, and take Two-Weapon Fighting.
        before = trained_in(own())
        host.cmd('givexp 1000')
        took = run_until(lambda: (own() or {}).get('level') == 2 and not controller.pending, 90)
        second = own() or {}
        level_calls = [c for c in Mind.seen if c[0] == 'level']
        check('they took their level with their sheet and what they wear in front of them', took is not None and bool(level_calls)
              and bool(level_calls[0][1]) and pistol(worn(level_calls[0][2] or {}).get(4, {}).get('tpl')),
              dict(seconds=took, panel=controller.snapshot()['last_action']))
        check('the game now records the training they chose', has(second, TWO_WEAPON) and trained_in(second) != before,
              [f['name'] for f in second.get('feats', []) if f['id'] not in before[0]])
        spent = {s['name']: (f['rank'], s['rank']) for s, f in zip(second.get('skills', []), first.get('skills', [])) if s['rank'] != f['rank']}
        check('and the skill they worked on', bool(spent), spent)
        text = can_do(second, controller.snapshot().get('gear'))
        detail['what_they_are_told_at_level_2'] = text
        check('as the model reads it now', 'You are a level 2' in text and TWO_WEAPON in text
              and '5 is the most anyone of your experience can have' in text, text[-420:])

        # ---- 4. The new training reopens how they are armed.
        controller.last_gear_try = float('-inf')
        took = run_until(lambda: pistol(host_wears().get(5)) and not controller.pending, 60)
        gear_calls = [c for c in Mind.seen if c[0] == 'gear']
        check('new training made them look again at what they carry', took is not None and has(gear_calls[-1][1], TWO_WEAPON),
              dict(seconds=took, calls=len(gear_calls)))
        check('the host\'s world shows a pistol in each hand', pistol(host_wears().get(4)) and pistol(host_wears().get(5))
              and host_wears().get(4) != host_wears().get(5), host_wears())
        record = [e['text'] for e in controller.record.select(kinds=('level', 'noted'), newest_first=False)] if controller.record else []
        check('the level and the change of arms are in their record', any(TWO_WEAPON in t for t in record)
              and any('off hand' in t for t in record), record[-4:])
        calls = len(gear_calls)
        run_until(lambda: False, 22)
        check('and then their mind is made up again', len([c for c in Mind.seen if c[0] == 'gear']) == calls, calls)

        # ---- 5. A reply is asked for with the sheet.
        controller.submit('chat', 'Can you slice that terminal?')
        took = run_until(lambda: any(c[0] == 'decide' for c in Mind.seen) and not controller.pending, 30)
        check('a reply is asked for with their sheet', took is not None and any(c[0] == 'decide' and c[1] for c in Mind.seen),
              Mind.seen[-1][:2])

        # ---- 6. Doing: they try a lock through their own intent, and the game's answer is what they are told.
        run_until(lambda: False, 2)
        shut = [o for o in controller.snapshot()['context'].get('nearby', []) if o.get('locked')]
        detail['locked_things_nearby'] = [dict(id=o['id'], name=o.get('name') or o.get('tag'), type=o.get('type')) for o in shut]
        if shut:
            target = shut[0]
            security = next(s for s in (own() or {}).get('skills', []) if s['name'] == 'security')
            said = bridge.intent(dict(kind='use_skill', target_id=target['id'], skill='security'))
            took = run_until(lambda: not getattr(bridge, 'last_attempt', None) and any(
                c[0] == 'decide' and c[2].startswith('[What happened') for c in Mind.seen) and not controller.pending, 40)
            noted = [e['text'] for e in controller.record.select(kinds=('noted',), newest_first=False) if 'tried Security on' in e['text']]
            told = [c[2] for c in Mind.seen if c[0] == 'decide' and c[2].startswith('[What happened')]
            check('they tried a lock, and the game\'s own answer went into their record and was told to them', took is not None
                  and bool(noted) and bool(told), dict(seconds=took, security=[security['rank'], security['untrained']],
                                                       sent=said, record=noted[-1:], told=told[-1:]))
        else:
            print('[NOTE] nothing locked stands near them here: trying a lock was not exercised', flush=True)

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
            Soft(bridge.host).cmd('quit')  # a test host is ours to stop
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
