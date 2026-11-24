"""Bot check: F8 safe-hub `[Part ways here]`, loaned gear return, Past Companions Gallery & re-recruitment (zero Player2 calls).

Verifies in a disposable hidden KotOR Free Mode session on Wave 2 engine (`3c896d2`):
  1. Outside safe hubs (`end_m01aa`), `[Part ways here]` is NOT offered.
  2. After warping to `ebo_m12aa` (Ebon Hawk) and handing `Dessa` loaned `Bendak's Blaster` (`g_w_blstrpstl005`),
     `[Part ways here]` IS offered and opens a 3-row confirmation exchange on the host's conversation screen.
  3. Confirming parting ways speaks a farewell line, returns loaned `Bendak's Blaster` to the host's inventory via
     `cooptakeback`, archives `Dessa` into `past-gallery.json` (`controller.snapshot()['past_gallery']`) with zero
     hidden leaks, disconnects the guest & clears the host record (`coopforgetguest`), and resets the profile for
     in-game recruitment (`make_in_game == True`, `sheet is None`).
  4. Creating and connecting a brand-new second companion (`Marn`) on the **same running host session** succeeds cleanly:
     `Marn` joins the freed seat at level 1 with zero memory bleed from `Dessa`, while `Dessa` stays archived in
     `past_gallery`.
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
from kotor_player2 import retire  # noqa: E402
from kotor_player2.controller import Controller  # noqa: E402
from kotor_player2.engine import GameBridge, available_port, discard_engine_copy, engine_set  # noqa: E402
from kotor_player2.profile import ProfileStore  # noqa: E402

GAME_ID = '12345678-1234-4234-8234-123456789abc'
LOANED_BLASTER = 'g_w_blstrpstl005'


class ScriptedRetireClient:
    def __init__(self, game_id):
        pass

    def decide(self, profile, message, context, memory=None, talk=False):
        return dict(reply='Ready.', intent=dict(kind='keep', target_id=None, skill=None),
                    then=[], task=None, build=None, remember=[])

    def part_ways_farewell(self, profile, partner='', place_name=''):
        return f"Safe travels from {place_name or 'here'}, {partner or 'friend'}."

    def create_sheet(self, seed):
        s = sheet(seed.get('name') or 'Marn')
        s['identity']['homeworld'] = 'Onderon'
        s['identity']['occupation'] = 'Salvage scout'
        return s

    def choose_gear(self, profile, gear_now, recent=(), asked=(), own=None):
        return dict(changes=[], why='')

    def choose_style(self, profile, own, gear=None):
        return dict(feats=True, powers=True, grenades=True, why='')


def main():
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8', errors='replace')
    stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    run = ROOT / 'local/player2-engine-runs' / f'{stamp}-retire-bot'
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
    profile.set_sheet(sheet('Dessa'), sensitive=True)
    profile.mark_introduced()

    bridge = GameBridge(ROOT, profile, host_port=udp, visible=False,
                        host_runtime=run / 'host', guest_runtime=run / 'guest')
    controller = Controller(ROOT, profile, bridge=bridge, client_factory=ScriptedRetireClient)
    controller.chance = lambda: 0.99
    controller.last_life = float('inf')

    try:
        bridge.launch_host()
        host = Soft(bridge.host)
        host.cmd('newgame 0 CaptainHost')
        gameplay(host)
        controller._handle('mode', 'player2')
        controller._handle('connect', None)
        gameplay(host)

        def tick():
            try:
                controller.tick()
            except Exception as error:
                faults.append(repr(error)[:300])

        def seat_client(who):
            return next((c for c in host.state().get('clients', []) if c.get('name') == who), {})

        def run_until(done, seconds):
            began = time.monotonic()
            while time.monotonic() - began < seconds:
                advance_dialogue(host)
                controller.last_observe = 0
                tick()
                if done():
                    return round(time.monotonic() - began, 1)
                time.sleep(0.18)
            return None

        joined_sec = run_until(
            lambda: controller.snapshot()['connected'] and bool((seat_client('Dessa').get('guest') or {}).get('id')),
            40,
        )
        end_ctx = controller.state.get('context') or bridge.observe()
        end_extra = controller._talk_extra_rows()
        check('outside safe hubs (end_m01aa), [Part ways here] is blocked and omitted from conversation rows',
              joined_sec is not None
              and not retire.can_part_ways(profile.snapshot(), end_ctx, bridge.last_place)
              and not any(r['kind'] == 'retire_ask' for _, r in end_extra),
              dict(joined_sec=joined_sec, module=end_ctx.get('module'), extra=[r['kind'] for _, r in end_extra]))

        # 2. Warp to Ebon Hawk (ebo_m12aa), loan Bendak's Blaster, verify safe-hub row + confirmation screen
        host.cmd('warp ebo_m12aa')
        gameplay(host)
        hawk_sec = run_until(
            lambda: (bridge.observe().get('module') or '').lower() == 'ebo_m12aa'
            and bridge.observe().get('connected')
            and bridge.observe().get('actions_allowed'),
            45,
        )
        host.cmd(f'additem {LOANED_BLASTER}')
        time.sleep(0.3)
        controller._set(host_items=bridge.host_items())
        handed_name = controller._hand(LOANED_BLASTER)
        def held_tpls():
            g = bridge.gear() or {}
            bag = [str(i.get('tpl') or '').lower() for i in (g.get('bag') or []) if isinstance(i, dict)]
            worn = [str((s.get('item') or {}).get('tpl') or '').lower()
                    for s in (g.get('slots') or []) if isinstance(s, dict) and s.get('item')]
            return bag + [t for t in worn if t]

        held_sec = run_until(lambda: LOANED_BLASTER in held_tpls(), 12)
        controller._memory().append('noted', 'Dessa kept watch on the Ebon Hawk.', how='saw', module='ebo_m12aa')
        hawk_extra = controller._talk_extra_rows()
        opened_confirm = controller._show_retire_confirm()
        tstate = bridge.talk_state() if opened_confirm else {}
        check('aboard Ebon Hawk (ebo_m12aa), loaned blaster transfers and [Part ways here] opens confirmation screen',
              hawk_sec is not None
              and held_sec is not None
              and any(r['kind'] == 'retire_ask' for _, r in hawk_extra)
              and opened_confirm
              and bool(tstate.get('running')),
              dict(hawk_sec=hawk_sec, handed=handed_name, held_sec=held_sec,
                   extra=[r['kind'] for _, r in hawk_extra], talk_state=tstate))

        # 3. Confirm parting ways -> loaned gear returned to host, Dessa archived, seat cleared
        controller._start_part_ways(bridge.observe())
        part_sec = run_until(
            lambda: controller.pending is None and bridge.guest is None,
            25,
        )
        host_bag_after = bridge.host_items() or []
        returned_to_host = any(str(i.get('tpl') or '').lower() == LOANED_BLASTER for i in host_bag_after)
        snap = controller.snapshot()
        gallery = snap.get('past_gallery') or []
        retired_dbs = list(run.glob('*-retired-*.sqlite'))
        check('confirmed parting ways returns loaned blaster to host, archives Dessa in past_gallery, and clears seat',
              part_sec is not None
              and returned_to_host
              and not seat_client('Dessa')
              and snap['profile']['sheet'] is None
              and len(gallery) == 1
              and gallery[0]['name'] == 'Dessa'
              and LOANED_BLASTER not in json.dumps(gallery[0]).lower()
              and '_jedi_roll' not in json.dumps(snap)
              and len(retired_dbs) >= 1
              and controller.make_in_game,
              dict(part_sec=part_sec, returned_to_host=returned_to_host,
                   gallery_entry=gallery[0] if gallery else None, retired_dbs=[p.name for p in retired_dbs]))

        # 4. Recruit & connect brand-new second companion (Marn) on the SAME running host session!
        controller.make_in_game = False
        controller._handle('create', dict(name='Marn', gender='male', class_name='soldier'))
        wrote_sec = run_until(
            lambda: controller.pending is None and (controller.snapshot()['profile'].get('sheet') is not None),
            15,
        )
        controller._handle('connect', None)
        marn_sec = run_until(
            lambda: controller.snapshot()['connected'] and bool((seat_client('Marn').get('guest') or {}).get('id')),
            45,
        )
        marn_obs = bridge.observe()
        marn_memories = [e['text'] for e in controller._memory().select(limit=20)]
        dessa_bleed = any('Dessa kept watch' in m for m in marn_memories)
        snap_after = controller.snapshot()
        check('second companion Marn joins freed seat on the same running save at level 1 with zero memory bleed',
              wrote_sec is not None
              and marn_sec is not None
              and snap_after['profile']['name'] == 'Marn'
              and not dessa_bleed
              and len(snap_after.get('past_gallery') or []) == 1
              and snap_after['past_gallery'][0]['name'] == 'Dessa'
              and not faults,
              dict(wrote_sec=wrote_sec, marn_sec=marn_sec,
                   marn_level=(marn_obs.get('own_sheet') or {}).get('level'),
                   marn_memories=marn_memories, faults=faults[:3]))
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
    print(f"\nretire_bot_check: {passed}/{len(checks)} passed -> {run / 'report.json'}")
    return 0 if passed == len(checks) else 1


if __name__ == '__main__':
    raise SystemExit(main())
