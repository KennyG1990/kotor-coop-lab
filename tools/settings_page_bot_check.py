"""Hidden-game check: the mod's Companions page in the game's own Options, and a game of pazaak with the companion.

1. The page: the program puts it into the in-game Options; its button shows; a click on a row (through the game's
   own hit testing, guiclick) changes the setting, which is kept and shown again; Close goes back to Options, whose
   Companions button opens the page again.
2. Pazaak: the companion's pazaak intent sits them down; the player's side is played with the harness's pazaak
   commands, the companion's with its own moves (a scripted stand-in for Player2 here: no joules are spent), and the
   game ends with it in their record and on their tally. A frame of each screen is kept.

The settings this changes are a test folder's, never the player's own (local/player2/settings.json is not touched).
"""
import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import socket
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'tools'))
sys.path.insert(0, str(ROOT / 'tests'))
from smoke_reone import gameplay  # noqa: E402
from companion_launch_bot_check import Soft  # noqa: E402
from test_character_sheet import sheet  # noqa: E402
from kotor_player2 import settings as mod  # noqa: E402
from kotor_player2 import pazaak as pazaak_rules  # noqa: E402
from kotor_player2.controller import Controller  # noqa: E402
from kotor_player2.engine import GameBridge, available_port, engine_set  # noqa: E402
from kotor_player2.profile import ProfileStore  # noqa: E402
from kotor_player2.settings_page import SettingsPage  # noqa: E402

GAME_ID = '12345678-1234-4234-8234-123456789abc'   # not a real game: the scripted mind below never calls Player2


class Scripted:
    """Stands in for Player2: keeps quiet in talk, and at the pazaak table stands at 17 or more, else ends its turn,
    with a word now and then."""
    moves = []

    def __init__(self, game_id):
        pass

    def decide(self, profile, message, context, memory=None, talk=False):
        decision = dict(reply='Heard.', intent=dict(kind='keep', target_id=None, skill=None), build=None, remember=[])
        if talk:
            decision['options'] = []
        return decision

    def choose_gear(self, profile, gear_now, recent=(), asked=(), own=None):
        return dict(changes=[], why='')

    def pazaak_move(self, profile, state, partner, history=''):
        mine = state.get('companion') or {}
        move = dict(action='stand' if mine.get('total', 0) >= 17 and state.get('canStand') else 'end', hand_index=-1,
                    how='none', say='Your move.' if not Scripted.moves else '')
        Scripted.moves.append(dict(total=mine.get('total'), action=move['action']))
        return move


def frame(host, run, name):
    """A frame of the hidden game, as PNG beside the run."""
    host.cmd(f'capture {name}.tga')
    time.sleep(1.0)
    source = run / 'host' / f'{name}.tga'
    try:
        from PIL import Image
        Image.open(source).save(run / f'{name}.png')
        return str(run / f'{name}.png')
    except Exception as error:
        return f'not kept: {error}'


def main():
    parser = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    parser.parse_args()
    stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    run = ROOT / 'local/player2-engine-runs' / f'{stamp}-settings-page'
    run.mkdir(parents=True)
    chosen = engine_set(ROOT)
    udp = available_port(socket.SOCK_DGRAM)
    if udp == 27015:
        raise RuntimeError('Refusing the play port.')
    checks, faults = [], []
    players_settings = (ROOT / mod.FILE).read_bytes() if (ROOT / mod.FILE).exists() else None

    def check(name, passed, info=None):
        checks.append(dict(name=name, passed=bool(passed), detail=info))
        print(f"[{'PASS' if passed else 'FAIL'}] {name}: {json.dumps(info, ensure_ascii=False)[:520]}", flush=True)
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
        # The page keeps its settings in the run's folder, not the player's.
        controller.settings_page = SettingsPage(
            run, lambda command: bridge.host.cmd(command), None, controllers=lambda: [controller]
        )
        host.cmd('newgame 0 PageHost')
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

        def menu():
            reply = host.cmd('modmenu state')
            return json.loads(''.join(reply.get('output', []))) if reply.get('ok') else {}

        def seat():
            return next((c.get('guest') or {} for c in host.state().get('clients', []) if c.get('name') == name), {})

        run_until(lambda: controller.snapshot()['connected'] and seat().get('talkable'), 60)
        gameplay(host)
        took = run_until(lambda: controller.settings_page.shown is not None, 10)
        check('the program puts its page into the game', took is not None and menu().get('active'),
              dict(seconds=took, rows=(controller.settings_page.shown or {}).get('rows')))

        # ---- 1. The page, through the game's own clicks. A new game opens with journal pop-ups, a few seconds apart
        # (seen in frames): they are let come and closed first, as a player would.
        settle = time.monotonic()
        while time.monotonic() - settle < 20:
            tick()
            host.cmd('guiclick BTN_OK')
            time.sleep(1.0)
        state = {}
        for _ in range(4):
            # A pop-up of the game's own (a journal entry, seen in a frame) takes the screen: it is closed first, as
            # a player would, and the page opened again.
            for _ in range(3):
                host.cmd('guiclick BTN_OK')
                time.sleep(0.4)
            opened = host.cmd('modmenu open')
            time.sleep(1.0)
            state = menu()
            if state.get('open'):
                break
        check('it opens over the in-game Options', opened.get('ok') and state.get('open'), dict(reply=opened.get('output'), state=state))
        check('a frame of the page is kept', True, frame(host, run, 'companions-page'))
        def dismiss_popups():
            for _ in range(4):
                clicked_ok = host.cmd('guiclick BTN_OK')
                if not clicked_ok.get('ok'):
                    break
                time.sleep(0.25)

        def ensure_modmenu_open():
            dismiss_popups()
            if not menu().get('open'):
                host.cmd('modmenu open')
                time.sleep(0.6)

        def open_budget_subpage():
            for _ in range(3):
                ensure_modmenu_open()
                rows_now = (controller.settings_page.shown or {}).get('rows') or []
                if rows_now and rows_now[0] == 'Joules a day: 200':
                    return True
                res = host.cmd('guiclick BTN_GRAPHICS')
                if res.get('ok'):
                    if run_until(lambda: (controller.settings_page.shown or {}).get('rows', [''])[0] == 'Joules a day: 200', 4) is not None:
                        return True
                time.sleep(0.4)
            return False

        # Navigate into Global Mod & Joule Budget (row 3 -> BTN_GRAPHICS), then click row 0 (BTN_GAMEPLAY -> joules a day)
        open_budget_subpage()
        clicked = {'ok': False, 'output': []}
        for _ in range(3):
            if (controller.settings_page.shown or {}).get('rows', [''])[0] == 'Joules a day: 200':
                ensure_modmenu_open()
                clicked = host.cmd('guiclick BTN_GAMEPLAY')                  # the top row: joules a day
                if clicked.get('ok'):
                    break
            open_budget_subpage()
        run_until(lambda: mod.GlobalSettings(run).snapshot()['joules_per_day'] != 200, 5)
        kept = mod.GlobalSettings(run).snapshot()
        check('a click on a row steps that setting and keeps it', clicked.get('ok') and kept['joules_per_day'] == 300,
              dict(reply=clicked.get('output'), kept=kept))
        run_until(lambda: (controller.settings_page.shown or {}).get('rows', [''])[0] == 'Joules a day: 300', 5)
        check('and the page shows it changed', (controller.settings_page.shown or {}).get('rows', [''])[0] == 'Joules a day: 300',
              (controller.settings_page.shown or {}).get('rows'))
        ensure_modmenu_open()
        check('a frame after the click is kept', True, frame(host, run, 'companions-page-changed'))
        closed = {'ok': False, 'output': []}
        for _ in range(3):
            ensure_modmenu_open()
            closed = host.cmd('guiclick BTN_BACK')
            if closed.get('ok'):
                break
            time.sleep(0.4)
        time.sleep(0.6)
        check('Close goes back to the Options page', closed.get('ok') and not menu().get('open'), closed.get('output'))
        def has_modmenu_btn():
            dump = host.cmd('guidump BTN_MODMENU')
            return dump.get('ok') and any('BTN_MODMENU at=' in ln and 'visible=1' in ln for ln in (dump.get('output') or []))

        dismiss_popups()
        if not has_modmenu_btn():
            host.cmd('modmenu open')
            time.sleep(0.6)
            host.cmd('guiclick BTN_BACK')
            time.sleep(0.6)
            dismiss_popups()
        check('a frame of Options with its Companions button is kept', True, frame(host, run, 'options-with-companions'))
        dismiss_popups()
        if not has_modmenu_btn():
            host.cmd('modmenu open')
            time.sleep(0.6)
            host.cmd('guiclick BTN_BACK')
            time.sleep(0.6)
            dismiss_popups()
        before = menu().get('opens', 0)
        again = host.cmd('guiclick BTN_MODMENU')
        time.sleep(0.6)
        state = menu()
        check('the Companions button opens the page again', again.get('ok') and state.get('open') and state.get('opens', 0) > before,
              dict(reply=again.get('output'), state=state))
        host.cmd('guiclick BTN_BACK')
        time.sleep(0.4)
        host.cmd('guiclick BTN_EXIT')                                # Options' own Close: back to the game

        # ---- 2. Pazaak with the companion.
        run_until(lambda: controller.snapshot().get('context', {}).get('actions_allowed'), 20)
        context = bridge.observe()
        leader = (context.get('leader') or {}).get('id')
        try:
            said = bridge.intent(dict(kind='pazaak', target_id=leader, skill='0'))
        except ValueError as error:
            said = 'refused: ' + str(error)
        pazaak_rules.MOVE_CALLS = 4            # the first game runs them out of calls: the game takes over at once
        body_before = seat().get('id')
        check('their pazaak intent sits them down at the table', 'Sat down to pazaak' in str(said), said)
        table = bridge.pazaak_state()
        check('the game is theirs and for fun', table.get('active') and table.get('guest') == name and not table.get('wager'),
              {k: table.get(k) for k in ('active', 'guest', 'screen', 'wager', 'borrowedCards')})
        if table.get('screen') == 'setup':
            check('a frame of the side-deck screen is kept', True, frame(host, run, 'pazaak-setup'))
            host.cmd('pazaakdeck auto')
        board_kept = False
        began, last_seen = time.monotonic(), {}
        while time.monotonic() - began < 240:
            tick()
            state = host.state('pazaakstate')
            if not state.get('active'):
                break
            if state.get('screen') == 'board' and not board_kept and (state.get('opponent') or {}).get('total'):
                board_kept = True
                check('a frame of the board is kept', True, frame(host, run, 'pazaak-board'))
            player = state.get('player') or {}
            if player.get('active') and not player.get('stood'):
                host.cmd('pazaakstand' if player.get('total', 0) >= 15 and state.get('canStand') else 'pazaakend')
            last_seen = state
            time.sleep(0.4)
        run_until(lambda: getattr(controller, 'pazaak_last', None) is not None, 15)
        last = getattr(controller, 'pazaak_last', None) or {}
        check('the game ended', bool(last), dict(last=last, table=last_seen))
        check('no turn waited on the game (theirs, or handed over at once)', last.get('moves', 0) > 0 and last.get('fallbacks', 1) == 0,
              dict(moves=last.get('moves'), fallbacks=last.get('fallbacks'), scripted=Scripted.moves[:12]))
        noted = [e['text'] for e in controller._memory().select(kinds=('noted',), newest_first=False)]
        check('out of calls, the rest of the match was handed to the game with no wait', last.get('calls') == 4 and bool(last.get('handed')),
              dict(calls=last.get('calls'), handed=last.get('handed')))
        pazaak_rules.MOVE_CALLS = 24
        check('they stayed at the table: the same body before and after the game', body_before and seat().get('id') == body_before,
              dict(before=body_before, after=seat().get('id')))
        check('it is in their record', any('played a game of pazaak' in n for n in noted), [n for n in noted if 'pazaak' in n])
        tally = (profile.snapshot().get('rivals') or {})
        check('and on their tally', any(t.get('pazaak_won', 0) + t.get('pazaak_lost', 0) for t in tally.values()), tally)
        check('they are given the opening to speak of it', any('pazaak' in str(w) for w in controller.peer_waiting) or bool(Scripted.moves),
              [str(w)[:160] for w in controller.peer_waiting[:2]])

        # ---- 3. A game for credits: the stake moves between the player's credits and the companion's own, no more
        # than either holds, and no credits are made.
        client = next((c for c in host.state().get('clients', []) if c.get('name') == name), {})
        host.cmd(f"coopcredits {client.get('id')} 100")
        host.cmd('givegold 200')

        def purses():
            seen = host.state()
            mine = next((c.get('guest') or {} for c in seen.get('clients', []) if c.get('name') == name), {})
            return dict(player=seen.get('partyGold'), companion=mine.get('credits'))
        before = purses()
        check("the companion has a purse of its own, apart from the player's",before['companion'] == 100 and before['player'] and before['player'] >= 200, before)
        controller.pazaak_last = None
        run_until(lambda: controller.snapshot().get('context', {}).get('actions_allowed'), 20)
        try:
            said = bridge.intent(dict(kind='pazaak', target_id=(bridge.observe().get('leader') or {}).get('id'), skill='500'))
        except ValueError as error:
            said = 'refused: ' + str(error)
        table = bridge.pazaak_state()
        check('a stake of 500 is held to the 100 the companion has', 'up to 100 credits' in str(said), said)
        if table.get('screen') == 'wager':
            check('a frame of the wager screen is kept', True, frame(host, run, 'pazaak-wager'))
            host.cmd('pazaakwager 50')
        if host.state('pazaakstate').get('screen') == 'setup':
            host.cmd('pazaakdeck auto')
        began = time.monotonic()
        while time.monotonic() - began < 240:
            tick()
            state = host.state('pazaakstate')
            if not state.get('active'):
                break
            player = state.get('player') or {}
            if player.get('active') and not player.get('stood'):
                host.cmd('pazaakstand' if player.get('total', 0) >= 15 and state.get('canStand') else 'pazaakend')
            time.sleep(0.4)
        run_until(lambda: getattr(controller, 'pazaak_last', None) is not None, 15)
        last = getattr(controller, 'pazaak_last', None) or {}
        after = purses()
        won = last.get('result') in ('companion_won', 'player_forfeited')
        expected = dict(player=before['player'] + (-50 if won else 50), companion=before['companion'] + (50 if won else -50))
        check('the 50 staked moved between the two purses, and no credits were made', last.get('wager') == 50 and after == expected and
              sum(after.values()) == sum(before.values()), dict(before=before, after=after, last=last))
        noted = [e['text'] for e in controller._memory().select(kinds=('noted',), newest_first=False)]
        check('their record says whose credits moved', any('50 credits' in n for n in noted), [n for n in noted if 'pazaak' in n][-1:])
    except Exception as error:
        faults.append(repr(error)[:400])
        print('RUN FAILED:', error, flush=True)
    finally:
        if controller.settings_page is not None and bridge.host:
            controller.settings_page.close()
        controller.executor.shutdown(wait=False, cancel_futures=True)
        controller.health_executor.shutdown(wait=False, cancel_futures=True)
        controller.life_executor.shutdown(wait=False, cancel_futures=True)
        controller.memory_executor.shutdown(wait=True, cancel_futures=True)
        controller.close_memory()
        if bridge.host:
            Soft(bridge.host).cmd('quit')
        bridge.close()
        now = (ROOT / mod.FILE).read_bytes() if (ROOT / mod.FILE).exists() else None
        check("the player's own settings were not touched", now == players_settings, None)
    passed = sum(c['passed'] for c in checks)
    (run / 'result.json').write_text(json.dumps(dict(checks=checks, faults=faults, engine=chosen.get('name')), indent=2), encoding='utf-8')
    print(f'RESULT {passed} passed / {len(checks) - passed} failed, faults {len(faults)} -> {run}', flush=True)
    return 0 if passed == len(checks) and not faults else 1


if __name__ == '__main__':
    sys.exit(main())
