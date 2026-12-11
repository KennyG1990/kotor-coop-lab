"""RAID-3 (#205) Phase 2 hidden-game check: a holodeck boss projection acts on the shared legendary cadence.

Two hidden level-20 clients on Taris (tar_m02aa, K1) start the Darth Malak projection bout at a practice terminal. Over
three 9 s cycles:

- with 2 participants, at most 2 actions start in a cycle and their costs never pass the 3-point pool;
- each action is marked on the ground by the engine;
- players hear plain lines; admins get the [LEGENDARY] lines with cost and points left (#268).

    python tools/raid3_holodeck_hidden_check.py --lab <main checkout with play/fork, test-install, games/k2> --out <file.json>
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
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

ZONE, PRESET = 'tar_m02aa', 'malak_proj'
ROSTER = (dict(name='Spar'), dict(name='Drill'))
CYCLES = 3


def _pump(cluster, seconds=1.0, step=0.16):
    end = time.monotonic() + float(seconds)
    while time.monotonic() < end:
        cluster.step_all()
        time.sleep(step)


def _clients(cluster):
    return list((cluster.shards[ZONE]['host'].state('netstatus') or {}).get('clients') or ())


def _entry(cluster, name):
    return next((c for c in _clients(cluster) if str((c.get('guest') or {}).get('name') or '') == name), None)


def _back_to_game(cluster, ch, tries=3):
    """A new character is offered the background menu once on arrival; leave it for later, as a player may."""
    seen = []
    for _ in range(tries):
        screen = str((ch.state() or {}).get('screen') or '')
        seen.append(screen)
        if screen in ('in_game', '4'):   # the client reports Game::Screen as a number: 4 InGame, 5 InGameMenu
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
    run = ROOT / 'local' / 'player2-engine-runs' / f'{stamp}-raid3-holodeck'
    (run / 'cluster-state').mkdir(parents=True, exist_ok=True)
    frame_name = 'raid3-holodeck-legendary.png'
    checks, evidence, said, admin, marks, fired = [], {}, [], [], [], []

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
            server_name='RAID-3 holodeck check', port=port, max_players=4, galaxy_mode='combined', zone_id=ZONE,
            bot_count=0, authoritative_vault=True, enforce_raid_level_gate=False, enforce_raid_attunement=False,
            shard_port_span=14, single_port_mux=False, boss_gear_checks=False,
        ).clean()
        cluster = sbx_clu.SandboxClusterCoordinator(lab, run / 'cluster-state', cfg, seed=2714, loopback_only=True,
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
            poc_h._wait_epoch_ready(cluster, ch, ZONE, 'k1', timeout=60.0)
            gw['host'].cmd(f"coopsandbox set_level {spec['name']} 20")
            _pump(cluster, 0.8)
        daemon = cluster.shards[ZONE]['daemon']
        mgr = daemon.holodeck_mgr
        anchor = (_entry(cluster, ROSTER[0]['name']) or {}).get('guest', {}).get('position') or (0.0, 0.0, 0.0)
        daemon._move_guest(ROSTER[1]['name'], (anchor[0] + 1.5, anchor[1], anchor[2]))
        _pump(cluster, 1.5)

        real_say, real_admin, real_op, real_emit = daemon._say, daemon._log_admin, daemon._sandbox_op, mgr._emit_telegraph

        def heard(text, *a, **kw):
            said.append(str(text))
            return real_say(text, *a, **kw)

        def admin_heard(text, *a, **kw):
            admin.append(str(text))
            return real_admin(text, *a, **kw)

        def op_seen(*a, **kw):
            res = real_op(*a, **kw)
            if a and a[0] == 'telegraph':
                marks.append(dict(t=time.monotonic(), args=[str(x) for x in a[1:6]]))
            return res

        def emit_seen(*a, **kw):
            tid = real_emit(*a, **kw)
            if int(kw.get('cost') or 0) > 0:
                fired.append(dict(t=time.monotonic(), name=kw.get('label'), cost=int(kw['cost']), shape=a[1] if len(a) > 1 else '',
                                  tid=tid))
            return tid
        daemon._say, daemon._log_admin, daemon._sandbox_op, mgr._emit_telegraph = heard, admin_heard, op_seen, emit_seen

        evidence['screens'] = {s['name']: _back_to_game(cluster, s['ch']) for s in ROSTER}
        starter = _entry(cluster, ROSTER[0]['name'])
        ok, msg = mgr.start_bout(daemon, ROSTER[0]['name'], starter, PRESET, clients=_clients(cluster), now=time.monotonic())
        # Only the starter's party is enrolled on its own; the second player joins at the terminal.
        joined = mgr.join_active(daemon, ROSTER[1]['name'], _entry(cluster, ROSTER[1]['name']), now=time.monotonic())
        evidence['join'] = [bool(joined[0]), str(joined[1])[:160]]
        sess = mgr.session or {}
        bosses = [m for m in (sess.get('mobs') or {}).values() if m.get('telegraph_kind')]
        evidence['start'] = dict(ok=ok, message=str(msg)[:200], participants=sorted((sess.get('participants') or {})),
                                 bosses=[dict(id=m.get('id'), name=m.get('name')) for m in bosses])
        evidence['start']['participants'] = sorted((sess.get('participants') or {}))
        check('The Malak projection bout starts, and the second player joins it',
              ok and bosses and len(sess.get('participants') or {}) == len(ROSTER), evidence['start'])

        start = time.monotonic()
        end = start + fp_mod.LEGENDARY_CYCLE_SEC * CYCLES + 4.0
        while time.monotonic() < end and mgr.session is not None:
            cluster.step_all()
            time.sleep(0.15)
        first = fired[0]['t'] if fired else start
        cycles: dict[int, list] = {}
        for f in fired:
            cycles.setdefault(int((f['t'] - first + 0.2) // fp_mod.LEGENDARY_CYCLE_SEC), []).append(f)
        evidence['actions'] = [dict(f, t=round(f['t'] - first, 2)) for f in fired]
        evidence['per_cycle'] = {k: [f['name'] for f in v] for k, v in cycles.items()}
        check(f'The projection starts legendary actions on the cadence ({len(fired)} in {CYCLES} cycles)',
              len(fired) >= CYCLES, evidence['actions'])
        check('With 2 participants, at most 2 actions a cycle and never more than 3 points',
              cycles and all(len(v) <= 2 and sum(f['cost'] for f in v) <= fp_mod.LEGENDARY_MAX_POINTS
                             for v in cycles.values()), evidence['per_cycle'])
        evidence['marks'] = len(marks)
        check('Each action is marked on the ground by the engine', len(marks) >= len(fired) > 0,
              dict(marks=len(marks), actions=len(fired)))
        frame = mmo_h._capture_png(ROSTER[0]['ch'], ROSTER[0]['dir'], 'raid3_holodeck', run / frame_name)
        evidence['frame'] = {k: frame.get(k) for k in ('width', 'height', 'bytes', 'mean_rgb')}
        check('A frame of the bout was captured', int(frame.get('bytes') or 0) > 25000 and
              max(frame.get('mean_rgb') or [0]) > 12, evidence['frame'])
        names = {f['name'] for f in fired}
        lines = [s for s in said if any(f' uses {n}' in s for n in names)]
        legendary = [a for a in admin if a.startswith('[LEGENDARY]')]
        evidence['said'], evidence['admin'] = lines[:6], legendary[:6]
        check('Players hear plain lines; admins get the [LEGENDARY] lines with cost and points left',
              lines and not [s for s in lines if s.startswith('[')] and len(legendary) >= len(fired)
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
    out = dict(spec='RAID-3 (#205) Phase 2', boss='Darth Malak projection (holodeck)', date=stamp[:8],
               tool='tools/raid3_holodeck_hidden_check.py', run=stamp, zone=f'{ZONE} (combined)',
               passed=passed, failed=len(checks) - passed, checks=checks, evidence=evidence, frames=[frame_name])
    Path(args.out).write_text(json.dumps(out, indent=2, ensure_ascii=False, default=str) + '\n', encoding='utf-8')
    print('SUMMARY', passed, 'of', len(checks), flush=True)
    return 0 if checks and passed == len(checks) else 1


if __name__ == '__main__':
    sys.exit(main())
