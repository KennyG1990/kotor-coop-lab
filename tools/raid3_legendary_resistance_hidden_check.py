"""RAID-3 (#205) Phase 2 hidden-game check: Legendary Resistance.

A hidden client reaches level 50 on Taris, goes to the Lower City (tar_m03aa: not a safe zone, so the host leaves
hostiles hostile there), learns Force Stun and casts it at a hostile thug that the host gave RAID-3's
3 Legendary Resistance charges (`flashpoint.grant_legendary_resistance`, tune_npc's legendary_resist). The thug's Will
save is far below a level-50 caster's DC, so its saves fail:

- the first three failures are resisted: the charges drop 3, 2, 1, 0, and the player's combat log says
  "<name> resists (legendary, n left)";
- the fourth stun lands (npc_status `debilitated`), with the charges at 0 and 3 used;
- a second thug without the argument is stunned at once, and spends nothing.

    python tools/raid3_legendary_resistance_hidden_check.py --lab <main checkout with play/fork, test-install, games/k2> --out <file.json>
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

HUB, ZONE, NAME = 'tar_m02aa', 'tar_m03aa', 'Stunner'
FORCE_STUN = 46
JEDI_CONSULAR = 4
TEMPLATE = 'g_thug01'


def _pump(cluster, seconds=1.0, step=0.16):
    end = time.monotonic() + float(seconds)
    while time.monotonic() < end:
        cluster.step_all()
        time.sleep(step)


def _entry(cluster, name, zone=None):
    net = cluster.shards[zone or ZONE]['host'].state('netstatus') or {}
    return next((c for c in net.get('clients') or () if str((c.get('guest') or {}).get('name') or '') == name), None)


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
    run = ROOT / 'local' / 'player2-engine-runs' / f'{stamp}-raid3-legendary-resistance'
    (run / 'cluster-state').mkdir(parents=True, exist_ok=True)
    frame_name = 'raid3-legendary-resistance.png'
    checks, evidence = [], {}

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
            server_name='RAID-3 legendary resistance check', port=port, max_players=2, galaxy_mode='combined',
            zone_id=HUB, bot_count=0, authoritative_vault=True, shard_port_span=14, single_port_mux=False,
        ).clean()
        cluster = sbx_clu.SandboxClusterCoordinator(lab, run / 'cluster-state', cfg, seed=2721, loopback_only=True,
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
            prof.configure({'name': NAME, 'build': {'class_name': 'soldier', 'gender': 'female', 'skill_priority': prio}})
            eng_mod.create_guest(ch, prof.snapshot())
        poc_h._wait_epoch_ready(cluster, ch, HUB, 'k1', timeout=60.0)
        # A Jedi Consular from level 8, so the caster has a Force pool (a soldier's is 0).
        for line in (f'coopsandbox set_level {NAME} 8', f'coopsandbox promote_class {NAME} {JEDI_CONSULAR}',
                     f'coopsandbox set_level {NAME} 50'):
            gw['host'].cmd(line)
            _pump(cluster, 0.6)
        _pump(cluster, 1.0)
        hub = cluster.shards[HUB]['daemon']
        hub._travel_to_zone(NAME, ZONE, guest_entry=_entry(cluster, NAME, HUB), bypass_cross_planet_check=True)
        poc_h._wait_epoch_ready(cluster, ch, ZONE, 'k1', timeout=90.0)
        _pump(cluster, 2.0)
        daemon = cluster.shards[ZONE]['daemon']
        for cmd in ('clear', 'filter all', 'hide 0'):
            try:
                ch.state(f'coopchatui {cmd}')
            except Exception:
                pass

        g = (_entry(cluster, NAME) or {}).get('guest') or {}
        gid = int(g.get('id') or 0)
        gpos = [float(v) for v in (g.get('position') or (0.0, 0.0, 0.0))]
        taught = daemon._sandbox_op('tune_npc', gid, '-', 400, '-', str(FORCE_STUN), '-')
        evidence['caster'] = dict(id=gid, level=g.get('level'), spells_added=(taught or {}).get('spells_added'),
                                  maxfp=(taught or {}).get('maxfp'))
        check('A level-50 player knows Force Stun and has Force points', gid > 0 and int(g.get('level') or 0) >= 50
              and FORCE_STUN in [int(s) for s in (taught or {}).get('spells_added') or ()]
              and int((taught or {}).get('maxfp') or 0) >= 100, evidence['caster'])

        def spawn(dx):
            pos = (gpos[0] + dx, gpos[1] + 3.0, gpos[2])
            res = daemon._sandbox_op('spawn', TEMPLATE, f'{pos[0]:.2f}', f'{pos[1]:.2f}', f'{pos[2]:.2f}', 1, 0)
            mid = int((res or {}).get('id') or 0)
            daemon._sandbox_op('tune_npc', mid, 20000, 0, 'skirmisher', '-', '-', '-', '0.05')   # outlasts the test, barely scratches
            _pump(cluster, 2.5)   # the client must hold the new object before it can target it
            return mid

        def status(mid):
            return daemon._sandbox_op('npc_status', mid) or {}

        seen_rows = {}   # the chat window scrolls, so its resist lines are gathered after each cast

        def gather_chat():
            try:
                for r in (ch.state('coopchatui status').get('visible') or ()):
                    text = str(r.get('text') or '')
                    if 'resists (legendary' in text:
                        seen_rows.setdefault(text, dict(channel=r.get('channel'), text=text))
            except Exception:
                pass

        def cast_and_wait(mid, before_used, timeout=12.0):
            for attempt in range(6):
                try:
                    ch.cmd(f'cooppower {FORCE_STUN} {mid}')
                    break
                except RuntimeError as exc:
                    if 'no replicated object' not in str(exc) or attempt == 5:
                        raise
                    _pump(cluster, 1.0)
            end = time.monotonic() + timeout
            st = status(mid)
            while time.monotonic() < end:
                _pump(cluster, 0.4)
                st = status(mid)
                if int(st.get('legendaryResistUsed') or 0) > before_used or st.get('debilitated'):
                    break
            _pump(cluster, 0.6)   # the combat line reaches the client
            gather_chat()
            return dict(left=st.get('legendaryResist'), used=st.get('legendaryResistUsed'),
                        debilitated=bool(st.get('debilitated')), hp=st.get('hp'))

        boss = spawn(-2.0)
        granted = fp_mod.grant_legendary_resistance(daemon, boss)
        st0 = daemon._sandbox_op('npc_status', boss, gid) or {}
        evidence['boss'] = dict(id=boss, template=TEMPLATE, granted=granted, level=st0.get('level'),
                                left=st0.get('legendaryResist'), used=st0.get('legendaryResistUsed'),
                                faction=st0.get('faction'), caster_is_enemy=st0.get('enemyOf'))
        check('The host gives the hostile thug 3 Legendary Resistance charges, and the caster is its enemy',
              boss > 0 and granted == 3 and st0.get('legendaryResist') == 3 and st0.get('legendaryResistUsed') == 0
              and st0.get('enemyOf') is True, evidence['boss'])

        casts = []
        for _ in range(4):
            before = int(status(boss).get('legendaryResistUsed') or 0)
            if status(boss).get('debilitated'):
                break
            casts.append(cast_and_wait(boss, before))
            _pump(cluster, 1.2)   # let the cast animation finish before the next
        evidence['casts'] = casts
        check('Three failed saves are resisted, one charge each (3 -> 0)',
              len(casts) >= 3 and [c['left'] for c in casts[:3]] == [2, 1, 0]
              and [c['used'] for c in casts[:3]] == [1, 2, 3] and not any(c['debilitated'] for c in casts[:3]), casts)
        check('The fourth Force Stun lands, with no charge left to spend', len(casts) == 4 and casts[3]['debilitated']
              and casts[3]['left'] == 0 and casts[3]['used'] == 3, casts[3:] or None)
        frame = mmo_h._capture_png(ch, cdir, 'raid3_legendary_resist', run / frame_name)
        evidence['frame'] = {k: frame.get(k) for k in ('width', 'height', 'bytes', 'mean_rgb')}

        gather_chat()
        rows = list(seen_rows.values())
        evidence['combat_log'] = rows
        check('The player\'s combat log says "<name> resists (legendary, n left)" for each',
              len(rows) >= 3 and all(r.get('channel') == 'combat' for r in rows)
              and {'2 left)', '1 left)', '0 left)'} <= {str(r.get('text'))[-7:] for r in rows}, evidence['combat_log'])

        plain = spawn(2.0)
        first = cast_and_wait(plain, 0)
        evidence['untuned'] = dict(id=plain, **first)
        check('A thug without the argument is stunned at the first cast and spends nothing',
              first['debilitated'] and not first['used'] and not first['left'], evidence['untuned'])
        check('A frame of the stunned thug was captured', int(frame.get('bytes') or 0) > 25000 and
              max(frame.get('mean_rgb') or [0]) > 12, evidence['frame'])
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
    out = dict(spec='RAID-3 (#205) Phase 2', feature='Legendary Resistance', date=stamp[:8],
               tool='tools/raid3_legendary_resistance_hidden_check.py', run=stamp, zone=f'{ZONE} (combined)',
               passed=passed, failed=len(checks) - passed, checks=checks, evidence=evidence, frames=[frame_name])
    Path(args.out).write_text(json.dumps(out, indent=2, ensure_ascii=False, default=str) + '\n', encoding='utf-8')
    print('SUMMARY', passed, 'of', len(checks), flush=True)
    return 0 if checks and passed == len(checks) else 1


if __name__ == '__main__':
    sys.exit(main())
