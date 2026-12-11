"""GEARCHECK-1 (#270): Darth Traya's Mind Shatter is a lethal Mind check, warned 3 s ahead."""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
for p in (ROOT, ROOT / 'tests'):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

from kotor_player2 import boss_checks as checks_mod  # noqa: E402
from kotor_player2 import flashpoint as fp_mod  # noqa: E402
from test_raid3_legendary_cadence import _FakeDaemon, _FakeHost, _make_clients  # noqa: E402

WARDED = ('Hero1', 'Hero2')


class _CheckHost(_FakeHost):
    """Answers a Mind check the way the engine does: Hero1 and Hero2 wear crafted mind wards."""

    def __init__(self, clients=()):
        super().__init__(clients)
        self.killed = []

    def sandbox_op(self, op, *args):
        if op == 'aoe_resolve' and 'check:mind' in [str(a) for a in args]:
            self.ops.append((op, args))
            names = [(c.get('guest') or {}).get('name') for c in self._clients]
            return {'ok': True, 'hit': [], 'inside': names, 'protected': [n for n in names if n in WARDED],
                    'unprotected': [n for n in names if n not in WARDED], 'uncrafted': []}
        if op == 'kill':
            self.ops.append((op, args))
            self.killed.append(int(args[0]))
            return {'ok': True, 'dead': True}
        return super().sandbox_op(op, *args)


def _traya(checks_on=True):
    clients = _make_clients(4)
    d = _FakeDaemon('raid_trayus', 'combined', clients=clients)
    d.host = _CheckHost(clients)
    d.config.boss_gear_checks = checks_on
    tr = fp_mod.TrayusCoreRaidEncounterManager(d)
    tr._start_stage3()
    by_id = {int(tr.boss_id): {'dead': False, 'hp': 30000, 'maxhp': 30000, 'position': (17.4, 20.0, 0.0)}}
    return d, tr, by_id, clients


def test_traya_names_the_threat_when_she_awakens():
    d, _tr, _by_id, _c = _traya()
    assert any('only a mind ward holds' in m for m in d.messages)
    d_off, _t, _b, _c2 = _traya(checks_on=False)
    assert not any('mind ward' in m for m in d_off.messages)


def test_mind_shatter_is_warned_25_s_in_and_kills_only_the_unwarded():
    d, tr, by_id, clients = _traya()
    tr.tick(by_id, clients, 200.0)                       # her fight starts: the first scream is 25 s away
    tr.tick(by_id, clients, 224.0)
    assert not any(fp_mod.TRAYA_MIND_WARNING in m for m in d.messages)
    tr.tick(by_id, clients, 225.5)
    assert any(fp_mod.TRAYA_MIND_WARNING in m for m in d.messages)
    mark = next(r for r in tr.telegraphs.active.values() if r.get('label') == 'Mind Shatter')
    assert mark['effect_kind'] == 'check:mind'
    assert mark['radius'] == fp_mod.TRAYA_MIND_RADIUS_M
    assert abs((mark['resolve_at'] - 225.5) * 1000 - checks_mod.TELEGRAPH_MS) < 1

    tr.tick(by_id, clients, 229.0)                       # 3 s later it lands
    assert sorted(d.host.killed) == [102, 103]           # Hero3 and Hero4's guest ids
    assert tr.last_check['killed'] == ['Hero3', 'Hero4']
    assert tr.last_check['protected'] == ['Hero1', 'Hero2']
    said = ' '.join(d.messages)
    assert 'The scream shatters the minds of Hero3 and Hero4.' in said
    assert 'Hero1 and Hero2 hold firm.' in said
    assert not [m for m in d.messages if m.startswith('[CHECK]')]     # raw lines are for admins only
    assert fp_mod.TRAYA_MIND_EVERY_SEC[0] <= tr.mind_check.next_at - 225.5 <= fp_mod.TRAYA_MIND_EVERY_SEC[1]


def test_no_mind_shatter_with_checks_off():
    d, tr, by_id, clients = _traya(checks_on=False)
    for t in (200.0, 230.0, 260.0, 300.0):
        tr.tick(by_id, clients, t)
    assert not any(fp_mod.TRAYA_MIND_WARNING in m for m in d.messages)
    assert d.host.killed == []


def test_the_mind_ward_drops_from_tier_ii_and_traya_is_tier_iii():
    assert 'mind_ward' in checks_mod.wards_dropped_by(30)
    assert 'mind_ward' not in checks_mod.wards_dropped_by(29)
    assert checks_mod.BOSS_CHECKS['traya'] == dict(tier=3, checks=('mind',))
