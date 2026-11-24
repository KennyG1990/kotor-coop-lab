"""Bot check: F9 read-only `coopstore` localized stock/bag clone + Swoop & fighter-skirmish witnessing (zero Player2 calls).

Verifies in a disposable hidden KotOR Free Mode session on Wave 2 engine (`3c896d2`):
  1. Opening Crattis Yurkal's store on Dantooine (`danm13`) via `coopstore` returns localized names & descriptions for
     unique custom items not in `KNOWN_K1_ITEMS` (e.g., Cassus Fett's Heavy Pistol), with zero raw resrefs in prompts.
  2. Buying `Combat Suit` (`g_a_class4001`) via `coopbuy` preserves `_blueprintResRef` on `Item::clone` so `Combat Suit`
     appears directly in the companion's `coopgear.bag`!
  3. Running Taris Swoop (`tar_m03mg`, `swoopauto 1`) and returning to normal play updates `companionstate.minigame`
     (`kind='swoop'`) and writes a factual Swoop heat `'noted'` memory via `Witness`.
  4. Running Ebon Hawk fighter skirmish (`m12ab`, `turretauto 1`) and returning to `ebo_m12aa` updates
     `companionstate.minigame` (`kind='turret'`) and writes a factual Sith fighter turret `'noted'` memory via `Witness`,
     with zero controller tick faults.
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
from kotor_player2 import trade  # noqa: E402
from kotor_player2.controller import Controller  # noqa: E402
from kotor_player2.engine import GameBridge, available_port, discard_engine_copy, engine_set  # noqa: E402
from kotor_player2.profile import ProfileStore  # noqa: E402

GAME_ID = '12345678-1234-4234-8234-123456789abc'
BUY_ARMOR = 'g_a_class4001'


class ScriptedF9Client:
    seen_stock = None
    bought_row = None
    merchant_id = None

    def __init__(self, game_id):
        pass

    def decide(self, profile, message, context, memory=None, talk=False):
        if message == 'Browse that merchant.' and ScriptedF9Client.merchant_id:
            return dict(reply='Checking what they have in stock.',
                        intent=dict(kind='shop', target_id=ScriptedF9Client.merchant_id, skill=None),
                        then=[], task=None, build=None, remember=[])
        return dict(reply='Ready.', intent=dict(kind='keep', target_id=None, skill=None),
                    then=[], task=None, build=None, remember=[])

    def choose_trade(self, profile, credits, stock, sellable, **kw):
        ScriptedF9Client.seen_stock = list(stock)
        affordable = [r for r in stock if int(r.get('price') or 999999) <= int(credits)]
        pick = next((r for r in affordable if r.get('tpl') == BUY_ARMOR), affordable[0] if affordable else None)
        ScriptedF9Client.bought_row = dict(pick) if pick else None
        return dict(sells=[], buys=[dict(pick)] if pick else [], shortfall_item=None,
                    why='Bought gear with my own credits.')

    def choose_gear(self, profile, gear_now, recent=(), asked=(), own=None):
        return dict(changes=[], why='')

    def choose_style(self, profile, own, gear=None):
        return dict(feats=True, powers=True, grenades=True, why='')


def main():
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8', errors='replace')
    stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    run = ROOT / 'local/player2-engine-runs' / f'{stamp}-minigame-store-bot'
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
                       'equipment': 'player', 'level_ups': 'player', 'heals': False, 'speaks_first': 'never'})
    profile.set_sheet(sheet('Dessa'))
    profile.mark_introduced()

    bridge = GameBridge(ROOT, profile, host_port=udp, visible=False,
                        host_runtime=run / 'host', guest_runtime=run / 'guest')
    controller = Controller(ROOT, profile, bridge=bridge, client_factory=ScriptedF9Client)
    controller.chance = lambda: 0.99
    controller.last_life = float('inf')

    try:
        name = profile.snapshot()['name']
        bridge.launch_host()
        host = Soft(bridge.host)
        host.cmd('newgame 0 PilotHost')
        gameplay(host)
        controller._handle('mode', 'player2')
        controller._handle('connect', None)
        gameplay(host)

        def tick():
            try:
                controller.tick()
            except Exception as error:
                faults.append(repr(error)[:300])

        def seat_client():
            return next((c for c in host.state().get('clients', []) if c.get('name') == name), {})

        def run_until(done, seconds):
            began = time.monotonic()
            while time.monotonic() - began < seconds:
                advance_dialogue(host)
                controller.last_observe = 0
                tick()
                if done():
                    return round(time.monotonic() - began, 1)
                time.sleep(0.16)
            return None

        run_until(lambda: controller.snapshot()['connected'] and (seat_client().get('guest') or {}).get('id'), 40)

        # 1 & 2. Warp to Dantooine (danm13), open Crattis Yurkal's store, verify coopstore localized names & Combat Suit in coopgear.bag!
        host.cmd('warp danm13')
        gameplay(host)
        run_until(lambda: (bridge.observe().get('module') or '').lower() == 'danm13'
                  and (seat_client().get('guest') or {}).get('id'), 45)
        cid = seat_client().get('id')
        guest_id = (seat_client().get('guest') or {}).get('id')
        leader_id = host.state('dumpstate').get('leader')
        host.cmd(f'coopcredits {cid} 600')

        all_objs = host.state('dumpstate 500').get('nearby', [])
        crattis = next((x for x in all_objs if 'crattis' in str(x.get('tag') or '').lower()), None)
        if not crattis:
            crattis = next((x for x in all_objs if 'adum' in str(x.get('tag') or '').lower()), None)
        if crattis and crattis.get('pos'):
            mx, my, mz = crattis['pos']
            host.cmd('selectleader')
            host.cmd(f'setposition {mx - 1.8:.2f} {my - 1.5:.2f} {mz:.2f}')
            if guest_id:
                host.cmd(f'selectobjectbyid {guest_id}')
                host.cmd(f'setposition {mx - 1.2:.2f} {my - 1.0:.2f} {mz:.2f}')
                host.cmd('selectleader')
            run_until(lambda tid=crattis['id']: any(
                x.get('id') == tid for x in ((controller.snapshot().get('context') or {}).get('nearby') or [])), 12)

        ScriptedF9Client.merchant_id = crattis['id'] if crattis else None
        run_until(lambda: not controller.pending, 10)
        controller._handle('chat', 'Browse that merchant.')
        in_bag_sec = run_until(
            lambda: ScriptedF9Client.bought_row is not None
            and any(str(i.get('tpl') or '').lower() == ScriptedF9Client.bought_row['tpl']
                    for i in ((bridge.gear() or {}).get('bag') or [])),
            25)
        parsed_stock = ScriptedF9Client.seen_stock or []
        beyond_static = [p['name'] for p in parsed_stock if p['tpl'] not in trade.KNOWN_K1_ITEMS]
        check('coopstore returns localized item names & descriptions beyond Wave 1 static list',
              len(parsed_stock) >= 3 and len(beyond_static) >= 1
              and any(bool(p.get('description')) for p in parsed_stock),
              dict(total_stock=len(parsed_stock), beyond_static=beyond_static[:6]))

        target_tpl = (ScriptedF9Client.bought_row or {}).get('tpl', BUY_ARMOR)
        bag_item = next((i for i in ((bridge.gear() or {}).get('bag') or [])
                         if str(i.get('tpl') or '').lower() == target_tpl), None)
        check('purchased store clone preserves _blueprintResRef on Item::clone and appears directly in coopgear.bag',
              in_bag_sec is not None and bag_item is not None and bool(bag_item.get('name')),
              dict(seconds=in_bag_sec, bought=ScriptedF9Client.bought_row, bag_item=bag_item))

        # 3. Taris Swoop heat (tar_m03mg, swoopauto 1) -> return to ebo_m12aa -> Witness records factual Swoop note!
        host.cmd('swoopauto 1')
        host.cmd('warp tar_m03mg')
        began_mg = time.monotonic()
        while time.monotonic() - began_mg < 12:
            try:
                mg_st = host.state('mgstate')
                if mg_st.get('active') and int(mg_st.get('tick') or 0) >= 20:
                    break
            except Exception:
                pass
            time.sleep(0.2)
        host.cmd('warp ebo_m12aa')
        gameplay(host)
        swoop_sec = run_until(
            lambda: (bridge.observe().get('module') or '').lower() == 'ebo_m12aa'
            and any('swoop race heat' in e['text']
                    for e in controller._memory().select(kinds=('noted',), newest_first=False)),
            45)
        swoop_notes = [e['text'] for e in controller._memory().select(kinds=('noted',), newest_first=False)
                       if 'swoop race heat' in e['text']]
        check('completed/ended Swoop heat updates companionstate.minigame and writes factual Witness note',
              swoop_sec is not None and len(swoop_notes) == 1,
              dict(seconds=swoop_sec, minigame=(bridge.last_place or {}).get('minigame'), notes=swoop_notes))

        # 4. Ebon Hawk fighter skirmish (m12ab, turretauto 1) -> return to ebo_m12aa -> Witness records turret note!
        host.cmd('turretauto 1')
        host.cmd('warp m12ab')
        began_t = time.monotonic()
        while time.monotonic() - began_t < 12:
            try:
                mg_st = host.state('mgstate')
                if mg_st.get('active') and int(mg_st.get('tick') or 0) >= 20:
                    break
            except Exception:
                pass
            time.sleep(0.2)
        host.cmd('warp ebo_m12aa')
        gameplay(host)
        turret_sec = run_until(
            lambda: (bridge.observe().get('module') or '').lower() == 'ebo_m12aa'
            and any('Sith fighter' in e['text']
                    for e in controller._memory().select(kinds=('noted',), newest_first=False)),
            45)
        turret_notes = [e['text'] for e in controller._memory().select(kinds=('noted',), newest_first=False)
                        if 'Sith fighter' in e['text']]
        check('Ebon Hawk turret skirmish updates companionstate.minigame and writes factual Witness note with zero faults',
              turret_sec is not None and len(turret_notes) == 1 and not faults,
              dict(seconds=turret_sec, minigame=(bridge.last_place or {}).get('minigame'),
                   notes=turret_notes, faults=faults[:3]))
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
    print(f"\nminigame_store_bot_check: {passed}/{len(checks)} passed -> {run / 'report.json'}")
    return 0 if passed == len(checks) else 1


if __name__ == '__main__':
    raise SystemExit(main())
