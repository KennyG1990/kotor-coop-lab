"""GEARCHECK-1 (#270): Darth Malak's Stasis Field is a lethal Stasis check (tier II), answered by a Stasis Dampener."""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
for p in (ROOT, ROOT / 'tests'):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

from kotor_player2 import boss_checks as checks_mod  # noqa: E402
from kotor_player2 import flashpoint as fp_mod  # noqa: E402
from kotor_player2.crafting.catalog import AUGMENT_ESSENCES  # noqa: E402
from kotor_player2.crafting.rules_crystals import check_essence_fit_cap  # noqa: E402
from test_raid3_legendary_cadence import _FakeDaemon, _FakeHost, _make_clients  # noqa: E402

DAMPENED = ('Hero1', 'Hero2')


class _StasisHost(_FakeHost):
    """Answers a Stasis check the way the engine does: Hero1 and Hero2 wear crafted stasis dampeners."""

    def __init__(self, clients=()):
        super().__init__(clients)
        self.killed = []

    def sandbox_op(self, op, *args):
        if op == 'aoe_resolve' and 'check:paralysis' in [str(a) for a in args]:
            self.ops.append((op, args))
            names = [(c.get('guest') or {}).get('name') for c in self._clients]
            return {'ok': True, 'hit': [], 'inside': names, 'protected': [n for n in names if n in DAMPENED],
                    'unprotected': [n for n in names if n not in DAMPENED], 'uncrafted': []}
        if op == 'kill':
            self.ops.append((op, args))
            self.killed.append(int(args[0]))
            return {'ok': True, 'dead': True}
        return super().sandbox_op(op, *args)


def _malak(checks_on=True):
    clients = _make_clients(4)
    d = _FakeDaemon('raid_star_forge', 'combined', clients=clients)
    d.host = _StasisHost(clients)
    d.config.boss_gear_checks = checks_on
    sf = fp_mod.StarForgeRaidEncounterManager(d)
    sf._start_stage3()
    by_id = {int(sf.boss_id): {'dead': False, 'hp': 30000, 'maxhp': 30000, 'position': (17.4, 20.0, 0.0)}}
    return d, sf, by_id, clients


def test_the_stasis_check_reads_paralysis_immunity():
    assert checks_mod.check_effect('stasis') == 'check:paralysis'
    assert checks_mod.BOSS_CHECKS['malak'] == dict(tier=2, checks=('stasis', 'flame'))


def test_the_dampener_is_a_bound_armour_and_implant_ward():
    spec = AUGMENT_ESSENCES['stasis_dampener']
    assert spec['prop'] == {'kind': 'immunity', 'subtype': 'paralysis'}
    assert spec['families'] == ('armor', 'implant')
    assert spec['ward'] and spec['bind_on_pickup']
    ok, err, add = check_essence_fit_cap([{'kind': 'ac_bonus', 'value': 4}], 'stasis_dampener', frame_key='armor')
    assert ok, err
    assert add == [{'kind': 'immunity', 'subtype': 'paralysis'}]


def test_the_dampener_drops_from_tier_i_bosses_level_10_and_up():
    assert 'stasis_dampener' not in checks_mod.wards_dropped_by(9)
    assert 'stasis_dampener' in checks_mod.wards_dropped_by(10)
    assert 'mind_ward' not in checks_mod.wards_dropped_by(10)


def test_malak_names_the_threat_when_he_rises():
    d, _sf, _b, _c = _malak()
    assert any('only a stasis dampener holds' in m for m in d.messages)
    d_off, _s, _b2, _c2 = _malak(checks_on=False)
    assert not any('stasis dampener' in m for m in d_off.messages)


def test_stasis_field_is_warned_25_s_in_and_kills_only_the_undampened():
    d, sf, by_id, clients = _malak()
    sf.tick(by_id, clients, 200.0)
    sf.tick(by_id, clients, 224.0)
    assert not any(fp_mod.MALAK_STASIS_WARNING in m for m in d.messages)
    sf.tick(by_id, clients, 225.5)
    assert any(fp_mod.MALAK_STASIS_WARNING in m for m in d.messages)
    mark = next(r for r in sf.telegraphs.active.values() if r.get('label') == 'Stasis Field')
    assert mark['effect_kind'] == 'check:paralysis'
    sf.tick(by_id, clients, 229.0)
    assert sorted(d.host.killed) == [102, 103]
    assert sf.last_check['killed'] == ['Hero3', 'Hero4']
    said = ' '.join(d.messages)
    assert 'The stasis field crushes Hero3 and Hero4.' in said
    assert 'Hero1 and Hero2 hold firm.' in said


def test_no_stasis_field_once_revan_takes_over():
    d, sf, by_id, clients = _malak()
    sf.revan_phase = 'boss'
    for t in (200.0, 230.0, 300.0):
        sf.tick(by_id, clients, t)
    assert not any(fp_mod.MALAK_STASIS_WARNING in m for m in d.messages)


def test_no_stasis_field_with_checks_off():
    d, sf, by_id, clients = _malak(checks_on=False)
    for t in (200.0, 230.0, 300.0):
        sf.tick(by_id, clients, t)
    assert not any(fp_mod.MALAK_STASIS_WARNING in m for m in d.messages)
    assert d.host.killed == []
