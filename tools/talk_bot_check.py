"""Bot check: talking to the companion through the game's own conversation screen.

Runs the same code Play-KotOR-Player2 runs (GameBridge, the controller's tick) with the selected engine
set, hidden, on a free UDP port and in disposable copies. The companion's words come from a script here,
so no Player2 call is made: what is under test is the screen, the options and the game's own rules.

  1. clicking the companion opens the game's conversation screen with their line and the options
  2. an option that needs a Force power is not offered to a character without it (the game's own script)
  3. picking an option makes the player's character say the full line; the answer follows on the screen
  4. [Persuade] is ruled by the game's own script with the player's real Persuade: it never passes at
     nothing, always passes when the skill is above the character's ceiling
  5. with Affect Mind the [Force Persuade] option appears and works
  6. "Say something else" takes a typed line and the answer comes back to the screen
  7. leaving ends it; the companion's own client is never held; a seat not marked cannot be talked to

  python tools/talk_bot_check.py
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
from test_character_sheet import sheet  # noqa: E402
from kotor_player2 import talk  # noqa: E402
from kotor_player2.controller import Controller  # noqa: E402
from kotor_player2.engine import GameBridge, available_port, engine_set  # noqa: E402
from kotor_player2.profile import ProfileStore  # noqa: E402
from kotor_player2.settings_page import SettingsPage  # noqa: E402

GAME_ID = '12345678-1234-4234-8234-123456789abc'   # not a real game: the scripted mind below never calls Player2
OPTIONS = [
    dict(label='Ask about her past', line='You never talk about where you came from. What happened before the ship?', attempt='none', hard='easy'),
    dict(label='Come to the lower city', line='I need you down there with me. Trust me on this.', attempt='persuade', hard='medium'),
    dict(label='You will give me the datapad', line='You want to give me the datapad.', attempt='force_persuade', hard='easy'),
]


class Scripted:
    """Stands in for Player2: numbered replies, the same options every time, and a note of what it was asked."""
    asked = []

    def __init__(self, game_id):
        pass

    def decide(self, profile, message, context, memory=None, talk=False):
        Scripted.asked.append(dict(message=message, talk=talk, note=(memory or {}).get('talk', '')))
        decision = dict(reply=f'This is answer {len(Scripted.asked)}, spoken on the game\'s own screen.',
                        intent=dict(kind='keep', target_id=None, skill=None), build=None, remember=[])
        if talk:
            decision['options'] = [dict(o) for o in OPTIONS]
        return decision


def main():
    stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    run = ROOT / 'local/player2-engine-runs' / f'{stamp}-talk'
    run.mkdir(parents=True)
    chosen = engine_set(ROOT)
    udp = available_port(socket.SOCK_DGRAM)
    if udp == 27015:
        raise RuntimeError('Refusing the play port.')
    checks, faults = [], []
    detail = dict(run=str(run), engine=chosen['name'], engine_sha256=chosen['sha256'])

    def check(name, passed, info=None):
        checks.append(dict(name=name, passed=bool(passed), detail=info))
        print(f"[{'PASS' if passed else 'FAIL'}] {name}: {json.dumps(info, ensure_ascii=False)[:420]}", flush=True)
        return bool(passed)

    profile = ProfileStore(run / 'profile.json')
    profile.configure({'game_client_id': GAME_ID, 'long_memory': 'keyword', 'reads_you': 'words'})
    profile.set_sheet(sheet())
    profile.mark_introduced()
    bridge = GameBridge(ROOT, profile, host_port=udp, visible=False, host_runtime=run / 'host', guest_runtime=run / 'guest')
    controller = Controller(ROOT, profile, bridge=bridge, client_factory=Scripted)
    try:
        name = profile.snapshot()['name']
        bridge.launch_host()
        host = Soft(bridge.host)
        controller.settings_page = SettingsPage(
            run, lambda command: bridge.host.cmd(command), None, controllers=lambda: [controller]
        )
        host.cmd('newgame 0 TalkHost')
        gameplay(host)
        controller._handle('mode', 'player2')
        controller._handle('connect', None)
        gameplay(host)

        def tick():
            try:
                controller.tick()
            except Exception as error:
                faults.append(repr(error)[:300])

        def run_until(done, seconds, pump=True):
            began = time.monotonic()
            while time.monotonic() - began < seconds:
                tick()
                if done():
                    return round(time.monotonic() - began, 1)
                time.sleep(0.1)
            return None

        def seat():
            return next((c.get('guest') or {} for c in host.state().get('clients', []) if c.get('name') == name), {})

        def screen():
            state = host.state('dumpstate')
            return state.get('screen'), state.get('conversation') or {}

        def labels():
            return [r['text'] for r in screen()[1].get('replies', [])]

        def choosing(opened):
            state = host.state('talkstate')
            # One more than the exchanges counted here: the first screen is the one that holds from the click
            # until their answer comes ("(they turn to you.)").
            return state.get('opened') == opened + 1 and state.get('choosing')

        def pick(label_start):
            """Click the reply whose text starts so, as the player would."""
            rows = labels()
            row = next(i for i, text in enumerate(rows) if text.startswith(label_start))
            return host.cmd(f'pickreply {row}')

        run_until(lambda: controller.snapshot()['connected'] and seat().get('talkable'), 30)
        stats = host.state('conversationstats')
        check('the engine reports what the game\'s conversation checks read', {'persuade', 'level', 'affectMind', 'dominateMind', 'tag'} <= set(stats), stats)
        check('the companion\'s seat is marked as one that can be talked to', seat().get('talkable') is True and seat().get('talkRequests') == 0, seat())
        body = seat()['id']

        # ---- 1 and 2. Clicking them opens the game's own screen.
        reply = host.cmd(f'click {body} now')
        took = run_until(lambda: choosing(1), 20)
        shown, conversation = screen()
        check('clicking the companion opens the game\'s conversation screen', took is not None and shown == 'conversation'
              and conversation.get('dialog') == 'p2talk', dict(seconds=took, click=reply.get('output'), screen=shown, dialog=conversation.get('dialog'),
                   panel=controller.snapshot()['last_action'], talk=controller.talk, faults=faults[:2], seat=seat().get('talkRequests')))
        check('their line is on it, and the conversation is with them', conversation.get('text', '').startswith('This is answer 1')
              and conversation.get('owner') == body, dict(text=conversation.get('text'), owner=conversation.get('owner'), companion=body))
        rows = labels()
        check('the reply list shows the options, a way to type and a way to leave — with zero meta settings and no empty-bag Give row',
              rows[:2] == ['Ask about her past', '[Persuade] Come to the lower city']
              and rows[-2:] == [talk.SAY_SOMETHING_ELSE, talk.LEAVE]
              and talk.GIVE not in rows
              and not any('How we work together' in r for r in rows)
              and len(rows) <= talk.ROWS, rows)
        host.cmd('selectleader')
        host.cmd('additem g_i_medeqpmnt01')   # once the player carries an item, [Give them something] appears dynamically!
        check('a Force option is not offered to a character without the power', not any('Force Persuade' in r for r in rows), rows)
        check('they were asked as someone turned to, not with words put in the player\'s mouth', talk.is_turn_to_talk(Scripted.asked[0]['message']))

        # The companion's own client is never held by this conversation.
        own = bridge.observe().get('own') or {}
        stood = seat().get('position')
        if own.get('pos'):
            bridge.guest.cmd('coopmove %.2f %.2f %.2f' % (own['pos'][0] + 1.5, own['pos'][1], own['pos'][2]))
        began = time.monotonic()
        while time.monotonic() - began < 6 and seat().get('position') == stood:
            time.sleep(0.2)
        check('while it is up, their own client is still free to act', seat().get('position') != stood,
              dict(stood=stood, now=seat().get('position'), screen=screen()[0]))
        check('and their client is not shown a conversation it does not have', bridge.guest.state('dumpstate').get('screen') != 'conversation',
              bridge.guest.state('dumpstate').get('screen'))

        # ---- 3. An ordinary option: the full line is said, and the answer follows.
        pick('Ask about her past')
        said = None
        began = time.monotonic()
        while time.monotonic() - began < 5 and not said:
            text = screen()[1].get('text', '')
            if text.startswith('You never talk'):
                said = dict(text=text, speaker=screen()[1].get('speaker'))
            tick()
            time.sleep(0.05)
        check('picking it makes the player\'s character say the full line', bool(said), said)
        took = run_until(lambda: choosing(2), 25)
        check('the companion is given the full line, not the label', len(Scripted.asked) >= 2 and Scripted.asked[1]['message'] == OPTIONS[0]['line']
              and Scripted.asked[1]['note'] == '', Scripted.asked[1:2])
        check('and their answer comes on the same screen with new options', took is not None and screen()[1].get('text', '').startswith('This is answer 2'),
              dict(seconds=took, text=screen()[1].get('text')))

        # ---- 4. [Persuade], by the game's own rule.
        # The console acts on whoever is selected, and the click above selected the companion.
        host.cmd('selectleader')
        host.cmd('setskill 4 -1')   # skill 4 is Persuade; with this character's Charisma that leaves 1 of a ceiling of 6
        pick('[Persuade]')
        took = run_until(lambda: choosing(3), 25)
        check('with too little Persuade, a medium attempt fails (the game\'s table gives it no chance)',
              'it did not work on you' in Scripted.asked[2]['note'], dict(note=Scripted.asked[2]['note'][:60]))
        host.cmd('selectleader')
        host.cmd('setskill 4 40')
        pick('[Persuade]')
        took = run_until(lambda: choosing(4), 25)
        check('with Persuade above the character\'s ceiling it always passes', 'it worked on you this time' in Scripted.asked[3]['note'],
              dict(stats=host.state('conversationstats'), note=Scripted.asked[3]['note'][:90]))
        notes = [e['text'] for e in controller.record.select(kinds=('noted',), newest_first=False)]
        check('both attempts are in their record with how the game ruled', sum('tried to persuade' in t for t in notes) == 2
              and any('It did not work.' in t for t in notes) and any('It worked.' in t for t in notes), notes)

        # ---- 5. With the power, the Force option appears and works.
        host.cmd('selectleader')
        host.cmd('addspell 6')   # Affect Mind
        stats = host.state('conversationstats')
        pick('Ask about her past')
        took = run_until(lambda: choosing(5), 25)
        rows = labels()
        check('with Affect Mind the [Force Persuade] option and dynamic [Give them something] row are offered',
              stats.get('affectMind') is True
              and any(r.startswith('[Force Persuade]') for r in rows)
              and talk.GIVE in rows, rows)
        pick('[Force Persuade]')
        took = run_until(lambda: choosing(6), 25)
        check('and it works without a roll, as in the game', 'with the Force, and it took hold' in Scripted.asked[-1]['note'], Scripted.asked[-1]['note'][:100])

        # ---- 6. Say something else: type, and the answer returns to the screen.
        host.cmd('capture talk-screen.tga')  # the conversation screen with its reply list, for a person to look at
        run_until(lambda: False, 1.5)
        pick(talk.SAY_SOMETHING_ELSE)
        run_until(lambda: (controller.talk or {}).get('phase') == 'typing' and screen()[0] == 'in_game', 10)
        check('"Say something else" closes the list and waits for a typed line', (controller.talk or {}).get('phase') == 'typing'
              and screen()[0] == 'in_game', dict(talk=controller.talk, screen=screen()[0]))
        asked_before = len(Scripted.asked)
        # The chat box must have been opened for them: the line is typed key by key, as a player would, with no
        # key pressed first to open it. (Typed into a game with no box open, these keys would be the game's own
        # hotkeys and the closing Enter would open an empty box: nothing would be said.)
        boxed = run_until(lambda: (controller.talk or {}).get('box'), 8)
        bridge.guest.cmd('coopsay This is a line of the companion\'s own length in the chat, to see that it can be read.')
        for key in 'hello':
            host.cmd('key ' + key)
        host.cmd('capture chat-box.tga')     # the player's view with the box open and a word typed, for a person to look at
        run_until(lambda: False, 1.5)
        host.cmd('key Enter')
        took = run_until(lambda: choosing(7), 30)
        said = Scripted.asked[asked_before]['message'] if len(Scripted.asked) > asked_before else None
        check('the chat box was opened for them, and the line typed into it is answered on the screen again',
              boxed is not None and took is not None and said == 'hello',
              dict(box_after=boxed, seconds=took, asked=said, text=screen()[1].get('text', '')[:50]))

        # ---- 6b. Leaving conversation, then changing companion settings via Options -> Companions (modmenu).
        pick(talk.LEAVE)
        took = run_until(lambda: controller.talk is None and screen()[0] == 'in_game', 15)
        check('leaving ends the conversation', took is not None, dict(seconds=took, screen=screen()[0]))
        asked_before = len(Scripted.asked)
        run_until(lambda: controller.settings_page.shown is not None, 8)
        for _ in range(3):
            host.cmd('guiclick BTN_OK')
            time.sleep(0.3)
        opened_menu = host.cmd('modmenu open')
        time.sleep(0.8)
        host.cmd('guiclick BTN_GAMEPLAY')   # Row 0: Autonomy & Combat >
        took_sub = run_until(
            lambda: (controller.settings_page.shown or {}).get('rows', [''])[0].startswith('What they wear:'), 6
        )
        host.cmd('capture settings-screen.tga')
        check('Options -> Companions opens Autonomy & Combat sub-page for this companion',
              opened_menu.get('ok') and took_sub is not None,
              dict(seconds=took_sub, rows=(controller.settings_page.shown or {}).get('rows')))
        host.cmd('guiclick BTN_GAMEPLAY')   # Row 0: What they wear -> you choose
        took_eq = run_until(lambda: profile.snapshot()['equipment'] == 'player', 6)
        notes_now = [e['text'] for e in controller.record.select(kinds=('noted',), newest_first=False)]
        check('clicking a companion setting in Options -> Companions updates profile & memory with zero LLM calls',
              took_eq is not None
              and profile.snapshot()['equipment'] == 'player'
              and any(f'decided to choose what {name} wears' in t for t in notes_now)
              and len(Scripted.asked) == asked_before,
              dict(seconds=took_eq, equipment=profile.snapshot()['equipment'], rows=(controller.settings_page.shown or {}).get('rows')))
        host.cmd('guiclick BTN_BACK')
        time.sleep(0.4)
        host.cmd('guiclick BTN_EXIT')
        run_until(lambda: screen()[0] == 'in_game', 8)
        run_until(lambda: False, 2)
        check('and nothing more is asked of the companion', len(Scripted.asked) == asked_before, len(Scripted.asked))
        host.cmd(f'cooptalkable {name} 0')
        before = seat().get('talkRequests')
        host.cmd(f'click {body} now')
        time.sleep(1.0)
        check('a seat that is not marked cannot be talked to this way', seat().get('talkRequests') == before and screen()[0] == 'in_game',
              dict(before=before, after=seat().get('talkRequests'), screen=screen()[0]))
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
        detail.update(passed=passed, failed=len(checks) - passed, checks=checks, asked=Scripted.asked)
        (run / 'result.json').write_text(json.dumps(detail, indent=1, ensure_ascii=False), encoding='utf-8')
        print(f'RESULT {passed} passed / {len(checks) - passed} failed -> {run}', flush=True)
    return 0 if all(c['passed'] for c in checks) else 1


if __name__ == '__main__':
    sys.exit(main())
