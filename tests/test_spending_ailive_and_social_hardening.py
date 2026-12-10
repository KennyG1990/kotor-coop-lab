"""Regression & Adversarial Negative Tests for Spending-Cap, AiLive Exploit/Validator & Social Hardening."""
from __future__ import annotations

import datetime
import json
from pathlib import Path
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from kotor_player2 import (  # noqa: E402
    ailive_cards as cards_mod,
    ailive_councils as councils_mod,
    ailive_decisions as dec_mod,
    ailive_negotiate as neg_mod,
    budget as budget_mod,
    conquest as conquest_mod,
    mmo_social as social_mod,
    openrouter_catalog as or_cat,
)


class _FakeSayDaemon:
    def __init__(self):
        self.sent: list[tuple[str, str, str]] = []

    def _sandbox_op(self, op: str, target: str, text: str):
        self.sent.append((op, target, text))


class SpendingCapHardeningTests(unittest.TestCase):
    def test_budget_rejects_nan_inf_bool_and_preserves_daily_cap(self):
        with tempfile.TemporaryDirectory() as td:
            df = Path(td) / 'joules-today.json'
            today = datetime.date.today().isoformat()
            # Pre-existing corrupt file with NaN start + 1000 calls (500j >> 200j cap)
            df.write_text(
                json.dumps({'date': today, 'start': float('nan'), 'calls': 1000, 'by': {'A': 1000, 'bad': float('nan')}}),
                encoding='utf-8',
            )
            cb = budget_mod.CallBudget(daily=200, day_file=df, joules=lambda: 50.0, floor=10.0)
            self.assertGreaterEqual(cb.spent_today(), 500.0)
            with self.assertRaises(budget_mod.OverBudget):
                cb.take('companion_talk', 'A')

            # Corrupt joules provider returning NaN / Inf cannot poison spent_today or bypass cap
            df2 = Path(td) / 'joules-today-2.json'
            cb2 = budget_mod.CallBudget(daily=1.0, day_file=df2, joules=lambda: float('nan'), floor=10.0)
            cb2.take('companion_talk', 'A')
            cb2.take('companion_talk', 'A')  # 2 * 0.5 == 1.0 == daily
            with self.assertRaises(budget_mod.OverBudget):
                cb2.take('companion_talk', 'A')
            saved = json.loads(df2.read_text(encoding='utf-8'))
            self.assertIsNone(saved['start'])
            self.assertEqual(saved['calls'], 2)

            # Invalid numeric configurations raise ValueError cleanly before mutating state
            for bad_daily in (float('nan'), float('inf'), -1, True):
                with self.assertRaises(ValueError):
                    budget_mod.CallBudget(daily=bad_daily)
                with self.assertRaises(ValueError):
                    cb2.configure(daily=bad_daily)
            for bad_share in (float('nan'), float('inf'), -0.1, 1.5, True):
                with self.assertRaises(ValueError):
                    budget_mod.CallBudget(day_share=bad_share)
                with self.assertRaises(ValueError):
                    cb2.configure(day_share=bad_share)
            for bad_cap in (float('nan'), float('inf'), 0, -5, True):
                with self.assertRaises(ValueError):
                    cb2.member('A', joules_cap=bad_cap)
            for bad_floor in (float('nan'), float('inf'), -1.0, True):
                with self.assertRaises(ValueError):
                    budget_mod.CallBudget(floor=bad_floor)
                with self.assertRaises(ValueError):
                    cb2.configure(floor=bad_floor, set_floor=True)

    def test_daily_joules_env_rejects_nan_and_inf(self):
        import os
        old = os.environ.get('KOTOR_PLAYER2_JOULES_PER_DAY')
        try:
            for bad_env in ('nan', 'inf', '-inf', '-50', '0', 'abc'):
                os.environ['KOTOR_PLAYER2_JOULES_PER_DAY'] = bad_env
                self.assertEqual(budget_mod.daily_joules(200), 200)
            os.environ['KOTOR_PLAYER2_JOULES_PER_DAY'] = '150'
            self.assertEqual(budget_mod.daily_joules(200), 150.0)
        finally:
            if old is None:
                os.environ.pop('KOTOR_PLAYER2_JOULES_PER_DAY', None)
            else:
                os.environ['KOTOR_PLAYER2_JOULES_PER_DAY'] = old

    def test_openrouter_spend_ledger_blocks_nan_inf_bool_and_ignores_corrupt_entries(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            self.assertEqual(or_cat.record_spend(root, 0.50, layer='talk', model='m1', now=1000.0), 1)
            for bad_cost in (float('nan'), float('inf'), -float('inf'), -1.0, 101.0, True, False, 'nan'):
                with self.subTest(bad_cost=bad_cost):
                    self.assertIsNone(or_cat.record_spend(root, bad_cost, layer='talk', model='m1', now=1001.0))

            summary = or_cat.spend_summary(root, now=1005.0)
            self.assertEqual(summary['calls_1h'], 1)
            self.assertEqual(summary['cost_1h'], 0.5)

            # Even if external/corrupt openrouter-spend.json contains NaN/Inf/-5/True, summary ignores them
            spend_path = root / or_cat.SPEND_FILE
            spend_path.write_text(json.dumps({
                'entries': [
                    {'t': 1000.0, 'c': 0.50, 'layer': 'talk', 'model': 'm1'},
                    {'t': 1001.0, 'c': float('nan'), 'layer': 'talk', 'model': 'm1'},
                    {'t': 1002.0, 'c': float('inf'), 'layer': 'talk', 'model': 'm1'},
                    {'t': 1003.0, 'c': -5.0, 'layer': 'talk', 'model': 'm1'},
                    {'t': 1004.0, 'c': True, 'layer': 'talk', 'model': 'm1'},
                ]
            }), encoding='utf-8')
            loaded = or_cat._load_spend_entries(root)
            self.assertEqual(len(loaded), 1)
            cleaned_summary = or_cat.spend_summary(root, now=1010.0)
            self.assertEqual(cleaned_summary['calls_1h'], 1)
            self.assertEqual(cleaned_summary['cost_1h'], 0.5)

            # parse_models skips NaN / Infinity / negative prices cleanly
            parsed = or_cat.parse_models({'data': [
                {'id': 'bad/nan', 'pricing': {'prompt': 'NaN', 'completion': '0.1'}},
                {'id': 'bad/inf', 'pricing': {'prompt': '0.1', 'completion': 'Infinity'}},
                {'id': 'ok/model', 'pricing': {'prompt': '0.0001', 'completion': '0.0002'}, 'supported_parameters': ['response_format'], 'context_length': 64000, 'top_provider': {'max_completion_tokens': 4096}},
            ]})
            self.assertEqual([m['id'] for m in parsed], ['ok/model'])


class AiLiveExploitAndValidatorTests(unittest.TestCase):
    def test_negotiate_blocks_duplicate_item_exploit_and_bad_credits(self):
        card = {'npc_key': 'merch', 'name': 'Saro', 'role': 'merchant', 'traits': {'duty': 5, 'greed': 5, 'suspicion': 5, 'nerve': 5}}
        sess = neg_mod.start_negotiation_session(card, 'Alice', ask_value=2000, base_offer=0)

        # Negative: offering 10x copies of an item when player only holds 1 must fail cleanly
        duped = neg_mod.step_negotiation_round(
            sess, card,
            offer_credits=0,
            offer_items=['g_w_sbrcrstl02'] * 10,
            player_credits=0,
            player_inventory=['g_w_sbrcrstl02'],
        )
        self.assertFalse(duped['ok'])
        self.assertIn('need 10, have 1', duped['reason'])

        # Negative: set inventory represents at most 1 copy -> 2 copies fail, 1 copy accepted for inventory check
        duped_set = neg_mod.step_negotiation_round(
            sess, card,
            offer_credits=0,
            offer_items=['g_w_sbrcrstl02', 'g_w_sbrcrstl02'],
            player_credits=0,
            player_inventory={'g_w_sbrcrstl02'},
        )
        self.assertFalse(duped_set['ok'])
        self.assertIn('need 2, have 1', duped_set['reason'])

        # Negative: NaN / Inf / bool / negative offer_credits rejected cleanly without raising
        for bad_cred in (float('nan'), float('inf'), True, -50, 'abc'):
            ev = neg_mod.evaluate_offer_for_npc(card, bad_cred, ask_value=200)
            self.assertFalse(ev['valid'])
            step_res = neg_mod.step_negotiation_round(sess, card, offer_credits=bad_cred, player_credits=5000)
            self.assertFalse(step_res['ok'])

        # Positive: player holding 2 real copies offering 2 copies succeeds cleanly when tolerance is met
        sess2 = neg_mod.start_negotiation_session(card, 'Alice', ask_value=900, base_offer=0)
        ok_multi = neg_mod.step_negotiation_round(
            sess2, card,
            offer_credits=100,
            offer_items=['g_w_sbrcrstl02', 'g_w_sbrcrstl02'],
            player_credits=200,
            player_inventory=['g_w_sbrcrstl02', 'g_w_sbrcrstl02'],
        )
        self.assertTrue(ok_multi['ok'])
        self.assertEqual(ok_multi['status'], 'agreed')

    def test_npc_decision_and_council_validators_reject_nan_bool_and_nondict(self):
        with tempfile.TemporaryDirectory() as td:
            store = cards_mod.NpcCardStore(Path(td))
            card = store.load_or_mint('qmaster', name='Vex', role='leader', faction_id='republic_fleet')
            ctx = {
                'npc': {'name': 'Vex', 'role': 'leader', 'faction_id': 'republic_fleet'},
                'can_adjust_tariff': True,
                'negotiation': {'min_tolerance': 100, 'offer_value': 120},
                'available_offers': [{'id': 'o1'}],
            }

            # NaN / Inf / string / bool tariff_delta_pct rejected with visible receipt
            for bad_delta in (float('nan'), float('inf'), -float('inf'), 'ten', True):
                res = dec_mod.validate_npc_decision(
                    card, 'Alice', {'action': 'adjust_local_tariff', 'tariff_delta_pct': bad_delta}, ctx,
                )
                self.assertFalse(res['ok'])
                self.assertEqual(res['accepted_action'], 'none')
                self.assertFalse(res['state_mutated'])

            # Non-dict proposed payloads rejected without crashing
            for non_dict in ('bad', [1, 2], 42):
                res = dec_mod.validate_npc_decision(card, 'Alice', non_dict, ctx)
                self.assertFalse(res['ok'])

            # Invalid credit_amount, offer_value, counter_credits, offer_index rejected cleanly
            for bad_prop in (
                {'action': 'issue_local_bounty', 'bounty_credits': float('inf')},
                {'action': 'issue_local_bounty', 'bounty_credits': True},
                {'action': 'accept_offer', 'offer_value': 'bad'},
                {'action': 'counter_offer', 'counter_credits': 10**9},
                {'action': 'dispatch_contract', 'offer_index': 'zero'},
            ):
                res = dec_mod.validate_npc_decision(card, 'Alice', bad_prop, ctx)
                self.assertFalse(res['ok'])

            # Council move & convene_faction_council reject non-dict LLM proposals & NaN pressures safely
            cm = conquest_mod.ConquestManager(Path(td) / 'conquest')
            pic = {'faction_id': 'republic_fleet', 'faction_name': 'Republic Fleet', 'short_name': 'Republic', 'rival_targets': ['sith_academy']}
            self.assertFalse(councils_mod.validate_council_move('bad', pic, conquest_mgr=cm)['ok'])

            class _BadRouter:
                def has_live_backend(self):
                    return True

                def run_council_sitting(self, picture, legal, fallback=None):
                    return 'not-a-dict'

            convened = councils_mod.convene_faction_council(pic, conquest_mgr=cm, ai_router=_BadRouter())
            self.assertFalse(convened['valid'])
            self.assertEqual(convened['source'], 'llm_invalid')

            picked = councils_mod.probabilistic_council_roll({
                'bad_nan': float('nan'),
                'bad_inf': float('inf'),
                'bad_bool': True,
                'republic_fleet': 100,
            })
            self.assertEqual(picked, ['republic_fleet'])


class SocialControlCharHardeningTests(unittest.TestCase):
    def test_guilds_and_whispers_block_or_strip_control_characters(self):
        with tempfile.TemporaryDirectory() as td:
            gm = social_mod.GuildManager(Path(td))
            for bad_name in ('Bad\x00Name', 'Bad\nName', 'Bad\x1b[31mName'):
                ok, msg = gm.create('Alice', 'ORDO', bad_name)
                self.assertFalse(ok)
                self.assertIn('control characters', msg)

            ok_good, _ = gm.create('Alice', 'ORDO', '  Clan Ordo  ')
            self.assertTrue(ok_good)
            self.assertEqual(gm.guild_of('Alice')['name'], 'Clan Ordo')

            daemon = _FakeSayDaemon()
            clients = [
                {'id': 1, 'name': 'Alice', 'guest': {'name': 'Alice'}},
                {'id': 2, 'name': 'Bob', 'guest': {'name': 'Bob'}},
            ]
            ok_gc, line_gc = gm.guild_chat(daemon, 'Alice', clients[0], 'Hello\x00\x1b[31m world\r\n!', clients)
            self.assertTrue(ok_gc)
            self.assertNotIn('\x00', line_gc)
            self.assertNotIn('\x1b', line_gc)

            wm = social_mod.WhisperManager()
            ok_w, line_w = wm.whisper(daemon, 'Alice', clients[0], 'Bob\x00', 'Psst\x00\x1bhi', clients)
            self.assertTrue(ok_w)
            self.assertNotIn('\x00', line_w)
            self.assertNotIn('\x1b', line_w)
            for _op, _tgt, delivered in daemon.sent:
                self.assertNotIn('\x00', delivered)
                self.assertNotIn('\x1b', delivered)


if __name__ == '__main__':
    unittest.main()
