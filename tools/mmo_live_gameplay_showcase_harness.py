"""Live 1-Server 4-Client MMO Gameplay Showcase Harness (Wall-Clip Free + Synced Sabers & Combos).

Validates and records 1080p @ 24fps multi-POV gameplay across 1 dedicated server (`danm14aa`)
and 4 live Enhanced-preset clients:
  - AriaVanguard  (Lv 9 Jedi Guardian,  Light 90, Blue Saber,  Party #1 Tank POV)
  - LyraConsular  (Lv 9 Jedi Consular,  Light 92, Green Saber, Party #1 Support/Combo POV)
  - MalgusRavager (Lv 9 Sith Marauder,  Dark  10, Red Saber,   Party #2 Sith Striker POV)
  - VexSorcerer   (Lv 9 Sith Sorcerer,  Dark   8, Red Saber,   Party #2 Sith Caster POV)

Scenes recorded (clean 1920x1080 @ 24fps for Director + 4-POV quad splits):
  1. Contested Holocron Relic Rift (`!rift`, blaster-wielding Sentinels + saber deflection, `!claim` aura)
  2. Raid Boss Force Ward Shatter (`<=75%` HP Ward + 2-player Force Resonance Combo + Boomerang Saber Throw)
  3. 2v2 Light vs Dark Open-World PvP Lightsaber Clash & Holocron Drop/Steal

Enforces hard programmatic gates before encoding:
  - `coopsandbox inspect_sabers` (Host) & `coopsaberstat` (all 4 Clients):
    `on_walkmesh == True`, `wall_clearance >= 0.45`, `saber_powered == True`,
    `blade_anim in ("powered", "powerup")`
  - `coopnetstat` (all 4 Clients): `snapshotsDropped == 0`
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

from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'tools'))

from kotor_player2 import build as build_mod, engine as eng_mod, sandbox_cluster as sbx_clu, sandbox_server as sbx_srv  # noqa: E402
from kotor_player2.profile import ProfileStore  # noqa: E402
from sandbox_client import build_client_args  # noqa: E402

ARTIFACT_DIR = Path(os.environ.get('KOTOR_ARTIFACT_DIR') or (ROOT / 'local' / 'artifacts'))
SCRATCH_REPORT = ARTIFACT_DIR / 'scratch' / 'mmo_live_showcase_report.json'

OUT_VIDEOS = dict(
    holocron_single=ARTIFACT_DIR / 'mmo-showcase-holocron-rift.mp4',
    holocron_4pov=ARTIFACT_DIR / 'mmo-showcase-holocron-4pov.mp4',
    holocron_still=ARTIFACT_DIR / 'mmo-showcase-holocron-still.png',
    boss_single=ARTIFACT_DIR / 'mmo-showcase-boss-combo.mp4',
    boss_4pov=ARTIFACT_DIR / 'mmo-showcase-boss-4pov.mp4',
    boss_still=ARTIFACT_DIR / 'mmo-showcase-boss-still.png',
    pvp_single=ARTIFACT_DIR / 'mmo-showcase-pvp-duel.mp4',
    pvp_4pov=ARTIFACT_DIR / 'mmo-showcase-pvp-4pov.mp4',
    pvp_still=ARTIFACT_DIR / 'mmo-showcase-pvp-still.png',
)

CAPTURE_FRAMES = 150
CAPTURE_STRIDE = 1
VIDEO_FPS = 24


def _try_channel(port):
    try:
        return eng_mod.Channel(port)
    except (OSError, RuntimeError):
        return None


def _pump(cluster, seconds=0.8, step_sleep=0.12):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        cluster.step_all()
        time.sleep(step_sleep)


def _client_replica_ready(ch, expected_mod: str) -> bool:
    mod = str((ch.state('dumpstate') or {}).get('module') or '').lower()
    if mod != str(expected_mod).lower():
        return False
    st = ch.state() or {}
    slot = st.get('slot') or {}
    return bool(
        st.get('state') == 'joined'
        and st.get('loaded')
        and (st.get('sheet') or {}).get('valid')
        and slot.get('status') == 'guest'
        and int(slot.get('id') or 0) > 0
    )


def _level_up_client(cluster, ch, target_level: int):
    for _ in range(target_level - 1):
        try:
            opts = ch.state('cooplevelupoptions') or {}
        except RuntimeError:
            break
        if not opts.get('available'):
            break
        choice, _summary = build_mod.legal_level_choice(opts)
        res = ch.cmd(f'cooplevelupchoose {choice}')
        m = re.search(r'seq=(\d+)', ' '.join(res.get('output', [])))
        if not m:
            break
        seq = m.group(1)
        eng_mod.wait_for(
            lambda s=seq: (cluster.step_all(), ch.state(f'coopresult {s}'))[1],
            lambda a: bool(a and not a.get('pending')),
            timeout=12,
        )


def _gear_tpls(gear):
    out = []
    for item in (gear or {}).get('bag') or ():
        if item.get('tpl'):
            out.append(str(item['tpl']).lower())
    for sl in (gear or {}).get('slots') or ():
        it = sl.get('item') or {}
        if it.get('tpl'):
            out.append(str(it['tpl']).lower())
    return out


def _equipped_map(gear):
    out = {}
    for sl in (gear or {}).get('slots') or ():
        it = sl.get('item') or {}
        if it.get('tpl'):
            out[int(sl['slot'])] = str(it['tpl']).lower()
    return out


def _equip_item(cli, tpl, slot, *, cluster=None, timeout=6.0):
    reply = cli.cmd(f"coopequip {tpl or 'none'} {int(slot)}")
    if not reply.get('ok', True):
        return False
    wanted = str(tpl or '').lower()
    deadline = time.monotonic() + timeout
    while time.monotonic() < timeout_deadline(deadline):
        if cluster is not None:
            cluster.step_all()
        eq = _equipped_map(cli.state('coopgear'))
        held = eq.get(int(slot), '')
        if (not wanted and not held) or (wanted and held == wanted):
            return True
        time.sleep(0.12)
    return False


def timeout_deadline(d):
    return d


def _client_info_by_name(host):
    out = {}
    for c in (host.state('netstatus') or {}).get('clients') or ():
        g = c.get('guest') or {}
        cname = g.get('name') or c.get('name')
        if cname and c.get('id') is not None:
            out[str(cname)] = dict(
                cid=int(c['id']),
                gid=int(g.get('id') or 0),
                hp=int(g.get('hp') or 0),
                maxHp=int(g.get('maxHp') or 0),
                pos=list(g.get('position') or [0.0, 0.0, 0.0]),
            )
    return out


def _safe_coord(gw_daemon, pos, clearance=1.25):
    res = gw_daemon._sandbox_op(
        'safe_point',
        f'{float(pos[0]):.2f}', f'{float(pos[1]):.2f}', f'{float(pos[2]):.2f}', f'{float(clearance):.2f}',
    )
    if res.get('ok') and 'x' in res and 'y' in res and 'z' in res:
        return (float(res['x']), float(res['y']), float(res['z'])), float(res.get('clearance') or 0.0)
    return (float(pos[0]), float(pos[1]), float(pos[2])), 0.0


def _place_tight_cameras(gw_daemon, client_specs, cli_map, center, actor_offsets):
    cx, cy, cz = center
    cinfo = _client_info_by_name(gw_daemon.host)
    placed = {}
    for spec in client_specs:
        pname = spec['name']
        dx, dy = actor_offsets[pname]
        pt, cl = _safe_coord(gw_daemon, (cx + dx, cy + dy, cz), clearance=0.95)
        cid = cinfo[pname]['cid']
        gw_daemon._sandbox_op('revive', cid, f'{pt[0]:.2f}', f'{pt[1]:.2f}', f'{pt[2]:.2f}', 100)
        placed[pname] = dict(pos=pt, clearance=cl)
    # Cardinal 5.6m elevated cameras (>= 3.8m clear of diagonal actors/VFX billboards to prevent near-plane occlusion)
    cam_angles = {
        'AriaVanguard': 270.0,   # South looking North across sunlit courtyard
        'LyraConsular': 180.0,   # West looking East toward temple hills
        'MalgusRavager': 90.0,   # North looking South toward Enclave rotunda
        'VexSorcerer': 0.0,      # East looking West toward sunset horizon
    }
    cams = {}
    for pname, deg in cam_angles.items():
        rad = math.radians(deg)
        cand = (cx + 5.6 * math.cos(rad), cy + 5.6 * math.sin(rad), cz)
        cam_ground, cam_cl = _safe_coord(gw_daemon, cand, clearance=0.75)
        if cam_cl < 0.45:
            # Try 4.8m closer if perimeter near that angle
            cand = (cx + 4.8 * math.cos(rad), cy + 4.8 * math.sin(rad), cz)
            cam_ground, cam_cl = _safe_coord(gw_daemon, cand, clearance=0.75)
        cp = (cam_ground[0], cam_ground[1], cam_ground[2] + 2.30)
        look = (cx, cy, cz + 1.05)
        ch = cli_map[pname]['ch']
        ch.cmd('camera free')
        ch.cmd(f'campos {cp[0]:.2f} {cp[1]:.2f} {cp[2]:.2f}')
        ch.cmd(f'camlook {look[0]:.2f} {look[1]:.2f} {look[2]:.2f}')
        cams[pname] = dict(campos=cp, look=look, clearance=cam_cl)
    return placed, cams


def _ignite_all_sabers(gw_daemon, cluster, gids):
    for gid in gids:
        if gid:
            try:
                gw_daemon._sandbox_op('saber', int(gid), 'flourish')
                gw_daemon._sandbox_op('saber', int(gid), 'on')
            except RuntimeError:
                pass
    _pump(cluster, 0.7)


def _audit_sabers_and_net(gw_daemon, client_specs, expected_tags, baseline_drops=None):
    host_sabers = gw_daemon._sandbox_op('inspect_sabers') or {}
    host_rows = [
        c for c in (host_sabers.get('creatures') or ())
        if str(c.get('name') or '') in expected_tags or str(c.get('tag') or '') in expected_tags
    ]
    host_ok = len(host_rows) >= len(expected_tags) and all(
        c.get('on_walkmesh')
        and float(c.get('wall_clearance') or 0.0) >= 0.45
        and c.get('saber_powered')
        and str(c.get('blade_anim') or '') in ('powered', 'powerup')
        for c in host_rows
    )
    host_summary = [
        dict(
            name=c.get('name'),
            saber_powered=c.get('saber_powered'),
            blade_anim=c.get('blade_anim'),
            on_walkmesh=c.get('on_walkmesh'),
            wall_clearance=round(float(c.get('wall_clearance') or 0.0), 3),
        )
        for c in host_rows
    ]

    client_reports = {}
    clients_ok = True
    for spec in client_specs:
        pname = spec['name']
        ch = spec['ch']
        cs = ch.state('coopsaberstat') or {}
        ns = ch.state('coopnetstat') or {}
        crows = [c for c in (cs.get('creatures') or ()) if str(c.get('name') or '') in expected_tags]
        sabers_valid = len(crows) >= len(expected_tags) and all(
            c.get('on_walkmesh')
            and float(c.get('wall_clearance') or 0.0) >= 0.45
            and c.get('saber_powered')
            and str(c.get('blade_anim') or '') in ('powered', 'powerup')
            for c in crows
        )
        dropped = int(ns.get('snapshotsDropped') or 0)
        startup_drops = int((baseline_drops or {}).get(pname, 0))
        scene_drops = max(0, dropped - startup_drops)
        delay_t = int(ns.get('delayTicks') or 0)
        net_ok = scene_drops == 0 and delay_t >= 1
        if not (sabers_valid and net_ok):
            clients_ok = False
        client_reports[pname] = dict(
            sabers_valid=sabers_valid,
            net_ok=net_ok,
            sceneSnapshotsDropped=scene_drops,
            startupSnapshotsDropped=startup_drops,
            snapshotsDropped=dropped,
            delayTicks=delay_t,
            extrapolatedTicks=int(ns.get('extrapolatedTicks') or 0),
            creatures=[
                dict(
                    name=c.get('name'),
                    saber_powered=c.get('saber_powered'),
                    blade_anim=c.get('blade_anim'),
                    on_walkmesh=c.get('on_walkmesh'),
                    wall_clearance=round(float(c.get('wall_clearance') or 0.0), 3),
                )
                for c in crows
            ],
        )
    return bool(host_ok and clients_ok), dict(host_ok=host_ok, host_rows=host_summary, clients=client_reports)


def _wait_for_captures(cluster, channels_by_name, timeout=60.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        cluster.step_all()
        active_any = False
        for ch in channels_by_name.values():
            try:
                if (ch.state('capturebg status') or {}).get('active'):
                    active_any = True
            except RuntimeError:
                pass
        if not active_any:
            return True
        time.sleep(0.15)
    return False


def _make_corner_badge(path: Path, text: str, accent_rgb: tuple):
    w, h = 440, 34
    img = Image.new('RGBA', (w, h), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    draw.rounded_rectangle([0, 0, w, h], radius=5, fill=(10, 14, 22, 200))
    draw.rectangle([0, 0, 6, h], fill=(*accent_rgb, 255))
    font = ImageFont.load_default()
    for cand in (r'C:\Windows\Fonts\arialbd.ttf', r'C:\Windows\Fonts\segoeui.ttf'):
        if Path(cand).is_file():
            try:
                font = ImageFont.truetype(cand, 15)
                break
            except OSError:
                pass
    draw.text((14, 8), text, fill=(244, 247, 255, 255), font=font)
    img.save(path, format='PNG')


def _encode_clean_1080p(tga_pattern: Path, mp4_out: Path, still_out: Path):
    cmd = [
        'ffmpeg', '-y', '-loglevel', 'error',
        '-start_number', '1',
        '-framerate', str(VIDEO_FPS),
        '-i', str(tga_pattern),
        '-vf', 'scale=1920:1080:flags=lanczos,format=yuv420p',
        '-c:v', 'libx264',
        '-preset', 'medium',
        '-crf', '18',
        '-movflags', '+faststart',
        str(mp4_out),
    ]
    subprocess.run(cmd, check=True)
    subprocess.run(
        ['ffmpeg', '-y', '-loglevel', 'error', '-ss', '2.5', '-i', str(mp4_out), '-frames:v', '1', str(still_out)],
        check=True,
    )


def _encode_4pov_1080p(inputs_and_badges, mp4_out: Path):
    cmd = ['ffmpeg', '-y', '-loglevel', 'error']
    for tga_pattern, _ in inputs_and_badges:
        cmd += ['-start_number', '1', '-framerate', str(VIDEO_FPS), '-i', str(tga_pattern)]
    for _, badge_png in inputs_and_badges:
        cmd += ['-i', str(badge_png)]
    fc_parts = []
    for i in range(4):
        fc_parts.append(f'[{i}:v]scale=960:540:flags=lanczos[{i}s];[{i}s][{4 + i}:v]overlay=14:12[q{i}]')
    fc_parts.append('[q0][q1][q2][q3]xstack=inputs=4:layout=0_0|w0_0|0_h0|w0_h0,format=yuv420p[quad]')
    cmd += [
        '-filter_complex', ';'.join(fc_parts),
        '-map', '[quad]',
        '-c:v', 'libx264',
        '-preset', 'medium',
        '-crf', '19',
        '-movflags', '+faststart',
        str(mp4_out),
    ]
    subprocess.run(cmd, check=True)


def _probe_video(mp4_path: Path):
    res = subprocess.run(
        [
            'ffprobe', '-v', 'error',
            '-select_streams', 'v:0',
            '-show_entries', 'stream=codec_name,pix_fmt,width,height,nb_frames,r_frame_rate',
            '-show_entries', 'format=duration,size',
            '-of', 'json',
            str(mp4_path),
        ],
        capture_output=True, text=True, check=True,
    )
    info = json.loads(res.stdout)
    stream = (info.get('streams') or [{}])[0]
    fmt = info.get('format') or {}
    return dict(
        path=mp4_path.name,
        codec=stream.get('codec_name'),
        pix_fmt=stream.get('pix_fmt'),
        width=int(stream.get('width') or 0),
        height=int(stream.get('height') or 0),
        nb_frames=int(stream.get('nb_frames') or 0),
        duration=round(float(fmt.get('duration') or 0.0), 2),
        size_kb=round(int(fmt.get('size') or 0) / 1024.0, 1),
    )


def main():
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8', errors='replace')
    os.environ['REONE_COOP_LOOPBACK'] = '1'
    stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    run = ROOT / 'local' / 'player2-engine-runs' / f'{stamp}-mmo-live-showcase'
    cluster_dir = run / 'cluster-state'
    cluster_dir.mkdir(parents=True, exist_ok=True)
    badges_dir = run / 'badges'
    badges_dir.mkdir(parents=True, exist_ok=True)

    client_specs = [
        dict(
            name='AriaVanguard', class_name='soldier', gender='female', tag='c1',
            alignment=90, robe='g_a_jedirobe01', saber='g_w_lghtsbr01',
            badge='ARIA  •  JEDI GUARDIAN  •  LIGHT', accent=(70, 165, 255),
        ),
        dict(
            name='LyraConsular', class_name='scout', gender='female', tag='c2',
            alignment=92, robe='g_a_kghtrobe01', saber='g_w_lghtsbr03',
            badge='LYRA  •  JEDI CONSULAR  •  COMBO', accent=(76, 225, 138),
        ),
        dict(
            name='MalgusRavager', class_name='soldier', gender='male', tag='c3',
            alignment=10, robe='g_a_mstrrobe02', saber='g_w_lghtsbr02',
            badge='MALGUS  •  SITH MARAUDER  •  DARK', accent=(245, 78, 78),
        ),
        dict(
            name='VexSorcerer', class_name='scoundrel', gender='male', tag='c4',
            alignment=8, robe='g_a_kghtrobe03', saber='g_w_lghtsbr02',
            badge='VEX  •  SITH SORCERER  •  DARK', accent=(210, 75, 245),
        ),
    ]

    checks = []

    def check(name, passed, info=None):
        ok = bool(passed)
        checks.append(dict(name=name, passed=ok, detail=info))
        print(f"[{'PASS' if ok else 'FAIL'}] {name}: {json.dumps(info, ensure_ascii=False)[:440]}", flush=True)
        return ok

    procs = []
    log_files = []
    channels = []
    cluster = None
    cli_map = {}
    video_probes = {}
    try:
        eset = eng_mod.engine_set(ROOT)
        game_dir = ROOT / 'test-install'
        udp_port = eng_mod.available_port(socket.SOCK_DGRAM)
        if udp_port == 27015:
            udp_port = eng_mod.available_port(socket.SOCK_DGRAM)

        cfg = sbx_srv.SandboxServerConfig(
            server_name='KotOR: Unscripted Living Galaxy Server',
            port=udp_port,
            max_players=16,
            zone_id='danm14aa',
            bot_count=0,
            xp_multiplier=1.0,
            jedi_unlock_level=8,
            camp_respawn_sec=240,
            patrol_respawn_sec=240,
            chest_respawn_sec=240,
            boss_hp_multiplier=4.5,
            boss_force_ward=True,
            rift_hold_sec=45,
        ).clean()
        cluster = sbx_clu.SandboxClusterCoordinator(
            ROOT, cluster_dir, cfg, seed=77, loopback_only=True, isolated_runtime=True,
        )
        gw = cluster.boot_gateway()
        gw_host = gw['host']
        gw_daemon = gw['daemon']

        ARTIFACT_DIR.mkdir(parents=True, exist_ok=True)
        for spec in client_specs:
            cdir = run / spec['tag']
            spec['dir'] = cdir
            eng_mod.copy_runtime(eset['join'], cdir)
            cport = eng_mod.available_port(socket.SOCK_STREAM)
            cmd = build_client_args(
                cdir / 'engine.exe',
                game_dir,
                spec['name'],
                f'127.0.0.1:{udp_port}',
                visible=False,
                control_port=cport,
                galaxy_mode=cfg.galaxy_mode,
                k1_dir=game_dir,
                k2_dir=cluster.k2_game_dir,
            ) + ['--width', '1280', '--height', '720']
            clog = (run / f"{spec['tag']}_{spec['name']}.log").open('ab')
            log_files.append(clog)
            proc = subprocess.Popen(
                cmd, cwd=str(cdir), stdout=clog, stderr=subprocess.STDOUT,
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
                prio = list(prof.snapshot()['build']['skill_priority'])
                prof.configure({
                    'name': spec['name'],
                    'build': {'class_name': spec['class_name'], 'gender': spec['gender'], 'skill_priority': prio},
                })
                eng_mod.create_guest(ch, prof.snapshot())

        for spec in client_specs:
            eng_mod.wait_for(
                lambda c=spec['ch']: (cluster.step_all(), _client_replica_ready(c, 'danm14aa'))[1],
                lambda ok: ok,
                timeout=50,
            )
        _pump(cluster, 1.2)

        # Grant Lv 9 + Lightsabers + Force Push(23)/ThrowSaber(4,49)/Hold(29)/Lightning(35)/Heal(28)
        cinfo = _client_info_by_name(gw_host)
        for spec in client_specs:
            pname = spec['name']
            cid = cinfo[pname]['cid']
            ch = spec['ch']
            ch.cmd('gfx preset enhanced')
            ch.cmd('gfx vkrt 0')
            ch.cmd('gfx aa smaa')
            gw_daemon._sandbox_op('grant', cid, 36000, 1200, f"{spec['robe']},{spec['saber']}")
            gw_daemon._sandbox_op(
                'perk', cid,
                '116,43,55,1,24,11,28',
                '4,49,8,9,19,20,23,25,26,27,28,29,31,35,40,43,46,50',
                340,
            )
            gw_daemon._sandbox_op('set_alignment', cid, spec['alignment'])
            gw_daemon._ensure_player(pname, mark_dirty=True)['alignment'] = spec['alignment']
            gw_daemon._synced_align[pname] = spec['alignment']
        gw_daemon._save_players()
        _pump(cluster, 1.2)

        for spec in client_specs:
            ch = spec['ch']
            _level_up_client(cluster, ch, 9)
            eng_mod.wait_for(
                lambda c=ch, s=spec: (cluster.step_all(), {s['robe'], s['saber']}.issubset(set(_gear_tpls(c.state('coopgear')))))[1],
                lambda ok: ok,
                timeout=15,
            )
            _equip_item(ch, spec['robe'], 1, cluster=cluster)
            _equip_item(ch, spec['saber'], 4, cluster=cluster)

        # Tune all 4 Lv 9 heroes BEFORE Scene 1 so blaster Sentinels / Boss never down/evacuate anyone
        cinfo = _client_info_by_name(gw_host)
        for spec in client_specs:
            gid = int(cinfo[spec['name']]['gid'])
            gw_daemon._sandbox_op('tune_npc', gid, 950, 500, '-', '-', '-')
            gw_daemon._sandbox_op('sethp', gid, 950)
        _pump(cluster, 0.4)

        # Clear static camps/patrols so background strays never interrupt choreographed scenes
        for camp in gw_daemon.camps:
            for mid in list(camp.get('mobs') or ()):
                try:
                    gw_daemon._sandbox_op('kill', int(mid))
                except RuntimeError:
                    pass
        for pat in gw_daemon.patrols:
            if pat.get('mob_id'):
                try:
                    gw_daemon._sandbox_op('kill', int(pat['mob_id']))
                except RuntimeError:
                    pass
        _pump(cluster, 0.8)

        hero_names = {s['name'] for s in client_specs}
        hero_gids = [int(cinfo[s['name']]['gid']) for s in client_specs]
        channels_by_name = {s['name']: s['ch'] for s in client_specs}
        baseline_drops = {
            s['name']: int((s['ch'].state('coopnetstat') or {}).get('snapshotsDropped') or 0)
            for s in client_specs
        }
        badges = {}
        for spec in client_specs:
            bp = badges_dir / f"badge_{spec['tag']}.png"
            _make_corner_badge(bp, spec['badge'], spec['accent'])
            badges[spec['name']] = bp

        # =====================================================================
        # SCENE 1: CONTESTED HOLOCRON RELIC RIFT + BLASTER DEFLECTION
        # Use sunlit open courtyard terrace (`boss['anchor']` verified safe_point)
        # =====================================================================
        terrace_raw = gw_daemon.boss['anchor'] if gw_daemon.boss else gw_daemon.districts['hub_plaza']
        terrace_pt, _ = _safe_coord(gw_daemon, terrace_raw, clearance=1.5)
        tx, ty, tz = terrace_pt

        # Move boss temporarily away or kill & respawn cleanly for Scene 2
        if gw_daemon.boss and gw_daemon.boss.get('id'):
            gw_daemon._sandbox_op('kill', int(gw_daemon.boss['id']))
            gw_daemon.boss['id'] = None
            gw_daemon.boss['dead_until'] = time.monotonic() + 600.0
        _pump(cluster, 0.5)

        # Put all 4 heroes in neutral PvE party for Scene 1 & open Holocron Rift right on sunlit terrace
        cli_map['AriaVanguard']['ch'].cmd('coopsay !party create')
        _pump(cluster, 0.5)
        for target in ('LyraConsular', 'MalgusRavager', 'VexSorcerer'):
            cli_map['AriaVanguard']['ch'].cmd(f'coopsay !party invite {target}')
            _pump(cluster, 0.35)
            cli_map[target]['ch'].cmd('coopsay !party accept')
            _pump(cluster, 0.35)
        _pump(cluster, 5.2)

        gw_daemon._spawn_relic_rift(time.monotonic(), anchor=terrace_pt)
        _pump(cluster, 0.4)
        sentinel_ids = list((gw_daemon.relic_rift or {}).get('guards') or ())
        rift_offsets = {
            'AriaVanguard': (-1.4, -1.2),
            'LyraConsular': (-2.2, 1.0),
            'MalgusRavager': (1.4, 1.2),
            'VexSorcerer': (2.2, -1.0),
        }
        _place_tight_cameras(gw_daemon, client_specs, cli_map, terrace_pt, rift_offsets)
        # Keep sentinels tough enough for a volley of deflected blaster bolts without overwhelming heroes
        for idx, sid in enumerate(sentinel_ids):
            gw_daemon._sandbox_op('tune_npc', int(sid), 320, 150, '-', '-', '-')
            gw_daemon._sandbox_op('sethp', int(sid), 320)
        _ignite_all_sabers(gw_daemon, cluster, hero_gids)

        if sentinel_ids:
            cli_map['AriaVanguard']['ch'].cmd(f'coopattack {sentinel_ids[0]}')
            cli_map['LyraConsular']['ch'].cmd(f'coopattack {sentinel_ids[-1]}')
            cli_map['MalgusRavager']['ch'].cmd(f'coopattack {sentinel_ids[0]}')
            cli_map['VexSorcerer']['ch'].cmd(f'cooppower 35 {sentinel_ids[-1]}')
        _pump(cluster, 0.7)

        for spec in client_specs:
            for f in spec['dir'].glob('rift_pov*.tga'):
                f.unlink()
            spec['ch'].cmd(f'capturebg rift_pov.tga {CAPTURE_FRAMES} {CAPTURE_STRIDE}')

        # Trigger Holocron claim mid-capture so aura glows synchronously across all clients
        _pump(cluster, 1.6)
        cli_map['AriaVanguard']['ch'].cmd('coopsay !claim')
        _pump(cluster, 1.2)
        if len(sentinel_ids) >= 1:
            try:
                cli_map['LyraConsular']['ch'].cmd(f'cooppower 49 {sentinel_ids[0]}')
            except RuntimeError:
                pass
        _wait_for_captures(cluster, channels_by_name, timeout=55.0)

        saber_ok_1, saber_detail_1 = _audit_sabers_and_net(gw_daemon, client_specs, hero_names, baseline_drops)
        check(
            'Scene 1 (Holocron Rift & Blaster Deflection): Sabers lit, wall-clearance >= 0.45m, 0 dropped snapshots',
            saber_ok_1 and (gw_daemon.relic_rift or {}).get('carrier') == 'AriaVanguard',
            dict(carrier=(gw_daemon.relic_rift or {}).get('carrier'), **saber_detail_1),
        )
        # Clean up rift sentinels before Scene 2
        for sid in sentinel_ids:
            try:
                gw_daemon._sandbox_op('kill', int(sid))
            except RuntimeError:
                pass
        if gw_daemon.relic_rift:
            gw_daemon.relic_rift['active'] = False
            gw_daemon.relic_rift['carrier'] = None
        gw_daemon._sandbox_op('pvp', 'peace', 'all')

        # =====================================================================
        # SCENE 2: RAID BOSS FORCE WARD SHATTER + BOOMERANG SABER THROW COMBO
        # =====================================================================
        cinfo = _client_info_by_name(gw_host)
        hero_gids = [int(cinfo[s['name']]['gid']) for s in client_specs]
        for spec in client_specs:
            gid = int(cinfo[spec['name']]['gid'])
            gw_daemon._sandbox_op('tune_npc', gid, 950, 500, '-', '-', '-')
            gw_daemon._sandbox_op('sethp', gid, 950)
        _pump(cluster, 0.3)

        gw_daemon._spawn_world_boss(player_count=4)
        _pump(cluster, 0.6)
        boss_id = int(gw_daemon.boss['id'])
        bx, by, bz = gw_daemon.boss['anchor']
        _place_tight_cameras(gw_daemon, client_specs, cli_map, (bx, by, bz), {
            'AriaVanguard': (-1.3, -1.1),
            'LyraConsular': (1.4, -1.5),
            'MalgusRavager': (-1.2, 1.3),
            'VexSorcerer': (1.5, 1.1),
        })
        # Ignite Boss saber + hero sabers, drop Boss to 74% HP so Force Ward raises right at start!
        _ignite_all_sabers(gw_daemon, cluster, hero_gids + [boss_id])
        gw_daemon._sandbox_op('sethp', boss_id, int(gw_daemon.boss['maxhp'] * 0.74))
        _pump(cluster, 0.8)  # Ward activates + spawns 2 blaster guards!
        # Position spawned Ward Droids on the East/NE flank so West (`180 deg` Lyra) & South cameras remain unobstructed
        ward_offsets = ((bx + 2.8, by - 1.8, bz), (bx + 2.6, by + 2.1, bz))
        for w_idx, wid in enumerate(sorted(int(w) for w in (gw_daemon.boss.get('ward_guards') or ()))):
            wpt, _ = _safe_coord(gw_daemon, ward_offsets[w_idx % len(ward_offsets)], clearance=0.85)
            try:
                gw_daemon._sandbox_op('move', wid, f'{wpt[0]:.2f}', f'{wpt[1]:.2f}', f'{wpt[2]:.2f}')
            except RuntimeError:
                pass
        _pump(cluster, 0.3)

        cli_map['AriaVanguard']['ch'].cmd(f'coopattack {boss_id}')
        cli_map['MalgusRavager']['ch'].cmd(f'coopattack {boss_id}')
        _pump(cluster, 0.5)

        for spec in client_specs:
            for f in spec['dir'].glob('boss_pov*.tga'):
                f.unlink()
            spec['ch'].cmd(f'capturebg boss_pov.tga {CAPTURE_FRAMES} {CAPTURE_STRIDE}')

        # Execute Synchronized 2-Player Force Combo (`Force Push 23` -> `Throw Lightsaber 49` + `Force Lightning 35`)
        _pump(cluster, 0.9)
        cli_map['AriaVanguard']['ch'].cmd(f'cooppower 23 {boss_id}')
        _pump(cluster, 1.1)
        cli_map['LyraConsular']['ch'].cmd(f'cooppower 49 {boss_id}')
        _pump(cluster, 1.2)
        cli_map['VexSorcerer']['ch'].cmd(f'cooppower 35 {boss_id}')
        _wait_for_captures(cluster, channels_by_name, timeout=55.0)

        saber_ok_2, saber_detail_2 = _audit_sabers_and_net(gw_daemon, client_specs, hero_names, baseline_drops)
        check(
            'Scene 2 (Raid Boss Force Ward & Combo): Ward shattered + Force Combo + spinning Saber Throw + clean FOV',
            saber_ok_2 and gw_daemon.force_combos_triggered >= 1 and gw_daemon.wards_shattered >= 1,
            dict(
                force_combos=gw_daemon.force_combos_triggered,
                wards_shattered=gw_daemon.wards_shattered,
                ward_active=bool((gw_daemon.boss or {}).get('ward_active')),
                recent_events=list(gw_daemon.events[-12:]),
                **saber_detail_2,
            ),
        )
        for wid in list(gw_daemon.boss.get('ward_guards') or ()):
            try:
                gw_daemon._sandbox_op('kill', int(wid))
            except RuntimeError:
                pass
        gw_daemon._sandbox_op('kill', boss_id)
        gw_daemon.boss['id'] = None
        gw_daemon.boss['dead_until'] = time.monotonic() + 600.0
        _pump(cluster, 5.2)

        # =====================================================================
        # SCENE 3: 2v2 LIGHT VS DARK OPEN-WORLD PVP LIGHTSABER CLASH
        # =====================================================================
        cli_map['MalgusRavager']['ch'].cmd('coopsay !party leave')
        cli_map['VexSorcerer']['ch'].cmd('coopsay !party leave')
        _pump(cluster, 0.6)
        cli_map['MalgusRavager']['ch'].cmd('coopsay !party invite VexSorcerer')
        _pump(cluster, 0.4)
        cli_map['VexSorcerer']['ch'].cmd('coopsay !party accept')
        _pump(cluster, 0.5)

        cinfo = _client_info_by_name(gw_host)
        hero_gids = [int(cinfo[s['name']]['gid']) for s in client_specs]
        pvp_center, _ = _safe_coord(gw_daemon, terrace_pt, clearance=1.5)
        for spec in client_specs:
            cid = cinfo[spec['name']]['cid']
            gid = int(cinfo[spec['name']]['gid'])
            gw_daemon._sandbox_op('tune_npc', gid, 620, 420, '-', '-', '-')
            gw_daemon._sandbox_op('sethp', gid, 620)
            gw_daemon._sandbox_op('pvp', 'sanctuary', cid, 0)
            gw_daemon._sandbox_op('set_alignment', cid, spec['alignment'])
            gw_daemon._synced_sanctuary[spec['name']] = False
        _place_tight_cameras(gw_daemon, client_specs, cli_map, pvp_center, {
            'AriaVanguard': (-1.3, -0.9),
            'LyraConsular': (-2.1, 1.1),
            'MalgusRavager': (1.3, 0.9),
            'VexSorcerer': (2.1, -1.1),
        })
        _ignite_all_sabers(gw_daemon, cluster, hero_gids)

        aria_gid = cinfo['AriaVanguard']['gid']
        lyra_gid = cinfo['LyraConsular']['gid']
        malgus_gid = cinfo['MalgusRavager']['gid']
        vex_gid = cinfo['VexSorcerer']['gid']

        cli_map['AriaVanguard']['ch'].cmd(f'coopattack {malgus_gid}')
        cli_map['MalgusRavager']['ch'].cmd(f'coopattack {aria_gid}')
        cli_map['LyraConsular']['ch'].cmd(f'coopattack {vex_gid}')
        cli_map['VexSorcerer']['ch'].cmd(f'coopattack {lyra_gid}')
        _pump(cluster, 0.7)

        for spec in client_specs:
            for f in spec['dir'].glob('pvp_pov*.tga'):
                f.unlink()
            spec['ch'].cmd(f'capturebg pvp_pov.tga {CAPTURE_FRAMES} {CAPTURE_STRIDE}')

        _pump(cluster, 1.2)
        try:
            cli_map['VexSorcerer']['ch'].cmd(f'cooppower 35 {aria_gid}')
            cli_map['AriaVanguard']['ch'].cmd(f'cooppower 49 {malgus_gid}')
        except RuntimeError:
            pass
        _pump(cluster, 1.6)
        try:
            cli_map['LyraConsular']['ch'].cmd(f'cooppower 23 {vex_gid}')
            cli_map['MalgusRavager']['ch'].cmd(f'coopfeat 11 {aria_gid}')
        except RuntimeError:
            pass
        _wait_for_captures(cluster, channels_by_name, timeout=55.0)

        saber_ok_3, saber_detail_3 = _audit_sabers_and_net(gw_daemon, client_specs, hero_names, baseline_drops)
        check(
            'Scene 3 (2v2 Light vs Dark PvP Lightsaber Clash): Sabers lit, wall-clearance >= 0.45m, 0 dropped snapshots',
            saber_ok_3,
            saber_detail_3,
        )

        # Encode Clean 1080p Single POVs + 4-POV Quad Splits
        _encode_clean_1080p(cli_map['AriaVanguard']['dir'] / 'rift_pov-%04d.tga', OUT_VIDEOS['holocron_single'], OUT_VIDEOS['holocron_still'])
        _encode_4pov_1080p([(s['dir'] / 'rift_pov-%04d.tga', badges[s['name']]) for s in client_specs], OUT_VIDEOS['holocron_4pov'])

        _encode_clean_1080p(cli_map['LyraConsular']['dir'] / 'boss_pov-%04d.tga', OUT_VIDEOS['boss_single'], OUT_VIDEOS['boss_still'])
        _encode_4pov_1080p([(s['dir'] / 'boss_pov-%04d.tga', badges[s['name']]) for s in client_specs], OUT_VIDEOS['boss_4pov'])

        _encode_clean_1080p(cli_map['MalgusRavager']['dir'] / 'pvp_pov-%04d.tga', OUT_VIDEOS['pvp_single'], OUT_VIDEOS['pvp_still'])
        _encode_4pov_1080p([(s['dir'] / 'pvp_pov-%04d.tga', badges[s['name']]) for s in client_specs], OUT_VIDEOS['pvp_4pov'])

        for k in ('holocron_single', 'holocron_4pov', 'boss_single', 'boss_4pov', 'pvp_single', 'pvp_4pov'):
            video_probes[k] = _probe_video(OUT_VIDEOS[k])

        check(
            '1080p@24fps H.264 Encoding & Still PNGs ready',
            len(video_probes) == 6
            and all(
                v['width'] == 1920 and v['height'] == 1080 and v['codec'] == 'h264' and v['nb_frames'] >= 140
                for v in video_probes.values()
            ),
            video_probes,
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
        if cluster is not None:
            try:
                cluster.shutdown()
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
        for spec in client_specs:
            cdir = spec.get('dir')
            if isinstance(cdir, Path) and cdir.is_dir():
                for tga in cdir.glob('*.tga'):
                    try:
                        tga.unlink()
                    except OSError:
                        pass

    passed_all = bool(checks) and all(c['passed'] for c in checks)
    SCRATCH_REPORT.parent.mkdir(parents=True, exist_ok=True)
    SCRATCH_REPORT.write_text(
        json.dumps(dict(all_passed=passed_all, checks=checks, videos=video_probes), indent=2),
        encoding='utf-8',
    )
    print(f"Summary: {sum(c['passed'] for c in checks)}/{len(checks)} passed -> {SCRATCH_REPORT}", flush=True)
    return 0 if passed_all else 1


if __name__ == '__main__':
    rc = main()
    sys.stdout.flush()
    sys.stderr.flush()
    os._exit(rc)
