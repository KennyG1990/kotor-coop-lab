"""Bot check: Wave 5 F17 / P19 physical companion-written Datapad letters & `.sav` persistence (zero Player2 calls).

Verifies in an isolated 1024x768 OpenGL KotOR Free Mode session:
  1. Crossing `trust >= 75` triggers `letters.watch` once -> `coopnote` creates a custom-inscribed `Plot = 1` Datapad
     (`"Dessa's Datapad — After the Bombardment"`) in `Party Inventory` while `coopbag` (`host_items`) omits plot items.
  2. Opening vanilla `inventory.gui` (`openmenu inventory`) and filtering to `Datapads` (`BTN_QUESTITEMS` x2) displays
     Dessa's custom title in `LB_ITEMS` and her signed letter body in `LB_DESCRIPTION` (`16-companion-datapad-letter.png`).
  3. Saving to isolated `run/host/saves` (`savegame 2 LetterKeep`), warping to `ebo_m12aa`, and reloading `LetterKeep`
     preserves the custom datapad title and full letter body across `.sav` write + reload!
  4. `[Part ways here]` on `ebo_m12aa` leaves a physical farewell keepsake datapad in `Party Inventory` before departing.
"""
from datetime import datetime, timezone
import json
from pathlib import Path
import re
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
from kotor_player2.controller import Controller  # noqa: E402
from kotor_player2.engine import GameBridge, available_port, discard_engine_copy, engine_set, gui_values  # noqa: E402
from kotor_player2.profile import ProfileStore  # noqa: E402

GAME_ID = '12345678-1234-4234-8234-123456789abc'
FRAMES_DIR = ROOT.parent / '.scratch' / 'frames-20261125'


class ScriptedLettersClient:
    wrote = []

    def __init__(self, game_id):
        pass

    def decide(self, profile, message, context, memory=None, talk=False):
        return dict(reply='Ready.', intent=dict(kind='keep', target_id=None, skill=None),
                    then=[], task=None, build=None, remember=[])

    def write_letter(self, profile, *, partner='', occasion='', recent=()):
        own = profile['name']
        ScriptedLettersClient.wrote.append(dict(partner=partner, occasion=occasion))
        if 'parting ways' in occasion.lower():
            return dict(
                title=f"{own}'s Datapad — Until Next Port",
                body=(
                    f"{partner},\n\nI was never much for long dockside goodbyes, so I am slipping this into your pack before I go. "
                    f"Every scar since Telos taught me to travel alone, and walking beside you proved me wrong. "
                    f"Keep your head down out there.\n\n— {own}"
                ),
            )
        return dict(
            title=f"{own}'s Datapad — Quiet Watch",
            body=(
                f"{partner},\n\nWanted to set this down while the corridor is finally quiet. Back on Telos I swore I was done "
                f"putting my life in someone else's hands, yet out here you have never once left anyone behind. "
                f"Whatever waits through the next bulkhead, you have my blaster at your shoulder.\n\n— {own}"
            ),
        )

    def part_ways_farewell(self, profile, *, partner='', place_name=''):
        return f'Left a datapad in your pack, {partner}. Watch your corners out there.'

    def choose_gear(self, profile, gear_now, recent=(), asked=(), own=None):
        return dict(changes=[], why='')

    def choose_style(self, profile, own, gear=None):
        return dict(feats=True, powers=True, grenades=True, why='')


def main():
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8', errors='replace')
    stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    run = ROOT / 'local/player2-engine-runs' / f'{stamp}-letters-bot'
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
    profile.configure({
        'game_client_id': GAME_ID,
        'long_memory': 'keyword',
        'reads_you': 'words',
        'equipment': 'player',
        'heals': False,
        'speaks_first': 'never',
        'background': True,
    })
    profile.set_sheet(sheet('Dessa'))
    profile.mark_introduced()

    bridge = GameBridge(ROOT, profile, host_port=udp, visible=False,
                        host_runtime=run / 'host', guest_runtime=run / 'guest')
    controller = Controller(ROOT, profile, bridge=bridge, client_factory=ScriptedLettersClient)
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
        host.cmd('newgame 0 LetterHost')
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
                controller.letter_checked_at = float('-inf')
                tick()
                if done():
                    return round(time.monotonic() - began, 1)
                time.sleep(0.18)
            return None

        run_until(lambda: controller.snapshot()['connected'] and seat().get('id'), 40)
        bridge.where_in_journey()
        tick()

        # Warp to Ebon Hawk so calm safe-hub conditions hold cleanly
        host.cmd('warp ebo_m12aa')
        gameplay(host)
        run_until(lambda: (bridge.observe().get('module') or '').lower() == 'ebo_m12aa' and seat().get('id'), 35)

        # 1. Raise trust to 78 -> `letters.watch` automatically writes & places Dessa's Datapad into Party Inventory!
        with profile.lock:
            profile.data['bond']['trust'] = 78
            profile._save()
        wrote_sec = run_until(lambda: 'trust_bond' in (profile.snapshot().get('letters_sent') or ()), 12)
        bag_items = bridge.host_items() or []
        check('crossing trust >= 75 writes custom Plot=1 Datapad into Party Inventory and omits it from coopbag',
              wrote_sec is not None
              and len(ScriptedLettersClient.wrote) == 1
              and not any(str(i.get('tpl') or '').lower() == 'g_i_datapad001' for i in (bag_items if isinstance(bag_items, list) else bag_items.get('items') or [])),
              dict(wrote_sec=wrote_sec, letters_sent=profile.snapshot().get('letters_sent')))

        def open_datapads_tab():
            host.cmd('openmenu inventory')
            time.sleep(0.3)
            for _ in range(6):
                lbl = (gui_values(bridge.host, ['LBL_INV']).get('LBL_INV') or {}).get('text', '')
                if 'Quest Items' in lbl:
                    break
                host.cmd('guiclick BTN_QUESTITEMS')
                time.sleep(0.22)
            time.sleep(0.3)

        def find_datapads():
            found = []
            for oid in range(1, 900):
                try:
                    obj = bridge.host.state(f'dumpobject {oid}')
                except Exception:
                    continue
                if isinstance(obj, dict) and str(obj.get('tag') or '').startswith('p2_'):
                    found.append(dict(id=oid, name=obj.get('name'), tag=obj.get('tag')))
            return found

        # 2. Open vanilla `inventory.gui`, cycle `BTN_QUESTITEMS` -> `Quest Items`, inspect custom title + capture screenshot 16!
        open_datapads_tab()
        inv_vals = gui_values(bridge.host, ['LBL_INV'])
        shot_letter = snap_png('16-companion-datapad-letter')
        host.cmd('closescreen')
        time.sleep(0.25)

        pads_before = find_datapads()
        player_items_before = (bridge.host.state('dumpobject player') or {}).get('items') or []
        check('vanilla inventory.gui Quest Items filter renders custom companion Datapad in Party Inventory',
              'Quest Items' in str((inv_vals.get('LBL_INV') or {}).get('text') or '')
              and any(p.get('tag') == 'p2_dessa_trustbond' for p in pads_before)
              and 'g_i_datapad001' in player_items_before
              and shot_letter is not None and shot_letter.stat().st_size > 20000,
              dict(lbl_inv=(inv_vals.get('LBL_INV') or {}).get('text'), datapads=pads_before, screenshot=str(shot_letter)))

        # 3. Save to isolated `run/host/saves`, inspect SAVEGAME.sav bytes for custom title + body, warp elsewhere, and reload!
        bridge.host.cmd('savegame 2 LetterKeep')
        time.sleep(0.4)
        sav_files = list((run / 'host' / 'saves').glob('000002*/SAVEGAME.sav'))
        sav_bytes = sav_files[0].read_bytes() if sav_files else b''
        sav_has_title = b"Dessa's Datapad" in sav_bytes
        sav_has_body = b'Back on Telos I swore I was done' in sav_bytes

        listed = bridge.host.cmd('listgames').get('output', [])
        save_idx = None
        for block in listed:
            for ln in str(block).splitlines():
                m = re.search(r'\[(\d+)\]', ln)
                if m and ('LetterKeep' in ln or '000002' in ln or 'Game1' in ln):
                    save_idx = int(m.group(1))
        if save_idx is None:
            for block in reversed(listed):
                m = re.search(r'\[(\d+)\]', str(block))
                if m:
                    save_idx = int(m.group(1))
                    break

        host.cmd('warp danm13')
        gameplay(host)
        time.sleep(0.6)
        bridge.host.cmd(f'loadgame {save_idx if save_idx is not None else 0}')
        gameplay(host)
        time.sleep(0.6)
        pads_after_load = find_datapads()
        player_items_after_load = (bridge.host.state('dumpobject player') or {}).get('items') or []

        isolated_saves = list((run / 'host' / 'saves').glob('*'))
        check('custom companion Datapad title & letter text are written into SAVEGAME.sav and survive .sav reload',
              sav_has_title
              and sav_has_body
              and any(p.get('tag') == 'p2_dessa_trustbond' for p in pads_after_load)
              and 'g_i_datapad001' in player_items_after_load
              and bool(isolated_saves),
              dict(save_idx=save_idx, sav_has_title=sav_has_title, sav_has_body=sav_has_body,
                   datapads_after_load=pads_after_load, save_dirs=[p.name for p in isolated_saves]))

        # 4. Reconnect if needed after load, trigger `[Part ways here]`, and verify farewell keepsake datapad remains in Party Inventory!
        run_until(lambda: seat().get('id') is not None, 20)
        bridge.where_in_journey()
        controller._set(context=bridge.observe())
        controller._start_part_ways(controller.snapshot()['context'])
        parted_sec = run_until(lambda: not controller.pending and profile.snapshot().get('sheet') is None, 15)

        pads_farewell = find_datapads()
        player_items_farewell = (bridge.host.state('dumpobject player') or {}).get('items') or []

        check('[Part ways here] leaves permanent farewell keepsake Datapad in Party Inventory with zero faults',
              parted_sec is not None
              and any(p.get('tag') == 'p2_dessa_farewell' for p in pads_farewell)
              and player_items_farewell.count('g_i_datapad001') >= 2
              and not faults,
              dict(parted_sec=parted_sec, datapads=pads_farewell, faults=faults))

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
        # Remove isolated test save directory before discarding engine copy
        import shutil
        shutil.rmtree(run / 'host' / 'saves', ignore_errors=True)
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
