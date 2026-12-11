"""GUIDE-4 (#269) hidden-game check: a city under invasion sounds its alarm.

A hidden dedicated host runs Taris Upper City (tar_m02aa) under the real SandboxServerDaemon. Two hidden clients join,
Near and Far. Then:

  1  An invasion starts for real (`GalaxyEventManager.start_event`), which posts its news. Near stands by the raiders'
     landing; Far stands 40 m from Near. The world-cue tick shakes Near's camera and sounds the city's alarm
     (`mgs_alarm`) at Near's feet, as loud as Near's distance from the raiders says. The host names who heard it,
     and Near's own game logs the cue (`soundcues`).
  2  Far, 40 m from Near, is outside that alarm's reach: Far's game logs nothing for it.
  3  Once the invasion is over, the same tick sounds no alarm.

Sound cannot be captured in a frame, so the evidence is each guest's own sound-cue log and the host's answer.

  python tools/guide4_siren_hidden_check.py --lab <main checkout with play/fork and test-install> --out <file.json>
"""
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

import mmo_systematic_overhaul_harness as mmo_h  # noqa: E402
from kotor_player2 import engine as eng_mod, sandbox_cluster as sbx_clu, sandbox_server as sbx_srv  # noqa: E402
from kotor_player2 import world_news as news_mod  # noqa: E402
from kotor_player2.profile import ProfileStore  # noqa: E402

ZONE = 'tar_m02aa'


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
    run = ROOT / 'local' / 'player2-engine-runs' / f'{stamp}-guide4-siren'
    (run / 'cluster-state').mkdir(parents=True, exist_ok=True)
    checks, evidence = [], {}

    def check(name, passed, detail=None):
        checks.append(dict(name=name, passed=bool(passed), detail=detail))
        print(f"[{'PASS' if passed else 'FAIL'}] {name}: {json.dumps(detail, ensure_ascii=False, default=str)[:600]}",
              flush=True)

    procs, logs, channels, cluster = [], [], [], None
    roster = [dict(name='Near'), dict(name='Far')]
    try:
        eset = eng_mod.engine_set(lab)
        iso = mmo_h._build_isolated_game_dir(lab / 'test-install', run / 'isolated-game')
        port = eng_mod.available_port(socket.SOCK_DGRAM)
        while 27000 <= port <= 27045:
            port = eng_mod.available_port(socket.SOCK_DGRAM)
        cfg = sbx_srv.SandboxServerConfig(
            server_name='GUIDE-4 siren check', port=port, max_players=4, zone_id=ZONE, bot_count=0,
            authoritative_vault=True, shard_port_span=14, single_port_mux=False, galaxy_mode='combined',
        ).clean()
        cluster = sbx_clu.SandboxClusterCoordinator(lab, run / 'cluster-state', cfg, seed=2692, loopback_only=True,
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

        def heard_in_game(spec):
            try:
                rows = spec['ch'].state('soundcues')
            except (RuntimeError, ValueError):
                return []
            return [r for r in rows if r.get('category') == 'world' and r.get('resref') == news_mod.SIREN_SOUND]

        # 1  Raiders land in the city: a real invasion, which posts its news.
        ok, msg = daemon.event_mgr.start_event(daemon, reason='siren check', force_zone=True)
        ev = daemon.event_mgr.active_event or {}
        anchor = [float(v) for v in (ev.get('anchor') or (0.0, 0.0, 0.0))[:3]]
        news = [i for i in daemon._news().felt_in(ZONE, daemon._news_clock()) if news_mod.is_invasion(i)]
        evidence['invasion'] = dict(started=ok, admin_line=msg, anchor=anchor, news=[dict(id=i.get('id'),
                                    phase=i.get('phase'), what=i.get('what'), pos=i.get('pos')) for i in news])
        check('A real invasion starts and is news in the city', ok and news and news[0].get('phase') == 'fighting',
              evidence['invasion'])

        # Near stands by the landing; Far 40 m from Near.
        daemon._move_guest('Near', (anchor[0] + 6.0, anchor[1], anchor[2]))
        mmo_h._pump_cluster(cluster, 1.5)
        near = guest('Near').get('position') or anchor
        daemon._move_guest('Far', (float(near[0]) + 40.0, float(near[1]), float(near[2])))
        mmo_h._pump_cluster(cluster, 1.5)
        near = guest('Near').get('position') or near
        d_near = math.hypot(float(near[0]) - anchor[0], float(near[1]) - anchor[1])
        expect = news_mod.tremor_for(news[0], ZONE, near) if news else ''
        before = {s['name']: len(heard_in_game(s)) for s in roster}

        daemon._next_tremor_at = {'Far': time.monotonic() + 3600.0}   # only Near feels this tremor
        only_near = [c for c in clients() if ((c.get('guest') or {}).get('name') or c.get('name')) == 'Near']
        daemon._tick_world_cues(time.monotonic(), only_near)
        mmo_h._pump_cluster(cluster, 2.5)
        after = {s['name']: heard_in_game(s) for s in roster}
        siren = next((s for s in sounds if 'res' in s and s['args'][1] == news_mod.SIREN_SOUND), {})
        evidence['tick'] = dict(near_from_raiders_m=round(d_near, 1), expected_strength=expect,
                                sounds=list(sounds), cues=[c for c in cues if c.get('kind') in ('tremor', 'siren')],
                                near_cues=after['Near'][-3:], far_cues=after['Far'][-3:], before=before)
        check('Near, by the raiders, feels the fighting and hears the alarm at its feet, as loud as the distance says',
              expect in ('heavy', 'light')
              and any(c.get('kind') == 'tremor' and c.get('player') == 'Near' for c in cues)
              and any(c.get('kind') == 'siren' and c.get('player') == 'Near' for c in cues)
              and (siren.get('res') or {}).get('heard') == ['Near']
              and siren['args'][-1] == str(news_mod.SIREN_LOUDNESS.get(expect)), evidence['tick'])
        check("Near's own game played the alarm (its sound-cue log)", len(after['Near']) > before['Near'],
              dict(before=before['Near'], after=len(after['Near']), cues=after['Near'][-2:]))
        check('Far, 40 m from Near, did not hear that alarm', len(after['Far']) == before['Far'],
              dict(before=before['Far'], after=len(after['Far'])))

        # 3  The invasion ends the way it does when its commander falls: its news turns 'over' and its raiders go.
        mgr = daemon.event_mgr
        mgr._news(daemon, ev, 'over', 'the commander fell and the raiders were driven off', '[EVENT] siren check: over')
        mgr.cleanup(daemon)
        mmo_h._pump_cluster(cluster, 1.0)
        n_before = len([s for s in sounds if s['args'][1] == news_mod.SIREN_SOUND])
        daemon._next_tremor_at = {}
        daemon._tick_world_cues(time.monotonic(), [c for c in clients()])
        mmo_h._pump_cluster(cluster, 3.0)
        n_after = len([s for s in sounds if s['args'][1] == news_mod.SIREN_SOUND])
        left = [dict(id=i.get('id'), phase=i.get('phase')) for i in daemon._news().felt_in(ZONE, daemon._news_clock())
                if news_mod.is_invasion(i)]
        check('Once the invasion is over, no alarm sounds for anyone', n_after == n_before,
              dict(before=n_before, after=n_after, news_left=left))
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
    out = dict(spec='GUIDE-4 sound op (#269): the invasion alarm', date=stamp[:8],
               tool='tools/guide4_siren_hidden_check.py', run=stamp, zone=ZONE, passed=passed,
               failed=len(checks) - passed, checks=checks, evidence=evidence)
    Path(args.out).write_text(json.dumps(out, indent=2, ensure_ascii=False, default=str) + '\n', encoding='utf-8')
    print('SUMMARY', passed, 'of', len(checks), flush=True)
    return 0 if checks and passed == len(checks) else 1


if __name__ == '__main__':
    raise SystemExit(main())
