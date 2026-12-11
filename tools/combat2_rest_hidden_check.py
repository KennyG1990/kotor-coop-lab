"""COMBAT-2 slice 2 hidden-game check: reactions, the rest signal and charge pools on a live host.

Two hidden clients, Alice (soldier) and Bob (scoundrel), in Taris Upper City on a dedicated host:

  reaction        Alice spends her reaction; a second one inside the 3 s round is refused; after it she is ready
  chain           a reaction set off by a reaction is refused and spends nothing
  pools           a short-rest pool and a long-rest pool, both emptied; an empty pool refuses
  combat resets   ~45 quiet seconds count toward a short rest; a duel with Bob starts the count again
  short rest      120 quiet seconds after the duel refill the short-rest pool, not the long-rest pool
  long rest       the game's own rest (coopsandbox rest) refills every pool

  python tools/combat2_rest_hidden_check.py --lab <main checkout with play/fork and test-install> --out <file.json>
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
    run = ROOT / 'local' / 'player2-engine-runs' / f'{stamp}-combat2-rest'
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
            server_name='COMBAT-2 rest check', port=port, max_players=4, zone_id='tar_m02aa', bot_count=0,
            authoritative_vault=True, shard_port_span=14, single_port_mux=False,
        ).clean()
        cluster = sbx_clu.SandboxClusterCoordinator(lab, run / 'cluster-state', cfg, seed=2186, loopback_only=True,
                                                    isolated_runtime=True, game_dir=iso)
        gw = cluster.boot_gateway()
        daemon, host = gw['daemon'], gw['host']
        specs = [dict(name='Alice', tag='c1', cls='soldier', gender='female'),
                 dict(name='Bob', tag='c2', cls='scoundrel', gender='male')]
        for s in specs:
            cdir = run / s['tag']
            s['dir'] = cdir
            eng_mod.copy_runtime(eset['join'], cdir)
            _p, ch = mmo_h._launch_client_with_retry(cdir, iso, s['name'], f'127.0.0.1:{port}', [],
                                                     run / f"{s['tag']}_{s['name']}", cluster, procs, logs, channels)
            s['ch'] = ch
            eng_mod.wait_for(ch.state, lambda st: st.get('state') == 'joined', timeout=30)
            if not (ch.state().get('guest') or {}).get('sent'):
                prof = ProfileStore(run / f"profile_{s['tag']}.json")
                prio = list(prof.snapshot()['build']['skill_priority'])
                prof.configure({'name': s['name'], 'build': {'class_name': s['cls'], 'gender': s['gender'],
                                                             'skill_priority': prio}})
                eng_mod.create_guest(ch, prof.snapshot())
            eng_mod.wait_for(lambda c=ch: mmo_h._client_ready(c, 'tar_m02aa'), lambda ok: ok, timeout=45)
            mmo_h._pump_cluster(cluster, 0.7)
        c1 = specs[0]['ch']

        clients = (host.state('netstatus') or {}).get('clients')
        alice = daemon._find_guest_by_name(clients, 'Alice')
        apos = (alice.get('guest') or {}).get('position') or [0.0, 0.0, 0.0]
        daemon._move_guest('Bob', (apos[0] + 2.2, apos[1], apos[2]))
        mmo_h._pump_cluster(cluster, 0.6)
        clients = (host.state('netstatus') or {}).get('clients')
        alice_id = int((daemon._find_guest_by_name(clients, 'Alice').get('guest') or {})['id'])
        bob_id = int((daemon._find_guest_by_name(clients, 'Bob').get('guest') or {})['id'])

        def pool(state, name):
            return next((p for p in (state.get('pools') or []) if p.get('id') == name), {})

        # 1. Reactions: one per 3 s round; a reaction set off by a reaction is refused and spends nothing.
        chain = daemon._sandbox_op('reaction', alice_id, 'use', 'chain') or {}
        first = daemon._sandbox_op('reaction', alice_id, 'use') or {}
        second = daemon._sandbox_op('reaction', alice_id, 'use') or {}
        mmo_h._pump_cluster(cluster, 3.4)
        later = daemon._sandbox_op('reaction', alice_id) or {}
        evidence['reaction'] = dict(chain=chain, first=first, second=second, after_3s=later)
        check('A reaction set off by a reaction is refused and spends nothing',
              chain.get('used') is False and chain.get('ready') is True, chain)
        check('One reaction per 3 s round: the second inside the round is refused, and she is ready after it',
              first.get('used') is True and second.get('used') is False and later.get('ready') is True,
              evidence['reaction'])

        # 2. Pools, emptied; an empty pool refuses and spends nothing.
        daemon._sandbox_op('charge_pool', alice_id, 'set', 'superiority', 4, 'short')
        daemon._sandbox_op('charge_pool', alice_id, 'set', 'luck', 3, 'long')
        daemon._sandbox_op('charge_pool', alice_id, 'spend', 'superiority', 4)
        daemon._sandbox_op('charge_pool', alice_id, 'spend', 'luck', 3)
        empty = daemon._sandbox_op('charge_pool', alice_id, 'spend', 'superiority') or {}
        evidence['pools_empty'] = empty
        check('Both pools emptied; an empty pool refuses and spends nothing',
              empty.get('spent') is False and pool(empty, 'superiority').get('current') == 0
              and pool(empty, 'luck').get('current') == 0, empty)

        # 3. Quiet seconds count; a duel starts the count again.
        mmo_h._pump_cluster(cluster, 45.0)
        quiet = daemon._sandbox_op('charge_pool', alice_id) or {}
        for gid in (alice_id, bob_id):
            daemon._sandbox_op('min_one_hp', gid, 1)
        host.cmd(f'coopduel start {alice_id} {bob_id}')
        mmo_h._pump_cluster(cluster, 0.4)
        c1.cmd(f'coopattack {bob_id}')
        fought, deadline = {}, time.monotonic() + 20.0
        while time.monotonic() < deadline:
            mmo_h._pump_cluster(cluster, 0.5)
            fought = daemon._sandbox_op('charge_pool', alice_id) or {}
            if fought.get('in_combat') and float(fought.get('short_rest_seconds') or 0) < 2.0:
                break
        host.cmd('coopduel end')
        evidence['combat_resets'] = dict(after_45_quiet_s=quiet, in_duel=fought)
        check('Quiet seconds count toward a short rest, and a duel starts the count again',
              float(quiet.get('short_rest_seconds') or 0) >= 40.0 and quiet.get('short_rests') == 0
              and fought.get('in_combat') is True and fought.get('short_rest_seconds') is not None
              and float(fought['short_rest_seconds']) < 2.0,
              evidence['combat_resets'])

        # 4. 120 quiet seconds after the duel: a short rest refills the short-rest pool only.
        rested, calm_at, deadline = {}, None, time.monotonic() + 220.0
        while time.monotonic() < deadline:
            mmo_h._pump_cluster(cluster, 2.0)
            rested = daemon._sandbox_op('charge_pool', alice_id) or {}
            if calm_at is None and not rested.get('in_combat'):
                calm_at = time.monotonic()
            if int(rested.get('short_rests') or 0) >= 1:
                break
        took = round(time.monotonic() - calm_at, 1) if calm_at else None
        evidence['short_rest'] = dict(state=rested, seconds_after_combat_ended=took)
        check('120 quiet seconds are a short rest: the short-rest pool refills, the long-rest pool does not',
              rested.get('short_rests') == 1 and pool(rested, 'superiority').get('current') == 4
              and pool(rested, 'luck').get('current') == 0 and took is not None and took >= 110.0,
              evidence['short_rest'])
        evidence['frame'] = mmo_h._capture_png(c1, specs[0]['dir'], 'combat2_rested', run / 'combat2-rested.png')

        # 5. The game's own rest is the long rest: every pool refills.
        long_rest = daemon._sandbox_op('rest', alice_id) or {}
        evidence['long_rest'] = long_rest
        check('The game\'s own rest is the long rest: every pool refills',
              long_rest.get('rested') is True and long_rest.get('long_rests') == 1
              and pool(long_rest, 'luck').get('current') == 3, long_rest)
        frame = evidence['frame']
        check('A frame of the rested player was captured',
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
    out = dict(spec='COMBAT-2 (#185)', slice=2, date=stamp[:8], tool='tools/combat2_rest_hidden_check.py', run=stamp,
               zone='tar_m02aa', passed=passed, failed=len(checks) - passed, checks=checks,
               evidence={k: v for k, v in evidence.items() if k != 'frame'},
               frame='combat2-rested.png' if (evidence.get('frame') or {}).get('bytes') else None)
    Path(args.out).write_text(json.dumps(out, indent=2, ensure_ascii=False) + '\n', encoding='utf-8')
    print('SUMMARY', passed, 'of', len(checks), flush=True)
    return 0 if checks and passed == len(checks) else 1


if __name__ == '__main__':
    raise SystemExit(main())
