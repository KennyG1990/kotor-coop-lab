"""Unit tests for AILIVE-2: Agentic Decisions, D&D Negotiation Tables & Hierarchical Gossip."""
from __future__ import annotations

from pathlib import Path
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'tests'))

from kotor_player2 import (  # noqa: E402
    ailive_cards as cards_mod,
    ailive_decisions as dec_mod,
    ailive_gossip as gos_mod,
    ailive_negotiate as neg_mod,
    factions as factions_mod,
    sandbox_server as sbx_srv,
    settings_page,
)
from test_launcher_server import _make_fake_mod_root  # noqa: E402
from test_sandbox_server import FakeDedicatedHost  # noqa: E402


class AILiveDecisionsNegotiationAndGossipTests(unittest.TestCase):
    def test_visible_rejection_receipts_never_silently_rewrite_illegal_llm_choices(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = cards_mod.NpcCardStore(Path(tmp))
            card = store.load_or_mint('saro_vendor', name='Saro', role='merchant', faction_id='')
            ctx = {
                'npc': {'name': 'Saro', 'role': 'merchant', 'faction_id': ''},
                'valid_catalog': {'g_i_medeqpmnt01', 'g_w_lghtsbr01'},
                'induction_status': {'status': 'not_leader', 'detail': 'Not a faction leader'},
                'negotiation': {'min_tolerance': 250, 'offer_value': 120},
                'can_adjust_tariff': False,
            }

            # 1. Hallucinated reward item rejected visibly with receipt (never rewritten to valid item)
            r_item = dec_mod.validate_npc_decision(
                card, 'Kael', {'action': 'dispatch_contract', 'reward_item': 'fake_super_deathstar_01'}, ctx,
            )
            self.assertFalse(r_item['ok'])
            self.assertEqual(r_item['accepted_action'], 'none')
            self.assertIn('Hallucinated', r_item['reason'])
            self.assertEqual(len(card['receipts']), 1)

            # 2. Negative credits rejected
            r_cred = dec_mod.validate_npc_decision(
                card, 'Kael', {'action': 'issue_local_bounty', 'bounty_credits': -500}, ctx,
            )
            self.assertFalse(r_cred['ok'])
            self.assertFalse(r_cred['state_mutated'])

            # 3. Unauthorized induction rejected visibly
            r_ind = dec_mod.validate_npc_decision(card, 'Kael', {'action': 'start_induction'}, ctx)
            self.assertFalse(r_ind['ok'])
            self.assertIn('authority', r_ind['reason'].lower())

            # 4. Accepting below negotiation min_tolerance rejected visibly
            r_low = dec_mod.validate_npc_decision(card, 'Kael', {'action': 'accept_offer', 'offer_value': 120}, ctx)
            self.assertFalse(r_low['ok'])
            self.assertIn('tolerance floor', r_low['reason'].lower())

    def test_multi_round_negotiation_modmenu_floor_and_patience_walkaway_resentment(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = cards_mod.NpcCardStore(Path(tmp))
            card = store.load_or_mint(
                'exchange_broker', name='Loppak', role='quartermaster',
                faction_id='the_exchange', traits={'duty': 4, 'greed': 8, 'suspicion': 6, 'nerve': 6},
            )
            sess = neg_mod.start_negotiation_session(card, 'Vex', topic='Contraband Dock Pass', ask_value=300, base_offer=100)
            min_tol = int(sess['min_tolerance'])
            self.assertGreater(min_tol, 150)

            # Render KotOR ModMenuScreen and validate limits strictly
            spec = neg_mod.render_negotiation_modmenu(sess, card)
            settings_page._validate_spec(spec)
            self.assertEqual(len(spec['rows']), 5)

            # Negative: offer exceeding held credits blocked
            bad_wallet = neg_mod.step_negotiation_round(
                sess, card, offer_credits=250, player_credits=50,
            )
            self.assertFalse(bad_wallet['ok'])
            self.assertIn('Insufficient credits', bad_wallet['reason'])

            # Negative: LLM illegally trying to accept an insulting lowball gets rejected receipt + patience drops
            low1 = neg_mod.step_negotiation_round(
                sess, card,
                offer_credits=30,
                speech='You pathetic scum, take 30 or else!',
                llm_choice={'action': 'accept_offer'},
                player_credits=1000,
            )
            self.assertTrue(low1['ok'])
            self.assertIsNotNone(low1['rejected_receipt'])
            self.assertEqual(low1['verdict'], 'counter_offer')

            # Exhaust patience -> walk away & record negative trust resentment
            sess['patience'] = 1
            walked = neg_mod.step_negotiation_round(
                sess, card, offer_credits=20, speech='Idiot broker!', player_credits=1000,
            )
            self.assertEqual(walked['status'], 'walked_away')
            rel = cards_mod.get_player_relation(card, 'Vex')
            self.assertLess(rel['trust'], 0)

            # Fresh session meeting tolerance succeeds & increases trust
            sess2 = neg_mod.start_negotiation_session(card, 'Mira', topic='Supply Access', ask_value=200)
            ok_deal = neg_mod.step_negotiation_round(
                sess2, card, offer_credits=sess2['fair_value'], speech='Fair alliance terms, please.', player_credits=1000,
            )
            self.assertEqual(ok_deal['status'], 'agreed')
            self.assertGreater(cards_mod.get_player_relation(card, 'Mira')['trust'], 0)

    def test_secrets_and_zero_cost_hierarchical_gossip_with_opsec_and_loose_lips(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = cards_mod.NpcCardStore(Path(tmp))
            # Build faction tree: Superior + Peer + Officer (speaker) + Subordinate + Outsider Rival
            store.load_or_mint('geno_off', name='Agent Krel', role='officer', faction_id='genoharadan', traits={'duty': 8, 'suspicion': 8, 'greed': 4, 'nerve': 7})
            store.load_or_mint('geno_sup', name='Overseer Hulas', role='leader', faction_id='genoharadan', traits={'duty': 9, 'suspicion': 9, 'greed': 5, 'nerve': 8})
            store.load_or_mint('geno_peer', name='Agent Vasha', role='officer', faction_id='genoharadan', traits={'duty': 7, 'suspicion': 7, 'greed': 5, 'nerve': 6})
            store.load_or_mint('geno_sub', name='Initiate Dax', role='recruiter', faction_id='genoharadan')
            store.load_or_mint('bek_outsider', name='Gadon', role='leader', faction_id='hidden_beks')

            # Mint secret strictly onto officer + superior
            gos_mod.mint_secret(
                store, 'geno_kill_list', 'Senate informant marked on Manaan.',
                tier='strategic', faction_id='genoharadan',
                witness_keys=['geno_off'], superior_keys=['geno_sup'], subject_player='Rael',
            )
            self.assertEqual(len(gos_mod.resolve_known_intel(store.get_if_exists('geno_off'))), 1)
            self.assertEqual(len(gos_mod.resolve_known_intel(store.get_if_exists('geno_sup'))), 1)
            self.assertEqual(len(gos_mod.resolve_known_intel(store.get_if_exists('geno_sub'))), 0)
            self.assertEqual(len(gos_mod.resolve_known_intel(store.get_if_exists('bek_outsider'))), 0)

            # Threatening Agent Krel triggers $0 mess-talk upward & across, NEVER downward or to outsiders; OPSEC blocks secret leak
            tone = dec_mod.read_player_tone('You pathetic traitor, I will crush you!')
            self.assertEqual(tone['tone'], 'threatening')
            gossip = gos_mod.propagate_mess_talk(
                store,
                'geno_off',
                player_name='Zane',
                rumor_text='Zane threatened Agent Krel at dock',
                tone=tone,
                tell_others=False,   # threat floor still propagates!
                secret_id='geno_kill_list',
                peer_keys=['geno_peer', 'bek_outsider'],
                superior_keys=['geno_sup'],
                subordinate_keys=['geno_sub'],
            )
            self.assertTrue(gossip['propagated'])
            self.assertEqual(gossip['llm_calls'], 0)
            self.assertTrue(gossip['opsec_blocked'])
            self.assertFalse(gossip['secret_leaked'])

            sup_rel = cards_mod.get_player_relation(store.get_if_exists('geno_sup'), 'Zane')
            peer_rel = cards_mod.get_player_relation(store.get_if_exists('geno_peer'), 'Zane')
            sub_rel = cards_mod.get_player_relation(store.get_if_exists('geno_sub'), 'Zane')
            out_rel = cards_mod.get_player_relation(store.get_if_exists('bek_outsider'), 'Zane')
            self.assertLess(sup_rel['trust'], 0)
            self.assertLess(peer_rel['trust'], 0)
            self.assertEqual(sub_rel['trust'], 0)
            self.assertEqual(out_rel['trust'], 0)
            # Peer still did NOT receive covert secret due to OPSEC
            self.assertEqual(len(gos_mod.resolve_known_intel(store.get_if_exists('geno_peer'))), 0)

            # Loose lips low-duty/low-suspicion NPC CAN leak secret via gossip
            store.load_or_mint('loose_peer', name='Gossip Gus', role='merchant', faction_id='genoharadan', traits={'duty': 2, 'suspicion': 3, 'greed': 8, 'nerve': 3})
            gos_mod.mint_secret(store, 'ops_tip', 'Smuggler drop at Bay 3', tier='operational', faction_id='genoharadan', witness_keys=['loose_peer'])
            leak = gos_mod.propagate_mess_talk(
                store, 'loose_peer', player_name='Zane', rumor_text='Spilled Bay 3 tip',
                tell_others=True, secret_id='ops_tip', peer_keys=['geno_peer'],
            )
            self.assertTrue(leak['secret_leaked'])
            self.assertEqual(len(gos_mod.resolve_known_intel(store.get_if_exists('geno_peer'))), 1)

    def test_faction_leader_negotiation_menu_integration_on_daemon(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = _make_fake_mod_root(Path(tmp) / 'mod')
            host = FakeDedicatedHost(module='tar_m11aa')
            host.clients = [
                dict(id=7, name='Pilot', guest=dict(id=200, name='Pilot', level=5, xp=8000, credits=1500, hp=60, maxHp=60, position=[10.0, 10.0, 0.0], classes=[{'clazz': 0, 'level': 5}])),
            ]
            cfg = sbx_srv.SandboxServerConfig(zone_id='tar_m11aa', bot_count=0).clean()
            d = sbx_srv.SandboxServerDaemon(
                root, host, root / 'srv', cfg, ai_router=sbx_srv.SandboxAiRouter(root, cfg, explicit_key=''),
            )
            d.initialize_world()
            spec = factions_mod.FACTION_BY_ID['hidden_beks']
            leader_rec = dict(id=301, name='Gadon Thek', role='leader', faction_id='hidden_beks', title='Hidden Beks Leader', tag='bek_gadon')

            d._open_faction_leader_menu(7, 'Pilot', host.clients[0], leader_rec, spec)
            menu_spec = d._last_sent_menu if hasattr(d, '_last_sent_menu') else None
            # Row 4 (0-indexed) opens the Negotiation Table
            d.host.chat_lines.append('Pilot: !_menu 4')
            d.step()
            self.assertTrue(any(isinstance(v, dict) and v.get('status') == 'open' for v in d._negotiations.values()))

            # Accepting Full Terms (Row 2) reads live inventory & deducts credits cleanly via 4-arg coopsandbox grant
            d.host.chat_lines.append('Pilot: !_menu 2')
            d.step()
            self.assertTrue(any('coopsandbox inventory 7' in cmd for cmd in host.commands))
            self.assertTrue(any(cmd.startswith('coopsandbox grant 7 0 -') and cmd.endswith(' -') for cmd in host.commands))
            self.assertTrue(any('Agreed:' in ev for ev in d.events))
            self.assertEqual(int((d._ensure_player('Pilot').get('reputation') or {}).get('hidden_beks', 0)), 15)

    def test_negotiation_payment_failure_rolls_back_status_and_reputation(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = _make_fake_mod_root(Path(tmp) / 'mod')
            host = FakeDedicatedHost(module='tar_m11aa')
            host.clients = [
                dict(id=7, name='Pilot', guest=dict(id=200, name='Pilot', level=5, xp=8000, credits=1500, hp=60, maxHp=60, position=[10.0, 10.0, 0.0], classes=[{'clazz': 0, 'level': 5}])),
            ]
            orig_cmd = host.cmd

            def _failing_grant(command):
                if command.startswith('coopsandbox grant 7 0 -'):
                    raise RuntimeError('wallet locked')
                return orig_cmd(command)

            host.cmd = _failing_grant
            cfg = sbx_srv.SandboxServerConfig(zone_id='tar_m11aa', bot_count=0).clean()
            d = sbx_srv.SandboxServerDaemon(
                root, host, root / 'srv', cfg, ai_router=sbx_srv.SandboxAiRouter(root, cfg, explicit_key=''),
            )
            d.initialize_world()
            spec = factions_mod.FACTION_BY_ID['hidden_beks']
            leader_rec = dict(id=301, name='Gadon Thek', role='leader', faction_id='hidden_beks', title='Hidden Beks Leader', tag='bek_gadon')

            d._open_faction_leader_menu(7, 'Pilot', host.clients[0], leader_rec, spec)
            d.host.chat_lines.append('Pilot: !_menu 4')
            d.step()
            d.host.chat_lines.append('Pilot: !_menu 2')
            d.step()

            sess = next(iter(d._negotiations.values()))
            self.assertEqual(sess['status'], 'open')
            self.assertIn('Payment failed', sess['last_note'])
            self.assertTrue(any('Payment failed' in ev for ev in d.events))
            self.assertEqual(int((d._ensure_player('Pilot').get('reputation') or {}).get('hidden_beks', 0)), 0)


if __name__ == '__main__':
    unittest.main()
