"""COMBAT-2 slice 3 hidden-game check: spent charge pools stay spent across a reconnect.

One hidden client, Alice (soldier), in Taris Upper City on a dedicated host with the authoritative vault:

  before    she gets a short-rest pool (superiority 4) and a long-rest pool (luck 3) and spends 3 and 3
  leave     her client quits; the host drops her
  return    the same client folder joins again; the host restores her from its record
  after     superiority is still 1 of 4 and luck 0 of 3: leaving and coming back refilled nothing

  python tools/combat2_pools_reconnect_hidden_check.py --lab <main checkout with play/fork and test-install> --out <file.json>
"""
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

import mmo_systematic_overhaul_harness as mmo_h  # noqa: E402
from kotor_player2 import engine as eng_mod, sandbox_cluster as sbx_clu, sandbox_server as sbx_srv  # noqa: E402
from kotor_player2.profile import ProfileStore  # noqa: E402

HERO = 'Alice'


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
    run = ROOT / 'local' / 'player2-engine-runs' / f'{stamp}-combat2-pools-reconnect'
    (run / 'cluster-state').mkdir(parents=True, exist_ok=True)
    checks, evidence = [], {}

    def check(name, passed, detail=None):
        checks.append(dict(name=name, passed=bool(passed), detail=detail))
        print(f"[{'PASS' if passed else 'FAIL'}] {name}: {json.dumps(detail, ensure_ascii=False)[:300]}", flush=True)

    procs, logs, channels, cluster = [], [], [], None
    try:
        eset = eng_mod.engine_set(lab)
        iso = mmo_h._build_isolated_game_dir(lab / 'test-install', run / 'isolated-game')
        port = eng_mod.available_port(socket.SOCK_DGRAM)
        while 27000 <= port <= 27045:
            port = eng_mod.available_port(socket.SOCK_DGRAM)
        cfg = sbx_srv.SandboxServerConfig(
            server_name='COMBAT-2 pools reconnect check', port=port, max_players=4, zone_id='tar_m02aa', bot_count=0,
            authoritative_vault=True, shard_port_span=14, single_port_mux=False,
        ).clean()
        cluster = sbx_clu.SandboxClusterCoordinator(lab, run / 'cluster-state', cfg, seed=2187, loopback_only=True,
                                                    isolated_runtime=True, game_dir=iso)
        gw = cluster.boot_gateway()
        daemon, host = gw['daemon'], gw['host']
        cdir = run / 'c1'
        eng_mod.copy_runtime(eset['join'], cdir)

        def join(attempt):
            _p, ch = mmo_h._launch_client_with_retry(cdir, iso, HERO, f'127.0.0.1:{port}', [],
                                                     run / f'c1_{HERO}_{attempt}', cluster, procs, logs, channels)
            eng_mod.wait_for(ch.state, lambda st: st.get('state') == 'joined', timeout=30)
            if not (ch.state().get('guest') or {}).get('sent'):
                prof = ProfileStore(run / 'profile_c1.json')
                prio = list(prof.snapshot()['build']['skill_priority'])
                prof.configure({'name': HERO, 'build': {'class_name': 'soldier', 'gender': 'female',
                                                        'skill_priority': prio}})
                eng_mod.create_guest(ch, prof.snapshot())
            eng_mod.wait_for(lambda: mmo_h._client_ready(ch, 'tar_m02aa'), lambda ok: ok, timeout=45)
            mmo_h._pump_cluster(cluster, 1.0)
            return ch

        def guest_id():
            g = daemon._find_guest_by_name((host.state('netstatus') or {}).get('clients'), HERO) or {}
            gid = (g.get('guest') or {}).get('id')
            return int(gid) if gid else None

        def pool(state, name):
            return next((p for p in (state.get('pools') or []) if p.get('id') == name), {})

        ch = join(1)
        first_id = guest_id()
        daemon._sandbox_op('charge_pool', first_id, 'set', 'superiority', 4, 'short')
        daemon._sandbox_op('charge_pool', first_id, 'set', 'luck', 3, 'long', 2)
        daemon._sandbox_op('charge_pool', first_id, 'spend', 'superiority', 3)
        before = daemon._sandbox_op('charge_pool', first_id, 'spend', 'luck', 3) or {}
        evidence['before'] = dict(guest_id=first_id, state=before)
        check('Before leaving: superiority 1 of 4, luck 0 of 3',
              pool(before, 'superiority').get('current') == 1 and pool(before, 'luck').get('current') == 0, before)

        # Leave: the client quits and the host drops her.
        try:
            ch.cmd('quit')
            ch.close()
        except Exception:
            pass
        gone, deadline = False, time.monotonic() + 30.0
        while time.monotonic() < deadline:
            mmo_h._pump_cluster(cluster, 0.5)
            if guest_id() is None:
                gone = True
                break
        evidence['left'] = gone
        check('Her client quit and the host dropped her', gone, gone)

        # Return: the same client folder joins again.
        ch = join(2)
        second_id = guest_id()
        after = daemon._sandbox_op('charge_pool', second_id) or {}
        evidence['after'] = dict(guest_id=second_id, state=after)
        check('After rejoining, the pools are as she left them: nothing refilled',
              second_id is not None and pool(after, 'superiority').get('current') == 1
              and pool(after, 'superiority').get('refill') == 'short' and pool(after, 'luck').get('current') == 0
              and pool(after, 'luck').get('amount') == 2, evidence['after'])
        evidence['frame'] = mmo_h._capture_png(ch, cdir, 'combat2_rejoined', run / 'combat2-rejoined.png')
        frame = evidence['frame']
        check('A frame of the rejoined player was captured',
              int(frame.get('bytes') or 0) > 25000 and max(frame.get('mean_rgb') or [0]) > 12, frame)
    finally:
        for c in channels:
            try:
                c.cmd('quit')
                c.close()
            except Exception:
                pass
        if cluster is not None:
            try:
                cluster.shutdown()
            except Exception:
                pass
        for p in procs:
            try:
                if p.poll() is None:
                    p.terminate()
            except Exception:
                pass
        for f in logs:
            try:
                f.close()
            except Exception:
                pass
    passed = sum(c['passed'] for c in checks)
    out = dict(spec='COMBAT-2 (#185)', slice=3, date=stamp[:8], tool='tools/combat2_pools_reconnect_hidden_check.py',
               run=stamp, zone='tar_m02aa', passed=passed, failed=len(checks) - passed, checks=checks,
               evidence={k: v for k, v in evidence.items() if k != 'frame'},
               frame='combat2-rejoined.png' if (evidence.get('frame') or {}).get('bytes') else None)
    Path(args.out).write_text(json.dumps(out, indent=2, ensure_ascii=False) + '\n', encoding='utf-8')
    print('SUMMARY', passed, 'of', len(checks), flush=True)
    return 0 if checks and passed == len(checks) else 1


if __name__ == '__main__':
    raise SystemExit(main())
