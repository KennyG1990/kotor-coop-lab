"""GEARCHECK-1 (#270): the Shattered Storm Sovereign's Lightning Tempest, an Element check answered by an Insulated
Weave (electrical resistance 10 from crafted gear)."""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
for p in (ROOT, ROOT / 'tests'):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

from kotor_player2 import boss_checks as checks_mod  # noqa: E402
from kotor_player2.crafting.catalog import AUGMENT_ESSENCES  # noqa: E402
from kotor_player2.crafting.rules_crystals import check_essence_fit_cap  # noqa: E402
from kotor_player2.world_director import boss_gear_checks as wbc  # noqa: E402
from kotor_player2.world_director.catalog import BOSS_BY_ZONE  # noqa: E402
from test_raid3_legendary_cadence import _FakeDaemon, _FakeHost, _make_clients  # noqa: E402

INSULATED = ('Hero2',)


class _StormHost(_FakeHost):
    def __init__(self, clients=()):
        super().__init__(clients)
        self.killed = []
        self.effects = []

    def sandbox_op(self, op, *args):
        if op == 'aoe_resolve' and any(str(a).startswith('check:resist:') for a in args):
            self.ops.append((op, args))
            self.effects.extend(str(a) for a in args if str(a).startswith('check:'))
            names = [(c.get('guest') or {}).get('name') for c in self._clients]
            return {'ok': True, 'hit': [], 'inside': names, 'protected': [n for n in names if n in INSULATED],
                    'unprotected': [n for n in names if n not in INSULATED], 'uncrafted': ['Hero3']}
        if op == 'kill':
            self.ops.append((op, args))
            self.killed.append(int(args[0]))
            return {'ok': True, 'dead': True}
        return super().sandbox_op(op, *args)


def _malachor():
    clients = _make_clients(3)
    d = _FakeDaemon('901mal', 'combined', clients=clients)
    d.host = _StormHost(clients)
    boss = dict(name='Shattered Storm Sovereign', id=910, maxhp=20000, anchor=(0.0, 0.0, 0.0))
    bobj = {'id': 910, 'dead': False, 'hp': 18000, 'maxhp': 20000, 'position': (0.0, 0.0, 0.0)}
    by_id = {910: bobj}
    for c in clients:
        g = c['guest']
        by_id[g['id']] = {'id': g['id'], 'dead': False, 'position': (3.0, 0.0, 0.0)}
    return d, wbc.WorldBossChecks(d), boss, bobj, clients, by_id


def test_the_lightning_check_reads_electrical_resistance_10():
    assert checks_mod.check_effect('lightning') == 'check:resist:electrical:10'
    assert checks_mod.BOSS_CHECKS['storm_sovereign'] == dict(tier=2, checks=('lightning', 'flame'))
    assert BOSS_BY_ZONE['901mal'][0] == 'Shattered Storm Sovereign'


def test_the_insulated_weave_is_a_bound_armour_or_robe_ward():
    spec = AUGMENT_ESSENCES['insulated_weave']
    assert spec['prop'] == {'kind': 'damage_resistance', 'subtype': 'electrical', 'value': 10}
    assert spec['families'] == ('armor', 'robe')
    assert spec['ward'] and spec['bind_on_pickup'] and spec['answers'] == 'lightning'
    for frame in ('armor', 'robe'):
        ok, err, add = check_essence_fit_cap([], 'insulated_weave', frame_key=frame)
        assert ok, err
        assert add == [spec['prop']]
    assert 'insulated_weave' in checks_mod.wards_dropped_by(10)
    assert 'insulated_weave' not in checks_mod.wards_dropped_by(9)


def test_the_tempest_kills_everyone_without_a_crafted_insulated_weave():
    d, wb, boss, bobj, clients, by_id = _malachor()
    wb.tick(boss, bobj, clients, by_id, 100.0)
    assert any('only an insulated weave holds' in m for m in d.messages)
    assert not wb.tick(boss, bobj, clients, by_id, 124.0)
    assert wb.tick(boss, bobj, clients, by_id, 125.5)
    assert any('gathers the storm' in m for m in d.messages)
    wb.tick(boss, bobj, clients, by_id, 129.0)
    assert d.host.effects and all(e == 'check:resist:electrical:10' for e in d.host.effects)
    assert sorted(d.host.killed) == [100, 102]
    assert wb.last_check['killed'] == ['Hero1', 'Hero3']
    assert wb.last_check['uncrafted'] == ['Hero3']
    said = ' '.join(d.messages)
    assert 'The lightning tempest burns through Hero1 and Hero3.' in said
