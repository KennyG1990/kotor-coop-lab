"""GEARCHECK-1 (#270): the tier II world bosses' second checks. The Elder Dxun Zakkeg's Paralysing Bellow is a Stasis
check (a Stasis Dampener); the Shattered Storm Sovereign's Firestorm is a Flame check (a Heat-Sink Weave). When one of
a boss's checks fires, the other waits at least CHECK_SPACING_SEC."""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
for p in (ROOT, ROOT / 'tests'):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

from kotor_player2 import boss_checks as checks_mod  # noqa: E402
from kotor_player2 import flashpoint as fp_mod  # noqa: E402
from kotor_player2.world_director import boss_gear_checks as wbc  # noqa: E402
from test_raid3_legendary_cadence import _FakeDaemon, _FakeHost, _make_clients  # noqa: E402

# Who each check's ward protects: crit plating, a stasis dampener, an insulated weave, a heat-sink weave.
WARDED = {'check:crit': ('Hero1',), 'check:paralysis': ('Hero2',),
          'check:resist:electrical:10': ('Hero1',), 'check:resist:fire:10': ('Hero3',)}


class _WorldHost(_FakeHost):
    def __init__(self, clients=()):
        super().__init__(clients)
        self.killed = []
        self.effects = []

    def sandbox_op(self, op, *args):
        effect = next((str(a) for a in args if str(a).startswith('check:')), None)
        if op == 'aoe_resolve' and effect:
            self.ops.append((op, args))
            self.effects.append(effect)
            safe = WARDED.get(effect, ())
            names = [(c.get('guest') or {}).get('name') for c in self._clients]
            return {'ok': True, 'hit': [], 'inside': names, 'protected': [n for n in names if n in safe],
                    'unprotected': [n for n in names if n not in safe], 'uncrafted': []}
        if op == 'kill':
            self.ops.append((op, args))
            self.killed.append(int(args[0]))
            return {'ok': True, 'dead': True}
        return super().sandbox_op(op, *args)


def _fight(name, zone):
    clients = _make_clients(3)
    d = _FakeDaemon(zone, 'combined', clients=clients)
    d.host = _WorldHost(clients)
    boss = dict(name=name, id=900, maxhp=20000, anchor=(0.0, 0.0, 0.0))
    bobj = {'id': 900, 'dead': False, 'hp': 15000, 'maxhp': 20000, 'position': (0.0, 0.0, 0.0)}
    by_id = {900: bobj}
    for c in clients:
        g = c['guest']
        by_id[g['id']] = {'id': g['id'], 'dead': False, 'position': (2.0, 1.0, 0.0)}
    return d, wbc.WorldBossChecks(d), boss, bobj, clients, by_id


def test_every_tier_ii_world_boss_runs_two_checks_from_tier_ii_wards():
    tier_ii_wards = {'stasis', 'precision', 'lightning', 'flame'}
    for name, spec in wbc.WORLD_BOSS_CHECKS.items():
        row = checks_mod.BOSS_CHECKS[spec['boss_key']]
        assert row['tier'] == 2 and len(row['checks']) == 2, name
        assert set(row['checks']) <= tier_ii_wards, name
        assert tuple(make().key for make in spec['checks']) == row['checks'], name
        for key in row['checks']:
            ward = checks_mod.check_kind(key).ward
            assert ward in checks_mod.wards_dropped_by(10), (name, ward)   # decision 4: from tier I bosses


def test_the_zakkeg_bellow_follows_its_charge_and_kills_the_undampened():
    d, wb, boss, bobj, clients, by_id = _fight('Elder Dxun Zakkeg', '401dxn')
    wb.tick(boss, bobj, clients, by_id, 100.0)
    assert any('only crit plating holds' in m for m in d.messages)
    assert any('only a stasis dampener holds' in m for m in d.messages)
    assert wb.tick(boss, bobj, clients, by_id, 120.5)          # the charge, 20 s in
    wb.tick(boss, bobj, clients, by_id, 124.0)
    assert not wb.tick(boss, bobj, clients, by_id, 139.0)
    assert wb.tick(boss, bobj, clients, by_id, 140.5)          # the bellow, 40 s in
    assert any('draws a great breath' in m for m in d.messages)
    wb.tick(boss, bobj, clients, by_id, 144.0)
    assert d.host.effects == ['check:crit', 'check:paralysis']
    assert wb.last_check['killed'] == ['Hero1', 'Hero3']
    assert 'The bellow freezes, and the jaws close on Hero1 and Hero3.' in ' '.join(d.messages)


def test_the_firestorm_kills_everyone_without_a_heat_sink_weave():
    d, wb, boss, bobj, clients, by_id = _fight('Shattered Storm Sovereign', '901mal')
    wb.tick(boss, bobj, clients, by_id, 100.0)
    assert any('only a heat-sink weave holds' in m for m in d.messages)
    assert wb.tick(boss, bobj, clients, by_id, 125.5)          # the tempest, 25 s in
    wb.tick(boss, bobj, clients, by_id, 129.0)
    assert not wb.tick(boss, bobj, clients, by_id, 144.0)
    assert wb.tick(boss, bobj, clients, by_id, 145.5)          # the firestorm, 45 s in
    assert any('sets the sky alight' in m for m in d.messages)
    wb.tick(boss, bobj, clients, by_id, 149.0)
    assert d.host.effects == ['check:resist:electrical:10', 'check:resist:fire:10']
    assert wb.last_check['killed'] == ['Hero1', 'Hero2']
    assert 'The firestorm burns through Hero1 and Hero2.' in ' '.join(d.messages)


def test_a_world_boss_never_lands_two_checks_together():
    d, wb, boss, bobj, clients, by_id = _fight('Shattered Storm Sovereign', '901mal')
    wb.tick(boss, bobj, clients, by_id, 100.0)
    wb._checks[1].next_at = 126.0                              # force the firestorm close to the tempest
    assert wb.tick(boss, bobj, clients, by_id, 125.5)
    assert wb._checks[1].next_at >= 125.5 + fp_mod.CHECK_SPACING_SEC
    assert not wb.tick(boss, bobj, clients, by_id, 127.0)
