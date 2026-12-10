"""Tests for custom 3D Blender->PyKotor character pipeline & 3-stage Co-Op Flashpoint encounter."""
from pathlib import Path
import struct
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'tests'))

from pykotor.extract.installation import Installation  # noqa: E402
from pykotor.resource.formats.mdl import read_mdl  # noqa: E402
from pykotor.resource.formats.twoda import read_2da  # noqa: E402
from pykotor.resource.generics.utc import read_utc  # noqa: E402

from kotor_player2 import custom_character as cc_mod  # noqa: E402
from kotor_player2 import flashpoint as fp_mod  # noqa: E402
from kotor_player2 import mmo_economy as econ_mod  # noqa: E402
from kotor_player2 import mmo_raids as raids_mod  # noqa: E402
from kotor_player2 import sandbox_server as sbx_srv  # noqa: E402
from test_launcher_server import _make_fake_mod_root  # noqa: E402
from test_sandbox_server import FakeDedicatedHost  # noqa: E402


class CustomCharacterAndFlashpointTest(unittest.TestCase):
    def test_meshy_spend_gate_blocks_without_confirm_spend(self):
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(PermissionError) as ctx:
                cc_mod.fetch_meshy_character_glb('sith cyborg warlord', Path(tmp), confirm_spend=False)
            self.assertIn('BLOCKED_CONFIRM_SPEND', str(ctx.exception))

    def test_blender_procedural_to_kotor_override_roundtrip(self):
        game_dir = ROOT / 'test-install'
        if not (game_dir / 'chitin.key').is_file() or not cc_mod.DEFAULT_BLENDER_EXE.is_file():
            self.skipTest('test-install or Blender 5.0 unavailable')

        with tempfile.TemporaryDirectory() as tmp:
            tpath = Path(tmp)
            glb_path = tpath / 'n_rakatwarlord.glb'
            png_path = tpath / 'n_rakatwarlord.png'
            ov_dir = tpath / 'Override'

            gen = cc_mod.generate_procedural_boss_glb(glb_path, png_path)
            self.assertEqual(gen['cost_usd'], 0.0)
            self.assertGreater(gen['vertex_count'], 200)
            self.assertGreater(gen['triangle_count'], 200)
            self.assertTrue(glb_path.is_file())
            self.assertTrue(png_path.is_file())

            ov = cc_mod.convert_glb_to_kotor_override(
                game_dir=game_dir,
                override_dir=ov_dir,
                mesh_source=glb_path,
                diffuse_png=png_path,
                resref='n_rakatwarlord',
                utc_resref='n_rakatboss',
                label='Archon Vaelor',
            )
            mdl_p = Path(ov['mdl_path'])
            mdx_p = Path(ov['mdx_path'])
            tga_p = Path(ov['tga_path'])
            tda_p = Path(ov['appearance_2da_path'])
            utc_p = Path(ov['utc_path'])
            for p in (mdl_p, mdx_p, tga_p, tda_p, utc_p):
                self.assertTrue(p.is_file(), f'Missing compiled asset: {p}')

            # Validate PyKotor MDL/MDX roundtrip & binary offset integrity
            rt_mdl = read_mdl(mdl_p.read_bytes(), source_ext=mdx_p.read_bytes())
            self.assertEqual(rt_mdl.name.lower(), 'n_rakatwarlord')
            by_name = {n.name: n for n in rt_mdl.all_nodes()}
            self.assertGreater(len(by_name['Legs'].mesh.faces), 0)
            self.assertGreater(len(by_name['torso'].mesh.faces), 0)
            self.assertEqual(by_name['torso'].mesh.texture_1.lower(), 'n_rakatwarlord')
            mdl_size = mdl_p.stat().st_size
            for n in rt_mdl.all_nodes():
                if n.mesh and n.mesh.faces:
                    self.assertEqual(n.mesh.indices_counts, [3 * len(n.mesh.faces)])
                    self.assertTrue(n.mesh.indices_offsets)
                    self.assertLess(n.mesh.indices_offsets[0], mdl_size)
            self.assertIn(-1, by_name['torso'].skin.bonemap)
            self.assertTrue(any(b > 0 for b in by_name['torso'].skin.bonemap))

            # Validate 24-bit uncompressed bottom-up TGA header (reone TgaReader rule)
            tga_bytes = tga_p.read_bytes()
            image_type = tga_bytes[2]
            bpp = tga_bytes[16]
            desc = tga_bytes[17]
            self.assertEqual(image_type, 2)
            self.assertEqual(bpp, 24)
            self.assertEqual(desc & 0x10, 0)

            # Validate appearance.2da & UTC linkage
            tda = read_2da(tda_p.read_bytes())
            row = tda.get_row(ov['appearance_row'])
            self.assertEqual(row.get_string('race').lower(), 'n_rakatwarlord')
            self.assertEqual(row.get_string('modeltype'), 'F')
            utc = read_utc(utc_p.read_bytes())
            self.assertEqual(utc.appearance_id, ov['appearance_row'])
            self.assertEqual(str(utc.resref).lower(), 'n_rakatboss')

    def test_flashpoint_3_stage_progression_and_vault_rewards(self):
        with tempfile.TemporaryDirectory() as tmp:
            mod_root = _make_fake_mod_root(Path(tmp) / 'mod')
            host = FakeDedicatedHost(module='danm13')
            host.clients.append(
                dict(id=8, name='Lyra', guest=dict(id=201, name='Lyra', level=1, xp=0, credits=100, hp=30, position=[13.0, 12.0, 0.0]))
            )
            cfg = sbx_srv.SandboxServerConfig(zone_id='fp_enclave', port=27048, bot_count=0).clean()
            daemon = sbx_srv.SandboxServerDaemon(mod_root, host, Path(tmp) / 'srv', cfg, seed=1)
            boot = daemon.initialize_world()
            self.assertTrue(boot.get('flashpoint'))
            self.assertEqual(daemon.flashpoint.stage, 1)
            self.assertEqual(len(daemon.flashpoint.stage1_guards), 2)

            # Stage 1: click slicing console -> remote menu -> pick row 0 detonate mines -> Stage 2
            host.interactions.append(
                dict(clientId=7, player='Kael', actorId=200, targetId=daemon.flashpoint.mine_console_id,
                     tag='mmo_slicing_console', role='fp_slice')
            )
            daemon.step()
            self.assertEqual(len(host.menus_sent), 1)
            host.chat_lines.append('Kael: !_menu 0')
            daemon.step()
            self.assertEqual(daemon.flashpoint.stage, 2)
            self.assertTrue(daemon.flashpoint.stage2_overseer_id is not None)

            # Stage 2: override turret IFF -> droids flipped to faction 2 (Friendly1)
            host.interactions.append(
                dict(clientId=7, player='Kael', actorId=200, targetId=daemon.flashpoint.turret_console_id,
                     tag='mmo_turret_console', role='fp_turret')
            )
            daemon.step()
            host.chat_lines.append('Kael: !_menu 0')
            daemon.step()
            self.assertTrue(daemon.flashpoint.droids_flipped)
            self.assertIn('coopsandbox set_faction', ' | '.join(host.commands))

            # Kill Overseer -> Stage 3 Archon Vaelor spawns with Force Ward active
            for s in host.spawned:
                if s['id'] == daemon.flashpoint.stage2_overseer_id:
                    s['dead'] = True
                    s['hp'] = 0
            daemon.step()
            self.assertEqual(daemon.flashpoint.stage, 3)
            self.assertIsNotNone(daemon.boss)
            self.assertEqual(daemon.boss['name'], 'Archon Vaelor')
            self.assertTrue(daemon.boss['ward_active'])

            # 2-player Force Combo shatters Ward -> kill boss -> Stage 4 rewards & Vault sync
            daemon.record_force_cast('Kael', 47, daemon.boss['id'], clients=host.clients)
            det = daemon.record_force_cast('Lyra', 35, daemon.boss['id'], clients=host.clients)
            self.assertTrue(det)
            self.assertFalse(daemon.boss['ward_active'])
            for s in host.spawned:
                if s['id'] == daemon.boss['id']:
                    s['dead'] = True
                    s['hp'] = 0
            daemon.step()
            self.assertEqual(daemon.flashpoint.stage, 4)
            fp_granted = set(host.granted_by_who['7'])
            self.assertTrue(bool(fp_granted & {'g_w_lghtsbr01', 'g_w_sbrcrstl02'}))
            self.assertFalse(any(econ_mod.is_raid_restricted(it) for it in fp_granted))
            self.assertTrue(daemon.players['Kael'].get('fp_enclave_mastery'))
            self.assertIn('Archon Vaelor Holocron', daemon.players['Kael'].get('raid_trophies', ()))
            self.assertEqual(daemon.players['Kael']['flashpoint_clears'], 1)
            self.assertTrue(daemon.players['Kael']['vault_b64'])

    def test_leviathan_and_star_forge_raids_with_lv20_gate_and_stasis_mechanics(self):
        with tempfile.TemporaryDirectory() as tmp:
            mod_root = _make_fake_mod_root(Path(tmp) / 'mod')
            # 1. Leviathan Raid (`raid_leviathan` -> `lev_m40ac`): Detention -> Saul Karath -> Darth Malak
            host_lev = FakeDedicatedHost(module='lev_m40ac')
            host_lev.clients = [
                dict(id=7, name='Kael', guest=dict(id=200, name='Kael', level=10, xp=45000, credits=200, hp=140, position=[154.0, 154.0, 8.2])),
                dict(id=8, name='Lyra', guest=dict(id=201, name='Lyra', level=10, xp=45000, credits=200, hp=140, position=[155.0, 154.0, 8.2])),
            ]
            cfg_lev = sbx_srv.SandboxServerConfig(zone_id='raid_leviathan', port=27049, bot_count=0).clean()
            d_lev = sbx_srv.SandboxServerDaemon(mod_root, host_lev, Path(tmp) / 'srv', cfg_lev, seed=2)
            boot_lev = d_lev.initialize_world()
            self.assertTrue(boot_lev.get('raid'))
            self.assertEqual(d_lev.flashpoint.stage, 1)

            # Detonate Hangar Charge -> Stage 2 Admiral Saul Karath
            host_lev.interactions.append(
                dict(clientId=7, player='Kael', actorId=200, targetId=d_lev.flashpoint.mine_console_id,
                     tag='mmo_lev_console', role='fp_lev_slice')
            )
            d_lev.step()
            host_lev.chat_lines.append('Kael: !_menu 0')
            d_lev.step()
            self.assertEqual(d_lev.flashpoint.stage, 2)

            # Flip War Droids & kill Saul -> Stage 3 Darth Malak with Force Ward
            host_lev.interactions.append(
                dict(clientId=7, player='Kael', actorId=200, targetId=d_lev.flashpoint.turret_console_id,
                     tag='mmo_lev_turret', role='fp_lev_turret')
            )
            d_lev.step()
            host_lev.chat_lines.append('Kael: !_menu 0')
            d_lev.step()
            self.assertTrue(d_lev.flashpoint.droids_flipped)
            for s in host_lev.spawned:
                if s['id'] == d_lev.flashpoint.stage2_overseer_id:
                    s['dead'] = True
                    s['hp'] = 0
            d_lev.step()
            self.assertEqual(d_lev.flashpoint.stage, 3)
            self.assertEqual(d_lev.boss['name'], 'Darth Malak')
            self.assertTrue(d_lev.boss['ward_active'])

            # Vanilla Ion Grenade shatters Malak Force Ward -> slay Malak -> Vault Leviathan rewards
            host_lev.object_actions[200] = [dict(type='cast_spell_at_object', spell=95, target=int(d_lev.boss['id']))]
            d_lev.step()
            self.assertFalse(d_lev.boss['ward_active'])
            for s in host_lev.spawned:
                if s['id'] == d_lev.boss['id']:
                    s['dead'] = True
                    s['hp'] = 0
            d_lev.step()
            self.assertEqual(d_lev.flashpoint.stage, 4)
            lev_granted = set(host_lev.granted_by_who['7'])
            self.assertTrue(bool(lev_granted & {'g_w_vbroswrd03', 'g_w_dsrptpstl001'}))
            self.assertFalse(any(econ_mod.is_raid_restricted(it) for it in lev_granted))
            self.assertEqual(d_lev.players['Kael']['raid_clears'], 1)
            self.assertGreaterEqual(d_lev.craft_mgr.data['players']['kael']['catalysts'].get('star_forge_alloy', 0), 1)

            # 2. Star Forge Endgame Raid (`raid_star_forge` -> `sta_m45ad`): Lv-20 Malak + Stasis Tanks
            host_sf = FakeDedicatedHost(module='sta_m45ad')
            host_sf.clients = [
                dict(id=7, name='Kael', guest=dict(id=200, name='Kael', level=20, xp=190000, credits=200, hp=260, position=[202.0, 306.0, 0.15])),
                dict(id=8, name='Lyra', guest=dict(id=201, name='Lyra', level=20, xp=190000, credits=200, hp=260, position=[203.0, 306.0, 0.15])),
            ]
            cfg_sf = sbx_srv.SandboxServerConfig(zone_id='raid_star_forge', port=27050, bot_count=0).clean()
            d_sf = sbx_srv.SandboxServerDaemon(mod_root, host_sf, Path(tmp) / 'srv', cfg_sf, seed=3)
            d_sf.initialize_world()
            self.assertEqual(d_sf.flashpoint.stage, 1)

            # Clear Foundry Assault Droids -> Stage 2 Dark Masters -> Stage 3 Lv-20 Malak
            for did in d_sf.flashpoint.stage1_guards:
                for s in host_sf.spawned:
                    if s['id'] == did:
                        s['dead'] = True
                        s['hp'] = 0
            d_sf.step()
            self.assertEqual(d_sf.flashpoint.stage, 2)
            for mid in d_sf.flashpoint.stage2_droids:
                for s in host_sf.spawned:
                    if s['id'] == mid:
                        s['dead'] = True
                        s['hp'] = 0
            d_sf.step()
            self.assertEqual(d_sf.flashpoint.stage, 3)
            self.assertEqual(d_sf.boss['maxhp'], 16000)
            self.assertEqual(len(d_sf.flashpoint.stasis_tanks), 2)

            # Malak drains Stasis Tank #1 when dropped <= 55% HP and heals +3500
            malak_ent = next(s for s in host_sf.spawned if s['id'] == d_sf.boss['id'])
            malak_ent['hp'] = 8000
            d_sf.step()
            self.assertEqual(len(d_sf.flashpoint.stasis_tanks), 1)
            self.assertEqual(malak_ent['hp'], 11500)
            self.assertTrue(d_sf.boss['ward_active'])

            # Sever remaining Stasis Tank #2 via remote menu -> shatters Ward + backlash -2500 dmg
            tank2 = d_sf.flashpoint.stasis_tanks[0]
            host_sf.interactions.append(
                dict(clientId=7, player='Kael', actorId=200, targetId=tank2, tag='mmo_sf_stasis', role='fp_sf_stasis')
            )
            d_sf.step()
            host_sf.chat_lines.append('Kael: !_menu 0')
            d_sf.step()
            self.assertEqual(len(d_sf.flashpoint.stasis_tanks), 0)
            self.assertFalse(d_sf.boss['ward_active'])
            self.assertEqual(malak_ent['hp'], 9000)

            malak_ent['dead'] = True
            malak_ent['hp'] = 0
            d_sf.step()
            self.assertEqual(d_sf.flashpoint.stage, 4)
            sf_granted = set(host_sf.granted_by_who['7'])
            self.assertIn('g_a_kghtrobe01', sf_granted)
            self.assertIn('g_w_rptnblstr01', sf_granted)
            self.assertFalse(any(econ_mod.is_raid_restricted(it) for it in sf_granted))
            self.assertGreaterEqual(d_sf.craft_mgr.data['players']['kael']['catalysts'].get('star_forge_alloy', 0), 1)
            self.assertTrue(bool(d_sf.craft_mgr.data['players']['kael']['schematic_scrolls']))
            self.assertIn('Malak Mask Pedestal', d_sf.players['Kael'].get('raid_trophies', ()))

    def test_legendary_cadence_pool_group_size_and_overlap(self):
        # 1. Zero engaged players -> cadence does nothing.
        cad_idle = fp_mod.LegendaryCadence(fp_mod.STAR_FORGE_LEGENDARY_ACTIONS)
        self.assertIsNone(cad_idle.tick(10.0, 0))
        self.assertEqual(cad_idle.points, 3)

        # 2. Solo player sees at most 1 action per 9s cycle.
        cad_solo = fp_mod.LegendaryCadence(fp_mod.STAR_FORGE_LEGENDARY_ACTIONS)
        solo_fired = []
        for step in range(36):  # 0.0s .. 17.5s at 0.5s increments (2 full 9s cycles)
            act = cad_solo.tick(step * 0.5, 1)
            if act is not None:
                solo_fired.append((step * 0.5, act.key, act.cost))
        self.assertEqual([t for t, _, _ in solo_fired], [0.0, 9.0])
        self.assertEqual([k for _, k, _ in solo_fired], ['nova', 'cleave'])

        # 3. 4 players with cheap 1-pt actions fire 3 times per 9s cycle (3.0s spacing) & refill on cycle boundary.
        cheap = (fp_mod.LegendaryAction(name='Tail Attack', cost=1, shape='circle', radius=3.0, key='tail'),)
        cad_four = fp_mod.LegendaryCadence(cheap)
        four_fired = []
        for step in range(24):  # 0.0s .. 11.5s
            t = step * 0.5
            act = cad_four.tick(t, 4)
            if act is not None:
                four_fired.append((t, cad_four.points))
        self.assertEqual(four_fired, [(0.0, 2), (3.0, 1), (6.0, 0), (9.0, 2)])

        # 4. Overlap rule: cost-2/3 blocked while another cost-2/3 telegraph is live in RaidTelegraphEngine.
        with tempfile.TemporaryDirectory() as tmp:
            mod_root = _make_fake_mod_root(Path(tmp) / 'mod')
            host = FakeDedicatedHost(module='sta_m45ad')
            cfg = sbx_srv.SandboxServerConfig(zone_id='raid_star_forge', port=27051, bot_count=0).clean()
            d = sbx_srv.SandboxServerDaemon(mod_root, host, Path(tmp) / 'srv', cfg, seed=11)
            tg = fp_mod.RaidTelegraphEngine(d)
            tg.spawn('live_heavy', 'cone', (0.0, 0.0, 0.0), 6.0, dur_ms=4000, cost=2, now=100.0)
            heavy_only = (
                fp_mod.LegendaryAction(name='Swat Away', cost=2, shape='cone', radius=6.0, arc_deg=90.0, key='swat'),
            )
            cad_ov = fp_mod.LegendaryCadence(heavy_only, telegraphs=tg)
            self.assertIsNone(cad_ov.tick(100.5, 2))
            self.assertEqual(cad_ov.points, 3)
            act = cad_ov.tick(104.2, 2)
            self.assertIsNotNone(act)
            self.assertEqual(act.key, 'swat')
            self.assertEqual(cad_ov.points, 1)


if __name__ == '__main__':
    unittest.main()
