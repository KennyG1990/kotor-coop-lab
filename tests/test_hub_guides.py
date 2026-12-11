"""GUIDE-2: greeters at arrival and locals who know the hub."""
from __future__ import annotations

import base64
import json
from pathlib import Path
import random
import sys
import tempfile
import time
import unittest
import unittest.mock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
if str(Path(__file__).resolve().parent) not in sys.path:
    sys.path.insert(0, str(Path(__file__).resolve().parent))

from kotor_player2 import (  # noqa: E402
    ailive_compiler as compiler_mod,
    area_card as area_mod,
    factions as factions_mod,
    sandbox as sbx_mod,
    sandbox_server as sbx_srv,
    story_director as story_mod,
)
from test_dynamic_quests_and_origins import ChatCapableHost, _OfflineAiRouter  # noqa: E402
from test_sandbox_server import _make_fake_mod_root  # noqa: E402


class _LiveRouter(_OfflineAiRouter):
    """A router that answers like a live model, synchronously, and records what it was asked."""

    def __init__(self):
        self.greeting_packets = []
        self.npc_prompts = []

    def has_live_backend(self):
        return True

    def submit_async(self, player_name, request_kind, fn, callback, *, fallback=None, timeout_sec=12.0,
                     bypass_cooldown=False, now=None):
        callback(fn())
        return True, 'queued'

    def voice_hub_greeting(self, packet, *, fallback):
        self.greeting_packets.append(packet)
        return dict(spoken='Healing is southwest of me, the workbench west. Mind the Lower City.',
                    npc_bark='Welcome, spacer.', source='player2', model='test-model')

    def run_grounded_npc_turn(self, dossier, speech, *, fallback, compiled_prompt=''):
        self.npc_prompts.append((speech, compiled_prompt or ''))
        return dict(reply='The Master Crafting Workbench is just west of here.', npc_bark='',
                    proposed_action='none', offer_index=-1, mood='warm')


def _boot(tmp: Path, zone_id: str, *, router=None, pos=(10.0, 20.0, 0.0)):
    root = _make_fake_mod_root(tmp / 'mod')
    mod_dir = root / 'test-install' / 'modules'
    mod_dir.mkdir(parents=True, exist_ok=True)
    for zid in (zone_id, 'tar_m02aa', 'tar_m03aa', 'korr_m35aa'):
        (mod_dir / f'{zid}.rim').write_bytes(b'RIM ')
    host = ChatCapableHost(module=zone_id)
    host.add_client(7, 'Aria', list(pos), credits=500, level=4)
    cfg = sbx_srv.SandboxServerConfig(zone_id=zone_id, galaxy_mode='k1', bot_count=0, jedi_unlock_level=8).clean()
    daemon = sbx_srv.SandboxServerDaemon(root, host, tmp / 'srv', cfg, ai_router=router or _OfflineAiRouter(), seed=17)
    daemon.initialize_world()
    daemon.step()
    return daemon, host


def _greet_now(daemon):
    for info in daemon._pending_greetings.values():
        info['due'] = 0.0
    daemon.step()


def _placed_names(daemon):
    names = {str(r.get('name')) for r in daemon.terminals.values()}
    names |= {str(r.get('name')) for r in daemon.hub_legends.values()}
    for rec in (daemon.quest_broker, daemon.zone_consignment_vendor):
        if isinstance(rec, dict):
            names.add(str(rec.get('name')))
    names |= {str(r.get('name')) for r in (daemon.zone_player_vendors or {}).values()}
    return names


class GreeterPlacementTests(unittest.TestCase):
    def test_every_safe_planet_hub_has_a_greeter_and_ships_do_not(self):
        hubs = [z for z in sbx_mod.ZONE_BY_ID.values() if area_mod.zone_has_greeter(z)]
        self.assertGreaterEqual(len(hubs), 12)
        for z in hubs:
            self.assertIn(z.zone_id, area_mod.GREETERS, z.zone_id)
        for zid in ('ebo_m12aa', 'ship_corvette', 'tar_m03aa', '401dxn'):
            self.assertFalse(area_mod.zone_has_greeter(sbx_mod.ZONE_BY_ID[zid]), zid)

    def test_greeter_stands_at_the_arrival_point_unarmed_and_neutral(self):
        payloads = []
        real_state = ChatCapableHost.state

        def recording_state(host_self, command='netstatus'):
            if command.startswith('cooplegend '):
                payloads.append(json.loads(base64.b64decode(command.split(' ', 1)[1]).decode('utf-8')))
            return real_state(host_self, command)

        with tempfile.TemporaryDirectory() as tmp, unittest.mock.patch.object(ChatCapableHost, 'state', recording_state):
            daemon, host = _boot(Path(tmp), 'tar_m02aa')
            g = daemon.hub_legends[area_mod.GREETER_TAG]
            self.assertEqual(g['name'], 'Sergeant Orlen Vasce')
            plaza = daemon.districts['hub_plaza']
            self.assertLessEqual(((g['pos'][0] - plaza[0]) ** 2 + (g['pos'][1] - plaza[1]) ** 2) ** 0.5, 6.0)
            self.assertTrue(any(c == f"coopsandbox set_faction {g['id']} 5" for c in host.commands), host.commands[-20:])
            body = next(p for p in payloads if p['tag'] == area_mod.GREETER_TAG)
            self.assertEqual(body['weapon_tpl'], '')
            self.assertEqual(body['armor_tpl'], 'g_a_clothes01')

    def test_no_greeter_on_dangerous_ground(self):
        with tempfile.TemporaryDirectory() as tmp:
            daemon, _host = _boot(Path(tmp), 'tar_m03aa')
            self.assertNotIn(area_mod.GREETER_TAG, daemon.hub_legends)

    def test_greeter_comes_back_after_it_is_gone(self):
        with tempfile.TemporaryDirectory() as tmp:
            daemon, host = _boot(Path(tmp), 'tar_m02aa')
            g = daemon.hub_legends[area_mod.GREETER_TAG]
            old_id = g['id']
            host.legends = [x for x in host.legends if x['id'] != old_id]
            daemon.last_npc_check = 0.0
            daemon.step()
            self.assertIn('down_until', g)
            g['down_until'] = 1.0
            daemon.last_npc_check = 0.0
            daemon.step()
            self.assertNotEqual(g['id'], old_id)
            self.assertEqual(g['role'], 'greeter')
            self.assertTrue(any(c == f"coopsandbox set_faction {g['id']} 5" for c in host.commands))


class AreaCardTests(unittest.TestCase):
    def test_card_names_only_what_is_placed_here_with_directions(self):
        with tempfile.TemporaryDirectory() as tmp:
            daemon, _host = _boot(Path(tmp), 'tar_m02aa')
            g = daemon.hub_legends[area_mod.GREETER_TAG]
            card = area_mod.build_area_card(daemon, from_pos=g['pos'])
            placed = _placed_names(daemon)
            self.assertTrue(card['places'])
            for p in card['places']:
                self.assertIn(p['name'].split(',')[0], {n.split(',')[0] for n in placed}, p)
                self.assertTrue(p['where'].startswith('to the ') or p['where'] == 'right here', p)
            names = [p['name'] for p in card['places']]
            self.assertIn('Master Crafting Workbench', names)
            self.assertNotIn(g['name'], ' '.join(names))
            text = area_mod.format_area_card(card)
            self.assertNotIn('!', text)
            for zid in card['exits'] + card['danger']:
                self.assertNotIn('Korriban', zid)

    def test_frontier_card_never_names_a_hub_workbench(self):
        with tempfile.TemporaryDirectory() as tmp:
            daemon, _host = _boot(Path(tmp), 'tar_m03aa')
            card = area_mod.build_area_card(daemon)
            self.assertNotIn('Master Crafting Workbench', [p['name'] for p in card['places']])

    def test_directions_are_words_not_numbers(self):
        self.assertEqual(area_mod.direction_words((0, 0, 0), (0, 10, 0)), 'to the north, close by')
        self.assertEqual(area_mod.direction_words((0, 0, 0), (-20, 0, 0)), 'to the west, a short walk')
        self.assertEqual(area_mod.direction_words((0, 0, 0), (1, 1, 0)), 'right here')
        self.assertEqual(area_mod.direction_words(None, (1, 1, 0)), '')

    def test_hub_npc_prompt_carries_the_area_card(self):
        with tempfile.TemporaryDirectory() as tmp:
            daemon, host = _boot(Path(tmp), 'tar_m02aa')
            npc = daemon.quest_broker
            dossier = story_mod.build_npc_ground_truth_dossier(daemon, npc, 'Aria', host.clients[0], 'where can I fix my armour?')
            self.assertIn('Master Crafting Workbench', dossier['area_text'])
            self.assertIn('area_knowledge', dossier['prompt_telemetry']['included_blocks'])
            self.assertIn('AREA (the only places here', dossier['compiled_prompt'])
            self.assertNotIn('area_knowledge', dossier['prompt_telemetry']['skipped_reasons'])

    def test_area_block_is_skipped_without_a_card(self):
        out = compiler_mod.compile_npc_prompt(dict(npc=dict(name='X', role='npc'), player=dict(name='Aria')))
        self.assertEqual(out['skipped_reasons'].get('area_knowledge'), 'no_area_card')


class ArrivalGreetingTests(unittest.TestCase):
    def test_newcomer_is_greeted_once_naming_real_places_without_a_model(self):
        with tempfile.TemporaryDirectory() as tmp:
            daemon, host = _boot(Path(tmp), 'tar_m02aa')
            self.assertIn('Aria', daemon._pending_greetings)
            _greet_now(daemon)
            lines = [m for _to, m in host.direct_messages if m.startswith('[Sergeant Orlen Vasce] ')]
            self.assertEqual(len(lines), 1, host.direct_messages)
            self.assertTrue(any(name in lines[0] for name in ('Med-Station', 'Workbench')), lines[0])
            self.assertNotIn('!', lines[0].split('] ', 1)[1].rstrip('.!'))
            self.assertIn('tar_m02aa', daemon.players['Aria']['greeted_hubs'])
            self.assertEqual(daemon.guide_log[-1]['source'], 'fallback')

            # A returning player is not greeted again: leave, come back, step on.
            host.clients = []
            daemon.step()
            host.add_client(7, 'Aria', [10.0, 20.0, 0.0], credits=500, level=4)
            daemon._recently_evicted.clear()
            daemon.step()
            self.assertNotIn('Aria', daemon._pending_greetings)
            _greet_now(daemon)
            self.assertEqual(len([m for _to, m in host.direct_messages if m.startswith('[Sergeant Orlen Vasce] ')]), 1)

    def test_greeter_waits_until_the_newcomer_comes_near(self):
        with tempfile.TemporaryDirectory() as tmp:
            daemon, host = _boot(Path(tmp), 'tar_m02aa', pos=(200.0, 200.0, 0.0))
            _greet_now(daemon)
            self.assertIn('Aria', daemon._pending_greetings)
            self.assertFalse([m for _to, m in host.direct_messages if 'Orlen Vasce' in m])
            host.clients[0]['guest']['position'] = list(daemon.hub_legends[area_mod.GREETER_TAG]['pos'])
            daemon.step()
            self.assertNotIn('Aria', daemon._pending_greetings)
            self.assertTrue([m for _to, m in host.direct_messages if 'Orlen Vasce' in m])

    def test_live_model_voices_the_greeting_from_the_area_card(self):
        with tempfile.TemporaryDirectory() as tmp:
            router = _LiveRouter()
            daemon, host = _boot(Path(tmp), 'tar_m02aa', router=router)
            _greet_now(daemon)
            self.assertEqual(len(router.greeting_packets), 1)
            pkt = router.greeting_packets[0]
            self.assertIn('Master Crafting Workbench', pkt['area_text'])
            # Directions are from where the newcomer stands, not from the greeter several metres away.
            envoy = next(r for r in daemon.hub_legends.values() if r.get('role') == 'jedi')
            me = host.clients[0]['guest']['position']
            want = f"{envoy['name']} ({area_mod.direction_words(me, envoy['pos'])})"
            self.assertIn(want, pkt['area_text'])
            self.assertIn(envoy['name'] + ' (' + area_mod.direction_words(me, envoy['pos']), pkt['newcomer_text'])
            self.assertEqual(pkt['player']['name'], 'Aria')
            line = next(m for _to, m in host.direct_messages if m.startswith('[Sergeant Orlen Vasce] '))
            self.assertIn('workbench west', line)
            self.assertEqual(daemon.guide_log[-1]['source'], 'player2')
            g = daemon.hub_legends[area_mod.GREETER_TAG]
            self.assertTrue(any(c.startswith(f"coopsandbox npc_bark {g['id']} ") for c in host.commands))


class ConversationFocusTests(unittest.TestCase):
    def test_plain_question_after_the_greeting_reaches_the_greeter(self):
        with tempfile.TemporaryDirectory() as tmp:
            router = _LiveRouter()
            daemon, host = _boot(Path(tmp), 'tar_m02aa', router=router)
            _greet_now(daemon)
            host.clients[0]['guest']['position'] = list(daemon.hub_legends[area_mod.GREETER_TAG]['pos'])
            host.say_from('Aria', 'where could I get my armour fixed')
            daemon.step()
            self.assertTrue(router.npc_prompts, 'question did not reach the greeter')
            speech, prompt = router.npc_prompts[-1]
            self.assertEqual(speech, 'where could I get my armour fixed')
            self.assertIn('Master Crafting Workbench', prompt)
            self.assertTrue(any('[Sergeant Orlen Vasce]' in s and 'Workbench' in s for s in host.said), host.said[-3:])

    def test_focus_ends_when_the_player_walks_away_or_time_passes(self):
        with tempfile.TemporaryDirectory() as tmp:
            router = _LiveRouter()
            daemon, host = _boot(Path(tmp), 'tar_m02aa', router=router)
            _greet_now(daemon)
            g = daemon.hub_legends[area_mod.GREETER_TAG]
            guest = host.clients[0]
            now = time.monotonic()
            guest['guest']['position'] = [g['pos'][0] + 40.0, g['pos'][1], 0.0]
            self.assertIsNone(daemon._conversation_partner('Aria', guest, now))
            guest['guest']['position'] = list(g['pos'])
            self.assertIs(daemon._conversation_partner('Aria', guest, now), g)
            self.assertIsNone(daemon._conversation_partner('Aria', guest, now + 500.0))

    def test_clicking_the_greeter_starts_a_conversation(self):
        with tempfile.TemporaryDirectory() as tmp:
            router = _LiveRouter()
            daemon, host = _boot(Path(tmp), 'tar_m02aa', router=router)
            daemon._npc_focus.clear()
            g = daemon.hub_legends[area_mod.GREETER_TAG]
            host.clients[0]['guest']['position'] = list(g['pos'])
            leg = next(x for x in host.legends if x['id'] == g['id'])
            leg['talkRequests'] = 1
            daemon.step()
            self.assertTrue(router.npc_prompts)
            self.assertIs(daemon._conversation_partner('Aria', host.clients[0], time.monotonic()), g)


class OrderEnvoyTests(unittest.TestCase):
    def test_joining_lead_is_spoken_words_with_a_real_place(self):
        ids = set(sbx_mod.ZONE_BY_ID)
        for mode in ('k1', 'k2', 'combined'):
            for spec in factions_mod.FACTIONS:
                line = factions_mod.format_faction_lore_lead(spec, galaxy_mode=mode)
                self.assertNotIn('[', line)
                self.assertNotIn('!', line)
                self.assertFalse(any(z in line.split() or f'{z}.' in line for z in ids), line)
                self.assertLessEqual(len("[Master Vandar's Envoy] " + line), 176, line)
        jedi = factions_mod.format_faction_lore_lead(factions_mod.FACTION_BY_ID['jedi_order'], galaxy_mode='k1')
        self.assertIn('Dantooine', jedi)

    def test_envoy_tells_the_truth_about_recruiting(self):
        with tempfile.TemporaryDirectory() as tmp:
            daemon, host = _boot(Path(tmp), 'tar_m02aa')
            sith = next(r for r in daemon.hub_legends.values() if r.get('role') == 'sith')
            ind = story_mod._induction_status_for_npc(daemon, sith, 'Aria', daemon.players['Aria'], 4)
            self.assertNotIn('induction', ind['detail'].lower())
            self.assertIn('Korriban', ind['detail'])
            card = area_mod.build_area_card(daemon)
            entry = next(p for p in card['places'] if p['name'] == sith['name'])
            self.assertEqual(entry['purpose'], 'speaks for the Sith; tells recruits how to join')

    def test_newcomer_is_pointed_to_gear_trade_and_a_side_to_join(self):
        with tempfile.TemporaryDirectory() as tmp:
            daemon, _host = _boot(Path(tmp), 'tar_m02aa')
            picks = [p['purpose'] for p in area_mod.newcomer_places(area_mod.build_area_card(daemon), 3)]
            self.assertIn('crafting', picks[0])
            self.assertIn('buys, sells', picks[1])
            self.assertIn('recruits', picks[2])


class AmbientRemarkTests(unittest.TestCase):
    def test_no_remark_at_boot_then_one_about_a_real_place(self):
        with tempfile.TemporaryDirectory() as tmp:
            daemon, host = _boot(Path(tmp), 'tar_m02aa')
            self.assertFalse([e for e in daemon.guide_log if e['kind'] == 'ambient'])
            g = daemon.hub_legends[area_mod.GREETER_TAG]
            host.clients[0]['guest']['position'] = list(g['pos'])
            daemon._next_ambient_at = 1.0
            daemon.step()
            remarks = [e for e in daemon.guide_log if e['kind'] == 'ambient']
            self.assertEqual(len(remarks), 1)
            placed = {n.split(',')[0] for n in _placed_names(daemon)}
            self.assertTrue(any(n in remarks[0]['line'] for n in placed), remarks[0])

    def test_written_lines_name_real_places(self):
        card = dict(planet='Taris', places=[
            dict(kind='terminal', name='Sanctuary Med-Station', purpose='healing', where='to the west, close by'),
            dict(kind='terminal', name='Master Crafting Workbench', purpose='crafting, repairs and schematics', where='right here'),
        ])
        greet = area_mod.fallback_greeting(card, {}, 'Aria')
        self.assertEqual(greet, 'Welcome to Taris, Aria. The Master Crafting Workbench is right here; '
                                'the Sanctuary Med-Station is to the west, close by.')
        self.assertIn('Med-Station', area_mod.fallback_directions(card, 'Aria'))
        self.assertIn(area_mod.ambient_line(card, random.Random(3)).split("'")[0].split(' ')[-1], 'Med-Station Workbench')
        self.assertEqual(area_mod.fallback_greeting(dict(planet='Taris'), {}, 'Aria'), 'Welcome to Taris, Aria. Keep your credits close.')


if __name__ == '__main__':
    unittest.main()
