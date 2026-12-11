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
            daemon.cluster_store.set_keep_open(True)
            hang_ev = threading.Event()
            try:
                daemon.initialize_world()
                daemon.step()

                # Trigger natural NPC dialogue + rapid spam -> daemon.step() MUST stay < 50ms even while LLM hangs!
                host.say_from('Aria', 'Inspector Garren, hello — any work here?')
                host.say_from('Aria', 'tell me more')
                host.say_from('Aria', 'tell me another thing')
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
                self.assertEqual(seen_timeout, [dict(timed_out=True)])
            finally:
                hang_ev.set()
                router.shutdown(wait=False)
                daemon.shutdown()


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
            self.assertIn('on the job board', line_offer)
            self.assertNotIn('#', line_offer)

            # Case 2: verbose quest-inquiry with proposed_action='none' still points at the job board or names an offer
            out_none = story_mod.validate_and_apply_pdva(
                daemon, broker_rec, 'DarthVex', guest,
                dict(reply=verbose_reply, npc_bark='', proposed_action='none', offer_index=-1, mood='cautious'),
                dossier,
            )
            line_none = host.said[-1]
            self.assertLessEqual(len(line_none), 180)
            self.assertLessEqual(len(line_none.encode('utf-8')), 200)
            self.assertTrue(
                'job board' in line_none.lower() or any(off['title'] in line_none for off in daemon.board_offers),
                f'Expected the job board or an offer title in {line_none!r}',
            )
            router.shutdown(wait=False)

    def test_clean_spoken_dialogue_and_no_murder_spoiler_leak(self):
        cleaned = story_mod._clean_spoken_dialogue(
            '*nods slowly* [Inquisitor Drexus — Sith Investigator] \u201cBring me the pack before Side\u2011Alley dawn \u2014 hurry!\u201d *smirks*',
            'Inquisitor Drexus',
        )
        self.assertEqual(cleaned, 'Bring me the pack before Side-Alley dawn - hurry!')
        self.assertTrue(cleaned.isascii())

        seen_prompts = []

        class InspectingClient:
            last_model = 'mock-voice-120b'

            def __init__(self, gid, *, route=None, root=None, **kw):
                pass

            def _structured_call(self, messages, name, schema, resource, check, **kw):
                seen_prompts.append(messages[0]['content'])
                # Intentionally noisy reply with asterisk actions + prefix + long trailing text
                return check(dict(
                    spoken='*leans over datapad* [Inquisitor Drexus] Investigate the dock body — never reveal Suspect GuiltyOne.',
                    npc_bark='*glares* Find the truth!',
                    mood='conspiratorial',
                ))

        with tempfile.TemporaryDirectory() as tmp:
            root = _make_fake_mod_root(Path(tmp) / 'mod')
            host = ChatCapableHost(module='korr_m33aa')
            host.add_client(9, 'DarthVex', [4.0, 2.0, 0.0], credits=500, level=5)
            cfg = sbx_srv.SandboxServerConfig(zone_id='korr_m33aa', bot_count=0).clean()
            router = sbx_srv.SandboxAiRouter(root, cfg, client_factory=InspectingClient)
            daemon = sbx_srv.SandboxServerDaemon(
                root, host, Path(tmp) / 'srv', cfg, ai_router=router, seed=11,
            )
            daemon.initialize_world()
            daemon.step()

            mq = dq_mod.build_deterministic_quest(daemon.zone, 'murder_investigation', player_level=5, rng=random.Random(3))
            culprit = mq['suspects'][mq['culprit_index']]['name']
            packet = story_mod.build_quest_beat_packet(
                daemon, mq, mq['patron_name'], 'Arbiter', 'quest_briefing', 'DarthVex', host.clients[0],
                extra=dict(
                    victim_name=mq['victim_name'],
                    suspects=[s['name'] for s in mq['suspects']],
                    evidence_label=mq['evidence_label'],
                    culprit_name=culprit,
                    culprit_index=mq['culprit_index'],
                ),
            )
            self.assertNotIn('culprit_name', packet['extra'])
            self.assertNotIn('culprit_index', packet['extra'])
            fb = story_mod.build_offline_beat_voice(packet)
            vres = router.voice_quest_beat(packet, fallback=fb)
            emitted = story_mod.emit_voiced_quest_beat(daemon, packet, vres, npc_id=841)
            self.assertTrue(seen_prompts)
            self.assertNotIn('is_guilty', seen_prompts[0])
            self.assertNotIn('culprit_name', seen_prompts[0])
            self.assertNotIn('culprit_index', seen_prompts[0])
            self.assertNotIn('*', emitted['spoken'])
            self.assertNotIn('*', emitted['npc_bark'])
            self.assertLessEqual(emitted['wire_chars'], 180)
            self.assertLessEqual(emitted['wire_bytes'], 200)
            router.shutdown(wait=False)

    def test_async_quest_beat_voicing_drives_beats_without_stalling_step(self):
        prompts = []

        class SequencedVoiceClient:
            last_model = 'mock-p2-120b'

            def __init__(self, gid, *, route=None, root=None, **kw):
                pass

            def _structured_call(self, messages, name, schema, resource, check, **kw):
                sys_p = messages[0]['content']
                prompts.append((name, sys_p))
                if 'beat=confront_persuade' in sys_p:
                    return check(dict(spoken='Mercy works, spacer! Grab the pack and forget my face.', npc_bark='Grab it!', mood='desperate'))
                if 'beat=suspect_confront' in sys_p:
                    return check(dict(spoken='Keep your voice down! Those port logs are forged, accept 300 credits instead.', npc_bark='Not here!', mood='conspiratorial'))
                if 'beat=disputant_plea' in sys_p:
                    return check(dict(spoken='Our guild held that charter fifty seasons before those smugglers docked!', npc_bark='Hear us!', mood='cautious'))
                if 'beat=quest_complete' in sys_p:
                    return check(dict(spoken='Well settled without blood spilled — take your cut cleanly.', npc_bark='', mood='warm'))
                return check(dict(spoken='Engine facts locked — take this sector lead and watch your flank.', npc_bark='Stay sharp.', mood='respectful'))

        with tempfile.TemporaryDirectory() as tmp:
            root = _make_fake_mod_root(Path(tmp) / 'mod')
            host = ChatCapableHost(module='tar_m02aa')
            host.add_client(11, 'Kaelen', [10.0, 20.0, 0.0], credits=500, level=5)
            cfg = sbx_srv.SandboxServerConfig(zone_id='tar_m02aa', ai_provider='player2', bot_count=0).clean()
            router = sbx_srv.SandboxAiRouter(root, cfg, client_factory=SequencedVoiceClient)
            daemon = sbx_srv.SandboxServerDaemon(
                root, host, Path(tmp) / 'srv', cfg, ai_router=router, seed=19,
            )
            daemon.cluster_store.set_keep_open(True)
            try:
                daemon.initialize_world()
                daemon.step()

                guest = host.clients[0]
                # 1. Stolen heirloom: quest_briefing -> thief confront_persuade -> drop loot -> quest_complete
                hq = dq_mod.build_deterministic_quest(daemon.zone, 'stolen_heirloom_recovery', player_level=5, rng=random.Random(5))
                self.assertTrue(daemon._accept_dynamic_quest('Kaelen', guest, hq))
                live_hq = daemon._ensure_player('Kaelen')['active_dynamic_quests'][-1]
                sp_id = daemon.dq_spawns[live_hq['qid']]['thief_id']
                daemon._open_thief_confront_menu(11, 'Kaelen', guest, live_hq, sp_id)
                daemon._pending_menus[11][1]()  # Persuade option -> async quest beat #2
                host.granted_by_who.setdefault('11', []).append(live_hq['required_item_tpl'])
                live_hq['stages'][1]['done'] = True
                live_hq['stage_index'] = 2
                daemon._handle_dynamic_quest_turnin('Kaelen', guest, live_hq, resolution='standard')

                # 2. Disputant plea voice dispatch via sequential beat without cooldown drop
                dq = dq_mod.build_deterministic_quest(daemon.zone, 'faction_diplomacy_mediation', player_level=5, rng=random.Random(9))
                self.assertTrue(daemon._accept_dynamic_quest('Kaelen', guest, dq))
                live_dq = daemon._ensure_player('Kaelen')['active_dynamic_quests'][-1]
                host.interactions.append(dict(clientId=11, player='Kaelen', role=f"dq_disp_{live_dq['qid']}_0", targetId=901))
                host.interactions.append(dict(clientId=11, player='Kaelen', role=f"dq_disp_{live_dq['qid']}_1", targetId=902))

                t0 = time.monotonic()
                daemon.step()
                self.assertLess(time.monotonic() - t0, 0.08)
                for _ in range(30):
                    time.sleep(0.02)
                    daemon.step()
                    if router.inflight_count() == 0 and len(getattr(daemon, '_last_voiced_beats', ())) >= 6:
                        break
                beats = list(getattr(daemon, '_last_voiced_beats', ()))
                kinds = [b['beat_kind'] for b in beats]
                self.assertIn('quest_briefing', kinds)
                self.assertIn('confront_persuade', kinds)
                self.assertIn('quest_complete', kinds)
                self.assertEqual(kinds.count('disputant_plea'), 2)
                self.assertTrue(all(b['source'] == 'player2' for b in beats))
                self.assertTrue(any('Forged' in line or 'Mercy works' in line for line in host.said))
            finally:
                router.shutdown(wait=False)
                daemon.shutdown()

    def test_pdva_invalid_offer_index_corrupt_chronicle_self_heal_and_nonfinite_extra(self):
        import json as _json

        with tempfile.TemporaryDirectory() as tmp:
            root = _make_fake_mod_root(Path(tmp) / 'mod')
            host = ChatCapableHost(module='tar_m02aa')
            host.add_client(12, 'Mira', [10.0, 20.0, 0.0], credits=400, level=5)
            cfg = sbx_srv.SandboxServerConfig(zone_id='tar_m02aa', bot_count=0).clean()
            daemon = sbx_srv.SandboxServerDaemon(root, host, Path(tmp) / 'srv', cfg, seed=13)
            daemon.initialize_world()
            daemon.step()

            # 1. Corrupt chronicle fields self-heal under ensure_chronicle and serialize with allow_nan=False
            corrupt_prec = {
                'alignment': float('nan'),
                'last_level': 'bad',
                'reputation': {'hidden_beks': float('inf')},
                'destiny': 'bad_scalar',
                'chronicle': {
                    'act': 'NaN',
                    'pacing_counter': float('inf'),
                    'traits': {'honorable': float('nan'), 'corrupt': True, 'scholar': 'bad'},
                    'deeds': [{'ts': float('nan'), 'kind': 'cull_hunt', 'title': 'T', 'alignment_delta': True}],
                    'nemeses': [{'nemesis_id': 'n1', 'name': 'Krel', 'status': 'active', 'encounters': float('nan'), 'created_ts': float('inf')}],
                },
            }
            ch = story_mod.ensure_chronicle(corrupt_prec)
            self.assertEqual(ch['act'], 1)
            self.assertEqual(ch['pacing_counter'], 0)
            self.assertEqual(ch['traits']['honorable'], 0)
            self.assertEqual(ch['traits']['corrupt'], 0)
            self.assertEqual(story_mod.alignment_band_of(float('nan')), 'gray')
            self.assertIn('[CHRONICLE]', story_mod.format_story_chronicle(corrupt_prec))
            _json.dumps(ch, allow_nan=False)

            # 2. PDVA rejects None/'bad'/NaN/True offer_index cleanly without raising
            npc_rec = {'id': 'bad', 'name': 'Inspector Garren', 'role': 'quest_broker', 'faction_id': 'hidden_beks'}
            dossier = {'npc_key': '', 'speech': 'any work?', 'zone_id': 'tar_m02aa'}
            for bad_idx in (None, 'bad', float('nan'), float('inf'), True):
                out = story_mod.validate_and_apply_pdva(
                    daemon,
                    npc_rec,
                    'Mira',
                    host.clients[0],
                    {'reply': 'Here is a lead.', 'proposed_action': 'offer_storylet', 'offer_index': bad_idx},
                    dossier,
                )
                self.assertEqual(out['applied_action'], 'none', bad_idx)
                self.assertEqual(out['rejected_reason'], 'Invalid offer_index outside live board.', bad_idx)

            # 3. build_quest_beat_packet drops NaN/Inf from extra & clamps negative side_index
            pkt = story_mod.build_quest_beat_packet(
                daemon,
                {'qid': 'q1', 'archetype': 'faction_diplomacy_mediation', 'disputants': ['A', 'B'], 'dispute_claims': ['Claim 0', 'Claim 1']},
                'A',
                'disputant',
                'disputant_plea',
                'Mira',
                host.clients[0],
                extra={'side_index': -2, 'bad_nan': float('nan'), 'bad_inf': float('inf'), 'good_n': 3},
            )
            self.assertEqual(pkt['extra']['disputant_side_index'], 0)
            self.assertEqual(pkt['extra']['good_n'], 3)
            self.assertNotIn('bad_nan', pkt['extra'])
            self.assertNotIn('bad_inf', pkt['extra'])
            _json.dumps(pkt, allow_nan=False)


if __name__ == '__main__':
    unittest.main()
