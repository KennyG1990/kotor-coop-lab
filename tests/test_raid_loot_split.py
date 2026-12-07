"""Tests for RAID-2: non-BiS raid drops, BoP Catalyst locks, tradeable Schematic Scrolls, and Trophies."""
from pathlib import Path
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'tests'))

from kotor_player2 import flashpoint as fp_mod  # noqa: E402
from kotor_player2 import mmo_economy as econ_mod  # noqa: E402
from kotor_player2 import mmo_raids as raids_mod  # noqa: E402
from kotor_player2 import mmo_vendors as vendors_mod  # noqa: E402
from kotor_player2 import sandbox as sandbox_mod  # noqa: E402
from kotor_player2 import sandbox_server as sbx_srv  # noqa: E402
from test_launcher_server import _make_fake_mod_root  # noqa: E402
from test_mmo_vendors import _VendorFakeHost  # noqa: E402


class RaidLootSplitTest(unittest.TestCase):
    def _make_world(self, tmp_path: Path, zone_id: str = 'manm26aa', galaxy_mode: str = 'combined'):
        root = _make_fake_mod_root(tmp_path / 'mod')
        host = _VendorFakeHost()
        host.register_player('Revan', 7, credits=2000, level=50, items=[{'resref': 'g_w_lghtsbr06', 'name': 'Banned Saber', 'stack': 1, 'equipped': False}])
        host.register_player('Lyra', 8, credits=2000, level=50, items=[])
        hero, lyra = host.clients[0], host.clients[1]
        cfg = sbx_srv.SandboxServerConfig(zone_id=zone_id, bot_count=0, galaxy_mode=galaxy_mode).clean()
        daemon = sbx_srv.SandboxServerDaemon(root, host, tmp_path / 'srv', cfg, seed=19)
        daemon.initialize_world()
        host.granted_by_who = {}
        orig_cmd = host.cmd

        def _track_grant(cmd_line):
            res = orig_cmd(cmd_line)
            s = str(cmd_line)
            if s.startswith('coopsandbox grant '):
                parts = s.split()
                if len(parts) >= 5 and parts[4] != '-':
                    host.granted_by_who.setdefault(parts[2], []).extend(p.strip().lower() for p in parts[4].split(',') if p.strip())
            return res

        host.cmd = _track_grant
        return host, daemon, hero, lyra

    def test_all_raid_encounters_and_world_boss_never_drop_finished_bis(self):
        with tempfile.TemporaryDirectory() as tmp:
            for idx, enc in enumerate(('fp_enclave', 'raid_leviathan', 'raid_star_forge', 'raid_star_forge_hm', 'raid_ravager', 'raid_trayus', 'raid_revan')):
                sub = Path(tmp) / f'e_{idx}'
                zid = enc if enc in sandbox_mod.ZONE_BY_ID else 'raid_star_forge'
                host, daemon, hero, _ = self._make_world(sub, zone_id=zid)
                host.granted_by_who['7'] = []
                res = raids_mod.award_raid_rewards(daemon, hero, 'Revan', enc)
                granted = list(host.granted_by_who['7'])
                self.assertTrue(len(granted) >= 1, enc)
                self.assertFalse(any(econ_mod.is_raid_restricted(it) for it in granted), f'{enc} dropped BiS {granted}')
                self.assertTrue(res['trophy'], enc)
                self.assertTrue(res['title'], enc)
                self.assertTrue(res['schematic'], enc)
                if zid != 'fp_enclave':
                    self.assertTrue(len(res['catalysts']) >= 1, enc)

    def test_bop_catalysts_blocked_while_schematics_trade_and_consign_safely(self):
        with tempfile.TemporaryDirectory() as tmp:
            host, daemon, hero, lyra = self._make_world(Path(tmp), zone_id='manm26aa')
            daemon.craft_mgr.grant_catalyst('Revan', 'star_forge_alloy', 1)
            res = raids_mod.award_raid_rewards(daemon, hero, 'Revan', 'raid_star_forge')
            bp_id = res['schematic']

            # 1. BoP Catalysts strictly rejected from !trade, !sell, and MARKET-1
            self.assertTrue(econ_mod.is_raid_restricted('star_forge_alloy'))
            self.assertTrue(daemon.trade_mgr.open_trade('Revan', 'Lyra')[0])
            ok_cat, msg_cat = daemon.trade_mgr.add_item(daemon, hero, 'Revan', 'star_forge_alloy', 1)
            self.assertFalse(ok_cat)
            self.assertIn('Bind-on-Pickup', msg_cat)
            ok_vcat, _rr, msg_vcat, _meta = vendors_mod._take_marketable_asset(daemon, hero, 'Revan', '7', 'star_forge_alloy')
            self.assertFalse(ok_vcat)
            self.assertIn('Bind-on-Pickup', msg_vcat)

            # 2. Tradeable Schematic Scroll transfers atomically via !trade to Lyra
            ok_bp, msg_bp = daemon.trade_mgr.add_item(daemon, hero, 'Revan', bp_id, 1)
            self.assertTrue(ok_bp, msg_bp)
            self.assertTrue(daemon.trade_mgr.confirm(daemon, 'Revan', {'revan': hero, 'lyra': lyra})[0])
            ok_fin, msg_fin = daemon.trade_mgr.confirm(daemon, 'Lyra', {'revan': hero, 'lyra': lyra})
            self.assertTrue(ok_fin, msg_fin)
            self.assertEqual(daemon.craft_mgr.data['players']['lyra']['schematic_scrolls'].get(bp_id), 1)
            self.assertNotIn(bp_id, daemon.craft_mgr.data['players']['revan'].get('schematic_scrolls', {}))

            # 3. Learning schematic unlocks variant; spare duplicate refuses cleanly & supports salvage (< buy cap)
            ok_learn, _ = daemon.craft_mgr.learn_schematic_scroll('Lyra', bp_id)
            self.assertTrue(ok_learn)
            daemon.craft_mgr.grant_schematic_scroll('Lyra', bp_id, 2)
            ok_dup, msg_dup = daemon.craft_mgr.learn_schematic_scroll('Lyra', bp_id)
            self.assertFalse(ok_dup)
            self.assertIn('already learned', msg_dup)

            # Consign 1 spare on MARKET-1 & buy back cleanly, salvage the other
            ok_r, msg_r = daemon.vendor_mgr.rent_shelf(daemon, lyra, 'Lyra', now_ts=95.0)
            self.assertTrue(ok_r, msg_r)
            ok_c, msg_c = daemon.vendor_mgr.consign_item(daemon, lyra, 'Lyra', bp_id, 400, now_ts=100.0)
            self.assertTrue(ok_c, msg_c)
            self.assertGreaterEqual(len(daemon.vendor_mgr.data['listings']), 1)
            lid = list(daemon.vendor_mgr.data['listings'].keys())[-1]
            ok_b, msg_b = daemon.vendor_mgr.buy_from_vendor(daemon, hero, 'Revan', lid, now_ts=105.0)
            self.assertTrue(ok_b, msg_b)
            self.assertEqual(daemon.craft_mgr.data['players']['revan']['schematic_scrolls'].get(bp_id), 1)
            ok_sal, _ = daemon.craft_mgr.salvage_schematic_scroll(daemon, lyra, 'Lyra', bp_id)
            self.assertTrue(ok_sal)


if __name__ == '__main__':
    unittest.main()
