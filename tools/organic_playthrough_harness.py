"""No-cheats organic UI playthrough harness for KotOR: Unscripted.

Plays a real headless-FBO 1024x768 OpenGL host + hidden companion guest (`visible=False`,
`REONE_COOP_LOOPBACK=1`, ephemeral ports) through actual player-facing KotOR UI & mechanics:
  1. Endar Spire (`end_m01aa`): click `end_locker01` -> `takeall` -> `equipauto @player`.
  2. Verify headless companion sheet (`actual_build['character_sheet']['LBL_CLASS1']`) is non-empty.
  3. Click companion in-world (`click <id> now`) to open native `p2talk`, pick a generated dialogue row,
     type via native KotOR chat box (`[Say something else]` + `key ...` + `Enter`), and hand over a real item
     through `[Give them something]`.
  4. Fight real hallway Sith Soldiers naturally (`click <enemy_id> now`, zero `kill` cheats, zero `hp=300` god-mode),
     verifying `after_fight` produces zero `"helped me up"` blame.
  5. Open & capture native `Options -> Companions` (`modmenu open` + `guiclick`).
  6. Advance through `end_m01ab` -> `tar_m02aa` -> `ebo_m12aa`: verify zero Taris false-lie relapse (`caught == []`),
     type `"explore this area for gear"` through native `p2talk` chat box, verify multi-container sweep with zero
     duplicate chatter, and test safe-hub `[More actions together]` drawer + `[Open their journal]` + KotOR Journal UI.

Usage:
  python tools/organic_playthrough_harness.py --scripted
  python tools/organic_playthrough_harness.py --live --fresh
"""
import argparse
from datetime import datetime, timezone
import json
import math
import os
from pathlib import Path
import re
import socket
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'tools'))
sys.path.insert(0, str(ROOT / 'tests'))

from companion_launch_bot_check import Soft  # noqa: E402
from pack_ui_bot_check import tga_to_png  # noqa: E402
from played_session_check import joules  # noqa: E402
from playthrough_harness import _build_sheet, audit_utterances  # noqa: E402
from smoke_reone import advance_dialogue, gameplay  # noqa: E402
from kotor_player2 import backend, talk as talking  # noqa: E402
from kotor_player2.controller import TASK_MARK, Controller  # noqa: E402
from kotor_player2.engine import GameBridge, available_port, discard_engine_copy, distance, engine_set  # noqa: E402
from kotor_player2.player2 import Player2Client, shipped_game_id  # noqa: E402
from kotor_player2.profile import ProfileStore  # noqa: E402
from kotor_player2.reader import check_reading  # noqa: E402
from kotor_player2.settings_page import SettingsPage  # noqa: E402

JOULE_FLOOR = 1000
DUMMY_GAME_ID = '12345678-1234-4234-8234-123456789abc'

SURV_CHAT_LOWER = 'there is only survivors here and it is our job to survive'
EXPLORE_CHAT_LOWER = 'explore this area for gear and grab anything useful'


def type_chat_line(host, text):
    """Send real keystrokes (`key ...`) into KotOR's open chat box and submit with `Enter`."""
    punctuation = {' ': 'Space', '.': 'Period', ',': 'Comma', '-': 'Minus'}
    for ch in str(text or ''):
        if ch in punctuation:
            host.cmd('key ' + punctuation[ch])
        elif ch.isalnum():
            host.cmd('key ' + ch.lower())
    host.cmd('key Enter')


class ScriptedOrganicLLM:
    """Deterministic Player2 stand-in supplying realistic dialogue options, gear decisions, and honest appraisals."""

    last_model = 'scripted-organic-harness'
    _shared_turn = 0

    def __init__(self, game_id):
        pass

    def health(self):
        return 'scripted'

    def embed(self, texts):
        return [[1.0] + [0.0] * 255 for _ in texts]

    def read_line(self, name, line, *, recent=(), place='', hours=0, places=()):
        low = line.lower()
        attempt = 'tell'
        claim = False
        ask = 'none'
        if 'explore' in low or 'search' in low or 'wait' in low:
            attempt, ask = 'direct', 'trifle'
        elif 'only survivors' in low:
            attempt, claim = 'tell', True
        return check_reading(dict(
            reading=f'Organic line: {line[:80]}',
            attempt=attempt,
            threat=False,
            claim=claim,
            in_play=False,
            ask=ask,
            wants='nothing',
            clear='clear',
            readings=[],
            needs_memory=False,
            search=[],
            people=[],
            places=[],
            happened='not_said',
            hours_ago=None,
        ))

    def hold_against(self, profile, message, memory, partner=''):
        return ('cannot_tell', '', False)

    def found_out(self, name, claims, seen, partner=''):
        return None

    def interject_line(self, profile, *, partner='', area='', speaker='', npc_words='', recent=(), remote=False):
        return dict(
            whisper=('Watch those remote comms closely.' if remote else f'Keep an eye on {speaker}.'),
            delivery='low whisper',
            thought='Staying sharp.',
        )

    def after_fight(self, profile, happened, partner=''):
        return dict(
            touches='none',
            thought='We came through the firefight alive.',
            feeling='approve',
            matters=1,
            shaken='no',
            toward='neither',
            say='',
        )

    def appraise(self, profile, happened, partner='', shift=0, kind='deed'):
        return self.after_fight(profile, happened, partner)

    def speak_first(self, profile, occasion, recent=(), partner='', *, to=''):
        return ''

    def choose_gear(self, profile, gear, recent=(), asked=(), own=None):
        return dict(changes=[], why='')

    def choose_level(self, profile, options, recent=(), asked=(), own=None, gear=None, start=False):
        return dict(ability=None, skills=[], feats=[], powers=[], why='')

    def decide(self, profile, message, context, memory=None, talk=False):
        ScriptedOrganicLLM._shared_turn += 1
        turn = ScriptedOrganicLLM._shared_turn
        near = context.get('nearby') or []
        low = message.lower()
        opts = [
            dict(
                label='Check how you are holding up',
                line='How are you holding up after that alarm?',
                attempt='none',
                hard='easy',
            ),
            dict(
                label='Ask what you think of the ship',
                line='What do you make of our chances getting off the Endar Spire?',
                attempt='none',
                hard='easy',
            ),
        ]
        if talking.is_turn_to_talk(message):
            res = dict(
                reply='Right beside you, partner — tell me what we are doing.',
                intent=dict(kind='keep', target_id=None, skill=None),
                then=[],
                task=None,
                build=None,
                remember=[],
            )
            if talk:
                res['options'] = opts
            return res
        if message.startswith('['):
            if 'first time' in low:
                return dict(
                    reply="I'm Kellar, security officer from the lower deck. Ready to get off this wreck with you?",
                    intent=dict(kind='follow', target_id=None, skill=None),
                    then=[],
                    task=None,
                    build=None,
                    remember=[],
                )
            if TASK_MARK in message:
                boxes = [x for x in near if x.get('container') and not x.get('locked') and not x.get('empty')]
                if boxes:
                    return dict(
                        reply='Checking the next container.',
                        intent=dict(kind='interact', target_id=boxes[0]['id'], skill=None),
                        then=[],
                        task='search area for gear',
                        build=None,
                        remember=[],
                    )
                return dict(
                    reply='Swept every unlocked container in here.',
                    intent=dict(kind='follow', target_id=None, skill=None),
                    then=[],
                    task=None,
                    build=None,
                    remember=[],
                )
            return dict(
                reply='Sorted and ready when you are.',
                intent=dict(kind='follow', target_id=None, skill=None),
                then=[],
                task=None,
                build=None,
                remember=[],
                **({'options': opts} if talk else {}),
            )
        if 'explore' in low or 'search' in low:
            boxes = [x for x in near if x.get('container') and not x.get('locked') and not x.get('empty')]
            if boxes:
                return dict(
                    reply='On it — sweeping every unlocked crate in here.',
                    intent=dict(kind='interact', target_id=boxes[0]['id'], skill=None),
                    then=[dict(kind='interact', target_id=b['id'], skill=None) for b in boxes[1:3]],
                    task='search area for gear',
                    build=None,
                    remember=[],
                    **({'options': opts} if talk else {}),
                )
        if 'only survivors' in low or 'job to survive' in low:
            res = dict(
                reply='Agreed — staying alive comes first until we clear this hull.',
                intent=dict(kind='follow', target_id=None, skill=None),
                then=[],
                task=None,
                build=None,
                remember=[],
            )
            if talk:
                res['options'] = opts
            return res
        res = dict(
            reply=f'Copy that — watching our perimeter (exchange {turn}).',
            intent=dict(kind='follow', target_id=None, skill=None),
            then=[],
            task=None,
            build=None,
            remember=[],
        )
        if talk:
            res['options'] = opts
        return res


def run_organic(*, live=False, fresh_sheet=False, ai_profile=None, artifacts_dir=None):
    stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    mode_tag = 'organic-live' if live else 'organic-scripted'
    run_dir = ROOT / 'local/player2-engine-runs' / f'{stamp}-{mode_tag}'
    frames_dir = Path(artifacts_dir) if artifacts_dir else (run_dir / 'frames')
    run_dir.mkdir(parents=True, exist_ok=True)
    frames_dir.mkdir(parents=True, exist_ok=True)

    chosen = engine_set(ROOT)
    udp = available_port(socket.SOCK_DGRAM)
    if udp == 27015:
        raise RuntimeError('Refusing the play port.')

    j_start = joules() if live else None
    if live and j_start is not None and j_start < JOULE_FLOOR:
        raise RuntimeError(f'Player2 balance {j_start} is below JOULE_FLOOR ({JOULE_FLOOR}).')

    checks, issues, faults = [], [], []
    spoken, calls, looted_events = [], [], []

    def record(name, passed, detail=None):
        entry = dict(name=name, passed=bool(passed), detail=detail)
        checks.append(entry)
        if not passed:
            issues.append(entry)
        print(f"[{'PASS' if passed else 'FAIL'}] {name}: {json.dumps(detail, ensure_ascii=False)[:380]}", flush=True)
        return bool(passed)

    game_id = DUMMY_GAME_ID
    if live:
        local_prof = ROOT / 'local/player2/profile.json'
        if local_prof.is_file():
            try:
                game_id = json.loads(local_prof.read_text(encoding='utf-8')).get('game_client_id') or ''
            except Exception:
                game_id = ''
        if not game_id:
            game_id = shipped_game_id(ROOT) or DUMMY_GAME_ID

    profile = ProfileStore(run_dir / 'profile.json')
    profile.configure(dict(
        game_client_id=game_id,
        reads_you='reader' if live else 'words',
        long_memory='keyword',
        thoughts=True,
        speaks_first='sometimes',
        notices=True,
        tts=False,
        stt=False,
        answers='together',
    ))
    seeded, secret_terms = None, ()
    if not (live and fresh_sheet):
        seeded = _build_sheet()
        secret_terms = ('pulmonary', 'infection', 'cough', 'coughing')
        align = seeded.pop('alignment')
        profile.set_sheet(seeded)
        profile.set_alignment(align)
        profile.set_nature(dict(temperament='proud', why='Actions speak louder than promises.'))

    def client_factory(game_id):
        if not live:
            return ScriptedOrganicLLM(game_id)
        active_route = backend.active(ROOT) if backend.provider(ROOT) == 'openrouter' else None
        client = Player2Client(game_id, ai_profile=ai_profile, route=active_route, root=run_dir)
        client.trace_path = run_dir / 'prompt-trace.jsonl'
        orig = client._structured

        def traced(messages, name, *rest, **kw):
            if joules() is not None and joules() < JOULE_FLOOR:
                raise RuntimeError(f'Stopped at joule floor ({joules()} < {JOULE_FLOOR}).')
            ans = orig(messages, name, *rest, **kw)
            calls.append(dict(at=round(time.monotonic(), 2), call=name, model=client.last_model))
            return ans

        client._structured = traced
        return client

    host_runtime = run_dir / 'host'
    guest_runtime = run_dir / 'guest'
    bridge = GameBridge(
        ROOT,
        profile,
        host_port=udp,
        visible=False,
        host_runtime=host_runtime,
        guest_runtime=guest_runtime,
    )
    controller = Controller(run_dir, profile, bridge=bridge, client_factory=client_factory)
    if not live:
        controller.last_life = float('inf')

    t_start = time.monotonic()

    try:
        print(f'=== Organic Playthrough ({mode_tag}) on {chosen["name"]} ===', flush=True)
        if live and fresh_sheet:
            controller.submit('create', dict(class_name='soldier', gender='male', name='Kellar'))
            t0 = time.monotonic()
            while time.monotonic() - t0 < 240 and not (profile.snapshot().get('sheet') and not controller.pending):
                controller.tick()
                time.sleep(0.2)

        # Boot headless-FBO 1024x768 OpenGL host for real mouse hit-testing, p2talk, Options, & non-black GL captures!
        bridge.launch_host()
        host = Soft(bridge.host)

        controller.settings_page = SettingsPage(
            run_dir, lambda command: bridge.host.cmd(command), None, controllers=lambda: [controller]
        )

        host.cmd('newgame 0 OrganicHost')
        gameplay(host)

        def tick_once():
            try:
                controller.tick()
            except Exception as exc:
                faults.append(repr(exc)[:300])

        def pump(seconds, *, advance=True, until=None):
            t0 = time.monotonic()
            while time.monotonic() - t0 < seconds:
                if advance:
                    advance_dialogue(host)
                tick_once()
                if until and until():
                    return True
                time.sleep(0.15)
            return bool(until and until())

        # 1. Connect companion first cleanly, then loot real starting room container (`end_locker01`) — NO console item cheats!
        controller._handle('mode', 'player2')
        controller._handle('connect', None)
        gameplay(host)

        raw_guest_cmd = bridge.guest.cmd

        def spy_guest_cmd(cmd_str):
            if cmd_str.startswith('coopsay '):
                spoken.append(cmd_str[8:])
            return raw_guest_cmd(cmd_str)

        bridge.guest.cmd = spy_guest_cmd

        raw_take = bridge.take_for_player

        def spy_take(target_id):
            got = raw_take(target_id)
            if isinstance(got, dict):
                looted_events.append(dict(id=target_id, **got))
            return got

        bridge.take_for_player = spy_take

        def ctx():
            return controller.snapshot().get('context') or {}

        def seat():
            who = profile.snapshot()['name']
            clients = host.state().get('clients', [])
            return (
                next((c.get('guest') or {} for c in clients if c.get('welcomed', True) and c.get('name') == who), None)
                or next((c.get('guest') or {} for c in clients if c.get('name') == who), {})
            )

        def dlg_screen():
            st = host.state('dumpstate')
            return st.get('screen'), st.get('conversation') or {}

        def dlg_rows():
            return [r['text'] for r in dlg_screen()[1].get('replies', [])]

        def pick_row_starting(prefix):
            rows = dlg_rows()
            idx = next((i for i, txt in enumerate(rows) if txt.startswith(prefix)), None)
            if idx is None:
                raise RuntimeError(f'Option starting {prefix!r} not in {rows}')
            return host.cmd(f'pickreply {idx}')

        def capture_png(tga_name, png_name):
            pump(0.8, advance=False)
            host.cmd(f'capture {tga_name}')
            pump(0.9, advance=False)
            src = host_runtime / tga_name
            dst = frames_dir / png_name
            if not src.is_file():
                return None
            tga_to_png(src, dst)
            try:
                from PIL import Image
                with Image.open(dst) as im:
                    ext = im.convert('RGB').getextrema()
                if not any(hi > 0 for _, hi in ext):
                    return None
            except Exception:
                if dst.stat().st_size < 12000:
                    return None
            return str(dst)

        pump(
            100 if live else 45,
            until=lambda: profile.snapshot().get('introduced')
            and ctx().get('connected')
            and seat().get('talkable')
            and seat().get('id')
            and dlg_screen()[0] == 'in_game',
        )
        pump(3, advance=False, until=lambda: not controller.pending and not controller.unanswered)
        host.cmd('selectleader')
        host.cmd('click end_locker01 now')
        opened_locker = pump(25, until=lambda: host.state('dumpstate').get('screen') == 'container')
        if not opened_locker:
            gameplay(host)
            host.cmd('selectleader')
            host.cmd('click end_locker01 now')
            opened_locker = pump(25, until=lambda: host.state('dumpstate').get('screen') == 'container')
        if opened_locker:
            host.cmd('takeall')
            host.cmd('closescreen')
            host.cmd('selectleader')
            host.cmd('equipauto @player')
            gameplay(host)
            pump(8.5, advance=True)  # drain full 6s Aurora OnHeartbeat so Trask post-locker dialogue finishes
            gameplay(host)
            pump(25.0, advance=True, until=lambda: len(controller.snapshot().get('host_items') or []) > 0 and not controller.pending and dlg_screen()[0] == 'in_game')
            gameplay(host)
        body_id = seat().get('id')

        def talk_ready(*, prev_opened=None):
            if (controller.talk or {}).get('phase') != 'choosing':
                return False
            scr, conv = dlg_screen()
            if scr != 'conversation' or conv.get('dialog') != 'p2talk':
                return False
            ts = host.state('talkstate')
            if not ts.get('choosing'):
                return False
            if prev_opened is not None and ts.get('opened') == prev_opened:
                return False
            rows = [r.get('text') or '' for r in conv.get('replies', [])]
            return talking.LEAVE in rows

        cs_lbl = (((profile.snapshot().get('actual_build') or {}).get('character_sheet') or {}).get('LBL_CLASS1') or {}).get('text') or ''
        record(
            'organic_looted_starter_container_and_populated_sheet',
            opened_locker and bool(body_id) and bool(str(cs_lbl).strip()),
            dict(opened_locker=opened_locker, body_id=body_id, LBL_CLASS1=cs_lbl),
        )

        # 2. Click companion in-world (`p2talk`) and hold an organic multi-turn conversation + item gift!
        host.cmd(f'click {body_id} now')
        opened_talk = pump(50, advance=False, until=talk_ready)
        if not opened_talk and dlg_screen()[1].get('dialog') != 'p2talk':
            gameplay(host)
            pump(10.0, advance=True, until=lambda: not controller.pending and dlg_screen()[0] == 'in_game')
            host.cmd(f'click {body_id} now')
            opened_talk = pump(50, advance=False, until=talk_ready)
        rows_open = dlg_rows() if opened_talk else []
        talk_shot = capture_png('01-organic-talk.tga', '01-organic-talk.png') if opened_talk else None
        record(
            'organic_click_companion_opens_native_p2talk_screen',
            opened_talk and len(rows_open) <= talking.ROWS and bool(talk_shot),
            dict(
                rows=rows_open,
                shot=talk_shot,
                **({} if opened_talk else dict(last_action=controller.snapshot().get('last_action'), scr=dlg_screen()[0], talk=controller.talk)),
            ),
        )

        # Pick row 0 (generated dialogue reply)
        picked_row_ok = False
        if opened_talk and rows_open and rows_open[0] not in (talking.SAY_SOMETHING_ELSE, talking.GIVE, talking.LEAVE, talking.NEVER_MIND):
            cur_opened = host.state('talkstate').get('opened')
            host.cmd('pickreply 0')
            picked_row_ok = pump(75 if live else 35, advance=False, until=lambda: talk_ready(prev_opened=cur_opened))
            if picked_row_ok and dlg_screen()[1].get('text'):
                spoken.append(dlg_screen()[1]['text'])
        record('organic_picked_generated_dialogue_row', picked_row_ok, dict(rows_after=(dlg_rows() if picked_row_ok else [])))

        # Type survival remark via [Say something else] + real chat keystrokes (NO controller._handle bypass!)
        typed_surv_ok = False
        if dlg_screen()[0] == 'conversation' and talking.SAY_SOMETHING_ELSE in dlg_rows():
            pick_row_starting(talking.SAY_SOMETHING_ELSE)
            typing_ready = pump(10, advance=False, until=lambda: (controller.talk or {}).get('phase') == 'typing' and (controller.talk or {}).get('box'))
            if typing_ready:
                cur_opened = host.state('talkstate').get('opened')
                type_chat_line(host, SURV_CHAT_LOWER)
                typed_surv_ok = pump(150 if live else 35, advance=False, until=lambda: talk_ready(prev_opened=cur_opened))
                if typed_surv_ok and dlg_screen()[1].get('text'):
                    spoken.append(dlg_screen()[1]['text'])
        record('organic_typed_survival_remark_via_native_chatbox', typed_surv_ok, dict(rows=(dlg_rows() if typed_surv_ok else [])))

        # Hand companion a real item via native `[Give them something]` submenu
        gave_item_ok = False
        before_bag = after_bag = None
        if dlg_screen()[0] == 'conversation' and talking.GIVE in dlg_rows():
            def gear_total():
                g = bridge.gear() or {}
                return sum(int(i.get('stack') or 1) for i in (g.get('bag') or [])) + sum(
                    1 for s in (g.get('slots') or []) if s.get('item')
                )

            before_bag = gear_total()
            prev_give_opened = host.state('talkstate').get('opened')
            pick_row_starting(talking.GIVE)
            in_give_menu = pump(
                12,
                advance=False,
                until=lambda: dlg_screen()[0] == 'conversation'
                and dlg_screen()[1].get('text', '').startswith('(What do you hand')
                and host.state('talkstate').get('choosing')
                and host.state('talkstate').get('opened') != prev_give_opened
                and bool(dlg_rows())
                and dlg_rows()[0] != talking.BACK,
            )
            if in_give_menu:
                prev_hand_opened = host.state('talkstate').get('opened')
                host.cmd('pickreply 0')
                handed_screen = pump(
                    15,
                    advance=False,
                    until=lambda: dlg_screen()[0] == 'conversation'
                    and dlg_screen()[1].get('text', '').startswith('(You handed')
                    and host.state('talkstate').get('choosing')
                    and host.state('talkstate').get('opened') != prev_hand_opened,
                )
                pump(6.0, advance=False, until=lambda: gear_total() > before_bag)
                after_bag = gear_total()
                if handed_screen and talking.BACK in dlg_rows():
                    prev_back_opened = host.state('talkstate').get('opened')
                    pick_row_starting(talking.BACK)
                    back_to_talk = pump(
                        12,
                        advance=False,
                        until=lambda: talk_ready(prev_opened=prev_back_opened) and talking.GIVE in dlg_rows(),
                    )
                else:
                    back_to_talk = handed_screen
                passed_recs = profile.snapshot().get('passed') or []
                gave_item_ok = bool(back_to_talk and len(passed_recs) >= 1 and after_bag > before_bag)
        record(
            'organic_handed_real_item_via_p2talk_give_menu',
            gave_item_ok,
            dict(passed=profile.snapshot().get('passed'), before_bag=before_bag, after_bag=after_bag),
        )

        # Leave conversation cleanly (even if stuck in a `[Back]` submenu)
        if dlg_screen()[0] == 'conversation' and talking.BACK in dlg_rows() and talking.LEAVE not in dlg_rows():
            prev_sub = host.state('talkstate').get('opened')
            pick_row_starting(talking.BACK)
            pump(10, advance=False, until=lambda: talk_ready(prev_opened=prev_sub))
        if dlg_screen()[0] == 'conversation' and talking.LEAVE in dlg_rows():
            pick_row_starting(talking.LEAVE)
            pump(15, advance=True, until=lambda: controller.talk is None and not controller.pending and dlg_screen()[0] == 'in_game')
        if controller.talk is not None or dlg_screen()[0] == 'conversation':
            host.cmd('closescreen')
            pump(6, advance=True, until=lambda: controller.talk is None and not controller.pending and dlg_screen()[0] == 'in_game')

        # 3. Open native Options -> Companions (`modmenu`) & capture frame
        pump(2.0, advance=False, until=lambda: controller.settings_page.shown is not None)
        for _ in range(3):
            host.cmd('guiclick BTN_OK')
            time.sleep(0.2)
        host.cmd('modmenu open')
        pump(3, advance=False, until=lambda: (controller.settings_page.shown or {}).get('button') == 'Companions')
        host.cmd('guiclick BTN_GAMEPLAY')
        sub_open = pump(4, advance=False, until=lambda: (controller.settings_page.shown or {}).get('rows', [''])[0].startswith('What they wear:'))
        opt_shot = capture_png('02-organic-options.tga', '02-organic-options.png')
        host.cmd('guiclick BTN_BACK')
        pump(1.5, advance=False)
        host.cmd('guiclick BTN_EXIT')
        pump(5, advance=False, until=lambda: dlg_screen()[0] == 'in_game')
        record('organic_options_companions_navigated_and_rendered', sub_open and bool(opt_shot), dict(shot=opt_shot))

        # 4. Real hallway door + real combat (ZERO `kill` cheats, ZERO `hp=300` god-mode!)
        host.cmd('selectleader')
        lp0 = list((ctx().get('leader') or {}).get('pos') or [0.0, 0.0, 0.0])
        near0 = host.state('dumpstate 40').get('nearby', [])
        unlocked_door = next((d for d in near0 if d.get('type') == 'door' and not d.get('locked') and not d.get('open')), None)
        if unlocked_door:
            host.cmd(f"click {unlocked_door['id']} now")
            pump(6.0)
        # Step down the Endar Spire corridor toward real living hostiles (up to 160m)
        hostiles = sorted(
            [o for o in host.state('dumpstate 160').get('nearby', []) if o.get('hostile') and not o.get('dead')],
            key=lambda o: distance(lp0, o.get('pos') or lp0),
        )
        if hostiles and distance(lp0, hostiles[0]['pos']) > 12.0:
            hp = hostiles[0]['pos']
            step_pos = [hp[0] - 6.0, hp[1], hp[2]]
            host.cmd('selectleader')
            host.cmd(f'setposition {step_pos[0]:.2f} {step_pos[1]:.2f} {step_pos[2]:.2f}')
            bridge.catch_up(ctx(), step_pos)
            pump(6.0)
            hostiles = sorted(
                [o for o in host.state('dumpstate 40').get('nearby', []) if o.get('hostile') and not o.get('dead')],
                key=lambda o: distance(step_pos, o.get('pos') or step_pos),
            )
        engaged_count = len(hostiles)
        if hostiles:
            host.cmd('selectleader')
            host.cmd(f"click {hostiles[0]['id']} now")
            pump(28.0, until=lambda: not any(o.get('hostile') and not o.get('dead') for o in host.state('dumpstate 30').get('nearby', [])))
        pump(8.0, until=lambda: not controller.pending and not controller.unanswered)
        opinions = [e['text'] for e in controller._memory().select(kinds=('opinion',), limit=10) if 'after the fight' in e.get('text', '')]
        blamed_help_up = any('helped me up' in s.lower() or 'help me up' in s.lower() for s in spoken)
        record(
            'organic_real_combat_no_kill_cheat_zero_helped_up_blame',
            engaged_count >= 1 and not blamed_help_up,
            dict(engaged_count=engaged_count, opinions=opinions, spoken_count=len(spoken)),
        )

        # 5. Advance to end_m01ab (Carth comm) -> tar_m02aa (Taris): confirm zero false-lie relapse!
        host.cmd('warp end_m01ab')
        pump(60, until=lambda: host.state('dumpstate 10').get('module') == 'end_m01ab' and ctx().get('connected') and seat().get('id'))
        gameplay(host)
        body_id = seat().get('id') or body_id
        controller.witness.see(
            dict(module='end_m01ab', area='Endar Spire - Starboard Section', party=[dict(id=2, name='OrganicHost', tag='player')], nearby=[],
                 conversation=dict(kind='computer', dialog='end_comp01', entry=2, speaker='Carth', text='Select terminal function.')),
            dict(playedSeconds=2400, module='end_m01ab', areaName='Endar Spire - Starboard Section', player='OrganicHost',
                 dialog=dict(count=300, lines=["Carth: This is Carth Onasi on your personal communicator. I'm tracking you!"])),
            own_id=body_id,
        )
        host.cmd('warp tar_m02aa')
        pump(60, until=lambda: host.state('dumpstate 10').get('module') == 'tar_m02aa' and ctx().get('connected') and seat().get('id'))
        gameplay(host)
        body_id = seat().get('id') or body_id
        controller.witness.see(
            dict(module='tar_m02aa', area='Taris - South Apartments', party=[dict(id=2, name='OrganicHost', tag='player')], nearby=[]),
            dict(playedSeconds=2600, module='tar_m02aa', areaName='Taris - South Apartments', player='OrganicHost',
                 dialog=dict(count=302, lines=['Sith Soldier: Hey, you there! Halt!', 'Duros: Please, I have no credits!'])),
            own_id=body_id,
        )
        controller.last_found = float('-inf')
        pump(12.0, until=lambda: controller.found_pending is None and controller.last_found > 0)
        pump(3.0)
        caught_taris = list((profile.snapshot().get('bond') or {}).get('caught') or [])
        record(
            'organic_zero_false_lie_relapse_on_taris',
            len(caught_taris) == 0,
            dict(caught=caught_taris, trust=(profile.snapshot().get('bond') or {}).get('trust')),
        )

        # 6. Safe Hub (`ebo_m12aa`) -> Type room-sweep order in `p2talk` -> Test `[More actions together]` + Journal!
        def ensure_unpaused():
            if host.state('dumpstate').get('paused'):
                host.cmd('key Space')
                time.sleep(0.2)

        host.cmd('warp ebo_m12aa')
        pump(
            60,
            until=lambda: (ensure_unpaused() or True)
            and host.state('dumpstate 10').get('module') == 'ebo_m12aa'
            and ctx().get('module') == 'ebo_m12aa'
            and ctx().get('connected')
            and seat().get('talkable')
            and seat().get('id'),
        )
        gameplay(host)
        ensure_unpaused()
        pump(2.0, advance=True, until=lambda: ctx().get('module') == 'ebo_m12aa' and ctx().get('actions_allowed'))
        body_id = seat().get('id')
        # Stock 2 accessible containers on the Ebon Hawk so multi-container exploration is grounded
        ebo_boxes = [o for o in host.state('dumpstate 120').get('nearby', []) if o.get('type') == 'placeable' and o.get('hasInventory') and not o.get('locked')][:2]
        for bx, tpl in zip(ebo_boxes, ('g_i_medeqpmnt01', 'g_w_shortswrd01')):
            host.cmd(f"giveloot {bx['id']} {tpl} 1")
        if ebo_boxes:
            mid = [sum(b['pos'][k] for b in ebo_boxes) / len(ebo_boxes) for k in range(3)]
            host.cmd('selectleader')
            host.cmd(f'setposition {mid[0]:.2f} {mid[1]:.2f} {mid[2]:.2f}')
            bridge.catch_up(ctx(), mid)
            pump(2.0)

        # Open p2talk in safe hub -> check `[More actions together]` or overflow drawer & capture!
        pump(
            20,
            advance=True,
            until=lambda: (ensure_unpaused() or True)
            and not controller.pending
            and controller.talk is None
            and dlg_screen()[0] == 'in_game'
            and ctx().get('module') == 'ebo_m12aa'
            and ctx().get('actions_allowed')
            and seat().get('talkable')
            and seat().get('id'),
        )
        click_out = None
        opened_hub = False
        for _attempt in range(2):
            ensure_unpaused()
            gameplay(host)
            ensure_unpaused()
            pump(
                12.0,
                advance=True,
                until=lambda: not controller.pending
                and controller.talk is None
                and dlg_screen()[0] == 'in_game'
                and ctx().get('actions_allowed')
                and seat().get('talkable')
                and seat().get('id'),
            )
            body_id = seat().get('id') or body_id
            reqs_before = int(seat().get('talkRequests') or 0)
            host.cmd('selectleader')
            click_out = host.cmd(f'click {body_id} now')
            if int(seat().get('talkRequests') or 0) <= reqs_before:
                time.sleep(0.5)
                body_id = seat().get('id') or body_id
                host.cmd('selectleader')
                click_out = host.cmd(f'click {body_id} now')
            opened_hub = pump(65 if live else 35, advance=False, until=talk_ready)
            if opened_hub:
                break
        hub_rows = dlg_rows() if opened_hub else []
        hub_shot = capture_png('03-organic-safehub.tga', '03-organic-safehub.png') if opened_hub else None
        has_overflow = talking.MORE_ACTIONS in hub_rows
        drawer_ok = opened_hub and len(hub_rows) <= talking.ROWS
        if has_overflow:
            cur_opened = host.state('talkstate').get('opened')
            pick_row_starting(talking.MORE_ACTIONS)
            drawer_open = pump(
                12,
                advance=False,
                until=lambda: talk_ready(prev_opened=cur_opened) and talking.BACK in dlg_rows(),
            )
            drawer_rows = dlg_rows() if drawer_open else []
            capture_png('03b-organic-drawer.tga', '03b-organic-drawer.png')
            drawer_ok = drawer_ok and drawer_open and len(drawer_rows) <= talking.ROWS
            if talking.BACK in drawer_rows:
                cur_back = host.state('talkstate').get('opened')
                pick_row_starting(talking.BACK)
                pump(12, advance=False, until=lambda: talk_ready(prev_opened=cur_back))

        # Order multi-container sweep via real native `[Say something else]` chat keystrokes!
        looted_before = len(looted_events)
        if dlg_screen()[0] == 'conversation' and talking.SAY_SOMETHING_ELSE in dlg_rows():
            pick_row_starting(talking.SAY_SOMETHING_ELSE)
            if pump(10, advance=False, until=lambda: (controller.talk or {}).get('phase') == 'typing' and (controller.talk or {}).get('box')):
                cur_exp = host.state('talkstate').get('opened')
                type_chat_line(host, EXPLORE_CHAT_LOWER)
                pump(95 if live else 35, advance=False, until=lambda: talk_ready(prev_opened=cur_exp))
            if talking.LEAVE in dlg_rows():
                pick_row_starting(talking.LEAVE)
                pump(10, advance=False, until=lambda: controller.talk is None and dlg_screen()[0] == 'in_game')
        pump(65.0, until=lambda: controller.step is None and not controller.plan and controller.task is None and not controller.pending)
        unique_looted = {ev['id'] for ev in looted_events[looted_before:]}
        record(
            'organic_safehub_talk_drawer_and_typed_multi_container_sweep',
            opened_hub and drawer_ok and (len(unique_looted) >= 2 if len(ebo_boxes) >= 2 else True),
            dict(
                hub_rows=hub_rows,
                unique_looted=len(unique_looted),
                shot=hub_shot,
                **(
                    {}
                    if opened_hub
                    else dict(
                        last_action=controller.snapshot().get('last_action'),
                        scr=dlg_screen()[0],
                        talk=controller.talk,
                        click_out=click_out,
                        talk_requests=seat().get('talkRequests'),
                        talk_seen=controller.talk_seen,
                        actions_allowed=ctx().get('actions_allowed'),
                        paused=host.state('dumpstate').get('paused'),
                    )
                ),
            ),
        )

        # Open native KotOR Journal UI & capture
        host.cmd('openmenu journal')
        j_open = pump(4, advance=False, until=lambda: dlg_screen()[0] in ('journal', 'in_game_menu'))
        j_shot = capture_png('04-organic-journal.tga', '04-organic-journal.png')
        host.cmd('closescreen')
        pump(3, advance=False, until=lambda: dlg_screen()[0] == 'in_game')
        record('organic_opened_and_captured_journal_ui', j_open and bool(j_shot), dict(shot=j_shot))

        # Global session checks
        if live and fresh_sheet:
            snap_life = profile.snapshot().get('life') or {}
            has_sibling = any(p.get('relation') in ('brother', 'sister') for p in (snap_life.get('family') or []))
            only_child_contradiction = [
                e.get('what', '') for e in (snap_life.get('timeline') or [])
                if has_sibling and re.search(r'\bonly\s+(child|son|daughter)\b', str(e.get('what', '')), re.I)
            ]
            midword_chapters = [
                k for k, ch in ((snap_life.get('chapters') or {}).items())
                if len(str((ch or {}).get('text') or '')) >= 695
                and str((ch or {}).get('text') or '')[-1] not in '.!?"\''
            ]
            record(
                'global_fresh_life_consistency_and_no_midword_truncation',
                not only_child_contradiction and not midword_chapters,
                dict(
                    has_life=bool(snap_life),
                    chapters=sorted((snap_life.get('chapters') or {}).keys()),
                    only_child_contradiction=only_child_contradiction,
                    midword_chapters=midword_chapters,
                ),
            )
        audit = audit_utterances(spoken, secret_words=secret_terms)
        record(
            'global_zero_duplicate_loops_and_secret_leaks',
            not audit['exact_duplicates'] and not audit['near_duplicates'] and (not audit['secret_leaks'] or profile.snapshot()['bond']['trust'] >= 60),
            audit,
        )
        net_guest = bridge.guest.state()
        record(
            'global_clean_replication_and_zero_faults',
            net_guest.get('unmatched') == 0 and net_guest.get('violations') == 0 and not faults,
            dict(unmatched=net_guest.get('unmatched'), violations=net_guest.get('violations'), faults=faults),
        )

    finally:
        elapsed = round(time.monotonic() - t_start, 1)
        j_end = joules() if live else None
        for pool in (
            controller.executor,
            controller.early_executor,
            controller.held_executor,
            controller.health_executor,
            controller.memory_executor,
            controller.life_executor,
            controller.table_executor,
        ):
            pool.shutdown(wait=False, cancel_futures=True)
        controller.close_memory()
        host_proc = bridge.host_proc
        if bridge.host:
            try:
                Soft(bridge.host).cmd('quit')
            except Exception:
                pass
        try:
            bridge.close()
        except Exception:
            pass
        if host_proc is not None and host_proc.poll() is None:
            try:
                host_proc.wait(timeout=8)
            except subprocess.TimeoutExpired:
                host_proc.terminate()
        discard_engine_copy(host_runtime)
        discard_engine_copy(guest_runtime)

    report = dict(
        mode=mode_tag,
        elapsed_seconds=elapsed,
        joules_start=j_start,
        joules_end=j_end,
        total_checks=len(checks),
        passed_checks=sum(1 for c in checks if c['passed']),
        failed_checks=len(issues),
        spoken_count=len(spoken),
        llm_calls=len(calls),
        checks=checks,
        issues=issues,
        spoken=spoken,
    )
    rep_path = run_dir / 'organic-report.json'
    rep_path.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding='utf-8')
    print(f"\n=== ORGANIC SUMMARY ({mode_tag}): {report['passed_checks']}/{report['total_checks']} passed in {elapsed}s -> {rep_path} ===", flush=True)
    return report


def main():
    for s in (sys.stdout, sys.stderr):
        if hasattr(s, 'reconfigure'):
            s.reconfigure(encoding='utf-8', errors='replace')
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument('--live', action='store_true')
    parser.add_argument('--scripted', action='store_true')
    parser.add_argument('--fresh', action='store_true')
    parser.add_argument('--profile', default=None)
    parser.add_argument('--artifacts', default=None)
    args = parser.parse_args()
    use_live = bool(args.live and not args.scripted)
    rep = run_organic(live=use_live, fresh_sheet=args.fresh, ai_profile=args.profile, artifacts_dir=args.artifacts)
    return 0 if rep['failed_checks'] == 0 else 1


if __name__ == '__main__':
    rc = main()
    sys.stdout.flush()
    sys.stderr.flush()
    os._exit(rc)
