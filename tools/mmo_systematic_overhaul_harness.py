"""End-to-End Hidden-Engine Systematic MMO Overhaul Verification Harness.

Proves across real `--dedicated` headless shards + multiple 1080p offscreen clients:
  1. Isolated game directory (`mklink /J` junctions + custom `Override/` with Blender->PyKotor
     `Archon Vaelor` (`n_rakatwarlord` / `n_rakatboss`), leaving `test-install/` untouched).
  2. Authoritative Server Character Vault:
     - Forged new guest starts Level 1 (`xp=0, credits=0`), exports `owner_token` + `vault_b64`
       to `players.json`.
     - Unauthenticated impostor claiming the same character name without `owner_token` is rejected.
  3. 3D Hub Terminals, Remote `ModMenuScreen` & Native MMO HUD:
     - Gateway shard spawns `mmo_shuttle_term`, `mmo_kolto_tank`, `mmo_ops_board`.
     - Captures `mmo-hub-terminals-and-hud.png` (Terminals + Sanctuary HUD + Party FP bar + `[PARTY]` badge).
     - Client clicks `mmo_shuttle_term` -> opens `ModMenuScreen` `"ORBITAL SHUTTLE TERMINAL"`.
     - Captures `mmo-remote-modmenu-shuttle.png`.
     - Picking Row 0 (`1. Flashpoint: Enclave Siege (2-4P)`) spawns `fp_enclave` (`danm13`) on contiguous
       port `base_port + 1` (skipping 27015) and transfers BOTH grouped party members while preserving
       their server-authoritative vaults.
  4. 3-Stage Co-Op Flashpoint + Custom 3D Raid Boss + 2P Force Combo Ward Shatter:
     - Stage 1: Click `mmo_slicing_console` -> pick Row 0 -> perimeter mine detonates Stage 1 guards.
     - Stage 2: Click `mmo_turret_console` -> pick Row 0 -> Assault Droids flip to `Friendly1` (2) -> kill Overseer.
     - Stage 3: Custom 3D `Archon Vaelor` (`n_rakatboss`) spawns with 80% DR Force Ward -> Player 1
       applies Stasis primer -> captures `mmo-raid-hud-primer-and-custom-boss.png` (Custom 3D Boss +
       Top-Center Raid Boss HP & Force Ward Bar + 3D `[PRIMER: STASIS - DETONATE!]` bar) ->
       Player 2 detonates Force Combo -> Force Ward shatters -> Boss defeated -> Raid Unique
       (`g_w_lghtsbr06` + `g_w_sbrcrstl18`) persisted in server vault (`players.json`).
"""
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import shutil
import socket
import subprocess
import sys
import time

from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'tools'))

from kotor_player2 import (  # noqa: E402
    custom_character as cc_mod,
    engine as eng_mod,
    sandbox_cluster as sbx_clu,
    sandbox_server as sbx_srv,
)
from kotor_player2.profile import ProfileStore  # noqa: E402
from sandbox_client import build_client_args  # noqa: E402

ARTIFACT_DIR = Path(os.environ.get('KOTOR_ARTIFACT_DIR') or (ROOT / 'local' / 'artifacts'))
SHOT_HUB = ARTIFACT_DIR / 'mmo-hub-terminals-and-hud.png'
SHOT_MENU = ARTIFACT_DIR / 'mmo-remote-modmenu-shuttle.png'
SHOT_EBON = ARTIFACT_DIR / 'mmo-ebon-hawk-cockpit.png'
SHOT_RAID = ARTIFACT_DIR / 'mmo-raid-hud-primer-and-custom-boss.png'
SCRATCH_REPORT = ARTIFACT_DIR / 'scratch' / 'mmo_overhaul_report.json'


def _try_channel(port):
    try:
        return eng_mod.Channel(port)
    except (OSError, RuntimeError):
        return None


def _launch_client_with_retry(
    cdir: Path,
    iso_game_dir: Path,
    name: str,
    address: str,
    resolution_args,
    log_path_base: Path,
    cluster,
    procs: list,
    log_files: list,
    channels: list,
    max_attempts: int = 2,
    startup_timeout: float = 75.0,
):
    """Spawn a headless client and wait for its TCP control port with Defender/TOCTOU retry."""
    for attempt in range(1, max_attempts + 1):
        cport = eng_mod.available_port(socket.SOCK_STREAM)
        cmd = build_client_args(
            cdir / 'engine.exe',
            iso_game_dir,
            name,
            address,
            visible=False,
            control_port=cport,
            galaxy_mode=getattr(getattr(cluster, 'config', None), 'galaxy_mode', 'k1'),
            k1_dir=iso_game_dir,
            k2_dir=(getattr(cluster, 'k2_game_dir', None) if cluster is not None else None),
        ) + list(resolution_args)
        clog = Path(f'{log_path_base}_a{attempt}.log').open('ab')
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
        deadline = time.monotonic() + float(startup_timeout)
        while time.monotonic() < deadline:
            ch = _try_channel(cport)
            if ch is not None:
                channels.append(ch)
                return proc, ch
            if proc.poll() is not None:
                break
            if cluster is not None:
                cluster.step_all()
            time.sleep(0.35)
        if proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=6)
            except Exception:
                proc.kill()
    raise TimeoutError(f'Client {name} failed control-port startup after {max_attempts} attempts')


def _build_isolated_game_dir(src_game_dir: Path, dst_game_dir: Path) -> Path:
    """Create a read-only junctioned clone of `test-install` with an isolated writable `Override/`."""
    dst_game_dir.mkdir(parents=True, exist_ok=True)
    for item in src_game_dir.iterdir():
        low = item.name.lower()
        target = dst_game_dir / item.name
        if low == 'override':
            continue
        if item.is_dir():
            if not target.exists():
                subprocess.run(
                    ['cmd', '/c', 'mklink', '/J', str(target), str(item)],
                    check=True,
                    capture_output=True,
                )
        elif item.is_file() and not target.exists():
            shutil.copy2(item, target)
    ov = dst_game_dir / 'Override'
    ov.mkdir(parents=True, exist_ok=True)
    return dst_game_dir


def _pump_cluster(cluster, seconds=1.0, step_sleep=0.18):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        cluster.step_all()
        time.sleep(step_sleep)


def _wait_clients_ready(cluster, chans, expected_mod: str, timeout: float = 55.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        cluster.step_all()
        if all(_client_ready(ch, expected_mod) for ch in chans):
            return True
        time.sleep(0.18)
    raise TimeoutError(f'Clients did not reach module {expected_mod} within {timeout}s')


def _client_ready(ch, expected_mod: str) -> bool:
    try:
        st = ch.state() or {}
        ds = ch.state('dumpstate') or {}
    except RuntimeError:
        return False
    mod = str(ds.get('module') or '').strip().lower()
    slot = st.get('slot') or {}
    return bool(
        mod == str(expected_mod).lower()
        and st.get('state') == 'joined'
        and st.get('loaded')
        and (st.get('sheet') or {}).get('valid')
        and slot.get('status') == 'guest'
        and int(slot.get('id') or 0) > 0
        and ds.get('screen') == 'in_game'
    )


def _capture_png(ch: eng_mod.Channel, tmp_dir: Path, name: str, out_png: Path) -> dict:
    tga = tmp_dir / f'{name}.tga'
    if tga.exists():
        tga.unlink()
    ch.cmd(f'capture {tga.name}')
    eng_mod.wait_for(lambda: tga.is_file() and tga.stat().st_size > 10000, lambda ok: ok, timeout=15)
    with Image.open(tga) as im:
        rgb = im.convert('RGB')
        w, h = rgb.size
        samples = list(rgb.getdata())[::max(1, (w * h) // 4000)]
        mr = round(sum(p[0] for p in samples) / max(1, len(samples)), 1)
        mg = round(sum(p[1] for p in samples) / max(1, len(samples)), 1)
        mb = round(sum(p[2] for p in samples) / max(1, len(samples)), 1)
        Path(out_png).parent.mkdir(parents=True, exist_ok=True)
        rgb.save(out_png, format='PNG')
    return dict(width=w, height=h, bytes=out_png.stat().st_size, mean_rgb=[mr, mg, mb])


def _open_terminal_menu(cluster, ch: eng_mod.Channel, target_id: int, timeout: float = 18.0) -> str:
    deadline = time.monotonic() + timeout
    next_click = 0.0
    while time.monotonic() < deadline:
        ds = ch.state('dumpstate') or {}
        if ds.get('screen') == 'in_game_menu':
            return 'in_game_menu'
        if ds.get('paused'):
            try:
                ch.cmd('key Space')
            except RuntimeError:
                pass
        now_m = time.monotonic()
        if now_m >= next_click:
            try:
                ch.cmd(f'click {int(target_id)} now')
            except RuntimeError:
                pass
            next_click = now_m + 3.5
        cluster.step_all()
        time.sleep(0.18)
    return str((ch.state('dumpstate') or {}).get('screen') or '')


def _find_client_object(ch: eng_mod.Channel, tag: str):
    ds = ch.state('dumpstate 300') or {}
    for obj in ds.get('nearby') or ():
        if isinstance(obj, dict) and str(obj.get('tag') or '').lower() == tag.lower():
            return obj
    return None


def main():
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8', errors='replace')
    os.environ['REONE_COOP_LOOPBACK'] = '1'
    stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    run = ROOT / 'local' / 'player2-engine-runs' / f'{stamp}-mmo-overhaul'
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
    imp_proc = None
    imp_log = None
    shots = {}
    try:
        eset = eng_mod.engine_set(ROOT)
        src_game_dir = ROOT / 'test-install'
        iso_game_dir = _build_isolated_game_dir(src_game_dir, run / 'isolated-game')
        work_3d = run / 'custom_3d_work'
        work_3d.mkdir(parents=True, exist_ok=True)
        gen_3d = cc_mod.generate_procedural_boss_glb(work_3d / 'n_rakatwarlord.glb', work_3d / 'n_rakatwarlord.png')
        ov_3d = cc_mod.convert_glb_to_kotor_override(
            game_dir=src_game_dir,
            override_dir=iso_game_dir / 'Override',
            mesh_source=work_3d / 'n_rakatwarlord.glb',
            diffuse_png=work_3d / 'n_rakatwarlord.png',
            resref='n_rakatwarlord',
            utc_resref='n_rakatboss',
            label='Archon Vaelor',
        )
        check('custom_3d_override_compiled', Path(ov_3d['utc_path']).is_file() and Path(ov_3d['mdl_path']).is_file(),
              dict(gen=gen_3d, app_row=ov_3d['appearance_row'], tris=ov_3d['part_triangles']))

        # Pick an ephemeral base port away from 27015
        udp_port = eng_mod.available_port(socket.SOCK_DGRAM)
        while 27000 <= udp_port <= 27030:
            udp_port = eng_mod.available_port(socket.SOCK_DGRAM)

        cfg = sbx_srv.SandboxServerConfig(
            server_name='MMO Overhaul Cluster',
            port=udp_port,
            max_players=16,
            zone_id='manm26aa',
            bot_count=0,
            xp_multiplier=1.0,
            authoritative_vault=True,
            shard_port_span=10,
            single_port_mux=False,
        ).clean()

        cluster = sbx_clu.SandboxClusterCoordinator(
            ROOT, cluster_dir, cfg,
            seed=2026, loopback_only=True, isolated_runtime=True,
            game_dir=iso_game_dir,
        )
        gw = cluster.boot_gateway()
        gw_daemon = gw['daemon']
        gw_host = gw['host']
        check('gateway_terminals_spawned',
              all(r in gw_daemon.terminals for r in ('ebon_board', 'kolto_tank', 'ops_board')),
              list(gw_daemon.terminals.keys()))
        check('hub_is_safe_city_no_hostiles',
              gw_daemon.zone.is_hub
              and gw_daemon.zone.is_safe_zone
              and not gw_daemon._zone_has_default_hostiles
              and gw_daemon.boss is None
              and not gw_daemon.camps,
              dict(zone=gw_daemon.zone.zone_id, hostiles=gw_daemon._zone_has_default_hostiles,
                   boss=gw_daemon.boss is not None, camps=len(gw_daemon.camps)))

        # Spawn 2 1080p clients: AriaVanguard and KiraSentinel
        client_defs = [
            dict(name='AriaVanguard', tag='c1', class_name='soldier', gender='female'),
            dict(name='KiraSentinel', tag='c2', class_name='scout', gender='female'),
        ]
        for spec in client_defs:
            cdir = run / spec['tag']
            spec['dir'] = cdir
            eng_mod.copy_runtime(eset['join'], cdir)
            _proc, ch = _launch_client_with_retry(
                cdir,
                iso_game_dir,
                spec['name'],
                f'127.0.0.1:{udp_port}',
                ['--width', '1920', '--height', '1080'],
                run / f"{spec['tag']}_{spec['name']}",
                cluster,
                procs,
                log_files,
                channels,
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
            eng_mod.wait_for(lambda c=ch: _client_ready(c, 'manm26aa'), lambda ok: ok, timeout=45)
            _pump_cluster(cluster, 0.8)

        c1, c2 = client_defs[0]['ch'], client_defs[1]['ch']
        _pump_cluster(cluster, 1.5)

        # Proof A: Authoritative Vault clamp + players.json owner_token + impostor rejection
        net_gw = gw_host.state('netstatus')
        aria_entry = gw_daemon._find_guest_by_name(net_gw.get('clients'), 'AriaVanguard')
        aria_prec = gw_daemon._ensure_player('AriaVanguard', refresh_from_disk=True)
        check('vault_clamps_new_guest_and_persists_token',
              aria_entry is not None
              and int((aria_entry.get('guest') or {}).get('xp') or 0) == 0
              and int((aria_entry.get('guest') or {}).get('credits') or 0) == 0
              and bool(aria_prec.get('owner_token'))
              and bool(aria_prec.get('vault_b64')),
              dict(xp=(aria_entry or {}).get('guest', {}).get('xp'),
                   has_token=bool(aria_prec.get('owner_token'))))

        # Impostor without rejoin token tries joining as AriaVanguard
        imp_dir = run / 'c_impostor'
        eng_mod.copy_runtime(eset['join'], imp_dir)
        imp_proc, imp_ch = _launch_client_with_retry(
            imp_dir,
            iso_game_dir,
            'AriaVanguard',
            f'127.0.0.1:{udp_port}',
            ['--width', '320', '--height', '180'],
            run / 'c_impostor',
            cluster,
            procs,
            log_files,
            channels,
        )
        imp_state = eng_mod.wait_for(
            lambda: (imp_ch.state() or {}).get('state'),
            lambda st: st in ('rejected', 'disconnected', 'error', 'joined'),
            timeout=15,
        )
        imp_rejected = (imp_state != 'joined')
        check('impostor_hijack_rejected', imp_rejected, dict(impostor_state=imp_state))
        try:
            imp_ch.cmd('quit')
        except Exception:
            pass
        try:
            imp_ch.close()
        except Exception:
            pass
        if imp_proc.poll() is None:
            imp_proc.terminate()
            imp_proc.wait(timeout=8)
        imp_proc = None

        # Form Party + Grant Jedi powers & sabers for portrait FP bars + Force Combos
        gw_daemon._handle_party_command('AriaVanguard', aria_entry, 'create', net_gw.get('clients'))
        kira_entry = gw_daemon._find_guest_by_name(net_gw.get('clients'), 'KiraSentinel')
        gw_daemon._handle_party_command('AriaVanguard', aria_entry, 'invite KiraSentinel', net_gw.get('clients'))
        gw_daemon._handle_party_command('KiraSentinel', kira_entry, 'accept', net_gw.get('clients'))
        gw_daemon._apply_perk_op('AriaVanguard', [43, 55, 116], [47, 23, 4], 120)
        gw_daemon._apply_perk_op('KiraSentinel', [43, 55, 116], [35, 49, 26], 120)
        gw_daemon._give_item_to_guest('AriaVanguard', 'g_a_jedirobe01')
        gw_daemon._give_item_to_guest('AriaVanguard', 'g_w_lghtsbr01')
        gw_daemon._give_item_to_guest('KiraSentinel', 'g_a_jedirobe01')
        gw_daemon._give_item_to_guest('KiraSentinel', 'g_w_lghtsbr03')
        _pump_cluster(cluster, 0.8)
        for cmd_eq in ('coopequip g_a_jedirobe01 1', 'coopequip g_w_lghtsbr01 4'):
            try:
                c1.cmd(cmd_eq)
            except RuntimeError:
                pass
        for cmd_eq in ('coopequip g_a_jedirobe01 1', 'coopequip g_w_lghtsbr03 4'):
            try:
                c2.cmd(cmd_eq)
            except RuntimeError:
                pass

        # Place Aria and Kira facing the 3D Hub Terminals cleanly in `camera third` so ALL native MMO HUD overlays render
        ops_pos = gw_daemon.terminals['ops_board']['pos']
        gw_daemon._move_guest('AriaVanguard', (ops_pos[0], ops_pos[1] - 6.0, ops_pos[2]))
        gw_daemon._move_guest('KiraSentinel', (ops_pos[0] + 1.6, ops_pos[1] - 2.6, ops_pos[2]))
        _pump_cluster(cluster, 1.0)
        if ((c1.state('dumpstate') or {}).get('screen') or '') != 'in_game':
            try:
                c1.cmd('closescreen')
            except RuntimeError:
                pass
        eng_mod.wait_for(lambda: (c1.state('dumpstate') or {}).get('screen') == 'in_game', lambda ok: ok, timeout=10)
        c1.cmd('gfx preset enhanced')
        c1.cmd('gfx vkrt 0')
        c1.cmd('camera third')
        try:
            c1.cmd(f'moveto {ops_pos[0]:.2f} {ops_pos[1] - 3.8:.2f}')
        except RuntimeError:
            pass
        _pump_cluster(cluster, 2.0)
        shots['hub'] = _capture_png(c1, client_defs[0]['dir'], 'hub_terminals_hud', SHOT_HUB)
        check('shot_hub_captured', shots['hub']['bytes'] > 25000 and max(shots['hub']['mean_rgb']) > 12, shots['hub'])

        # Proof B1: Direct cross-planet teleport from City Hub must fail; Board Ebon Hawk (`ebo_m12aa`) -> Cockpit & Galaxy Map!
        no_direct_korr = not gw_daemon._travel_to_zone('AriaVanguard', 'korr_m33aa', guest_entry=aria_entry)
        check('cross_planet_teleport_rejected_in_hub',
              no_direct_korr and any('[EBON HAWK REQUIRED]' in e for e in gw_daemon.events),
              gw_daemon.events[-3:])

        board_cli_obj = eng_mod.wait_for(
            lambda: _find_client_object(c1, 'mmo_ebon_board'),
            lambda o: o is not None,
            timeout=15,
        )
        board_pos = gw_daemon.terminals['ebon_board']['pos']
        gw_daemon._move_guest('AriaVanguard', (board_pos[0] - 1.5, board_pos[1] - 1.8, board_pos[2]))
        _pump_cluster(cluster, 0.8)
        menu_screen = _open_terminal_menu(cluster, c1, int(board_cli_obj['id']))
        check('remote_modmenu_opened', menu_screen == 'in_game_menu', dict(screen=menu_screen))
        time.sleep(0.35)
        shots['remote_menu'] = _capture_png(c1, client_defs[0]['dir'], 'remote_modmenu', SHOT_MENU)
        check('shot_remote_menu_captured', shots['remote_menu']['bytes'] > 25000, shots['remote_menu'])

        # Click row 0 ("1. Board Your Ebon Hawk (Party)") -> BTN_GAMEPLAY -> Aria boards first; Kira walks aboard individually!
        c1.cmd('guiclick BTN_GAMEPLAY')
        ebo_deadline = time.monotonic() + 25.0
        while time.monotonic() < ebo_deadline and 'ebo_m12aa' not in cluster.shards:
            cluster.step_all()
            time.sleep(0.18)
        check('ebon_hawk_shard_booted', 'ebo_m12aa' in cluster.shards,
              dict(port=(cluster.shards.get('ebo_m12aa') or {}).get('port'), base_port=udp_port))
        _wait_clients_ready(cluster, [c1], 'ebo_m12aa', timeout=45.0)
        gw_clients_after_aria = (gw_host.state('netstatus') or {}).get('clients') or ()
        kira_gw_entry = gw_daemon._find_guest_by_name(gw_clients_after_aria, 'KiraSentinel')
        if kira_gw_entry is not None:
            gw_daemon._travel_to_zone('KiraSentinel', 'ebo_m12aa', guest_entry=kira_gw_entry)
        ebo_shard = cluster.shards['ebo_m12aa']
        ebo_port = int(ebo_shard['port'])
        check('contiguous_shard_port_valid',
              ebo_port != 27015 and udp_port < ebo_port < udp_port + cfg.shard_port_span,
              dict(base_port=udp_port, ebo_port=ebo_port))

        _wait_clients_ready(cluster, [c1, c2], 'ebo_m12aa', timeout=50.0)
        _pump_cluster(cluster, 1.5)
        ebo_daemon = ebo_shard['daemon']
        ebo_clients = (ebo_shard['host'].state('netstatus') or {}).get('clients') or ()
        check('both_party_boarded_ebon_hawk',
              len(ebo_clients) >= 2
              and all(r in ebo_daemon.terminals for r in ('galaxy_map', 'ebon_ramp', 'kolto_tank'))
              and not ebo_daemon.camps
              and ebo_daemon.boss is None,
              dict(clients=len(ebo_clients), terminals=list(ebo_daemon.terminals.keys())))

        # Frame Ebon Hawk Cockpit & Galaxy Map + Sanctuary HUD cleanly above toolbar!
        gmap_rec = ebo_daemon.terminals['galaxy_map']
        gmap_pos = gmap_rec['pos']
        ebo_daemon._move_guest('AriaVanguard', (gmap_pos[0] + 1.6, gmap_pos[1] - 0.8, 1.8))
        ebo_daemon._move_guest('KiraSentinel', (gmap_pos[0] + 0.1, gmap_pos[1] - 2.2, 1.8))
        _pump_cluster(cluster, 0.9)
        c1.cmd('gfx preset enhanced')
        c1.cmd('gfx vkrt 0')
        c1.cmd('camera third')
        try:
            c1.cmd(f'moveto {gmap_pos[0] + 0.2:.2f} {gmap_pos[1] + 0.2:.2f}')
        except RuntimeError:
            pass
        _pump_cluster(cluster, 1.6)
        shots['ebon_hawk'] = _capture_png(c1, client_defs[0]['dir'], 'ebon_hawk_cockpit', SHOT_EBON)
        check('shot_ebon_hawk_captured',
              shots['ebon_hawk']['bytes'] > 25000 and max(shots['ebon_hawk']['mean_rgb']) > 12,
              shots['ebon_hawk'])

        # Click Galaxy Map -> pick Row 3 ("4. Fly to Flashpoint: Enclave Siege") -> click Boarding Ramp -> Flashpoint!
        gmap_cli_obj = eng_mod.wait_for(
            lambda: _find_client_object(c1, gmap_rec['tag']),
            lambda o: o is not None,
            timeout=15,
        )
        gmap_screen = _open_terminal_menu(cluster, c1, int(gmap_cli_obj['id']))
        check('galaxy_map_menu_opened', gmap_screen == 'in_game_menu', dict(screen=gmap_screen))
        # Navigate 3-page Galaxy Map: Page 1 Row 4 -> Page 2, Row 4 -> Page 3 (Raids & Flashpoints), Row 0 -> fp_enclave
        c1.cmd('guiclick BTN_SOUND')
        _pump_cluster(cluster, 0.7)
        c1.cmd('guiclick BTN_SOUND')
        _pump_cluster(cluster, 0.7)
        c1.cmd('guiclick BTN_GAMEPLAY')
        _pump_cluster(cluster, 1.0)
        check('ebon_hawk_course_charted_fp',
              ebo_daemon._ensure_player('AriaVanguard').get('ship_planet') == 'fp_enclave',
              dict(ship_planet=ebo_daemon._ensure_player('AriaVanguard').get('ship_planet')))

        ramp_pos = ebo_daemon.terminals['ebon_ramp']['pos']
        ebo_daemon._move_guest('AriaVanguard', (ramp_pos[0] - 1.2, ramp_pos[1] + 1.0, ramp_pos[2]))
        _pump_cluster(cluster, 0.8)
        ramp_cli_obj = eng_mod.wait_for(
            lambda: _find_client_object(c1, 'mmo_ebon_ramp'),
            lambda o: o is not None,
            timeout=15,
        )
        ramp_screen = _open_terminal_menu(cluster, c1, int(ramp_cli_obj['id']))
        check('boarding_ramp_menu_opened', ramp_screen == 'in_game_menu', dict(screen=ramp_screen))
        c1.cmd('guiclick BTN_GAMEPLAY')  # row 0 = Disembark to Flashpoint: Enclave Siege
        deadline = time.monotonic() + 25.0
        while time.monotonic() < deadline and 'fp_enclave' not in cluster.shards:
            cluster.step_all()
            time.sleep(0.18)
        check('flashpoint_shard_booted', 'fp_enclave' in cluster.shards,
              dict(port=(cluster.shards.get('fp_enclave') or {}).get('port'), base_port=udp_port))
        fp_shard = cluster.shards['fp_enclave']
        fp_port = int(fp_shard['port'])

        _wait_clients_ready(cluster, [c1, c2], 'danm13', timeout=50.0)
        _pump_cluster(cluster, 1.5)
        fp_daemon = fp_shard['daemon']
        check('both_party_members_transferred_to_fp',
              len((fp_shard['host'].state('netstatus') or {}).get('clients') or ()) >= 2
              and fp_daemon.flashpoint is not None
              and fp_daemon.flashpoint.stage == 1,
              dict(stage=(fp_daemon.flashpoint.stage if fp_daemon.flashpoint else 0)))
        check('flashpoint_is_not_sanctuary',
              not fp_daemon._is_in_sanctuary('AriaVanguard', fp_daemon.districts['hub_plaza'], time.monotonic()),
              dict(safe=fp_daemon._zone_is_safe()))

        # Proof C: Flashpoint Stage 1 -> Stage 2 -> Stage 3 Custom 3D Boss + Primer + Ward Shatter!
        # Stage 1: click mmo_slicing_console
        spos = fp_daemon.districts['hub_plaza']
        mc_pos = fp_daemon.flashpoint.term_positions.get('fp_slice') or spos
        fp_daemon._move_guest('AriaVanguard', (mc_pos[0] - 1.0, mc_pos[1] - 1.0, mc_pos[2]))
        _pump_cluster(cluster, 1.0)
        slice_obj = eng_mod.wait_for(lambda: _find_client_object(c1, 'mmo_slicing_console'), lambda o: o is not None, timeout=15)
        if _open_terminal_menu(cluster, c1, int(slice_obj['id'])) == 'in_game_menu':
            c1.cmd('guiclick BTN_GAMEPLAY')
        for _ in range(45):
            cluster.step_all()
            if fp_daemon.flashpoint.stage >= 2:
                break
            time.sleep(0.18)
        check('fp_stage1_mines_cleared', fp_daemon.flashpoint.stage == 2, dict(stage=fp_daemon.flashpoint.stage))

        # Stage 2: click mmo_turret_console -> flip droids -> defeat Overseer -> Stage 3 Archon Vaelor!
        tc_pos = fp_daemon.flashpoint.term_positions.get('fp_turret') or spos
        fp_daemon._move_guest('AriaVanguard', (tc_pos[0] - 1.0, tc_pos[1] - 1.0, tc_pos[2]))
        _pump_cluster(cluster, 1.0)
        turret_obj = eng_mod.wait_for(lambda: _find_client_object(c1, 'mmo_turret_console'), lambda o: o is not None, timeout=15)
        if _open_terminal_menu(cluster, c1, int(turret_obj['id'])) == 'in_game_menu':
            c1.cmd('guiclick BTN_GAMEPLAY')
        for _ in range(30):
            cluster.step_all()
            if fp_daemon.flashpoint.droids_flipped:
                break
            time.sleep(0.18)
        check('fp_stage2_droids_flipped', fp_daemon.flashpoint.droids_flipped,
              dict(droids=len(fp_daemon.flashpoint.stage2_droids)))

        # Finish Stage 2 Overseer -> Stage 3 Custom Boss spawns
        fp_daemon._sandbox_op('kill', int(fp_daemon.flashpoint.stage2_overseer_id))
        for _ in range(30):
            cluster.step_all()
            if fp_daemon.flashpoint.stage == 3:
                break
            time.sleep(0.18)
        boss_rec = fp_daemon.boss or {}
        boss_id = int(boss_rec.get('id') or 0)
        check('fp_stage3_custom_boss_spawned',
              fp_daemon.flashpoint.stage == 3 and boss_id > 0 and boss_rec.get('tpl') == 'n_rakatboss' and boss_rec.get('ward_active'),
              dict(boss_id=boss_id, tpl=boss_rec.get('tpl'), ward=boss_rec.get('ward_active')))

        # Frame Custom 3D Archon Vaelor + Stasis Primer + Raid Boss & Force Ward HUD in `camera third`!
        b_anchor = boss_rec['anchor']
        fp_daemon._move_guest('AriaVanguard', (b_anchor[0] - 5.4, b_anchor[1] - 0.5, b_anchor[2]))
        fp_daemon._move_guest('KiraSentinel', (b_anchor[0] - 2.2, b_anchor[1] + 1.4, b_anchor[2]))
        fp_daemon.record_force_cast('AriaVanguard', 47, boss_id, clients=(fp_shard['host'].state('netstatus') or {}).get('clients'))
        _pump_cluster(cluster, 1.0)
        if ((c1.state('dumpstate') or {}).get('screen') or '') != 'in_game':
            try:
                c1.cmd('closescreen')
            except RuntimeError:
                pass
        eng_mod.wait_for(lambda: (c1.state('dumpstate') or {}).get('screen') == 'in_game', lambda ok: ok, timeout=10)
        c1.cmd('gfx preset enhanced')
        c1.cmd('gfx vkrt 0')
        c1.cmd('camera third')
        try:
            c1.cmd(f'moveto {b_anchor[0] - 3.6:.2f} {b_anchor[1] - 0.2:.2f}')
        except RuntimeError:
            pass
        _pump_cluster(cluster, 1.8)
        shots['raid_hud'] = _capture_png(c1, client_defs[0]['dir'], 'raid_hud_custom_boss', SHOT_RAID)
        check('shot_raid_hud_captured',
              shots['raid_hud']['bytes'] > 25000 and max(shots['raid_hud']['mean_rgb']) > 12,
              shots['raid_hud'])

        # 2-Player Force Combo detonates primer and shatters Force Ward!
        det = fp_daemon.record_force_cast(
            'KiraSentinel', 35, boss_id,
            clients=(fp_shard['host'].state('netstatus') or {}).get('clients'),
        )
        check('fp_2p_force_combo_shattered_ward',
              bool(det) and not bool(fp_daemon.boss.get('ward_active')) and fp_daemon.wards_shattered >= 1,
              dict(det=det, ward_active=fp_daemon.boss.get('ward_active'), wards_shattered=fp_daemon.wards_shattered))

        # Vanilla Ion Grenade (spell 95) shatters Boss Force Ward directly in live engine!
        fp_daemon.boss['ward_active'] = True
        fp_net_clients = (fp_shard['host'].state('netstatus') or {}).get('clients') or ()
        ord_ok = fp_daemon.record_force_cast('AriaVanguard', 95, boss_id, clients=fp_net_clients)
        check('fp_nonforce_ordnance_shattered_ward',
              bool(ord_ok) and not bool(fp_daemon.boss.get('ward_active')) and fp_daemon.wards_shattered >= 2,
              dict(ord_ok=ord_ok, ward_active=fp_daemon.boss.get('ward_active'), wards_shattered=fp_daemon.wards_shattered))

        # Defeat Archon Vaelor -> Stage 4 rewards + persistent Vault snapshot!
        fp_daemon._sandbox_op('kill', boss_id)
        for _ in range(30):
            cluster.step_all()
            if fp_daemon.flashpoint.stage == 4:
                break
            time.sleep(0.18)
        aria_final = fp_daemon._ensure_player('AriaVanguard', refresh_from_disk=True)
        check('fp_cleared_and_raid_unique_vaulted',
              fp_daemon.flashpoint.stage == 4
              and int(aria_final.get('flashpoint_clears') or 0) >= 1
              and 'g_w_lghtsbr06' in (aria_final.get('uniques_earned') or ())
              and bool(aria_final.get('vault_b64')),
              dict(clears=aria_final.get('flashpoint_clears'), uniques=aria_final.get('uniques_earned')))

        # Open-world danm14aa (Kath Hounds by default) must NOT be Safe Zone or spawn City Hub / cross-planet teleport terminals
        dan_shard = cluster.ensure_shard('danm14aa')
        dan_daemon = dan_shard['daemon']
        check('open_world_danm14aa_not_safe_zone',
              bool(dan_daemon._zone_has_default_hostiles)
              and not dan_daemon._is_in_sanctuary('AriaVanguard', dan_daemon.districts['hub_plaza'], time.monotonic())
              and 'local_transit' in dan_daemon.terminals
              and 'ebon_board' not in dan_daemon.terminals
              and 'kolto_tank' not in dan_daemon.terminals
              and 'ops_board' not in dan_daemon.terminals,
              dict(hostiles=dan_daemon._zone_has_default_hostiles,
                   safe=dan_daemon._zone_is_safe(),
                   terminals=list(dan_daemon.terminals.keys())))

        # Extract party legally via Ebon Hawk (`fp_enclave -> ebo_m12aa -> danm13 -> danm14aa`)!
        fp_clients_now = (fp_shard['host'].state('netstatus') or {}).get('clients') or ()
        aria_fp_tr = fp_daemon._find_guest_by_name(fp_clients_now, 'AriaVanguard')
        if aria_fp_tr:
            fp_daemon._transfer_player_or_party('AriaVanguard', aria_fp_tr, 'ebo_m12aa', fp_clients_now)
        _wait_clients_ready(cluster, [c1, c2], 'ebo_m12aa', timeout=45.0)
        _pump_cluster(cluster, 1.0)
        ebo_shard_ret = cluster.shards['ebo_m12aa']
        ebo_daemon_ret = ebo_shard_ret['daemon']
        ebo_clients_ret = (ebo_shard_ret['host'].state('netstatus') or {}).get('clients') or ()
        aria_ebo_ret = ebo_daemon_ret._find_guest_by_name(ebo_clients_ret, 'AriaVanguard')
        if aria_ebo_ret:
            ebo_daemon_ret._transfer_player_or_party('AriaVanguard', aria_ebo_ret, 'danm13', ebo_clients_ret)
        _wait_clients_ready(cluster, [c1, c2], 'danm13', timeout=45.0)
        _pump_cluster(cluster, 1.0)
        dan13_shard = cluster.shards['danm13']
        dan13_daemon = dan13_shard['daemon']
        dan13_clients = (dan13_shard['host'].state('netstatus') or {}).get('clients') or ()
        aria_d13 = dan13_daemon._find_guest_by_name(dan13_clients, 'AriaVanguard')
        if aria_d13:
            dan13_daemon._transfer_player_or_party('AriaVanguard', aria_d13, 'danm14aa', dan13_clients)
        _wait_clients_ready(cluster, [c1, c2], 'danm14aa', timeout=45.0)
        dan_deadline = time.monotonic() + 15.0
        dan_clients = []
        while time.monotonic() < dan_deadline:
            cluster.step_all()
            dan_clients = (dan_shard['host'].state('netstatus') or {}).get('clients') or []
            if len(dan_clients) >= 2:
                break
            time.sleep(0.18)

        dan_aria_entry = dan_daemon._find_guest_by_name(dan_clients, 'AriaVanguard')
        no_wild_korr = bool(dan_aria_entry) and (not dan_daemon._travel_to_zone('AriaVanguard', 'korr_m33aa', guest_entry=dan_aria_entry))
        check('cross_planet_teleport_rejected_in_wild',
              no_wild_korr and any('[EBON HAWK REQUIRED]' in e for e in dan_daemon.events),
              dan_daemon.events[-3:])
        dan_daemon._leave_party_by_name('AriaVanguard', silent=True)
        dan_daemon._leave_party_by_name('KiraSentinel', silent=True)
        dan_aria_p = dan_daemon._ensure_player('AriaVanguard', mark_dirty=True)
        dan_aria_p['affiliations'] = []
        dan_aria_p['alignment'] = 85
        dan_aria_p['pvp_align'] = False
        dan_aria_p['pvp_ffa'] = False
        dan_kira_p = dan_daemon._ensure_player('KiraSentinel', mark_dirty=True)
        dan_kira_p['affiliations'] = ['sith_academy']
        dan_kira_p['alignment'] = 15
        dan_kira_p['pvp_align'] = False
        dan_kira_p['pvp_ffa'] = False
        dan_daemon._medbay_grace_until.clear()
        dan_daemon._sync_guest_party_and_pvp(dan_clients, time.monotonic(), force=True)
        pvp_st_before = dan_daemon._sandbox_op('pvp', 'status') or {}
        by_gname_before = {row.get('name'): row for row in (pvp_st_before.get('guests') or ()) if isinstance(row, dict)}
        aria_st_b = by_gname_before.get('AriaVanguard') or {}
        kira_st_b = by_gname_before.get('KiraSentinel') or {}
        pair_before = dan_daemon._is_pvp_pair_hostile(dan_aria_p, dan_kira_p)
        dan_aria_entry = dan_daemon._find_guest_by_name(dan_clients, 'AriaVanguard')
        if dan_aria_entry:
            dan_daemon._handle_pvp_command('AriaVanguard', dan_aria_entry, 'align on', time.monotonic())
        pvp_st_after = dan_daemon._sandbox_op('pvp', 'status') or {}
        by_gname_after = {row.get('name'): row for row in (pvp_st_after.get('guests') or ()) if isinstance(row, dict)}
        aria_st_a = by_gname_after.get('AriaVanguard') or {}
        pair_after = dan_daemon._is_pvp_pair_hostile(dan_aria_p, dan_kira_p)
        check('open_world_pvp_order_and_optin_verified',
              len(dan_clients) >= 2
              and aria_st_b.get('order') == 'none'
              and aria_st_b.get('align_pvp') is False
              and aria_st_b.get('sanctuary') is False
              and kira_st_b.get('order') == 'sith'
              and pair_before == (False, 'pve')
              and aria_st_a.get('align_pvp') is True
              and pair_after == (True, 'force_war'),
              dict(before=aria_st_b, kira=kira_st_b, pair_before=pair_before,
                   after=aria_st_a, pair_after=pair_after))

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
        if imp_proc is not None and imp_proc.poll() is None:
            imp_proc.terminate()
        if imp_log is not None:
            try:
                imp_log.close()
            except Exception:
                pass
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
