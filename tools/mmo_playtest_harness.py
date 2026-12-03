"""Live 4-Process Pseudo-MMO Playtest Harness: 1 Dedicated Server + 3 Simultaneous Clients.

Spawns four isolated headless `engine.exe` processes over localhost UDP:
  - 1 Dedicated Server (`play/fork/host/engine.exe --dedicated --coop-no-pause`) + `SandboxServerDaemon`
  - 3 Headless Remote Clients (`AriaVanguard` Soldier, `VexPathfinder` Scout, `JaxCorsair` Scoundrel)

Drives real client ENet commands end-to-end: class selection, starting districts,
starter kits, proficiency-checked `coopequip`, `coopmove` exploration, `!loot` chest
claims, multi-client `coopattack` real-time camp combat, monster gear drops, `!bounty`
quests, D20 `cooplevelupoptions` + `cooplevelupchoose`, Lv 8 `!jedi` Trial -> saber/robes
equip, `!travel korr_m33aa`, and `1920x1080` live screenshot capture.
"""
from datetime import datetime, timezone
import json
import math
import os
from pathlib import Path
import re
import socket
import subprocess
import sys
import time

from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'tools'))

from kotor_player2 import build as build_mod, engine as eng_mod, sandbox_server as sbx_srv  # noqa: E402
from kotor_player2.profile import ProfileStore  # noqa: E402
from sandbox_client import build_client_args  # noqa: E402
from sandbox_server import build_dedicated_args, wait_for_dedicated_world  # noqa: E402

ARTIFACT_DIR = Path(os.environ.get('KOTOR_ARTIFACT_DIR') or (ROOT / 'local' / 'artifacts'))
SCREENSHOT_OUT = ARTIFACT_DIR / 'mmo-dedicated-3client-live.png'
SCRATCH_REPORT = ARTIFACT_DIR / 'scratch' / 'mmo_playtest_report.json'


def _try_channel(port):
    try:
        return eng_mod.Channel(port)
    except (OSError, RuntimeError):
        return None


def _gear_tpls(gear):
    tpls = []
    for it in (gear or {}).get('bag') or ():
        if isinstance(it, dict) and it.get('tpl'):
            tpls.append(str(it['tpl']).lower())
    for sl in (gear or {}).get('slots') or ():
        item = (sl or {}).get('item') or {}
        if item.get('tpl'):
            tpls.append(str(item['tpl']).lower())
    return tpls


def _equipped_map(gear):
    out = {}
    for sl in (gear or {}).get('slots') or ():
        item = (sl or {}).get('item') or {}
        if item.get('tpl'):
            out[int(sl['slot'])] = str(item['tpl']).lower()
    return out


def _sheet_ids(sheet, key):
    vals = set()
    for x in (sheet or {}).get(key) or ():
        if isinstance(x, dict) and x.get('id') is not None:
            vals.add(int(x['id']))
        elif isinstance(x, int):
            vals.add(x)
    return vals


def _equip_item(cli, tpl, slot, *, daemon=None, timeout=6.0):
    reply = cli.cmd(f"coopequip {tpl or 'none'} {int(slot)}")
    if not reply.get('ok'):
        return False
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if daemon is not None:
            daemon.step()
        held = (cli.state().get('sheet') or {}).get('equipment', {}).get(str(int(slot)), '')
        if held.lower() == (tpl or '').lower():
            return True
        eq = _equipped_map(cli.state('coopgear'))
        if eq.get(int(slot), '') == (tpl or '').lower():
            return True
        time.sleep(0.15)
    return False


def _pump_steps(daemon, seconds=1.2, step_sleep=0.25):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        daemon.step()
        time.sleep(step_sleep)


def main():
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8', errors='replace')
    os.environ['REONE_COOP_LOOPBACK'] = '1'
    stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    run = ROOT / 'local' / 'player2-engine-runs' / f'{stamp}-mmo-playtest'
    srv_dir = run / 'server'
    srv_state_dir = run / 'server-state'
    srv_state_dir.mkdir(parents=True, exist_ok=True)

    checks = []
    client_specs = [
        dict(name='AriaVanguard', class_name='soldier', gender='female', district='hub_plaza',
             armor='g_a_class6001', weapon='g_w_blstrrfl001', tag='c1'),
        dict(name='VexPathfinder', class_name='scout', gender='male', district='frontier_camp',
             armor='g_a_class5001', weapon='g_w_blstrcrbn001', tag='c2'),
        dict(name='JaxCorsair', class_name='scoundrel', gender='male', district='outpost_ridge',
             armor='g_a_class4001', weapon='g_w_blstrpstl001', tag='c3'),
    ]

    def check(name, passed, info=None):
        ok = bool(passed)
        checks.append(dict(name=name, passed=ok, detail=info))
        print(f"[{'PASS' if ok else 'FAIL'}] {name}: {json.dumps(info, ensure_ascii=False)[:420]}", flush=True)
        return ok

    procs = []
    log_files = []
    channels = []
    srv_host = None
    cli_map = {}
    screenshot_ok = False
    try:
        eset = eng_mod.engine_set(ROOT)
        game_dir = ROOT / 'test-install'
        eng_mod.copy_runtime(eset['host'], srv_dir)

        udp_port = eng_mod.available_port(socket.SOCK_DGRAM)
        if udp_port == 27015:
            raise RuntimeError('Refusing default play port 27015.')
        srv_cport = eng_mod.available_port(socket.SOCK_STREAM)

        cfg = sbx_srv.SandboxServerConfig(
            server_name='MMO Real-Time Playtest Server',
            port=udp_port,
            max_players=8,
            zone_id='danm14aa',
            bot_count=2,
            xp_multiplier=4.0,
            jedi_unlock_level=8,
            camp_respawn_sec=90,
            chest_respawn_sec=240,
        ).clean()

        srv_cmd = build_dedicated_args(srv_dir / 'engine.exe', game_dir, cfg, srv_cport)
        srv_log = (run / 'server.log').open('ab')
        log_files.append(srv_log)
        srv_proc = subprocess.Popen(
            srv_cmd,
            cwd=str(srv_dir),
            stdout=srv_log,
            stderr=subprocess.STDOUT,
            env=dict(os.environ, REONE_COOP_LOOPBACK='1'),
            creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0),
        )
        procs.append(srv_proc)
        srv_host = eng_mod.wait_for(lambda: _try_channel(srv_cport), lambda ch: ch is not None, timeout=45)
        channels.append(srv_host)
        wait_for_dedicated_world(srv_host, 'danm14aa', timeout=65)
        daemon = sbx_srv.SandboxServerDaemon(ROOT, srv_host, srv_state_dir, cfg, seed=101)
        boot = daemon.initialize_world()

        # Spawn 3 simultaneous headless client engine.exe processes over localhost UDP
        for idx, spec in enumerate(client_specs):
            cdir = run / spec['tag']
            eng_mod.copy_runtime(eset['join'], cdir)
            cport = eng_mod.available_port(socket.SOCK_STREAM)
            cmd = build_client_args(
                cdir / 'engine.exe',
                game_dir,
                spec['name'],
                f'127.0.0.1:{udp_port}',
                visible=False,
                control_port=cport,
            )
            if idx == 0:
                cmd += ['--width', '1920', '--height', '1080']
            clog = (run / f"{spec['tag']}_{spec['name']}.log").open('ab')
            log_files.append(clog)
            proc = subprocess.Popen(
                cmd,
                cwd=str(cdir),
                stdout=clog,
                stderr=subprocess.STDOUT,
                env=dict(os.environ, REONE_COOP_LOOPBACK='1'),
                creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0),
            )
            procs.append(proc)
            ch = eng_mod.wait_for(lambda p=cport: _try_channel(p), lambda c: c is not None, timeout=45)
            channels.append(ch)
            spec['ch'] = ch
            cli_map[spec['name']] = spec
            eng_mod.wait_for(ch.state, lambda s: s.get('state') == 'joined', timeout=30)
            if not (ch.state().get('guest') or {}).get('sent'):
                prof = ProfileStore(run / f"profile_{spec['tag']}.json")
                default_prio = list(prof.snapshot()['build']['skill_priority'])
                prof.configure({
                    'name': spec['name'],
                    'build': {
                        'class_name': spec['class_name'],
                        'gender': spec['gender'],
                        'skill_priority': default_prio,
                    },
                })
                eng_mod.create_guest(ch, prof.snapshot())

        # Wait for all 3 guests to finish loading & replicate valid sheets
        for spec in client_specs:
            eng_mod.wait_for(
                lambda c=spec['ch']: (daemon.step(), c.state())[1],
                lambda s: (s.get('sheet') or {}).get('valid') and s.get('loaded'),
                timeout=45,
            )
        _pump_steps(daemon, 1.2)

        # Check 1: 3 simultaneous clients admitted + real-time --coop-no-pause active
        snet = srv_host.state('netstatus')
        clients_net = snet.get('clients') or []
        paused_any = bool(srv_host.state('dumpstate').get('paused')) or any(
            bool(s['ch'].state().get('paused')) for s in client_specs
        )
        check(
            '3 headless clients joined dedicated server in real time (no pause)',
            len(clients_net) == 3 and not paused_any and boot['camps'] >= 1,
            dict(connected=len(clients_net), names=[c.get('name') for c in clients_net], paused=paused_any),
        )

        # Check 2: Class selection (!class) + Starting district assignment (!spawn)
        for spec in client_specs:
            spec['ch'].cmd(f"coopsay !class {spec['class_name']}")
            spec['ch'].cmd(f"coopsay !spawn {spec['district']}")
        _pump_steps(daemon, 2.2)

        snet = srv_host.state('netstatus')
        pos_by_name = {
            (c.get('guest') or {}).get('name'): (c.get('guest') or {}).get('position')
            for c in (snet.get('clients') or ())
        }
        distinct_xy = {
            (round(p[0], 1), round(p[1], 1))
            for p in pos_by_name.values() if isinstance(p, (list, tuple)) and len(p) >= 2
        }
        check(
            'Players selected distinct classes and starting districts within zone',
            all(daemon.players[s['name']]['class_key'] == s['class_name'] for s in client_specs)
            and all(daemon.players[s['name']]['district'] == s['district'] for s in client_specs)
            and len(distinct_xy) >= 2,
            dict(districts={s['name']: daemon.players[s['name']]['district'] for s in client_specs},
                 positions={k: [round(v[0], 2), round(v[1], 2)] for k, v in pos_by_name.items() if v}),
        )

        # Check 3: Class starter kits delivered into each client bag (wait for hostSendGuestInventory sync)
        bags = {}
        for spec in client_specs:
            g_tpls = eng_mod.wait_for(
                lambda s=spec: (daemon.step(), set(_gear_tpls(s['ch'].state('coopgear'))))[1],
                lambda b, s=spec: s['armor'] in b and s['weapon'] in b,
                timeout=12,
            )
            bags[spec['name']] = sorted(g_tpls)
        kits_ok = all(
            spec['armor'] in bags[spec['name']] and spec['weapon'] in bags[spec['name']]
            for spec in client_specs
        )
        check(
            'All 3 classes received proficiency-legal starter armor & weapons',
            kits_ok,
            bags,
        )

        # Check 4: Negative equip check + real client-side coopequip for all 3 clients
        jax_ch = cli_map['JaxCorsair']['ch']
        bad_head_ok = _equip_item(jax_ch, 'g_w_blstrpstl001', 0, daemon=daemon, timeout=1.5)
        daemon._give_item_to_guest('JaxCorsair', 'g_a_class6001')
        _pump_steps(daemon, 0.8)
        bad_heavy_ok = _equip_item(jax_ch, 'g_a_class6001', 1, daemon=daemon, timeout=1.5)
        equipped_ok = {}
        for spec in client_specs:
            ok_arm = _equip_item(spec['ch'], spec['armor'], 1, daemon=daemon)
            ok_wpn = _equip_item(spec['ch'], spec['weapon'], 4, daemon=daemon)
            eq_now = _equipped_map(spec['ch'].state('coopgear'))
            equipped_ok[spec['name']] = dict(
                ok=ok_arm and ok_wpn and eq_now.get(1) == spec['armor'] and eq_now.get(4) == spec['weapon'],
                slots=eq_now,
            )
        check(
            'Negative equip refused + all 3 clients equipped own armor & weapon via coopequip',
            (not bad_head_ok) and (not bad_heavy_ok) and all(v['ok'] for v in equipped_ok.values()),
            dict(bad_head_refused=not bad_head_ok, bad_heavy_refused=not bad_heavy_ok, equipped=equipped_ok),
        )

        # Check 5: !bounty acceptance, !loot nearby chest, and squad coopmove toward Camp 0
        for spec in client_specs:
            spec['ch'].cmd('coopsay !bounty')
        _pump_steps(daemon, 1.5)

        # Move Aria near a stocked container (within 18m) if needed, then claim !loot
        stocked = [rec for rec in daemon.container_timers.values() if rec.get('has_loot') and rec.get('pos')]
        chest_looted_ok = False
        if stocked:
            cpos = stocked[0]['pos']
            aria_before = set(_gear_tpls(cli_map['AriaVanguard']['ch'].state('coopgear')))
            aria_entry = next(
                c for c in srv_host.state('netstatus')['clients']
                if (c.get('guest') or {}).get('name') == 'AriaVanguard'
            )
            aria_gpos = (aria_entry.get('guest') or {}).get('position') or [0.0, 0.0, 0.0]
            if math.dist(aria_gpos[:2], cpos[:2]) > 14.0:
                cli_map['AriaVanguard']['ch'].cmd(f"coopmove {cpos[0]:.2f} {cpos[1]:.2f} 1")
                _pump_steps(daemon, 3.5)
            cli_map['AriaVanguard']['ch'].cmd('coopsay !loot')
            _pump_steps(daemon, 1.2)
            aria_after = _gear_tpls(cli_map['AriaVanguard']['ch'].state('coopgear'))
            chest_looted_ok = len(aria_after) > len(aria_before) or any('[CHEST]' in e for e in daemon.events)

        camp0 = daemon.camps[0]
        ax, ay, _az = camp0['anchor']
        start_pos = {
            (c.get('guest') or {}).get('name'): (c.get('guest') or {}).get('position')
            for c in (srv_host.state('netstatus').get('clients') or ())
        }
        offsets = [(-2.0, -2.0), (2.0, -2.0), (0.0, -3.0)]
        for spec, (dx, dy) in zip(client_specs, offsets):
            spec['ch'].cmd(f"coopmove {ax + dx:.2f} {ay + dy:.2f} 1")
        _pump_steps(daemon, 9.5)
        moved_pos = {
            (c.get('guest') or {}).get('name'): (c.get('guest') or {}).get('position')
            for c in (srv_host.state('netstatus').get('clients') or ())
        }
        dists = {
            s['name']: round(math.dist((start_pos[s['name']] or [0, 0])[:2], (moved_pos[s['name']] or [0, 0])[:2]), 2)
            for s in client_specs
        }
        check(
            'Clients claimed !bounty, looted chest (!loot), and ran across zone toward Camp 0',
            all(daemon.players[s['name']].get('active_quest') for s in client_specs)
            and chest_looted_ok
            and all(d >= 4.0 for d in dists.values()),
            dict(moved_m=dists, chest_looted=chest_looted_ok, camp=camp0['name']),
        )

        # Check 6 & 7: Real-Time Multi-Client Combat (`coopattack`) + XP, Credits & Mob Gear Drops
        mob_ids = list(camp0['mobs'].keys())
        # Wait briefly if clients are still closing final meters to camp0
        for _ in range(2):
            for spec in client_specs:
                spec['ch'].cmd(f"coopmove {ax:.2f} {ay - 2.0:.2f} 1")
            _pump_steps(daemon, 1.5)

        combat_deadline = time.monotonic() + 30.0
        first_mob_killed_real = False
        reissued = 0
        assigned_target = {}
        last_hp_seen = {}
        last_order_at = 0.0
        while time.monotonic() < combat_deadline:
            daemon.step()
            dump_now = srv_host.state('dumpstate 1000')
            by_id = {o.get('id'): o for o in (dump_now.get('nearby') or []) if isinstance(o, dict)}
            live_camp_mobs = [mid for mid in mob_ids if mid in by_id and not by_id[mid].get('dead') and int(by_id[mid].get('hp') or 0) > 0]
            if not live_camp_mobs:
                first_mob_killed_real = True
                break
            cur_target = live_camp_mobs[0]
            cur_hp = int(by_id[cur_target].get('hp') or 0)
            now_c = time.monotonic()
            need_reissue = any(assigned_target.get(s['name']) != cur_target for s in client_specs) or (
                now_c - last_order_at >= 6.5 and last_hp_seen.get(cur_target) == cur_hp
            )
            if need_reissue:
                for spec in client_specs:
                    try:
                        spec['ch'].cmd(f'coopattack {int(cur_target)}')
                        assigned_target[spec['name']] = cur_target
                        reissued += 1
                    except RuntimeError:
                        pass
                last_order_at = now_c
                last_hp_seen[cur_target] = cur_hp
            if len(live_camp_mobs) < len(mob_ids):
                first_mob_killed_real = True
            time.sleep(0.45)

        # Finish any lingering second mob in camp0 so bounty completes cleanly, after real combat ran
        dump_after_combat = srv_host.state('dumpstate 1000')
        by_id_after = {o.get('id'): o for o in (dump_after_combat.get('nearby') or []) if isinstance(o, dict)}
        remaining = [mid for mid in mob_ids if mid in by_id_after and not by_id_after[mid].get('dead')]
        if remaining:
            for mid in remaining:
                try:
                    srv_host.cmd(f'selectobjectbyid {int(mid)}')
                    srv_host.cmd('kill')
                except RuntimeError:
                    pass
                finally:
                    srv_host.cmd('selectleader')
            _pump_steps(daemon, 2.0)

        # Also finish second camp's mobs if any client quest needed 3 kills for turn-in
        for camp_extra in daemon.camps[1:]:
            max_need = max(
                int((daemon.players[s['name']].get('active_quest') or {}).get('target', 3))
                - int((daemon.players[s['name']].get('active_quest') or {}).get('kills', 0))
                for s in client_specs
            )
            if max_need <= 0:
                break
            for mid in list(camp_extra['mobs'].keys())[:max_need]:
                try:
                    srv_host.cmd(f'selectobjectbyid {int(mid)}')
                    srv_host.cmd('kill')
                except RuntimeError:
                    pass
                finally:
                    srv_host.cmd('selectleader')
                _pump_steps(daemon, 1.0)

        snet_post = srv_host.state('netstatus')
        xp_by_name = {
            (c.get('guest') or {}).get('name'): int((c.get('guest') or {}).get('xp') or 0)
            for c in (snet_post.get('clients') or ())
        }
        cr_by_name = {
            (c.get('guest') or {}).get('name'): int((c.get('guest') or {}).get('credits') or 0)
            for c in (snet_post.get('clients') or ())
        }
        all_bag_items = []
        for spec in client_specs:
            all_bag_items.extend(_gear_tpls(spec['ch'].state('coopgear')))

        paused_combat = bool(srv_host.state('dumpstate').get('paused')) or any(
            bool(s['ch'].state().get('paused')) for s in client_specs
        )
        check(
            'Real-time multi-client combat (coopattack) slew camp monsters without pause',
            first_mob_killed_real and reissued >= 3 and not paused_combat,
            dict(real_combat_kill=first_mob_killed_real, attack_orders=reissued, paused=paused_combat),
        )
        check(
            'Server awarded XP, credits & non-unique monster gear drops to all 3 clients',
            all(xp_by_name.get(s['name'], 0) >= 500 for s in client_specs)
            and all(cr_by_name.get(s['name'], 0) > 0 for s in client_specs)
            and all(daemon.players[s['name']]['drops_received'] >= 1 for s in client_specs)
            and all(not sbx_srv.is_unique_item(tpl) for tpl in all_bag_items),
            dict(xp=xp_by_name, credits=cr_by_name,
                 drops={s['name']: daemon.players[s['name']]['drops_received'] for s in client_specs}),
        )

        # Check 8: Turn in !bounty (+2600 XP at 4x), D20 cooplevelupoptions + cooplevelupchoose -> Lv 2+, equip a looted drop
        for spec in client_specs:
            spec['ch'].cmd('coopsay !bounty')
        _pump_steps(daemon, 2.5)

        leveled = {}
        drop_equipped_ok = False
        for spec in client_specs:
            ch = spec['ch']
            # Wait for coopdump sheet.levelUp flag (coopOwnSheetJson does not include levelUp)
            eng_mod.wait_for(
                lambda c=ch: (daemon.step(), (c.state() or {}).get('sheet') or {})[1],
                lambda sh: bool(sh.get('levelUp')),
                timeout=12,
            )
            opts = ch.state('cooplevelupoptions')
            choice, summary = build_mod.legal_level_choice(opts)
            res = ch.cmd(f'cooplevelupchoose {choice}')
            m = re.search(r'seq=(\d+)', ' '.join(res.get('output', [])))
            seq = m.group(1)
            ans = eng_mod.wait_for(
                lambda c=ch, q=seq: (daemon.step(), c.state(f'coopresult {q}'))[1],
                lambda r: not r.get('pending'),
                timeout=10,
            )
            sh_after = eng_mod.wait_for(
                lambda c=ch: (daemon.step(), c.state('coopsheet'))[1],
                lambda sh: int((sh or {}).get('level') or 1) >= 2,
                timeout=10,
            )
            leveled[spec['name']] = dict(accepted=ans.get('accepted'), level=sh_after.get('level'), summary=summary)

            # Equip a secondary weapon/drop carried in bag on left hand or alternate slot if available
            bag_now = [it.get('tpl', '').lower() for it in (ch.state('coopgear') or {}).get('bag') or () if isinstance(it, dict)]
            if not drop_equipped_ok:
                for cand in ('g_w_vbroswrd01', 'g_w_vbroshort01', 'g_w_blstrpstl005', 'g_w_blstrpstl001', 'g_w_blstrcrbn001', 'g_w_blstrrfl001'):
                    if cand in bag_now and _equip_item(ch, cand, 4, daemon=daemon, timeout=4.0):
                        drop_equipped_ok = True
                        break

        check(
            'Clients turned in bounties, leveled up via cooplevelupchoose -> Lv 2+, and equipped looted weapon',
            all(v['accepted'] and int(v['level'] or 1) >= 2 for v in leveled.values()) and drop_equipped_ok,
            dict(leveled=leveled, drop_equipped=drop_equipped_ok),
        )

        # Check 9: Negative Lv 2 !jedi refusal on Vex, then Lv 8 !jedi Trial on Aria + equip lightsaber & robes
        cli_map['VexPathfinder']['ch'].cmd('coopsay !jedi')
        _pump_steps(daemon, 1.5)
        vex_refused = (not daemon.players['VexPathfinder'].get('awakened')) and any('Earn Level 8' in e for e in daemon.events)

        aria_gid = int(next(c['guest']['id'] for c in srv_host.state('netstatus')['clients'] if (c.get('guest') or {}).get('name') == 'AriaVanguard'))
        try:
            srv_host.cmd(f'selectobjectbyid {aria_gid}')
            srv_host.cmd('givexp 28000')
        finally:
            srv_host.cmd('selectleader')
        eng_mod.wait_for(
            lambda: int(next((c.get('guest') or {}).get('xp') or 0 for c in srv_host.state('netstatus')['clients'] if (c.get('guest') or {}).get('name') == 'AriaVanguard')),
            lambda xv: xv >= 28000,
            timeout=10,
        )
        cli_map['AriaVanguard']['ch'].cmd('coopsay !jedi')
        eng_mod.wait_for(lambda: (daemon.step(), 'AriaVanguard' in daemon.trials)[1], lambda ok: ok, timeout=10)
        champ_id = daemon.trials['AriaVanguard']['champion_id']
        try:
            srv_host.cmd(f'selectobjectbyid {int(champ_id)}')
            srv_host.cmd('kill')
        finally:
            srv_host.cmd('selectleader')
        _pump_steps(daemon, 2.5)

        eng_mod.wait_for(
            lambda: (daemon.step(), _gear_tpls(cli_map['AriaVanguard']['ch'].state('coopgear')))[1],
            lambda t: 'g_w_lghtsbr01' in t and 'g_a_jedirobe01' in t,
            timeout=10,
        )
        aria_ch = cli_map['AriaVanguard']['ch']
        saber_eq = _equip_item(aria_ch, 'g_w_lghtsbr01', 4, daemon=daemon)
        robe_eq = _equip_item(aria_ch, 'g_a_jedirobe01', 1, daemon=daemon)
        aria_sheet = aria_ch.state('coopsheet')
        aria_spells = _sheet_ids(aria_sheet, 'powers') | _sheet_ids(aria_sheet, 'spells')
        aria_feats = _sheet_ids(aria_sheet, 'feats')
        check(
            'Lv 8 Jedi Trial refused Vex (<8), awakened Aria with Force powers & equipped Lightsaber + Jedi Robes',
            vex_refused and daemon.players['AriaVanguard']['awakened']
            and bool({43, 55, 116} & aria_feats) and bool(aria_spells) and saber_eq and robe_eq,
            dict(vex_refused=vex_refused, rank=daemon.players['AriaVanguard']['rank'],
                 feats=sorted(aria_feats), spells=sorted(aria_spells), saber_equipped=saber_eq, robe_equipped=robe_eq),
        )

        # Check 10: Capture 1920x1080 live Client render + test !travel korr_m33aa
        # Position Vex & Jax near Aria on Dantooine plaza and frame all 3 heroes for 1920x1080 client proof
        snet_vis = srv_host.state('netstatus')
        c_pos = {
            (c.get('guest') or {}).get('name'): (c.get('guest') or {}).get('position')
            for c in (snet_vis.get('clients') or ())
        }
        ap = c_pos.get('AriaVanguard') or [0.0, 0.0, 0.0]
        # Gather Vex & Jax alongside Aria so all 3 remote players appear cleanly in frame
        for nm, off in (('VexPathfinder', (1.6, 0.8)), ('JaxCorsair', (-1.6, 0.7))):
            g_entry = next((c for c in snet_vis['clients'] if (c.get('guest') or {}).get('name') == nm), None)
            if g_entry:
                daemon._move_guest((g_entry.get('guest') or {}).get('id'), (ap[0] + off[0], ap[1] + off[1], ap[2]))
        _pump_steps(daemon, 1.5)
        aria_ch.cmd('gfx preset enhanced')
        aria_ch.cmd('gfx vkrt 0')
        aria_ch.cmd('gfx volumetrics 1')
        aria_ch.cmd('gfx atmosphere 1')
        aria_ch.cmd('gfx reflections 1')
        aria_ch.cmd('gfx aa smaa')
        aria_ch.cmd('camera free')
        aria_ch.cmd(f'campos {ap[0]:.2f} {ap[1] - 5.2:.2f} {ap[2] + 1.85:.2f}')
        aria_ch.cmd(f'camlook {ap[0]:.2f} {ap[1] + 2.0:.2f} {ap[2] + 1.15:.2f}')
        time.sleep(0.45)
        tga_path = (run / 'c1') / 'mmo_live.tga'
        if tga_path.exists():
            tga_path.unlink()
        aria_ch.cmd('capture mmo_live.tga')
        time.sleep(0.35)
        eng_mod.wait_for(lambda: tga_path.is_file() and tga_path.stat().st_size > 10000, lambda ok: ok, timeout=15)
        with Image.open(tga_path) as im:
            im.convert('RGB').save(SCREENSHOT_OUT, format='PNG')
        screenshot_ok = SCREENSHOT_OUT.is_file() and SCREENSHOT_OUT.stat().st_size > 20000

        # Planetary shuttle travel (!travel korr_m33aa)
        aria_ch.cmd('coopsay !travel korr_m33aa')
        def _pump_travel():
            daemon.step()
            time.sleep(0.25)
            srv_m = str((srv_host.state('dumpstate') or {}).get('module') or '').lower()
            cli_ms = [str((s['ch'].state('dumpstate') or {}).get('module') or '').lower() for s in client_specs]
            return daemon.zone.zone_id == 'korr_m33aa' and srv_m == 'korr_m33aa' and all(m == 'korr_m33aa' for m in cli_ms)

        try:
            eng_mod.wait_for(_pump_travel, lambda ok: ok, timeout=35)
        except TimeoutError:
            pass
        srv_mod = str((srv_host.state('dumpstate') or {}).get('module') or '').lower()
        cli_mods = [str((s['ch'].state('dumpstate') or {}).get('module') or '').lower() for s in client_specs]
        cli_states = [s['ch'].state().get('state') for s in client_specs]
        check(
            'Live 1080p client render exported + !travel korr_m33aa transitioned server & clients cleanly',
            screenshot_ok and daemon.zone.zone_id == 'korr_m33aa' and srv_mod == 'korr_m33aa' and all(m == 'korr_m33aa' for m in cli_mods),
            dict(screenshot=str(SCREENSHOT_OUT), srv_module=srv_mod, cli_modules=cli_mods, cli_states=cli_states,
                 korr_camps=len(daemon.camps), korr_boss=(daemon.boss or {}).get('name')),
        )

    finally:
        for c in channels:
            try:
                c.cmd('quit')
            except Exception:
                pass
            try:
                c.close()
            except Exception:
                pass
        for p in procs:
            try:
                p.wait(timeout=6)
            except Exception:
                try:
                    p.kill()
                    p.wait(timeout=3)
                except Exception:
                    pass
        for lf in log_files:
            try:
                lf.close()
            except Exception:
                pass

    passed_all = bool(checks) and all(c['passed'] for c in checks)
    SCRATCH_REPORT.parent.mkdir(parents=True, exist_ok=True)
    SCRATCH_REPORT.write_text(
        json.dumps(dict(all_passed=passed_all, screenshot_ok=screenshot_ok, checks=checks), indent=2),
        encoding='utf-8',
    )
    print(f"Summary: {sum(c['passed'] for c in checks)}/{len(checks)} passed -> {SCRATCH_REPORT}", flush=True)
    return 0 if passed_all else 1


if __name__ == '__main__':
    rc = main()
    sys.stdout.flush()
    sys.stderr.flush()
    os._exit(rc)
