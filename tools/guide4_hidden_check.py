"""GUIDE-4 hidden-game check: world events reach a real player as tremors, talk and a call, never as banners.

Runs a hidden dedicated host on the Taris Upper City hub and a hidden client that joins as a new player, with the real
SandboxServerDaemon and the real Player2 router. Nothing appears on screen. Where the check would otherwise wait out
real minutes (a newcomer's settle-in time, the 90 s an ended event is still talked of), the clocks are moved forward;
everything else runs at game speed.

Checks:
  1. Event lines reach only the admin event list: a territory change (through broadcast_world_event) and the krayt
     stirring on Tatooine put no [WORLD EVENT] / [KRAYT HUNT] / [EVENT] line in the player's chat.
  2. A world boss near the player becomes news, and Player2 words what locals say about it (kept lines are clean,
     at most 72 characters, and name the place).
  3. The world tick shakes the player: the heavy camera shake (visualeffects row 6002) within 45 m of the boss.
  4. The shake shows on the player's own screen: a frame taken during it differs from the still frames around it far
     more than still frames differ from each other.
  5. A local says something about it overhead (GUIDE-2's remark, now led by the news).
  6. Asked "what is going on around here?", a local answers from the news.
  7. A contact calls the player over the comlink, worded by Player2, naming the place, in the player's chat.
  8. When the boss falls, talk of it stops once the aftermath is over.

usage: python tools/guide4_hidden_check.py --lab <main checkout with play/fork and test-install> --out <run folder>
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

from PIL import Image, ImageChops, ImageStat

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'tools'))
os.environ.setdefault('NO_PROXY', '127.0.0.1,localhost')

from kotor_player2 import engine as eng_mod, leads as leads_mod, sandbox_server as sbx_srv, world_news as news_mod  # noqa: E402
from kotor_player2.profile import ProfileStore  # noqa: E402
from sandbox_client import build_client_args  # noqa: E402
from sandbox_server import build_dedicated_args, wait_for_dedicated_world  # noqa: E402
from kotor_player2.world_director import world_cues as cues_mod  # noqa: E402
import guide3_hidden_check as g3h  # noqa: E402

ZONE = 'tar_m02aa'
PNAME = 'Newcomer'
BANNERS = ('[WORLD EVENT]', '[WORLD BOSS', '[KRAYT HUNT]', '[EVENT', '[WORLD TIME]')


def _diff(a: Path, b: Path) -> float:
    ia = Image.open(a).convert('L').resize((320, 180))
    ib = Image.open(b).convert('L').resize((320, 180))
    return round(ImageStat.Stat(ImageChops.difference(ia, ib)).mean[0], 3)


def _shift(a: Path, b: Path, reach: int = 8) -> dict:
    """How far the whole picture moved between two frames: the offset that lines them up best. A camera shake moves
    everything at once; people idling move only themselves, so still frames line up best at no offset."""
    import numpy as np
    def scene(path):                                   # the 3D view only: the HUD does not shake
        im = Image.open(path).convert('L')
        w0, h0 = im.size
        im = im.crop((int(w0 * 0.17), int(h0 * 0.14), int(w0 * 0.70), int(h0 * 0.80)))
        return np.asarray(im.resize((im.size[0] // 2, im.size[1] // 2)), dtype=np.float32)
    fa, fb = scene(a), scene(b)
    h, w = fa.shape
    best, at_zero = None, None
    for dy in range(-reach, reach + 1):
        for dx in range(-reach, reach + 1):
            sa = fa[max(0, dy):h + min(0, dy), max(0, dx):w + min(0, dx)]
            sb = fb[max(0, -dy):h + min(0, -dy), max(0, -dx):w + min(0, -dx)]
            m = float(np.abs(sa - sb).mean())
            if dx == 0 and dy == 0:
                at_zero = m
            if best is None or m < best[0]:
                best = (m, dx, dy)
    gain = (at_zero - best[0]) / at_zero if at_zero else 0.0
    return dict(dx=best[1], dy=best[2], diff_at_best=round(best[0], 3), diff_unshifted=round(at_zero, 3),
                gain=round(gain, 3), moved=bool((best[1] or best[2]) and gain >= 0.15))


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument('--lab', required=True)
    ap.add_argument('--out', required=True)
    args = ap.parse_args()
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8', errors='replace')
    lab = Path(args.lab).resolve()
    stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    run = Path(args.out).resolve() / f'{stamp}-guide4'
    srv_dir, cli_dir, state_dir = run / 'server', run / 'client', run / 'server-state'
    state_dir.mkdir(parents=True, exist_ok=True)
    os.environ['REONE_COOP_LOOPBACK'] = '1'
    checks, evidence = [], {}

    def check(name, passed, info=None):
        checks.append(dict(name=name, passed=bool(passed), detail=info))
        print(f"[{'PASS' if passed else 'FAIL'}] {name}: {json.dumps(info, ensure_ascii=False, default=str)[:700]}", flush=True)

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
        srv_host = eng_mod.wait_for(lambda: g3h._try_channel(srv_cport), lambda ch: ch is not None, timeout=45)
        wait_for_dedicated_world(srv_host, ZONE, timeout=90)
        router = sbx_srv.SandboxAiRouter(lab, cfg, ai_cooldown_sec=0.5)
        daemon = sbx_srv.SandboxServerDaemon(lab, srv_host, state_dir, cfg, ai_router=router, seed=43)
        daemon._tick_leads = lambda *a, **k: None          # GUIDE-3 leads stay out of the way of this check
        skip = [0.0]
        daemon._news_clock = lambda: time.time() + skip[0]
        daemon.initialize_world()

        cli_log = (run / 'client.log').open('ab')
        logs.append(cli_log)
        cli_proc = subprocess.Popen(
            build_client_args(cli_dir / 'engine.exe', game_dir, PNAME, f'127.0.0.1:{udp_port}', visible=False,
                              control_port=cli_cport),
            cwd=str(cli_dir), stdout=cli_log, stderr=subprocess.STDOUT,
            creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0),
        )
        cli = eng_mod.wait_for(lambda: g3h._try_channel(cli_cport), lambda ch: ch is not None, timeout=45)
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

        def chat(n=24):
            try:
                return [str(x) for x in (cli.cmd(f'coopchat {n}').get('output') or ())]
            except RuntimeError as err:
                return [f'unavailable: {err}']

        def cues(kind):
            return [e for e in getattr(daemon, 'cue_log', []) if e.get('kind') == kind]

        g3h._pump(daemon, 60, until=lambda: any(e['kind'] == 'greeting' for e in daemon.guide_log))
        g3h._pump(daemon, 4)
        daemon._next_tremor_at = {PNAME: float('inf')}      # no tremor until the frame check is ready for it

        # 1. Event lines go to the admin list only.
        ev_before = len(daemon.events)
        daemon.broadcast_world_event('The Exchange seized the Lower City Streets from the Vulkars', kind='conquest',
                                     zone_id='tar_m03aa', key='conquest:check',
                                     what='the Exchange took control of the Lower City Streets from the Vulkars')
        daemon.world_event('krayt', phase='stirring', zone_id='tat_m18aa', key='krayt:check', name='the krayt dragon',
                           what='something enormous is moving deep under the Dune Sea',
                           admin_line='[KRAYT HUNT] Tremors in the Dune Sea: the krayt surfaces in ~6 min.')
        daemon._next_tremor_at = {PNAME: float('inf')}
        g3h._pump(daemon, 6)
        lines = chat(30)
        admin = daemon.events[ev_before:]
        check('Event lines reach only the admin event list, never the player chat',
              not any(b in ln for ln in lines for b in BANNERS)
              and any('[WORLD EVENT]' in a for a in admin) and any('[KRAYT HUNT]' in a for a in admin),
              dict(admin=admin[-4:], chat_banners=[ln for ln in lines if any(b in ln for b in BANNERS)]))

        # 2. A world boss near the player: news, and Player2's remarks for locals.
        g = guest_entry()
        p = (g.get('guest') or {}).get('position') or [0.0, 0.0, 0.0]
        bpos = [p[0] + 25.0, p[1], p[2]]
        item = daemon.world_event('boss', phase='awake', zone_id=ZONE, key='boss:check', name='Swoop Syndicate Enforcer',
                                  pos=bpos, what=f"Swoop Syndicate Enforcer is roaming {news_mod.place_of(ZONE)}")
        daemon._next_tremor_at = {PNAME: float('inf')}
        g3h._pump(daemon, 40, until=lambda: any(e.get('id') == item['id'] for e in cues('remarks')))
        rem = next((e for e in cues('remarks') if e.get('id') == item['id']), {})
        kept = list(rem.get('lines') or [])
        check('A world boss near the player is news, and Player2 words what locals say about it',
              rem.get('source') == 'player2' and kept and all(leads_mod.is_clean(x) and len(x) <= 72 for x in kept),
              dict(source=rem.get('source'), model=rem.get('model'), kept=kept))

        # 3 and 4. The tremor, from the world tick, and on the player's screen.
        stills = []
        for i in range(3):
            png, _info = g3h._frame(cli, cli_dir, run, f'guide4-still-{i}')
            if png:
                stills.append(png)
            time.sleep(0.3)
        daemon._next_tremor_at = {}
        t_before = len(cues('tremor'))
        g3h._pump(daemon, 6, until=lambda: len(cues('tremor')) > t_before)   # the world tick fires the tremor
        shook = cues('tremor')[t_before:]
        time.sleep(0.15)
        shake_pngs = [g3h._frame(cli, cli_dir, run, 'guide4-shake-0')[0]]
        for k in (1, 2):                                       # the same op again, for more frames inside a shake
            daemon._next_tremor_at = {PNAME: float('inf')}
            daemon._shake_player(PNAME, heavy=True, item=item)
            time.sleep(0.15)
            shake_pngs.append(g3h._frame(cli, cli_dir, run, f'guide4-shake-{k}')[0])
        time.sleep(1.4)
        after_png, _info = g3h._frame(cli, cli_dir, run, 'guide4-after')
        check('The world tick shakes the player hard within 45 m of the boss (visualeffects row 6002)',
              bool(shook) and shook[0].get('row') == news_mod.SHAKE_HEAVY and shook[0].get('player') == PNAME,
              dict(tremors=shook, boss_m=round(math.dist(p[:2], bpos[:2]), 1)))
        ref = stills[0] if stills else None
        still_s = [_shift(ref, x) for x in stills[1:] + ([after_png] if after_png else [])] if ref else []
        shake_s = [_shift(ref, x) for x in shake_pngs if x] if ref else []
        check("The shake shows on the player's own screen (the whole view moves; still frames do not)",
              bool(shake_s) and any(s['moved'] for s in shake_s) and not any(s['moved'] for s in still_s),
              dict(still=still_s, shaken=shake_s, frames=[x.name for x in stills + [p_ for p_ in shake_pngs if p_]]
                   + ([after_png.name] if after_png else [])))

        # 5. A local's overheard line about it.
        daemon._next_tremor_at = {PNAME: float('inf')}
        before = len(daemon.guide_log)
        daemon._next_ambient_at = 1.0
        daemon._tick_ambient_remarks(time.monotonic(), srv_host.state('netstatus').get('clients') or ())
        amb = [e for e in daemon.guide_log[before:] if e.get('kind') == 'ambient']
        said = amb[-1]['line'] if amb else ''
        check('A local says something about it overhead',
              bool(said) and (said in kept or 'Enforcer' in said or 'Upper City' in said),
              dict(ambient=amb[-1:] or None))
        png, info = g3h._frame(cli, cli_dir, run, 'guide4-remark')
        evidence['remark_frame'] = info

        # 6. Asked what is going on, a local answers from the news.
        greeter = daemon._hub_greeter()
        reply = ''
        if greeter:
            daemon._set_conversation_partner(PNAME, greeter, time.monotonic())
            before = len(daemon.events)
            cli.cmd('coopsay what is going on around here?')
            g3h._pump(daemon, 60, until=lambda b=before: any(e.startswith(f"[{greeter['name']}]") for e in daemon.events[b:]))
            reply = next((e for e in daemon.events[before:] if e.startswith(f"[{greeter['name']}]")), '')
        check('Asked what is going on, a local answers from the news',
              any(w in reply.lower() for w in ('enforcer', 'swoop')), dict(greeter=(greeter or {}).get('name'), reply=reply,
                                                                          fact=daemon._news_fact_for_talk(p)))

        # 7. The comlink call (the settle-in wait is skipped; the 8-20 s delay before the call is not).
        daemon._news_first_seen = {PNAME: time.monotonic() - 120.0}
        c_before = len(cues('call'))
        g3h._pump(daemon, 60, until=lambda: len(cues('call')) > c_before)
        call = (cues('call')[c_before:] or [{}])[0]
        g3h._pump(daemon, 3)
        lines = chat(30)
        words = str(call.get('line') or '').split('] ', 1)[-1]
        frag = ' '.join(words.split()[:4])[:24]
        check("A contact's comlink call reaches the player's chat, worded by Player2, naming the place",
              call.get('source') == 'player2' and frag and any(frag in ln for ln in lines)
              and news_mod._names_place(words, item) and leads_mod.is_clean(words),
              dict(call=call, chat=[ln for ln in lines if 'Comlink' in ln][-2:]))

        # 8. The boss falls; once the aftermath is over, nobody talks of it.
        daemon.world_event('boss', phase='fallen', zone_id=ZONE, key='boss:check', name='Swoop Syndicate Enforcer',
                           pos=bpos, what=f"Swoop Syndicate Enforcer was brought down in {news_mod.place_of(ZONE)}")
        during = daemon._news_fact_for_talk(p)
        skip[0] += cues_mod.AFTERMATH_SEC + 30
        after = daemon._news_fact_for_talk(p)
        remark_after = daemon._news_remark(greeter) if greeter else ''
        boss_left = [i for i in daemon._news().felt_in(ZONE, daemon._news_clock()) if i.get('kind') == 'boss']
        check('When the boss falls, talk of it stops after the aftermath',
              'brought down' in during and not boss_left and 'Enforcer' not in (after + remark_after),
              dict(during=during, after=after, remark_after=remark_after))

        evidence['cue_log'] = list(getattr(daemon, 'cue_log', []))[-30:]
        evidence['admin_events'] = [e for e in daemon.events if e.startswith('[')][-12:]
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
