"""Pazaak with their partner (pazaak.py): the model picks each move, the table decides if it is legal, and stakes are
the companion's own credits or nothing (the owner, 2026-11-16)."""
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from kotor_player2 import pazaak  # noqa: E402
from kotor_player2.player2 import KINDS, soften_decision, validate_decision  # noqa: E402

TABLE = dict(active=True, screen='board', wager=0, companionTurn=True, canEndTurn=True, canStand=True,
             companion=dict(total=14, stood=False, board=[8, 6], sets=1, hand=[
                 dict(i=0, card='+3', used=False, playable=True), dict(i=1, card='+-2', used=False, playable=True),
                 dict(i=2, card='-4', used=True, playable=False), dict(i=3, card='special1', used=False, playable=True)]),
             player=dict(total=17, stood=True, board=[10, 7], sets=0))


class TheirMove(unittest.TestCase):
    def test_a_legal_move_is_the_engines_command(self):
        self.assertEqual(pazaak.check_move(dict(action='play', hand_index=0, how='none', say=''), TABLE), 'play 0')
        self.assertEqual(pazaak.check_move(dict(action='play', hand_index=1, how='minus', say=''), TABLE), 'play 1 minus')
        self.assertEqual(pazaak.check_move(dict(action='play', hand_index=1, how='none', say=''), TABLE), 'play 1 plus')
        self.assertEqual(pazaak.check_move(dict(action='play', hand_index=3, how='-2', say=''), TABLE), 'play 3 -2')
        self.assertEqual(pazaak.check_move(dict(action='stand', hand_index=-1, how='none', say=''), TABLE), 'stand')
        self.assertEqual(pazaak.check_move(dict(action='end', hand_index=-1, how='none', say=''), TABLE), 'end')

    def test_what_the_table_does_not_allow_is_refused(self):
        for move in (dict(action='play', hand_index=2, how='none'), dict(action='play', hand_index=9, how='none'),
                     dict(action='play', hand_index=None, how='none'), dict(action='fold')):
            with self.assertRaises(ValueError):
                pazaak.check_move(move, TABLE)
        with self.assertRaises(ValueError):
            pazaak.check_move(dict(action='stand'), dict(TABLE, canStand=False))

    def test_the_table_is_told_as_the_game_reports_it(self):
        words = pazaak.table_words(TABLE, 'Revan')
        self.assertIn('Your board: 8, 6 (total 14)', words)
        self.assertIn("Revan's board: 10, 7 (total 17); they have stood", words)
        self.assertIn('[2] -4 (used)', words)
        self.assertIn('for fun', words)


class TheStake(unittest.TestCase):
    def test_for_fun_unless_credits_are_agreed(self):
        self.assertEqual(pazaak.stake_of(None), 0)
        self.assertEqual(pazaak.stake_of('50'), 50)
        for bad in ('-5', 'lots', '1e9', '9999999'):
            with self.assertRaises(ValueError):
                pazaak.stake_of(bad)

    def test_an_intent_to_play_is_with_their_partner_and_names_a_stake_or_none(self):
        self.assertIn('pazaak', KINDS)
        made = soften_decision(dict(reply='Deal them.', intent=dict(kind='pazaak', target_id=2, skill=None), build=None, remember=[]))
        self.assertEqual(made['intent'], dict(kind='pazaak', target_id=2, skill='0'))
        validate_decision(made)
        kept = soften_decision(dict(reply='Fifty says I win.', intent=dict(kind='pazaak', target_id=2, skill='50'), build=None, remember=[]))
        self.assertEqual(kept['intent']['skill'], '50')
        dropped = soften_decision(dict(reply='All your credits.', intent=dict(kind='pazaak', target_id=2, skill='all'), build=None, remember=[]))
        self.assertEqual(dropped['intent']['kind'], 'keep')


class WhatItLeaves(unittest.TestCase):
    def test_what_happened_says_whose_credits_moved(self):
        self.assertEqual(pazaak.outcome_words('Veya', 'Revan', dict(result='player_won', wager=40, moved=40)),
                         'Veya and Revan played a game of pazaak. Revan won, and Veya paid Revan 40 credits from their own purse.')
        self.assertIn('It was for fun', pazaak.outcome_words('Veya', 'Revan', dict(result='companion_won', wager=0, moved=0)))
        self.assertIn('you won', pazaak.over_note('Veya', 'Revan', dict(result='companion_won'), dict(pazaak_won=2, pazaak_lost=1)))


if __name__ == '__main__':
    unittest.main()
