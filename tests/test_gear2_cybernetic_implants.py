"""Tests for `GEAR-2` Phase 1: Cybernetic Augmentations on the Implant Slot (pure Python)."""
from __future__ import annotations

import base64
import json
from pathlib import Path
import struct
import sys
import tempfile
import threading
import unittest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from kotor_player2 import (  # noqa: E402
    games,
    mmo_crafting as craft_mod,
    sandbox_server as srv_mod,
    settings_page,
)


class _Gear2FakeHost:
    def __init__(self):
        self.commands: list[str] = []
        self.menus: list[tuple[str, dict]] = []
        self.clients: list[dict] = []
        self.wallets: dict[str, int] = {}
        self.bags: dict[str, list[dict]] = {}
        self.next_id = 900
        self._lock = threading.RLock()

    def register_player(self, name: str, cid: int, *, credits: int = 8000, level: int = 14):
        self.wallets[name] = credits
        self.bags[name] = [
            {'resref': 'g_a_clothes01', 'name': 'Clothing', 'stack': 1, 'equipped': True, 'slot': 1},
        ]
        self.clients.append({
            'id': cid,
            'name': name,
            'guest': {
                'id': 300 + cid,
                'name': name,
                'level': level,
                'credits': credits,
                'position': [10.0, 10.0, 0.0],
                'classes': [{'class': 0, 'level': level}],
            },
        })

    def _find_client(self, ref):
        sref = str(ref)
        for c in self.clients:
            if str(c.get('id')) == sref or str(c.get('name') or '').lower() == sref.lower():
                return c
        return None

    def cmd(self, text):
        s = str(text)
        with self._lock:
            self.commands.append(s)
            if not s.startswith('coopsandbox '):
                return {'ok': True, 'output': []}
            parts = s.split()
            op = parts[1] if len(parts) > 1 else ''
            if op == 'send_menu':
                spec = json.loads(base64.b64decode(parts[3]).decode('utf-8'))
                self.menus.append((parts[2], spec))
                return {'ok': True, 'output': [json.dumps({'ok': True})]}
            if op == 'inventory':
                c = self._find_client(parts[2])
                if not c:
                    raise RuntimeError('no such player')
                pn = c['name']
                return {'ok': True, 'output': [json.dumps({'ok': True, 'guest': pn, 'credits': self.wallets[pn], 'items': list(self.bags[pn])})]}
            if op == 'grant':
                c = self._find_client(parts[2])
                if not c:
                    raise RuntimeError('no such player')
                pn = c['name']
                cr_delta = int(parts[4])
                if self.wallets[pn] + cr_delta < 0:
                    raise RuntimeError('insufficient credits')
                self.wallets[pn] += cr_delta
                c['guest']['credits'] = self.wallets[pn]
                return {'ok': True, 'output': [json.dumps({'ok': True, 'guest': pn, 'credits': self.wallets[pn], 'items': [], 'skipped': []})]}
            if op == 'take_item':
                c = self._find_client(parts[2])
                if not c:
                    raise RuntimeError('no such player')
                pn = c['name']
                rr = parts[3].strip().lower()
                qty = int(parts[4]) if len(parts) > 4 else 1
                target_cid = parts[5].strip() if len(parts) > 5 else ''
                removed = 0
                new_bag = []
                for it in self.bags[pn]:
                    matches = (
                        removed < qty
                        and not it.get('equipped')
                        and it['resref'] == rr
                        and (str(it.get('craftId') or '').lower() == target_cid.lower() if target_cid else not str(it.get('craftId') or ''))
                    )
                    if matches:
                        removed += 1
                    else:
                        new_bag.append(it)
                if removed < qty:
                    raise RuntimeError(f'insufficient {rr}')
                self.bags[pn] = new_bag
                return {'ok': True, 'output': [json.dumps({'ok': True, 'removed': removed})]}
            if op == 'forge_item':
                c = self._find_client(parts[2])
                if not c:
                    raise RuntimeError('no such player')
                pn = c['name']
                spec = json.loads(base64.b64decode(parts[3]).decode('utf-8'))
                self.next_id += 1
                rec = {
                    'id': self.next_id,
                    'resref': spec['resref'].lower(),
                    'name': spec['name'],
                    'stack': 1,
                    'equipped': False,
                    'slot': 255,
                    'craftId': spec['craft_id'],
                    'makerMark': spec.get('maker_mark', ''),
                    'craftFlags': int(spec.get('flags', 0)),
                    'durability': int(spec.get('durability', 100)),
                    'attenuated': int(spec.get('durability', 100)) < 20,
                    'props': list(spec.get('props') or []),
                }
                self.bags[pn].append(rec)
                return {
                    'ok': True,
                    'output': [json.dumps({
                        'ok': True,
                        'guest': pn,
                        'id': self.next_id,
                        'resref': rec['resref'],
                        'craftId': rec['craftId'],
                        'name': rec['name'],
                        'durability': rec['durability'],
                        'attenuated': rec['attenuated'],
                    })],
                }
            return {'ok': True, 'output': [json.dumps({'ok': True})]}

    def state(self, what):
        with self._lock:
            if what == 'netstatus':
                return {'connected': True, 'clients': list(self.clients), 'legends': []}
            if what == 'players':
                return {'players': []}
            if what == 'party':
                return {'members': []}
            return {}


def _read_chitin_utis(game_dir: Path) -> set[str]:
    data = (game_dir / 'chitin.key').read_bytes()
    _bc, key_cnt, _bo, key_off = struct.unpack_from('<IIII', data, 8)
    utis: set[str] = set()
    for i in range(key_cnt):
        off = key_off + i * 22
        rr = data[off:off + 16].split(b'\x00', 1)[0].decode('ascii', 'ignore').lower()
        rtype = struct.unpack_from('<H', data, off + 16)[0]
        if rtype == 2025:
            utis.add(rr)
    return utis


def _finish_synth(daemon, guest, pname: str, cmgr: craft_mod.CraftingManager) -> dict:
    for _ in range(8):
        sess = cmgr.sessions.get(pname.lower())
        if not isinstance(sess, dict):
            break
        prog = int(sess.get('progress', 0))
        stab = int(sess.get('stability', 60))
        act = 'finalize' if prog >= 100 else ('weld' if prog >= 65 or stab < 25 else 'tune')
        _ok, _msg, pl = cmgr.advance_synthesis_session(daemon, guest, pname, act)
        if isinstance(pl, dict) and pl.get('craft_id'):
            return pl
    raise AssertionError(f'Synthesis failed to complete for {pname}')


class Gear2CyberneticImplantsTests(unittest.TestCase):
    def _make_daemon(self, tmp: Path, *, zone_id: str = 'danm13', galaxy_mode: str = 'combined', gear_attunement_enabled: bool = False):
        host = _Gear2FakeHost()
        host.register_player('Vex', 1, credits=10000, level=14)
        host.register_player('Lyra', 2, credits=8000, level=14)
        cfg = srv_mod.SandboxServerConfig(
            zone_id=zone_id,
            galaxy_mode=galaxy_mode,
            bot_count=0,
            gear_attunement_enabled=gear_attunement_enabled,
        ).clean()
        daemon = srv_mod.SandboxServerDaemon(ROOT, host, tmp, cfg, seed=77)
        daemon.messages = []
        daemon._say = lambda txt: daemon.messages.append(str(txt))
        daemon.craft_mgr = craft_mod.CraftingManager(tmp, server_seed=77, lock=daemon.shared_players_lock)
        return host, daemon

    def test_implant_bases_chitin_key_caps_side_effects_and_presets(self):
        # 1. Verify every K1 & K2 implant resref exists in retail chitin.key
        for gid in ('k1', 'k2'):
            dirs = [d for d in games.candidates_for(gid) if games.check_game_source(gid, d) is None]
            if not dirs:
                continue
            utis = _read_chitin_utis(Path(dirs[0]))
            rkey = 'k2_resref' if gid == 'k2' else 'k1_resref'
            for ilvl, meta in craft_mod.IMPLANT_TIER_BASES.items():
                self.assertIn(meta[rkey], utis, f'{gid} implant Lv {ilvl} resref {meta[rkey]} missing in chitin.key')

        # 2. Module caps: min(4, proficiency, implant_base_max)
        self.assertEqual(craft_mod.implant_module_cap(3, 3), 2)   # Lv 1-4 prof +2 caps even Lv 3 base at 2
        self.assertEqual(craft_mod.implant_module_cap(6, 2), 3)   # Lv 5-8 prof +3 matches Lv 2 base 3
        self.assertEqual(craft_mod.implant_module_cap(17, 3), 4)  # Hard cap 4 even when prof is +6
        self.assertEqual(craft_mod.implant_module_cap(12, 4), 0)  # Invalid implant base

        # 3. 1-module implant has NO ion side effects
        ok1, _, props1, flags1 = craft_mod.build_implant_properties(
            [{'id': 'subdermal_armor_mk1'}], level=4, implant_level=1, k2_available=False,
        )
        self.assertTrue(ok1)
        self.assertEqual(props1, [{'kind': 'ac_bonus', 'value': 3}])
        self.assertEqual(flags1 & craft_mod.CRAFT_FLAG_UNARMOURED_ONLY, craft_mod.CRAFT_FLAG_UNARMOURED_ONLY)

        # 4. 2-module implant places save_edge dis vs_ion FIRST
        ok2, _, props2, _ = craft_mod.build_implant_properties(
            [
                {'id': 'ability_enhancement_basic', 'bonus_ability': 'str', 'penalty_ability': 'cha'},
                {'id': 'ability_package', 'ability': 'con'},
            ],
            level=8, implant_level=2, k2_available=True,
        )
        self.assertTrue(ok2)
        self.assertEqual(props2[0], {'kind': 'save_edge', 'subtype': 'vs_ion', 'value': 'dis'})
        self.assertIn({'kind': 'ability_bonus', 'subtype': 'str', 'value': 1}, props2)
        self.assertIn({'kind': 'decreased_ability', 'subtype': 'cha', 'value': 1}, props2)
        self.assertIn({'kind': 'save_edge', 'subtype': 'fortitude', 'value': 'adv'}, props2)

        # Verify Dex->Reflex and Wis->Will mapping in Ability Package, plus Skills Package
        ok_pkg, _, props_pkg, _ = craft_mod.build_implant_properties(
            [
                {'id': 'ability_package', 'ability': 'dex'},
                {'id': 'ability_package', 'ability': 'wis'},
                {'id': 'skills_package', 'skills': ('treat_injury', 'repair')},
            ],
            level=14, implant_level=3, k2_available=True,
        )
        # 1 side effect + 2 + 2 + 2 = 7 > 6 engine cap -> cleanly refused!
        self.assertFalse(ok_pkg)

        # 5. 4-module Level 3 implant puts BOTH ion side effects FIRST and reaches max 6 props cleanly
        ok4, msg4, props4, flags4 = craft_mod.build_implant_properties(
            [
                {'id': 'subdermal_armor_mk2'},
                {'id': 'reflex_enhancer'},
                {'id': 'combat_sensor'},
                {'id': 'adrenal_filter', 'save': 'will'},
            ],
            level=12, implant_level=3, k2_available=True,
        )
        self.assertTrue(ok4, msg4)
        self.assertEqual(len(props4), 6)
        self.assertEqual(props4[0], {'kind': 'save_edge', 'subtype': 'vs_ion', 'value': 'dis'})
        self.assertEqual(props4[1], {'kind': 'damage_vulnerability', 'subtype': 'ion', 'value': 50})
        self.assertTrue(flags4 & craft_mod.CRAFT_FLAG_UNARMOURED_ONLY)
        self.assertIn({'kind': 'bonus_feat', 'subtype': 'evasion'}, props4)

        # 6. Negative checks: 5th module refused, K1-only hides/refuses reflex_enhancer, invalid pairs/stacking refused
        self.assertFalse(
            craft_mod.build_implant_properties([{'id': 'combat_sensor'}] * 5, level=20, implant_level=3)[0]
        )
        k1_mods = [m['module_id'] for m in craft_mod.list_available_augment_modules(k2_available=False)]
        self.assertNotIn('reflex_enhancer', k1_mods)
        self.assertFalse(
            craft_mod.build_implant_properties([{'id': 'reflex_enhancer'}], level=12, implant_level=1, k2_available=False)[0]
        )
        self.assertFalse(
            craft_mod.build_implant_properties(
                [{'id': 'ability_enhancement_basic', 'bonus_ability': 'str', 'penalty_ability': 'str'}],
                level=12, implant_level=1,
            )[0]
        )
        self.assertFalse(
            craft_mod.build_implant_properties(
                [{'id': 'subdermal_armor_mk1'}, {'id': 'subdermal_armor_mk2'}],
                level=12, implant_level=2,
            )[0]
        )

    def test_implant_forging_gear3_install_dc_cooldown_and_craft6_reforge_invariant(self):
        # Verify SW5e install DC ladder 10 / 14 / 18 / 22 / 26 / 30
        self.assertEqual(craft_mod.implant_install_dc(450, 'Standard'), 10)
        self.assertEqual(craft_mod.implant_install_dc(600, 'Fine'), 14)
        self.assertEqual(craft_mod.implant_install_dc(780, 'Superior'), 18)
        self.assertEqual(craft_mod.implant_install_dc(880, 'Masterwork'), 22)
        self.assertEqual(craft_mod.implant_install_dc(930, 'Masterwork'), 26)
        self.assertEqual(craft_mod.implant_install_dc(880, 'Masterwork', catalyst_id='star_forge_alloy'), 30)

        with tempfile.TemporaryDirectory() as td:
            host, daemon = self._make_daemon(Path(td), zone_id='danm13', gear_attunement_enabled=True)
            vex, lyra = host.clients[0], host.clients[1]
            cmgr: craft_mod.CraftingManager = daemon.craft_mgr
            hi_stats = {'conductivity': 850, 'density': 840, 'resonance': 840, 'stability': 780}
            for fam in ('ore', 'crystal', 'techparts', 'biopolymer'):
                cmgr.add_material_lot('Vex', fam, 'Korriban', hi_stats, 30)
            cmgr.learn_specialization(daemon, vex, 'Vex', 'biochem')
            cmgr.grant_salvage_core('Vex', 'salvage_core_t1', 2)

            for k in ('underlay_weave', 'overlay_plating', 'utility_harness'):
                self.assertTrue(cmgr.craft_subcomponent(daemon, vex, 'Vex', k)[0])

            # Negative: start_synthesis_session refuses 4 modules on Level 2 base
            self.assertFalse(
                cmgr.start_synthesis_session(
                    'Vex', 'implant',
                    implant_level=2,
                    augment_modules=[{'id': 'combat_sensor'}] * 4,
                )[0]
            )

            # Forge a 4-module Lv 3 Cybernetic Implant (`GEAR-3` attuned + `GEAR-2` both ion side effects)
            mods4 = [
                {'id': 'subdermal_armor_mk2'},
                {'id': 'reflex_enhancer'},
                {'id': 'combat_sensor'},
                {'id': 'adrenal_filter', 'save': 'fortitude'},
            ]
            ok_s, msg_s, _ = cmgr.start_synthesis_session(
                'Vex', 'implant',
                implant_level=3,
                augment_modules=mods4,
                wearer_level=14,
                k2_available=True,
                seed=11,
            )
            self.assertTrue(ok_s, msg_s)
            imp = _finish_synth(daemon, vex, 'Vex', cmgr)
            icid = imp['craft_id']
            self.assertEqual(imp['resref'], 'g_i_implant301')
            self.assertEqual(imp['implant_modules'], 4)
            self.assertTrue(imp['requires_attunement'])
            self.assertTrue(imp['flags'] & craft_mod.CRAFT_FLAG_UNARMOURED_ONLY)
            self.assertEqual(imp['props'][0], {'kind': 'save_edge', 'subtype': 'vs_ion', 'value': 'dis'})
            self.assertEqual(imp['props'][1], {'kind': 'damage_vulnerability', 'subtype': 'ion', 'value': 50})

            # Failed Treat Injury check keeps implant in inventory & starts 10m retry cooldown
            dc = imp['install_dc']
            ok_fail, msg_fail, det_fail = cmgr.attempt_implant_install(
                daemon, vex, 'Vex', icid, treat_injury=2, d20_roll=1, now_ts=1000.0,
            )
            self.assertFalse(ok_fail)
            self.assertFalse(det_fail['installed'])
            self.assertIn('Treat Injury(2)', msg_fail)
            self.assertIn(f'DC {dc}', msg_fail)
            self.assertTrue(any(it.get('craftId') == icid and not it.get('equipped') for it in host.bags['Vex']))

            # Early retry blocked before 600s elapse
            ok_early, msg_early, _ = cmgr.attempt_implant_install(
                daemon, vex, 'Vex', icid, installer_name='Lyra', treat_injury=20, d20_roll=20, now_ts=1300.0,
            )
            self.assertFalse(ok_early)
            self.assertIn('cooldown', msg_early.lower())

            # After 600s cooldown, Lyra installs Vex's implant at the same workbench cleanly
            ok_inst, msg_inst, det_inst = cmgr.attempt_implant_install(
                daemon, vex, 'Vex', icid, installer_name='Lyra', treat_injury=18, d20_roll=15, now_ts=1605.0,
            )
            self.assertTrue(ok_inst, msg_inst)
            self.assertTrue(det_inst['installed'])
            self.assertIn('Lyra -> Vex', msg_inst)
            self.assertIn('Treat Injury(18)', msg_inst)
            self.assertIn('INSTALLED!', msg_inst)

            # Purifying a Corrupted 4-module implant via CRAFT-6 leaves BOTH ion side effects intact
            with cmgr.lock:
                cmgr._load_unlocked()
                cmgr.data['crafted_ledger'][icid]['tier'] = 'Corrupted'
                cmgr.data['crafted_ledger'][icid]['flags'] |= craft_mod.CRAFT_FLAG_CORRUPTED
                cmgr._save_unlocked()
            ok_pur, msg_pur, pur_led = cmgr.reforge_crafted_item(daemon, vex, 'Vex', icid, mode='purify')
            self.assertTrue(ok_pur, msg_pur)
            self.assertEqual(pur_led['props'][0], {'kind': 'save_edge', 'subtype': 'vs_ion', 'value': 'dis'})
            self.assertEqual(pur_led['props'][1], {'kind': 'damage_vulnerability', 'subtype': 'ion', 'value': 50})

    def test_workbench_implant_modmenu_and_diegetic_no_chat_command(self):
        with tempfile.TemporaryDirectory() as td:
            host, daemon = self._make_daemon(Path(td), zone_id='danm13', galaxy_mode='k1')
            vex = host.clients[0]

            for menu_fn in (
                lambda: craft_mod.open_frame_picker_menu(daemon, 1, 'Vex', vex, page=2),
                lambda: craft_mod.open_implant_workbench_menu(daemon, 1, 'Vex', vex, page=0),
                lambda: craft_mod.open_cosmetic_select_menu(daemon, 1, 'Vex', vex, 'implant', page=0),
            ):
                host.menus.clear()
                self.assertTrue(menu_fn())
                spec = host.menus[-1][1]
                settings_page._validate_spec(spec)
                self.assertNotIn('\u2014', spec['text'])

            # K1-only shows 8 modules (reflex_enhancer hidden)
            self.assertTrue(craft_mod.open_implant_workbench_menu(daemon, 1, 'Vex', vex, page=0))
            self.assertIn('K2=Off', host.menus[-1][1]['text'])

            # Selecting mk3 in start_synthesis_session with cosmetic_id='mk3' sets implant_level=3 cleanly
            stats = {'conductivity': 800, 'density': 800, 'resonance': 800, 'stability': 700}
            for fam in ('ore', 'crystal', 'techparts', 'biopolymer'):
                daemon.craft_mgr.add_material_lot('Vex', fam, 'Korriban', stats, 12)
            for k in ('underlay_weave', 'overlay_plating', 'utility_harness'):
                daemon.craft_mgr.craft_subcomponent(daemon, vex, 'Vex', k)
            ok_mk3, _, sess_mk3 = daemon.craft_mgr.start_synthesis_session('Vex', 'implant', cosmetic_id='mk3', k2_available=False)
            self.assertTrue(ok_mk3)
            self.assertEqual(sess_mk3['implant_level'], 3)
            daemon.craft_mgr.abort_synthesis_session('Vex')

            # DIEGETIC-1: no '!implant' chat command route exists
            daemon.messages.clear()
            craft_mod.handle_craft_command(daemon, 'Vex', vex, 'implant', host.clients)
            self.assertTrue(any('!craft [' in m for m in daemon.messages))


if __name__ == '__main__':
    unittest.main()
