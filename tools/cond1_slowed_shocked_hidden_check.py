"""COND-1 (#190) slice 1 hidden-game check: slowed levels and Shocked.

A hidden client joins Taris. On the host:

- a neutral thug walks the same 2.5 s stretch three times with the console's `moveto`: unslowed, at 1 slowed level
  (`coopsandbox condition <id> slowed 1 <s>`), and at 4 levels. Level 1 covers about half the ground (-15 ft of 30), and
  level 4 roots it. When the 3-level source runs out, the thug is back at level 1 (each source keeps its own time);
- `aoe_resolve circle ... shocked 5` (RAID-3's Dark Lightning path) shocks the player: their reaction is refused while
  it lasts and ready again afterwards, and the player's combat log says "<name> is shocked";
- `aoe_resolve ... slowed:2:4` gives the player 2 slowed levels, which run out after 4 s.

    python tools/cond1_slowed_shocked_hidden_check.py --lab <main checkout with play/fork, test-install, games/k2> --out <file.json>
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
import math
import os
from pathlib import Path
import socket
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'tools'))

import mmo_combined_k1_k2_poc_harness as poc_h  # noqa: E402
import mmo_systematic_overhaul_harness as mmo_h  # noqa: E402
from kotor_player2 import (  # noqa: E402
    engine as eng_mod,
    sandbox_cluster as sbx_clu,
    sandbox_server as sbx_srv,
)
from kotor_player2.profile import ProfileStore  # noqa: E402

ZONE, NAME = 'tar_m02aa', 'Zapped'
TEMPLATE = 'g_thug01'
WALK_S = 2.5


def _pump(cluster, seconds=1.0, step=0.16):
    end = time.monotonic() + float(seconds)
    while time.monotonic() < end:
        cluster.step_all()
        time.sleep(step)


def _entry(cluster, name):
    net = cluster.shards[ZONE]['host'].state('netstatus') or {}
    return next((c for c in net.get('clients') or () if str((c.get('guest') or {}).get('name') or '') == name), None)


def _back_to_game(cluster, ch, tries=3):
    """A new character is offered the background menu on arrival; leave it for later, as a player may."""
    seen = []
    for _ in range(tries):
        screen = str((ch.state() or {}).get('screen') or '')
        seen.append(screen)
        if screen in ('in_game', '4'):
            break
        ch.cmd('key Escape')
        _pump(cluster, 1.0)
    return seen


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--lab', required=True)
    ap.add_argument('--out', required=True)
    args = ap.parse_args()
    lab = Path(args.lab).resolve()
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8', errors='replace')
    os.environ['REONE_COOP_LOOPBACK'] = '1'
    stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    run = ROOT / 'local' / 'player2-engine-runs' / f'{stamp}-cond1-slowed-shocked'
    (run / 'cluster-state').mkdir(parents=True, exist_ok=True)
    frame_name = 'cond1-shocked.png'
    checks, evidence = [], {}

    def check(name, passed, detail=None):
        checks.append(dict(name=name, passed=bool(passed), detail=detail))
        print(f"[{'PASS' if passed else 'FAIL'}] {name}: {json.dumps(detail, ensure_ascii=False, default=str)[:600]}",
              flush=True)

    procs, logs, channels, cluster, frame = [], [], [], None, {}
    try:
        eset = eng_mod.engine_set(lab)
        iso_k1 = mmo_h._build_isolated_game_dir(lab / 'test-install', run / 'isolated-k1')
        iso_k2 = mmo_h._build_isolated_game_dir(lab / 'games' / 'k2', run / 'isolated-k2')
        port = eng_mod.available_port(socket.SOCK_DGRAM)
        while 27000 <= port <= 27045:
            port = eng_mod.available_port(socket.SOCK_DGRAM)
        cfg = sbx_srv.SandboxServerConfig(
            server_name='COND-1 slowed and shocked check', port=port, max_players=2, galaxy_mode='combined',
            zone_id=ZONE, bot_count=0, authoritative_vault=True, shard_port_span=14, single_port_mux=False,
        ).clean()
        cluster = sbx_clu.SandboxClusterCoordinator(lab, run / 'cluster-state', cfg, seed=2742, loopback_only=True,
                                                    isolated_runtime=True, game_dir=iso_k1, k2_game_dir=iso_k2)
        cluster.boot_gateway()
        cdir = run / 'c1'
        eng_mod.copy_runtime(eset['join'], cdir)
        _proc, ch = poc_h._launch_combined_client(cdir, iso_k1, iso_k2, NAME, f'127.0.0.1:{port}', run / 'c1',
                                                  cluster, procs, logs, channels)
        eng_mod.wait_for(ch.state, lambda st: st.get('state') == 'joined', timeout=40)
        if not (ch.state().get('guest') or {}).get('sent'):
            prof = ProfileStore(run / 'profile_c1.json')
            prio = list(prof.snapshot()['build']['skill_priority'])
            prof.configure({'name': NAME, 'build': {'class_name': 'soldier', 'gender': 'female', 'skill_priority': prio}})
            eng_mod.create_guest(ch, prof.snapshot())
        poc_h._wait_epoch_ready(cluster, ch, ZONE, 'k1', timeout=60.0)
        host = cluster.shards[ZONE]['host']
        daemon = cluster.shards[ZONE]['daemon']
        host.cmd(f'coopsandbox set_level {NAME} 20')
        _pump(cluster, 2.0)
        _back_to_game(cluster, ch)
        for cmd in ('clear', 'filter all', 'hide 0'):
            try:
                ch.state(f'coopchatui {cmd}')
            except Exception:
                pass

        g = (_entry(cluster, NAME) or {}).get('guest') or {}
        gid = int(g.get('id') or 0)
        gpos = [float(v) for v in (g.get('position') or (0.0, 0.0, 0.0))]

        def status(oid):
            return daemon._sandbox_op('npc_status', oid) or {}

        def obj_pos(oid):
            ds = host.state('dumpstate 1000') or {}
            o = next((o for o in ds.get('nearby') or () if isinstance(o, dict) and int(o.get('id') or 0) == oid), None)
            return [float(v) for v in o['pos']] if o and o.get('pos') else None

        # ---- slowed levels on a walking thug ----
        res = daemon._sandbox_op('spawn', TEMPLATE, f'{gpos[0] + 2.0:.2f}', f'{gpos[1]:.2f}', f'{gpos[2]:.2f}', 5, 0) or {}
        thug = int(res.get('id') or 0)
        daemon._sandbox_op('tune_npc', thug, 20000, '-', '-')
        _pump(cluster, 1.5)

        def walk(start, goal):
            placed = daemon._sandbox_op('move', thug, f'{start[0]:.3f}', f'{start[1]:.3f}', f'{start[2]:.3f}') or {}
            a = [float(placed.get('x', start[0])), float(placed.get('y', start[1])), float(placed.get('z', start[2]))]
            _pump(cluster, 0.6)
            host.cmd(f'moveto {goal[0]:.3f} {goal[1]:.3f} {goal[2]:.3f} 0 @{thug}')
            _pump(cluster, WALK_S)
            b = obj_pos(thug) or a
            return round(math.hypot(b[0] - a[0], b[1] - a[1]), 2)

        lane, base = None, 0.0
        for ang in (0.0, 90.0, 180.0, 270.0, 45.0, 135.0, 225.0, 315.0):
            r = math.radians(ang)
            start = [gpos[0] + 2.0 * math.cos(r), gpos[1] + 2.0 * math.sin(r), gpos[2]]
            goal = [start[0] + 10.0 * math.cos(r), start[1] + 10.0 * math.sin(r), gpos[2]]
            d = walk(start, goal)
            if d >= 2.0:
                lane, base = (start, goal, ang), d
                break
        evidence['lane'] = None if lane is None else dict(direction_deg=lane[2], unslowed_m=base)
        check('An unslowed thug walks a clear lane (at least 2 m in 2.5 s)', lane is not None, evidence['lane'])
        if lane is None:
            raise RuntimeError('no walkable lane')
        start, goal = lane[0], lane[1]

        one = daemon._sandbox_op('condition', thug, 'slowed', 1, 30) or {}
        d1 = walk(start, goal)
        evidence['slowed_1'] = dict(applied=one.get('applied'), level=one.get('slowedLevel'),
                                    factor=one.get('speedFactor'), walked_m=d1, ratio=round(d1 / base, 2))
        check('At 1 slowed level the thug covers about half the ground (-15 ft of 30)',
              one.get('applied') and one.get('slowedLevel') == 1 and abs(float(one.get('speedFactor') or 0) - 0.5) < 1e-3
              and 0.3 <= d1 / base <= 0.7, evidence['slowed_1'])

        four = daemon._sandbox_op('condition', thug, 'slowed', 3, 6) or {}
        d4 = walk(start, goal)
        evidence['slowed_4'] = dict(level=four.get('slowedLevel'), factor=four.get('speedFactor'), walked_m=d4)
        check('At 4 slowed levels the thug is rooted', four.get('slowedLevel') == 4
              and four.get('speedFactor') is not None and float(four['speedFactor']) == 0.0 and d4 <= 0.3,
              evidence['slowed_4'])

        _pump(cluster, 4.5)   # the 3-level source (6 s) runs out; the 1-level source (30 s) stays
        after = status(thug)
        evidence['after_short_source'] = dict(level=after.get('slowedLevel'), factor=after.get('speedFactor'))
        check('When the 3-level source runs out the thug is back at 1 level', after.get('slowedLevel') == 1
              and abs(float(after.get('speedFactor') or 0) - 0.5) < 1e-3, evidence['after_short_source'])

        # ---- Shocked and slowed on the player through aoe_resolve ----
        g = (_entry(cluster, NAME) or {}).get('guest') or {}
        gpos = [float(v) for v in (g.get('position') or gpos)]
        before = daemon._sandbox_op('reaction', gid) or {}
        hit = daemon._sandbox_op('aoe_resolve', 'circle', f'{gpos[0]:.2f}', f'{gpos[1]:.2f}', f'{gpos[2]:.2f}', '3.0',
                                 '0', '360', '0', 'shocked', '0', '5.0') or {}
        st = status(gid)
        during = daemon._sandbox_op('reaction', gid) or {}
        used = daemon._sandbox_op('reaction', gid, 'use') or {}
        evidence['shocked'] = dict(ready_before=before.get('ready'), hit=hit.get('hit'), shocked=st.get('shocked'),
                                   ready_during=during.get('ready'), used_during=used.get('used'))
        check('aoe_resolve shocked shocks the player, and their reaction is refused while it lasts',
              before.get('ready') is True and NAME in (hit.get('hit') or ()) and st.get('shocked') is True
              and during.get('ready') is False and used.get('used') is False, evidence['shocked'])
        _pump(cluster, 1.0)
        rows = []
        try:
            rows = [dict(channel=r.get('channel'), text=r.get('text'))
                    for r in (ch.state('coopchatui status').get('visible') or ())
                    if 'is shocked' in str(r.get('text') or '')]
        except Exception:
            pass
        evidence['shocked_log'] = rows
        check('The player\'s combat log says "<name> is shocked"',
              any(r['channel'] == 'combat' and r['text'] == f'{NAME} is shocked' for r in rows), rows)
        frame = mmo_h._capture_png(ch, cdir, 'cond1_shocked', run / frame_name)
        evidence['frame'] = {k: frame.get(k) for k in ('width', 'height', 'bytes', 'mean_rgb')}

        _pump(cluster, 4.5)
        st2 = status(gid)
        after_r = daemon._sandbox_op('reaction', gid) or {}
        evidence['shock_over'] = dict(shocked=st2.get('shocked'), ready=after_r.get('ready'))
        check('After 5 s the shock is over and the reaction is ready again',
              st2.get('shocked') is False and after_r.get('ready') is True, evidence['shock_over'])

        slow = daemon._sandbox_op('aoe_resolve', 'circle', f'{gpos[0]:.2f}', f'{gpos[1]:.2f}', f'{gpos[2]:.2f}', '3.0',
                                  '0', '360', '0', 'slowed:2:4', '0') or {}
        s1 = status(gid)
        _pump(cluster, 4.6)
        s2 = status(gid)
        evidence['player_slowed'] = dict(hit=slow.get('hit'), level=s1.get('slowedLevel'), factor=s1.get('speedFactor'),
                                         level_after=s2.get('slowedLevel'))
        check('aoe_resolve slowed:2:4 gives the player 2 levels for 4 s', NAME in (slow.get('hit') or ())
              and s1.get('slowedLevel') == 2 and abs(float(s1.get('speedFactor') or 0) - 5.0 / 30.0) < 1e-3
              and s2.get('slowedLevel') == 0, evidence['player_slowed'])
        check('A frame of the shocked player was captured', int(frame.get('bytes') or 0) > 25000 and
              max(frame.get('mean_rgb') or [0]) > 12, evidence.get('frame'))
    finally:
        for c in channels:
            try:
                c.cmd('quit')
            except Exception:
                pass
        if cluster is not None:
            try:
                cluster.shutdown()
            except Exception:
                pass
        for p in procs:
            if p.poll() is None:
                p.terminate()
        for f in logs:
            f.close()
    passed = sum(c['passed'] for c in checks)
    out = dict(spec='COND-1 (#190) slice 1', feature='slowed levels and Shocked', date=stamp[:8],
               tool='tools/cond1_slowed_shocked_hidden_check.py', run=stamp, zone=f'{ZONE} (combined)',
               passed=passed, failed=len(checks) - passed, checks=checks, evidence=evidence, frames=[frame_name])
    Path(args.out).write_text(json.dumps(out, indent=2, ensure_ascii=False, default=str) + '\n', encoding='utf-8')
    print('SUMMARY', passed, 'of', len(checks), flush=True)
    return 0 if checks and passed == len(checks) else 1


if __name__ == '__main__':
    sys.exit(main())
