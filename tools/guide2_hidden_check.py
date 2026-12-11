"""GUIDE-2 hidden-game check: a greeter meets a newcomer in a real Taris hub, voiced by Player2.

Runs a hidden dedicated host on the Taris Upper City hub and a hidden client that joins as a brand-new player, with
the real SandboxServerDaemon and the real Player2 router. Nothing appears on screen.

Checks:
  1. The greeter stands at the arrival point, alive and not hostile.
  2. The newcomer is greeted once; the line names real places from the area card and no command; Player2 spoke it.
  3. A plain question to the greeter ("where could I get my armour fixed?") gets a Player2 answer naming the
     workbench, and any direction it gives matches the server's placement.
  4. A second plain question about joining the Jedi names the envoy who is really here.
  5. A rendered frame from the newcomer's client.

usage: python tools/guide2_hidden_check.py --lab <main checkout with play/fork and test-install> --out <run folder>
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import socket
import subprocess
import sys
import time

from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'tools'))
os.environ.setdefault('NO_PROXY', '127.0.0.1,localhost')

from kotor_player2 import area_card as area_mod, engine as eng_mod, sandbox_server as sbx_srv  # noqa: E402
from kotor_player2.profile import ProfileStore  # noqa: E402
from sandbox_client import build_client_args  # noqa: E402
from sandbox_server import build_dedicated_args, wait_for_dedicated_world  # noqa: E402

ZONE = 'tar_m02aa'
QUESTIONS = (
    ('repair', 'where could I get my armour fixed?', ('workbench',)),
    ('jedi', 'I want to train with the Jedi. Who should I talk to?', ('vandar', 'envoy')),
)


def _try_channel(port):
    try:
        return eng_mod.Channel(port)
    except OSError:
        return None


def _pump(daemon, seconds, until=None):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        daemon.step()
        if until is not None and until():
            return True
        time.sleep(0.25)
    return until() if until is not None else True


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument('--lab', required=True)
    ap.add_argument('--out', required=True)
    args = ap.parse_args()
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8', errors='replace')
    lab = Path(args.lab).resolve()
    stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    run = Path(args.out).resolve() / f'{stamp}-guide2'
    srv_dir, cli_dir, state_dir = run / 'server', run / 'client', run / 'server-state'
    state_dir.mkdir(parents=True, exist_ok=True)
    os.environ['REONE_COOP_LOOPBACK'] = '1'

    checks, evidence = [], {}

    def check(name, passed, info=None):
        checks.append(dict(name=name, passed=bool(passed), detail=info))
        print(f"[{'PASS' if passed else 'FAIL'}] {name}: {json.dumps(info, ensure_ascii=False)[:600]}", flush=True)

    srv_proc = cli_proc = srv_host = cli = None
    logs = []
    try:
        eset = eng_mod.engine_set(lab)
        eng_mod.copy_runtime(eset['host'], srv_dir)
        eng_mod.copy_runtime(eset['join'], cli_dir)
        game_dir = lab / 'test-install'
        udp_port = eng_mod.available_port(socket.SOCK_DGRAM)
        if udp_port == 27015:
            raise RuntimeError('Refusing the default play port 27015.')
        srv_cport = eng_mod.available_port(socket.SOCK_STREAM)
        cli_cport = eng_mod.available_port(socket.SOCK_STREAM)
        cfg = sbx_srv.SandboxServerConfig(port=udp_port, zone_id=ZONE, ai_provider='player2', bot_count=0).clean()

        srv_log = (run / 'server.log').open('ab')
        logs.append(srv_log)
        srv_proc = subprocess.Popen(
            build_dedicated_args(srv_dir / 'engine.exe', game_dir, cfg, srv_cport), cwd=str(srv_dir),
            stdout=srv_log, stderr=subprocess.STDOUT, env=dict(os.environ, REONE_COOP_LOOPBACK='1'),
            creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0),
        )
        srv_host = eng_mod.wait_for(lambda: _try_channel(srv_cport), lambda ch: ch is not None, timeout=45)
        wait_for_dedicated_world(srv_host, ZONE, timeout=90)
        router = sbx_srv.SandboxAiRouter(lab, cfg, ai_cooldown_sec=0.5)
        daemon = sbx_srv.SandboxServerDaemon(lab, srv_host, state_dir, cfg, ai_router=router, seed=31)
        daemon.initialize_world()

        # 1. The greeter in the world.
        g = daemon.hub_legends.get(area_mod.GREETER_TAG)
        nearby = srv_host.state('dumpstate').get('nearby') or []
        live = next((o for o in nearby if g and int(o.get('id') or 0) == int(g['id'])), None)
        plaza = daemon.districts.get('hub_plaza')
        d_plaza = None
        if g and plaza and live and live.get('pos'):
            d_plaza = round(((live['pos'][0] - plaza[0]) ** 2 + (live['pos'][1] - plaza[1]) ** 2) ** 0.5, 2)
        check('Greeter stands at the arrival point, alive and not hostile',
              bool(g and live and not live.get('dead') and not live.get('hostile') and d_plaza is not None and d_plaza <= 8.0),
              dict(name=g and g['name'], id=g and g['id'], dist_to_arrival_m=d_plaza,
                   engine=live and {k: live.get(k) for k in ('tag', 'name', 'faction', 'hostile', 'dead', 'hp')}))
        card = area_mod.build_area_card(daemon, from_pos=g and g['pos'])
        evidence['area_card'] = area_mod.format_area_card(card)

        # The newcomer joins.
        cli_log = (run / 'client.log').open('ab')
        logs.append(cli_log)
        cli_proc = subprocess.Popen(
            build_client_args(cli_dir / 'engine.exe', game_dir, 'Newcomer', f'127.0.0.1:{udp_port}', visible=False,
                              control_port=cli_cport),
            cwd=str(cli_dir), stdout=cli_log, stderr=subprocess.STDOUT,
            creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0),
        )
        cli = eng_mod.wait_for(lambda: _try_channel(cli_cport), lambda ch: ch is not None, timeout=45)
        net = eng_mod.wait_for(cli.state, lambda s: s.get('state') == 'joined', timeout=40)
        if not (net.get('guest') or {}).get('sent'):
            profile = ProfileStore(run / 'client-profile.json')
            profile.configure({'name': 'Newcomer'})
            eng_mod.create_guest(cli, profile.snapshot())
        eng_mod.wait_for(lambda: (daemon.step(), cli.state())[1],
                         lambda s: (s.get('sheet') or {}).get('valid') and s.get('loaded'), timeout=60)

        # 2. The greeting.
        greeted = _pump(daemon, 75, until=lambda: any(e['kind'] == 'greeting' for e in daemon.guide_log))
        greet = next((e for e in daemon.guide_log if e['kind'] == 'greeting'), {})
        line = str(greet.get('line') or '')
        body = line.split('] ', 1)[-1]
        shorts = [p['name'].split(',')[0] for p in card['places']]
        named = [s for s in shorts if any(w.lower() in body.lower() for w in s.split() if len(w) > 4)]
        pname = 'Newcomer'
        prec = daemon.players.get(pname) or {}
        check('Newcomer greeted once by Player2, naming real places and no command',
              greeted and greet.get('source') == 'player2' and named and not re.search(r'(^|\s)!\w', body)
              and ZONE in (prec.get('greeted_hubs') or ()),
              dict(line=line, source=greet.get('source'), model=greet.get('model'), places_named=named))
        evidence['greeting'] = greet
        try:
            cli_chat = cli.cmd('coopchat')
            evidence['client_chat_after_greeting'] = [str(x) for x in (cli_chat.get('output') or ())][-6:]
        except RuntimeError as err:
            evidence['client_chat_after_greeting'] = f'unavailable: {err}'

        # Walk up to the greeter, as a player would after being spoken to.
        guest = next((c for c in srv_host.state('netstatus').get('clients') or () if (c.get('guest') or {}).get('name') == pname), None)
        if guest is not None and g:
            daemon._move_guest(str(int(guest['id'])), (g['pos'][0] + 1.2, g['pos'][1] + 0.8, g['pos'][2]))
            _pump(daemon, 2.0)
            guest = next((c for c in srv_host.state('netstatus').get('clients') or ()
                          if (c.get('guest') or {}).get('name') == pname), guest)
        # Directions are given from where the asker stands.
        card = area_mod.build_area_card(daemon, from_pos=((guest or {}).get('guest') or {}).get('position') or (g and g['pos']))
        evidence['area_card_at_questions'] = area_mod.format_area_card(card)

        # 3 and 4. Plain questions, no keywords the old router needed.
        answers = []
        for key, question, must in QUESTIONS:
            before = len(daemon.events)
            npc_before = dict(router.ai_telemetry_snapshot()).get('npc') if hasattr(router, 'ai_telemetry_snapshot') else None
            cli.cmd(f'coopsay {question}')
            got = _pump(daemon, 60, until=lambda b=before: any(e.startswith(f"[{g['name']}]") for e in daemon.events[b:]))
            reply = next((e for e in daemon.events[before:] if e.startswith(f"[{g['name']}]")), '')
            tele = router.ai_telemetry_snapshot() if hasattr(router, 'ai_telemetry_snapshot') else {}
            answers.append(dict(key=key, question=question, reply=reply, telemetry_before=npc_before, telemetry_after=tele.get('npc')))
            low = reply.lower()
            ok_words = any(w in low for w in must)
            dir_note = None
            if key == 'repair':
                wb = next((p for p in card['places'] if 'Workbench' in p['name']), None)
                heading = wb and wb['where'].split(',')[0].replace('to the ', '')
                said_dirs = re.findall(r'\b(north(?:east|west)?|south(?:east|west)?|east|west)\b', low)
                dir_note = dict(card=wb and wb['where'], said=said_dirs)
                if said_dirs and heading:
                    ok_words = ok_words and heading in said_dirs
            check(f'Plain question answered from the area card ({key})', got and ok_words,
                  dict(question=question, reply=reply, direction=dir_note))
        evidence['answers'] = answers
        evidence['router_telemetry'] = router.ai_telemetry_snapshot() if hasattr(router, 'ai_telemetry_snapshot') else {}

        # 5. A frame from the newcomer's view.
        try:
            cli.cmd('capture guide2-newcomer.tga')
            time.sleep(1.0)
            tgas = list(cli_dir.rglob('guide2-newcomer.tga'))
            if tgas:
                img = Image.open(tgas[0]).convert('RGB')
                png = run / 'guide2-newcomer.png'
                img.save(png)
                px = list(img.getdata())[::120]
                luma = sum(r + gg + b for r, gg, b in px) / max(1, len(px) * 3)
                check('Rendered frame from the newcomer client', img.size[0] >= 320 and luma > 2.0,
                      dict(size=img.size, mean_luma=round(luma, 2), png=png.name))
            else:
                check('Rendered frame from the newcomer client', False, 'no capture written')
        except RuntimeError as err:
            check('Rendered frame from the newcomer client', False, repr(err))
    except Exception as err:
        check('Unhandled exception', False, repr(err))
    finally:
        for ch, cmd_str, proc in ((cli, 'quit', cli_proc), (srv_host, 'dedicated shutdown', srv_proc)):
            if ch is not None:
                try:
                    ch.cmd(cmd_str)
                except Exception:
                    pass
                try:
                    ch.close()
                except Exception:
                    pass
            if proc is not None and proc.poll() is None:
                try:
                    proc.wait(timeout=10)
                except Exception:
                    proc.terminate()
                    proc.wait(timeout=6)
        for h in logs:
            h.close()
        eng_mod._discard_engine_copies(wait=15)

    passed = sum(1 for c in checks if c['passed'])
    result = dict(zone=ZONE, passed=passed, failed=len(checks) - passed, checks=checks, evidence=evidence)
    (run / 'result.json').write_text(json.dumps(result, indent=2, ensure_ascii=False), encoding='utf-8')
    print(f"RESULT: {passed} passed, {len(checks) - passed} failed (run={run.name})", flush=True)
    return 0 if passed == len(checks) else 1


if __name__ == '__main__':
    rc = main()
    sys.stdout.flush()
    os._exit(rc)
