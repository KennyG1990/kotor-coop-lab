"""COMBAT-2 hidden-game check: advantage and disadvantage on attack rolls, shown with both dice in the combat log.

Two hidden clients (Alice, Bob) duel in Taris Upper City on a dedicated host. The host grants Alice advantage, then
disadvantage, then clears it (coopsandbox grant_edge, which does nothing unless called). Alice attacks Bob each time,
and both clients' combat channels must show the matching d20 text:

  advantage    "(d20 17 (adv 4/17) -> ..."   the higher die kept
  disadvantage "(d20 4 (dis 4/17) -> ..."    the lower die kept
  no edge      "(d20 13 -> ..."              one die, as before COMBAT-2

  python tools/combat2_edge_hidden_check.py --lab <main checkout with play/fork and test-install> --out <file.json>
"""
import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import socket
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'tools'))

import mmo_systematic_overhaul_harness as mmo_h  # noqa: E402
from kotor_player2 import engine as eng_mod, sandbox_cluster as sbx_clu, sandbox_server as sbx_srv  # noqa: E402
from kotor_player2.profile import ProfileStore  # noqa: E402

ROLL_RE = re.compile(r'\(d20 (\d+)(?: \((adv|dis) (\d+)/(\d+)\))? -> ')


def _chat(ch, cmd='status'):
    return ch.state(f'coopchatui {cmd}')


def _combat_rows(ch):
    return [str(r.get('text') or '') for r in (_chat(ch).get('visible') or ()) if r.get('channel') == 'combat']


def _wait_roll(cluster, ch, attacker, want, timeout=25.0):
    """First combat row from `attacker` whose d20 text has edge `want` ('adv', 'dis' or None)."""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        mmo_h._pump_cluster(cluster, 0.35)
        for text in _combat_rows(ch):
            if not re.search(rf'\b{re.escape(attacker)} (hits|misses|CRIT|deflected by|parried by) ', text):
                continue          # only the attacker's own swings, not swings at them
            m = ROLL_RE.search(text)
            if m and m.group(2) == want:
                return dict(text=text, kept=int(m.group(1)), edge=m.group(2),
                            dice=[int(m.group(3)), int(m.group(4))] if m.group(2) else None)
    return None


def _kept_rule_holds(row):
    if not row or not row['edge']:
        return bool(row)
    return row['kept'] == (max(row['dice']) if row['edge'] == 'adv' else min(row['dice']))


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
    run = ROOT / 'local' / 'player2-engine-runs' / f'{stamp}-combat2-edge'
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
            server_name='COMBAT-2 edge check', port=port, max_players=4, zone_id='tar_m02aa', bot_count=0,
            authoritative_vault=True, shard_port_span=14, single_port_mux=False,
        ).clean()
        cluster = sbx_clu.SandboxClusterCoordinator(lab, run / 'cluster-state', cfg, seed=2185, loopback_only=True,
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
        c1, c2 = specs[0]['ch'], specs[1]['ch']
        for c in (c1, c2):
            _chat(c, 'clear')
            _chat(c, 'filter all')
            _chat(c, 'hide 0')

        clients = (host.state('netstatus') or {}).get('clients')
        alice = daemon._find_guest_by_name(clients, 'Alice')
        apos = (alice.get('guest') or {}).get('position') or [0.0, 0.0, 0.0]
        daemon._move_guest('Bob', (apos[0] + 2.2, apos[1], apos[2]))
        mmo_h._pump_cluster(cluster, 0.6)
        clients = (host.state('netstatus') or {}).get('clients')
        alice_id = int((daemon._find_guest_by_name(clients, 'Alice').get('guest') or {})['id'])
        bob_id = int((daemon._find_guest_by_name(clients, 'Bob').get('guest') or {})['id'])
        # Keep the duel long enough for three rounds of attacks.
        for gid in (alice_id, bob_id):
            daemon._sandbox_op('min_one_hp', gid, 1)
        host.cmd(f'coopduel start {alice_id} {bob_id}')
        mmo_h._pump_cluster(cluster, 0.4)

        results = {}
        for label, edge in (('advantage', 'adv'), ('disadvantage', 'dis'), ('no edge', 'none')):
            daemon._sandbox_op('grant_edge', alice_id, 'attack', 'none', 0)
            grant = daemon._sandbox_op('grant_edge', alice_id, 'attack', edge, 60) if edge != 'none' else \
                daemon._sandbox_op('grant_edge', alice_id, 'attack', 'none', 0)
            for c in (c1, c2):
                _chat(c, 'clear')
            c1.cmd(f'coopattack {bob_id}')
            want = None if edge == 'none' else edge
            seen_a = _wait_roll(cluster, c1, 'Alice', want)
            seen_b = _wait_roll(cluster, c2, 'Alice', want, timeout=8.0)
            results[label] = dict(grant=grant, alice_log=seen_a, bob_log=seen_b)
            if label == 'advantage':
                evidence['frame'] = mmo_h._capture_png(c1, specs[0]['dir'], 'combat2_advantage',
                                                       run / 'combat2-advantage.png')
        host.cmd('coopduel end')
        evidence['results'] = results

        adv, dis, none = results['advantage'], results['disadvantage'], results['no edge']
        check('Advantage rolls two dice and keeps the higher, on both clients',
              (adv['grant'] or {}).get('edge') == 'adv' and _kept_rule_holds(adv['alice_log'])
              and adv['alice_log'] and adv['bob_log'] and adv['bob_log']['text'] == adv['alice_log']['text'], adv)
        check('Disadvantage rolls two dice and keeps the lower, on both clients',
              (dis['grant'] or {}).get('edge') == 'dis' and _kept_rule_holds(dis['alice_log'])
              and dis['alice_log'] and dis['bob_log'] and dis['bob_log']['text'] == dis['alice_log']['text'], dis)
        check('With no edge the log shows one die, as before',
              (none['grant'] or {}).get('edge') == 'none' and none['alice_log'] and none['alice_log']['edge'] is None,
              none)
        frame = evidence.get('frame') or {}
        check('A frame of the advantage exchange was captured',
              int(frame.get('bytes') or 0) > 25000 and max(frame.get('mean_rgb') or [0]) > 12, frame)
    finally:
        for ch in channels:
            try:
                ch.cmd('quit')
                ch.close()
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
    out = dict(spec='COMBAT-2 (#185)', date=stamp[:8], tool='tools/combat2_edge_hidden_check.py', run=stamp,
               zone='tar_m02aa', passed=passed, failed=len(checks) - passed, checks=checks,
               evidence={k: v for k, v in evidence.items() if k != 'frame'},
               frame='combat2-advantage.png' if (evidence.get('frame') or {}).get('bytes') else None)
    Path(args.out).write_text(json.dumps(out, indent=2, ensure_ascii=False) + '\n', encoding='utf-8')
    print('SUMMARY', passed, 'of', len(checks), flush=True)
    return 0 if checks and passed == len(checks) else 1


if __name__ == '__main__':
    raise SystemExit(main())
