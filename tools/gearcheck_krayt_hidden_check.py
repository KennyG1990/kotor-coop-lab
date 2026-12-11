"""GEARCHECK-1 Phase 1 hidden-game check: the krayt's lethal checks read exactly the crafted ward each one names.

Three hidden level-50 clients join the Dune Sea (tat_m18aa) on a dedicated host with the authoritative vault:

  Ward    wears forged armour with crafted Poison and Fear immunity (an antitoxin filter and a steadfast core)
  Brave   wears forged armour with crafted Fear immunity only
  Bare    wears no ward

The hunt is called (the admin path) and all three stand within 20 m of the krayt. Then:

  pull       the world warns of the roar, marks the ground, and 3 s later the Terror check kills Bare only
  +30 s      the world warns of the venom, and 3 s later the Toxin check kills Brave; Ward takes a small hit

Until each check lands, the harness tops up living players' health every second (sethp), so only the checks decide
who dies, not the krayt's bites and sweeps. Frames are captured after each check.

  python tools/gearcheck_krayt_hidden_check.py --lab <main checkout with play/fork and test-install> --out <file.json>
"""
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

import mmo_systematic_overhaul_harness as mmo_h  # noqa: E402
from kotor_player2 import engine as eng_mod, sandbox_cluster as sbx_clu, sandbox_server as sbx_srv  # noqa: E402
from kotor_player2.profile import ProfileStore  # noqa: E402

ARMOR = 'g_a_class6001'
ROSTER = (
    dict(name='Ward', wards=('poison', 'fear')),
    dict(name='Brave', wards=('fear',)),
    dict(name='Bare', wards=()),
)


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
    run = ROOT / 'local' / 'player2-engine-runs' / f'{stamp}-gearcheck-krayt'
    (run / 'cluster-state').mkdir(parents=True, exist_ok=True)
    checks, evidence, said, admin = [], {}, [], []

    def check(name, passed, detail=None):
        checks.append(dict(name=name, passed=bool(passed), detail=detail))
        print(f"[{'PASS' if passed else 'FAIL'}] {name}: {json.dumps(detail, ensure_ascii=False)[:400]}", flush=True)

    procs, logs, channels, cluster = [], [], [], None
    try:
        eset = eng_mod.engine_set(lab)
        iso = mmo_h._build_isolated_game_dir(lab / 'test-install', run / 'isolated-game')
        port = eng_mod.available_port(socket.SOCK_DGRAM)
        while 27000 <= port <= 27045:
            port = eng_mod.available_port(socket.SOCK_DGRAM)
        cfg = sbx_srv.SandboxServerConfig(
            server_name='GEARCHECK-1 krayt check', port=port, max_players=6, zone_id='tat_m18aa', bot_count=0,
            authoritative_vault=True, shard_port_span=14, single_port_mux=False, galaxy_mode='combined',
            krayt_hunt_interval_sec=14400, krayt_hunt_window_sec=900, boss_gear_checks=True,
        ).clean()
        cluster = sbx_clu.SandboxClusterCoordinator(lab, run / 'cluster-state', cfg, seed=2701, loopback_only=True,
                                                    isolated_runtime=True, game_dir=iso)
        gw = cluster.boot_gateway()
        daemon, host = gw['daemon'], gw['host']
        mgr = daemon.krayt_mgr
        real_say = daemon._say

        def heard(text, *a, **kw):
            said.append(str(text))
            return real_say(text, *a, **kw)
        daemon._say = heard
        if hasattr(daemon, '_log_admin'):
            real_admin = daemon._log_admin

            def admin_heard(text, *a, **kw):
                admin.append(str(text))
                return real_admin(text, *a, **kw)
            daemon._log_admin = admin_heard

        for idx, spec in enumerate(ROSTER, 1):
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
                                'build': {'class_name': 'soldier', 'gender': 'female', 'skill_priority': prio}})
                eng_mod.create_guest(ch, prof.snapshot())
        for spec in ROSTER:
            eng_mod.wait_for(lambda c=spec['ch']: mmo_h._client_ready(c, 'tat_m18aa'), lambda ok: ok, timeout=90)
        mmo_h._pump_cluster(cluster, 2.0)

        def guest(name):
            g = daemon._find_guest_by_name((host.state('netstatus') or {}).get('clients'), name) or {}
            return g.get('guest') or {}

        # Level 50, then forge and wear each player's wards the way a player does (coopequip).
        for spec in ROSTER:
            try:
                daemon._sandbox_op('set_level', spec['name'], 50)
            except RuntimeError as e:
                spec['level_error'] = str(e)
        mmo_h._pump_cluster(cluster, 1.5)
        for idx, spec in enumerate(ROSTER, 1):
            if not spec['wards']:
                continue
            props = [dict(kind='immunity', subtype=w) for w in spec['wards']]
            payload = dict(resref=ARMOR, craft_id=f'gk{idx}{stamp[4:8]}{stamp[9:15]}',
                           name=f"{spec['name']}'s Warded Suit", maker_mark='GEARCHECK-1 krayt check', durability=100,
                           flags=0, equip=False, props=props)
            spec['forged'] = daemon._sandbox_op('forge_item', spec['name'], base64.b64encode(
                json.dumps(payload).encode('utf-8')).decode('ascii')) or {}
            mmo_h._pump_cluster(cluster, 1.0)
            for _try in range(4):
                try:
                    spec['ch'].cmd(f'coopequip {ARMOR} 1')
                    break
                except Exception as e:  # noqa: BLE001
                    spec['equip_error'] = str(e)[-120:]
                    mmo_h._pump_cluster(cluster, 1.0)
            mmo_h._pump_cluster(cluster, 1.5)
        profiles = {}
        for spec in ROSTER:
            prof = daemon._sandbox_op('gear_profile', spec['name']) or {}
            spec['gid'] = int(prof.get('id') or guest(spec['name']).get('id') or 0)
            profiles[spec['name']] = dict(level=guest(spec['name']).get('level'), check_passes=prof.get('check_passes'),
                                          crafted=prof.get('crafted_immunities'), forged=spec.get('forged'),
                                          equip_error=spec.get('equip_error'))
        evidence['setup'] = profiles
        check('Ward passes poison and fear, Brave fear only, Bare nothing',
              {'poison', 'fear'} <= set(profiles['Ward']['check_passes'] or [])
              and 'fear' in (profiles['Brave']['check_passes'] or [])
              and 'poison' not in (profiles['Brave']['check_passes'] or [])
              and not ({'poison', 'fear'} & set(profiles['Bare']['check_passes'] or []))
              and all(int(p['level'] or 0) >= 50 for p in profiles.values()), profiles)

        # The hunt is called (admin path) and surfaces at once; everyone stands within 20 m.
        ok, msg = mgr.start_hunt(daemon, reason='gearcheck-check', lead_sec=0)
        evidence['start'] = msg
        deadline = time.monotonic() + 60.0
        while time.monotonic() < deadline and not (mgr.hunt and mgr.hunt.get('stage') == 'fight'):
            cluster.step_all(now=time.monotonic())
            time.sleep(0.2)
        hunt = mgr.hunt or {}
        anchor = hunt.get('anchor')
        check('The hunt opened and the krayt surfaced', ok and hunt.get('stage') == 'fight' and bool(anchor),
              dict(msg=msg, stage=hunt.get('stage'), anchor=anchor, krayt=hunt.get('krayt_id')))
        if not anchor:
            raise RuntimeError('the krayt did not surface')
        for i, spec in enumerate(ROSTER):
            ang = i * 2.0 * math.pi / len(ROSTER)
            daemon._move_guest(spec['name'], (anchor[0] + 18.0 * math.cos(ang), anchor[1] + 18.0 * math.sin(ang),
                                              anchor[2]))

        def dead(name):
            try:
                return bool((daemon._sandbox_op('gear_profile', name) or {}).get('dead'))
            except RuntimeError:
                return None

        def fight_until(pred, seconds):
            end = time.monotonic() + seconds
            while time.monotonic() < end:
                cluster.step_all(now=time.monotonic())
                for spec in ROSTER:
                    obj = (getattr(mgr, '_last_by_id', {}) or {}).get(spec['gid']) or {}
                    if spec['gid'] and obj and not obj.get('dead') and int(obj.get('hp') or 0) < int(obj.get('maxhp') or 0):
                        try:
                            daemon._sandbox_op('sethp', spec['gid'], int(obj['maxhp']))
                        except RuntimeError:
                            pass
                if pred():
                    return True
                time.sleep(0.25)
            return False

        # Pull: the Terror check.
        warned_at = None

        def terror_done():
            nonlocal warned_at
            if warned_at is None and any('steadfast core' in s for s in said):
                warned_at = time.monotonic()
            return (mgr.last_check or {}).get('kind') == 'terror'
        fight_until(terror_done, 40.0)
        terror = dict(mgr.last_check or {})
        settled_at = time.monotonic()
        mmo_h._pump_cluster(cluster, 1.0)
        evidence['terror'] = dict(result=terror, warning_lead_s=round(settled_at - warned_at, 2) if warned_at else None,
                                  dead={s['name']: dead(s['name']) for s in ROSTER})
        check('The roar is warned about 3 s ahead, then kills Bare only',
              terror.get('killed') == ['Bare'] and set(terror.get('protected') or []) == {'Ward', 'Brave'}
              and evidence['terror']['dead'] == {'Ward': False, 'Brave': False, 'Bare': True}
              and warned_at is not None and 2.5 <= settled_at - warned_at <= 5.0, evidence['terror'])
        evidence['frame_terror'] = mmo_h._capture_png(ROSTER[0]['ch'], ROSTER[0]['dir'], 'krayt_terror',
                                                      run / 'krayt-after-terror.png')

        # +30 s: the Toxin check.
        ward_hp_before = None

        def toxin_done():
            nonlocal ward_hp_before
            if ward_hp_before is None and any('antitoxin filter' in s for s in said):
                obj = (getattr(mgr, '_last_by_id', {}) or {}).get(ROSTER[0]['gid']) or {}
                ward_hp_before = obj.get('hp')
            return (mgr.last_check or {}).get('kind') == 'toxin'
        fight_until(toxin_done, 60.0)
        toxin = dict(mgr.last_check or {})
        evidence['toxin'] = dict(result=toxin, dead={s['name']: dead(s['name']) for s in ROSTER})
        # Bare was evacuated and revived after the roar (the game's death flow), away from the krayt.
        check('The venom deluge kills Brave (no antitoxin filter) and spares Ward',
              toxin.get('killed') == ['Brave'] and toxin.get('protected') == ['Ward']
              and evidence['toxin']['dead']['Ward'] is False and evidence['toxin']['dead']['Brave'] is True,
              evidence['toxin'])
        evidence['frame_toxin'] = mmo_h._capture_png(ROSTER[0]['ch'], ROSTER[0]['dir'], 'krayt_toxin',
                                                     run / 'krayt-after-toxin.png')
        frames = [evidence['frame_terror'], evidence['frame_toxin']]
        check('Frames of the fight were captured from the survivor',
              all(int(f.get('bytes') or 0) > 25000 and max(f.get('mean_rgb') or [0]) > 12 for f in frames), frames)
        # The check's own lines; other systems' lines (the death recap) are kept apart.
        evidence['said'] = [s for s in said if any(w in s for w in ('steadfast core', 'antitoxin filter', 'roar breaks',
                                                                       'venom drowns', 'firm', 'Store-bought'))]
        evidence['said_other'] = [s for s in said if s not in evidence['said']]
        evidence['admin_checks'] = [a for a in admin if a.startswith('[CHECK]')]
        check('Players hear plain lines for each check; admins get the [CHECK] lines with names',
              len(evidence['said']) >= 4 and not [s for s in evidence['said'] if s.startswith('[')]
              and len(evidence['admin_checks']) >= 4,
              dict(said=evidence['said'], admin=evidence['admin_checks']))
        mgr.stop(daemon, reason='ended (check finished)')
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
    out = dict(spec='GEARCHECK-1 (#270)', phase=1, date=stamp[:8], tool='tools/gearcheck_krayt_hidden_check.py',
               run=stamp, zone='tat_m18aa', passed=passed, failed=len(checks) - passed, checks=checks,
               evidence={k: v for k, v in evidence.items() if not k.startswith('frame')},
               frames=['krayt-after-terror.png', 'krayt-after-toxin.png'])
    Path(args.out).write_text(json.dumps(out, indent=2, ensure_ascii=False) + '\n', encoding='utf-8')
    print('SUMMARY', passed, 'of', len(checks), flush=True)
    return 0 if checks and passed == len(checks) else 1


if __name__ == '__main__':
    raise SystemExit(main())
