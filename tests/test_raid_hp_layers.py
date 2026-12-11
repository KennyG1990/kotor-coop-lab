"""#208: raid bosses designed above the engine's 30,000 HP cap are held as layers, like the krayt's hide layers."""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
for p in (ROOT, Path(__file__).resolve().parent):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

from kotor_player2 import flashpoint as fp_mod  # noqa: E402
from test_zero_pause_story_off_and_raids import _FakeDaemon  # noqa: E402


def _honest_tune(*_a, **k):
    """The engine's tune_npc: the HP asked for, up to its 30,000 cap."""
    return min(int(k.get('hp_override') or 1000), fp_mod.HP_LAYER_CAP)


def _ravager(players=4):
    d = _FakeDaemon('raid_ravager', 'combined')
    d._active_guest_names = {f'Hero{i}' for i in range(players)}
    d._tune_npc_combat_ai = _honest_tune
    d._spawn_hostile_creature = lambda *a, **k: (555, 'n_darthnihilu001', 30000)
    d._clamp_boss_ward_hp = lambda bid, hp: d.host.sandbox_op('sethp', bid, hp)
    mgr = fp_mod.create_encounter_manager(d)
    mgr._start_stage3()
    return d, mgr


def test_plan_splits_only_what_is_over_the_cap():
    assert fp_mod.plan_hp_layers(24000) == (1, 24000)
    assert fp_mod.plan_hp_layers(30000) == (1, 30000)
    assert fp_mod.plan_hp_layers(36000) == (2, 18000)
    assert fp_mod.plan_hp_layers(50000) == (2, 25000)
    assert fp_mod.plan_hp_layers(66000) == (3, 22000)


def test_group_size_scales_a_big_boss_again():
    _d2, two = _ravager(players=2)
    _d4, four = _ravager(players=4)
    _d6, six = _ravager(players=6)
    total = [m._boss_total_hp(555, m.daemon.boss['maxhp']) for m in (two, four, six)]
    # pcount is at least 4 at level 50, +6,000 per player past 2; 62,000 is three layers of 20,667 (rounded up)
    assert total == [50000, 50000, 62001]
    assert all(m.daemon.boss['maxhp'] <= fp_mod.HP_LAYER_CAP for m in (two, four, six))
    assert any('(62001 HP,' in msg for msg in _d6.messages)


def test_a_layer_refills_until_the_last_and_thresholds_count_every_layer():
    d, mgr = _ravager(players=4)                        # 50,000: two layers of 25,000
    d.boss['ward_active'] = False                       # the ward's 80% cut is its own mechanic; test layers alone
    assert d.boss['maxhp'] == 25000
    assert ('min_one_hp', (555, 1)) in d.host.ops
    assert mgr._effective_hp(555, 25000, 25000) == (50000, 50000)
    # halfway through the first layer is three-quarters of the whole: no Force Hunger yet
    by_id = {555: {'id': 555, 'hp': 12500, 'maxhp': 25000, 'position': (0.0, 0.0, 0.0)}}
    mgr.tick(by_id, [], 10.0)
    assert not mgr.phase2_hunger
    # the first layer runs out: the host refills it and lets the boss fall on the next
    by_id[555]['hp'] = 1
    mgr.tick(by_id, [], 11.0)
    assert ('sethp', (555, 25000)) in d.host.ops
    assert ('min_one_hp', (555, 0)) in d.host.ops
    assert mgr.hp_layers['left'] == 1
    assert by_id[555]['hp'] == 25000
    said = ' '.join(d.messages)
    assert 'falls to one knee, then rises again' in said and 'This time it can fall' in said
    # half of the last layer is a quarter of the whole: Force Hunger now
    by_id[555]['hp'] = 12500
    mgr.tick(by_id, [], 12.0)
    assert mgr.phase2_hunger
    # no third refill
    n = sum(1 for op, _a in d.host.ops if op == 'sethp')
    by_id[555]['hp'] = 1
    mgr.tick(by_id, [], 13.0)
    assert sum(1 for op, _a in d.host.ops if op == 'sethp') == n


def test_a_layer_break_resets_the_ward_floor():
    d, mgr = _ravager(players=4)
    d.boss['ward_active'] = True
    d.boss['ward_last_hp'] = 900
    by_id = {555: {'id': 555, 'hp': 1, 'maxhp': 25000, 'position': (0.0, 0.0, 0.0)}}
    mgr.tick(by_id, [], 11.0)
    assert by_id[555]['hp'] == 25000 and d.boss['ward_last_hp'] == 25000


def test_a_boss_under_the_cap_is_untouched():
    d = _FakeDaemon('raid_leviathan', 'combined')
    d._tune_npc_combat_ai = _honest_tune
    d._spawn_hostile_creature = lambda *a, **k: (556, 'lev40_darthmalak', 4200)
    mgr = fp_mod.create_encounter_manager(d)
    mgr._start_stage3()
    assert getattr(mgr, 'hp_layers', None) is None
    assert not [op for op, _a in d.host.ops if op == 'min_one_hp']


def test_an_engine_without_min_one_hp_keeps_one_bar_at_the_cap():
    d = _FakeDaemon('raid_ravager', 'combined')
    d._active_guest_names = {'Hero0', 'Hero1', 'Hero2', 'Hero3'}
    d._tune_npc_combat_ai = _honest_tune
    d._spawn_hostile_creature = lambda *a, **k: (557, 'n_darthnihilu001', 30000)
    real = d.host.sandbox_op
    d.host.sandbox_op = lambda op, *a: {'ok': True} if op == 'min_one_hp' else real(op, *a)   # staged 93a139c
    mgr = fp_mod.create_encounter_manager(d)
    mgr._start_stage3()
    assert mgr.hp_layers is None
    assert d.boss['maxhp'] == fp_mod.HP_LAYER_CAP
