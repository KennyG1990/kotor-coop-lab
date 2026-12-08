from __future__ import annotations

import base64
import datetime as dt
import json
from pathlib import Path
import tempfile
import unittest

from kotor_player2 import (
    mmo_bounties as bounties_mod,
    mmo_comlink as comlink_mod,
    sandbox_server as srv_mod,
    settings_page,
)


ROOT = Path(__file__).resolve().parents[1]


class _BountyFakeHost:
    def __init__(self):
        self.commands: list[str] = []
        self.clients: list[dict] = [
            {
                'id': 1,
                'name': 'Vader',
                'guest': {'id': 501, 'name': 'Vader', 'level': 12, 'xp': 66000, 'hp': 150, 'maxHp': 150, 'credits': 1000, 'position': [0.0, 0.0, 0.0]},
            }
        ]

    def cmd(self, text: str) -> dict:
        self.commands.append(str(text))
        return {'ok': True, 'output': [json.dumps({'ok': True})]}

    def state(self, what: str) -> dict:
        if what == 'netstatus':
            return {'clients': list(self.clients)}
        return {}


class WeeklyBountyAndTitleTests(unittest.TestCase):
    def test_deterministic_cross_shard_weekly_contracts_and_rollover_streak(self) -> None:
        c_shard_a = bounties_mod.generate_weekly_bounties(2026, 49, server_seed='seed-alpha', galaxy_mode='combined')
        c_shard_b = bounties_mod.generate_weekly_bounties(2026, 49, server_seed='seed-alpha', galaxy_mode='combined')
        c_next_wk = bounties_mod.generate_weekly_bounties(2026, 50, server_seed='seed-alpha', galaxy_mode='combined')
        self.assertEqual(c_shard_a, c_shard_b)
        self.assertEqual([c['slot'] for c in c_shard_a], ['cull', 'contract', 'elite'])
        self.assertNotEqual([c['contract_id'] for c in c_shard_a], [c['contract_id'] for c in c_next_wk])

        mgr = bounties_mod.WeeklyBountyManager()
        prec: dict = {'alignment': 50}
        t_w49 = dt.datetime(2026, 12, 3, 12, 0, tzinfo=dt.timezone.utc).timestamp()
        t_w50 = dt.datetime(2026, 12, 10, 12, 0, tzinfo=dt.timezone.utc).timestamp()
        t_w52 = dt.datetime(2026, 12, 24, 12, 0, tzinfo=dt.timezone.utc).timestamp()

        wb = mgr.ensure_state(prec, ts=t_w49)
        wb['bounty_streak'] = 2
        wb['completed_weeks'].append(wb['week_key'])

        # Consecutive week rollover keeps streak
        wb50 = mgr.ensure_state(prec, ts=t_w50)
        self.assertEqual(wb50['week_key'], '2026-W50')
        self.assertEqual(wb50['bounty_streak'], 2)

        # Skipping a week resets streak cleanly
        wb52 = mgr.ensure_state(prec, ts=t_w52)
        self.assertEqual(wb52['week_key'], '2026-W52')
        self.assertEqual(wb52['bounty_streak'], 0)

    def test_duplicate_claim_rejection_streak_cap_and_title_whitelist_anti_spoof(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            host = _BountyFakeHost()
            daemon = srv_mod.SandboxServerDaemon(
                ROOT,
                host,
                Path(td),
                srv_mod.SandboxServerConfig(zone_id='tar_m03aa', allow_player_chat_commands=True),
                seed=21,
            )
            say_log: list[str] = []
            daemon._say = lambda s: say_log.append(s)
            g = host.clients[0]

            # Complete all 3 weekly slots across 4 iterations -> streak caps cleanly at 3 (+30%)
            prec = daemon._ensure_player('Vader')
            wb = daemon.bounty_mgr.ensure_state(prec)
            wb['bounty_streak'] = 3
            for slot, target in (('cull', 6), ('contract', 1), ('elite', 1)):
                daemon.bounty_mgr.record_progress(daemon, 'Vader', slot, target)

            ok_claim, msg_claim = daemon.bounty_mgr.claim_completed(daemon, g, 'Vader')
            self.assertTrue(ok_claim, msg_claim)
            self.assertEqual(daemon._ensure_player('Vader')['weekly_bounties']['bounty_streak'], 3)
            # Duplicate claim blocked cleanly!
            ok_dup, msg_dup = daemon.bounty_mgr.claim_completed(daemon, g, 'Vader')
            self.assertFalse(ok_dup)
            self.assertIn('already claimed', msg_dup.lower())

            # Negative: forged admin/locked title strictly rejected without mutating active_title
            ok_forge, msg_forge = daemon.bounty_mgr.set_active_title(daemon, 'Vader', 'ADMIN_GOD', guest_entry=g)
            self.assertFalse(ok_forge)
            self.assertNotIn('ADMIN_GOD', daemon._ensure_player('Vader').get('active_title', ''))
            self.assertIn('not a valid', msg_forge.lower())

            # Locked title ('Darth') rejected before hitting alignment <= 10
            ok_locked, msg_locked = daemon.bounty_mgr.set_active_title(daemon, 'Vader', 'darth', guest_entry=g)
            self.assertFalse(ok_locked)
            self.assertIn('locked', msg_locked.lower())

            # Dark alignment <= 10 unlocks Darth and equips via !title set Darth -> C++ chat sync!
            host.commands.clear()
            daemon._handle_align_command('Vader', g, '8')
            self.assertIn('darth', daemon._ensure_player('Vader')['unlocked_titles'])
            ok_eq, _ = daemon.bounty_mgr.set_active_title(daemon, 'Vader', 'Darth', guest_entry=g)
            self.assertTrue(ok_eq)
            self.assertIn('coopsandbox title 1 Darth', host.commands)

            # Comlink Weekly Bounties & Titles menus validate ModMenuModel bounds cleanly
            self.assertTrue(comlink_mod.open_bounties_and_titles_menu(daemon, 1, 'Vader', g))
            self.assertTrue(comlink_mod.open_titles_menu(daemon, 1, 'Vader', g, page=0))
            menu_cmd = next(c for c in reversed(host.commands) if c.startswith('coopsandbox send_menu '))
            settings_page._validate_spec(json.loads(base64.b64decode(menu_cmd.split()[-1]).decode('utf-8')))


if __name__ == '__main__':
    unittest.main()
