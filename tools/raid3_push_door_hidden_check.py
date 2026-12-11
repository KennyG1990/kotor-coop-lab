"""RAID-3 (#205) Phase 2 hidden-game check: a push never carries a player through a closed door.

A hidden client joins Taris. The check looks in the host's state for a closed door with walkable ground on both
sides: it puts the player 1.6 m in front of the door and 1.6 m behind it with `move`, and keeps a door only when both
spots stay where they were put, which also fixes the door's walk-through axis. Then:

- with the door closed, the player stands 1.6 m in front of it and `aoe_resolve circle ... push 4.5` (Swat Away's
  push) centred behind the player drives them at the door. They stay on their own side;
- `open_doors` opens it, the player goes back to the same spot, and the same push now carries them through to the
  far side: what stopped them before was the door.

    python tools/raid3_push_door_hidden_check.py --lab <main checkout with play/fork, test-install, games/k2> --out <file.json>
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

ZONES = ('tar_m02aa', 'tar_m03aa')
NAME = 'Pushed'
STAND_OFF = 1.6      # metres in front of / behind the door
PUSH_M = 4.5         # Swat Away's push (SW5e's 15 ft)


def _pump(cluster, seconds=1.0, step=0.16):
    end = time.monotonic() + float(seconds)
    while time.monotonic() < end:
        cluster.step_all()
        time.sleep(step)


def _entry(cluster, zone, name):
    net = cluster.shards[zone]['host'].state('netstatus') or {}
    return next((c for c in net.get('clients') or () if str((c.get('guest') or {}).get('name') or '') == name), None)


def _guest_pos(cluster, zone):
    g = (_entry(cluster, zone, NAME) or {}).get('guest') or {}
    p = g.get('position')
    return [float(v) for v in p] if p else None


def _back_to_game(cluster, ch, tries=3):
    """A new character is offered the background menu on arrival; leave it for later, as a player may."""
    seen = []
    for _ in range(tries):
        screen = str((ch.state() or {}).get('screen') or '')
        seen.append(screen)
        if screen in ('in_game', '4'):   # Game::Screen as a number: 4 InGame
            break
        ch.cmd('key Escape')
        _pump(cluster, 1.0)
    return seen


def _doors(cluster, zone):
    ds = cluster.shards[zone]['host'].state('dumpstate 1000') or {}
    return [o for o in ds.get('nearby') or () if isinstance(o, dict) and o.get('type') == 'door']


def _axes(facing):
    # A KotOR door's panel spans its local X; the walk-through axis is local Y. Both are tried, the spots decide.
    f = float(facing or 0.0)
    return [(-math.sin(f), math.cos(f)), (math.cos(f), math.sin(f))]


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
    run = ROOT / 'local' / 'player2-engine-runs' / f'{stamp}-raid3-push-door'
    (run / 'cluster-state').mkdir(parents=True, exist_ok=True)
    frame_name = 'raid3-push-door.png'
    checks, evidence = [], {}

    def check(name, passed, detail=None):
        checks.append(dict(name=name, passed=bool(passed), detail=detail))
        print(f"[{'PASS' if passed else 'FAIL'}] {name}: {json.dumps(detail, ensure_ascii=False, default=str)[:600]}",
              flush=True)

    procs, logs, channels, cluster, frame = [], [], [], None, {}
    zone = ZONES[0]
    try:
        eset = eng_mod.engine_set(lab)
        iso_k1 = mmo_h._build_isolated_game_dir(lab / 'test-install', run / 'isolated-k1')
        iso_k2 = mmo_h._build_isolated_game_dir(lab / 'games' / 'k2', run / 'isolated-k2')
        port = eng_mod.available_port(socket.SOCK_DGRAM)
        while 27000 <= port <= 27045:
            port = eng_mod.available_port(socket.SOCK_DGRAM)
        cfg = sbx_srv.SandboxServerConfig(
            server_name='RAID-3 push door check', port=port, max_players=2, galaxy_mode='combined',
            zone_id=ZONES[0], bot_count=0, authoritative_vault=True, shard_port_span=14, single_port_mux=False,
        ).clean()
        cluster = sbx_clu.SandboxClusterCoordinator(lab, run / 'cluster-state', cfg, seed=2733, loopback_only=True,
                                                    isolated_runtime=True, game_dir=iso_k1, k2_game_dir=iso_k2)
        gw = cluster.boot_gateway()
        cdir = run / 'c1'
        eng_mod.copy_runtime(eset['join'], cdir)
        _proc, ch = poc_h._launch_combined_client(cdir, iso_k1, iso_k2, NAME, f'127.0.0.1:{port}', run / 'c1',
                                                  cluster, procs, logs, channels)
        eng_mod.wait_for(ch.state, lambda st: st.get('state') == 'joined', timeout=40)
        if not (ch.state().get('guest') or {}).get('sent'):
            prof = ProfileStore(run / 'profile_c1.json')
            prio = list(prof.snapshot()['build']['skill_priority'])
            prof.configure({'name': NAME, 'build': {'class_name': 'soldier', 'gender': 'male', 'skill_priority': prio}})
            eng_mod.create_guest(ch, prof.snapshot())
        poc_h._wait_epoch_ready(cluster, ch, zone, 'k1', timeout=60.0)
        gw['host'].cmd(f'coopsandbox set_level {NAME} 20')   # survives a wall slam
        _pump(cluster, 2.0)

        def move(daemon, x, y, z):
            res = daemon._sandbox_op('move', NAME, f'{x:.3f}', f'{y:.3f}', f'{z:.3f}') or {}
            return [float(res.get('x', 0.0)), float(res.get('y', 0.0)), float(res.get('z', 0.0))]

        def find_door(zname):
            daemon = cluster.shards[zname]['daemon']
            tried = []
            for d in _doors(cluster, zname):
                if d.get('open') or d.get('usable') is False:
                    continue
                dp = [float(v) for v in d.get('pos') or (0, 0, 0)]
                for axis in _axes(d.get('facing')):
                    spots = []
                    for side in (1.0, -1.0):
                        want = (dp[0] + side * STAND_OFF * axis[0], dp[1] + side * STAND_OFF * axis[1])
                        got = move(daemon, want[0], want[1], dp[2])
                        spots.append(math.hypot(got[0] - want[0], got[1] - want[1]))
                    tried.append(dict(tag=d.get('tag'), axis=[round(a, 3) for a in axis], drift=[round(s, 2) for s in spots]))
                    if max(spots) <= 0.3:
                        return d, axis, tried
            return None, None, tried

        door, axis, tried = find_door(zone)
        if door is None:
            hub = cluster.shards[zone]['daemon']
            entry = _entry(cluster, zone, NAME)
            zone = ZONES[1]
            hub._travel_to_zone(NAME, zone, guest_entry=entry, bypass_cross_planet_check=True)
            poc_h._wait_epoch_ready(cluster, ch, zone, 'k1', timeout=90.0)
            _pump(cluster, 2.0)
            door, axis, tried2 = find_door(zone)
            tried += tried2
        daemon = cluster.shards[zone]['daemon']
        evidence['door'] = None if door is None else dict(
            zone=zone, id=door.get('id'), tag=door.get('tag'), pos=door.get('pos'), facing=door.get('facing'),
            locked=door.get('locked'), axis=[round(a, 3) for a in axis])
        evidence['doors_tried'] = tried[:40]
        check('A closed door with walkable ground 1.6 m in front of it and 1.6 m behind it was found',
              door is not None, evidence['door'])
        if door is None:
            raise RuntimeError('no door to test')

        dp = [float(v) for v in door['pos']]

        def signed(p):
            return (p[0] - dp[0]) * axis[0] + (p[1] - dp[1]) * axis[1]

        def slam_lines():
            try:
                return [dict(channel=r.get('channel'), text=r.get('text'))
                        for r in (ch.state('coopchatui status').get('visible') or ())
                        if 'slams into obstacle' in str(r.get('text') or '')]
            except Exception:
                return []

        for cmd in ('clear', 'filter all', 'hide 0'):
            try:
                ch.state(f'coopchatui {cmd}')
            except Exception:
                pass

        def push_at_door():
            start = move(daemon, dp[0] + STAND_OFF * axis[0], dp[1] + STAND_OFF * axis[1], dp[2])
            _pump(cluster, 1.0)
            cx, cy = dp[0] + (STAND_OFF + 1.4) * axis[0], dp[1] + (STAND_OFF + 1.4) * axis[1]
            res = daemon._sandbox_op('aoe_resolve', 'circle', f'{cx:.3f}', f'{cy:.3f}', f'{dp[2]:.3f}', '3.0', '0', '360',
                                     '0', 'push', '0', f'{PUSH_M}') or {}
            _pump(cluster, 2.5)
            end = _guest_pos(cluster, zone) or start
            return dict(start=[round(v, 2) for v in start], end=[round(v, 2) for v in end],
                        start_side=round(signed(start), 2), end_side=round(signed(end), 2),
                        moved=round(math.hypot(end[0] - start[0], end[1] - start[1]), 2),
                        hit=res.get('hit') or res.get('hitNames'), inside=res.get('inside') or res.get('insideNames'))

        closed = push_at_door()
        closed['slam_lines'] = slam_lines()
        evidence['closed_push'] = closed
        check('With the door closed, the push drives the player at it and they stay on their own side',
              closed['start_side'] > 1.0 and closed['end_side'] > 0.0 and NAME in json.dumps(closed.get('inside')),
              closed)
        evidence['screens_before_frame'] = _back_to_game(cluster, ch)
        frame = mmo_h._capture_png(ch, run / 'c1', 'raid3_push_door', run / frame_name)
        evidence['frame'] = {k: frame.get(k) for k in ('width', 'height', 'bytes', 'mean_rgb')}

        opened = daemon._sandbox_op('open_doors') or {}
        state = None
        for _ in range(20):
            _pump(cluster, 0.5)
            state = next((d for d in _doors(cluster, zone) if d.get('id') == door.get('id')), None)
            if state and state.get('open'):
                break
        _pump(cluster, 1.5)
        evidence['opened'] = dict(opened=opened.get('opened'), door_open=bool(state and state.get('open')))
        check('open_doors opens the same door', bool(state and state.get('open')), evidence['opened'])
        try:
            ch.state('coopchatui clear')
        except Exception:
            pass

        through = push_at_door()
        through['slam_lines'] = slam_lines()
        evidence['open_push'] = through
        check('With the door open, the same push carries the player through to the far side',
              through['start_side'] > 1.0 and through['end_side'] < 0.0, through)
        check('The player\'s combat log says "<name> slams into obstacle" for the closed door, and nothing for the open one',
              any(r['channel'] == 'combat' and r['text'].startswith(NAME) for r in closed['slam_lines'])
              and not through['slam_lines'], dict(closed=closed['slam_lines'], open=through['slam_lines']))
        check('A frame of the player at the closed door was captured', int(frame.get('bytes') or 0) > 25000 and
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
    out = dict(spec='RAID-3 (#205) Phase 2', feature='push stops at a closed door', date=stamp[:8],
               tool='tools/raid3_push_door_hidden_check.py', run=stamp, zone=f'{zone} (combined)',
               passed=passed, failed=len(checks) - passed, checks=checks, evidence=evidence, frames=[frame_name])
    Path(args.out).write_text(json.dumps(out, indent=2, ensure_ascii=False, default=str) + '\n', encoding='utf-8')
    print('SUMMARY', passed, 'of', len(checks), flush=True)
    return 0 if checks and passed == len(checks) else 1


if __name__ == '__main__':
    sys.exit(main())
