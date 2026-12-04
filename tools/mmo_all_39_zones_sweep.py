"""Adversarial All-39-Zones Sweep Harness (`30` K1 + `9` K2).

Phase A: Static audit of all UTC/UTI templates and Ebon Hawk/planet route graphs across K1 & K2 `chitin.key`.
Phase B: Live isolated `--dedicated --coop-no-pause --coop-no-story` boot + 4-tick daemon step sweep of every zone,
verifying module load, zero story lock, finite walkmesh `safe_point`, terminal placement, combat camps/bosses
(for frontier/contested/wilds), zero unmanaged safe-zone hostiles (`<= 25m` of hub_plaza), and raid init.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
import math
import os
from pathlib import Path
import socket
import struct
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'tools'))

import mmo_systematic_overhaul_harness as mmo_h  # noqa: E402
from kotor_player2 import (  # noqa: E402
    dynamic_quests as dq_mod,
    engine as eng_mod,
    factions as factions_mod,
    flashpoint as fp_mod,
    sandbox as sbx_mod,
    sandbox_cluster as sbx_clu,
    sandbox_server as sbx_srv,
)

ARTIFACT_DIR = Path(
    os.environ.get('KOTOR_ARTIFACT_DIR')
    or r'C:\Users\Moshi\.gemini\antigravity\brain\c1eab47f-b606-4466-bfe0-00e2542f8193'
)
SCRATCH_REPORT = ARTIFACT_DIR / 'scratch' / 'mmo_all_39_zones_sweep_report.json'


def _load_key_resrefs(key_path: Path, res_type: int) -> set[str]:
    data = key_path.read_bytes()
    _, key_count, _, key_off = struct.unpack_from('<IIII', data, 8)
    out = set()
    for i in range(key_count):
        off = key_off + i * 22
        rtype = struct.unpack_from('<H', data, off + 16)[0]
        if rtype == res_type:
            out.add(data[off:off + 16].split(b'\x00', 1)[0].decode('latin1').lower())
    return out


def run_static_audit(root: Path = ROOT) -> dict:
    """Audit UTC (2027) and UTI (2025) blueprints + route graph across all 39 K1 & K2 zones."""
    k1_key = root / 'test-install' / 'chitin.key'
    k2_key = root / 'games' / 'k2' / 'chitin.key'
    k1_utc = _load_key_resrefs(k1_key, 2027) if k1_key.is_file() else set()
    k2_utc = _load_key_resrefs(k2_key, 2027) if k2_key.is_file() else set()
    k1_uti = _load_key_resrefs(k1_key, 2025) if k1_key.is_file() else set()
    k2_uti = _load_key_resrefs(k2_key, 2025) if k2_key.is_file() else set()

    issues = []

    if k1_utc and k2_utc:
        for zid, camps in sbx_srv.CAMP_BLUEPRINTS_BY_ZONE.items():
            z = sbx_mod.ZONE_BY_ID.get(zid)
            pool = k2_utc if (z and z.game_id == 'k2') else k1_utc
            for camp in camps:
                for tpl in camp['templates']:
                    if tpl.lower() not in pool:
                        issues.append(f'CAMP_BLUEPRINTS_BY_ZONE[{zid}].{camp["name"]}: missing UTC {tpl} ({z.game_id if z else "?"})')

        for zid, boss in sbx_srv.BOSS_BY_ZONE.items():
            z = sbx_mod.ZONE_BY_ID.get(zid)
            pool = k2_utc if (z and z.game_id == 'k2') else k1_utc
            for tpl in (boss[1], boss[2]):
                if tpl.lower() not in pool:
                    issues.append(f'BOSS_BY_ZONE[{zid}].{boss[0]}: missing UTC {tpl} ({z.game_id if z else "?"})')

        for camp in sbx_srv.DEFAULT_CAMPS:
            for tpl in camp['templates']:
                if tpl.lower() not in k1_utc:
                    issues.append(f'DEFAULT_CAMPS.{camp["name"]}: missing K1 UTC {tpl}')
                if tpl.lower() not in k2_utc:
                    issues.append(f'DEFAULT_CAMPS.{camp["name"]}: missing K2 UTC {tpl}')

        for tpl in (sbx_srv.DEFAULT_BOSS[1], sbx_srv.DEFAULT_BOSS[2]):
            if tpl.lower() not in k1_utc:
                issues.append(f'DEFAULT_BOSS: missing K1 UTC {tpl}')
            if tpl.lower() not in k2_utc:
                issues.append(f'DEFAULT_BOSS: missing K2 UTC {tpl}')

        for cls_k, items in sbx_srv.K2_STARTER_KITS.items():
            for tpl in items:
                if tpl.lower() not in k2_uti:
                    issues.append(f'K2_STARTER_KITS[{cls_k}]: missing K2 UTI {tpl}')

        for cls_k, items in sbx_srv.STARTER_KITS.items():
            for tpl in items:
                if tpl.lower() not in k1_uti:
                    issues.append(f'STARTER_KITS[{cls_k}]: missing K1 UTI {tpl}')

        for tpl, _lbl in sbx_srv.CHEST_LOOT_TABLE:
            if tpl.lower() not in k1_uti:
                issues.append(f'CHEST_LOOT_TABLE: missing K1 UTI {tpl}')
        for tpl, _lbl in sbx_srv.K2_CHEST_LOOT_TABLE:
            if tpl.lower() not in k2_uti:
                issues.append(f'K2_CHEST_LOOT_TABLE: missing K2 UTI {tpl}')

        all_utc = k1_utc | k2_utc
        for pl, fl in dq_mod.PLANET_FLAVOR.items():
            bt = str(fl.get('broker_tpl') or '').lower()
            if bt and bt not in all_utc:
                issues.append(f'PLANET_FLAVOR[{pl}].broker_tpl: missing UTC {bt}')
            for sname, _stitle, stpl in fl.get('suspects') or ():
                if str(stpl).lower() not in all_utc:
                    issues.append(f'PLANET_FLAVOR[{pl}].suspects[{sname}]: missing UTC {stpl}')

        if 'g_w_drkjdisbr001' not in k2_uti:
            issues.append('K2 Trayus Core reward g_w_drkjdisbr001 missing in K2 UTI table')

    # Route reachability to/from Ebon Hawk within <= 2 hops
    for z in sbx_mod.SANDBOX_ZONES:
        if z.zone_id == sbx_mod.EBON_HAWK_ZONE_ID:
            continue
        sp = sbx_mod.PLANET_SPACEPORT.get(z.planet, '')
        out_ok = sbx_mod.validate_travel_route(z.zone_id, sbx_mod.EBON_HAWK_ZONE_ID)[0] or (
            bool(sp) and sbx_mod.validate_travel_route(z.zone_id, sp)[0] and sbx_mod.validate_travel_route(sp, sbx_mod.EBON_HAWK_ZONE_ID)[0]
        )
        in_ok = sbx_mod.validate_travel_route(sbx_mod.EBON_HAWK_ZONE_ID, z.zone_id)[0] or (
            bool(sp) and sbx_mod.validate_travel_route(sbx_mod.EBON_HAWK_ZONE_ID, sp)[0] and sbx_mod.validate_travel_route(sp, z.zone_id)[0]
        )
        if not out_ok or not in_ok:
            issues.append(f'ROUTE[{z.zone_id}]: in_ok={in_ok}, out_ok={out_ok}, sp={sp}')

    return dict(
        zone_count=len(sbx_mod.SANDBOX_ZONES),
        k1_utc_count=len(k1_utc),
        k2_utc_count=len(k2_utc),
        k1_uti_count=len(k1_uti),
        k2_uti_count=len(k2_uti),
        issues=issues,
        passed=(len(issues) == 0),
    )


def _managed_ids_for(daemon) -> set[int]:
    ids: set[int] = set()
    for camp in (daemon.camps or ()):
        ids.update(int(mid) for mid in (camp.get('mobs') or ()))
    for pat in (daemon.patrols or ()):
        if pat.get('mob_id'):
            ids.add(int(pat['mob_id']))
    if daemon.boss and daemon.boss.get('id'):
        ids.add(int(daemon.boss['id']))
    if daemon.boss and daemon.boss.get('ward_guards'):
        ids.update(int(x) for x in daemon.boss['ward_guards'])
    if daemon.relic_rift and daemon.relic_rift.get('guards'):
        ids.update(int(x) for x in daemon.relic_rift['guards'].keys())
    return ids


def audit_single_zone(z: sbx_mod.SandboxZoneSpec, run_dir: Path, iso_k1: Path, iso_k2: Path) -> dict:
    """Boot 1 isolated dedicated shard for `z`, tick 4 steps, audit geometry/spawns/locks, then tear down."""
    t0 = time.monotonic()
    zone_dir = run_dir / f'zone_{z.zone_id}'
    zone_dir.mkdir(parents=True, exist_ok=True)
    cluster = None
    failures = []
    detail = dict(zone_id=z.zone_id, game_id=z.game_id, kind=z.kind, module=z.module_name or z.zone_id)
    try:
        udp_port = eng_mod.available_port(socket.SOCK_DGRAM)
        while 27000 <= udp_port <= 27045:
            udp_port = eng_mod.available_port(socket.SOCK_DGRAM)

        cfg = sbx_srv.SandboxServerConfig(
            server_name=f'Sweep-{z.zone_id}',
            port=udp_port,
            max_players=4,
            galaxy_mode='combined',
            zone_id=z.zone_id,
            bot_count=0,
            xp_multiplier=1.0,
            authoritative_vault=True,
            enforce_raid_level_gate=False,
            shard_port_span=4,
            single_port_mux=False,
        ).clean()

        cluster = sbx_clu.SandboxClusterCoordinator(
            ROOT, zone_dir / 'cluster', cfg,
            seed=9001, loopback_only=True, isolated_runtime=True,
            game_dir=iso_k1, k2_game_dir=iso_k2,
        )
        gw = cluster.boot_gateway()
        host = gw['host']
        daemon = gw['daemon']
        for _ in range(4):
            daemon.step()
            time.sleep(0.20)

        dump = host.state('dumpstate 1000') or {}
        want_mod = (z.module_name or z.zone_id).lower()
        got_mod = str(dump.get('module') or '').lower()
        if got_mod != want_mod:
            failures.append(f'module mismatch: got={got_mod!r}, want={want_mod!r}')

        if dump.get('paused') is not False:
            failures.append(f'paused={dump.get("paused")!r}')
        if dump.get('conversation') is not None:
            failures.append(f'conversation={dump.get("conversation")!r}')
        if dump.get('movie'):
            failures.append(f'movie={dump.get("movie")!r}')

        hub_pt = daemon.districts.get('hub_plaza')
        if not hub_pt or len(hub_pt) < 3:
            failures.append('missing districts["hub_plaza"]')
        else:
            sp = daemon._sandbox_op('safe_point', f'{hub_pt[0]:.2f}', f'{hub_pt[1]:.2f}', f'{hub_pt[2]:.2f}', '0.75')
            if not sp.get('ok'):
                failures.append(f'safe_point failed: {sp}')
            else:
                sx, sy, sz = float(sp['x']), float(sp['y']), float(sp['z'])
                if any(not math.isfinite(v) for v in (sx, sy, sz)):
                    failures.append(f'non-finite safe_point: {(sx, sy, sz)}')
                else:
                    dist = math.hypot(sx - float(hub_pt[0]), sy - float(hub_pt[1]))
                    detail['hub_snap_dist'] = round(dist, 2)
                    if dist > 15.0:
                        failures.append(f'hub_plaza safe_point drifted {dist:.1f}m')

        if daemon.last_give_error:
            failures.append(f'daemon.last_give_error={daemon.last_give_error!r}')

        terms = daemon.terminals or {}
        if z.zone_id == sbx_mod.EBON_HAWK_ZONE_ID:
            for req_t in ('galaxy_map', 'ebon_ramp'):
                if int((terms.get(req_t) or {}).get('id') or 0) <= 0:
                    failures.append(f'missing Ebon Hawk terminal {req_t}')
        elif z.kind in ('city', 'sanctuary', 'cantina') or (z.kind == 'hq' and z.is_hub):
            has_term = any(int((terms.get(r) or {}).get('id') or 0) > 0 for r in ('ops_board', 'kolto_tank', 'ebon_board'))
            if not has_term:
                failures.append(f'no interactive hub terminal spawned (terminals={list(terms.keys())})')
        elif z.kind == 'hq':
            if int((terms.get('local_transit') or {}).get('id') or 0) <= 0:
                failures.append(f'hq missing local_transit terminal (terminals={list(terms.keys())})')

        if z.kind in ('frontier', 'contested', 'wilds'):
            mob_count = sum(len(c.get('mobs') or ()) for c in (daemon.camps or ()))
            detail['camp_mobs'] = mob_count
            if mob_count < 1:
                failures.append('frontier/contested/wilds has 0 camp mobs')
            if not daemon.boss or int(daemon.boss.get('id') or 0) <= 0:
                failures.append('frontier/contested/wilds has no live world boss')
            else:
                try:
                    bst = daemon._sandbox_op('npc_status', int(daemon.boss['id']))
                    if int(bst.get('hp') or 0) <= 0:
                        failures.append(f'world boss hp <= 0 ({bst})')
                    detail['boss_hp'] = int(bst.get('hp') or 0)
                except RuntimeError as err:
                    failures.append(f'boss npc_status failed: {err}')

        if (z.is_safe_zone or z.kind in ('city', 'hq', 'sanctuary', 'cantina', 'ship')) and hub_pt:
            managed = _managed_ids_for(daemon)
            if daemon.leader_id:
                managed.add(int(daemon.leader_id))
            if daemon.player_id:
                managed.add(int(daemon.player_id))
            leaked_hostiles = []
            for obj in (dump.get('nearby') or ()):
                if not isinstance(obj, dict) or obj.get('type') != 'creature' or obj.get('dead'):
                    continue
                oid = int(obj.get('id') or 0)
                if oid in managed:
                    continue
                if obj.get('hostile') or obj.get('faction') == 1:
                    opos = obj.get('pos')
                    if isinstance(opos, (list, tuple)) and len(opos) >= 2:
                        d = math.hypot(float(opos[0]) - float(hub_pt[0]), float(opos[1]) - float(hub_pt[1]))
                        if d <= 25.0:
                            leaked_hostiles.append(dict(id=oid, name=obj.get('name'), dist=round(d, 1)))
            if leaked_hostiles:
                detail['leaked_hostiles'] = leaked_hostiles[:6]
                failures.append(f'{len(leaked_hostiles)} unmanaged hostiles within 25m of safe hub_plaza')

        if z.kind in ('raid', 'flashpoint'):
            if daemon.flashpoint is None:
                failures.append('raid/flashpoint missing daemon.flashpoint controller')

        detail['elapsed_s'] = round(time.monotonic() - t0, 2)
        detail['failures'] = failures
        detail['passed'] = (len(failures) == 0)
        return detail
    except Exception as err:
        detail['elapsed_s'] = round(time.monotonic() - t0, 2)
        detail['failures'] = [f'exception: {err}']
        detail['passed'] = False
        return detail
    finally:
        if cluster is not None:
            try:
                cluster.shutdown()
            except Exception:
                pass


def main():
    parser = argparse.ArgumentParser(description='Wave 2 Adversarial All-39-Zones Sweep')
    parser.add_argument('--zones', default='', help='Optional comma-separated zone_id subset')
    parser.add_argument('--static-only', action='store_true', help='Run Phase A static audit only')
    args = parser.parse_args()

    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8', errors='replace')
    os.environ['REONE_COOP_LOOPBACK'] = '1'

    static_res = run_static_audit(ROOT)
    print(
        f"[PHASE A STATIC] passed={static_res['passed']} | zones={static_res['zone_count']} | issues={len(static_res['issues'])}",
        flush=True,
    )
    for iss in static_res['issues']:
        print(f"  - {iss}", flush=True)

    if args.static_only:
        raise SystemExit(0 if static_res['passed'] else 1)

    if args.zones.strip():
        want = {x.strip().lower() for x in args.zones.split(',') if x.strip()}
        targets = [z for z in sbx_mod.SANDBOX_ZONES if z.zone_id.lower() in want]
    else:
        targets = list(sbx_mod.SANDBOX_ZONES)

    stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    run_dir = ROOT / 'local' / 'player2-engine-runs' / f'{stamp}-wave2-39zone-sweep'
    run_dir.mkdir(parents=True, exist_ok=True)
    iso_k1 = mmo_h._build_isolated_game_dir(ROOT / 'test-install', run_dir / 'isolated-k1')
    iso_k2 = mmo_h._build_isolated_game_dir(ROOT / 'games' / 'k2', run_dir / 'isolated-k2')

    zone_results = []
    for idx, z in enumerate(targets, start=1):
        res = audit_single_zone(z, run_dir, iso_k1, iso_k2)
        zone_results.append(res)
        tag = 'PASS' if res['passed'] else 'FAIL'
        print(
            f"[{idx:02d}/{len(targets):02d}] {tag} {z.zone_id:15s} ({z.game_id}/{z.kind:10s}) {res.get('elapsed_s', 0):.1f}s "
            f"{'' if res['passed'] else '-> ' + '; '.join(res['failures'])}",
            flush=True,
        )

    passed_count = sum(1 for r in zone_results if r['passed'])
    failed_zones = [r for r in zone_results if not r['passed']]
    report = dict(
        version='v0.7.0-wave2',
        timestamp_utc=datetime.now(timezone.utc).isoformat(),
        static=static_res,
        live_total=len(zone_results),
        live_passed=passed_count,
        live_failed=len(failed_zones),
        passed=bool(static_res['passed'] and len(failed_zones) == 0),
        zones=zone_results,
    )
    SCRATCH_REPORT.parent.mkdir(parents=True, exist_ok=True)
    SCRATCH_REPORT.write_text(json.dumps(report, indent=2), encoding='utf-8')
    print(
        f"\n[SUMMARY] static_issues={len(static_res['issues'])} | live={passed_count}/{len(zone_results)} PASS | passed={report['passed']}",
        flush=True,
    )
    raise SystemExit(0 if report['passed'] else 1)


if __name__ == '__main__':
    main()
    os._exit(0)
