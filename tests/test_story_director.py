"""Unit & integration tests for `MMO-BUG-10` (Async `SandboxAiRouter` tick isolation)
and `STORY-1` (Emergent StoryDirector, Act I-IV Chronicle, Nemesis, PDVA NPC Grounding).
"""
from pathlib import Path
import random
import sys
import tempfile
import threading
import time
import unittest

ROOT = Path(__file__).resolve().parents[1]
TESTS_DIR = Path(__file__).resolve().parent
for _p in (ROOT, TESTS_DIR):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

from kotor_player2 import (  # noqa: E402
    dynamic_quests as dq_mod,
    factions as fac_mod,
    sandbox_server as sbx_srv,
    story_director as story_mod,
)
from test_dynamic_quests_and_origins import ChatCapableHost  # noqa: E402
from test_sandbox_server import _make_fake_mod_root  # noqa: E402


class AsyncAiRouterTickIsolationTests(unittest.TestCase):
    def test_slow_llm_never_blocks_daemon_step_and_enforces_cooldown_and_timeout(self):
        call_count = 0
        release_event = threading.Event()

        class SlowClient:
            last_model = 'slow-mock'

            def __init__(self, gid, *, route=None, root=None, **kw):
                self.route = route

            def _structured_call(self, messages, name, schema, resource, check, **kw):
                nonlocal call_count
                call_count += 1
                release_event.wait(timeout=2.0)
                return check(dict(
                    reply='Keep sharp — the Exchange controls the upper docks tonight.',
                    npc_bark='Watch the upper docks.',
                    proposed_action='none',
                    offer_index=-1,
                    mood='cautious',
                ))

        with tempfile.TemporaryDirectory() as tmp:
            root = _make_fake_mod_root(Path(tmp) / 'mod')
            host = ChatCapableHost(module='tar_m02aa')
            host.add_client(7, 'Aria', [10.0, 20.0, 0.0], credits=400, level=5)
            cfg = sbx_srv.SandboxServerConfig(
                zone_id='tar_m02aa',
                ai_provider='player2',
                bot_count=0,
            ).clean()
            router = sbx_srv.SandboxAiRouter(root, cfg, client_factory=SlowClient, ai_cooldown_sec=3.5)
            daemon = sbx_srv.SandboxServerDaemon(
                root, host, Path(tmp) / 'srv', cfg, ai_router=router, seed=3,
            )
            daemon.initialize_world()
            daemon.step()

            # Trigger natural NPC dialogue + rapid spam -> daemon.step() MUST stay < 50ms even while LLM hangs!
            host.say_from('Aria', 'Inspector Garren, hello — any work here?')
            host.say_from('Aria', '!ask tell me more')
            host.say_from('Aria', '!ask another question')
            t0 = time.monotonic()
            daemon.step()
            elapsed = time.monotonic() - t0
            self.assertLess(elapsed, 0.08, f'daemon.step stalled {elapsed:.3f}s on slow LLM')
            self.assertEqual(router.inflight_count(), 1)

            # Release slow LLM worker -> drain on subsequent step delivers chat + npc_bark cleanly on main thread
            release_event.set()
            for _ in range(30):
                time.sleep(0.02)
                daemon.step()
                if any('the Exchange controls the upper docks' in s for s in host.said):
                    break
            self.assertTrue(any('the Exchange controls the upper docks' in s for s in host.said))
            self.assertEqual(router.inflight_count(), 0)
            self.assertLessEqual(call_count, 1)

            # Timeout fallback test on hanging future
            hang_ev = threading.Event()
            seen_timeout = []

            def _hang():
                hang_ev.wait(timeout=3.0)
                return dict(ok=False)

            ok_q, _ = router.submit_async(
                'Vex', 'npc:timeout', _hang,
                lambda res: seen_timeout.append(res),
                fallback=dict(timed_out=True),
                timeout_sec=0.05,
                bypass_cooldown=True,
                now=100.0,
            )
            self.assertTrue(ok_q)
            router.drain_completed(now=100.1)
            hang_ev.set()
            router.shutdown(wait=False)
            self.assertEqual(seen_timeout, [dict(timed_out=True)])


class EmergentStoryAndPdvaGroundingTests(unittest.TestCase):
    def test_character_tailored_storylets_act_evolution_and_nemesis_lifecycle(self):
        rng = random.Random(21)
        zspec = dq_mod.sandbox_mod.ZONE_BY_ID['danm13']

        # Light Jedi Hopeful (Act III, Force, honorable/merciful) vs Dark Scoundrel Defector (Act II, corrupt + Nemesis)
        aria = dict(
            class_key='consular', awakened=True, alignment=90, last_level=10,
            affiliations=['jedi_order'], reputation={'jedi_order': 260},
            starting_zone='danm13',
        )
        story_mod.record_deed(aria, 'righteous_conviction', title='Case A', planet='Dantooine', faction_id='jedi_order', rng=rng)

        vex = dict(
            class_key='scoundrel', awakened=False, alignment=18, last_level=6,
            affiliations=['the_exchange'], reputation={'the_exchange': 110},
            starting_zone='301nar',
        )
        deed_res = story_mod.record_deed(vex, 'faction_defected', title='Betrayed Vulkars', planet='Taris', faction_id='black_vulkars', rng=rng)
        self.assertIsNotNone(deed_res['forged_nemesis'])
        nem = deed_res['forged_nemesis']

        aria_offers = story_mod.StoryDirector.compose_offers_for_player(aria, zspec, player_name='Aria', player_level=10, rng=rng)
        vex_offers = story_mod.StoryDirector.compose_offers_for_player(vex, zspec, player_name='Vex', player_level=6, rng=rng)
        self.assertEqual(len(aria_offers), 3)
        self.assertEqual(len(vex_offers), 3)
        self.assertNotEqual(aria_offers[0].get('storylet_id'), vex_offers[0].get('storylet_id'))
        self.assertEqual(vex_offers[0].get('nemesis_id'), nem['nemesis_id'])

        # Settling the Nemesis deed transitions status -> defeated
        story_mod.record_deed(vex, 'bounty_execution', title=vex_offers[0]['title'], planet='Taris', nemesis_id=nem['nemesis_id'], rng=rng)
        self.assertEqual(story_mod.active_nemeses(vex), [])
        self.assertEqual(nem['status'], 'defeated')
        self.assertIn('Act II', story_mod.format_story_chronicle(vex))

    def test_pdva_rejects_hallucinated_npc_actions_without_inventory_or_role(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = _make_fake_mod_root(Path(tmp) / 'mod')
            host = ChatCapableHost(module='liv_m99aa')
            host.add_client(7, 'Cander', [7.0, -2.0, 8.6], credits=400, level=6)
            cfg = sbx_srv.SandboxServerConfig(zone_id='liv_m99aa', bot_count=0).clean()
            router = sbx_srv.SandboxAiRouter(root, cfg, explicit_key='')
            daemon = sbx_srv.SandboxServerDaemon(
                root, host, Path(tmp) / 'srv', cfg, ai_router=router, seed=8,
            )
            daemon.initialize_world()
            daemon.step()

            leader_rec = next(r for r in daemon.hub_legends.values() if r['role'] == 'leader')
            qm_rec = next(r for r in daemon.hub_legends.values() if r['role'] == 'quartermaster')
            guest = host.clients[0]

            # Hallucination 1: Quartermaster claiming `start_induction` MUST be rejected
            # AND hallucinated LLM reply/bark MUST be replaced by deterministic server reason!
            dossier_qm = story_mod.build_npc_ground_truth_dossier(
                daemon, qm_rec, 'Cander', guest, 'Let me join right now',
                check_inventory_fn=daemon._check_quest_inventory_item,
            )
            barks_before = len(host.barks)
            out1 = story_mod.validate_and_apply_pdva(
                daemon, qm_rec, 'Cander', guest,
                dict(reply='Welcome, Sith Emperor!', npc_bark='Hail Emperor!', proposed_action='start_induction', offer_index=-1, mood='warm'),
                dossier_qm,
            )
            self.assertEqual(out1['applied_action'], 'none')
            self.assertTrue(bool(out1['rejected_reason']))
            self.assertFalse(any('Sith Emperor' in s for s in host.said))
            self.assertIn(out1['rejected_reason'], host.said[-1])
            self.assertEqual(len(host.barks), barks_before)
            self.assertEqual(daemon._ensure_player('Cander')['affiliations'], [])

            # Valid PDVA: Leader starts induction cleanly when eligible
            dossier_lead = story_mod.build_npc_ground_truth_dossier(
                daemon, leader_rec, 'Cander', guest, 'I wish to earn induction.',
                check_inventory_fn=daemon._check_quest_inventory_item,
            )
            out2 = story_mod.validate_and_apply_pdva(
                daemon, leader_rec, 'Cander', guest,
                dict(reply='Face our challenger first.', npc_bark='Prove your steel.', proposed_action='start_induction', offer_index=-1, mood='respectful'),
                dossier_lead,
            )
            self.assertEqual(out2['applied_action'], 'start_induction')
            self.assertTrue(any(q.get('faction_induction_id') == 'mandalorians' for q in daemon._ensure_player('Cander')['active_dynamic_quests']))
            self.assertTrue(bool(host.barks))

            # Hallucination 2: LLM tries `complete_induction` while player lacks proof item -> REJECTED!
            out3 = story_mod.validate_and_apply_pdva(
                daemon, leader_rec, 'Cander', guest,
                dict(reply='You are Mandalorian!', npc_bark='', proposed_action='complete_induction', offer_index=-1, mood='warm'),
                dossier_lead,
            )
            self.assertEqual(out3['applied_action'], 'none')
            self.assertTrue(bool(out3['rejected_reason']))
            self.assertNotIn('mandalorians', daemon._ensure_player('Cander')['affiliations'])
            router.shutdown(wait=False)

    def test_pdva_preserves_grounded_hints_under_verbose_llm_chat_wire_budget(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = _make_fake_mod_root(Path(tmp) / 'mod')
            host = ChatCapableHost(module='korr_m33aa')
            host.add_client(9, 'DarthVex', [4.0, 2.0, 0.0], credits=500, level=5)
            cfg = sbx_srv.SandboxServerConfig(zone_id='korr_m33aa', bot_count=0).clean()
            router = sbx_srv.SandboxAiRouter(root, cfg, explicit_key='')
            daemon = sbx_srv.SandboxServerDaemon(
                root, host, Path(tmp) / 'srv', cfg, ai_router=router, seed=11,
            )
            daemon.initialize_world()
            daemon.step()

            broker_rec = daemon.quest_broker
            guest = host.clients[0]
            verbose_reply = (
                "Plenty of dangerous business stirs in Dreshdae right now, acolyte, if your lightsaber is quick "
                "— though nothing in Sith territory comes cheap or without spilled blood along the valley dunes "
                "and every smugglers' locker holds an unfinished score."
            )
            self.assertGreater(len(verbose_reply), 220)

            dossier = story_mod.build_npc_ground_truth_dossier(
                daemon, broker_rec, 'DarthVex', guest, f"{broker_rec['name']}, any work available here?",
                check_inventory_fn=daemon._check_quest_inventory_item,
            )

            # Case 1: verbose offer_storylet reply stays within _say (180c) & kMaxChatBytes (200b) and keeps '!jobs accept 1'
            out_offer = story_mod.validate_and_apply_pdva(
                daemon, broker_rec, 'DarthVex', guest,
                dict(reply=verbose_reply, npc_bark='', proposed_action='offer_storylet', offer_index=0, mood='conspiratorial'),
                dossier,
            )
            line_offer = host.said[-1]
            self.assertEqual(out_offer['applied_action'], 'offer_storylet')
            self.assertLessEqual(len(line_offer), 180)
            self.assertLessEqual(len(line_offer.encode('utf-8')), 200)
            self.assertIn('!jobs accept 1', line_offer)

            # Case 2: verbose quest-inquiry with proposed_action='none' still retains '!jobs' or an exact offer title
            out_none = story_mod.validate_and_apply_pdva(
                daemon, broker_rec, 'DarthVex', guest,
                dict(reply=verbose_reply, npc_bark='', proposed_action='none', offer_index=-1, mood='cautious'),
                dossier,
            )
            line_none = host.said[-1]
            self.assertLessEqual(len(line_none), 180)
            self.assertLessEqual(len(line_none.encode('utf-8')), 200)
            self.assertTrue(
                '!jobs' in line_none or any(off['title'] in line_none for off in daemon.board_offers),
                f'Expected !jobs or offer title in {line_none!r}',
            )
            router.shutdown(wait=False)


if __name__ == '__main__':
    unittest.main()
