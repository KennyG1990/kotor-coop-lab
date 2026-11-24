"""Bot check: hidden Force-sensitivity roll, unlabelled signs, lessons & Jedi level-up on Wave 2 engine (zero Player2 calls).

Verifies in a disposable hidden KotOR Free Mode session (KCP-67 / F7):
  1. Before the player has a Jedi class, `companionstate.playerClasses` has 0 Jedi levels and no Force lesson is offered.
  2. Once the player has a Jedi class (`k2merge addclass 4`), `[Test whether they can feel the Force]` appears on the talk screen.
  3. Non-sensitive companion (`sensitive=False`): 3 lessons across 3 levels all fail (0%) and close permanently (`status='closed'`).
  4. Sensitive companion (`sensitive=True`, seeded RNG): Dantooine (`danm13`) arrival writes an unlabelled sign; 3 lessons across
     3 levels unlock Jedi training (`status='unlocked'`); next level-up takes `Jedi Consular` (`cooplevelupoptions 4` +
     `cooplevelupchoose c4|...`) accepted by the host, grants Force points & powers, switches discipline to `'lightsaber'`,
     and equips a gifted Lightsaber (`g_w_lghtsbr01`) in main hand (`slot 4`).
  5. `_jedi_roll` and `sensitive` never appear in `controller.snapshot()`, with zero controller tick faults.
"""
from datetime import datetime, timezone
import json
from pathlib import Path
import socket
import sys
import time
from unittest.mock import MagicMock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'tools'))
sys.path.insert(0, str(ROOT / 'tests'))
from smoke_reone import advance_dialogue, gameplay  # noqa: E402
from companion_launch_bot_check import Soft  # noqa: E402
from test_character_sheet import sheet  # noqa: E402
from kotor_player2 import jedi  # noqa: E402
from kotor_player2.controller import Controller  # noqa: E402
from kotor_player2.engine import GameBridge, available_port, discard_engine_copy, engine_set  # noqa: E402
from kotor_player2.profile import ProfileStore  # noqa: E402

GAME_ID = '12345678-1234-4234-8234-123456789abc'
LIGHTSABER = 'g_w_lghtsbr01'


class ScriptedJediClient:
    def __init__(self, game_id):
        pass

    def decide(self, profile, message, context, memory=None, talk=False):
        return dict(reply='Ready.', intent=dict(kind='keep', target_id=None, skill=None),
                    then=[], task=None, build=None, remember=[])

    def jedi_lesson(self, profile, own=None, partner='', teacher_jedi_level=1):
        return dict(
            willing=True,
            reply='All right. Tell me what to quiet in my head, and I will listen honestly.',
            thought='Strange thing to try, but I trust them enough to sit still for a minute.',
        )

    def choose_jedi_class(self, profile, own=None, alignment=None):
        return dict(
            class_id=jedi.JEDI_CONSULAR,
            adopt_lightsaber=True,
            why='A field medic patches wounds before making new ones; understanding the Force fits me best.',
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
    always_pass_rng = MagicMock()
    always_pass_rng.random.return_value = 0.12
    controller.jedi_rng = always_pass_rng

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
        leader_id = host.state('dumpstate').get('leader')
        bridge.where_in_journey()
        bridge.own_sheet = bridge.sheet()
        controller.tick()

        # 1. Before player has a Jedi class, no Force test/lesson row is offered
        pre_jedi_lvl = jedi.player_jedi_level(bridge.last_place)
        pre_rows = [r[1]['kind'] for r in controller._talk_extra_rows()]
        check('no Force lesson offered before player has a Jedi class',
              pre_jedi_lvl == 0 and 'jedi_lesson' not in pre_rows,
              dict(player_jedi_level=pre_jedi_lvl, playerClasses=(bridge.last_place or {}).get('playerClasses'), rows=pre_rows))

        # 2. Warp to Dantooine Jedi Enclave (danm13) & induct JediHost via BioWare's k_pdan_makejedi + levelup!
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
        bridge.own_sheet = bridge.sheet()
        controller._set(context=bridge.observe())
        post_rows = [r[0]['label'] for r in controller._talk_extra_rows() if r[1]['kind'] == 'jedi_lesson']
        check('player Jedi class unlocks [Test whether they can feel the Force] row on talk screen',
              jedi.player_jedi_level(bridge.last_place) >= 1 and jedi.TEST_LABEL in post_rows,
              dict(playerClasses=(bridge.last_place or {}).get('playerClasses'), rows=post_rows))

        # 3. Non-sensitive companion (sensitive=False): no sign on Dantooine, and 3 lessons across 3 levels fail & close permanently
        non_sens_signs = [e['text'] for e in controller._memory().select(kinds=('noted',), newest_first=False)
                          if e.get('how') == 'lived']
        for lesson_num in (1, 2, 3):
            cur_lvl = jedi.companion_level(bridge.sheet(), profile.snapshot())
            while cur_lvl <= profile.snapshot()['jedi']['last_lesson_level']:
                host.cmd('givexp 2500')
                run_until(lambda prev=cur_lvl: not controller.pending
                          and jedi.companion_level(bridge.sheet(), profile.snapshot()) > prev, 25)
                cur_lvl = jedi.companion_level(bridge.sheet(), profile.snapshot())
            bridge.own_sheet = bridge.sheet()
            controller._set(context=bridge.observe())
            run_until(lambda: not controller.pending, 10)
            controller._start_jedi_lesson(controller.snapshot()['context'])
            run_until(lambda expected=lesson_num: not controller.pending
                      and profile.snapshot()['jedi']['failures'] == expected, 12)

        closed_state = profile.snapshot()['jedi']
        check('non-sensitive companion gets no Force sign, fails all 3 lessons across 3 levels, and closes permanently',
              not non_sens_signs
              and closed_state['status'] == 'closed' and closed_state['failures'] == 3 and closed_state['successes'] == 0
              and not jedi.can_offer_lesson(profile.snapshot(), dict(level=9, classes=[]), bridge.last_place),
              dict(state=closed_state, signs=non_sens_signs))

        # 4. Sensitive companion (sensitive=True): Dantooine unlabelled sign + 3 passed lessons + Jedi Consular level-up + Lightsaber!
        with profile.lock:
            profile.data['_jedi_roll'] = dict(sensitive=True, signs_seen=[], last_sign_played=None)
        profile.set_jedi_state(jedi.default_state())
        controller._maybe_jedi_sign(controller.snapshot()['context'])

        lived_signs = [e['text'] for e in controller._memory().select(kinds=('noted',), newest_first=False)
                       if e.get('how') == 'lived']
        check('Dantooine arrival records an unlabelled sign for Force-sensitive companion without naming the Force',
              bool(lived_signs) and all('force' not in s.lower() and 'jedi' not in s.lower() for s in lived_signs),
              dict(signs=lived_signs))

        # Pass 3 lessons across 3 distinct companion levels
        for lesson_idx in (1, 2, 3):
            cur_lvl = jedi.companion_level(bridge.sheet(), profile.snapshot())
            while cur_lvl <= profile.snapshot()['jedi']['last_lesson_level']:
                host.cmd('givexp 5000')
                run_until(lambda prev=cur_lvl: not controller.pending
                          and jedi.companion_level(bridge.sheet(), profile.snapshot()) > prev, 25)
                cur_lvl = jedi.companion_level(bridge.sheet(), profile.snapshot())
            bridge.own_sheet = bridge.sheet()
            controller._set(context=bridge.observe())
            run_until(lambda: not controller.pending, 10)
            controller._start_jedi_lesson(controller.snapshot()['context'])
            run_until(lambda n=lesson_idx: not controller.pending
                      and profile.snapshot()['jedi']['successes'] == n, 12)

        unlocked_state = profile.snapshot()['jedi']
        # Now award XP for their next level -> _maybe_level takes Jedi Consular (class 4) via cooplevelupoptions 4!
        host.cmd('givexp 9000')
        jedi_sec = run_until(
            lambda: not controller.pending
            and profile.snapshot()['jedi']['status'] == 'jedi'
            and jedi.companion_has_jedi_class(bridge.sheet()),
            35)
        jedi_sheet = (bridge.observe() or {}).get('own_sheet') or bridge.sheet() or {}
        host_guest = host.state(f"dumpobject {seat()['id']}") if seat().get('id') else {}
        max_fp = max(int(jedi_sheet.get('maxForce') or 0), int(host_guest.get('maxfp') or 0))

        # Hand them a Lightsaber (g_w_lghtsbr01) and verify they equip it in main hand (slot 4)!
        host.cmd('selectleader')
        host.cmd('additem ' + LIGHTSABER)
        time.sleep(0.25)
        host.cmd(f'coopgive {name} {LIGHTSABER}')
        controller.gear_considered = None
        saber_sec = run_until(
            lambda: any(s.get('slot') == 4 and str((s.get('item') or {}).get('tpl') or '').lower() == LIGHTSABER
                        for s in ((bridge.gear() or {}).get('slots') or [])),
            20)
        main_hand = next((s.get('item') for s in ((bridge.gear() or {}).get('slots') or []) if s.get('slot') == 4), None)
        check('sensitive companion unlocks Jedi training, takes Jedi Consular level accepted by host, gains Force powers, and equips Lightsaber',
              unlocked_state['status'] == 'unlocked'
              and jedi_sec is not None
              and jedi.companion_has_jedi_class(jedi_sheet)
              and max_fp > 0
              and len(jedi_sheet.get('powers') or []) >= 1
              and (profile.snapshot().get('discipline') or {}).get('arms') == 'lightsaber'
              and saber_sec is not None,
              dict(jedi_sec=jedi_sec, saber_sec=saber_sec, classes=jedi_sheet.get('classes'),
                   maxForce=max_fp, powers=[p.get('name') for p in (jedi_sheet.get('powers') or [])[:4]],
                   discipline=profile.snapshot().get('discipline'), main_hand=(main_hand or {}).get('name')))

        # 5. Zero leak in controller.snapshot() and zero faults
        snap_dump = json.dumps(controller.snapshot())
        check('hidden Force-sensitivity roll never leaks to controller.snapshot() and zero tick faults occurred',
              '_jedi_roll' not in snap_dump and '"sensitive"' not in snap_dump and not faults,
              dict(panel_jedi=controller.snapshot()['profile'].get('jedi'), faults=faults[:3]))
    finally:
        controller.close_memory()
        bridge.close()
        for sub in ('host', 'guest'):
            if (run / sub).is_dir():
                try:
                    discard_engine_copy(run / sub)
                except Exception:
                    pass

    detail['faults'] = faults
    (run / 'report.json').write_text(json.dumps(detail, indent=2, ensure_ascii=False), encoding='utf-8')
    passed = sum(1 for c in checks if c['passed'])
    print(f"\njedi_bot_check: {passed}/{len(checks)} passed -> {run / 'report.json'}")
    return 0 if passed == len(checks) else 1


if __name__ == '__main__':
    raise SystemExit(main())
