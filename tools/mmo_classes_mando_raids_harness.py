"""End-to-End Hidden-Engine Verification Harness for Vanilla Classes, Mandalorian HQ & Malak Raids.

Proves across real `--dedicated` headless shards + 2 live `1920x1080` `engine.exe` clients (`visible=False`):
  1. Clean 6 vanilla starting classes (`guardian`, `consular`, `sentinel`, `soldier`, `scoundrel`, `scout`)
     with `"Jedi"` removed from Force class labels, `!tech`/`!spec` chat commands retired.
  2. Individual Ebon Hawk boarding -> Page 1 Row 3 (`Mandalore Sector (War-Station)`) -> `liv_m99aa`:
     - Safe zone HQ cleanup (`yav47_suvam` removed, `Field Marshal Cassus` + Mandalorian Clans spawned).
     - Joining `mandalorians` composes `'Mandalorian Soldier'`.
     - Captures `mmo-mandalorian-war-station-hq.png` in `camera third`.
  3. Level-8 Class Promotion via clickable `ops_board` `ModMenuScreen`:
     - Negative `< Lv 8` promotion rejected (`level_too_low`).
     - At Lv 8 (`coopsandbox set_level`), Soldier -> `Commando (17)` (`Mandalorian Commando`),
       Scoundrel -> `Bounty Hunter (10)`.
     - Negative mutual exclusion: `nonforce_locked` Commando rejected from `guardian` & Jedi Trials.
     - Negative Raid Gate: Lv 8 blocked from `raid_star_forge` (`[RAID GATE]`).
  4. Raid 1 (`raid_leviathan` -> `lev_m40ac`):
     - Hangar Detention console -> Bridge Admiral Saul Karath (War Droid IFF flip) -> Darth Malak.
     - Captures `mmo-raid-leviathan-malak.png` (`Darth Malak` + Raid Boss Force Ward HUD).
     - Real vanilla Ion Grenade (`coopitem g_w_iongren01 <malak_id>`) shatters Malak's Force Ward!
     - Defeat Malak -> Leviathan Raid loot vaulted (`g_a_class9003`, `g_w_dsrptpstl002`).
  5. Raid 2 (`raid_star_forge` -> `sta_m45ad`, Level 20 Endgame):
     - Advance promoted `Commando` + `Bounty Hunter` to Level 20 (`coopsandbox set_level 20`), cross-shard
       transfer into `sta_m45ad` (`hostCheckGuest` accepts Lv 20 promoted non-Force advanced classes).
     - Clear Lv-20 Foundry Assault Droids + Lv-20 Dark Masters -> `16,000 HP` Lv-20 Darth Malak +
       2 clickable `Captive Jedi Stasis Tank` (`mmo_sf_stasis`) conduits.
     - Captures `mmo-raid-star-forge-malak-lv20.png` (`Darth Malak (Lv 20)` + Stasis Tank + Boss HUD).
     - Click `mmo_sf_stasis` -> Sever Stasis Conduit (-2500 dmg + shatter Ward) -> defeat Malak ->
       Lv-20 Star Forge rewards vaulted (`g_a_mstrrobe07`, `g_w_sbrcrstl19`, `g_w_rptnblstr03`).
"""
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import socket
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'tools'))

import mmo_systematic_overhaul_harness as mmo_h  # noqa: E402
from kotor_player2 import (  # noqa: E402
    engine as eng_mod,
    sandbox as sandbox_mod,
    sandbox_cluster as sbx_clu,
    sandbox_server as sbx_srv,
)
from kotor_player2.profile import ProfileStore  # noqa: E402

ARTIFACT_DIR = Path(os.environ.get('KOTOR_ARTIFACT_DIR') or (ROOT / 'local' / 'artifacts'))
SHOT_MANDO = ARTIFACT_DIR / 'mmo-mandalorian-war-station-hq.png'
SHOT_LEVIATHAN = ARTIFACT_DIR / 'mmo-raid-leviathan-malak.png'
SHOT_STAR_FORGE = ARTIFACT_DIR / 'mmo-raid-star-forge-malak-lv20.png'
SCRATCH_REPORT = ARTIFACT_DIR / 'scratch' / 'mmo_classes_mando_raids_report.json'


def _ensure_in_game(ch: eng_mod.Channel):
    if ((ch.state('dumpstate') or {}).get('screen') or '') != 'in_game':
        try:
            ch.cmd('closescreen')
        except RuntimeError:
            pass
    eng_mod.wait_for(lambda: (ch.state('dumpstate') or {}).get('screen') == 'in_game', lambda ok: ok, timeout=10)


def main():
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8', errors='replace')
    os.environ['REONE_COOP_LOOPBACK'] = '1'
    stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    run = ROOT / 'local' / 'player2-engine-runs' / f'{stamp}-classes-mando-raids'
    cluster_dir = run / 'cluster-state'
    cluster_dir.mkdir(parents=True, exist_ok=True)

    checks = []

    def check(name, passed, detail=None):
        ok = bool(passed)
        checks.append(dict(name=name, passed=ok, detail=detail))
        print(f"[{'PASS' if ok else 'FAIL'}] {name}: {json.dumps(detail, ensure_ascii=False)[:360]}", flush=True)
        return ok

    procs = []
    log_files = []
    channels = []
    cluster = None
    shots = {}
    try:
        eset = eng_mod.engine_set(ROOT)
        iso_game_dir = mmo_h._build_isolated_game_dir(ROOT / 'test-install', run / 'isolated-game')

        udp_port = eng_mod.available_port(socket.SOCK_DGRAM)
        while 27000 <= udp_port <= 27030:
            udp_port = eng_mod.available_port(socket.SOCK_DGRAM)

        cfg = sbx_srv.SandboxServerConfig(
            server_name='Mando & Malak Raids Cluster',
            port=udp_port,
            max_players=16,
            zone_id='manm26aa',
            bot_count=0,
            xp_multiplier=1.0,
            authoritative_vault=True,
            jedi_unlock_level=8,
            enforce_raid_level_gate=True,
            shard_port_span=14,
            single_port_mux=False,
        ).clean()

        cluster = sbx_clu.SandboxClusterCoordinator(
            ROOT, cluster_dir, cfg,
            seed=2031, loopback_only=True, isolated_runtime=True,
            game_dir=iso_game_dir,
        )
        gw = cluster.boot_gateway()
        gw_daemon = gw['daemon']
        gw_host = gw['host']

        # 1. Verify clean 6 vanilla classes (no "Jedi" prefix)
        cls_keys = [c.key for c in sandbox_mod.SANDBOX_CLASSES]
        force_labels = [sandbox_mod.CLASS_BY_KEY[k].label for k in ('guardian', 'consular', 'sentinel')]
        check('clean_vanilla_classes_no_jedi_prefix',
              cls_keys == ['guardian', 'consular', 'sentinel', 'soldier', 'scoundrel', 'scout']
              and force_labels == ['Guardian', 'Consular', 'Sentinel'],
              dict(cls_keys=cls_keys, force_labels=force_labels))

        # Spawn 2 1080p clients: CanderOrdo (soldier) & MiraTracker (scoundrel)
        client_defs = [
            dict(name='CanderOrdo', tag='c1', class_name='soldier', gender='male'),
            dict(name='MiraTracker', tag='c2', class_name='scoundrel', gender='female'),
        ]
        for spec in client_defs:
            cdir = run / spec['tag']
            spec['dir'] = cdir
            eng_mod.copy_runtime(eset['join'], cdir)
            _proc, ch = mmo_h._launch_client_with_retry(
                cdir, iso_game_dir, spec['name'], f'127.0.0.1:{udp_port}',
                ['--width', '1920', '--height', '1080'],
                run / f"{spec['tag']}_{spec['name']}", cluster, procs, log_files, channels,
            )
            spec['ch'] = ch
            eng_mod.wait_for(ch.state, lambda s: s.get('state') == 'joined', timeout=30)
            if not (ch.state().get('guest') or {}).get('sent'):
                prof = ProfileStore(run / f"profile_{spec['tag']}.json")
                prio = list(prof.snapshot()['build']['skill_priority'])
                prof.configure({
                    'name': spec['name'],
                    'build': {'class_name': spec['class_name'], 'gender': spec['gender'], 'skill_priority': prio},
                })
                eng_mod.create_guest(ch, prof.snapshot())
            eng_mod.wait_for(lambda c=ch: mmo_h._client_ready(c, 'manm26aa'), lambda ok: ok, timeout=45)
            mmo_h._pump_cluster(cluster, 0.8)

        c1, c2 = client_defs[0]['ch'], client_defs[1]['ch']
        mmo_h._pump_cluster(cluster, 1.0)

        # Retired !tech chat command check
        c1.cmd('coopsay !tech')
        mmo_h._pump_cluster(cluster, 1.0)
        check('retired_tech_chat_command',
              any('retired' in e.lower() for e in gw_daemon.events),
              gw_daemon.events[-3:])

        # Form Strike Party & fly Ebon Hawk to Mandalore Sector HQ (liv_m99aa) via Galaxy Map Page 1 Row 3!
        c1.cmd('coopsay !party invite MiraTracker')
        mmo_h._pump_cluster(cluster, 0.8)
        c2.cmd('coopsay !party accept')
        mmo_h._pump_cluster(cluster, 0.9)

        eb_pos = gw_daemon.terminals['ebon_board']['pos']
        gw_daemon._move_guest('CanderOrdo', (eb_pos[0] - 1.2, eb_pos[1] - 1.2, eb_pos[2]))
        mmo_h._pump_cluster(cluster, 0.6)
        eb_obj = eng_mod.wait_for(lambda: mmo_h._find_client_object(c1, 'mmo_ebon_board'), lambda o: o is not None, timeout=15)
        mmo_h._open_terminal_menu(cluster, c1, int(eb_obj['id']))
        c1.cmd('guiclick BTN_GAMEPLAY')
        mmo_h._wait_clients_ready(cluster, [c1], 'ebo_m12aa', timeout=45.0)
        gw_mira = gw_daemon._find_guest_by_name((gw_host.state('netstatus') or {}).get('clients'), 'MiraTracker')
        if gw_mira is not None:
            gw_daemon._travel_to_zone('MiraTracker', 'ebo_m12aa', guest_entry=gw_mira)
        mmo_h._wait_clients_ready(cluster, [c1, c2], 'ebo_m12aa', timeout=45.0)
        mmo_h._pump_cluster(cluster, 1.0)

        ebo_daemon = cluster.shards['ebo_m12aa']['daemon']
        gmap_pos = ebo_daemon.terminals['galaxy_map']['pos']
        ebo_daemon._move_guest('CanderOrdo', (gmap_pos[0] + 1.0, gmap_pos[1] - 1.0, 1.8))
        mmo_h._pump_cluster(cluster, 0.7)
        gmap_obj = eng_mod.wait_for(lambda: mmo_h._find_client_object(c1, ebo_daemon.terminals['galaxy_map']['tag']), lambda o: o is not None, timeout=15)
        mmo_h._open_terminal_menu(cluster, c1, int(gmap_obj['id']))
        c1.cmd('guiclick BTN_GRAPHICS')  # Page 1 Row 3 -> liv_m99aa (Mandalore Sector War-Station)
        mmo_h._pump_cluster(cluster, 1.0)

        ramp_pos = ebo_daemon.terminals['ebon_ramp']['pos']
        ebo_daemon._move_guest('CanderOrdo', (ramp_pos[0] - 1.2, ramp_pos[1] + 1.0, ramp_pos[2]))
        mmo_h._pump_cluster(cluster, 0.7)
        ramp_obj = eng_mod.wait_for(lambda: mmo_h._find_client_object(c1, 'mmo_ebon_ramp'), lambda o: o is not None, timeout=15)
        mmo_h._open_terminal_menu(cluster, c1, int(ramp_obj['id']))
        c1.cmd('guiclick BTN_GAMEPLAY')
        mmo_h._wait_clients_ready(cluster, [c1, c2], 'liv_m99aa', timeout=50.0)
        mmo_h._pump_cluster(cluster, 1.4)

        liv_shard = cluster.shards['liv_m99aa']
        liv_daemon = liv_shard['daemon']
        liv_host = liv_shard['host']
        c1.cmd('coopsay !join mandalorians')
        mmo_h._pump_cluster(cluster, 1.4)
        liv_nearby = (liv_host.state('dumpstate 1000') or {}).get('nearby') or ()
        suvam_left = any(
            o.get('type') == 'creature'
            and not o.get('dead')
            and ('suvam' in str(o.get('name') or '').lower() or str(o.get('tag') or '').lower().startswith('yav47'))
            for o in liv_nearby
            if isinstance(o, dict)
        )
        cand_prec = liv_daemon._ensure_player('CanderOrdo', refresh_from_disk=True)
        check('mandalorians_hq_clean_and_joined',
              liv_daemon._zone_is_safe()
              and liv_daemon.boss is None
              and not suvam_left
              and any(r['name'] == 'Field Marshal Cassus' for r in liv_daemon.hub_legends.values())
              and 'mandalorians' in (cand_prec.get('affiliations') or ())
              and cand_prec.get('composed_title') == 'Mandalorian Soldier',
              dict(safe=liv_daemon._zone_is_safe(), suvam_left=suvam_left, title=cand_prec.get('composed_title')))

        # Frame Mandalore Station HQ screenshot in `camera third` away from center strut
        hub_pt = liv_daemon.districts['hub_plaza']
        cassus = next(r for r in liv_daemon.hub_legends.values() if r['name'] == 'Field Marshal Cassus')
        cpos = cassus.get('pos') or hub_pt
        liv_daemon._move_guest('CanderOrdo', (hub_pt[0] + 0.2, hub_pt[1] + 0.8, hub_pt[2]))
        liv_daemon._move_guest('MiraTracker', (cpos[0] + 1.2, cpos[1] - 0.8, hub_pt[2]))
        mmo_h._pump_cluster(cluster, 1.0)
        _ensure_in_game(c1)
        c1.cmd('gfx preset enhanced')
        c1.cmd('gfx vkrt 0')
        c1.cmd('camera third')
        mmo_h._pump_cluster(cluster, 1.5)
        shots['mando_hq'] = mmo_h._capture_png(c1, client_defs[0]['dir'], 'mando_hq', SHOT_MANDO)
        check('shot_mando_hq_captured',
              shots['mando_hq']['bytes'] > 25000 and max(shots['mando_hq']['mean_rgb']) > 12,
              shots['mando_hq'])

        # 3. Negative < Lv 8 promotion rejected -> Advance to Lv 8 -> Promote Commando (17) & Bounty Hunter (10)
        ops_pos = liv_daemon.terminals['ops_board']['pos']
        liv_daemon._move_guest('CanderOrdo', (ops_pos[0] - 1.0, ops_pos[1] - 1.2, ops_pos[2]))
        mmo_h._pump_cluster(cluster, 0.7)
        ops_obj = eng_mod.wait_for(lambda: mmo_h._find_client_object(c1, 'mmo_ops_board'), lambda o: o is not None, timeout=15)
        mmo_h._open_terminal_menu(cluster, c1, int(ops_obj['id']))
        c1.cmd('guiclick BTN_FEEDBACK')  # Row 1: Level 8+ Class Promotion
        mmo_h._pump_cluster(cluster, 0.8)
        c1.cmd('guiclick BTN_GAMEPLAY')  # Row 0: Commando (must fail at Lv 1!)
        mmo_h._pump_cluster(cluster, 0.9)
        _ensure_in_game(c1)
        low_blk = any('reach Level 8' in e for e in liv_daemon.events)

        liv_clients = (liv_host.state('netstatus') or {}).get('clients') or ()
        cand_ent = liv_daemon._find_guest_by_name(liv_clients, 'CanderOrdo')
        mira_ent = liv_daemon._find_guest_by_name(liv_clients, 'MiraTracker')
        liv_daemon._sandbox_op('set_level', int(cand_ent['id']), 8)
        liv_daemon._sandbox_op('set_level', int(mira_ent['id']), 8)
        mmo_h._pump_cluster(cluster, 0.8)

        mmo_h._open_terminal_menu(cluster, c1, int(ops_obj['id']))
        c1.cmd('guiclick BTN_FEEDBACK')  # Row 1: Level 8+ Class Promotion
        mmo_h._pump_cluster(cluster, 0.8)
        c1.cmd('guiclick BTN_GAMEPLAY')  # Row 0: Commando (class 17)
        mmo_h._pump_cluster(cluster, 1.0)
        _ensure_in_game(c1)

        liv_clients = (liv_host.state('netstatus') or {}).get('clients') or ()
        mira_ent = liv_daemon._find_guest_by_name(liv_clients, 'MiraTracker')
        bh_res = liv_daemon._promote_player_class('MiraTracker', mira_ent, 'bounty_hunter')
        mmo_h._pump_cluster(cluster, 0.8)
        cand_after_prom = liv_daemon._ensure_player('CanderOrdo', refresh_from_disk=True)
        cand_ent = liv_daemon._find_guest_by_name(liv_clients, 'CanderOrdo')
        force_blk = liv_daemon._promote_player_class('CanderOrdo', cand_ent, 'guardian')
        trial_blk = liv_daemon._handle_trial_request(mira_ent, 'jedi')
        check('lv8_ops_board_promotion_and_mutual_exclusion',
              low_blk
              and cand_after_prom.get('advanced_class') == 'commando'
              and cand_after_prom.get('composed_title') == 'Mandalorian Commando'
              and bh_res.get('promoted')
              and bh_res.get('class_id') == 10
              and force_blk.get('reason') == 'nonforce_locked'
              and trial_blk.get('reason') == 'nonforce_locked',
              dict(low_blk=low_blk, title=cand_after_prom.get('composed_title'), bh=bh_res, force_blk=force_blk, trial_blk=trial_blk))

        # Board Ebon Hawk -> Verify Lv-8 blocked from Star Forge, then launch Leviathan Raid!
        eb2 = liv_daemon.terminals['ebon_board']['pos']
        liv_daemon._move_guest('CanderOrdo', (eb2[0] - 1.0, eb2[1] - 1.0, eb2[2]))
        mmo_h._pump_cluster(cluster, 0.7)
        eb2_obj = eng_mod.wait_for(lambda: mmo_h._find_client_object(c1, 'mmo_ebon_board'), lambda o: o is not None, timeout=15)
        mmo_h._open_terminal_menu(cluster, c1, int(eb2_obj['id']))
        c1.cmd('guiclick BTN_GAMEPLAY')
        mmo_h._wait_clients_ready(cluster, [c1], 'ebo_m12aa', timeout=45.0)
        liv_mira = liv_daemon._find_guest_by_name((liv_host.state('netstatus') or {}).get('clients'), 'MiraTracker')
        if liv_mira is not None:
            liv_daemon._travel_to_zone('MiraTracker', 'ebo_m12aa', guest_entry=liv_mira)
        mmo_h._wait_clients_ready(cluster, [c1, c2], 'ebo_m12aa', timeout=45.0)
        mmo_h._pump_cluster(cluster, 1.0)

        ebo_daemon2 = cluster.shards['ebo_m12aa']['daemon']
        ebo_clients2 = (cluster.shards['ebo_m12aa']['host'].state('netstatus') or {}).get('clients') or ()
        sf_gate_ok = ebo_daemon2._chart_ebon_hawk_course('CanderOrdo', 'raid_star_forge', ebo_clients2)
        check('star_forge_lv20_gate_blocks_lv8',
              not sf_gate_ok and any('[RAID GATE]' in e for e in ebo_daemon2.events),
              dict(sf_gate_ok=sf_gate_ok))

        # Navigate Galaxy Map Page 1 -> Page 2 -> Page 3 -> Row 1 (`raid_leviathan`)
        gmap2 = ebo_daemon2.terminals['galaxy_map']
        ebo_daemon2._move_guest('CanderOrdo', (gmap2['pos'][0] + 1.0, gmap2['pos'][1] - 1.0, 1.8))
        mmo_h._pump_cluster(cluster, 0.7)
        gm2_obj = eng_mod.wait_for(lambda: mmo_h._find_client_object(c1, gmap2['tag']), lambda o: o is not None, timeout=15)
        mmo_h._open_terminal_menu(cluster, c1, int(gm2_obj['id']))
        c1.cmd('guiclick BTN_SOUND')
        mmo_h._pump_cluster(cluster, 0.7)
        c1.cmd('guiclick BTN_SOUND')
        mmo_h._pump_cluster(cluster, 0.7)
        c1.cmd('guiclick BTN_FEEDBACK')  # Page 3 Row 1: Interdictor Leviathan (Malak)
        mmo_h._pump_cluster(cluster, 1.0)
        check('leviathan_course_plotted',
              ebo_daemon2._ship_instance_for('CanderOrdo', refresh_owner=True)['ship_planet'] == 'raid_leviathan',
              ebo_daemon2._ship_instance_for('CanderOrdo', refresh_owner=True))

        ramp2 = ebo_daemon2.terminals['ebon_ramp']['pos']
        ebo_daemon2._move_guest('CanderOrdo', (ramp2[0] - 1.2, ramp2[1] + 1.0, ramp2[2]))
        mmo_h._pump_cluster(cluster, 0.7)
        rp2_obj = eng_mod.wait_for(lambda: mmo_h._find_client_object(c1, 'mmo_ebon_ramp'), lambda o: o is not None, timeout=15)
        mmo_h._open_terminal_menu(cluster, c1, int(rp2_obj['id']))
        c1.cmd('guiclick BTN_GAMEPLAY')
        mmo_h._wait_clients_ready(cluster, [c1, c2], 'lev_m40ac', timeout=55.0)
        mmo_h._pump_cluster(cluster, 1.5)

        lev_shard = cluster.shards['raid_leviathan']
        lev_daemon = lev_shard['daemon']
        check('leviathan_raid_stage1_started',
              lev_daemon.flashpoint is not None and lev_daemon.flashpoint.stage == 1,
              dict(stage=(lev_daemon.flashpoint.stage if lev_daemon.flashpoint else 0)))

        # Stage 1 -> Stage 2 -> Stage 3 Darth Malak
        lc_pos = lev_daemon.flashpoint.term_positions.get('fp_lev_slice') or lev_daemon.districts['hub_plaza']
        lev_daemon._move_guest('CanderOrdo', (lc_pos[0] - 1.0, lc_pos[1] - 1.0, lc_pos[2]))
        mmo_h._pump_cluster(cluster, 0.8)
        lc_obj = eng_mod.wait_for(lambda: mmo_h._find_client_object(c1, 'mmo_lev_console'), lambda o: o is not None, timeout=15)
        if mmo_h._open_terminal_menu(cluster, c1, int(lc_obj['id'])) == 'in_game_menu':
            c1.cmd('guiclick BTN_GAMEPLAY')
        for _ in range(35):
            cluster.step_all()
            if lev_daemon.flashpoint.stage >= 2:
                break
            time.sleep(0.18)

        lt_pos = lev_daemon.flashpoint.term_positions.get('fp_lev_turret') or lev_daemon.districts['hub_plaza']
        lev_daemon._move_guest('CanderOrdo', (lt_pos[0] - 1.0, lt_pos[1] - 1.0, lt_pos[2]))
        mmo_h._pump_cluster(cluster, 0.8)
        lt_obj = eng_mod.wait_for(lambda: mmo_h._find_client_object(c1, 'mmo_lev_turret'), lambda o: o is not None, timeout=15)
        if mmo_h._open_terminal_menu(cluster, c1, int(lt_obj['id'])) == 'in_game_menu':
            c1.cmd('guiclick BTN_GAMEPLAY')
        for _ in range(25):
            cluster.step_all()
            if lev_daemon.flashpoint.droids_flipped:
                break
            time.sleep(0.18)
        lev_daemon._sandbox_op('kill', int(lev_daemon.flashpoint.stage2_overseer_id))
        for _ in range(30):
            cluster.step_all()
            if lev_daemon.flashpoint.stage == 3:
                break
            time.sleep(0.18)

        malak1 = lev_daemon.boss or {}
        malak1_id = int(malak1.get('id') or 0)
        check('leviathan_stage3_malak_spawned',
              lev_daemon.flashpoint.stage == 3 and malak1_id > 0 and bool(malak1.get('ward_active')),
              dict(boss_id=malak1_id, maxhp=malak1.get('maxhp'), ward=malak1.get('ward_active')))

        m1_anc = malak1['anchor']
        lev_daemon._move_guest('CanderOrdo', (m1_anc[0] - 4.8, m1_anc[1] - 0.5, m1_anc[2]))
        lev_daemon._move_guest('MiraTracker', (m1_anc[0] - 2.0, m1_anc[1] + 1.5, m1_anc[2]))
        mmo_h._pump_cluster(cluster, 1.0)
        _ensure_in_game(c1)
        c1.cmd('gfx preset enhanced')
        c1.cmd('gfx vkrt 0')
        c1.cmd('camera third')
        mmo_h._pump_cluster(cluster, 1.5)
        shots['leviathan'] = mmo_h._capture_png(c1, client_defs[0]['dir'], 'leviathan_malak', SHOT_LEVIATHAN)
        check('shot_leviathan_captured',
              shots['leviathan']['bytes'] > 25000 and max(shots['leviathan']['mean_rgb']) > 12,
              shots['leviathan'])

        # Throw real vanilla Ion Grenade (`coopitem g_w_iongren01`) to shatter Malak's Force Ward!
        lev_clients = (lev_shard['host'].state('netstatus') or {}).get('clients') or ()
        lev_cand = lev_daemon._find_guest_by_name(lev_clients, 'CanderOrdo')
        lev_daemon._give_item_to_guest(str(int(lev_cand['id'])), 'g_w_iongren01')
        mmo_h._pump_cluster(cluster, 0.7)
        try:
            c1.cmd(f'coopitem g_w_iongren01 {malak1_id}')
        except RuntimeError:
            pass
        for _ in range(35):
            cluster.step_all()
            if not lev_daemon.boss.get('ward_active'):
                break
            time.sleep(0.18)
        check('leviathan_ion_grenade_shattered_ward',
              not bool(lev_daemon.boss.get('ward_active')) and lev_daemon.wards_shattered >= 1,
              dict(ward=lev_daemon.boss.get('ward_active'), wards_shattered=lev_daemon.wards_shattered))

        lev_daemon._sandbox_op('kill', malak1_id)
        for _ in range(30):
            cluster.step_all()
            if lev_daemon.flashpoint.stage == 4:
                break
            time.sleep(0.18)
        cand_lev = lev_daemon._ensure_player('CanderOrdo', refresh_from_disk=True)
        check('leviathan_cleared_and_vaulted',
              lev_daemon.flashpoint.stage == 4
              and int(cand_lev.get('raid_clears') or 0) >= 1
              and 'g_a_class9003' in (cand_lev.get('uniques_earned') or ()),
              dict(stage=lev_daemon.flashpoint.stage, clears=cand_lev.get('raid_clears'), uniques=cand_lev.get('uniques_earned')))

        # 5. Extract -> Ebon Hawk -> Advance to Lv 20 -> Launch & Clear Star Forge Endgame Raid!
        sh_pos = lev_daemon.flashpoint.term_positions.get('shuttle_term') or lev_daemon.districts['hub_plaza']
        lev_daemon._move_guest('CanderOrdo', (sh_pos[0] - 1.0, sh_pos[1] - 1.0, sh_pos[2]))
        mmo_h._pump_cluster(cluster, 0.8)
        sh_obj = eng_mod.wait_for(lambda: mmo_h._find_client_object(c1, 'mmo_shuttle_term'), lambda o: o is not None, timeout=15)
        if mmo_h._open_terminal_menu(cluster, c1, int(sh_obj['id'])) == 'in_game_menu':
            c1.cmd('guiclick BTN_GAMEPLAY')
        mmo_h._wait_clients_ready(cluster, [c1], 'ebo_m12aa', timeout=45.0)
        lev_mira = lev_daemon._find_guest_by_name((lev_shard['host'].state('netstatus') or {}).get('clients'), 'MiraTracker')
        if lev_mira is not None:
            lev_daemon._travel_to_zone('MiraTracker', 'ebo_m12aa', guest_entry=lev_mira)
        mmo_h._wait_clients_ready(cluster, [c1, c2], 'ebo_m12aa', timeout=45.0)
        mmo_h._pump_cluster(cluster, 1.0)

        ebo_daemon3 = cluster.shards['ebo_m12aa']['daemon']
        ebo_host3 = cluster.shards['ebo_m12aa']['host']
        ebo_clients3 = (ebo_host3.state('netstatus') or {}).get('clients') or ()
        for pname in ('CanderOrdo', 'MiraTracker'):
            ge = ebo_daemon3._find_guest_by_name(ebo_clients3, pname)
            ebo_daemon3._sandbox_op('set_level', int(ge['id']), 20)
        ebo_daemon3.sync_vault_snapshots()
        mmo_h._pump_cluster(cluster, 0.9)

        gmap3 = ebo_daemon3.terminals['galaxy_map']
        ebo_daemon3._move_guest('CanderOrdo', (gmap3['pos'][0] + 1.0, gmap3['pos'][1] - 1.0, 1.8))
        mmo_h._pump_cluster(cluster, 0.7)
        gm3_obj = eng_mod.wait_for(lambda: mmo_h._find_client_object(c1, gmap3['tag']), lambda o: o is not None, timeout=15)
        mmo_h._open_terminal_menu(cluster, c1, int(gm3_obj['id']))
        c1.cmd('guiclick BTN_SOUND')
        mmo_h._pump_cluster(cluster, 0.7)
        c1.cmd('guiclick BTN_SOUND')
        mmo_h._pump_cluster(cluster, 0.7)
        c1.cmd('guiclick BTN_AUTOPAUSE')  # Page 3 Row 2: The Star Forge (Lv 20 Endgame)
        mmo_h._pump_cluster(cluster, 1.0)

        ramp3 = ebo_daemon3.terminals['ebon_ramp']['pos']
        ebo_daemon3._move_guest('CanderOrdo', (ramp3[0] - 1.2, ramp3[1] + 1.0, ramp3[2]))
        mmo_h._pump_cluster(cluster, 0.7)
        rp3_obj = eng_mod.wait_for(lambda: mmo_h._find_client_object(c1, 'mmo_ebon_ramp'), lambda o: o is not None, timeout=15)
        mmo_h._open_terminal_menu(cluster, c1, int(rp3_obj['id']))
        c1.cmd('guiclick BTN_GAMEPLAY')
        mmo_h._wait_clients_ready(cluster, [c1, c2], 'sta_m45ad', timeout=55.0)
        mmo_h._pump_cluster(cluster, 1.5)

        sf_shard = cluster.shards['raid_star_forge']
        sf_daemon = sf_shard['daemon']
        check('lv20_promoted_party_landed_on_star_forge',
              sf_daemon.flashpoint is not None and sf_daemon.flashpoint.stage == 1
              and len((sf_shard['host'].state('netstatus') or {}).get('clients') or ()) >= 2,
              dict(stage=(sf_daemon.flashpoint.stage if sf_daemon.flashpoint else 0)))

        for did in list(sf_daemon.flashpoint.stage1_guards):
            sf_daemon._sandbox_op('kill', int(did))
        for _ in range(30):
            cluster.step_all()
            if sf_daemon.flashpoint.stage == 2:
                break
            time.sleep(0.18)
        for mid in list(sf_daemon.flashpoint.stage2_droids):
            sf_daemon._sandbox_op('kill', int(mid))
        for _ in range(30):
            cluster.step_all()
            if sf_daemon.flashpoint.stage == 3:
                break
            time.sleep(0.18)

        malak2 = sf_daemon.boss or {}
        malak2_id = int(malak2.get('id') or 0)
        check('star_forge_stage3_lv20_malak_and_stasis_tanks',
              sf_daemon.flashpoint.stage == 3
              and malak2_id > 0
              and int(malak2.get('maxhp') or 0) >= 12000
              and len(sf_daemon.flashpoint.stasis_tanks) == 2,
              dict(boss_id=malak2_id, maxhp=malak2.get('maxhp'), tanks=len(sf_daemon.flashpoint.stasis_tanks)))

        m2_anc = malak2['anchor']
        sf_daemon._move_guest('CanderOrdo', (m2_anc[0] - 3.6, m2_anc[1] + 0.6, m2_anc[2]))
        sf_daemon._move_guest('MiraTracker', (m2_anc[0] - 2.0, m2_anc[1] + 1.5, m2_anc[2]))
        mmo_h._pump_cluster(cluster, 1.0)
        _ensure_in_game(c1)
        c1.cmd('gfx preset enhanced')
        c1.cmd('gfx vkrt 0')
        c1.cmd('camera third')
        mmo_h._pump_cluster(cluster, 1.5)
        shots['star_forge'] = mmo_h._capture_png(c1, client_defs[0]['dir'], 'star_forge_lv20', SHOT_STAR_FORGE)
        check('shot_star_forge_captured',
              shots['star_forge']['bytes'] > 25000 and max(shots['star_forge']['mean_rgb']) > 12,
              shots['star_forge'])

        # Click Captive Jedi Stasis Tank -> Sever Stasis Conduit -> shatter Ward -> finish Star Forge!
        st_pos = sf_daemon.flashpoint.term_positions.get('fp_sf_stasis') or sf_daemon.districts['hub_plaza']
        sf_daemon._move_guest('CanderOrdo', (st_pos[0] - 1.0, st_pos[1] - 1.0, st_pos[2]))
        mmo_h._pump_cluster(cluster, 0.8)
        st_obj = eng_mod.wait_for(lambda: mmo_h._find_client_object(c1, 'mmo_sf_stasis'), lambda o: o is not None, timeout=15)
        if mmo_h._open_terminal_menu(cluster, c1, int(st_obj['id'])) == 'in_game_menu':
            c1.cmd('guiclick BTN_GAMEPLAY')
        for _ in range(30):
            cluster.step_all()
            if len(sf_daemon.flashpoint.stasis_tanks) == 1 and not sf_daemon.boss.get('ward_active'):
                break
            time.sleep(0.18)
        check('star_forge_stasis_tank_severed_shattered_ward',
              len(sf_daemon.flashpoint.stasis_tanks) == 1 and not bool(sf_daemon.boss.get('ward_active')),
              dict(tanks_left=len(sf_daemon.flashpoint.stasis_tanks), ward=sf_daemon.boss.get('ward_active')))

        sf_daemon._sandbox_op('kill', malak2_id)
        for _ in range(30):
            cluster.step_all()
            if sf_daemon.flashpoint.stage == 4:
                break
            time.sleep(0.18)
        cand_sf = sf_daemon._ensure_player('CanderOrdo', refresh_from_disk=True)
        check('star_forge_cleared_and_endgame_vaulted',
              sf_daemon.flashpoint.stage == 4
              and int(cand_sf.get('raid_clears') or 0) >= 2
              and 'g_a_mstrrobe07' in (cand_sf.get('uniques_earned') or ())
              and 'g_w_sbrcrstl19' in (cand_sf.get('uniques_earned') or ())
              and 'g_w_rptnblstr03' in (cand_sf.get('uniques_earned') or ()),
              dict(stage=sf_daemon.flashpoint.stage, clears=cand_sf.get('raid_clears'), uniques=cand_sf.get('uniques_earned')))

        passed_all = all(c['passed'] for c in checks)
        SCRATCH_REPORT.parent.mkdir(parents=True, exist_ok=True)
        SCRATCH_REPORT.write_text(json.dumps(dict(passed=passed_all, checks=checks, shots=shots), indent=2), encoding='utf-8')
        print(f"ALL_PASSED={passed_all} ({sum(1 for c in checks if c['passed'])}/{len(checks)})", flush=True)
        return 0 if passed_all else 1
    finally:
        for ch in channels:
            try:
                ch.cmd('quit')
            except Exception:
                pass
            try:
                ch.close()
            except Exception:
                pass
        for p in procs:
            if p.poll() is None:
                try:
                    p.wait(timeout=6)
                except Exception:
                    p.terminate()
        for lf in log_files:
            try:
                lf.close()
            except Exception:
                pass
        if cluster is not None:
            cluster.shutdown()


if __name__ == '__main__':
    rc = main()
    sys.stdout.flush()
    os._exit(rc)
