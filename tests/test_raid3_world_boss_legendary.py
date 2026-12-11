"""RAID-3 (#205) Phase 2: world bosses act on the shared legendary cadence (world_director/boss_legendary.py)."""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
for p in (ROOT, ROOT / 'tests'):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

from kotor_player2 import flashpoint as fp_mod  # noqa: E402
from kotor_player2.world_director import boss_legendary as bl  # noqa: E402
from test_raid3_legendary_cadence import _FakeDaemon, _FakeHost, _make_clients  # noqa: E402


def _fight(players=1, zone='401dxn', hp=15000, near=True, level=38):
    clients = _make_clients(players)
    d = _FakeDaemon(zone, 'combined', clients=clients)
    d.host = _FakeHost(clients)
    d._effective_zone_target_level = lambda: level
    d.admin = []
    d._callout = lambda seen, raw: (d.messages.append(seen), d.admin.append(raw))   # players / admins (#268)
    boss =dict(name='Elder Dxun Zakkeg', id=900, maxhp=20000, anchor=(0.0, 0.0, 0.0))
    bobj = {'id': 900, 'dead': False, 'hp': hp, 'maxhp': 20000, 'position': (0.0, 0.0, 0.0)}
    by_id = {900: bobj}
    off = 0.0 if near else 60.0
    for i, c in enumerate(clients):
        g = c['guest']
        g.setdefault('hp', 300)
        by_id[g['id']] = {'id': g['id'], 'dead': False, 'position': (off + 5.0, 1.0 + i, 0.0)}
    return d, bl.WorldBossLegendary(d), boss, bobj, clients, by_id


def _run(wb, boss, bobj, clients, by_id, until=4.0 + 9.0 * 3, step=0.25, **kw):
    fired, t = [], 0.0
    while t < until:
        act = wb.tick(boss, bobj, clients, by_id, t, **kw)
        if act is not None:
            fired.append((t, act))
        t = round(t + step, 4)
    return fired


def test_a_zone_without_a_table_uses_the_default_actions():
    assert bl.actions_for_zone('401dxn') is fp_mod.DEFAULT_WORLD_BOSS_LEGENDARY
    assert bl.actions_for_zone('tat_m18aa') is fp_mod.WORLD_BOSS_LEGENDARY['tat_m18aa']


def test_damage_scales_with_level_and_cost():
    assert bl.action_amount(38, 1) == 152
    assert bl.action_amount(38, 2) == 190
    assert bl.action_amount(1, 1) == 20


def test_a_solo_player_sees_one_action_per_cycle_and_the_log_shows_points():
    d, wb, boss, bobj, clients, by_id = _fight(1)
    fired = _run(wb, boss, bobj, clients, by_id)
    cycles = {}
    for t, act in fired:
        cycles.setdefault(int((t - 4.0) // fp_mod.LEGENDARY_CYCLE_SEC), []).append(act)
    assert sorted(cycles) == [0, 1, 2]
    assert all(len(v) == 1 for v in cycles.values())
    assert len(d.admin) == len(fired)
    assert all(m.startswith('[LEGENDARY] Elder Dxun Zakkeg uses') and 'pts left)' in m for m in d.admin)
    assert any('Get clear of the marked ground.' in m for m in d.messages)
    assert not any(m.startswith('[') for m in d.messages)      # players hear plain words
    tg = [args for op, args in d.host.ops if op == 'telegraph']
    assert len(tg) == len(fired)


def test_three_players_never_overspend_the_pool():
    _d, wb, boss, bobj, clients, by_id = _fight(3)
    fired = _run(wb, boss, bobj, clients, by_id)
    cycles = {}
    for t, act in fired:
        cycles.setdefault(int((t - 4.0) // fp_mod.LEGENDARY_CYCLE_SEC), []).append(act)
    assert max(len(v) for v in cycles.values()) >= 2
    for acts in cycles.values():
        assert sum(a.cost for a in acts) <= fp_mod.LEGENDARY_MAX_POINTS


def test_no_actions_before_the_fight_or_with_nobody_near():
    _d, wb, boss, bobj, clients, by_id = _fight(2, hp=20000)
    assert _run(wb, boss, bobj, clients, by_id) == []
    _d2, wb2, boss2, bobj2, clients2, by_id2 = _fight(2, near=False)
    assert _run(wb2, boss2, bobj2, clients2, by_id2) == []


def test_the_krayt_hunt_zone_is_left_to_the_hunt():
    d, wb, boss, bobj, clients, by_id = _fight(2, zone='tat_m18aa')
    d.config.krayt_hunt_interval_sec = 14400
    assert _run(wb, boss, bobj, clients, by_id) == []


def test_no_heavy_action_while_a_gear_check_telegraph_is_live():
    _d, wb, boss, bobj, clients, by_id = _fight(3)

    class _Live:
        active = {'gc1': {}}

    fired = _run(wb, boss, bobj, clients, by_id, check_telegraphs=_Live())
    assert fired and all(a.cost < fp_mod.LEGENDARY_HEAVY_COST_THRESHOLD for _t, a in fired)


def test_a_new_boss_life_starts_the_cadence_again():
    _d, wb, boss, bobj, clients, by_id = _fight(1)
    _run(wb, boss, bobj, clients, by_id, until=20.0)
    wb.reset()
    boss['id'] = 901
    by_id[901] = dict(bobj, id=901)
    assert wb.tick(boss, by_id[901], clients, by_id, 100.0) is None     # waits FIRST_ACTION_DELAY_SEC again
    assert wb.tick(boss, by_id[901], clients, by_id, 104.1) is not None
