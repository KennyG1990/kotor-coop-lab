"""RAID-3 (#205) Phase 2: raid, world and holodeck bosses get Legendary Resistance, 3 per encounter attempt.

The engine spends a charge when a tuned boss fails a save against an enemy's effect (creature.cpp); these tests cover
how the host grants and refills the charges. Also #276 (holodeck tuning) and #277 (droid plating's argument slot,
in test_mercenary_squads)."""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
for p in (ROOT, ROOT / 'tests'):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

from kotor_player2 import flashpoint as fp_mod  # noqa: E402
from kotor_player2.mmo_raids import HOLODECK_PRESETS, HolodeckPracticeManager  # noqa: E402
from test_raid3_world_boss_legendary import _fight  # noqa: E402
from test_raid_hp_layers import _ravager  # noqa: E402

def _grants(ops) -> list:
    """The tune_npc ops that only set Legendary Resistance."""
    out = []
    for op in ops:
        name, args = (op[0], tuple(op[1])) if len(op) == 2 and isinstance(op[1], tuple) else (op[0], tuple(op[1:]))
        if name == 'tune_npc' and len(args) == 11 and list(args[1:10]) == ['-'] * 9:
            out.append(args)
    return out


class _Daemon:
    def __init__(self, reply=None, fail=False):
        self.ops, self.reply, self.fail = [], reply, fail

    def _sandbox_op(self, *args):
        self.ops.append(args)
        if self.fail:
            raise RuntimeError('host gone')
        return self.reply


def test_the_grant_changes_nothing_else_and_reads_the_engine_count():
    d = _Daemon(reply={'ok': True, 'legendaryResist': 3})
    assert fp_mod.grant_legendary_resistance(d, 555) == 3
    assert d.ops == [('tune_npc', 555, '-', '-', '-', '-', '-', '-', '-', '-', '-', 3)]
    assert fp_mod.LEGENDARY_RESIST_PER_ATTEMPT == 3


def test_an_engine_without_legendary_resistance_or_a_failed_op_reads_as_none():
    assert fp_mod.grant_legendary_resistance(_Daemon(reply={'ok': True}), 555) is None
    assert fp_mod.grant_legendary_resistance(_Daemon(fail=True), 555) is None


def test_a_raid_boss_gets_three_and_a_wipe_refills_them():
    d, mgr = _ravager(players=4)
    assert [a[0] for a in _grants(d.host.ops)] == [555]
    assert _grants(d.host.ops)[0][-1] == 3
    mgr.reset_encounter(reason='wipe')
    mgr._start_stage3()   # the next attempt reaches the boss again
    assert len(_grants(d.host.ops)) == 2


def test_a_world_boss_fight_gets_three_once_and_again_after_it_breaks_off():
    d, wb, boss, bobj, clients, by_id = _fight(players=1)
    t = 0.0
    for _ in range(40):
        wb.tick(boss, bobj, clients, by_id, t)
        t += 0.25
    assert [a[0] for a in _grants(d.host.ops)] == [900], 'one grant for the fight, not one a tick'
    for c in clients:   # everyone walks away
        by_id[c['guest']['id']]['position'] = (80.0, 0.0, 0.0)
    for _ in range(8):
        wb.tick(boss, bobj, clients, by_id, t)
        t += 0.25
    assert len(_grants(d.host.ops)) == 1
    for i, c in enumerate(clients):   # the next attempt
        by_id[c['guest']['id']]['position'] = (5.0, 1.0 + i, 0.0)
    wb.tick(boss, bobj, clients, by_id, t)
    assert len(_grants(d.host.ops)) == 2


def test_a_world_boss_at_full_health_is_not_a_fight_yet():
    d, wb, boss, bobj, clients, by_id = _fight(players=1, hp=20000)
    for i in range(12):
        wb.tick(boss, bobj, clients, by_id, i * 0.25)
    assert not _grants(d.host.ops)


def _holodeck(preset_id: str):
    preset = next(p for p in HOLODECK_PRESETS if p['id'] == preset_id)
    mgr = HolodeckPracticeManager()
    mgr.session = {'preset': preset, 'terminal_pos': (0.0, 0.0, 0.0), 'party_level': 22, 'mobs': {},
                   'telegraphs': [], 'last_tick': 0.0, 'participants': {}}
    d = _Daemon(reply={'id': 901, 'maxhp': 1200, 'hp': 1200, 'x': 4.0, 'y': 0.0, 'z': 0.0})
    assert mgr._spawn_wave(d, 0)
    return [op for op in d.ops if op[0] == 'tune_npc']


def test_a_holodeck_boss_is_tuned_with_a_real_profile_and_legendary_resistance():
    (tune,) = _holodeck('malak_proj')
    _op, _mid, hp, fp, profile, _spells, _feats, level, dmg, ab, ac, resist = tune
    assert profile == 'force_boss'
    assert hp == '-' and int(fp) > 0 and level == 22
    assert float(dmg) > 0 and ab == '-' and ac == '-'
    assert resist == 3


def test_the_parse_droid_keeps_its_light_damage_and_has_no_legendary_resistance():
    (tune,) = _holodeck('dps_dummy')
    assert tune[4] == 'default'
    assert tune[3] == '-', 'no Force pool'
    assert tune[8] == '0.050'
    assert tune[11] == '-'


def test_every_holodeck_profile_is_one_the_engine_knows():
    known = {'default', 'skirmisher', 'force_adept', 'force_boss', 'raid_boss'}
    names = {str(s.get('ai_profile') or '') for p in HOLODECK_PRESETS for wave in p['waves'] for s in wave}
    assert names <= set(HolodeckPracticeManager.HOLO_AI_PROFILES)
    assert set(HolodeckPracticeManager.HOLO_AI_PROFILES.values()) <= known
