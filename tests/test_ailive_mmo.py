"""Unit & budget tests for AILIVE-1: Lazy NPC Cards, Prompt Compiler & Server Joule Caps."""
from __future__ import annotations

import json
from pathlib import Path
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from kotor_player2 import (  # noqa: E402
    ailive_cards as cards_mod,
    ailive_compiler as comp_mod,
    sandbox_server as sbx_srv,
)


class _DummyStructuredClient:
    calls = 0

    def __init__(self, *args, **kwargs):
        self.last_model = 'player2/test-120b'

    def _structured_call(self, messages, name, schema, kind, check, **kwargs):
        _DummyStructuredClient.calls += 1
        return check({
            'reply': 'Your record precedes you on Taris. Choose carefully.',
            'npc_bark': 'Speak your piece.',
            'proposed_action': 'none',
            'offer_index': -1,
            'mood': 'cautious',
        })


class AILiveCardsCompilerAndCapsTests(unittest.TestCase):
    def test_220_lazy_npc_cards_12kb_cap_lru_churn_and_corrupt_recovery(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = cards_mod.NpcCardStore(Path(tmp))
            # Zero background files before interaction
            self.assertEqual(store.existing_keys(), [])
            self.assertEqual(store.minted_count, 0)

            for i in range(220):
                c = store.load_or_mint(
                    f'npc_{i:03d}',
                    name=f'Arbiter_{i}',
                    role=('leader' if i % 4 == 0 else 'merchant'),
                    faction_id=('jedi_order' if i % 2 == 0 else 'the_exchange'),
                    zone_id='tar_m02aa',
                )
                self.assertEqual(set(c['traits'].keys()), {'duty', 'suspicion', 'greed', 'nerve'})
            self.assertEqual(store.minted_count, 220)
            self.assertEqual(len(store.existing_keys()), 220)

            # Heavy multi-player churn (50 distinct players) + 40 memories must stay strictly <= 12 KB & retain traits + active player
            hot = store.load_or_mint('npc_000')
            base_ts = 1_700_000_000.0
            for m_idx in range(40):
                cards_mod.append_prose_memory(
                    hot,
                    f'Prose event #{m_idx}: long skirmish report near Taris Lower City cantina sector alpha-{m_idx}.' * 2,
                    importance=(0.95 if m_idx == 39 else 0.25),
                    now=base_ts + m_idx * 30,
                )
            for p_idx in range(50):
                cards_mod.update_player_relation(
                    hot,
                    f'Player_{p_idx:02d}',
                    trust_delta=(p_idx % 20) - 5,
                    fear_delta=p_idx % 10,
                    deed=f'Deed #{p_idx} completed in frontier',
                    now=base_ts + 2000 + p_idx,
                )
            saved = store.save(hot, keep_player='Player_49')
            raw_bytes = len(store.path_for('npc_000').read_bytes())
            self.assertLessEqual(raw_bytes, cards_mod.MAX_CARD_BYTES)
            self.assertLessEqual(len(saved['relations']), cards_mod.MAX_PLAYER_RELATIONS)
            self.assertIn('Player_49', saved['relations'])
            self.assertEqual(set(saved['traits'].keys()), {'duty', 'suspicion', 'greed', 'nerve'})

            # High-importance memory survives fade_memories while stale low-importance chatter expires
            cards_mod.fade_memories(saved, now=base_ts + 400_000.0, half_life_sec=7200.0)
            self.assertTrue(any('event #39' in m['text'] for m in saved['mem_prose']))

            # Corrupted JSON file gracefully re-mints without throwing
            corrupt_path = store.path_for('corrupt_npc')
            corrupt_path.parent.mkdir(parents=True, exist_ok=True)
            corrupt_path.write_text('{bad json!!!', encoding='utf-8')
            repaired = store.load_or_mint('corrupt_npc', name='RepairedBroker', role='quest_broker')
            self.assertGreaterEqual(store.corrupt_recovered, 1)
            self.assertEqual(repaired['name'], 'RepairedBroker')

    def test_role_rag_uses_embed_on_demand_and_falls_back_cleanly_offline(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = cards_mod.NpcCardStore(Path(tmp))
            c = store.load_or_mint('vorn', name='Vorn', role='leader', faction_id='mandalorians')
            cards_mod.append_prose_memory(c, 'Recovered stolen beskar crate from Black Vulkars.', importance=0.8)
            cards_mod.append_prose_memory(c, 'Delivered kolto shipment to Manaan dock.', importance=0.6)

            # Offline fallback matches beskar cleanly with 0 embed calls
            rag_off = cards_mod.NpcRoleRag()
            res_off = rag_off.retrieve(c, 'beskar crate')
            self.assertEqual(rag_off.embed_calls, 0)
            self.assertIn('beskar', res_off[0]['text'].lower())

            # Live embed_fn called on demand only during retrieval
            def fake_embed(texts):
                out = []
                for t in texts:
                    low = t.lower()
                    out.append([1.0, 0.0] if 'kolto' in low or 'manaan' in low else [0.0, 1.0])
                return out

            rag_live = cards_mod.NpcRoleRag(embed_fn=fake_embed)
            res_live = rag_live.retrieve(c, 'manaan kolto')
            self.assertEqual(rag_live.embed_calls, 1)
            self.assertIn('kolto', res_live[0]['text'].lower())

    def test_precondition_prompt_compiler_slashes_prompt_at_least_40_pct_without_monolithic_fallback(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = cards_mod.NpcCardStore(Path(tmp))
            leader_card = store.load_or_mint('bastila', name='Vrook Lamar', role='leader', faction_id='jedi_order')
            leader_card['ledger'] = [{'secret_id': 'sec1', 'tier': 'strategic', 'summary': 'Star Map fragment located beneath Dantooine ruins.'}]
            leader_card['receipts'] = [{'action': 'start_induction', 'reason': 'Level 8 required for Trials'}]

            vendor_card = store.load_or_mint('dock_merchant', name='Saro', role='merchant', faction_id='')
            base_player = {'name': 'Kael', 'level': 10, 'class_key': 'guardian', 'alignment_band': 'light', 'affiliations': ['jedi_order']}

            leader_ctx = {
                'npc': {'name': 'Vrook Lamar', 'role': 'leader', 'faction_id': 'jedi_order', 'title': 'Council Master'},
                'zone_label': 'Dantooine Enclave',
                'planet': 'Dantooine',
                'card': leader_card,
                'player': base_player,
                'tone': {'tone': 'respectful'},
                'induction_status': {'status': 'eligible', 'detail': 'Ready for Trials of the Jedi Order at Lv 8+.'},
                'can_adjust_tariff': True,
                'is_contestable_zone': True,
                'zone_owner': 'jedi_order',
                'zone_challenger': 'sith_academy',
                'capture_progress': 42.0,
                'active_quests': [{'archetype': 'cull_hunt', 'title': 'Clear Kath Hounds', 'has_required_item': True}],
                'available_offers': [{'title': 'Defend the Plains'}, {'title': 'Investigate Ruins'}],
                'recalled_memories': [{'kind': 'prose', 'text': 'Saved padawan on Taris'}],
                'negotiation': {'topic': 'Alliance Fee', 'ask_value': 300, 'min_tolerance': 210, 'offer_value': 220, 'patience': 3},
            }
            vendor_ctx = {
                'npc': {'name': 'Saro', 'role': 'merchant', 'faction_id': '', 'title': 'Dock Trader'},
                'zone_label': 'Upper City Dock',
                'planet': 'Taris',
                'card': vendor_card,
                'player': base_player,
                'tone': {'tone': 'neutral'},
                'can_adjust_tariff': False,
                'is_contestable_zone': False,
            }

            c_leader = comp_mod.compile_npc_prompt(leader_ctx, max_chars=2400)
            c_vendor = comp_mod.compile_npc_prompt(vendor_ctx, max_chars=2400)

            self.assertLessEqual(c_vendor['char_count'], c_leader['char_count'] * 0.60)
            self.assertIn('faction_induction', c_vendor['skipped_reasons'])
            self.assertIn('tariff_authority', c_vendor['skipped_reasons'])
            self.assertIn('secret_ledger', c_vendor['skipped_reasons'])
            self.assertNotIn('INDUCTION AUTHORITY', c_vendor['system_prompt'])
            self.assertIn('GROUNDING RULES', c_vendor['system_prompt'])

            # Extreme tiny budget trims optional blocks, keeps mandatory blocks, never emits monolithic fallback
            c_tight = comp_mod.compile_npc_prompt(leader_ctx, max_chars=650)
            self.assertTrue(c_tight['trimmed_blocks'])
            self.assertIn('identity', c_tight['included_blocks'])
            self.assertIn('honesty_grounding', c_tight['included_blocks'])
            self.assertLessEqual(c_tight['char_count'], 650)

    def test_idle_zero_calls_and_hourly_joule_cap_fallback(self):
        with tempfile.TemporaryDirectory() as tmp:
            _DummyStructuredClient.calls = 0
            cfg = sbx_srv.SandboxServerConfig(
                ai_provider='player2',
                max_llm_calls_per_hour=2,
            ).clean()
            router = sbx_srv.SandboxAiRouter(
                Path(tmp), cfg, client_factory=_DummyStructuredClient, ai_cooldown_sec=0.0,
            )
            try:
                # Idle shard spends zero calls
                self.assertEqual(router.ai_telemetry_snapshot()['attempted'], 0)

                dossier = {
                    'zone_label': 'Upper City',
                    'planet': 'Taris',
                    'npc': {'name': 'Zax', 'role': 'quest_broker', 'title': 'Bounty Master', 'faction_id': 'hunters_lodge'},
                    'player': {'name': 'Vex', 'level': 5, 'class_key': 'scoundrel', 'alignment_band': 'gray', 'act_title': 'Act I'},
                    'induction_status': {'status': 'none', 'detail': ''},
                    'active_quests': [],
                    'available_offers': [],
                }
                fb = {'reply': 'Fallback board active.', 'npc_bark': '', 'proposed_action': 'none', 'offer_index': -1, 'mood': 'cautious'}

                r1 = router.run_grounded_npc_turn(dossier, 'Any bounties?', fallback=fb, compiled_prompt='Short prompt 1')
                r2 = router.run_grounded_npc_turn(dossier, 'More details?', fallback=fb, compiled_prompt='Short prompt 2')
                r3 = router.run_grounded_npc_turn(dossier, 'Third ask!', fallback=fb, compiled_prompt='Short prompt 3')

                self.assertEqual(_DummyStructuredClient.calls, 2)
                self.assertFalse(r1.get('capped'))
                self.assertFalse(r2.get('capped'))
                self.assertTrue(r3.get('capped'))
                self.assertEqual(r3['reply'], 'Fallback board active.')

                snap = router.ai_telemetry_snapshot()
                self.assertEqual(snap['executed'], 2)
                self.assertEqual(snap['capped'], 1)
                self.assertEqual(snap['fallback'], 1)
                self.assertGreaterEqual(snap['skip_reasons'].get('npc:capped', 0), 1)
            finally:
                router.shutdown()


if __name__ == '__main__':
    unittest.main()
