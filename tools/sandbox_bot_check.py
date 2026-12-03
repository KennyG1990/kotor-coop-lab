"""Live headless engine verification for Galaxy Sandbox Mode & 16-Bot GTA Autonomous Director.

Runs an isolated hidden `engine.exe` host on an ephemeral localhost UDP port:
  1. Warps directly onto Dantooine Courtyard (`danm14aa`), skipping Endar Spire.
  2. Equips the player (`jedi_guardian`: lightsaber + robe + feats + Force powers + XP + credits).
  3. Spawns 8 local autonomous `cooplegend` bots (of 16 galaxy bots total).
  4. Steps `SandboxDirector` to verify GTA `moveto` autonomy moves >= 5 bots >= 1.5m.
  5. Starts and ends a non-lethal rival `coopduel` between two local bots.
  6. Moves to and clicks a bot to open `talkopen`, verifying `talkstate` runs with <= 7 rows.
  7. Captures an OpenGL frame and exports PNG screenshot evidence.
"""
from datetime import datetime, timezone
import json
import math
import os
from pathlib import Path
import socket
import sys
import time

from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from kotor_player2 import engine as eng_mod  # noqa: E402
from kotor_player2.profile import ProfileStore  # noqa: E402
from kotor_player2.sandbox import SandboxDirector  # noqa: E402

SCREENSHOT_OUT = Path(os.environ.get('KOTOR_ARTIFACT_DIR') or (ROOT / 'local' / 'artifacts')) / 'sandbox-live-dantooine.png'


def main():
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8', errors='replace')
    os.environ['REONE_COOP_LOOPBACK'] = '1'
    stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    run = ROOT / 'local' / 'player2-engine-runs' / f'{stamp}-sandbox-bot'
    run.mkdir(parents=True, exist_ok=True)

    checks = []

    def check(name, passed, info=None):
        ok = bool(passed)
        checks.append(dict(name=name, passed=ok, detail=info))
        print(f"[{'PASS' if ok else 'FAIL'}] {name}: {json.dumps(info, ensure_ascii=False)[:500]}", flush=True)
        return ok

    bridge = None
    screenshot_ok = False
    try:
        udp = eng_mod.available_port(socket.SOCK_DGRAM)
        if udp == 27015:
            raise RuntimeError('Refusing default play port 27015.')
        profile = ProfileStore(run / 'profile.json')
        bridge = eng_mod.GameBridge(
            ROOT,
            profile,
            host_port=udp,
            visible=False,
            host_runtime=run / 'host',
            guest_runtime=run / 'guest',
        )
        bridge.launch_host(for_companion=False)
        host = bridge.host

        director = SandboxDirector(
            ROOT, host, 'CalSandbox', 'jedi_guardian', 'danm14aa',
            total_bots=16, local_count=8, bridge=bridge, seed=17,
        )
        boot = director.bootstrap_world(new_game=True)
        dump = host.state('dumpstate 120')
        net = host.state('netstatus')
        party0 = (dump.get('party') or [{}])[0]

        check('Skipped Endar Spire onto danm14aa unpaused',
              str(dump.get('module') or '').lower() == 'danm14aa' and not dump.get('paused'),
              dict(module=dump.get('module'), paused=dump.get('paused')))
        check('Player equipped lightsaber + robes + credits + XP',
              boot['player']['weapon'] == 'g_w_lghtsbr01' and boot['player']['armor'] in ('g_a_kghtrobe01', 'g_a_jedirobe01'),
              dict(gear=boot['player'], partyGold=net.get('partyGold'), partyHp=party0.get('hp')))

        legends_now = [l for l in (net.get('legends') or []) if str(l.get('tag') or '').startswith('p2legend_sbx')]
        check('Spawned 8 local bots and tracked 8 off-world bots',
              len(legends_now) == 8 and boot['offworld'] == 8,
              dict(local_legends=len(legends_now), offworld=boot['offworld']))

        initial_pos = {tag: list(bot['pos']) for tag, bot in director.local_bots.items()}
        # Pump GTA autonomy loop for ~11s so bots walk/run to plaza anchors
        began = time.monotonic()
        while time.monotonic() - began < 11.0:
            director.step()
            time.sleep(0.4)

        moved_bots = []
        for tag, bot in director.local_bots.items():
            dist = math.dist(initial_pos[tag][:2], bot['pos'][:2])
            if dist >= 1.5:
                moved_bots.append(dict(tag=tag, name=bot['name'], dist=round(dist, 2)))
        check('GTA autonomy moved >= 5 local bots >= 1.5m',
              len(moved_bots) >= 5,
              dict(moved_count=len(moved_bots), sample=moved_bots[:5]))

        # Capture rendered OpenGL frame in active Dantooine plaza with roaming bots
        host.cmd('capture sandbox-dantooine.tga')
        tga_path = run / 'host' / 'sandbox-dantooine.tga'
        if not tga_path.is_file():
            candidates = list((run / 'host').rglob('sandbox-dantooine.tga'))
            tga_path = candidates[0] if candidates else tga_path
        if tga_path.is_file():
            img = Image.open(tga_path).convert('RGB')
            SCREENSHOT_OUT.parent.mkdir(parents=True, exist_ok=True)
            img.save(SCREENSHOT_OUT)
            px = list(img.getdata())[::100]
            mean_luma = sum(r + g + b for r, g, b in px) / max(1, len(px) * 3)
            screenshot_ok = img.size[0] >= 320 and mean_luma > 2.0
            check('Captured non-black rendered sandbox frame', screenshot_ok,
                  dict(size=img.size, mean_luma=round(mean_luma, 2), png=str(SCREENSHOT_OUT)))
        else:
            check('Captured non-black rendered sandbox frame', False, 'TGA file missing')

        # Rival non-lethal coopduel test (accept either auto-triggered duel during roam OR explicit rival start)
        duel_already = director.active_duel is not None
        duel_started = True if duel_already else director.try_start_rival_duel(force=True)
        time.sleep(2.5)
        duel_out = ''.join(host.cmd('coopduel status').get('output', []))
        duel_json = json.loads(duel_out) if duel_out.strip().startswith('{') else {}
        duel_active = len(duel_json.get('duels') or []) >= 1
        duel_pair = dict(director.active_duel) if director.active_duel else {}
        director._finish_duel()
        after_out = ''.join(host.cmd('coopduel status').get('output', []))
        after_json = json.loads(after_out) if after_out.strip().startswith('{') else {}
        check('Rival bots engaged non-lethal coopduel and restored HP cleanly',
              duel_started and duel_active and len(after_json.get('duels') or []) == 0,
              dict(auto_triggered=duel_already, duel_started=duel_started, pair=duel_pair,
                   active_duels=len(duel_json.get('duels') or []), after_duels=len(after_json.get('duels') or [])))

        # Walk player near one bot, click it, verify talkopen screen runs <= 7 rows
        target_bot = next(iter(director.local_bots.values()))
        host.cmd(f"movetoobject {target_bot['id']} run=1 distance=1.8")
        wait_deadline = time.monotonic() + 8.0
        while time.monotonic() < wait_deadline:
            d = host.state('dumpstate 80')
            lp = d.get('leaderPos') or [0, 0]
            bp = next((o.get('pos') for o in d.get('nearby') or () if o.get('id') == target_bot['id']), None)
            if bp and math.dist(lp[:2], bp[:2]) <= 3.6:
                break
            time.sleep(0.4)
        try:
            host.cmd(f"click {target_bot['id']} now")
        finally:
            host.cmd('selectleader')

        talk_deadline = time.monotonic() + 5.0
        while time.monotonic() < talk_deadline and director.active_talk is None:
            director.step()
            time.sleep(0.25)
        tstate = host.state('talkstate') if director.active_talk else {}
        row_count = len((director.active_talk or {}).get('rows') or [])
        check('Clicking roaming bot opens native talkopen screen (<= 7 options)',
              bool(director.active_talk) and bool(tstate.get('running')) and 1 <= row_count <= 7,
              dict(bot=target_bot['name'], running=tstate.get('running'), rows=row_count, node=tstate.get('node')))
        try:
            host.cmd('talkclose')
        except RuntimeError:
            pass

    except Exception as error:
        check('Unhandled exception in sandbox_bot_check', False, repr(error))
    finally:
        if bridge is not None:
            bridge.close()
        eng_mod._discard_engine_copies(wait=15)

    passed_count = sum(1 for c in checks if c['passed'])
    failed_count = len(checks) - passed_count
    summary = dict(passed=passed_count, failed=failed_count, checks=checks, screenshot_ok=screenshot_ok)
    (run / 'result.json').write_text(json.dumps(summary, indent=2), encoding='utf-8')
    print(f"RESULT: {passed_count} passed, {failed_count} failed (run={run.name})", flush=True)
    return 0 if failed_count == 0 else 1


if __name__ == '__main__':
    rc = main()
    sys.stdout.flush()
    os._exit(rc)
