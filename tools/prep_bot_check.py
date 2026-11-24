"""Bot check: pre-fight prep (use_item, use_power, 'then' chain) and out-of-combat Force recovery in a hidden game.

Runs GameBridge and Controller on a disposable hidden host+guest pair over an ephemeral UDP port with zero Player2 calls:
  1. Adrenal Alacrity ('guard' item in coopgear) executes via coopuseitem, decrements stack, and is recorded.
  2. Frag Grenade ('attack' item) is refused for prep in plain in-world words.
  3. Out-of-combat Force recovery casts Heal/Cure on a hurt partner before spending finite medpacs, restoring HP.
  4. A 3-step 'then' chain (use_item -> use_power -> interact door) runs in sequence without dropping steps early.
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
from test_character_sheet import sheet  # noqa: E402
from kotor_player2.controller import Controller  # noqa: E402
from kotor_player2.engine import GameBridge, available_port, engine_set  # noqa: E402
from kotor_player2.profile import ProfileStore  # noqa: E402

GAME_ID = '12345678-1234-4234-8234-123456789abc'
STIM = 'g_i_adrnaline002'
MEDPAC = 'g_i_medeqpmnt01'
GRENADE = 'g_w_fraggren01'
CHAIN_ORDER = 'Pop a stim, put up Force Aura, and open that door.'


class ScriptedPrep:
    door_id = None

    def __init__(self, game_id):
        pass

    def decide(self, profile, message, context, memory=None, talk=False):
        if message == CHAIN_ORDER and ScriptedPrep.door_id:
            return dict(
                reply='On it—taking a stim, calling on the Force, then opening it.',
                intent=dict(kind='use_item', target_id=None, skill=STIM),
                then=[
                    dict(kind='use_power', target_id=None, skill='Force Aura'),
                    dict(kind='interact', target_id=ScriptedPrep.door_id, skill=None),
                ],
                task=None, build=None, remember=[])
        return dict(reply='Ready.', intent=dict(kind='keep', target_id=None, skill=None),
                    then=[], task=None, build=None, remember=[])

    def choose_gear(self, profile, gear_now, recent=(), asked=(), own=None):
        return dict(changes=[], why='')

    def choose_style(self, profile, own, gear=None):
        return dict(feats=True, powers=True, grenades=True, why='')


def main():
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8', errors='replace')
    stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    run = ROOT / 'local/player2-engine-runs' / f'{stamp}-prep-bot'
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
                       'equipment': 'player', 'heals': False})
    profile.set_sheet(sheet())
    profile.mark_introduced()
    bridge = GameBridge(ROOT, profile, host_port=udp, visible=False,
                        host_runtime=run / 'host', guest_runtime=run / 'guest')
    controller = Controller(ROOT, profile, bridge=bridge, client_factory=ScriptedPrep)
    controller.chance = lambda: 0.99
    controller.last_life = float('inf')
    try:
        name = profile.snapshot()['name']
        bridge.launch_host()
        host = Soft(bridge.host)
        host.cmd('newgame 0 PrepHost')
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
                advance_dialogue(host)
                tick()
                if done():
                    return round(time.monotonic() - began, 1)
                time.sleep(0.12)
            return None

        def seat():
            return next((c.get('guest') or {} for c in host.state().get('clients', []) if c.get('name') == name), {})

        def bag_count(tpl):
            gear = bridge.gear() or {}
            return sum(i.get('stack', 1) for i in (gear.get('bag') or []) if str(i.get('tpl') or '').lower() == tpl)

        def noted():
            return [e['text'] for e in controller._memory().select(kinds=('noted',), newest_first=False)]

        run_until(lambda: controller.snapshot()['connected'] and seat().get('id'), 40)
        guest_id = seat()['id']
        # Give Jedi Consular class so permanent maxForcePoints > 0 survives buff recalculation, plus stims/medpacs/grenade.
        host.cmd(f'k2merge addclass 4 @{guest_id}')
        for tpl in (STIM, STIM, MEDPAC, MEDPAC, GRENADE):
            host.cmd('additem ' + tpl)
        time.sleep(0.4)
        for tpl in (STIM, STIM, MEDPAC, MEDPAC, GRENADE):
            host.cmd(f'coopgive {name} {tpl}')
        grant_out = host.cmd(f'grantall {guest_id} 10 120').get('output', [])
        run_until(lambda: bag_count(STIM) >= 2 and bag_count(MEDPAC) >= 2 and bool((bridge.sheet() or {}).get('powers')), 20)
        bridge.own_sheet = bridge.sheet()
        check('guest holds stims, medpacs, grenade, and Force powers',
              bag_count(STIM) == 2 and bag_count(MEDPAC) >= 2 and len((bridge.own_sheet or {}).get('powers') or []) > 5,
              dict(stims=bag_count(STIM), medpacs=bag_count(MEDPAC), grant=grant_out))

        # 1. Refusal on grenade via prep_intent
        refused_grenade = False
        try:
            bridge.intent(dict(kind='use_item', target_id=None, skill=GRENADE))
        except ValueError as error:
            refused_grenade = 'thrown at an enemy' in str(error)
        check('grenade is refused for out-of-combat prep', refused_grenade)

        # 2. Direct use_item on Adrenal Alacrity ('guard' item via coopuseitem)
        used_msg = bridge.intent(dict(kind='use_item', target_id=None, skill=STIM))
        controller._watch_prep(controller.snapshot()['context'])
        spent_stim = run_until(lambda: bag_count(STIM) == 1, 15)
        check('Adrenal Alacrity executes via coopuseitem and decrements stack',
              spent_stim is not None and 'Adrenal Alacrity' in used_msg and any('Adrenal Alacrity' in t for t in noted()),
              dict(msg=used_msg, stims_after=bag_count(STIM), noted=noted()[-2:]))

        # 3. Between-fight Force recovery: wound host leader to <= 33% HP, turn heals=True, verify Heal/Cure fires before medpacs
        party0 = (host.state('dumpstate').get('party') or [{}])[0]
        leader_id = host.state('dumpstate').get('leader')
        hurt_hp = max(1, int((party0.get('maxhp') or 6) // 3))
        medpacs_before = bag_count(MEDPAC)
        host.cmd(f'setvitals hp={hurt_hp} @{leader_id}')
        profile.configure({'heals': True})
        healed_sec = run_until(
            lambda: any((' used Heal on ' in t or ' used Cure on ' in t) for t in noted())
            and next((p for p in host.state('dumpstate').get('party', []) if p.get('id') == leader_id), {}).get('hp', 0) > hurt_hp,
            25)
        leader_after = next((p for p in host.state('dumpstate').get('party', []) if p.get('id') == leader_id), {})
        medpacs_after = bag_count(MEDPAC)
        check('between-fight Force recovery mends wounded leader without spending medpacs',
              healed_sec is not None and leader_after.get('hp', 0) > hurt_hp and medpacs_after == medpacs_before,
              dict(seconds=healed_sec, hurt_hp=hurt_hp, leader_hp=leader_after.get('hp'), medpacs=(medpacs_before, medpacs_after),
                   last_action=controller.snapshot()['last_action'], force=(bridge.own_sheet or {}).get('force'),
                   noted=noted()[-3:]))
        profile.configure({'heals': False})

        # 4. 3-step 'then' pre-fight chain: use_item (stim) -> use_power (Force Aura) -> interact (bedroom footlocker)
        ctx_now = bridge.observe()
        candidates = [x for x in (ctx_now.get('nearby') or []) if x.get('container') and not x.get('locked')]
        if not candidates:
            candidates = [x for x in (ctx_now.get('nearby') or [])
                          if x.get('type') in ('door', 'placeable') and x.get('tag') != 'galaxymap' and not x.get('locked')]
        target_obj = candidates[0] if candidates else None
        ScriptedPrep.door_id = target_obj['id'] if target_obj else None
        check('there is a nearby door or fixture for the 3-step prep chain', target_obj is not None, target_obj)
        if target_obj:
            controller._handle('chat', CHAIN_ORDER)
            chain_done = run_until(
                lambda: bag_count(STIM) == 0 and any('used Force Aura' in t for t in noted())
                and controller.step is None and not controller.plan,
                35)
            after_obj = next((x for x in host.state('dumpstate 80').get('nearby', []) if x.get('id') == target_obj['id']), {})
            last_act = controller.snapshot()['last_action']
            check('3-step prep chain runs stim -> Force Aura -> interact in order',
                  chain_done is not None and bag_count(STIM) == 0 and any('used Force Aura' in t for t in noted())
                  and last_act.startswith('They did what they set out to do:')
                  and (bool(after_obj.get('open')) or after_obj.get('itemCount') == 0),
                  dict(seconds=chain_done, stims_left=bag_count(STIM), item_count=after_obj.get('itemCount'),
                       last_action=last_act, noted=noted()[-4:]))
        check('no controller tick faults occurred', not faults, faults[:3])
    finally:
        controller.close_memory()
        bridge.close()
    (run / 'report.json').write_text(json.dumps(detail, indent=2, ensure_ascii=False), encoding='utf-8')
    passed = sum(1 for c in checks if c['passed'])
    print(f'prep_bot_check: {passed}/{len(checks)} passed -> {run / "report.json"}', flush=True)
    return 0 if passed == len(checks) else 1


if __name__ == '__main__':
    raise SystemExit(main())
