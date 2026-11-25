"""Unit tests for Wave 5 F18 / P20: wagered sparring bouts & mid-bout corner coaching (`bouts.py`)."""
from kotor_player2 import bouts


def test_available_stakes_caps_by_both_purses_and_stays_under_seven_rows():
    assert bouts.available_stakes(500, 10) == [0]
    assert bouts.available_stakes(500, 30) == [0, 25]
    assert bouts.available_stakes(40, 200) == [0, 25]
    assert bouts.available_stakes(200, 200) == [0, 25, 50]

    spec, rows = bouts.wager_exchange('Dessa', party_gold=200, guest_credits=200, player_tag='player')
    assert len(spec['options']) == len(rows) == 5
    assert [r['kind'] for r in rows] == ['bout_start', 'bout_start', 'bout_start', 'back', 'leave']


def test_can_offer_bout_requires_safe_hub_out_of_combat_and_rested():
    prof = dict(name='Dessa', introduced=True, sheet=dict(identity=dict(name='Dessa')))
    assert bouts.can_offer_bout(prof, dict(module='ebo_m12aa', fighting=False, connected=True), now=100.0) is True
    assert bouts.can_offer_bout(prof, dict(module='end_m01aa', fighting=False, connected=True), now=100.0) is False
    assert bouts.can_offer_bout(prof, dict(module='ebo_m12aa', fighting=True, connected=True), now=100.0) is False
    assert bouts.can_offer_bout(prof, dict(module='ebo_m12aa', fighting=False, connected=True), active_duel=dict(a=1, b=2), now=100.0) is False
    assert bouts.can_offer_bout(prof, dict(module='ebo_m12aa', fighting=False, connected=True), duel_ended=96.0, now=100.0) is False


def test_check_coach_strips_stage_directions_and_enforces_length():
    ans = bouts.check_coach(dict(
        callout='  "*Keep your back foot planted, Kaela — stop reaching on the jab!*"  ',
        delivery='',
        thought='She drops her left shoulder before stepping in.',
    ))
    assert ans['callout'] == 'Keep your back foot planted, Kaela — stop reaching on the jab!'
    assert '*' not in ans['callout']
    assert 'callout' in ans['delivery']
