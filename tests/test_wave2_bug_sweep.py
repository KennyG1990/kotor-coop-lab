from __future__ import annotations

import json
from pathlib import Path
import tempfile
import unittest

from kotor_player2 import (
    sandbox_server as srv_mod,
    story_director as story_mod,
)


ROOT = Path(__file__).resolve().parents[1]


class _SweepHost:
    def __init__(self):
        self.commands: list[str] = []
        self.clients = [
            {'id': 1, 'name': 'Rook', 'guest': {'id': 501, 'name': 'Rook', 'level': 1, 'xp': 0, 'hp': 24, 'maxHp': 24, 'credits': 100, 'position': [5.0, 5.0, 0.0]}}
        ]

    def cmd(self, text: str) -> dict:
        s = str(text)
        self.commands.append(s)
        if s.startswith('coopsandbox spawn '):
            return {'ok': True, 'output': [json.dumps({'ok': True, 'id': 8101, 'x': 8.0, 'y': 8.0, 'z': 0.0})]}
        return {'ok': True, 'output': [json.dumps({'ok': True})]}

    def state(self, what: str) -> dict:
        if what == 'netstatus':
            return {'clients': list(self.clients)}
        return {'leader': 1, 'player': 1, 'nearby': []}


class Wave2BugSweepTests(unittest.TestCase):
    def test_disputant_plea_and_confront_surrender_framing(self) -> None:
        quest = {
            'qid': 'dq_med_1',
            'archetype': 'faction_diplomacy_mediation',
            'planet': 'Manaan',
            'title': 'Kolto Docking Charter Dispute',
            'briefing': 'Neutral Judge patron briefing that must NOT be leaked to disputants.',
            'patron_name': 'Judge Shael',
            'required_item_label': 'Stolen Heirloom Robes',
            'disputants': ['Republic Envoy Vex', 'Sith Attache Mar'],
            'dispute_claims': ['Republic supply docking fees were doubled unilaterally!', 'Sith freight inspection exceeded court jurisdiction!'],
        }
        pkt_plea = story_mod.build_quest_beat_packet(
            None,
            quest,
            'Republic Envoy Vex',
            'faction_delegate',
            'disputant_plea',
            'Rook',
            None,
            extra={'side_index': 0, 'briefing': 'leak attempt'},
        )
        self.assertEqual(pkt_plea['briefing'], '')
        self.assertEqual(pkt_plea['extra'].get('opposing_disputant'), 'Sith Attache Mar')
        self.assertIn('docking fees', pkt_plea['extra'].get('side_claim', ''))
        fb = story_mod.build_offline_beat_voice(pkt_plea)
        self.assertNotIn('patron briefing', fb['spoken'].lower())

        pkt_conf = story_mod.build_quest_beat_packet(
            None,
            quest,
            'Poacher Varn',
            'challenger_or_thief',
            'confront_persuade',
            'Rook',
            None,
        )
        self.assertTrue(pkt_conf['extra'].get('speaker_holds_item'))
        self.assertEqual(pkt_conf['extra'].get('item_transfer_direction'), 'speaker_surrenders_item_to_player')

    def test_low_level_starter_challenger_hp_curve(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            host = _SweepHost()
            daemon = srv_mod.SandboxServerDaemon(
                ROOT, host, Path(td), srv_mod.SandboxServerConfig(zone_id='tar_m03aa'), seed=9
            )
            daemon.districts = {'hub_plaza': [0.0, 0.0, 0.0], 'frontier_camp': [20.0, 20.0, 0.0]}
            prec = daemon._ensure_player('Rook')
            prec['active_dynamic_quests'] = [
                {
                    'qid': 'dq_champ_1',
                    'archetype': 'bounty_execution',
                    'target_zone': 'tar_m03aa',
                    'target_tpl': 'g_blkvulkgang01',
                    'stages': [{'kind': 'defeat_or_confront', 'label': 'Defeat Rival', 'meta': {'target_tpl': 'g_blkvulkgang01'}}],
                    'stage_index': 0,
                    'completed': False,
                }
            ]
            daemon._materialize_player_quests_for_zone('Rook', guest_entry=host.clients[0])
            sp = next(c for c in host.commands if c.startswith('coopsandbox spawn '))
            # Level 1 HP = 75 + 1*25 = 100 (NOT punishing 210 HP!)
            self.assertTrue(sp.endswith(' 100'), sp)


if __name__ == '__main__':
    unittest.main()
