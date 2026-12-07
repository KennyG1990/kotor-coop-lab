"""Tests for RAID-1: account-wide multi-path Raid Attunement gates, Transponder Keys, and rally/cluster protection."""
from pathlib import Path
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'tests'))

from kotor_player2 import mmo_comlink as comlink_mod  # noqa: E402
from kotor_player2 import mmo_crafting as craft_mod  # noqa: E402
from kotor_player2 import mmo_raids as raids_mod  # noqa: E402
from kotor_player2 import sandbox as sandbox_mod  # noqa: E402
from kotor_player2 import sandbox_cluster as cluster_mod  # noqa: E402
from kotor_player2 import sandbox_server as sbx_srv  # noqa: E402
from test_launcher_server import _make_fake_mod_root  # noqa: E402
from test_sandbox_server import FakeDedicatedHost  # noqa: E402


class RaidAttunementTest(unittest.TestCase):
    def _make_daemon(self, tmp_path: Path, zone_id: str = 'ebo_m12aa', **cfg_kw):
        root = _make_fake_mod_root(tmp_path / 'mod')
        mod_dir = root / 'test-install' / 'modules'
        mod_dir.mkdir(parents=True, exist_ok=True)
        for zid in ('manm26aa', 'danm13', 'ebo_m12aa', 'fp_enclave', 'raid_leviathan', 'raid_star_forge', 'raid_ravager', 'raid_trayus', 'raid_revan'):
            z = sandbox_mod.ZONE_BY_ID[zid]
            (mod_dir / f'{z.engine_module}.rim').write_bytes(b'RIM ')
        host = FakeDedicatedHost(module=sandbox_mod.ZONE_BY_ID[zone_id].engine_module)
        cfg = sbx_srv.SandboxServerConfig(zone_id=zone_id, bot_count=0, galaxy_mode='combined', enforce_raid_level_gate=False, **cfg_kw).clean()
        daemon = sbx_srv.SandboxServerDaemon(root, host, tmp_path / 'srv', cfg, seed=11)
        daemon.initialize_world()
        return root, host, daemon

    def test_unattuned_blocked_from_travel_ship_rally_and_cluster_transfer(self):
        with tempfile.TemporaryDirectory() as tmp:
            _, host, daemon = self._make_daemon(Path(tmp), zone_id='ebo_m12aa')
            aria = {'id': 7, 'name': 'Aria', 'guest': {'id': 200, 'name': 'Aria', 'level': 50, 'hp': 300, 'position': [10.0, 10.0, 0.0]}}
            lyra = {'id': 8, 'name': 'Lyra', 'guest': {'id': 201, 'name': 'Lyra', 'level': 50, 'hp': 120, 'position': [11.0, 10.0, 0.0]}}
            host.clients = [aria, lyra]

            # 1. Direct !travel / Ebon Hawk chart blocked with [RAID ATTUNE]
            self.assertFalse(daemon._travel_to_zone('Aria', 'raid_star_forge', guest_entry=aria))
            self.assertTrue(any('[RAID ATTUNE]' in e for e in daemon.events))
            self.assertFalse(daemon._chart_ebon_hawk_course('Aria', 'raid_leviathan', host.clients))

            # 2. Party member unattuned blocks leader's crew Boarding Ramp disembark (no piggyback)
            raids_mod.grant_attunement(daemon, 'Aria', 'star_forge')
            daemon._party_of = lambda pname: {'id': 1, 'leader': 'Aria', 'members': ['Aria', 'Lyra']}
            daemon.transfer_callback = lambda *_a: True
            daemon.events.clear()
            self.assertFalse(daemon._disembark_ebon_hawk_crew('Aria', aria, 'raid_star_forge', host.clients))
            self.assertTrue(any('Lyra' in e and '[RAID ATTUNE]' in e for e in daemon.events))

            # 3. Cluster coordinator blocks cross-shard transfer for unattuned players cleanly
            root_c = _make_fake_mod_root(Path(tmp) / 'mod_c')
            (root_c / 'test-install' / 'modules').mkdir(parents=True, exist_ok=True)
            for zname in ('ebo_m12aa', 'sta_m45ad'):
                (root_c / 'test-install' / 'modules' / f'{zname}.rim').write_bytes(b'RIM ')
            coord = cluster_mod.SandboxClusterCoordinator(
                root_c, Path(tmp) / 'srv', sbx_srv.SandboxServerConfig(zone_id='ebo_m12aa', bot_count=0, galaxy_mode='combined', enforce_raid_level_gate=False).clean(),
                shard_spawner=lambda sc, _sd: {'host': FakeDedicatedHost(module=sandbox_mod.ZONE_BY_ID[sc.zone_id].engine_module), 'proc': None, 'log_handle': None},
            )
            self.assertFalse(coord.request_player_transfer(daemon, lyra, 'raid_star_forge'))

            # 4. !rally inside a raid shard skips unattuned piggyback players
            daemon.zone = sandbox_mod.ZONE_BY_ID['raid_star_forge']
            healed = daemon._handle_rally_command('Aria', aria, '', host.clients, {}, 100.0)
            self.assertEqual(healed, ['Aria(300->300)'])

    def test_all_three_attunement_paths_and_atomic_transponder_key(self):
        with tempfile.TemporaryDirectory() as tmp:
            _, host, daemon = self._make_daemon(Path(tmp), zone_id='ebo_m12aa')
            daemon.transfer_callback = lambda *_a: True
            aria = {'id': 7, 'name': 'Aria', 'guest': {'id': 200, 'name': 'Aria', 'level': 50, 'hp': 300, 'position': [10.0, 10.0, 0.0]}}
            host.clients = [aria]

            # Path 1: Faction Rank 2 (250+) + Hidden Quest unlocks Star Forge & persists even across restart
            pa = daemon._ensure_player('Aria', mark_dirty=True)
            pa['reputation'] = {'jedi_order': 260}
            pa['hidden_completed'] = ['jedi_order']
            daemon._save_players()
            self.assertFalse(daemon._raid_attunement_block('raid_star_forge', 'Aria', aria, ['Aria']))
            self.assertIn('star_forge', daemon._ensure_player('Aria', refresh_from_disk=True)['raid_attunements'])

            # Path 2: fp_enclave mastery unlocks base raids
            pb = daemon._ensure_player('Lyra', mark_dirty=True)
            pb['fp_enclave_mastery'] = True
            daemon._save_players()
            ev_b = raids_mod.ensure_attunement_persisted(daemon, 'Lyra', 'leviathan')
            self.assertTrue(ev_b['unlocked'])

            # Path 3: Crafting & single-use binding Apex Transponder Key for raid_revan
            cm = daemon.craft_mgr
            survey = {'conductivity': 650, 'density': 650, 'resonance': 650, 'stability': 650}
            for fam in ('ore', 'crystal', 'techparts'):
                cm.add_material_lot('Aria', fam, 'Dantooine', survey, 1)
            cm.grant_salvage_core('Aria', 'salvage_core_t3', 1)
            ok_key, msg_key = cm.craft_transponder_key('Aria', 'revan')
            self.assertTrue(ok_key, msg_key)

            # Before binding, Apex raid_revan is still locked (0/4 echoes)
            self.assertTrue(daemon._raid_attunement_block('raid_revan', 'Aria', aria, ['Aria']))
            ok_use, _ = raids_mod.use_transponder_key(daemon, 'Aria', 'revan')
            self.assertTrue(ok_use)
            self.assertFalse(daemon._raid_attunement_block('raid_revan', 'Aria', aria, ['Aria']))

            # Consumed atomically: zero keys left, cannot reuse/share
            ok_again, msg_again = raids_mod.use_transponder_key(daemon, 'Aria', 'revan')
            self.assertFalse(ok_again)
            self.assertIn('already attuned', msg_again)

            # Enforce toggle off (`fast-progression` / `raid-night`) allows unattuned players cleanly
            cfg_fast = sbx_srv.apply_server_preset(sbx_srv.SandboxServerConfig(zone_id='ebo_m12aa', bot_count=0), 'fast-progression')
            self.assertFalse(cfg_fast.enforce_raid_attunement)
            daemon.config = cfg_fast
            self.assertFalse(daemon._raid_attunement_block('raid_revan', 'UnattunedHero', aria, ['UnattunedHero']))

            # Comlink attunement menu renders cleanly
            self.assertTrue(comlink_mod.open_raid_attunement_menu(daemon, 7, 'Aria', aria))


if __name__ == '__main__':
    unittest.main()
