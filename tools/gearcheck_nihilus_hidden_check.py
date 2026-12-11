"""GEARCHECK-1 (#270) hidden-game check: Darth Nihilus's Force Hunger kills everyone not in a crafted void-warded weave.

The Void check reads Force resistance from crafted gear (and non-item sources) against DC 22. Two hidden
combined-galaxy clients reach level 50 on Taris and go to the Ravager raid (K2 module 852nih). There Weave forges a
Battle Cuirass (K2 chassis) with Force resistance 22, as a Void-Warded Weave gives, and wears it; Bare wears nothing
of the kind. (Robes need Jedi Defense, which these soldiers lack; the weave fits armour too.) The raid is put at its last stage (Darth Nihilus), and both stand near him. Then his Force Hunger comes: the
world warns of it, the ground is marked over his bridge, and 3 s later Bare dies and Weave holds.

Until the check lands, the harness tops up both players' health, so only the check decides who dies.

    python tools/gearcheck_nihilus_hidden_check.py --lab <main checkout with play/fork, test-install, games/k2> --out <file.json>
"""
from __future__ import annotations

import argparse
import base64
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
from kotor_player2.crafting.catalog import CHASSIS_FRAMES  # noqa: E402
from kotor_player2.profile import ProfileStore  # noqa: E402

ARMOR = CHASSIS_FRAMES['armor']['k2_resref']   # the Battle Cuirass on a K2 world
ROSTER = (dict(name='Weave', fr=22), dict(name='Bare', fr=0))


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
    run = ROOT / 'local' / 'player2-engine-runs' / f'{stamp}-gearcheck-nihilus'
    (run / 'cluster-state').mkdir(parents=True, exist_ok=True)
    checks, evidence, said, admin = [], {}, [], []

    def check(name, passed, detail=None):
        checks.append(dict(name=name, passed=bool(passed), detail=detail))
        print(f"[{'PASS' if passed else 'FAIL'}] {name}: {json.dumps(detail, ensure_ascii=False, default=str)[:500]}",
              flush=True)

    procs, logs, channels, cluster = [], [], [], None
    try:
        eset = eng_mod.engine_set(lab)
        iso_k1 = mmo_h._build_isolated_game_dir(lab / 'test-install', run / 'isolated-k1')
        iso_k2 = mmo_h._build_isolated_game_dir(lab / 'games' / 'k2', run / 'isolated-k2')
        port = eng_mod.available_port(socket.SOCK_DGRAM)
        while 27000 <= port <= 27045:
            port = eng_mod.available_port(socket.SOCK_DGRAM)
        cfg = sbx_srv.SandboxServerConfig(
            server_name='GEARCHECK-1 Nihilus check', port=port, max_players=4, galaxy_mode='combined', zone_id='tar_m02aa',
            bot_count=0, authoritative_vault=True, enforce_raid_level_gate=False, enforce_raid_attunement=False,
            shard_port_span=14, single_port_mux=False, boss_gear_checks=True,
        ).clean()
        cluster = sbx_clu.SandboxClusterCoordinator(lab, run / 'cluster-state', cfg, seed=2703, loopback_only=True,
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
            _travel(cluster, spec['ch'], spec['name'], 'ebo_m12aa', 'raid_ravager', '852nih', 'k2')
        _pump(cluster, 1.5)
        shard = cluster.shards['raid_ravager']
        daemon, host = shard['daemon'], shard['host']

        # Weave forges and wears a Battle Cuirass with Force resistance 22 on the K2 chassis (a K1-only chassis cannot
        # be worn in a K2 area; see #272), the way a player does: forge, then equip.
        for idx, spec in enumerate(ROSTER, 1):
            if not spec['fr']:
                continue
            payload = dict(resref=ARMOR, craft_id=f'tv{idx}{stamp[4:8]}{stamp[9:15]}',
                           name=f"{spec['name']}'s Void-Warded Cuirass", maker_mark='GEARCHECK-1 Nihilus check',
                           durability=100, flags=0, equip=False,
                           props=[dict(kind='force_resistance', value=spec['fr'])])
            spec['forged'] = daemon._sandbox_op('forge_item', spec['name'], base64.b64encode(
                json.dumps(payload).encode('utf-8')).decode('ascii')) or {}
            _pump(cluster, 1.0)
            for _try in range(4):
                try:
                    spec['ch'].cmd(f'coopequip {ARMOR} 1')
                    break
                except Exception as e:  # noqa: BLE001
                    spec['equip_error'] = str(e)[-120:]
                    _pump(cluster, 1.0)
            _pump(cluster, 1.2)
        profiles = {}
        for spec in ROSTER:
            prof = daemon._sandbox_op('gear_profile', spec['name']) or {}
            profiles[spec['name']] = dict(check_fr=prof.get('check_force_resistance'), fr=prof.get('force_resistance'),
                                          forged=spec.get('forged'), equip_error=spec.get('equip_error'),
                                          equipment=(spec['ch'].state().get('sheet') or {}).get('equipment'))
        evidence['setup'] = profiles
        check('On the Ravager, Weave has crafted Force resistance 22 and Bare does not',
              int(profiles['Weave']['check_fr'] or 0) >= 22 and int(profiles['Bare']['check_fr'] or 0) < 22,
              profiles)
        real_say = daemon._say

        def heard(text, *a, **kw):
            said.append(str(text))
            return real_say(text, *a, **kw)
        daemon._say = heard
        real_admin = daemon._log_admin

        def admin_heard(text, *a, **kw):
            admin.append(str(text))
            return real_admin(text, *a, **kw)
        daemon._log_admin = admin_heard

        end = time.monotonic() + 15.0
        fp = None
        while time.monotonic() < end and fp is None:
            cluster.step_all()
            fp = getattr(daemon, 'flashpoint', None)
            time.sleep(0.15)
        if not isinstance(fp, fp_mod.RavagerRaidEncounterManager):
            raise RuntimeError(f'the Ravager raid did not start: {type(fp).__name__}')
        fp._start_stage3()
        _pump(cluster, 1.5)
        bid = int(fp.boss_id or 0)
        anchor = list((daemon.boss or {}).get('anchor') or fp._base())
        for i, spec in enumerate(ROSTER):
            ang = math.pi * i
            daemon._move_guest(spec['name'], (anchor[0] + 6.0 * math.cos(ang), anchor[1] + 6.0 * math.sin(ang), anchor[2]))
        _pump(cluster, 1.0)
        evidence['boss'] = dict(id=bid, name=(daemon.boss or {}).get('name'), anchor=anchor)
        check('Darth Nihilus stands, and both players are by him', bid > 0 and all(
            _entry(cluster, 'raid_ravager', s['name']) for s in ROSTER), evidence['boss'])
        check('His arrival names the threat in plain words',
              any('only a void-warded weave holds' in s for s in said), [s for s in said if 'weave' in s.lower()][:3])

        # Bring the hunger now rather than waiting 30 s, then let it land.
        fp.void_check.next_at = 0.0
        warned_at = None
        end = time.monotonic() + 20.0
        while time.monotonic() < end:
            cluster.step_all()
            if warned_at is None and any(fp_mod.NIHILUS_VOID_WARNING in s for s in said):
                warned_at = time.monotonic()
            if fp.last_check:
                break
            for spec in ROSTER:
                g = (_entry(cluster, 'raid_ravager', spec['name']) or {}).get('guest') or {}
                if g.get('id') and 0 < int(g.get('hp') or 0) < int(g.get('maxhp') or 0):
                    try:
                        daemon._sandbox_op('sethp', int(g['id']), int(g['maxhp']))
                    except RuntimeError:
                        pass
            time.sleep(0.15)
        landed_at = time.monotonic()
        _pump(cluster, 1.0)
        result = dict(fp.last_check or {})
        dead = {}
        for spec in ROSTER:
            try:
                dead[spec['name']] = bool((daemon._sandbox_op('gear_profile', spec['name']) or {}).get('dead'))
            except RuntimeError:
                dead[spec['name']] = None
        evidence['check'] = dict(result=result, dead=dead,
                                 warning_lead_s=round(landed_at - warned_at, 2) if warned_at else None)
        check('Force Hunger is warned about 3 s ahead, then kills Bare and Weave holds',
              result.get('killed') == ['Bare'] and result.get('protected') == ['Weave']
              and dead == {'Weave': False, 'Bare': True}
              and warned_at is not None and 2.5 <= landed_at - warned_at <= 5.0, evidence['check'])
        frame = mmo_h._capture_png(ROSTER[0]['ch'], ROSTER[0]['dir'], 'nihilus_void', run / 'nihilus-after-void.png')
        evidence['frame'] = frame
        check('A frame of the fight was captured from Weave',
              int(frame.get('bytes') or 0) > 25000 and max(frame.get('mean_rgb') or [0]) > 12, frame)
        lines = [s for s in said if any(w in s for w in ('void-warded weave', 'tears the Force', 'holds firm',
                                                         'hold firm', 'Store-bought'))]
        evidence['said'] = lines
        evidence['admin'] = [a for a in admin if a.startswith('[CHECK]')]
        check('Players hear plain lines; admins get the [CHECK] lines with names',
              len(lines) >= 3 and not [s for s in lines if s.startswith('[')] and len(evidence['admin']) >= 2,
              dict(said=lines, admin=evidence['admin']))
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
    out = dict(spec='GEARCHECK-1 (#270)', boss='Darth Nihilus (Ravager)', check='Void (Force resistance >= 22)',
               date=stamp[:8], tool='tools/gearcheck_nihilus_hidden_check.py', run=stamp,
               zone='raid_ravager (852nih, combined)',
               passed=passed, failed=len(checks) - passed, checks=checks,
               evidence={k: v for k, v in evidence.items() if k != 'frame'}, frames=['nihilus-after-void.png'])
    Path(args.out).write_text(json.dumps(out, indent=2, ensure_ascii=False, default=str) + '\n', encoding='utf-8')
    print('SUMMARY', passed, 'of', len(checks), flush=True)
    return 0 if checks and passed == len(checks) else 1


if __name__ == '__main__':
    raise SystemExit(main())
