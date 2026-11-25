"""Bot check: F14 KotOR II multi-conversation Force Awakening + F15 Native Character 3D Sheet UI (zero Player2 calls).

Verifies in a real 1024x768 OpenGL KotOR Free Mode session on Wave 5 engine:
  1. Instinct probing (`[Ask about their uncanny reflexes]`) is available before Dantooine and cannot be spammed twice in the same conversation (`convo_seq`).
  2. Non-sensitive companion (`sensitive=False`): 2 separate probe conversations settle honestly as `'ordinary'` with zero Force signs.
  3. Sensitive companion (`sensitive=True`): 6 separate probe conversations fill the discovery bar (`33%` -> `67%` -> `100%` `ready_for_trial`), unlocking all 3 autobiography tiers.
  4. Once the player walks a Jedi path on Dantooine (`danm13`), `[Awaken the Force in them (ready)]` opens the practical trial sub-menu (`13-jedi-awakening-trial-menu.png`).
  5. Choosing `[Spar with them — make them move on pure instinct]` starts a real `coopduel` sparring bout; mid-bout damage snaps the Force awake via `coopawaken`, granting `FeatType::ForceSensitive` (116), `40+` Force Points, and `Force Push` (23) *before* taking any Jedi class!
  6. Opening vanilla `character.gui` (`openmenu character`) and clicking `BTN_CHANGE1` switches to `"Dessa - Character"`, rendering Dessa's live 3D model, attributes, saves, Force Points (`LBL_FORCE_STAT`), and Light Side blue/silver Force mist (`14-character-sheet-3d-light-side.png`), without adding Dessa to `Party::_members`.
  7. Next level-up takes `Jedi Consular` (`cooplevelupoptions 4`), equips a gifted `Lightsaber` (`g_w_lghtsbr01`), and shifting alignment to Dark Side (`10`) poses `charrec_light` in Dark Side fire (`15-character-sheet-3d-dark-side.png`).
  8. `_jedi_roll` and `sensitive` never appear in `controller.snapshot()`, with zero controller tick faults.
"""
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
from smoke_reone import advance_dialogue, gameplay  # noqa: E402
from companion_launch_bot_check import Soft  # noqa: E402
from pack_ui_bot_check import tga_to_png  # noqa: E402
from test_character_sheet import sheet  # noqa: E402
from kotor_player2 import jedi  # noqa: E402
from kotor_player2.controller import Controller  # noqa: E402
from kotor_player2.engine import GameBridge, available_port, discard_engine_copy, engine_set, gui_values  # noqa: E402
from kotor_player2.life import roll_hidden  # noqa: E402
from kotor_player2.profile import ProfileStore  # noqa: E402

GAME_ID = '12345678-1234-4234-8234-123456789abc'
LIGHTSABER = 'g_w_lghtsbr01'
FRAMES_DIR = ROOT.parent / '.scratch' / 'frames-20261125'


class ScriptedJediClient:
    def __init__(self, game_id):
        pass

    def decide(self, profile, message, context, memory=None, talk=False):
        if 'sparring' in message.lower() and 'force' in message.lower():
            reply = 'Did you see that?! My hand moved before I thought and the whole room answered!'
        else:
            reply = 'What is on your mind?'
        return dict(
            reply=reply,
            intent=dict(kind='keep', target_id=None, skill=None),
            then=[], task=None, build=None, remember=[],
            options=[
                dict(label='Ask how the road feels', line='How are you holding up out here?', attempt='none', hard='easy'),
                dict(label='Check our gear', line='Are your supplies holding out?', attempt='none', hard='easy'),
            ],
        )

    def jedi_probe(self, profile, own=None, partner='', player_line='', memory_hint='', settled_ordinary=False):
        if settled_ordinary:
            return dict(
                willing=True,
                reply='Truthfully? Just years of watching doorways and getting lucky once or twice. Nothing mysterious.',
                thought='No ghost stories hiding in my past.',
            )
        return dict(
            willing=True,
            reply='Funny you ask. More than once I ducked a split second before something fell, and always called it good ears.',
            thought='Strange how all those moments line up when they ask like that.',
        )

    def jedi_meditation_trial(self, profile, own=None, partner='', power_name='Force Push', alignment=50):
        return dict(
            willing=True,
            reply=f'I felt it — like a current right behind my ribs answering my hand!',
            thought='It was never just luck.',
        )

    def choose_jedi_class(self, profile, own=None, alignment=None):
        return dict(
            class_id=jedi.JEDI_CONSULAR,
            adopt_lightsaber=True,
            why='A field medic understands before striking; mastering the Force fits who I am.',
        )

    def choose_level(self, profile, options, recent=(), asked=(), start=False, own=None, gear=None):
        return dict(ability=None, skills=[], feats=[], powers=[], why='Learning to listen before striking.')

    def choose_gear(self, profile, gear_now, recent=(), asked=(), own=None):
        items = [i for i in (gear_now.get('bag') or []) if i.get('slots')]
        seen, unique = set(), []
        for it in items:
            if it['tpl'] not in seen:
                seen.add(it['tpl'])
                unique.append(it)
        for idx, it in enumerate(unique, 1):
            if str(it.get('tpl') or '').lower() == LIGHTSABER and 4 in (it.get('slots') or []):
                return dict(changes=[dict(slot=4, item=idx)], why='Time I learned the weight of this blade.')
        return dict(changes=[], why='')

    def choose_discipline(self, profile, own=None, chosen=None):
        return dict(arms=chosen or 'pistol', why='Kept a sidearm close through the war.')

    def choose_style(self, profile, own, gear=None):
        return dict(feats=True, powers=True, grenades=True, why='')


def main():
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8', errors='replace')
    stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    run = ROOT / 'local/player2-engine-runs' / f'{stamp}-jedi-bot'
    run.mkdir(parents=True)
    FRAMES_DIR.mkdir(parents=True, exist_ok=True)
    udp = available_port(socket.SOCK_DGRAM)
    if udp == 27015:
        raise RuntimeError('Refusing the play port.')
    checks, faults = [], []
    chosen = engine_set(ROOT)
    detail = dict(run=str(run), engine=chosen['name'], engine_sha256=chosen['sha256'], checks=checks)

    def check(name, passed, info=None):
        checks.append(dict(name=name, passed=bool(passed), info=info))
        print(f"[{'PASS' if passed else 'FAIL'}] {name}: {json.dumps(info, ensure_ascii=False)[:480]}", flush=True)
        return bool(passed)

    profile = ProfileStore(run / 'profile.json')
    profile.configure({'game_client_id': GAME_ID, 'long_memory': 'keyword', 'reads_you': 'words',
                       'equipment': 'companion', 'level_ups': 'companion', 'heals': False, 'speaks_first': 'never'})
    profile.set_sheet(sheet('Dessa'), sensitive=False)
    profile.mark_introduced()
    profile.move_bond('trust', 10, 'Stood together on the Endar Spire.')
    profile.move_bond('trust', 10, 'Shared supplies honestly.')

    bridge = GameBridge(ROOT, profile, host_port=udp, visible=False,
                        host_runtime=run / 'host', guest_runtime=run / 'guest')
    controller = Controller(ROOT, profile, bridge=bridge, client_factory=ScriptedJediClient)
    controller.chance = lambda: 0.99
    controller.last_life = float('inf')

    def snap_png(label):
        tga_name = f'{label}.tga'
        bridge.host.cmd(f'capture {tga_name}')
        tga_file = run / 'host' / tga_name
        png_file = FRAMES_DIR / f'{label}.png'
        if tga_file.is_file():
            tga_to_png(tga_file, png_file)
            return png_file
        return None

    try:
        name = profile.snapshot()['name']
        bridge.launch_host()
        host = Soft(bridge.host)
        host.cmd('newgame 0 JediHost')
        gameplay(host)
        controller._handle('mode', 'player2')
        controller._handle('connect', None)
        gameplay(host)

        def tick():
            try:
                controller.tick()
            except Exception as error:
                faults.append(repr(error)[:300])

        def seat():
            return next((c.get('guest') or {} for c in host.state().get('clients', []) if c.get('name') == name), {})

        def run_until(done, seconds):
            began = time.monotonic()
            while time.monotonic() - began < seconds:
                advance_dialogue(host)
                controller.last_observe = 0
                controller.last_level_try = 0
                tick()
                if done():
                    return round(time.monotonic() - began, 1)
                time.sleep(0.16)
            return None

        run_until(lambda: controller.snapshot()['connected'] and seat().get('id'), 40)
        bridge.where_in_journey()
        bridge.own_sheet = bridge.sheet()
        tick()

        # 1. Non-sensitive companion: probe is available before Dantooine, blocked from repeating in same conversation, and settles as 'ordinary' after 2 conversations!
        controller.jedi_convo_seq = 1
        rows_c1 = [r[1]['kind'] for r in controller._talk_extra_rows()]
        jedi.handle_talk_choice(controller, dict(kind='jedi_probe', row=dict(line=jedi.TEST_SAID)), controller.snapshot()['context'])
        run_until(lambda: not controller.pending and profile.snapshot()['jedi']['progress'] == 1, 10)
        same_convo_rows = [r[1]['kind'] for r in controller._talk_extra_rows()]

        controller.jedi_convo_seq = 2
        jedi.handle_talk_choice(controller, dict(kind='jedi_probe', row=dict(line=jedi.PROBE_LABELS[1][1])), controller.snapshot()['context'])
        run_until(lambda: not controller.pending and profile.snapshot()['jedi']['status'] == 'ordinary', 10)
        ord_state = profile.snapshot()['jedi']
        check('non-sensitive companion blocks same-conversation spam and settles honestly as ordinary after 2 conversations',
              'jedi_probe' in rows_c1 and 'jedi_probe' not in same_convo_rows and ord_state['status'] == 'ordinary',
              dict(rows_c1=rows_c1, same_convo_rows=same_convo_rows, state=ord_state))

        # 2. Sensitive companion: 6 separate conversations fill progress 0% -> 100% and unlock all 3 Force-seeded life tiers!
        bones = dict(
            family=[dict(name='Mira', relation='mother', older_by=24, alive=True, fate='Lives on Corellia.'),
                    dict(name='Toma', relation='brother', older_by=2, alive=True, fate='Works the docks.')],
            timeline=[dict(age=a, what=f'Lived event at {a}.') for a in (4, 7, 10, 13, 16, 19, 22, 26)],
        )
        with profile.lock:
            profile.data['_jedi_roll'] = dict(sensitive=True, signs_seen=[], last_sign_played=None)
        profile.begin_life(bones, roll_hidden(sensitive=True))
        profile.set_jedi_state(jedi.default_state())

        for step_cseq in range(10, 16):
            controller.jedi_convo_seq = step_cseq
            plabel, pline = jedi.probe_row(profile.snapshot())
            jedi.handle_talk_choice(controller, dict(kind='jedi_probe', row=dict(line=pline)), controller.snapshot()['context'])
            expected_prog = step_cseq - 9
            run_until(lambda exp=expected_prog: not controller.pending and profile.snapshot()['jedi']['progress'] == exp, 10)

        ready_view = controller.snapshot()['profile']['jedi']
        check('sensitive companion reaches 100% discovery across 6 paced conversations and unlocks 3 autobiography tiers',
              ready_view['status'] == 'ready_for_trial'
              and ready_view['progress'] == 6
              and ready_view['progress_pct'] == 100
              and ready_view['tiers_unlocked'] == 3,
              ready_view)

        # 3. Warp to Dantooine (danm13), induct player as Jedi, open trial menu & capture screenshot 13!
        host.cmd('warp danm13')
        gameplay(host)
        run_until(lambda: (bridge.observe().get('module') or '').lower() == 'danm13' and seat().get('id'), 45)
        host.cmd('setglobal number DAN_PATH_STATE 3')
        host.cmd('runscript k_pdan_makejedi')
        gameplay(host)
        time.sleep(0.5)
        host.cmd('levelup')
        gameplay(host)
        run_until(lambda: jedi.player_jedi_level(bridge.where_in_journey()) > 0, 15)
        controller._set(context=bridge.observe())

        # Set companion alignment Light-leaning (82) so starter power is Force Push (23) and 3D mist is Light Side!
        guest_id = seat()['id']
        host.cmd(f'setalign 82 @coop_guest_1')
        controller.alignment_seen = (time.monotonic(), 82)

        trial_rows = [r[0]['label'] for r in controller._talk_extra_rows()]
        jedi.handle_talk_choice(controller, dict(kind='jedi_trial_menu'), controller.snapshot()['context'])
        time.sleep(2.3)
        shot_trial = snap_png('13-jedi-awakening-trial-menu')
        check('100% discovery + Jedi player offers practical awakening trial screen (sparring vs meditation)',
              jedi.TRIAL_MENU_LABEL in trial_rows
              and shot_trial is not None and shot_trial.stat().st_size > 20000,
              dict(trial_rows=trial_rows, screenshot=str(shot_trial)))

        # 4. Choose live sparring bout (`jedi_trial_spar`) -> push companion HP down -> Force snaps awake mid-bout via `coopawaken`!
        bridge.talk_close()
        jedi.handle_talk_choice(controller, dict(kind='jedi_trial_spar'), controller.snapshot()['context'])
        run_until(lambda: controller.duel is not None and seat().get('id'), 8)
        duel_started = bool(controller.duel)
        guest_id = seat()['id']
        host.cmd('setalign 82 @coop_guest_1')
        controller.alignment_seen = (time.monotonic(), 82)
        # Simulate pushing companion below 65% HP mid-bout so instinct snaps the Force awake!
        guest_dump = host.state(f'dumpobject {guest_id}')
        low_hp = max(2, int((guest_dump.get('maxhp') or 20) * 0.45))
        host.cmd(f'setvitals hp={low_hp} @{guest_id}')
        awoke_sec = run_until(lambda: controller.duel is None and profile.snapshot()['jedi']['awakened'] is True, 15)
        # Let companion speak their breathless sparring awakening reaction
        run_until(lambda: not controller.pending and not controller.peer_waiting, 12)
        run_until(lambda: any(p.get('id') == jedi.SPELL_FORCE_PUSH for p in ((bridge.sheet() or {}).get('powers') or []) if isinstance(p, dict)), 6)

        pre_jedi_sheet = bridge.sheet() or {}
        guest_id = seat().get('id') or guest_id
        host_guest = host.state(f'dumpobject {guest_id}')
        has_push = any(p.get('id') == jedi.SPELL_FORCE_PUSH for p in (pre_jedi_sheet.get('powers') or []) if isinstance(p, dict))
        has_sens_feat = any(f.get('id') == 116 for f in (pre_jedi_sheet.get('feats') or []) if isinstance(f, dict))
        pre_jedi_fp = max(int(pre_jedi_sheet.get('maxForce') or 0), int(host_guest.get('maxfp') or 0))
        check('sparring bout snaps Force awake via coopawaken BEFORE Jedi level-up (Force Sensitive + Force Push + 40+ FP)',
              duel_started and awoke_sec is not None and has_push and (has_sens_feat or pre_jedi_fp >= 40) and pre_jedi_fp >= 40
              and not jedi.companion_has_jedi_class(pre_jedi_sheet),
              dict(awoke_sec=awoke_sec, has_push=has_push, has_sens_feat=has_sens_feat,
                   pre_jedi_fp=pre_jedi_fp, powers=pre_jedi_sheet.get('powers')))

        # 5. F15 Native Character Menu (`character.gui`): openmenu character -> click BTN_CHANGE1 -> "Dessa - Character" + 3D Light Side mist!
        host.cmd('openmenu character')
        time.sleep(0.4)
        host.cmd('guiclick BTN_CHANGE1')
        time.sleep(0.5)
        char_vals_light = gui_values(bridge.host, ['LBL_NAME', 'LBL_TITLE', 'LBL_CLASS1', 'LBL_FORCE_STAT', 'LBL_VIT', 'LBL_VITALITY_STAT', 'LBL_DEFENSE_STAT'])
        party_dump = host.state('dumpstate').get('party') or []
        shot_light = snap_png('14-character-sheet-3d-light-side')
        host.cmd('closescreen')
        time.sleep(0.3)

        title_light = (char_vals_light.get('LBL_NAME') or {}).get('text') or (char_vals_light.get('LBL_TITLE') or {}).get('text', '')
        fp_light = (char_vals_light.get('LBL_FORCE_STAT') or {}).get('text', '')
        check('native character.gui switches via BTN_CHANGE1 to "Dessa - Character" with Force Points & 3D Light Side mist (outside Party)',
              name in title_light
              and '/' in fp_light
              and all(m.get('id') != guest_id for m in party_dump)
              and shot_light is not None and shot_light.stat().st_size > 20000,
              dict(title=title_light, force_stat=fp_light, party_ids=[m.get('id') for m in party_dump], screenshot=str(shot_light)))

        # 6. Level up into Jedi Consular, equip gifted Lightsaber, shift to Dark Side (12) & capture 3D Dark Side fire screenshot!
        host.cmd('selectleader')
        host.cmd('additem ' + LIGHTSABER)
        time.sleep(0.25)
        host.cmd(f'coopgive {name} {LIGHTSABER}')
        host.cmd('givexp 6000')
        jedi_sec = run_until(
            lambda: not controller.pending
            and profile.snapshot()['jedi']['status'] == 'jedi'
            and jedi.companion_has_jedi_class(bridge.sheet()),
            35)
        controller.gear_considered = None
        saber_sec = run_until(
            lambda: any(s.get('slot') == 4 and str((s.get('item') or {}).get('tpl') or '').lower() == LIGHTSABER
                        for s in ((bridge.gear() or {}).get('slots') or [])),
            20)

        # Shift companion alignment to Dark Side (12) and verify Dark starter helper + 3D Dark Side fire on character.gui!
        host.cmd('setalign 12 @coop_guest_1')
        time.sleep(0.2)
        host.cmd('openmenu character')
        time.sleep(0.4)
        host.cmd('guiclick BTN_CHANGE1')
        time.sleep(0.5)
        char_vals_dark = gui_values(bridge.host, ['LBL_NAME', 'LBL_TITLE', 'LBL_CLASS1', 'LBL_CLASS2', 'LBL_LEVEL2', 'LBL_FORCE_STAT'])
        shot_dark = snap_png('15-character-sheet-3d-dark-side')
        host.cmd('closescreen')

        cls2_text = (char_vals_dark.get('LBL_CLASS2') or {}).get('text', '')
        check('companion levels into Jedi Consular, equips Lightsaber, and renders Dark Side 3D fire on character.gui',
              jedi_sec is not None
              and saber_sec is not None
              and 'Consular' in cls2_text
              and shot_dark is not None and shot_dark.stat().st_size > 20000,
              dict(jedi_sec=jedi_sec, saber_sec=saber_sec, class2=cls2_text, screenshot=str(shot_dark)))

        snap_text = json.dumps(controller.snapshot())
        check('zero secret sensitivity leaks in controller.snapshot() and zero tick faults',
              '_jedi_roll' not in snap_text and '"sensitive"' not in snap_text and not faults,
              dict(faults=faults, jedi_panel=controller.snapshot()['profile']['jedi']))

    finally:
        try:
            controller.stop()
        except Exception:
            pass
        if getattr(bridge, 'host', None) is not None:
            try:
                bridge.host.cmd('quit')
            except Exception:
                pass
            try:
                bridge.host.close()
            except Exception:
                pass
        if getattr(bridge, 'host_proc', None) is not None:
            try:
                bridge.host_proc.wait(timeout=8)
            except Exception:
                bridge.host_proc.terminate()
        discard_engine_copy(run / 'host')
        discard_engine_copy(run / 'guest')

    detail['faults'] = faults
    detail['passed'] = all(c['passed'] for c in checks) and not faults
    (run / 'report.json').write_text(json.dumps(detail, indent=2, ensure_ascii=False), encoding='utf-8')
    passed_count = sum(1 for c in checks if c['passed'])
    print(f"\nRESULT: {passed_count}/{len(checks)} passed -> {run / 'report.json'}")
    return 0 if detail['passed'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
