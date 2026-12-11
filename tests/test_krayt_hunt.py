"""EVENT-2 (#207): the recurring Krayt Dragon raid's schedule, hide layers, abilities, phases and loot."""
from __future__ import annotations

import math
from pathlib import Path
import random
import sys
import tempfile
import threading
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from kotor_player2 import (  # noqa: E402
    mmo_crafting as craft_mod,
    mmo_director as director_mod,
    mmo_economy as econ_mod,
    mmo_krayt as krayt_mod,
    mmo_raids as raids_mod,
)


class _Cfg:
    krayt_hunt_interval_sec = 14400
    krayt_hunt_window_sec = 1800
    krayt_damage_multiplier = 1.0
    krayt_fear_dc = 35


class _Zone:
    def __init__(self, zone_id='tat_m18aa'):
        self.zone_id = zone_id
        self.planet = 'Tatooine'


class _Craft:
    server_seed = 77

    def __init__(self):
        self.grants: list[tuple] = []

    def grant_salvage_core(self, pname, tier, qty=1):
        self.grants.append(('core', pname, tier, qty))
        return True, ''

    def add_material_lot(self, pname, kind, planet, survey, qty):
        self.grants.append(('lot', pname, kind, planet, qty))
        return True, ''

    def grant_catalyst(self, pname, cat_id, qty=1):
        self.grants.append(('catalyst', pname, cat_id, qty))
        return True, ''

    def grant_schematic_scroll(self, pname, bp_id, qty=1):
        self.grants.append(('schematic', pname, bp_id, qty))
        return True, ''


class _Bounty:
    def __init__(self):
        self.progress: list[tuple] = []

    def record_progress(self, daemon, pname, slot, delta=1):
        self.progress.append((pname, slot, delta))
        return delta


class _Daemon:
    """The slice of the shard daemon the hunt uses: sandbox ops, chat, players and crafting."""

    def __init__(self, zone_id='tat_m18aa'):
        self.zone = _Zone(zone_id)
        self.config = _Cfg()
        self.boss = {'anchor': (100.0, 50.0, 2.0), 'id': None}
        self.ops: list[tuple] = []
        self.said: list[str] = []
        self.broadcasts: list[str] = []
        self.news: list[dict] = []
        self.players: dict[str, dict] = {}
        self._dirty_players: set[str] = set()
        self.credits: list[tuple] = []
        self.saved: list = []
        self.craft_mgr = _Craft()
        self.bounty_mgr = _Bounty()
        self.next_id = 900
        self.spawn_fails = False
        self.aoe_reply = None
        self.adds: list[tuple] = []

    def _sandbox_op(self, *args):
        self.ops.append(args)
        if args[0] == 'spawn':
            if self.spawn_fails:
                raise RuntimeError('spawn failed')
            self.next_id += 1
            return {'ok': True, 'id': self.next_id, 'maxhp': 1015}
        if args[0] == 'aoe_resolve' and callable(self.aoe_reply):
            return self.aoe_reply(args)
        return {'ok': True}

    def _spawn_hostile_creature(self, tpl, pos, **kw):
        self.next_id += 1
        self.adds.append((tpl, pos, kw))
        return self.next_id, tpl, 800

    def _safe_point(self, pos, clearance=0.85):
        return pos

    def broadcast_world_event(self, text, **_facts):
        self.broadcasts.append(text)

    def world_event(self, kind, *, phase, what, zone_id='', key='', name='', pos=None, admin_line='', **_kw):
        # GUIDE-4: the hunt is news at a place; the raw line is for admins only.
        self.broadcasts.append(admin_line)
        self.news.append(dict(kind=kind, phase=phase, what=what, zone_id=zone_id, key=key, pos=pos))

    def _say(self, text):
        self.said.append(text)

    def _ensure_player(self, name, mark_dirty=False):
        return self.players.setdefault(name, {'reputation': {}})

    def _grant_xp_and_credits(self, guest_entry, xp, credits):
        self.credits.append(((guest_entry.get('guest') or {}).get('name'), xp, credits))

    def _save_players(self, names=None, *, write_vaults=False):
        self.saved.append(names)

    def ops_named(self, name):
        return [op for op in self.ops if op[0] == name]


def _client(name, gid, pos=(100.0, 50.0, 2.0)):
    return {'id': gid + 1000, 'name': name, 'guest': {'id': gid, 'name': name, 'position': list(pos)}}


def _player_obj(gid, pos=(100.0, 50.0, 2.0), *, maxhp=600, level=50, dead=False):
    return {'id': gid, 'pos': list(pos), 'hp': maxhp, 'maxhp': maxhp, 'level': level, 'dead': dead}


class _Fight:
    """A hunt driven through `step` with a hand-built state dump."""

    def __init__(self, test, players=2, *, level=50):
        self.test = test
        self.daemon = _Daemon()
        self.mgr = krayt_mod.KraytHuntManager(rng=random.Random(5))
        self.now = 1000.0
        self.clients = [_client(f'Hunter{i}', 10 + i, (100.0 + i, 52.0, 2.0)) for i in range(players)]
        self.players = {10 + i: _player_obj(10 + i, (100.0 + i, 52.0, 2.0), level=level) for i in range(players)}
        self.krayt = None
        ok, _msg = self.mgr.start_hunt(self.daemon, now=self.now, lead_sec=0)
        test.assertTrue(ok)
        self.step()
        test.assertEqual('fight', self.mgr.hunt['stage'])
        kid = self.mgr.hunt['krayt_id']
        self.krayt = {'id': kid, 'pos': [100.0, 50.0, 2.0], 'hp': krayt_mod.LAYER_HP, 'maxhp': krayt_mod.LAYER_HP,
                      'facing': 0.0, 'attackTarget': 10, 'dead': False}

    def by_id(self):
        out = dict(self.players)
        if self.krayt is not None:
            out[self.krayt['id']] = self.krayt
        return out

    def step(self, dt=0.0):
        self.now += dt
        self.mgr.step(self.daemon, self.clients, self.by_id(), self.now)

    def run(self, seconds, dt=1.0):
        t = 0.0
        while t < seconds:
            self.step(dt)
            t += dt


class LayersAndPhasesTest(unittest.TestCase):
    def test_layers_follow_22500_hp_per_player_from_3_to_24(self):
        expect = {0: 3, 1: 3, 2: 3, 4: 3, 5: 4, 8: 6, 12: 9, 32: 24, 40: 24}
        for players, layers in expect.items():
            self.assertEqual(layers, krayt_mod.layers_for(players), players)

    def test_remaining_fraction_counts_full_layers_plus_the_current_one(self):
        self.assertAlmostEqual(1.0, krayt_mod.remaining_fraction(3, 3, 30000))
        self.assertAlmostEqual(2 / 3, krayt_mod.remaining_fraction(3, 2, 30000))
        self.assertAlmostEqual(0.1, krayt_mod.remaining_fraction(3, 1, 9000))

    def test_phases_split_at_65_and_30_percent(self):
        self.assertEqual(1, krayt_mod.phase_for(0.66))
        self.assertEqual(2, krayt_mod.phase_for(0.65))
        self.assertEqual(2, krayt_mod.phase_for(0.31))
        self.assertEqual(3, krayt_mod.phase_for(0.30))

    def test_rear_cone_points_behind_the_krayt(self):
        # KotOR facing 0 looks along +y, so behind is -y (270 degrees from +x).
        self.assertAlmostEqual(270.0, krayt_mod.rear_cone_deg(0.0))
        # Facing pi/2 looks along -x, so behind is +x.
        self.assertAlmostEqual(0.0, krayt_mod.rear_cone_deg(math.pi / 2) % 360.0)


class ScheduleTest(unittest.TestCase):
    def test_a_hunt_opens_within_20_percent_of_the_interval_with_three_alerts(self):
        daemon = _Daemon()
        mgr = krayt_mod.KraytHuntManager(rng=random.Random(3))
        mgr.step(daemon, [], {}, 0.0)
        due = mgr.next_open_at
        self.assertGreaterEqual(due, 14400 * 0.8)
        self.assertLessEqual(due, 14400 * 1.2)
        t = 0.0
        while t < due - 1:
            t += 10.0
            mgr.step(daemon, [], {}, min(t, due - 1))
        alerts = [b for b in daemon.broadcasts if 'Tremors' in b]
        self.assertEqual(3, len(alerts), alerts)
        self.assertIn('~15 min', alerts[0])
        self.assertIn('~5 min', alerts[1])
        self.assertIn('~1 min', alerts[2])
        mgr.step(daemon, [], {}, due)
        self.assertEqual('open', mgr.hunt['stage'])
        self.assertEqual([], daemon.ops_named('spawn'), 'nobody in the Dune Sea: it waits')

    def test_a_window_nobody_enters_is_skipped_and_rescheduled(self):
        daemon = _Daemon()
        mgr = krayt_mod.KraytHuntManager(rng=random.Random(3))
        mgr.start_hunt(daemon, now=0.0, lead_sec=0)
        mgr.step(daemon, [], {}, 0.0)
        self.assertEqual('open', mgr.hunt['stage'])
        mgr.step(daemon, [], {}, 1800.0)
        self.assertIsNone(mgr.hunt)
        self.assertGreater(mgr.next_open_at, 1800.0)
        self.assertEqual([], daemon.ops_named('spawn'))

    def test_an_rcon_start_alerts_at_15_5_and_1_minutes(self):
        daemon = _Daemon()
        mgr = krayt_mod.KraytHuntManager(rng=random.Random(3))
        ok, msg = mgr.start_hunt(daemon, now=0.0)
        self.assertTrue(ok, msg)
        for t in range(0, 900, 5):
            mgr.step(daemon, [], {}, float(t))
        alerts = [b for b in daemon.broadcasts if 'Tremors' in b]
        self.assertEqual(['~15 min', '~5 min', '~1 min'], [a.split('in ')[-1].rstrip('.') for a in alerts])

    def test_start_is_refused_outside_the_dune_sea_and_during_a_hunt(self):
        mgr = krayt_mod.KraytHuntManager()
        ok, _ = mgr.start_hunt(_Daemon('tat_m17aa'), now=0.0)
        self.assertFalse(ok)
        daemon = _Daemon()
        self.assertTrue(mgr.start_hunt(daemon, now=0.0, lead_sec=0)[0])
        mgr.step(daemon, [], {}, 0.0)
        ok, msg = mgr.start_hunt(daemon, now=1.0)
        self.assertFalse(ok)
        self.assertIn('already', msg)

    def test_other_zones_and_a_zero_interval_do_nothing(self):
        for daemon in (_Daemon('tat_m17aa'), _Daemon()):
            if daemon.zone.zone_id == 'tat_m18aa':
                daemon.config.krayt_hunt_interval_sec = 0
            mgr = krayt_mod.KraytHuntManager()
            mgr.step(daemon, [_client('A', 10)], {}, 99999.0)
            self.assertIsNone(mgr.hunt)
            self.assertIsNone(mgr.next_open_at)
            self.assertEqual([], daemon.ops)

    def test_the_dune_sea_world_boss_respawn_yields_to_the_hunt(self):
        class _Dir(director_mod.WorldDirectorMixin):
            pass

        for zone_id, interval, expect_spawn in (('tat_m18aa', 14400, False), ('tat_m18aa', 0, True), ('tat_m17aa', 14400, True)):
            d = _Dir.__new__(_Dir)
            d.zone = _Zone(zone_id)
            d.config = _Cfg()
            d.config.krayt_hunt_interval_sec = interval
            d.boss = {'tpl': 'g_kraytdragon01', 'anchor': (0.0, 0.0, 0.0), 'total_phases': 4}
            calls = []
            d._effective_zone_target_level = lambda *a, **k: 50
            d._spawn_hostile_creature = lambda *a, **k: calls.append(a) or None
            d._spawn_world_boss()
            self.assertEqual(expect_spawn, bool(calls), (zone_id, interval))


class FightTest(unittest.TestCase):
    def test_two_hunters_get_three_layers_tuned_as_a_level_50_raid_boss(self):
        fight = _Fight(self, players=2)
        hunt = fight.mgr.hunt
        self.assertEqual(3, hunt['layers_total'])
        spawn = fight.daemon.ops_named('spawn')[0]
        self.assertEqual(krayt_mod.KRAYT_TEMPLATE, spawn[1])
        tune = fight.daemon.ops_named('tune_npc')[0]
        self.assertEqual((krayt_mod.LAYER_HP, 0, 'raid_boss', '-', '-', 50), tune[2:8])
        self.assertEqual((6, 3), tune[9:11])
        self.assertIn(('min_one_hp', hunt['krayt_id'], 1), fight.daemon.ops)
        self.assertTrue(any('surfaced' in b and '3 hide layers' in b for b in fight.daemon.broadcasts))

    def test_a_layer_refills_at_1_hp_and_the_last_layer_can_die(self):
        fight = _Fight(self, players=2)
        kid = fight.krayt['id']
        fight.krayt['hp'] = 1
        fight.step(0.5)
        self.assertEqual(2, fight.mgr.hunt['layers_left'])
        self.assertIn(('sethp', kid, krayt_mod.LAYER_HP), fight.daemon.ops)
        fight.krayt['hp'] = 1
        fight.step(0.5)
        self.assertEqual(1, fight.mgr.hunt['layers_left'])
        self.assertIn(('min_one_hp', kid, 0), fight.daemon.ops)
        fight.krayt['hp'] = 1
        fight.step(0.5)
        self.assertEqual(1, fight.mgr.hunt['layers_left'], 'never below one')

    def test_a_late_joiner_adds_layers_only_while_the_first_is_up(self):
        fight = _Fight(self, players=2)
        for i in range(2, 5):
            fight.clients.append(_client(f'Late{i}', 10 + i, (101.0, 53.0, 2.0)))
            fight.players[10 + i] = _player_obj(10 + i, (101.0, 53.0, 2.0))
        fight.step(0.5)
        self.assertEqual(4, fight.mgr.hunt['layers_total'])
        self.assertEqual(4, fight.mgr.hunt['layers_left'])
        fight.krayt['hp'] = 1
        fight.step(0.5)
        for i in range(5, 12):
            fight.clients.append(_client(f'Later{i}', 10 + i, (101.0, 53.0, 2.0)))
            fight.players[10 + i] = _player_obj(10 + i, (101.0, 53.0, 2.0))
        fight.step(0.5)
        self.assertEqual(4, fight.mgr.hunt['layers_total'], 'fixed once the first layer broke')

    def test_bite_hits_only_the_tank_with_venom(self):
        fight = _Fight(self, players=2)
        fight.run(krayt_mod.BITE_EVERY_SEC + 1)
        bites = [op for op in fight.daemon.ops_named('aoe_resolve') if op[9] == 'damage+venom:1']
        self.assertTrue(bites)
        self.assertEqual(['100.00', '52.00'], list(bites[0][2:4]), 'centred on Hunter0, the tank')
        self.assertEqual(int(round(0.18 * 600)), bites[0][8])

    def test_tail_sweep_telegraphs_a_rear_cone_then_pushes(self):
        fight = _Fight(self, players=2)
        fight.run(krayt_mod.TAIL_EVERY_SEC + 3)
        tele = [op for op in fight.daemon.ops_named('telegraph') if op[1].startswith('krayt_tail')]
        self.assertTrue(tele)
        self.assertEqual(('cone', '100.00', '50.00', '2.00', '8.00', '270.0', '120.0'), tele[0][2:9])
        sweeps = [op for op in fight.daemon.ops_named('aoe_resolve') if op[9] == 'damage+push:6']
        self.assertEqual(1, len(sweeps))

    def test_saliva_aims_at_a_non_tank_and_skips_a_lone_tank(self):
        fight = _Fight(self, players=2)
        fight.run(26)
        saliva = [op for op in fight.daemon.ops_named('telegraph') if op[1].startswith('krayt_saliva')]
        self.assertTrue(saliva)
        self.assertEqual(('27.00',), saliva[0][6:7])
        self.assertTrue(any('toward Hunter1' in s for s in fight.daemon.said))
        solo = _Fight(self, players=1)
        solo.run(26)
        self.assertFalse([op for op in solo.daemon.ops_named('telegraph') if op[1].startswith('krayt_saliva')])

    def test_frightful_presence_on_the_pull_and_a_save_makes_a_player_immune(self):
        # With boss gear checks off (GEARCHECK-1's switch), Frightful Presence is the old Will save.
        daemon_reply = {}

        def aoe(args):
            if str(args[9]).startswith('fear:'):
                name = 'Hunter0' if args[2] == '100.00' else 'Hunter1'
                return {'ok': True, 'saved': [name] if name == 'Hunter0' else [], 'frightened': [] if name == 'Hunter0' else [name]}
            return {'ok': True}

        fight = _Fight.__new__(_Fight)
        fight.test = self
        fight.daemon = _Daemon()
        fight.daemon.config.boss_gear_checks = False
        fight.daemon.aoe_reply = aoe
        fight.mgr = krayt_mod.KraytHuntManager(rng=random.Random(5))
        fight.now = 0.0
        fight.clients = [_client('Hunter0', 10, (100.0, 52.0, 2.0)), _client('Hunter1', 11, (101.0, 52.0, 2.0))]
        fight.players = {10: _player_obj(10, (100.0, 52.0, 2.0)), 11: _player_obj(11, (101.0, 52.0, 2.0))}
        fight.krayt = None
        fight.mgr.start_hunt(fight.daemon, now=0.0, lead_sec=0)
        fight.step()
        fight.krayt = {'id': fight.mgr.hunt['krayt_id'], 'pos': [100.0, 50.0, 2.0], 'hp': 30000, 'facing': 0.0, 'attackTarget': 10}
        fight.step(0.5)
        fears = [op for op in fight.daemon.ops_named('aoe_resolve') if str(op[9]).startswith('fear:')]
        self.assertEqual(2, len(fears))
        self.assertEqual('fear:35:30', fears[0][9])
        self.assertEqual({'Hunter0'}, fight.mgr.hunt['fear_immune'])
        self.assertTrue(any('Hunter1 freezes in fear' in s for s in fight.daemon.said))
        self.assertFalse([s for s in fight.daemon.said if s.startswith('[')])   # #268: no bracketed callouts
        fight.krayt['hp'] = 1  # layer 1 breaks; 2 of 3 left at full is 66.7%, still P1
        fight.step(0.5)
        fight.krayt['hp'] = 20000  # 50000/90000 = 55.6%: phase 2
        fight.step(0.5)
        fears = [op for op in fight.daemon.ops_named('aoe_resolve') if str(op[9]).startswith('fear:')]
        self.assertEqual(3, len(fears), 'only Hunter1 is checked again')
        self.assertEqual(2, fight.mgr.hunt['phase'])
        del daemon_reply

    def _checked_fight(self, protected_name):
        """Two hunters; the engine's check answers that only `protected_name` is protected."""
        def aoe(args):
            effect = str(args[9])
            if 'check:' in effect:
                others = [n for n in ('Hunter0', 'Hunter1') if n != protected_name]
                return {'ok': True, 'protected': [protected_name], 'unprotected': others,
                        'uncrafted': ['Hunter1'] if 'Hunter1' in others else []}
            return {'ok': True}

        fight = _Fight.__new__(_Fight)
        fight.test = self
        fight.daemon = _Daemon()
        fight.daemon.aoe_reply = aoe
        fight.mgr = krayt_mod.KraytHuntManager(rng=random.Random(5))
        fight.now = 0.0
        fight.clients = [_client('Hunter0', 10, (100.0, 52.0, 2.0)), _client('Hunter1', 11, (101.0, 52.0, 2.0))]
        fight.players = {10: _player_obj(10, (100.0, 52.0, 2.0)), 11: _player_obj(11, (101.0, 52.0, 2.0))}
        fight.krayt = None
        fight.mgr.start_hunt(fight.daemon, now=0.0, lead_sec=0)
        fight.step()
        fight.krayt = {'id': fight.mgr.hunt['krayt_id'], 'pos': [100.0, 50.0, 2.0], 'hp': 30000, 'facing': 0.0,
                       'attackTarget': 10}
        return fight

    def test_frightful_presence_is_a_lethal_terror_check_warned_3_s_ahead(self):
        fight = self._checked_fight('Hunter0')
        fight.step(0.5)  # the pull
        self.assertTrue(any('steadfast core' in s for s in fight.daemon.said), 'the world names what answers it')
        marks = [op for op in fight.daemon.ops_named('telegraph') if str(op[1]).startswith('krayt_terror')]
        self.assertEqual(1, len(marks))
        self.assertEqual('36.00', marks[0][6])
        self.assertFalse([op for op in fight.daemon.ops_named('aoe_resolve') if 'check:' in str(op[9])],
                         'nothing lands before the warning runs out')
        self.assertFalse(fight.daemon.ops_named('kill'))
        fight.step(2.0)
        self.assertFalse(fight.daemon.ops_named('kill'), 'still inside the 3 s warning')
        fight.step(1.5)
        checks = [op for op in fight.daemon.ops_named('aoe_resolve') if 'check:' in str(op[9])]
        self.assertEqual(['check:fear'], [str(op[9]) for op in checks])
        self.assertEqual([('kill', 11)], fight.daemon.ops_named('kill'), 'only the unprotected hunter dies')
        self.assertEqual(['Hunter1'], fight.mgr.last_check['killed'])
        self.assertTrue(any('breaks Hunter1' in s for s in fight.daemon.said))
        self.assertTrue(any('Store-bought protection did not hold for Hunter1' in s for s in fight.daemon.said))
        self.assertFalse([s for s in fight.daemon.said if s.startswith('[')])   # #268: no bracketed callouts

    def test_venom_deluge_is_a_toxin_check_30_s_after_the_pull_and_hurts_the_protected(self):
        fight = self._checked_fight('Hunter1')
        fight.step(0.5)
        fight.run(4.0)  # the terror check resolves: Hunter0 dies
        self.assertEqual([('kill', 10)], fight.daemon.ops_named('kill'))
        fight.run(26.0)
        self.assertFalse([op for op in fight.daemon.ops_named('aoe_resolve') if 'check:poison' in str(op[9])])
        fight.run(5.0)
        deluge = [op for op in fight.daemon.ops_named('aoe_resolve') if 'check:poison' in str(op[9])]
        self.assertEqual(1, len(deluge))
        self.assertEqual('damage+check:poison', deluge[0][9])
        self.assertEqual('30.00', deluge[0][5])
        self.assertGreater(int(deluge[0][8]), 0, 'protected hunters still take a hit')
        self.assertTrue(any('antitoxin filter' in s for s in fight.daemon.said))
        self.assertEqual(2, len(fight.daemon.ops_named('kill')))

    def test_alerts_name_both_threats_only_with_checks_on(self):
        daemon = _Daemon()
        mgr = krayt_mod.KraytHuntManager(rng=random.Random(5))
        mgr.start_hunt(daemon, now=0.0)
        for t in (0.0, 600.0, 840.0):
            mgr.step(daemon, [], {}, t)
        stirring = [n['what'] for n in daemon.news if n['phase'] == 'stirring']
        self.assertTrue(stirring)
        self.assertTrue(all('steadfast core' in w and 'antitoxin filter' in w for w in stirring))
        daemon = _Daemon()
        daemon.config.boss_gear_checks = False
        mgr = krayt_mod.KraytHuntManager(rng=random.Random(5))
        mgr.start_hunt(daemon, now=0.0)
        for t in (0.0, 600.0, 840.0):
            mgr.step(daemon, [], {}, t)
        self.assertFalse(any('steadfast' in n['what'] for n in daemon.news))

    def test_no_deluge_with_checks_off(self):
        fight = self._checked_fight('Hunter0')
        fight.daemon.config.boss_gear_checks = False
        fight.run(80.0)
        self.assertFalse([op for op in fight.daemon.ops_named('aoe_resolve') if 'check:' in str(op[9])])
        self.assertFalse(fight.daemon.ops_named('kill'))

    def test_phase_3_frenzy_stacks_every_30_s_and_the_swarm_comes_at_15_percent(self):
        fight = _Fight(self, players=2)
        fight.krayt['hp'] = 1
        fight.step(0.5)
        fight.krayt['hp'] = 1
        fight.step(0.5)
        fight.krayt['hp'] = 20000  # 20000/90000 = 22%: phase 3
        fight.step(0.5)
        self.assertEqual(3, fight.mgr.hunt['phase'])
        fight.run(61)
        frenzy = [op for op in fight.daemon.ops_named('tune_npc') if op[2] == '-' and op[3] == '-']
        self.assertEqual(['1.100', '1.200'], [op[8] for op in frenzy])
        self.assertEqual([], fight.daemon.adds)
        fight.krayt['hp'] = 13000  # 14%
        fight.step(0.5)
        self.assertEqual(2, len(fight.daemon.adds), 'one wraid per engaged hunter')
        fight.step(0.5)
        self.assertEqual(2, len(fight.daemon.adds), 'once per hunt')

    def test_phases_never_go_back_when_a_layer_mends(self):
        fight = _Fight(self, players=2)
        fight.krayt['hp'] = 1
        fight.step(0.5)
        fight.krayt['hp'] = 1
        fight.step(0.5)
        fight.krayt['hp'] = 20000
        fight.step(0.5)
        self.assertEqual(3, fight.mgr.hunt['phase'])
        fight.krayt['hp'] = 29000  # a mended layer is 32%, P2 territory
        fight.step(0.5)
        self.assertEqual(3, fight.mgr.hunt['phase'])

    def test_with_no_hunter_near_for_60_s_it_returns_to_its_lair_and_mends_this_layer_only(self):
        fight = _Fight(self, players=2)
        fight.step(0.5)  # pulled
        fight.krayt['hp'] = 1
        fight.step(0.5)
        fight.krayt['hp'] = 12000
        fight.krayt['pos'] = [160.0, 50.0, 2.0]
        for p in fight.players.values():
            p['pos'] = [300.0, 300.0, 2.0]
        for c in fight.clients:
            c['guest']['position'] = [300.0, 300.0, 2.0]
        old = fight.krayt['id']
        fight.run(59)
        self.assertFalse(fight.daemon.ops_named('remove_object'))
        fight.run(2)
        self.assertIn(('remove_object', old), fight.daemon.ops)
        spawns = fight.daemon.ops_named('spawn')
        self.assertEqual(('100.00', '50.00', '2.00'), spawns[-1][2:5], 'back at the anchor')
        self.assertEqual(2, fight.mgr.hunt['layers_left'], 'layers broken stay broken')
        self.assertEqual(krayt_mod.LAYER_HP, fight.mgr.hunt['hp'])

    def test_no_leash_before_the_pull(self):
        daemon = _Daemon()
        mgr = krayt_mod.KraytHuntManager(rng=random.Random(5))
        mgr.start_hunt(daemon, now=0.0, lead_sec=0)
        far = _client('Far', 10, (400.0, 400.0, 2.0))
        mgr.step(daemon, [far], {10: _player_obj(10, (400.0, 400.0, 2.0))}, 0.0)
        kid = mgr.hunt['krayt_id']
        kobj = {'id': kid, 'pos': [100.0, 50.0, 2.0], 'hp': 30000, 'facing': 0.0}
        for t in range(1, 200):
            mgr.step(daemon, [far], {10: _player_obj(10, (400.0, 400.0, 2.0)), kid: kobj}, float(t))
        self.assertFalse(daemon.ops_named('remove_object'))

    def test_a_krayt_killed_past_min_one_hp_loses_only_that_layer(self):
        fight = _Fight(self, players=2)
        old = fight.krayt['id']
        fight.krayt['dead'] = True
        fight.step(0.5)
        self.assertIn(('remove_object', old), fight.daemon.ops)
        self.assertEqual(2, fight.mgr.hunt['layers_left'])
        self.assertEqual(0, len(fight.daemon.credits), 'no rewards yet')

    def test_a_lost_krayt_resurfaces_with_its_hp_and_a_failed_spawn_ends_cleanly(self):
        fight = _Fight(self, players=2)
        fight.krayt['hp'] = 17000
        fight.step(0.5)
        fight.krayt = None
        fight.step(0.5)
        fight.step(0.5)
        fight.step(0.5)
        self.assertEqual(('sethp', fight.mgr.hunt['krayt_id'], 17000), fight.daemon.ops_named('sethp')[-1])
        fight.daemon.spawn_fails = True
        fight.step(0.5)
        fight.step(0.5)
        fight.step(0.5)
        self.assertIsNone(fight.mgr.hunt)
        self.assertEqual([], fight.daemon.credits)

    def test_the_window_ending_lets_it_escape_with_no_rewards(self):
        fight = _Fight(self, players=2)
        kid = fight.krayt['id']
        fight.run(1801, dt=10.0)
        self.assertIsNone(fight.mgr.hunt)
        self.assertIn(('remove_object', kid), fight.daemon.ops)
        self.assertTrue(any('escaped' in b for b in fight.daemon.broadcasts))
        self.assertEqual([], fight.daemon.credits)

    def test_a_kill_pays_every_hunter_present(self):
        fight = _Fight(self, players=2)
        fight.step(0.5)
        fight.krayt['hp'] = 1
        fight.step(0.5)
        fight.krayt['hp'] = 1
        fight.step(0.5)
        fight.krayt['dead'] = True
        fight.step(0.5)
        self.assertIsNone(fight.mgr.hunt)
        self.assertEqual({'Hunter0', 'Hunter1'}, {c[0] for c in fight.daemon.credits})
        self.assertEqual(1, fight.mgr.hunts_completed)
        self.assertTrue(any('has fallen' in b for b in fight.daemon.broadcasts))

    def test_shutdown_and_stop_leave_nothing_behind_and_pay_nobody(self):
        fight = _Fight(self, players=2)
        kid = fight.krayt['id']
        self.assertTrue(fight.mgr.cleanup(fight.daemon))
        self.assertIn(('remove_object', kid), fight.daemon.ops)
        self.assertIsNone(fight.mgr.hunt)
        self.assertFalse(fight.mgr.cleanup(fight.daemon))
        fight2 = _Fight(self, players=1)
        self.assertTrue(fight2.mgr.stop(fight2.daemon, now=fight2.now))
        self.assertFalse(fight2.mgr.stop(fight2.daemon, now=fight2.now))
        self.assertEqual([], fight.daemon.credits + fight2.daemon.credits)

    def test_the_boss_hud_shows_the_layer_and_phase(self):
        fight = _Fight(self, players=2)
        fight.krayt['hp'] = 1
        fight.step(0.5)
        fight.krayt['hp'] = 25000
        hud = fight.mgr.active_boss_hud(fight.by_id())
        self.assertEqual('Elder Krayt Matriarch - hide 2/3', hud['name'])
        self.assertEqual((25000, 30000, 1, 3), (hud['hp'], hud['max_hp'], hud['wave'], hud['total_waves']))
        self.assertIn('hide layer 2 of 3', fight.mgr.status_summary(fight.daemon, fight.now))


class _Rng:
    """Always rolls the same value: 0.99 picks the last catalyst, never the Pearl."""

    def __init__(self, value=0.99):
        self.value = value

    def random(self):
        return self.value

    def choice(self, seq):
        return seq[0]


class KraytRewardsTest(unittest.TestCase):
    def test_level_45_and_up_get_core_lots_catalyst_and_schematic(self):
        daemon = _Daemon()
        guest = _client('Revan', 10)
        out = raids_mod.award_krayt_hunt_rewards(daemon, guest, 'Revan', level=50, rng=random.Random(1))
        kinds = [g[0] for g in daemon.craft_mgr.grants]
        self.assertEqual(['core', 'lot', 'catalyst', 'schematic'], kinds)
        self.assertEqual('salvage_core_t3', daemon.craft_mgr.grants[0][2])
        self.assertEqual(2, daemon.craft_mgr.grants[1][4])
        self.assertIn(out['catalyst'], {c for c, _ in raids_mod.KRAYT_CATALYST_WEIGHTS})
        self.assertIn(out['schematic'], raids_mod.KRAYT_SCHEMATIC_IDS)
        self.assertEqual([('Revan', 0, 10000)], daemon.credits)
        self.assertEqual({'sand_people': 75, 'hunters_lodge': 75}, daemon.players['Revan']['reputation'])
        self.assertEqual([('Revan', 'elite', 1)], daemon.bounty_mgr.progress)
        self.assertIn('Krayt Skull', daemon.players['Revan']['raid_trophies'])
        self.assertIn('Krayt Slayer', daemon.players['Revan']['raid_titles'])

    def test_under_45_get_credits_reputation_trophy_and_title_only(self):
        daemon = _Daemon()
        out = raids_mod.award_krayt_hunt_rewards(daemon, _client('Mission', 11), 'Mission', level=30, rng=random.Random(1))
        self.assertEqual([], daemon.craft_mgr.grants)
        self.assertIsNone(out['catalyst'])
        self.assertEqual([('Mission', 0, 10000)], daemon.credits)
        self.assertEqual(75, daemon.players['Mission']['reputation']['sand_people'])
        self.assertIn('Krayt Slayer', daemon.players['Mission']['raid_titles'])

    def test_the_fourth_kill_without_a_pearl_is_a_pearl(self):
        daemon = _Daemon()
        got = [raids_mod.award_krayt_hunt_rewards(daemon, _client('Bastila', 12), 'Bastila', level=50, rng=_Rng())['catalyst']
               for _ in range(5)]
        self.assertEqual(['krayt_venom_sac'] * 3 + ['krayt_dragon_pearl', 'krayt_venom_sac'], got)
        self.assertEqual(1, daemon.players['Bastila']['krayt_pearl_misses'])
        self.assertEqual(5, daemon.players['Bastila']['krayt_kills'])

    def test_catalyst_weights_are_40_30_30(self):
        rng = random.Random(9)
        counts = {}
        for _ in range(6000):
            cat = raids_mod.roll_krayt_catalyst(rng, 0)
            counts[cat] = counts.get(cat, 0) + 1
        self.assertAlmostEqual(0.40, counts['krayt_dragon_pearl'] / 6000, delta=0.03)
        self.assertAlmostEqual(0.30, counts['elder_krayt_scale'] / 6000, delta=0.03)
        self.assertAlmostEqual(0.30, counts['krayt_venom_sac'] / 6000, delta=0.03)

    def test_krayt_catalysts_are_bind_on_pickup_and_fit_their_families(self):
        for cat_id, families in (
            ('krayt_dragon_pearl', {'lightsaber', 'shortsaber'}),
            ('elder_krayt_scale', {'armor', 'robe'}),
            ('krayt_venom_sac', {'vibroblade', 'blaster', 'pistol'}),
        ):
            self.assertIn(cat_id, econ_mod.BOP_CATALYST_IDS)
            self.assertTrue(econ_mod.is_raid_restricted(cat_id))
            self.assertEqual(families, set(craft_mod.RAID_CATALYSTS[cat_id]['families']))
        self.assertEqual(90, craft_mod.RAID_CATALYSTS['krayt_dragon_pearl']['quality_bonus'])
        self.assertEqual(90, max(c['quality_bonus'] for c in craft_mod.RAID_CATALYSTS.values()))

    def test_krayt_schematics_drop_only_from_the_krayt(self):
        krayt = set(raids_mod.KRAYT_SCHEMATIC_IDS)
        self.assertEqual(4, len(krayt))
        self.assertFalse(krayt & set(raids_mod.ALL_RAID_SCHEMATIC_IDS))
        families = {craft_mod.VARIANT_SCHEMATICS[raids_mod.RAID_SCHEMATIC_IDS[bp]]['family'] for bp in krayt}
        self.assertEqual({'lightsaber', 'armor', 'vibroblade', 'robe'}, families)
        for bp in krayt:
            self.assertEqual(40, craft_mod.VARIANT_SCHEMATICS[raids_mod.RAID_SCHEMATIC_IDS[bp]]['bonus_q'])
        for table in raids_mod.RAID_REWARD_TABLES.values():
            self.assertFalse(krayt & set(table.get('schematics_pool') or ()))

    def test_the_real_crafting_store_accepts_every_krayt_grant(self):
        with tempfile.TemporaryDirectory() as tmp:
            daemon = _Daemon()
            daemon.craft_mgr = craft_mod.CraftingManager(Path(tmp), server_seed=77, lock=threading.RLock())
            for _ in range(4):
                out = raids_mod.award_krayt_hunt_rewards(daemon, _client('Carth', 13), 'Carth', level=50, rng=_Rng())
            rec = daemon.craft_mgr._ensure_crafter_unlocked('Carth')
            self.assertEqual(1, rec['catalysts'].get('krayt_dragon_pearl'))
            self.assertEqual(3, rec['catalysts'].get('krayt_venom_sac'))
            self.assertEqual(4, rec['schematic_scrolls'].get(out['schematic']))
            self.assertEqual(4, daemon.craft_mgr.salvage_balance('Carth').get('salvage_core_t3'))


if __name__ == '__main__':
    unittest.main()
