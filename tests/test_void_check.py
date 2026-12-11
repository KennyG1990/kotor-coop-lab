"""GEARCHECK-1 (#270): the Void check (Force resistance from crafted gear) and Darth Nihilus's Force Hunger."""
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
for _p in (ROOT, ROOT / 'tests'):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

from kotor_player2 import boss_checks as checks_mod  # noqa: E402
from kotor_player2 import flashpoint as fp_mod  # noqa: E402
from kotor_player2.crafting.catalog import AUGMENT_ESSENCES  # noqa: E402
from kotor_player2.crafting.rules_crystals import check_essence_fit_cap  # noqa: E402
from test_raid3_legendary_cadence import _FakeDaemon, _FakeHost, _make_clients  # noqa: E402


class VoidKindTest(unittest.TestCase):
    def test_the_void_check_reads_force_resistance_at_dc_22(self):
        kind = checks_mod.check_kind('void')
        self.assertEqual(22, kind.dc)
        self.assertEqual('check:force_resistance:22', checks_mod.check_effect('void'))
        self.assertEqual('damage+check:force_resistance:22', checks_mod.check_effect('void', damage_protected=True))
        self.assertEqual('check:mind', checks_mod.check_effect('mind'))

    def test_nihilus_checks_the_void(self):
        self.assertEqual(('void',), checks_mod.BOSS_CHECKS['nihilus']['checks'])
        self.assertEqual(3, checks_mod.BOSS_CHECKS['nihilus']['tier'])


class VoidWeaveTest(unittest.TestCase):
    def test_the_weave_is_a_bound_armour_and_robe_ward_with_force_resistance_22(self):
        spec = AUGMENT_ESSENCES['void_weave']
        self.assertEqual(('armor', 'robe'), spec['families'])   # robes need Jedi Defense; armour is for everyone
        self.assertEqual({'kind': 'force_resistance', 'value': 22}, spec['prop'])
        self.assertTrue(spec['ward'])
        self.assertTrue(spec['bind_on_pickup'])

    def test_the_weave_beats_a_masterwork_robes_own_force_resistance(self):
        robe = [{'kind': 'ac_bonus', 'value': 4}, {'kind': 'force_resistance', 'value': 18}]
        ok, err, add = check_essence_fit_cap(robe, 'void_weave', frame_key='robe')
        self.assertTrue(ok, err)
        self.assertEqual([{'kind': 'force_resistance', 'value': 22}], add)

    def test_the_weave_takes_the_place_of_the_robes_own_force_resistance(self):
        from kotor_player2.crafting.rules_crystals import with_essence_props
        robe = [{'kind': 'ac_bonus', 'value': 4}, {'kind': 'force_resistance', 'value': 18},
                {'kind': 'regen_fp', 'value': 2}, {'kind': 'saving_throw', 'value': 2},
                {'kind': 'skill_bonus', 'subtype': 'persuade', 'value': 3}]
        ok, err, add = check_essence_fit_cap(robe, 'void_weave', frame_key='robe', max_props=5)
        self.assertTrue(ok, err)                     # a full robe still takes it: it replaces, not adds
        merged = with_essence_props(robe, add)
        self.assertEqual(5, len(merged))
        self.assertEqual([22], [p['value'] for p in merged if p['kind'] == 'force_resistance'])
        self.assertEqual(1, merged.index({'kind': 'force_resistance', 'value': 22}))

    def test_a_weaker_force_resistance_essence_still_adds_nothing(self):
        robe = [{'kind': 'force_resistance', 'value': 22}]
        ok, err, add = check_essence_fit_cap(robe, 'force_conduit', frame_key='robe')
        self.assertTrue(ok, err)
        self.assertEqual([], add)

    def test_the_weave_goes_on_armour_as_a_new_property(self):
        cuirass = [{'kind': 'ac_bonus', 'value': 4}, {'kind': 'damage_reduction', 'subtype': '1', 'value': 10}]
        ok, err, add = check_essence_fit_cap(cuirass, 'void_weave', frame_key='armor')
        self.assertTrue(ok, err)
        self.assertEqual([{'kind': 'force_resistance', 'value': 22}], add)

    def test_the_weave_does_not_fit_a_weapon(self):
        ok, _, _ = check_essence_fit_cap([], 'void_weave', frame_key='blaster')
        self.assertFalse(ok)


WEAVED = ('Hero1', 'Hero2')


class _VoidHost(_FakeHost):
    """Answers a Void check the way the engine does: Hero1 and Hero2 wear crafted void-warded weaves."""

    def __init__(self, clients=()):
        super().__init__(clients)
        self.killed = []

    def sandbox_op(self, op, *args):
        if op == 'aoe_resolve' and 'check:force_resistance:22' in [str(a) for a in args]:
            self.ops.append((op, args))
            names = [(c.get('guest') or {}).get('name') for c in self._clients]
            return {'ok': True, 'hit': [], 'inside': names, 'protected': [n for n in names if n in WEAVED],
                    'unprotected': [n for n in names if n not in WEAVED], 'uncrafted': []}
        if op == 'kill':
            self.ops.append((op, args))
            self.killed.append(int(args[0]))
            return {'ok': True, 'dead': True}
        return super().sandbox_op(op, *args)


def _nihilus(checks_on=True):
    clients = _make_clients(4)
    d = _FakeDaemon('raid_ravager', 'combined', clients=clients)
    d.host = _VoidHost(clients)
    d.config.boss_gear_checks = checks_on
    rv = fp_mod.RavagerRaidEncounterManager(d)
    rv._start_stage3()
    by_id = {int(rv.boss_id): {'dead': False, 'hp': 30000, 'maxhp': 30000, 'position': (17.4, 20.0, 0.0)}}
    return d, rv, by_id, clients


def test_nihilus_names_the_threat_when_he_manifests():
    d, _rv, _b, _c = _nihilus()
    assert any('only a void-warded weave holds' in m for m in d.messages)
    d_off, _r, _b2, _c2 = _nihilus(checks_on=False)
    assert not any('void-warded weave' in m for m in d_off.messages)


def test_force_hunger_is_warned_30_s_in_and_kills_only_the_unwoven():
    d, rv, by_id, clients = _nihilus()
    rv.tick(by_id, clients, 200.0)                       # his fight starts: the first hunger is 30 s away
    rv.tick(by_id, clients, 229.0)
    assert not any(fp_mod.NIHILUS_VOID_WARNING in m for m in d.messages)
    rv.tick(by_id, clients, 230.5)
    assert any(fp_mod.NIHILUS_VOID_WARNING in m for m in d.messages)
    mark = next(r for r in rv.telegraphs.active.values() if r.get('label') == 'Force Hunger')
    assert mark['effect_kind'] == 'check:force_resistance:22'
    assert mark['radius'] == fp_mod.NIHILUS_VOID_RADIUS_M

    rv.tick(by_id, clients, 234.0)                       # 3 s later it lands
    assert sorted(d.host.killed) == [102, 103]
    assert rv.last_check['killed'] == ['Hero3', 'Hero4']
    assert rv.last_check['protected'] == ['Hero1', 'Hero2']
    said = ' '.join(d.messages)
    assert 'The hunger tears the Force out of Hero3 and Hero4.' in said
    assert 'Hero1 and Hero2 hold firm.' in said
    assert not [m for m in d.messages if m.startswith('[CHECK]')]
    lo, hi = fp_mod.NIHILUS_VOID_EVERY_SEC
    assert lo <= rv.void_check.next_at - 230.5 <= hi


def test_sion_names_his_pain_wave_and_it_kills_only_the_unwoven():
    clients = _make_clients(4)
    d = _FakeDaemon('raid_trayus', 'combined', clients=clients)
    d.host = _VoidHost(clients)
    d.config.boss_gear_checks = True
    tr = fp_mod.TrayusCoreRaidEncounterManager(d)
    tr._start_stage2()
    assert any('only a void-warded weave holds' in m for m in d.messages)
    by_id = {int(tr.stage2_overseer_id): {'dead': False, 'hp': 22000, 'maxhp': 22000, 'position': (17.0, 20.0, 0.0)}}
    tr.tick(by_id, clients, 100.0)
    tr.tick(by_id, clients, 100.0 + fp_mod.SION_VOID_FIRST_SEC + 0.5)
    assert any(fp_mod.SION_VOID_WARNING in m for m in d.messages)
    tr.tick(by_id, clients, 100.0 + fp_mod.SION_VOID_FIRST_SEC + 4.0)
    assert tr.last_check['killed'] == ['Hero3', 'Hero4']
    assert 'The wave of pain tears through Hero3 and Hero4.' in ' '.join(d.messages)
    assert checks_mod.BOSS_CHECKS['sion'] == dict(tier=3, checks=('void',))


def test_no_force_hunger_with_checks_off():
    d, rv, by_id, clients = _nihilus(checks_on=False)
    for t in (200.0, 240.0, 300.0, 400.0):
        rv.tick(by_id, clients, t)
    assert not any(fp_mod.NIHILUS_VOID_WARNING in m for m in d.messages)
    assert d.host.killed == []


if __name__ == '__main__':
    unittest.main()
