"""GEARCHECK-1 (#270): measure level-50 save totals for the Resolve check's thresholds, in a hidden game.

The spec sets each tier's Resolve threshold from measured level-50 saves: above what a class's starter save reaches,
within reach of forged save bonuses. This boots one hidden combined-galaxy shard (Taris Upper City), makes six
level-50 test characters along the class paths a player can take, and reads `gear_profile` for each:

- in their starter kit;
- with two forged forearm bands (+4 to every save each, the forge's cap per item), which every class can wear.
  K1's band template (`g_i_frarmbnds10`, the forge's gadget chassis) carries its own -2 to every save, so each band
  nets +2 and the pair +4; the per-band reads show it.

It reports `saves` (every source) and `check_saves` (what a Resolve check reads: retail items left out). No boss and
no Player2 here: the numbers are engine arithmetic, so test characters are the honest source.

    python tools/gearcheck_resolve_measure.py --lab ../kotor-coop --out validation/<file>.json
"""
from __future__ import annotations

import argparse
import base64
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
    sandbox_cluster as sbx_clu,
    sandbox_server as sbx_srv,
)
from kotor_player2.crafting.catalog import CHASSIS_FRAMES  # noqa: E402
from kotor_player2.profile import ProfileStore  # noqa: E402

ZONE = 'tar_m02aa'
BAND = CHASSIS_FRAMES['gadget']['k1_resref']   # forearm bands: no armour proficiency needed
BAND_OWN_SAVE = -2                              # g_i_frarmbnds10's own property: -2 to every save (iprp_neg5cost 2)
FORGED_SAVE = 4                                 # save_bonus all +4 per forged band
LEFT_ARM, RIGHT_ARM = 7, 8
SOLDIER, SCOUT, SCOUNDREL = 0, 1, 2
JEDI_GUARDIAN, JEDI_CONSULAR, JEDI_SENTINEL, JEDI_WEAPON_MASTER = 3, 4, 5, 11

# name, starting class, then (level to reach, class to promote into) steps; every build ends at level 50.
BUILDS = (
    dict(name='Sold', start='soldier', path=()),
    dict(name='Scou', start='scout', path=()),
    dict(name='Scnd', start='scoundrel', path=()),
    dict(name='Cons', start='scout', path=((8, JEDI_CONSULAR),)),
    dict(name='Wmas', start='soldier', path=((8, JEDI_GUARDIAN), (15, JEDI_WEAPON_MASTER))),
    dict(name='Sent', start='scoundrel', path=((8, JEDI_SENTINEL),)),
)


def _pump(cluster, seconds=1.0, step=0.16):
    end = time.monotonic() + float(seconds)
    while time.monotonic() < end:
        cluster.step_all()
        time.sleep(step)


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
    run = ROOT / 'local' / 'player2-engine-runs' / f'{stamp}-gearcheck-resolve-measure'
    (run / 'cluster-state').mkdir(parents=True, exist_ok=True)
    checks, results = [], {}

    def check(name, passed, detail=None):
        checks.append(dict(name=name, passed=bool(passed), detail=detail))
        print(f"[{'PASS' if passed else 'FAIL'}] {name}: {json.dumps(detail, ensure_ascii=False, default=str)[:600]}",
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
            server_name='GEARCHECK-1 Resolve measure', port=port, max_players=len(BUILDS), galaxy_mode='combined',
            zone_id=ZONE, bot_count=0, authoritative_vault=True, enforce_raid_level_gate=False,
            enforce_raid_attunement=False, shard_port_span=14, single_port_mux=False, boss_gear_checks=True,
        ).clean()
        cluster = sbx_clu.SandboxClusterCoordinator(lab, run / 'cluster-state', cfg, seed=2710, loopback_only=True,
                                                    isolated_runtime=True, game_dir=iso_k1, k2_game_dir=iso_k2)
        gw = cluster.boot_gateway()
        host = gw['host']
        for idx, spec in enumerate(BUILDS, 1):
            cdir = run / f'c{idx}'
            eng_mod.copy_runtime(eset['join'], cdir)
            _proc, ch = poc_h._launch_combined_client(cdir, iso_k1, iso_k2, spec['name'], f'127.0.0.1:{port}',
                                                      run / f'c{idx}', cluster, procs, logs, channels)
            spec['ch'] = ch
            eng_mod.wait_for(ch.state, lambda st: st.get('state') == 'joined', timeout=40)
            if not (ch.state().get('guest') or {}).get('sent'):
                prof = ProfileStore(run / f'profile_c{idx}.json')
                prio = list(prof.snapshot()['build']['skill_priority'])
                prof.configure({'name': spec['name'],
                                'build': {'class_name': spec['start'], 'gender': 'female', 'skill_priority': prio}})
                eng_mod.create_guest(ch, prof.snapshot())
            poc_h._wait_epoch_ready(cluster, ch, ZONE, 'k1', timeout=60.0)
            steps = []

            def op(line):
                try:
                    out = host.cmd(line)
                except Exception as e:  # noqa: BLE001
                    out = dict(error=str(e)[-200:])
                steps.append(dict(cmd=line.split(' ', 2)[1], out=json.dumps(out, default=str)[-200:]))
                _pump(cluster, 0.6)

            for level, cls in spec['path']:
                op(f"coopsandbox set_level {spec['name']} {level}")
                op(f"coopsandbox promote_class {spec['name']} {cls}")
            op(f"coopsandbox set_level {spec['name']} 50")
            spec['steps'] = steps
            _pump(cluster, 0.8)
        _pump(cluster, 1.5)
        daemon = cluster.shards[ZONE]['daemon']

        for spec in BUILDS:
            prof = daemon._sandbox_op('gear_profile', spec['name']) or {}
            sheet = spec['ch'].state().get('sheet') or {}
            results[spec['name']] = dict(start=spec['start'], path=[list(p) for p in spec['path']], steps=spec['steps'],
                                         level=sheet.get('level'), classes=sheet.get('classes'),
                                         starter=dict(saves=prof.get('saves'), check_saves=prof.get('check_saves')))
        check('Every build reports starter saves at level 50',
              all((r['starter']['saves'] or {}).get('will') is not None for r in results.values()),
              {n: r['starter'] for n, r in results.items()})

        # Two forged forearm bands, +4 to every save each.
        for idx, spec in enumerate(BUILDS, 1):
            spec['forged'] = []
            for arm in (LEFT_ARM, RIGHT_ARM):
                payload = dict(resref=BAND, craft_id=f'rm{idx}{arm}{stamp[9:15]}',
                               name=f"{spec['name']}'s Resolve Band", maker_mark='GEARCHECK-1 Resolve measure',
                               durability=100, flags=0, equip=False,
                               props=[dict(kind='save_bonus', subtype='all', value=4)])
                spec['forged'].append(daemon._sandbox_op('forge_item', spec['name'], base64.b64encode(
                    json.dumps(payload).encode('utf-8')).decode('ascii')) or {})
                _pump(cluster, 0.8)
                for _try in range(4):
                    try:
                        spec['ch'].cmd(f'coopequip {BAND} {arm}')
                        break
                    except Exception as e:  # noqa: BLE001
                        spec['equip_error'] = str(e)[-120:]
                        _pump(cluster, 1.0)
                # Let the client's inventory drop the worn band before the next one: coopequip finds items by
                # template in the client's inventory, so a stale view would move the first band instead.
                _pump(cluster, 3.0)
                spec.setdefault('per_band', []).append(
                    (daemon._sandbox_op('gear_profile', spec['name']) or {}).get('check_saves'))
        _pump(cluster, 1.2)
        for spec in BUILDS:
            prof = daemon._sandbox_op('gear_profile', spec['name']) or {}
            inv = daemon._sandbox_op('inventory', spec['name']) or {}
            worn = [dict(slot=e.get('slot'), resref=e.get('resref'), craft_id=e.get('craftId'))
                    for e in (inv.get('items') or ()) if e.get('equipped')]
            r = results[spec['name']]
            r['forged'] = dict(saves=prof.get('saves'), check_saves=prof.get('check_saves'),
                               equipment=(spec['ch'].state().get('sheet') or {}).get('equipment'), host_worn=worn,
                               equip_error=spec.get('equip_error'), after_each_band=spec.get('per_band'),
                               forge=[dict(ok=f.get('ok'), resref=f.get('resref')) for f in spec['forged']])
        gains = {n: {s: int((r['forged']['check_saves'] or {}).get(s, 0)) - int((r['starter']['check_saves'] or {}).get(s, 0))
                     for s in ('fortitude', 'reflex', 'will')} for n, r in results.items()}
        worn_bands = {n: sorted(w['slot'] for w in r['forged']['host_worn'] if w.get('craft_id'))
                      for n, r in results.items()}
        check('The host has both forged bands worn on every build',
              all(v == [LEFT_ARM, RIGHT_ARM] for v in worn_bands.values()), worn_bands)
        check('Check saves after each band', True, {n: r['forged']['after_each_band'] for n, r in results.items()})
        net = 2 * (FORGED_SAVE + BAND_OWN_SAVE)
        check(f'Two forged bands raise every check save by {net} (+{FORGED_SAVE} each, less the own '
              f'{BAND_OWN_SAVE} of each band)', all(all(v == net for v in g.values()) for g in gains.values()), gains)
        for save in ('fortitude', 'reflex', 'will'):
            starter = {n: (r['starter']['check_saves'] or {}).get(save) for n, r in results.items()}
            forged = {n: (r['forged']['check_saves'] or {}).get(save) for n, r in results.items()}
            check(f'{save.title()}: starter and forged totals', True, dict(starter=starter, forged=forged))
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
    out = dict(spec='GEARCHECK-1 (#270)', purpose='Resolve check thresholds: level-50 save totals',
               date=stamp[:8], tool='tools/gearcheck_resolve_measure.py', run=stamp, zone=f'{ZONE} (combined)',
               passed=passed, failed=len(checks) - passed, checks=checks, results=results)
    Path(args.out).write_text(json.dumps(out, indent=2, ensure_ascii=False, default=str) + '\n', encoding='utf-8')
    print('SUMMARY', passed, 'of', len(checks), flush=True)


if __name__ == '__main__':
    main()
