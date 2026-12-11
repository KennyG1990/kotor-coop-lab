"""RAID-3 Phase 2: holodeck boss projections act on the shared legendary cadence.

Acceptance: 1 player sees exactly one legendary action per 9 s cycle and 4 players see up to three; the pool is never
overspent; the log shows cost and remaining points."""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from kotor_player2 import flashpoint as fp_mod  # noqa: E402
from kotor_player2.mmo_raids import HolodeckPracticeManager  # noqa: E402


class _Daemon:
    def __init__(self):
        self.ops = []
        self.said = []
        self.admin = []

    def _sandbox_op(self, *args):
        self.ops.append(args)
        return {'ok': True}

    def _say(self, text):
        self.said.append(text)

    def _callout(self, seen, admin=''):   # #268: players hear plain words, admins the raw line
        self._say(seen)
        if admin:
            self.admin.append(admin)


def _session(players: int):
    mgr = HolodeckPracticeManager()
    participants = {f'P{i}': {'gid': 100 + i, 'max_hp': 300} for i in range(players)}
    mgr.session = {
        'participants': participants,
        'mobs': {900: {'id': 900, 'name': 'Holo Malak', 'pos': (0.0, 0.0, 0.0), 'telegraph_kind': 'boss',
                       'next_telegraph_at': 1.8, 'tg_step': 0}},
        'telegraphs': [], 'telegraphs_dodged': 0, 'telegraphs_hit': 0,
    }
    clients = {100 + i: {'guest': {'id': 100 + i, 'position': (5.0 + i, 0.0, 0.0)}} for i in range(players)}
    return mgr, clients


def _run(players: int, until: float = 1.8 + 9.0 * 4, step: float = 0.25):
    mgr, clients = _session(players)
    d = _Daemon()
    t = 0.0
    fired = []
    while t < until:
        before = len(mgr.session['telegraphs'])
        mgr._tick_telegraphs(d, clients, t)
        new = mgr.session['telegraphs'][before:] if len(mgr.session['telegraphs']) > before else []
        fired.extend((t, tg) for tg in new)
        t = round(t + step, 4)
    return mgr, d, fired


def _per_cycle(fired, start=1.8):
    cycles: dict[int, list] = {}
    for t, tg in fired:
        cycles.setdefault(int((t - start + 1e-9) // fp_mod.LEGENDARY_CYCLE_SEC), []).append(tg)
    return cycles


def test_a_solo_player_sees_exactly_one_action_per_cycle():
    _mgr, d, fired = _run(1)
    cycles = _per_cycle(fired)
    assert sorted(cycles) == [0, 1, 2, 3]
    assert all(len(v) == 1 for v in cycles.values())
    assert d.said and all(s.startswith('Holo Malak uses ') and '[' not in s for s in d.said)
    assert len(d.admin) == len(d.said)
    assert all(a.startswith('[LEGENDARY] Holo Malak uses') and 'pts left)' in a for a in d.admin)


def test_four_players_see_up_to_three_and_the_pool_is_never_overspent():
    _mgr, d, fired = _run(4)
    cycles = _per_cycle(fired)
    assert max(len(v) for v in cycles.values()) >= 2
    for tgs in cycles.values():
        assert len(tgs) <= 3
        assert sum(tg['cost'] for tg in tgs) <= fp_mod.LEGENDARY_MAX_POINTS
    assert len(d.said) == len(fired)


def test_no_heavy_action_starts_over_a_live_heavy_one():
    _mgr, _d, fired = _run(4)
    heavy = [(t, tg) for t, tg in fired if tg['cost'] >= fp_mod.LEGENDARY_HEAVY_COST_THRESHOLD]
    for (t1, a), (t2, _b) in zip(heavy, heavy[1:]):
        assert t2 >= a['resolve_at'] - 1e-6


def test_nobody_active_means_no_action():
    mgr, clients = _session(2)
    for p in mgr.session['participants'].values():
        p['knocked_out'] = True
    d = _Daemon()
    for i in range(80):
        mgr._tick_telegraphs(d, clients, i * 0.5)
    assert mgr.session['telegraphs'] == [] and d.said == []


def test_the_cleave_is_aimed_at_a_participant():
    _mgr, _d, fired = _run(1)
    cone = next(tg for _t, tg in fired if tg['shape'] == 'cone')
    assert abs(cone['facing_deg']) < 1.0           # P0 stands on +x from the boss
    assert cone['arc_deg'] == 95.0
