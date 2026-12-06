"""Unit & Negative Tests for SYNC-1 Deterministic Frame-Sync Telemetry Analyzer."""
from __future__ import annotations

import copy
import math
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from kotor_player2.sync_telemetry import evaluate_sync_timeline, shortest_angle_deg  # noqa: E402


def _make_clean_4client_timeline() -> list[dict]:
    names = ['Alpha', 'Bravo', 'Charlie', 'Delta']
    host_ids = {'Alpha': 101, 'Bravo': 102, 'Charlie': 103, 'Delta': 104}
    timeline = []
    specs = [
        (0.0, 'settled', 0.0, 'pause1', 1),
        (0.25, 'moving', 1.2, 'run', 2),
        (0.50, 'moving', 2.4, 'run', 2),
        (1.00, 'settled', 3.0, 'pause1', 3),
    ]
    for t, phase, dx, clip, serial in specs:
        truth = {
            'Alpha': ([10.0 + dx, 5.0, 0.0], 0.5, clip, serial, 40),
            'Bravo': ([12.0, 6.0 + dx * 0.5, 0.0], 1.57, clip, serial, 32),
            'Charlie': ([14.0, 5.0, 0.0], 3.10, 'pause1', 1, 28),
            'Delta': ([16.0, 5.0, 0.0], -1.5, 'pause1', 1, 44),
        }
        clients_entry = {}
        for obs in names:
            objs = []
            for tgt in names:
                if obs == tgt:
                    continue
                pos, fac, tclip, tser, hp = truth[tgt]
                objs.append({
                    'id': host_ids[tgt],
                    'pos': list(pos),
                    'localPos': [pos[0] + 0.02, pos[1] - 0.01, pos[2]],
                    'facing': fac,
                    'localFacing': fac + 0.03,
                    'anim': tclip,
                    'localAnim': tclip,
                    'animSerial': tser,
                    'animSpeed': 1.0,
                    'hp': hp,
                    'localHp': hp,
                    'dead': False,
                    'localDead': False,
                })
            clients_entry[obs] = {'host_id': host_ids[obs], 'coopdump': {'objects': objs}}
        timeline.append({'t': t, 'phase': phase, 'clients': clients_entry})
    return timeline


def test_shortest_angle_deg_wraps_cleanly():
    assert shortest_angle_deg(0.0, 0.0) == 0.0
    assert math.isclose(shortest_angle_deg(0.1, 2.0 * math.pi - 0.1), math.degrees(0.2), rel_tol=1e-6)
    assert math.isclose(shortest_angle_deg(-math.pi, math.pi), 0.0, abs_tol=1e-6)


def test_clean_4client_timeline_passes_all_metrics():
    res = evaluate_sync_timeline(_make_clean_4client_timeline())
    assert res['ok'] is True, res['failures']
    assert res['pairs_observed'] == 12
    assert res['metrics']['anim_match_rate'] == 1.0
    assert res['metrics']['hp_match_rate'] == 1.0
    assert res['metrics']['anim_serial_bumps'] > 0
    assert res['metrics']['local_vs_server_pos_drift_m']['max'] < 0.05
    assert res['metrics']['settled_cross_observer_pos_spread_m']['max'] == 0.0
    assert res['metrics']['facing_drift_deg']['p95'] < 2.5


def test_negative_position_drift_is_rejected():
    tl = _make_clean_4client_timeline()
    for s in tl:
        for obj in s['clients']['Bravo']['coopdump']['objects']:
            if obj['id'] == 101:
                obj['localPos'][0] += 1.8
    res = evaluate_sync_timeline(tl)
    assert res['ok'] is False
    assert any('pos_drift' in f for f in res['failures'])


def test_negative_cross_observer_settled_divergence_is_rejected():
    tl = _make_clean_4client_timeline()
    for s in tl:
        if s['phase'] == 'settled':
            for obj in s['clients']['Charlie']['coopdump']['objects']:
                if obj['id'] == 101:
                    obj['localPos'][1] += 2.0
                    obj['pos'][1] += 2.0
    res = evaluate_sync_timeline(tl)
    assert res['ok'] is False
    assert any('settled_cross_observer_pos_spread' in f for f in res['failures'])


def test_negative_facing_drift_is_rejected():
    tl = _make_clean_4client_timeline()
    for s in tl:
        for obj in s['clients']['Delta']['coopdump']['objects']:
            if obj['id'] == 101:
                obj['localFacing'] += math.radians(60.0)
    res = evaluate_sync_timeline(tl)
    assert res['ok'] is False
    assert any('facing_drift' in f for f in res['failures'])


def test_negative_frozen_animation_is_rejected():
    tl = _make_clean_4client_timeline()
    for s in tl:
        for obj in s['clients']['Bravo']['coopdump']['objects']:
            obj['anim'] = 'run'
            obj['localAnim'] = 'pause1'
    res = evaluate_sync_timeline(tl)
    assert res['ok'] is False
    assert any('anim_match_rate' in f for f in res['failures'])


def test_negative_hp_desync_is_rejected():
    tl = _make_clean_4client_timeline()
    tl[-1]['clients']['Bravo']['coopdump']['objects'][0]['localHp'] = 99
    res = evaluate_sync_timeline(tl)
    assert res['ok'] is False
    assert any('hp_match_rate' in f for f in res['failures'])
