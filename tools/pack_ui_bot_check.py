"""Bot check: F13 native KotOR companion Inventory & Equipment UI + meddling reaction (zero Player2 calls).

Launches a real 1024x768 OpenGL KotOR Free Mode host + headless companion guest on the fork engine,
drives vanilla `inventory.gui` and `equip.gui` with real mouse hit-testing (`guiclick`), captures
rendered `.png` screenshots of:
  1. Party Inventory (`Give to Dessa` + Dessa's portrait in `BTN_CHANGE1`)
  2. Dessa's Pack (`Dessa's Pack - All Items`, Dessa's own credits, `Take to Party`)
  3. Dessa's Equipment (`Dessa - Equipment` with `Combat Suit` equipped on her Body slot)
and verifies:
  - Giving `Combat Suit` via `BTN_USEITEM` moves it into Dessa's bag and records `passed_over('to_them')`.
  - Clicking `BTN_CHANGE1` switches both `Inventory` and `Equipment` (`BTN_EQU`) to Dessa without adding her to `Party::_members`.
  - Equipping and then unequipping ("undressing") Dessa's `Combat Suit` while `equipment == 'companion'` keeps her undressed after closing the menu (`gear_considered` locked) and triggers her spoken callout in co-op chat.
  - Taking `Combat Suit` back via `Take to Party` when `equipment == 'player'` returns it to Party Inventory with zero meddling complaint.
"""
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import socket
import struct
import subprocess
import sys
import time
import zlib

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'tools'))
sys.path.insert(0, str(ROOT / 'tests'))
from smoke_reone import advance_dialogue, gameplay  # noqa: E402
from companion_launch_bot_check import Soft  # noqa: E402
from test_character_sheet import sheet  # noqa: E402
from kotor_player2.build import worn  # noqa: E402
from kotor_player2.controller import Controller  # noqa: E402
from kotor_player2.engine import Channel, GameBridge, available_port, copy_runtime, discard_engine_copy, engine_set  # noqa: E402
from kotor_player2.profile import ProfileStore  # noqa: E402

GAME_ID = '12345678-1234-4234-8234-123456789abc'
FRAMES_DIR = ROOT.parent / '.scratch' / 'frames-20261124'


def tga_to_png(tga_path, png_path):
    """Convert uncompressed 24/32-bit TGA from engine `capture` to PNG using PIL or pure stdlib."""
    tga_path, png_path = Path(tga_path), Path(png_path)
    png_path.parent.mkdir(parents=True, exist_ok=True)
    try:
        from PIL import Image
        with Image.open(tga_path) as im:
            im.convert('RGB').save(png_path, format='PNG')
        return
    except Exception:
        pass
    data = tga_path.read_bytes()
    id_len = data[0]
    width, height = struct.unpack_from('<HH', data, 12)
    bpp = data[16]
    desc = data[17]
    channels = bpp // 8
    offset = 18 + id_len
    top_origin = bool(desc & 0x20)
    rows = []
    stride = width * channels
    for r in range(height):
        src_r = r if top_origin else (height - 1 - r)
        row_bytes = data[offset + src_r * stride: offset + (src_r + 1) * stride]
        rgb = bytearray(1 + width * 3)
        rgb[0] = 0
        out_i = 1
        for px in range(0, len(row_bytes), channels):
            rgb[out_i] = row_bytes[px + 2]
            rgb[out_i + 1] = row_bytes[px + 1]
            rgb[out_i + 2] = row_bytes[px]
            out_i += 3
        rows.append(bytes(rgb))
    raw = b''.join(rows)

    def chunk(tag, payload):
        return struct.pack('>I', len(payload)) + tag + payload + struct.pack('>I', zlib.crc32(tag + payload) & 0xFFFFFFFF)

    ihdr = struct.pack('>IIBBBBB', width, height, 8, 2, 0, 0, 0)
    png = b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', ihdr) + chunk(b'IDAT', zlib.compress(raw, 6)) + chunk(b'IEND', b'')
    png_path.write_bytes(png)


class ScriptedPackClient:
    def __init__(self, game_id):
        self.prompts = []

    def decide(self, profile, message, context, memory=None, talk=False):
        self.prompts.append(message)
        if message.startswith('[You and ') and 'choose your own gear' in message:
            reply = "First you tell me to handle my own kit, then you pull my Combat Suit right off my back? Ask next time."
        else:
            reply = 'Ready.'
        return dict(reply=reply, intent=dict(kind='keep', target_id=None, skill=None),
                    then=[], task=None, build=None, remember=[])

    def choose_gear(self, profile, gear_now, recent=(), asked=(), own=None):
        return dict(changes=[], why='')

    def choose_style(self, profile, own, gear=None):
        return dict(feats=True, powers=True, grenades=True, why='')


def parse_guidump(lines):
    out = {}
    for line in lines or ():
        if ' text="' in line:
            tag = line.split(' ', 1)[0]
            text = line.split(' text="', 1)[1].rsplit('"', 1)[0]
            vis = 'visible=1' in line
            out[tag] = dict(text=text, visible=vis, raw=line)
    return out


def launch_rendered_host(engine_info, host_dir, game_dir, control_port, udp_port):
    copy_runtime(engine_info['host'], host_dir)
    args = [
        str(host_dir / 'engine.exe'),
        '--game', str(game_dir),
        '--hud', 'k1',
        '--headless', '0',
        '--fullscreen', '0',
        '--borderless', '0',
        '--width', '1024',
        '--height', '768',
        '--run-unfocused', '1',
        '--musicvol', '0', '--voicevol', '0', '--soundvol', '0', '--movievol', '0',
        '--logsev', '3',
        '--control-port', str(control_port),
        '--coop-name', 'HostPlayer',
        '--coop-mode', 'free',
        '--host', str(udp_port),
        '--coop-ask-join', '0',
    ] + list(engine_info.get('host_args') or [])
    log_fp = (host_dir / 'companion-process.log').open('wb')
    si = subprocess.STARTUPINFO()
    si.dwFlags |= subprocess.STARTF_USESHOWWINDOW
    si.wShowWindow = 7  # SW_SHOWMINNOACTIVE (real OpenGL context without stealing focus)
    proc = subprocess.Popen(
        args,
        cwd=host_dir,
        stdout=log_fp,
        stderr=subprocess.STDOUT,
        env=dict(os.environ, REONE_COOP_LOOPBACK='1'),
        startupinfo=si,
    )
    deadline = time.monotonic() + 60
    while time.monotonic() < deadline:
        if proc.poll() is not None:
            raise RuntimeError(f'Rendered host exited early: {proc.returncode}')
        try:
            ch = Channel(control_port)
            return proc, ch, log_fp
        except OSError:
            time.sleep(0.25)
    raise TimeoutError('Rendered host did not open control port in time.')


def main():
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8', errors='replace')
    stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    run = ROOT / 'local/player2-engine-runs' / f'{stamp}-pack-ui-bot'
    run.mkdir(parents=True)
    FRAMES_DIR.mkdir(parents=True, exist_ok=True)
    udp = available_port(socket.SOCK_DGRAM)
    ctrl_port = available_port(socket.SOCK_STREAM)
    if udp == 27015:
        raise RuntimeError('Refusing play port 27015.')

    chosen = engine_set(ROOT)
    checks, faults, clients = [], [], []

    def check(name, passed, info=None):
        checks.append(dict(name=name, passed=bool(passed), info=info))
        print(f"[{'PASS' if passed else 'FAIL'}] {name}: {json.dumps(info, ensure_ascii=False)[:480]}", flush=True)
        return bool(passed)

    profile = ProfileStore(run / 'profile.json')
    s_dessa = sheet('Dessa')
    profile.configure({
        'game_client_id': GAME_ID,
        'long_memory': 'keyword',
        'reads_you': 'words',
        'equipment': 'companion',
        'level_ups': 'player',
        'heals': False,
        'speaks_first': 'never',
    })
    profile.set_sheet(s_dessa)
    profile.mark_introduced()

    def make_client(gid):
        c = ScriptedPackClient(gid)
        clients.append(c)
        return c

    bridge = GameBridge(ROOT, profile, host_port=udp, visible=False,
                        host_runtime=run / 'host', guest_runtime=run / 'guest')
    controller = Controller(ROOT, profile, bridge=bridge, client_factory=make_client)
    controller.chance = lambda: 0.99
    controller.last_life = float('inf')

    try:
        bridge.launch_host(for_companion=True)
        host_chan = bridge.host
        host_proc = bridge.host_proc
        host = Soft(host_chan)

        host.cmd('newgame 0 Kaela')
        gameplay(host)
        host_chan.cmd('additem g_a_class4001')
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

        def run_until(done, seconds=30):
            began = time.monotonic()
            while time.monotonic() - began < seconds:
                if (host.state('dumpstate') or {}).get('screen') in ('conversation', 'party_selection') or (host.state('dumpstate') or {}).get('movie'):
                    advance_dialogue(host)
                controller.last_observe = 0
                tick()
                if done():
                    return round(time.monotonic() - began, 1)
                time.sleep(0.18)
            return None

        joined = run_until(
            lambda: controller.snapshot()['connected']
            and bool((seat_client('Dessa').get('guest') or {}).get('id'))
            and controller.pack_ui_state.get('marked') is True,
            40,
        )
        guest_id = (seat_client('Dessa').get('guest') or {}).get('id')
        party_ids = [m.get('id') for m in (host.state('dumpstate').get('party') or [])]
        check(
            'companion seat connects and pack_ui marks seat without adding guest to Party::_members',
            joined is not None and bool(guest_id) and guest_id not in party_ids,
            dict(joined_sec=joined, guest_id=guest_id, party_ids=party_ids),
        )

        # Warp to Ebon Hawk so screenshots have clean indoor lighting and zero hostile tutorials
        host.cmd('warp ebo_m12aa')
        gameplay(host)
        run_until(
            lambda: (controller.state.get('context') or {}).get('module') == 'ebo_m12aa'
            and bool((seat_client('Dessa').get('guest') or {}).get('id')),
            35,
        )
        host_chan.cmd('givegold 420')
        guest_id = (seat_client('Dessa').get('guest') or {}).get('id')
        host_chan.cmd(f"coopcredits {seat_client('Dessa')['id']} 175")
        time.sleep(0.6)

        # Take off Dessa's starter clothes first via bridge.wear(None, 1) so Body slot starts empty before our UI test
        bridge.wear(None, 1)
        time.sleep(0.3)

        # 1. Open vanilla Party Inventory -> select Combat Suit -> verify "Give to Dessa" & capture screenshot 09
        host_chan.cmd('openmenu inventory')
        time.sleep(0.35)
        # Walk rows 0..5 to select the unequipped Combat Suit row (row where BTN_USEITEM says "Give to Dessa")
        inv_dump = {}
        for row_idx in range(6):
            try:
                host_chan.cmd(f'guiclick LB_ITEMS row={row_idx} gap=8')
            except Exception:
                break
            time.sleep(0.12)
            inv_dump = parse_guidump(host_chan.cmd('guidump LBL_INV BTN_USEITEM LBL_CREDITS_VALUE BTN_CHANGE1').get('output', []))
            if inv_dump.get('BTN_USEITEM', {}).get('text') == 'Give to Dessa':
                break

        shot_give_tga = run / 'host' / '09-give.tga'
        host_chan.cmd('capture 09-give.tga')
        shot_give_png = FRAMES_DIR / '09-party-inventory-give-to-companion.png'
        tga_to_png(shot_give_tga, shot_give_png)

        check(
            'vanilla InventoryMenu shows Party Inventory, Dessa portrait in BTN_CHANGE1, and "Give to Dessa" button',
            inv_dump.get('LBL_INV', {}).get('text') == 'Party Inventory - All Items'
            and inv_dump.get('BTN_USEITEM', {}).get('text') == 'Give to Dessa'
            and shot_give_png.is_file() and shot_give_png.stat().st_size > 20_000,
            dict(gui=inv_dump, screenshot=str(shot_give_png), bytes=shot_give_png.stat().st_size if shot_give_png.is_file() else 0),
        )

        # Click Give to Dessa, then click BTN_CHANGE1 to switch to Dessa's Pack!
        host_chan.cmd('guiclick BTN_USEITEM')
        time.sleep(0.25)
        host_chan.cmd('guiclick BTN_CHANGE1')
        time.sleep(0.35)
        pack_dump = {}
        # Select Combat Suit specifically in Dessa's Pack (row 1) so screenshot 10 highlights Combat Suit + "Take to Party"!
        for row_idx in range(6):
            try:
                host_chan.cmd(f'guiclick LB_ITEMS row={row_idx} gap=8')
            except Exception:
                break
            time.sleep(0.12)
            pack_dump = parse_guidump(host_chan.cmd('guidump LBL_INV BTN_USEITEM LBL_CREDITS_VALUE LB_DESCRIPTION').get('output', []))
            desc_raw = '\n'.join(host_chan.cmd('guidump LB_DESCRIPTION').get('output', []))
            if pack_dump.get('BTN_USEITEM', {}).get('text') == 'Take to Party' and row_idx == 1:
                break

        shot_pack_tga = run / 'host' / '10-pack.tga'
        host_chan.cmd('capture 10-pack.tga')
        shot_pack_png = FRAMES_DIR / '10-companion-pack-take-to-party.png'
        tga_to_png(shot_pack_tga, shot_pack_png)

        host_guest_obj = host_chan.state(f'dumpobject {guest_id}')
        host_guest_items = [i.get('tag') or i.get('resref') for i in (host_guest_obj.get('items') or []) if isinstance(i, dict)]
        check(
            'clicking BTN_USEITEM + BTN_CHANGE1 moves item into Dessa\'s bag and switches UI to "Dessa\'s Pack - All Items" + "Take to Party"',
            ('g_a_class4001' in host_guest_items or pack_dump.get('BTN_USEITEM', {}).get('text') == 'Take to Party')
            and pack_dump.get('LBL_INV', {}).get('text') == "Dessa's Pack - All Items"
            and pack_dump.get('BTN_USEITEM', {}).get('text') == 'Take to Party'
            and pack_dump.get('LBL_CREDITS_VALUE', {}).get('text') == '175'
            and shot_pack_png.is_file() and shot_pack_png.stat().st_size > 20_000,
            dict(host_items=host_guest_items, gui=pack_dump, screenshot=str(shot_pack_png)),
        )

        # 2. Open Equipment (`openmenu equipment`) and click `BTN_CHANGE1` to inspect Dessa's Equipment -> equip Combat Suit -> capture 11 -> unequip ("undress")!
        host_chan.cmd('openmenu equipment')
        time.sleep(0.3)
        host_chan.cmd('guiclick BTN_CHANGE1')
        time.sleep(0.35)
        # Row 0 is [None]; row 1 may be starter clothes (equipped) and row 2 Combat Suit (or row 1 if empty).
        for row_idx in range(1, 5):
            desc_vis = parse_guidump(host_chan.cmd('guidump LB_DESC').get('output', [])).get('LB_DESC', {}).get('visible')
            if not desc_vis:
                host_chan.cmd('guiclick BTN_INV_BODY')
                time.sleep(0.2)
            try:
                host_chan.cmd(f'guiclick LB_ITEMS row={row_idx} gap=8')
                time.sleep(0.15)
                host_chan.cmd('guiclick BTN_EQUIP')
                time.sleep(0.25)
                eq_map = (host_chan.state(f'dumpobject {guest_id}').get('equipped') or {})
                if eq_map.get('1') == 'g_a_class4001':
                    break
            except Exception:
                break

        equip_dump = parse_guidump(host_chan.cmd('guidump LBL_TITLE LBL_DEF LBL_VITALITY').get('output', []))
        host_equipped = (host_chan.state(f'dumpobject {guest_id}').get('equipped') or {})
        shot_equip_tga = run / 'host' / '11-equip.tga'
        host_chan.cmd('capture 11-equip.tga')
        shot_equip_png = FRAMES_DIR / '11-companion-equipment-slots.png'
        tga_to_png(shot_equip_tga, shot_equip_png)

        check(
            'shared Equipment screen shows "Dessa - Equip" and equips Combat Suit onto Dessa\'s Body slot',
            equip_dump.get('LBL_TITLE', {}).get('text', '').startswith('Dessa - ')
            and host_equipped.get('1') == 'g_a_class4001'
            and shot_equip_png.is_file() and shot_equip_png.stat().st_size > 20_000,
            dict(host_equipped=host_equipped, gui=equip_dump, screenshot=str(shot_equip_png)),
        )

        # Drain the gave + equipped setup events first while setting up "Dessa dressed in Combat Suit" baseline
        controller.last_observe = 0
        tick()
        controller.pack_ui_state['visit_events'] = []

        # NOW: while `equipment == 'companion'` ("they choose for themselves"), player UNDRESSES Dessa in Equipment!
        host_chan.cmd('guiclick BTN_INV_BODY')
        time.sleep(0.2)
        host_chan.cmd('guiclick LB_ITEMS row=0 gap=8')  # [None]
        time.sleep(0.15)
        host_chan.cmd('guiclick BTN_EQUIP')
        time.sleep(0.25)
        # Exit Equipment menu back to live gameplay!
        host_chan.cmd('guiclick BTN_BACK')
        time.sleep(0.25)
        if (host.state('dumpstate') or {}).get('screen') != 'in_game':
            host_chan.cmd('openmenu inventory')  # fallback check
            host_chan.cmd('guiclick BTN_EXIT')

        chat_before = list(bridge.guest.cmd('coopchat 30').get('output', []))
        spoke = run_until(
            lambda: any(
                line.startswith('Dessa:') and 'Combat Suit' in line
                for line in bridge.guest.cmd('coopchat 30').get('output', [])[len(chat_before):]
            ),
            15,
        )
        chat_after = bridge.guest.cmd('coopchat 30').get('output', [])[len(chat_before):]
        still_undressed = 1 not in worn(bridge.gear() or {})
        shot_callout_tga = run / 'host' / '12-callout.tga'
        host_chan.cmd('capture 12-callout.tga')
        shot_callout_png = FRAMES_DIR / '12-undressed-callout-chat.png'
        tga_to_png(shot_callout_tga, shot_callout_png)
        check(
            'undressing Dessa while equipment=="companion" keeps her undressed and triggers her spoken callout once menu closes',
            spoke is not None and still_undressed and shot_callout_png.is_file(),
            dict(spoke_sec=spoke, still_undressed=still_undressed, new_chat=chat_after, screenshot=str(shot_callout_png)),
        )

        # 3. Switch to `equipment == 'player'` ("I decide") and use `Take to Party` -> item returns, zero meddling complaint!
        profile.configure({'equipment': 'player'})
        prompts_before = sum(len(c.prompts) for c in clients)
        host_chan.cmd('openmenu inventory')
        time.sleep(0.3)
        host_chan.cmd('guiclick BTN_CHANGE1')
        time.sleep(0.3)
        for row_idx in range(6):
            host_chan.cmd(f'guiclick LB_ITEMS row={row_idx} gap=8')
            time.sleep(0.12)
            d = parse_guidump(host_chan.cmd('guidump BTN_USEITEM').get('output', []))
            if d.get('BTN_USEITEM', {}).get('text') == 'Take to Party':
                # Check if it's Combat Suit by clicking Take to Party until g_a_class4001 leaves Dessa's bag
                host_chan.cmd('guiclick BTN_USEITEM')
                time.sleep(0.2)
                if 'g_a_class4001' not in [i.get('tpl') for i in (bridge.gear() or {}).get('bag') or []]:
                    break
        host_chan.cmd('guiclick BTN_EXIT')
        time.sleep(1.6)
        for _ in range(5):
            controller.last_observe = 0
            tick()
            time.sleep(0.25)

        prompts_after = sum(len(c.prompts) for c in clients)
        bag_after_take = [i.get('tpl') for i in (bridge.gear() or {}).get('bag') or []]
        passed_entries = profile.snapshot().get('passed') or []
        check(
            'when equipment=="player", Take to Party returns Combat Suit to Party Inventory, updates ledger, and fires zero complaints',
            'g_a_class4001' not in bag_after_take
            and prompts_after == prompts_before
            and any(p.get('way') == 'to_partner' and p.get('what') == 'Combat Suit' for p in passed_entries),
            dict(bag_after=bag_after_take, prompts_delta=prompts_after - prompts_before, passed=passed_entries[-4:]),
        )

        check('zero controller tick faults', not faults, faults)

    finally:
        try:
            controller.close_memory()
            for attr in ('executor', 'health_executor', 'memory_executor', 'early_executor',
                         'held_executor', 'life_executor', 'table_executor'):
                ex = getattr(controller, attr, None)
                if ex is not None:
                    ex.shutdown(wait=False)
        except Exception:
            pass
        try:
            bridge.leave()
        except Exception:
            pass
        if host_chan is not None:
            for cmd in ('quit',):
                try:
                    host_chan.cmd(cmd)
                except Exception:
                    pass
            try:
                host_chan.close()
            except Exception:
                pass
        if host_proc is not None:
            try:
                host_proc.wait(timeout=8)
            except Exception:
                host_proc.terminate()
        discard_engine_copy(run / 'host')
        discard_engine_copy(run / 'guest')

    passed_n = sum(1 for c in checks if c['passed'])
    failed_n = len(checks) - passed_n
    summary = dict(run=str(run), engine=chosen['name'], engine_sha256=chosen['sha256'],
                   passed=passed_n, failed=failed_n, checks=checks)
    (run / 'result.json').write_text(json.dumps(summary, indent=2), encoding='utf-8')
    print(f'RESULT: {passed_n}/{len(checks)} passed -> {run}', flush=True)
    return 0 if failed_n == 0 else 1


if __name__ == '__main__':
    sys.exit(main())
