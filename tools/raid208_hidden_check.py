"""#208 hidden-game check: a raid boss designed above the engine's 30,000 HP cap is held as layers by the host.

One hidden combined-galaxy client goes to the Ravager raid (Darth Nihilus, level 50). The boss is started, then the
real engine is driven through each layer: a blow far bigger than the boss's HP must leave it standing at 1 HP
(min_one_hp), the host must refill it for the next layer, and on the last layer the same blow must kill it and end the
raid. Nothing here is a player command; the harness calls the server's own travel and damage paths.

    python tools/raid208_hidden_check.py --lab <main checkout with play/fork, test-install, games/k2> --out <file.json>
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

HERO = 'LayerHero'


def _pump(cluster, seconds=1.0, step=0.16):
    end = time.monotonic() + float(seconds)
    while time.monotonic() < end:
        cluster.step_all()
        time.sleep(step)


def _boss_obj(host, bid):
    dump = host.state('dumpstate') or {}
    for o in dump.get('nearby') or ():
        if isinstance(o, dict) and int(o.get('id') or 0) == int(bid):
            return o
    return None


def _status(daemon, bid):
    try:
        st = daemon._sandbox_op('npc_status', int(bid)) or {}
    except RuntimeError as exc:
        return dict(error=str(exc))
    return {k: st.get(k) for k in ('hp', 'maxhp', 'dead', 'min_one_hp')}


def _wait_stage(cluster, daemon, stage, timeout=10.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        cluster.step_all()
        fp = getattr(daemon, 'flashpoint', None)
        if fp is not None and int(getattr(fp, 'stage', 0)) == stage:
            return fp
        time.sleep(0.15)
    raise TimeoutError(f'raid did not reach stage {stage}')


def _travel(cluster, c1, from_zone, to_zone, module, game):
    d = cluster.shards[from_zone]['daemon']
    net = cluster.shards[from_zone]['host'].state('netstatus') or {}
    entry = next((c for c in net.get('clients') or () if str((c.get('guest') or {}).get('name') or '') == HERO), None)
    d._travel_to_zone(HERO, to_zone, guest_entry=entry, bypass_cross_planet_check=True)
    return poc_h._wait_epoch_ready(cluster, c1, module, game, timeout=90.0)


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
    run = ROOT / 'local' / 'player2-engine-runs' / f'{stamp}-raid208-layers'
    (run / 'cluster-state').mkdir(parents=True, exist_ok=True)
    checks, evidence = [], {}

    def check(name, passed, detail=None):
        checks.append(dict(name=name, passed=bool(passed), detail=detail))
        print(f"[{'PASS' if passed else 'FAIL'}] {name}: {json.dumps(detail, ensure_ascii=False)[:300]}", flush=True)

    procs, logs, channels, cluster = [], [], [], None
    try:
        eset = eng_mod.engine_set(lab)
        iso_k1 = mmo_h._build_isolated_game_dir(lab / 'test-install', run / 'isolated-k1')
        iso_k2 = mmo_h._build_isolated_game_dir(lab / 'games' / 'k2', run / 'isolated-k2')
        port = eng_mod.available_port(socket.SOCK_DGRAM)
        while 27000 <= port <= 27045:
            port = eng_mod.available_port(socket.SOCK_DGRAM)
        cfg = sbx_srv.SandboxServerConfig(
            server_name='Raid layers check', port=port, max_players=4, galaxy_mode='combined', zone_id='tar_m02aa',
            bot_count=0, authoritative_vault=True, enforce_raid_level_gate=False, enforce_raid_attunement=False,
            shard_port_span=14, single_port_mux=False,
        ).clean()
        cluster = sbx_clu.SandboxClusterCoordinator(lab, run / 'cluster-state', cfg, seed=2081, loopback_only=True,
                                                    isolated_runtime=True, game_dir=iso_k1, k2_game_dir=iso_k2)
        gw = cluster.boot_gateway()
        cdir = run / 'c1'
        eng_mod.copy_runtime(eset['join'], cdir)
        _proc, c1 = poc_h._launch_combined_client(cdir, iso_k1, iso_k2, HERO, f'127.0.0.1:{port}', run / 'c1',
                                                  cluster, procs, logs, channels)
        eng_mod.wait_for(c1.state, lambda st: st.get('state') == 'joined', timeout=40)
        if not (c1.state().get('guest') or {}).get('sent'):
            prof = ProfileStore(run / 'profile_c1.json')
            prio = list(prof.snapshot()['build']['skill_priority'])
            prof.configure({'name': HERO, 'build': {'class_name': 'soldier', 'gender': 'male', 'skill_priority': prio}})
            eng_mod.create_guest(c1, prof.snapshot())
        poc_h._wait_epoch_ready(cluster, c1, 'tar_m02aa', 'k1', timeout=60.0)
        gw['host'].cmd(f'coopsandbox set_level {HERO} 50')
        _pump(cluster, 0.8)

        _travel(cluster, c1, 'tar_m02aa', 'ebo_m12aa', 'ebo_m12aa', 'k1')
        _travel(cluster, c1, 'ebo_m12aa', 'raid_ravager', '852nih', 'k2')
        _pump(cluster, 1.0)
        shard = cluster.shards['raid_ravager']
        daemon, host = shard['daemon'], shard['host']
        fp = _wait_stage(cluster, daemon, 1)
        fp._start_stage3()
        _pump(cluster, 1.4)
        bid = int(fp.boss_id or 0)
        lay = dict(fp.hp_layers or {})
        boss = dict(daemon.boss or {})
        designed = 38000 + 6000 * min(4, max(0, max(4, len(daemon._active_guest_names)) - 2))
        obj = _boss_obj(host, bid) or {}
        evidence['start'] = dict(boss=boss.get('name'), designed_hp=designed, layers=lay, status=_status(daemon, bid),
                                 engine_hp=obj.get('hp'), engine_maxhp=obj.get('maxhp'))
        st0 = _status(daemon, bid)
        evidence['engine_has_min_one_hp'] = st0.get('min_one_hp') is not None
        if not evidence['engine_has_min_one_hp']:
            # Engines older than 498e787 have no min_one_hp: the boss keeps one bar at the cap, as before #208.
            check('An engine without min_one_hp keeps one bar at the cap',
                  not fp.hp_layers and fp_mod.HP_LAYER_CAP <= int(obj.get('maxhp') or 0) <= fp_mod.HP_LAYER_CAP + 2000,
                  evidence['start'])          # the engine adds its level-50 bonus (~650) on top of the cap
        else:
            check('The boss is held as layers under the engine cap',
                  bid > 0 and int(lay.get('total') or 0) >= 2 and int(obj.get('maxhp') or 0) <= fp_mod.HP_LAYER_CAP
                  and int(lay.get('layer_hp') or 0) * int(lay.get('total') or 0) >= designed,
                  evidence['start'])

            rounds = []
            for i in range(int(lay.get('total') or 0)):
                daemon.boss['ward_active'] = False          # the ward's 80% cut is its own mechanic; test layers alone
                before = _boss_obj(host, bid) or {}
                daemon._apply_npc_damage(bid, 99999)
                _pump(cluster, 0.4)
                hit = _boss_obj(host, bid)
                _pump(cluster, 1.6)
                after = _boss_obj(host, bid)
                rounds.append(dict(layer=i + 1, before=(before or {}).get('hp'), status=_status(daemon, bid),
                                   after_blow=None if hit is None else dict(hp=hit.get('hp'), dead=hit.get('dead')),
                                   after_tick=None if after is None else dict(hp=after.get('hp'), dead=after.get('dead')),
                                   layers_left=(fp.hp_layers or {}).get('left'), stage=int(fp.stage)))
                print('  ', rounds[-1], flush=True)
                if int(fp.stage) != 3:
                    break
            evidence['rounds'] = rounds
            first = rounds[0] if rounds else {}
            check('A blow bigger than a layer leaves the boss standing, and the host refills it',
                  first.get('after_tick') and not first['after_tick'].get('dead')
                  and int(first['after_tick'].get('hp') or 0) >= int(lay.get('layer_hp') or 1) * 0.9
                  and int(first.get('layers_left') or 0) == int(lay.get('total') or 0) - 1, first)
            last = rounds[-1] if rounds else {}
            check('On the last layer the boss falls and the raid moves on',
                  len(rounds) == int(lay.get('total') or 0) and int(last.get('stage') or 0) != 3, last)
            said = [e for e in getattr(daemon, 'events', []) if 'RAID LAYER' in str(e)]
            evidence['admin_lines'] = said[-4:]
            check('Admins see each layer break', len(said) >= int(lay.get('total') or 1) - 1, said[-4:])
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
    out = dict(spec='#208', date=stamp[:8], tool='tools/raid208_hidden_check.py', run=stamp,
               zone='raid_ravager (852nih, combined)', passed=passed, failed=len(checks) - passed, checks=checks,
               evidence=evidence)
    Path(args.out).write_text(json.dumps(out, indent=2, ensure_ascii=False) + '\n', encoding='utf-8')
    print('SUMMARY', passed, 'of', len(checks), flush=True)
    return 0 if passed == len(checks) else 1


if __name__ == '__main__':
    raise SystemExit(main())
