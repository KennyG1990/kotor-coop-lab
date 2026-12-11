"""GUIDE-3 hidden-game check: leads come to a newcomer in a real Taris hub, worded by Player2.

Runs a hidden dedicated host on the Taris Upper City hub and a hidden client that joins as a brand-new player, with
the real SandboxServerDaemon and the real Player2 router. Nothing appears on screen. The lead clock is moved forward
where the check would otherwise wait out real minutes (the newcomer's 75 s grace, the 5-minute gap between leads,
a messenger's stay); everything else runs at game speed.

Checks:
  1. A courier lead fires for the newcomer with no work: Player2 words it, it names the broker and the job board,
     and it carries no command or menu words.
  2. The courier's body appears in the engine, is not hostile, and walks up to within reach of the newcomer.
  3. The message reaches the newcomer's chat after the courier arrives.
  4. The lead is in the newcomer's native journal (rendered frame of the journal tab).
  5. Following it works: walking to the broker and using the job board marks the lead followed; taking a contract
     from the board (the row pick the menu sends) marks it done.
  6. The courier leaves: its body is removed after its stay.
  7. A reputation milestone brings a faction envoy who walks up and names a real person and place, with the way
     there in the world's own words.
  8. A rendered frame from the newcomer's client with the envoy close by.

usage: python tools/guide3_hidden_check.py --lab <main checkout with play/fork and test-install> --out <run folder>
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
import math
import os
from pathlib import Path
import socket
import subprocess
import sys
import time

from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'tools'))
os.environ.setdefault('NO_PROXY', '127.0.0.1,localhost')

from kotor_player2 import engine as eng_mod, factions as factions_mod, leads as leads_mod, sandbox_server as sbx_srv  # noqa: E402
from kotor_player2.profile import ProfileStore  # noqa: E402
from sandbox_client import build_client_args  # noqa: E402
from sandbox_server import build_dedicated_args, wait_for_dedicated_world  # noqa: E402

ZONE = 'tar_m02aa'
PNAME = 'Newcomer'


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


def _frame(cli, cli_dir, run, name):
    cli.cmd(f'capture {name}.tga')
    time.sleep(1.2)
    tgas = list(cli_dir.rglob(f'{name}.tga'))
    if not tgas:
        return None, None
    img = Image.open(tgas[0]).convert('RGB')
    png = run / f'{name}.png'
    img.save(png)
    px = list(img.getdata())[::120]
    luma = sum(r + g + b for r, g, b in px) / max(1, len(px) * 3)
    return png, dict(size=img.size, mean_luma=round(luma, 2), png=png.name)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument('--lab', required=True)
    ap.add_argument('--out', required=True)
    args = ap.parse_args()
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8', errors='replace')
    lab = Path(args.lab).resolve()
    stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    run = Path(args.out).resolve() / f'{stamp}-guide3'
    srv_dir, cli_dir, state_dir = run / 'server', run / 'client', run / 'server-state'
    state_dir.mkdir(parents=True, exist_ok=True)
    os.environ['REONE_COOP_LOOPBACK'] = '1'

    checks, evidence = [], {}

    def check(name, passed, info=None):
        checks.append(dict(name=name, passed=bool(passed), detail=info))
        print(f"[{'PASS' if passed else 'FAIL'}] {name}: {json.dumps(info, ensure_ascii=False)[:700]}", flush=True)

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
        daemon = sbx_srv.SandboxServerDaemon(lab, srv_host, state_dir, cfg, ai_router=router, seed=37)
        skip = [0.0]
        daemon._lead_clock = lambda: leads_mod.now_ts() + skip[0]
        daemon.initialize_world()
        broker = daemon.quest_broker

        cli_log = (run / 'client.log').open('ab')
        logs.append(cli_log)
        cli_proc = subprocess.Popen(
            build_client_args(cli_dir / 'engine.exe', game_dir, PNAME, f'127.0.0.1:{udp_port}', visible=False,
                              control_port=cli_cport),
            cwd=str(cli_dir), stdout=cli_log, stderr=subprocess.STDOUT,
            creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0),
        )
        cli = eng_mod.wait_for(lambda: _try_channel(cli_cport), lambda ch: ch is not None, timeout=45)
        net = eng_mod.wait_for(cli.state, lambda s: s.get('state') == 'joined', timeout=40)
        if not (net.get('guest') or {}).get('sent'):
            profile = ProfileStore(run / 'client-profile.json')
            profile.configure({'name': PNAME})
            eng_mod.create_guest(cli, profile.snapshot())
        eng_mod.wait_for(lambda: (daemon.step(), cli.state())[1],
                         lambda s: (s.get('sheet') or {}).get('valid') and s.get('loaded'), timeout=60)

        def guest_entry():
            return next((c for c in srv_host.state('netstatus').get('clients') or ()
                         if (c.get('guest') or {}).get('name') == PNAME), None)

        def body(nid):
            return next((o for o in srv_host.state('dumpstate').get('nearby') or () if int(o.get('id') or 0) == int(nid)), None)

        def book():
            return leads_mod.book(daemon._ensure_player(PNAME))['leads']

        # Let the GUIDE-2 greeting go first, then pass the newcomer's grace period.
        _pump(daemon, 60, until=lambda: any(e['kind'] == 'greeting' for e in daemon.guide_log))
        _pump(daemon, 4)
        skip[0] += leads_mod.FIRST_WORK_DELAY_SEC + 5

        # 1-3. The courier.
        fired = _pump(daemon, 60, until=lambda: any(r.get('kind') == 'work' for r in book()))
        work = next((r for r in book() if r.get('kind') == 'work'), {})
        mess = dict(daemon._lead_state()['messengers'].get(work.get('id')) or {})
        track, closest = [], None
        if mess:
            def arrived():
                b, g = body(mess['id']), guest_entry()
                if b and g and b.get('pos') and (g.get('guest') or {}).get('position'):
                    d = math.dist(b['pos'][:2], g['guest']['position'][:2])
                    track.append(round(d, 2))
                return any(e.get('kind') == 'lead' and e.get('id') == work.get('id') for e in daemon.lead_log)
            _pump(daemon, 40, until=arrived)
            closest = min(track) if track else None
        work = next((r for r in book() if r.get('kind') == 'work'), {})
        line = str(work.get('line') or '')
        t = work.get('target') or {}
        check('A courier lead fires for the newcomer, worded by Player2, naming the broker and job board',
              fired and work.get('source') == 'player2' and leads_mod.points_to(line, work) and leads_mod.is_clean(line),
              dict(line=line, source=work.get('source'), model=work.get('model'), broker=t.get('npc_name'),
                   rejected=work.get('rejected_model_line', '')))
        b0 = body(mess['id']) if mess else None
        check('The courier appears in the world, not hostile, and walks up to the newcomer',
              bool(mess) and closest is not None and closest <= 3.5 and (b0 is None or not b0.get('hostile')),
              dict(courier=(work.get('contact') or {}).get('name'), id=mess.get('id'), distances_m=track[-8:],
                   engine=b0 and {k: b0.get(k) for k in ('tag', 'name', 'faction', 'hostile', 'dead')}))
        frag = ' '.join(line.split()[:5])
        chat = []

        def chat_has():
            nonlocal chat
            try:
                chat = [str(x) for x in (cli.cmd('coopchat 12').get('output') or ())]
            except RuntimeError as err:
                chat = [f'unavailable: {err}']
            return any(frag[:24] in c for c in chat)
        _pump(daemon, 8, until=chat_has)   # the private line takes a network frame or two to land
        said_ev = next((e for e in daemon.lead_log if e.get('kind') == 'lead' and e.get('id') == work.get('id')), {})
        check('The message reaches the newcomer after the courier arrives',
              any(frag[:24] in c for c in chat) and float(said_ev.get('at') or 0) >= float(mess.get('arrive_at') or 1e18) - 0.5,
              dict(fragment=frag, chat=chat[-6:], said_at=said_ev.get('at'), arrive_at=mess.get('arrive_at'),
                   waited=said_ev.get('waited')))
        evidence['courier'] = dict(lead=work, messenger=mess, distances=track)

        # 4. The journal.
        try:
            cli.cmd('openmenu journal')
            time.sleep(1.5)
            png, info = _frame(cli, cli_dir, run, 'guide3-journal')
            check('The lead is in the native journal (frame of the journal tab)', png is not None and info['mean_luma'] > 2.0,
                  dict(info or {}, plot_id=f"lead_{work.get('id')}", title=leads_mod.journal_payload(work, notify=False).get('title')))
        except RuntimeError as err:
            check('The lead is in the native journal (frame of the journal tab)', False, repr(err))
        try:
            cli.cmd('closescreen')
        except RuntimeError:
            pass

        # 5. Following it: walk to the broker, use the job board, take a contract.
        g = guest_entry()
        status_seen = []
        if g is not None and broker:
            daemon._move_guest(str(int(g['id'])), (broker['pos'][0] + 1.0, broker['pos'][1] + 0.6, broker['pos'][2]))
            _pump(daemon, 2.0)
            g = guest_entry()
            daemon._poll_interactions(srv_host.state('netstatus').get('clients') or [], {}, 0.0, polled_events=[
                dict(clientId=int(g['id']), player=PNAME, role='quest_broker', targetId=int(broker.get('id') or 0))])
            _pump(daemon, 1.5)
            status_seen.append(leads_mod.find(daemon._ensure_player(PNAME), work.get('id')).get('status'))
            menu = daemon._pending_menus.get(int(g['id']))
            cli.cmd('coopsay !_menu 0')
            try:
                cli.cmd('closescreen')     # the row pick above stands in for a click, which also closes the screen
            except RuntimeError:
                pass
            _pump(daemon, 6, until=lambda: leads_mod.find(daemon._ensure_player(PNAME), work.get('id')).get('status') == 'done')
            status_seen.append(leads_mod.find(daemon._ensure_player(PNAME), work.get('id')).get('status'))
            prec = daemon._ensure_player(PNAME)
            took = [q.get('title') for q in prec.get('active_dynamic_quests') or () if isinstance(q, dict)]
            check('Following the lead: the job board marks it followed, taking a contract marks it done',
                  status_seen == ['followed', 'done'] and bool(took),
                  dict(statuses=status_seen, contracts=took, menu_kind=getattr(menu, 'menu_kind', None)))
        else:
            check('Following the lead: the job board marks it followed, taking a contract marks it done', False,
                  'no guest or broker')

        # 6. The courier leaves after its stay.
        skip[0] += leads_mod.COURIER_STAY_SEC + 5
        gone = _pump(daemon, 20, until=lambda: not daemon._lead_state()['messengers'] and (not mess or body(mess['id']) is None))
        check('The courier leaves after its stay and its body is removed', gone,
              dict(messengers=list(daemon._lead_state()['messengers']), body=mess and body(mess['id'])))

        # 7. A reputation milestone brings an envoy.
        prec = daemon._ensure_player(PNAME, mark_dirty=True)
        factions_mod.apply_reputation_delta(prec, 'republic_fleet', 55)
        skip[0] += leads_mod.MIN_GAP_SEC + 5
        fired = _pump(daemon, 60, until=lambda: any(r.get('kind') == 'recruit' for r in book()))
        rec = next((r for r in book() if r.get('kind') == 'recruit'), {})
        emess = dict(daemon._lead_state()['messengers'].get(rec.get('id')) or {})
        etrack = []
        if emess:
            def env_arrived():
                b, gg = body(emess['id']), guest_entry()
                if b and gg and b.get('pos') and (gg.get('guest') or {}).get('position'):
                    etrack.append(round(math.dist(b['pos'][:2], gg['guest']['position'][:2]), 2))
                return any(e.get('kind') == 'lead' and e.get('id') == rec.get('id') for e in daemon.lead_log)
            _pump(daemon, 40, until=env_arrived)
        rec = next((r for r in book() if r.get('kind') == 'recruit'), {})
        rline = str(rec.get('line') or '')
        check('A reputation milestone brings an envoy who names a real person and place, and the way there',
              fired and rec.get('form') == 'emissary' and rec.get('source') == 'player2' and leads_mod.points_to(rline, rec)
              and leads_mod.is_clean(rline) and bool(rec.get('route')) and bool(etrack) and min(etrack) <= 3.5,
              dict(line=rline, source=rec.get('source'), faction=rec.get('faction_id'), target=(rec.get('target') or {}).get('npc_name'),
                   place=(rec.get('target') or {}).get('place'), route=rec.get('route'), envoy=(rec.get('contact') or {}).get('name'),
                   distances_m=etrack[-6:]))
        evidence['envoy'] = dict(lead=rec, messenger=emess, distances=etrack)

        # 8. A frame with the envoy close by.
        try:
            # Frame the envoy over the newcomer's shoulder with the free camera, then give the camera back.
            b, gg = (body(emess['id']) if emess else None), guest_entry()
            aimed = False
            if b and gg and b.get('pos') and (gg.get('guest') or {}).get('position'):
                p, e = gg['guest']['position'], b['pos']
                dx, dy = p[0] - e[0], p[1] - e[1]
                n = math.hypot(dx, dy) or 1.0
                cli.cmd('camera free')
                ux, uy = dx / n, dy / n
                cx, cy = p[0] + ux * 2.6 - uy * 2.2, p[1] + uy * 2.6 + ux * 2.2   # behind and to one side
                mx, my = (p[0] + e[0]) / 2, (p[1] + e[1]) / 2                      # both in frame
                cli.cmd(f'campos {cx:.2f} {cy:.2f} {p[2] + 1.9:.2f}')
                cli.cmd(f'camlook {mx:.2f} {my:.2f} {e[2] + 1.2:.2f}')
                time.sleep(0.8)
                aimed = True
            png, info = _frame(cli, cli_dir, run, 'guide3-envoy')
            if aimed:
                cli.cmd('camera third')
            check('Rendered frame from the newcomer client with the envoy close by',
                  png is not None and info['size'][0] >= 320 and info['mean_luma'] > 2.0, info or 'no capture written')
        except RuntimeError as err:
            check('Rendered frame from the newcomer client with the envoy close by', False, repr(err))
        evidence['lead_log'] = list(daemon.lead_log)[-20:]
        evidence['router_telemetry'] = router.ai_telemetry_snapshot() if hasattr(router, 'ai_telemetry_snapshot') else {}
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
    (run / 'result.json').write_text(json.dumps(result, indent=2, ensure_ascii=False, default=str), encoding='utf-8')
    print(f"RESULT: {passed} passed, {len(checks) - passed} failed (run={run.name})", flush=True)
    return 0 if passed == len(checks) else 1


if __name__ == '__main__':
    rc = main()
    sys.stdout.flush()
    os._exit(rc)
