"""RAID-3 (#205) Phase 2 hidden-game check: a world boss acts on the shared legendary cadence.

Two hidden combined-galaxy clients reach level 50 on Taris and go to Dxun (401dxn, K2) by way of the Ebon Hawk, where
the Elder Dxun Zakkeg roams. Both stand by it; the harness wounds it so its fight counts as begun, with the lethal
gear checks off so only the legendary actions act. Over three 9 s cycles:

- with 2 players, at most 2 actions start in a cycle and their costs never pass the 3-point pool;
- each action is marked on the ground before the engine resolves it, and a player standing in one is hit;
- players hear plain lines; admins get the [LEGENDARY] lines with cost and points left.

    python tools/raid3_world_boss_hidden_check.py --lab <main checkout with play/fork, test-install, games/k2> --out <file.json>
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
    flashpoint as fp_mod,
    sandbox_cluster as sbx_clu,
    sandbox_server as sbx_srv,
)
from kotor_player2.profile import ProfileStore  # noqa: E402

ZONE, MODULE, GAME, BOSS = '401dxn', '401dxn', 'k2', 'Elder Dxun Zakkeg'
ROSTER = (dict(name='Hunt'), dict(name='Ward'))
CYCLES = 3


def _pump(cluster, seconds=1.0, step=0.16):
    end = time.monotonic() + float(seconds)
    while time.monotonic() < end:
        cluster.step_all()
        time.sleep(step)


def _entry(cluster, zone, name):
    net = cluster.shards[zone]['host'].state('netstatus') or {}
    return next((c for c in net.get('clients') or () if str((c.get('guest') or {}).get('name') or '') == name), None)


def _travel(cluster, ch, name, from_zone, to_zone, module, game):
    d = cluster.shards[from_zone]['daemon']
    d._travel_to_zone(name, to_zone, guest_entry=_entry(cluster, from_zone, name), bypass_cross_planet_check=True)
    return poc_h._wait_epoch_ready(cluster, ch, module, game, timeout=90.0)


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
    run = ROOT / 'local' / 'player2-engine-runs' / f'{stamp}-raid3-world-boss'
    (run / 'cluster-state').mkdir(parents=True, exist_ok=True)
    frame_name = 'raid3-world-boss-legendary.png'
    checks, evidence, said, admin = [], {}, [], []

    def check(name, passed, detail=None):
        checks.append(dict(name=name, passed=bool(passed), detail=detail))
        print(f"[{'PASS' if passed else 'FAIL'}] {name}: {json.dumps(detail, ensure_ascii=False, default=str)[:500]}",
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
            server_name='RAID-3 world boss check', port=port, max_players=4, galaxy_mode='combined', zone_id='tar_m02aa',
            bot_count=0, authoritative_vault=True, enforce_raid_level_gate=False, enforce_raid_attunement=False,
            shard_port_span=14, single_port_mux=False, boss_gear_checks=False,
        ).clean()
        cluster = sbx_clu.SandboxClusterCoordinator(lab, run / 'cluster-state', cfg, seed=2712, loopback_only=True,
                                                    isolated_runtime=True, game_dir=iso_k1, k2_game_dir=iso_k2)
        gw = cluster.boot_gateway()
        for idx, spec in enumerate(ROSTER, 1):
            cdir = run / f'c{idx}'
            eng_mod.copy_runtime(eset['join'], cdir)
            _proc, ch = poc_h._launch_combined_client(cdir, iso_k1, iso_k2, spec['name'], f'127.0.0.1:{port}',
                                                      run / f'c{idx}', cluster, procs, logs, channels)
            spec['ch'], spec['dir'] = ch, cdir
            eng_mod.wait_for(ch.state, lambda st: st.get('state') == 'joined', timeout=40)
            if not (ch.state().get('guest') or {}).get('sent'):
                prof = ProfileStore(run / f'profile_c{idx}.json')
                prio = list(prof.snapshot()['build']['skill_priority'])
                prof.configure({'name': spec['name'],
                                'build': {'class_name': 'soldier', 'gender': 'female', 'skill_priority': prio}})
                eng_mod.create_guest(ch, prof.snapshot())
            poc_h._wait_epoch_ready(cluster, ch, 'tar_m02aa', 'k1', timeout=60.0)
            gw['host'].cmd(f"coopsandbox set_level {spec['name']} 50")
            _pump(cluster, 0.8)
        for spec in ROSTER:
            _travel(cluster, spec['ch'], spec['name'], 'tar_m02aa', 'ebo_m12aa', 'ebo_m12aa', 'k1')
        for spec in ROSTER:
            _travel(cluster, spec['ch'], spec['name'], 'ebo_m12aa', ZONE, MODULE, GAME)
        _pump(cluster, 1.5)
        daemon = cluster.shards[ZONE]['daemon']

        real_say, real_admin, real_op = daemon._say, daemon._log_admin, daemon._sandbox_op

        def heard(text, *a, **kw):
            said.append(str(text))
            return real_say(text, *a, **kw)

        def admin_heard(text, *a, **kw):
            admin.append(str(text))
            return real_admin(text, *a, **kw)

        ops = []

        def op_seen(*a, **kw):
            res = real_op(*a, **kw)
            if a and a[0] in ('telegraph', 'aoe_resolve'):
                ops.append(dict(t=time.monotonic(), op=a[0], args=[str(x) for x in a[1:6]],
                                hit=list((res or {}).get('hit') or ()) if isinstance(res, dict) else []))
            return res
        daemon._say, daemon._log_admin, daemon._sandbox_op = heard, admin_heard, op_seen

        end = time.monotonic() + 40.0
        while time.monotonic() < end and not (daemon.boss or {}).get('id'):
            cluster.step_all()
            time.sleep(0.15)
        bid = int((daemon.boss or {}).get('id') or 0)
        anchor = list((daemon.boss or {}).get('anchor') or (0.0, 0.0, 0.0))
        for i, spec in enumerate(ROSTER):
            ang = math.pi * i
            daemon._move_guest(spec['name'], (anchor[0] + 5.0 * math.cos(ang), anchor[1] + 5.0 * math.sin(ang), anchor[2]))
        _pump(cluster, 1.0)
        evidence['boss'] = dict(id=bid, name=(daemon.boss or {}).get('name'), anchor=anchor)
        check(f'{BOSS} stands, and both players are by it', bid > 0 and (daemon.boss or {}).get('name') == BOSS and all(
            _entry(cluster, ZONE, s['name']) for s in ROSTER), evidence['boss'])

        # The fight begins: wound the boss with both players beside it. Record each action the cadence starts.
        mhp = int((daemon.boss or {}).get('maxhp') or 0)
        daemon._sandbox_op('sethp', bid, max(1, mhp - 500))
        end = time.monotonic() + 15.0
        while time.monotonic() < end and getattr(daemon, 'world_boss_legendary', None) is None:
            cluster.step_all()
            time.sleep(0.15)
        wbl = getattr(daemon, 'world_boss_legendary', None)
        if wbl is None:
            raise RuntimeError('the world boss legendary loop did not start')
        fired, real_tick = [], wbl.tick

        def tick_seen(*a, **kw):
            act = real_tick(*a, **kw)
            if act is not None:
                fired.append(dict(t=time.monotonic(), name=act.name, cost=act.cost, shape=act.shape,
                                  points_left=wbl.cadence.points))
            return act
        wbl.tick = tick_seen

        # The host's guest entry carries hp but no maxhp: each player's HP before the fight is their full HP.
        full_hp = {s['name']: int(((_entry(cluster, ZONE, s['name']) or {}).get('guest') or {}).get('hp') or 0)
                   for s in ROSTER}
        evidence['hp_before'] = full_hp
        hp_after_hit = {}
        start = time.monotonic()
        end = start + fp_mod.LEGENDARY_CYCLE_SEC * CYCLES + 6.0
        while time.monotonic() < end:
            cluster.step_all()
            for spec in ROSTER:
                g = (_entry(cluster, ZONE, spec['name']) or {}).get('guest') or {}
                if not g.get('id'):
                    continue
                hit_now = any(spec['name'] in o['hit'] or str(g['id']) in [str(h) for h in o['hit']]
                              for o in ops if o['op'] == 'aoe_resolve')
                if hit_now and spec['name'] not in hp_after_hit:
                    hp_after_hit[spec['name']] = dict(hp=int(g.get('hp') or 0), before=full_hp[spec['name']])
                if 0 < int(g.get('hp') or 0) < full_hp[spec['name']] * 0.5:
                    try:
                        real_op('sethp', int(g['id']), full_hp[spec['name']])   # keep both standing through the run
                    except RuntimeError:
                        pass
            time.sleep(0.15)

        first = fired[0]['t'] if fired else start
        cycles: dict[int, list] = {}
        for f in fired:
            cycles.setdefault(int((f['t'] - first + 0.2) // fp_mod.LEGENDARY_CYCLE_SEC), []).append(f)
        evidence['actions'] = [dict(f, t=round(f['t'] - first, 2)) for f in fired]
        evidence['per_cycle'] = {k: [f['name'] for f in v] for k, v in cycles.items()}
        check(f'The zakkeg starts legendary actions on the cadence ({len(fired)} in {CYCLES} cycles)',
              len(fired) >= CYCLES, evidence['actions'])
        check('With 2 players, at most 2 actions a cycle and never more than 3 points',
              cycles and all(len(v) <= 2 and sum(f['cost'] for f in v) <= fp_mod.LEGENDARY_MAX_POINTS
                             for v in cycles.values()), evidence['per_cycle'])
        marks = [o for o in ops if o['op'] == 'telegraph']
        resolves = [o for o in ops if o['op'] == 'aoe_resolve']
        evidence['marks'] = len(marks)
        evidence['resolves'] = [dict(args=o['args'], hit=o['hit']) for o in resolves]
        check('Each action is marked on the ground, then resolved by the engine',
              len(marks) >= len(fired) and len(resolves) >= len(fired) - 1,
              dict(marks=len(marks), resolves=len(resolves), actions=len(fired)))
        evidence['hit'] = hp_after_hit
        check('A player standing in a marked area is hit and loses health',
              any(0 < v['hp'] < v['before'] for v in hp_after_hit.values()), hp_after_hit)
        frame = mmo_h._capture_png(ROSTER[0]['ch'], ROSTER[0]['dir'], 'raid3_world_boss', run / frame_name)
        evidence['frame'] = {k: frame.get(k) for k in ('width', 'height', 'bytes', 'mean_rgb')}
        check('A frame of the fight was captured', int(frame.get('bytes') or 0) > 25000 and
              max(frame.get('mean_rgb') or [0]) > 12, evidence['frame'])
        lines = [s for s in said if 'Get clear of the marked ground' in s]
        legendary = [a for a in admin if a.startswith('[LEGENDARY]')]
        evidence['said'] = lines[:6]
        evidence['admin'] = legendary[:6]
        check('Players hear plain lines; admins get the [LEGENDARY] lines with cost and points left',
              lines and not [s for s in lines if s.startswith('[')] and legendary
              and all('pts left)' in a for a in legendary), dict(said=lines[:4], admin=legendary[:4]))
    finally:
        for ch in channels:
            try:
                ch.cmd('quit')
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
    out = dict(spec='RAID-3 (#205) Phase 2', boss=f'{BOSS} (Dxun world boss)', date=stamp[:8],
               tool='tools/raid3_world_boss_hidden_check.py', run=stamp, zone=f'{ZONE} ({MODULE}, combined)',
               passed=passed, failed=len(checks) - passed, checks=checks, evidence=evidence, frames=[frame_name])
    Path(args.out).write_text(json.dumps(out, indent=2, ensure_ascii=False, default=str) + '\n', encoding='utf-8')
    print('SUMMARY', passed, 'of', len(checks), flush=True)
    return 0 if checks and passed == len(checks) else 1


if __name__ == '__main__':
    sys.exit(main())
