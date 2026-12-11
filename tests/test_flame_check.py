"""GEARCHECK-1 (#270): Darth Malak's Plasma Vent, a Flame check (fire resistance 10 from crafted gear) answered by a
Heat-Sink Weave. With his Stasis Field it gives Star Forge Malak (tier II) his full two checks."""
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

HEAT_SUNK = ('Hero2', 'Hero3')


class _ForgeHost(_FakeHost):
    """Answers Malak's checks the way the engine does: Hero2 and Hero3 wear crafted heat-sink weaves; nobody wears a
    stasis dampener."""

    def __init__(self, clients=()):
        super().__init__(clients)
        self.killed = []
        self.effects = []

    def sandbox_op(self, op, *args):
        if op == 'aoe_resolve' and any(str(a).startswith('check:') for a in args):
            self.ops.append((op, args))
            self.effects.extend(str(a) for a in args if str(a).startswith('check:'))
            names = [(c.get('guest') or {}).get('name') for c in self._clients]
            safe = HEAT_SUNK if 'check:resist:fire:10' in [str(a) for a in args] else ()
            return {'ok': True, 'hit': [], 'inside': names, 'protected': [n for n in names if n in safe],
                    'unprotected': [n for n in names if n not in safe], 'uncrafted': []}
        if op == 'kill':
            self.ops.append((op, args))
            self.killed.append(int(args[0]))
            return {'ok': True, 'dead': True}
        return super().sandbox_op(op, *args)


def _malak(checks_on=True):
    clients = _make_clients(4)
    d = _FakeDaemon('raid_star_forge', 'combined', clients=clients)
    d.host = _ForgeHost(clients)
    d.config.boss_gear_checks = checks_on
    sf = fp_mod.StarForgeRaidEncounterManager(d)
    sf._start_stage3()
    by_id = {int(sf.boss_id): {'dead': False, 'hp': 30000, 'maxhp': 30000, 'position': (17.4, 20.0, 0.0)}}
    return d, sf, by_id, clients


def test_malak_checks_stasis_and_flame():
    assert checks_mod.BOSS_CHECKS['malak'] == dict(tier=2, checks=('stasis', 'flame'))
    assert checks_mod.check_effect('flame') == 'check:resist:fire:10'


def test_the_heat_sink_weave_is_a_bound_armour_or_robe_ward():
    spec = AUGMENT_ESSENCES['heat_sink_weave']
    assert spec['prop'] == {'kind': 'damage_resistance', 'subtype': 'fire', 'value': 10}
    assert spec['families'] == ('armor', 'robe')
    assert spec['ward'] and spec['bind_on_pickup'] and spec['answers'] == 'flame'
    for frame in ('armor', 'robe'):
        ok, err, add = check_essence_fit_cap([], 'heat_sink_weave', frame_key=frame)
        assert ok, err
        assert add == [spec['prop']]
    assert 'heat_sink_weave' in checks_mod.wards_dropped_by(10)
    assert 'heat_sink_weave' not in checks_mod.wards_dropped_by(9)


def test_malak_names_both_threats_when_he_rises():
    d, _sf, _b, _c = _malak()
    assert any('only a stasis dampener holds' in m for m in d.messages)
    assert any('only a heat-sink weave holds' in m for m in d.messages)
    d_off, _s, _b2, _c2 = _malak(checks_on=False)
    assert not any('heat-sink weave' in m for m in d_off.messages)


def test_the_plasma_vent_is_warned_45_s_in_and_kills_everyone_without_a_crafted_heat_sink_weave():
    d, sf, by_id, clients = _malak()
    sf.stasis_check.next_at = float('inf')   # this test watches the vent alone
    sf.tick(by_id, clients, 200.0)
    sf.tick(by_id, clients, 244.0)
    assert not any(fp_mod.MALAK_FLAME_WARNING in m for m in d.messages)
    sf.tick(by_id, clients, 245.5)
    assert any(fp_mod.MALAK_FLAME_WARNING in m for m in d.messages)
    mark = next(r for r in sf.telegraphs.active.values() if r.get('label') == 'Plasma Vent')
    assert mark['effect_kind'] == 'check:resist:fire:10'
    sf.tick(by_id, clients, 249.0)
    assert d.host.effects == ['check:resist:fire:10']
    assert sorted(d.host.killed) == [100, 103]
    assert sf.last_check['killed'] == ['Hero1', 'Hero4']
    said = ' '.join(d.messages)
    assert 'The plasma vent burns through Hero1 and Hero4.' in said


def test_the_two_checks_never_share_a_warning():
    d, sf, by_id, clients = _malak()
    sf.tick(by_id, clients, 200.0)                # stasis due at 225, the vent at 245
    sf.flame_check.next_at = 226.0                # force them close together
    sf.tick(by_id, clients, 225.5)                # the stasis field fires
    assert sf.flame_check.next_at >= 225.5 + fp_mod.CHECK_SPACING_SEC
    sf.tick(by_id, clients, 227.0)
    assert not any(fp_mod.MALAK_FLAME_WARNING in m for m in d.messages)


def test_no_plasma_vent_once_revan_takes_over_or_with_checks_off():
    d, sf, by_id, clients = _malak()
    sf.revan_phase = 'boss'
    for t in (200.0, 250.0, 320.0):
        sf.tick(by_id, clients, t)
    assert not any(fp_mod.MALAK_FLAME_WARNING in m for m in d.messages)
    d_off, sf_off, by_off, cl_off = _malak(checks_on=False)
    for t in (200.0, 250.0, 320.0):
        sf_off.tick(by_off, cl_off, t)
    assert not any(fp_mod.MALAK_FLAME_WARNING in m for m in d_off.messages)
    assert d_off.host.killed == []
