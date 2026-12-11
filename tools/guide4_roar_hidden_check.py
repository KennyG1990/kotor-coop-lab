"""GUIDE-4 (#269) hidden-game check: the krayt's stirring is heard, not only felt.

A hidden dedicated host runs the Dune Sea (tat_m18aa) under the real SandboxServerDaemon. Two hidden clients join,
Near and Far, 40 m apart. Then:

  1  The krayt's stirring is news. The world-cue tick shakes Near's camera and plays the krayt's roar at Near's feet
     (`coopsandbox sound`). The host names who heard it, and Near's own game logs the cue (`soundcues`).
  2  Far, 40 m off, is outside that roar's reach: Far's game logs nothing for it.
  3  A sound the game does not have, and a bad reach, are refused.

Sound cannot be captured in a frame, so the evidence is each guest's own sound-cue log and the host's answer.

  python tools/guide4_roar_hidden_check.py --lab <main checkout with play/fork and test-install> --out <file.json>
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
from kotor_player2 import world_news as news_mod  # noqa: E402
from kotor_player2.profile import ProfileStore  # noqa: E402

ZONE = 'tat_m18aa'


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
    run = ROOT / 'local' / 'player2-engine-runs' / f'{stamp}-guide4-roar'
    (run / 'cluster-state').mkdir(parents=True, exist_ok=True)
    checks, evidence = [], {}

    def check(name, passed, detail=None):
        checks.append(dict(name=name, passed=bool(passed), detail=detail))
        print(f"[{'PASS' if passed else 'FAIL'}] {name}: {json.dumps(detail, ensure_ascii=False)[:500]}", flush=True)

    procs, logs, channels, cluster = [], [], [], None
    roster = [dict(name='Near'), dict(name='Far')]
    try:
        eset = eng_mod.engine_set(lab)
        iso = mmo_h._build_isolated_game_dir(lab / 'test-install', run / 'isolated-game')
        port = eng_mod.available_port(socket.SOCK_DGRAM)
        while 27000 <= port <= 27045:
            port = eng_mod.available_port(socket.SOCK_DGRAM)
        cfg = sbx_srv.SandboxServerConfig(
            server_name='GUIDE-4 roar check', port=port, max_players=4, zone_id=ZONE, bot_count=0,
            authoritative_vault=True, shard_port_span=14, single_port_mux=False, galaxy_mode='combined',
            krayt_hunt_interval_sec=14400,
        ).clean()
        cluster = sbx_clu.SandboxClusterCoordinator(lab, run / 'cluster-state', cfg, seed=2691, loopback_only=True,
                                                    isolated_runtime=True, game_dir=iso)
        gw = cluster.boot_gateway()
        daemon, host = gw['daemon'], gw['host']
        sounds, cues = [], []
        real_op = daemon._sandbox_op

        def logged_op(*op_args):
            try:
                res = real_op(*op_args)
            except RuntimeError as error:
                if op_args and op_args[0] == 'sound':
                    sounds.append(dict(args=[str(a) for a in op_args], error=str(error)))
                raise
            if op_args and op_args[0] == 'sound':
                sounds.append(dict(args=[str(a) for a in op_args], res=res))
            return res
        daemon._sandbox_op = logged_op
        real_cue_log = daemon._cue_log

        def logged_cue(**row):
            cues.append(dict(row))
            return real_cue_log(**row)
        daemon._cue_log = logged_cue

        for idx, spec in enumerate(roster, 1):
            cdir = run / f'c{idx}'
            eng_mod.copy_runtime(eset['join'], cdir)
            _p, ch = mmo_h._launch_client_with_retry(cdir, iso, spec['name'], f'127.0.0.1:{port}', [],
                                                     run / f"c{idx}_{spec['name']}", cluster, procs, logs, channels)
            spec['ch'], spec['dir'] = ch, cdir
            eng_mod.wait_for(ch.state, lambda st: st.get('state') == 'joined', timeout=30)
            if not (ch.state().get('guest') or {}).get('sent'):
                prof = ProfileStore(run / f"profile_{spec['name']}.json")
                prio = list(prof.snapshot()['build']['skill_priority'])
                prof.configure({'name': spec['name'],
                                'build': {'class_name': 'scout', 'gender': 'male', 'skill_priority': prio}})
                eng_mod.create_guest(ch, prof.snapshot())
        for spec in roster:
            eng_mod.wait_for(lambda c=spec['ch']: mmo_h._client_ready(c, ZONE), lambda ok: ok, timeout=90)
        mmo_h._pump_cluster(cluster, 2.0)

        def clients():
            return (host.state('netstatus') or {}).get('clients') or []

        def guest(name):
            return (daemon._find_guest_by_name(clients(), name) or {}).get('guest') or {}

        # Near and Far stand 40 m apart.
        near = guest('Near').get('position') or [0.0, 0.0, 0.0]
        daemon._move_guest('Far', (float(near[0]) + 40.0, float(near[1]), float(near[2])))
        mmo_h._pump_cluster(cluster, 2.0)

        def heard_in_game(spec):
            try:
                rows = spec['ch'].state('soundcues')
            except (RuntimeError, ValueError):
                return []
            return [r for r in rows if r.get('category') == 'world' and r.get('resref') == news_mod.ROAR_SOUND]

        before = {s['name']: len(heard_in_game(s)) for s in roster}

        # 1  The krayt stirs: the world-cue tick plays its roar at Near's feet (Far is ticked on its own later).
        item = news_mod.make_item('krayt', ZONE, phase='stirring', now=daemon._news_clock(), key='krayt:roarcheck',
                                  name='the Elder Krayt Matriarch',
                                  what='something enormous is moving deep under the Dune Sea')
        daemon._news().post(item)
        daemon._next_tremor_at = {'Far': time.monotonic() + 3600.0}   # only Near feels this tremor
        only_near = [c for c in clients() if ((c.get('guest') or {}).get('name') or c.get('name')) == 'Near']
        daemon._tick_world_cues(time.monotonic(), only_near)
        mmo_h._pump_cluster(cluster, 2.5)
        after = {s['name']: heard_in_game(s) for s in roster}
        evidence['tick'] = dict(sounds=list(sounds), cues=[c for c in cues if c.get('kind') in ('tremor', 'roar')],
                                near_cues=after['Near'][-3:], far_cues=after['Far'][-3:], before=before)
        roar = next((s for s in sounds if 'res' in s), {})
        check('the stirring krayt shakes Near and plays its roar at Near\'s feet; the host names Near as hearing it',
              any(c.get('kind') == 'tremor' and c.get('player') == 'Near' for c in cues)
              and any(c.get('kind') == 'roar' and c.get('player') == 'Near' for c in cues)
              and (roar.get('res') or {}).get('heard') == ['Near'], evidence['tick'])
        check('Near\'s own game played the roar (its sound-cue log)', len(after['Near']) > before['Near'],
              dict(before=before['Near'], after=len(after['Near']), cues=after['Near'][-2:]))
        check('Far, 40 m off, did not hear that roar', len(after['Far']) == before['Far'],
              dict(before=before['Far'], after=len(after['Far'])))

        # 3  Refusals.
        refusals = {}
        for label, op_args in (('unknown sound', ('sound', 'no_such_sound', '0', '0', '0', '10')),
                               ('negative reach', ('sound', news_mod.ROAR_SOUND, '0', '0', '0', '-5'))):
            try:
                refusals[label] = dict(res=real_op(*op_args))
            except RuntimeError as error:
                refusals[label] = dict(error=str(error)[-120:])
        evidence['refusals'] = refusals
        check('an unknown sound and a negative reach are refused',
              all('error' in v for v in refusals.values())
              and 'unknown sound' in refusals['unknown sound']['error']
              and 'invalid arguments' in refusals['negative reach']['error'], refusals)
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
    out = dict(spec='GUIDE-4 sound op (#269)', date=stamp[:8], tool='tools/guide4_roar_hidden_check.py', run=stamp,
               zone=ZONE, passed=passed, failed=len(checks) - passed, checks=checks, evidence=evidence)
    Path(args.out).write_text(json.dumps(out, indent=2, ensure_ascii=False, default=str) + '\n', encoding='utf-8')
    print('SUMMARY', passed, 'of', len(checks), flush=True)
    return 0 if checks and passed == len(checks) else 1


if __name__ == '__main__':
    raise SystemExit(main())
