"""Deterministic Multi-Client Replication & Frame-Sync Telemetry Analyzer (SYNC-1).

Evaluates recorded `coopdump` time-series snapshots across N clients (e.g., 4..16 players)
without relying on screenshots:
  - 3D position accuracy (`localPos` vs replicated host `pos`)
  - Cross-observer position consensus (spread between observer A and observer B seeing target T)
  - Facing-angle replication (`localFacing` vs replicated host `facing`)
  - Animation clip parity, `animSerial` advancement, and `animSpeed` consensus
  - Hit point (`localHp` vs `hp`) and `localDead` parity
"""
from __future__ import annotations

import math
from typing import Any


DEFAULT_THRESHOLDS: dict[str, float] = {
    'min_pairs_observed': 1,
    'p95_local_vs_server_pos_drift_m': 0.50,
    'max_settled_pos_drift_m': 0.35,
    'p95_cross_observer_pos_spread_m': 0.80,
    'max_settled_cross_observer_pos_spread_m': 0.35,
    'p95_facing_drift_deg': 15.0,
    'min_anim_match_rate': 0.75,
    'min_pair_anim_match_rate': 0.50,
    'min_hp_match_rate': 1.0,
}


def dist3(a: list[float] | tuple[float, float, float], b: list[float] | tuple[float, float, float]) -> float:
    """Euclidean distance between two 3D vectors."""
    return math.sqrt(sum((float(a[i]) - float(b[i])) ** 2 for i in range(3)))


def shortest_angle_deg(a_rad: float, b_rad: float) -> float:
    """Absolute shortest angular difference in degrees in [0, 180]."""
    delta = (float(a_rad) - float(b_rad)) % (2.0 * math.pi)
    if delta > math.pi:
        delta -= 2.0 * math.pi
    return abs(math.degrees(delta))


def _quantile(sorted_vals: list[float], q: float) -> float:
    if not sorted_vals:
        return 0.0
    if len(sorted_vals) == 1:
        return float(sorted_vals[0])
    idx = min(len(sorted_vals) - 1, max(0, int(math.ceil(q * len(sorted_vals)) - 1)))
    return float(sorted_vals[idx])


def _summary(values: list[float]) -> dict[str, Any]:
    if not values:
        return {'count': 0, 'mean': 0.0, 'p95': 0.0, 'max': 0.0}
    s = sorted(float(v) for v in values)
    return {
        'count': len(s),
        'mean': round(sum(s) / len(s), 4),
        'p95': round(_quantile(s, 0.95), 4),
        'max': round(s[-1], 4),
    }


def _index_objects_by_id(coopdump: dict[str, Any]) -> dict[int, dict[str, Any]]:
    out: dict[int, dict[str, Any]] = {}
    for obj in (coopdump or {}).get('objects') or ():
        if isinstance(obj, dict) and obj.get('id') is not None:
            try:
                out[int(obj['id'])] = obj
            except (TypeError, ValueError):
                continue
    return out


def evaluate_sync_timeline(
    samples: list[dict[str, Any]],
    *,
    thresholds: dict[str, float] | None = None,
) -> dict[str, Any]:
    """Compute cross-client replication accuracy & consensus over a recorded timeline.

    Expected sample shape:
      {
        "t": 0.25,
        "phase": "settled" | "moving" | ...,
        "clients": {
          "Alpha": {"host_id": 123, "coopdump": {...}},
          ...
        }
      }
    """
    cfg = dict(DEFAULT_THRESHOLDS)
    if thresholds:
        cfg.update({str(k): float(v) for k, v in thresholds.items()})

    local_vs_server_pos: list[float] = []
    settled_local_vs_server_pos: list[float] = []
    cross_observer_pos_spread: list[float] = []
    settled_cross_observer_pos_spread: list[float] = []
    facing_drifts_deg: list[float] = []
    anim_speed_spreads: list[float] = []
    tick_spreads: list[float] = []

    worst_spread_val = -1.0
    worst_spread_sample: dict[str, Any] | None = None
    worst_settled_spread_val = -1.0
    worst_settled_spread_sample: dict[str, Any] | None = None

    anim_checks_total = 0
    anim_checks_matched = 0
    hp_checks_total = 0
    hp_checks_matched = 0

    pair_stats: dict[str, dict[str, Any]] = {}
    last_anim_serial: dict[str, int] = {}
    target_anims_observed: dict[str, set[str]] = {}
    total_serial_bumps = 0

    for sample in samples:
        phase = str(sample.get('phase') or '').strip().lower()
        clients_map = sample.get('clients') or {}
        host_ids: dict[str, int] = {}
        indexed_dumps: dict[str, dict[int, dict[str, Any]]] = {}
        sample_ticks: dict[str, int] = {}

        for cname, cdata in clients_map.items():
            if not isinstance(cdata, dict):
                continue
            hid = int(cdata.get('host_id') or 0)
            if hid <= 0:
                continue
            cd = cdata.get('coopdump') or {}
            host_ids[cname] = hid
            indexed_dumps[cname] = _index_objects_by_id(cd)
            tval = int(cd.get('tick') or 0)
            if tval > 0:
                sample_ticks[cname] = tval

        if len(sample_ticks) >= 2:
            vals = list(sample_ticks.values())
            tick_spreads.append(float(max(vals) - min(vals)))

        # Per target: collect all remote observers' views at this sample instant
        for target_name, target_hid in host_ids.items():
            observer_local_positions: list[list[float]] = []
            observer_anim_speeds: list[float] = []
            target_obs_reps: list[tuple[str, dict[str, Any]]] = []

            for obs_name, obs_objs in indexed_dumps.items():
                if obs_name == target_name:
                    continue
                rep = obs_objs.get(target_hid)
                if not rep or 'pos' not in rep or 'localPos' not in rep:
                    continue

                pair_key = f'{obs_name}->{target_name}'
                ps = pair_stats.setdefault(
                    pair_key,
                    {
                        'samples': 0,
                        'pos_drifts': [],
                        'facing_drifts_deg': [],
                        'anim_total': 0,
                        'anim_match': 0,
                        'hp_total': 0,
                        'hp_match': 0,
                        'serial_bumps': 0,
                        'anims': set(),
                    },
                )
                ps['samples'] += 1

                pos = rep['pos']
                local_pos = rep['localPos']
                observer_local_positions.append([float(local_pos[0]), float(local_pos[1]), float(local_pos[2])])
                target_obs_reps.append((obs_name, rep))

                drift_m = dist3(local_pos, pos)
                local_vs_server_pos.append(drift_m)
                ps['pos_drifts'].append(drift_m)
                if phase == 'settled':
                    settled_local_vs_server_pos.append(drift_m)

                if 'facing' in rep and 'localFacing' in rep:
                    fdeg = shortest_angle_deg(float(rep['facing']), float(rep['localFacing']))
                    facing_drifts_deg.append(fdeg)
                    ps['facing_drifts_deg'].append(fdeg)

                anim_name = str(rep.get('anim') or '').strip().lower()
                local_anim = str(rep.get('localAnim') or '').strip().lower()
                if anim_name or local_anim:
                    anim_checks_total += 1
                    ps['anim_total'] += 1
                    if anim_name and local_anim and anim_name == local_anim:
                        anim_checks_matched += 1
                        ps['anim_match'] += 1
                    if local_anim:
                        ps['anims'].add(local_anim)
                        target_anims_observed.setdefault(target_name, set()).add(local_anim)
                    if anim_name:
                        target_anims_observed.setdefault(target_name, set()).add(anim_name)

                if rep.get('animSerial') is not None:
                    serial = int(rep['animSerial'])
                    prev = last_anim_serial.get(pair_key)
                    if prev is not None and serial > prev:
                        ps['serial_bumps'] += 1
                        total_serial_bumps += 1
                    last_anim_serial[pair_key] = serial

                if rep.get('animSpeed') is not None:
                    observer_anim_speeds.append(float(rep['animSpeed']))

                if 'hp' in rep and 'localHp' in rep:
                    hp_checks_total += 1
                    ps['hp_total'] += 1
                    hp_ok = int(rep['hp']) == int(rep['localHp']) and bool(rep.get('dead', False)) == bool(
                        rep.get('localDead', False)
                    )
                    if hp_ok:
                        hp_checks_matched += 1
                        ps['hp_match'] += 1

            if len(observer_local_positions) >= 2:
                max_spread = 0.0
                for i in range(len(observer_local_positions)):
                    for j in range(i + 1, len(observer_local_positions)):
                        d = dist3(observer_local_positions[i], observer_local_positions[j])
                        if d > max_spread:
                            max_spread = d
                cross_observer_pos_spread.append(max_spread)
                if max_spread > worst_spread_val or (phase == 'settled' and max_spread > worst_settled_spread_val):
                    snap_rec = {
                        't': sample.get('t'),
                        'phase': phase,
                        'target': target_name,
                        'spread_m': round(max_spread, 4),
                        'observers': {
                            obs_n: {
                                'tick': int(sample_ticks.get(obs_n) or 0),
                                'pos': [round(float(x), 4) for x in r['pos']],
                                'localPos': [round(float(x), 4) for x in r['localPos']],
                                'anim': str(r.get('anim') or ''),
                                'localAnim': str(r.get('localAnim') or ''),
                            }
                            for obs_n, r in target_obs_reps
                        },
                    }
                    if max_spread > worst_spread_val:
                        worst_spread_val = max_spread
                        worst_spread_sample = snap_rec
                    if phase == 'settled' and max_spread > worst_settled_spread_val:
                        worst_settled_spread_val = max_spread
                        worst_settled_spread_sample = snap_rec
                if phase == 'settled':
                    settled_cross_observer_pos_spread.append(max_spread)

            if len(observer_anim_speeds) >= 2:
                anim_speed_spreads.append(max(observer_anim_speeds) - min(observer_anim_speeds))

    anim_match_rate = round(anim_checks_matched / anim_checks_total, 4) if anim_checks_total else 0.0
    hp_match_rate = round(hp_checks_matched / hp_checks_total, 4) if hp_checks_total else 0.0

    pos_stats = _summary(local_vs_server_pos)
    settled_pos_stats = _summary(settled_local_vs_server_pos)
    spread_stats = _summary(cross_observer_pos_spread)
    settled_spread_stats = _summary(settled_cross_observer_pos_spread)
    facing_stats = _summary(facing_drifts_deg)
    speed_spread_stats = _summary(anim_speed_spreads)
    tick_spread_stats = _summary(tick_spreads)

    failures: list[str] = []
    if len(pair_stats) < int(cfg['min_pairs_observed']):
        failures.append(
            f"pairs_observed={len(pair_stats)} < min_pairs_observed={int(cfg['min_pairs_observed'])}"
        )
    if pos_stats['count'] == 0:
        failures.append('no replicated position samples observed')
    elif pos_stats['p95'] > cfg['p95_local_vs_server_pos_drift_m']:
        failures.append(
            f"local_vs_server_pos_drift p95={pos_stats['p95']:.3f}m > {cfg['p95_local_vs_server_pos_drift_m']:.3f}m"
        )
    if settled_pos_stats['count'] > 0 and settled_pos_stats['max'] > cfg['max_settled_pos_drift_m']:
        failures.append(
            f"settled_pos_drift max={settled_pos_stats['max']:.3f}m > {cfg['max_settled_pos_drift_m']:.3f}m"
        )
    if spread_stats['count'] > 0 and spread_stats['p95'] > cfg['p95_cross_observer_pos_spread_m']:
        failures.append(
            f"cross_observer_pos_spread p95={spread_stats['p95']:.3f}m > {cfg['p95_cross_observer_pos_spread_m']:.3f}m"
        )
    if (
        settled_spread_stats['count'] > 0
        and settled_spread_stats['max'] > cfg['max_settled_cross_observer_pos_spread_m']
    ):
        failures.append(
            f"settled_cross_observer_pos_spread max={settled_spread_stats['max']:.3f}m > {cfg['max_settled_cross_observer_pos_spread_m']:.3f}m"
        )
    if facing_stats['count'] > 0 and facing_stats['p95'] > cfg['p95_facing_drift_deg']:
        failures.append(
            f"facing_drift p95={facing_stats['p95']:.2f}deg > {cfg['p95_facing_drift_deg']:.2f}deg"
        )
    if anim_checks_total == 0 or anim_match_rate < cfg['min_anim_match_rate']:
        failures.append(f"anim_match_rate={anim_match_rate:.3f} < {cfg['min_anim_match_rate']:.3f}")
    for pk, ps in sorted(pair_stats.items()):
        if ps['anim_total'] > 0:
            rate = ps['anim_match'] / ps['anim_total']
            if rate < cfg['min_pair_anim_match_rate']:
                failures.append(
                    f"pair {pk} anim_match_rate={rate:.3f} < {cfg['min_pair_anim_match_rate']:.3f}"
                )
    if hp_checks_total == 0 or hp_match_rate < cfg['min_hp_match_rate']:
        failures.append(f"hp_match_rate={hp_match_rate:.3f} < {cfg['min_hp_match_rate']:.3f}")

    per_pair_out: dict[str, dict[str, Any]] = {}
    for pk, ps in sorted(pair_stats.items()):
        per_pair_out[pk] = {
            'samples': ps['samples'],
            'pos_drift_m': _summary(ps['pos_drifts']),
            'facing_drift_deg': _summary(ps['facing_drifts_deg']),
            'anim_match_rate': round(ps['anim_match'] / ps['anim_total'], 4) if ps['anim_total'] else 0.0,
            'hp_match_rate': round(ps['hp_match'] / ps['hp_total'], 4) if ps['hp_total'] else 0.0,
            'serial_bumps': ps['serial_bumps'],
            'anims': sorted(ps['anims']),
        }

    return {
        'ok': len(failures) == 0,
        'failures': failures,
        'sample_count': len(samples),
        'pairs_observed': len(pair_stats),
        'metrics': {
            'local_vs_server_pos_drift_m': pos_stats,
            'settled_local_vs_server_pos_drift_m': settled_pos_stats,
            'cross_observer_pos_spread_m': spread_stats,
            'settled_cross_observer_pos_spread_m': settled_spread_stats,
            'facing_drift_deg': facing_stats,
            'anim_match_rate': anim_match_rate,
            'anim_checks': anim_checks_total,
            'anim_serial_bumps': total_serial_bumps,
            'anim_speed_spread': speed_spread_stats,
            'observer_tick_spread': tick_spread_stats,
            'worst_spread_sample': worst_spread_sample,
            'worst_settled_spread_sample': worst_settled_spread_sample,
            'hp_match_rate': hp_match_rate,
            'hp_checks': hp_checks_total,
            'target_anims_observed': {k: sorted(v) for k, v in sorted(target_anims_observed.items())},
        },
        'thresholds': cfg,
        'per_pair': per_pair_out,
    }
