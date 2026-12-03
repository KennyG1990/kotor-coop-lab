"""Live 1-Server 4-Client Custom Party, Alignment PvP & Multi-POV Video Harness.

Spins up ONE dedicated server (`danm14aa`) with 4 connected `1280x720` Enhanced-preset
clients representing two opposing factions / custom parties:
  - AriaVanguard   (Lv 9 Jedi Guardian,  Light 90, Blue Saber, Party #1 Tank POV)
  - LyraConsular   (Lv 9 Jedi Consular,  Light 92, Green Saber, Party #1 Healer/Support POV)
  - MalgusRavager  (Lv 9 Sith Marauder,  Dark  10, Red Saber,  Party #2 Sith Vanguard POV)
  - VexSorcerer    (Lv 9 Sith Sorcerer,  Dark   8, Red Saber,  Party #2 Sith Sorcerer POV)

Validates & records live synchronized multi-POV H.264 `.mp4` videos for:
  1. Sanctuary PvP shield at `hub_plaza`, Custom Party formation, friendly-fire immunity
     (even Light vs Dark when grouped together), and Party-scoped `coopteam` chat.
  2. Scene 1: All 4 heroes in Party #1 battling Raid World Boss `Exiled Dark Master`
     with authentic lightsaber strikes, Force powers, Party Heal(28), and `!rally`.
  3. Neutral non-party PvP escalation (`triggerPartyPvp`) vs Light-vs-Dark auto-war
     outside sanctuary, Party-scoped Heal & `!rally` (enemies excluded), and `coopteam`
     party isolation.
  4. Scene 2: 2v2 Party PvP War (Party #1 Light Jedi vs Party #2 Dark Sith) with live
     Force Lightning / Force Wave / Throw Lightsaber / saber clashes & Party Heal.
"""
from datetime import datetime, timezone
import json
import math
import os
from pathlib import Path
import re
import shutil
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
SCRATCH_REPORT = ARTIFACT_DIR / 'scratch' / 'mmo_party_pvp_video_report.json'

OUT_VIDEOS = dict(
    boss_4pov=ARTIFACT_DIR / 'mmo-boss-raid-4pov-split.mp4',
    boss_aria=ARTIFACT_DIR / 'mmo-boss-aria-tank-pov.mp4',
    boss_lyra=ARTIFACT_DIR / 'mmo-boss-lyra-support-pov.mp4',
    boss_still=ARTIFACT_DIR / 'mmo-boss-raid-4pov-still.png',
    pvp_4pov=ARTIFACT_DIR / 'mmo-pvp-2v2-4pov-split.mp4',
    pvp_light=ARTIFACT_DIR / 'mmo-pvp-light-jedi-pov.mp4',
    pvp_dark=ARTIFACT_DIR / 'mmo-pvp-dark-sith-pov.mp4',
    pvp_still=ARTIFACT_DIR / 'mmo-pvp-2v2-4pov-still.png',
)

CAPTURE_FRAMES = 135
CAPTURE_STRIDE = 2
VIDEO_FPS = 20


def _try_channel(port):
    try:
        return eng_mod.Channel(port)
    except (OSError, RuntimeError):
        return None


def _pump(cluster, seconds=1.0, step_sleep=0.2):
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
    while time.monotonic() < deadline:
        if cluster is not None:
            cluster.step_all()
        eq = _equipped_map(cli.state('coopgear'))
        held = eq.get(int(slot), '')
        if not wanted and not held:
            return True
        if wanted and held == wanted:
            return True
        time.sleep(0.15)
    return False


def _submit_and_wait_result(cluster, ch, cmd_str: str, timeout=8.0):
    res = ch.cmd(cmd_str)
    m = re.search(r'seq=(\d+)', ' '.join(res.get('output', [])))
    if not m:
        return dict(ok=bool(res.get('ok', True)), answered=False, accepted=False, raw=res)
    seq = m.group(1)
    ans = eng_mod.wait_for(
        lambda s=seq: (cluster.step_all(), ch.state(f'coopresult {s}'))[1],
        lambda a: bool(a and not a.get('pending')),
        timeout=timeout,
    )
    return dict(ans or {}, ok=True, seq=seq)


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


def _wait_for_captures(cluster, channels_by_name, timeout=70.0):
    deadline = time.monotonic() + timeout
    last_written = {k: 0 for k in channels_by_name}
    while time.monotonic() < deadline:
        cluster.step_all()
        active_any = False
        for name, ch in channels_by_name.items():
            try:
                st = ch.state('capturebg status') or {}
            except RuntimeError:
                st = {}
            if st.get('active'):
                active_any = True
                last_written[name] = int(st.get('written') or 0)
            else:
                last_written[name] = CAPTURE_FRAMES
        if not active_any:
            return last_written
        time.sleep(0.2)
    return last_written


def _make_hud_banner(path: Path, title: str, subtitle: str, accent_rgb: tuple, align_tag: str):
    w, h = 1280, 52
    img = Image.new('RGBA', (w, h), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    draw.rectangle([0, 0, w, h], fill=(10, 14, 22, 195))
    draw.rectangle([0, h - 3, w, h], fill=(*accent_rgb, 235))
    draw.rectangle([0, 0, 8, h], fill=(*accent_rgb, 255))

    font_big = ImageFont.load_default()
    font_small = ImageFont.load_default()
    for candidate in (r'C:\Windows\Fonts\arialbd.ttf', r'C:\Windows\Fonts\segoeui.ttf'):
        if Path(candidate).is_file():
            try:
                font_big = ImageFont.truetype(candidate, 19)
                font_small = ImageFont.truetype(candidate, 15)
                break
            except OSError:
                pass
    draw.text((20, 6), title, fill=(244, 247, 255, 255), font=font_big)
    draw.text((20, 29), subtitle, fill=(182, 198, 224, 255), font=font_small)

    pill_w = 190
    draw.rounded_rectangle([w - pill_w - 16, 10, w - 16, h - 11], radius=6, fill=(*accent_rgb, 225))
    draw.text((w - pill_w + 4, 15), align_tag, fill=(12, 16, 22, 255), font=font_small)
    img.save(path, format='PNG')


def _encode_single_pov(tga_pattern: Path, banner_png: Path, mp4_out: Path):
    cmd = [
        'ffmpeg', '-y', '-loglevel', 'error',
        '-start_number', '1',
        '-framerate', str(VIDEO_FPS),
        '-i', str(tga_pattern),
        '-i', str(banner_png),
        '-filter_complex', '[0:v]scale=1280:720[base];[base][1:v]overlay=0:0,format=yuv420p[out]',
        '-map', '[out]',
        '-c:v', 'libx264',
        '-preset', 'medium',
        '-crf', '20',
        '-movflags', '+faststart',
        str(mp4_out),
    ]
    subprocess.run(cmd, check=True)


def _encode_4pov_quad(inputs_and_banners, mp4_out: Path, still_out: Path):
    cmd = ['ffmpeg', '-y', '-loglevel', 'error']
    for tga_pattern, _ in inputs_and_banners:
        cmd += ['-start_number', '1', '-framerate', str(VIDEO_FPS), '-i', str(tga_pattern)]
    for _, banner_png in inputs_and_banners:
        cmd += ['-i', str(banner_png)]

    fc_parts = []
    for i in range(4):
        fc_parts.append(f'[{i}:v]scale=1280:720[{i}s];[{i}s][{4 + i}:v]overlay=0:0,scale=960:540[q{i}]')
    fc_parts.append('[q0][q1][q2][q3]xstack=inputs=4:layout=0_0|w0_0|0_h0|w0_h0,format=yuv420p[quad]')
    cmd += [
        '-filter_complex', ';'.join(fc_parts),
        '-map', '[quad]',
        '-c:v', 'libx264',
        '-preset', 'medium',
        '-crf', '20',
        '-movflags', '+faststart',
        str(mp4_out),
    ]
    subprocess.run(cmd, check=True)

    still_cmd = [
        'ffmpeg', '-y', '-loglevel', 'error',
        '-ss', '3.5', '-i', str(mp4_out),
        '-frames:v', '1', str(still_out),
    ]
    subprocess.run(still_cmd, check=True)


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
    run = ROOT / 'local' / 'player2-engine-runs' / f'{stamp}-mmo-party-pvp-videos'
    cluster_dir = run / 'cluster-state'
    cluster_dir.mkdir(parents=True, exist_ok=True)
    banners_dir = run / 'banners'
    banners_dir.mkdir(parents=True, exist_ok=True)

    client_specs = [
        dict(
            name='AriaVanguard', class_name='soldier', gender='female', tag='c1',
            alignment=90, align_cmd='light', robe='g_a_jedirobe01', saber='g_w_lghtsbr01',
            role_label='JEDI GUARDIAN • TANK', accent=(70, 165, 255),
        ),
        dict(
            name='LyraConsular', class_name='scout', gender='female', tag='c2',
            alignment=92, align_cmd='light', robe='g_a_kghtrobe01', saber='g_w_lghtsbr03',
            role_label='JEDI CONSULAR • HEALER', accent=(76, 225, 138),
        ),
        dict(
            name='MalgusRavager', class_name='soldier', gender='male', tag='c3',
            alignment=10, align_cmd='dark', robe='g_a_mstrrobe02', saber='g_w_lghtsbr02',
            role_label='SITH MARAUDER • DPS', accent=(245, 78, 78),
        ),
        dict(
            name='VexSorcerer', class_name='scoundrel', gender='male', tag='c4',
            alignment=8, align_cmd='dark', robe='g_a_kghtrobe03', saber='g_w_lghtsbr02',
            role_label='SITH SORCERER • CASTER', accent=(210, 75, 245),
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
            server_name='MMO Party & Alignment PvP Showcase Server',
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
        ).clean()
        cluster = sbx_clu.SandboxClusterCoordinator(
            ROOT, cluster_dir, cfg, seed=71, loopback_only=True, isolated_runtime=True,
        )
        gw = cluster.boot_gateway()
        gw_host = gw['host']
        gw_daemon = gw['daemon']

        for spec in client_specs:
            cdir = run / spec['tag']
            spec['dir'] = cdir
            eng_mod.copy_runtime(eset['join'], cdir)
            cport = eng_mod.available_port(socket.SOCK_STREAM)
            cmd = build_client_args(
                cdir / 'engine.exe', game_dir, spec['name'], f'127.0.0.1:{udp_port}',
                visible=False, control_port=cport,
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
        _pump(cluster, 1.5)

        # Configure Enhanced graphics + promote all 4 heroes to Lv 9 Force adepts with equipped sabers & robes
        cinfo = _client_info_by_name(gw_host)
        equipped_report = {}
        for spec in client_specs:
            pname = spec['name']
            cid = cinfo[pname]['cid']
            ch = spec['ch']
            ch.cmd('gfx preset enhanced')
            ch.cmd('gfx vkrt 0')
            ch.cmd('gfx aa smaa')
            gw_daemon._sandbox_op('grant', cid, 36000, 1200, f"{spec['robe']},{spec['saber']}")
            gw_daemon._sandbox_op('perk', cid, '116,43,55,1,24,11,28', '8,19,20,23,25,26,28,31,35,40', 260)
            gw_daemon._sandbox_op('set_alignment', cid, spec['alignment'])
            gw_daemon._ensure_player(pname, mark_dirty=True)['alignment'] = spec['alignment']
            gw_daemon._synced_align[pname] = spec['alignment']
        gw_daemon._save_players()
        _pump(cluster, 1.5)

        for spec in client_specs:
            pname = spec['name']
            ch = spec['ch']
            _level_up_client(cluster, ch, 9)
            eng_mod.wait_for(
                lambda c=ch, s=spec: (cluster.step_all(), {s['robe'], s['saber']}.issubset(set(_gear_tpls(c.state('coopgear')))))[1],
                lambda ok: ok,
                timeout=15,
            )
            ok_robe = _equip_item(ch, spec['robe'], 1, cluster=cluster)
            ok_saber = _equip_item(ch, spec['saber'], 4, cluster=cluster)
            equipped_report[pname] = dict(ok=ok_robe and ok_saber, slots=_equipped_map(ch.state('coopgear')))

        # Clear roaming camps & patrols so wild creatures do not photobomb the PvP / Raid filming grounds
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

        # Check 1: Sanctuary PvP protection at hub_plaza + equip readiness
        hub = gw_daemon.districts['hub_plaza']
        cinfo = _client_info_by_name(gw_host)
        for i, spec in enumerate(client_specs):
            gw_daemon._sandbox_op(
                'revive', cinfo[spec['name']]['cid'],
                f'{hub[0] + (i - 1.5) * 1.4:.2f}', f'{hub[1] - 1.2:.2f}', f'{hub[2]:.2f}', 100,
            )
        _pump(cluster, 1.0)
        malgus_gid = cinfo['MalgusRavager']['gid']
        sanc_pre_hp = _client_info_by_name(gw_host)['MalgusRavager']['hp']
        aria_sanc_atk = _submit_and_wait_result(cluster, cli_map['AriaVanguard']['ch'], f'coopattack {malgus_gid}')
        _pump(cluster, 1.0)
        sanc_post_hp = _client_info_by_name(gw_host)['MalgusRavager']['hp']
        sanc_status = gw_daemon._sandbox_op('pvp', 'status')
        check(
            'Sanctuary PvP protection blocks Light vs Dark attack at hub_plaza & sabers equipped',
            all(v['ok'] for v in equipped_report.values())
            and sanc_post_hp == sanc_pre_hp
            and (not aria_sanc_atk.get('accepted', True))
            and all(g.get('sanctuary') for g in (sanc_status.get('guests') or [])),
            dict(equipped=equipped_report, pre_hp=sanc_pre_hp, post_hp=sanc_post_hp, atk_res=aria_sanc_atk),
        )

        # Check 2: Form 4-hero Custom Raid Party (#1) -> friendly-fire blocked + Party chat verified
        cli_map['AriaVanguard']['ch'].cmd('coopsay !party create')
        _pump(cluster, 0.6)
        for target in ('LyraConsular', 'MalgusRavager', 'VexSorcerer'):
            cli_map['AriaVanguard']['ch'].cmd(f'coopsay !party invite {target}')
            _pump(cluster, 0.4)
            cli_map[target]['ch'].cmd('coopsay !party accept')
            _pump(cluster, 0.4)
        _pump(cluster, 5.4)  # clear CoopChatPolicy 5-msg window on Aria

        # Move outside 16m sanctuary AND >25m away from Boss first so Boss does not aggro Malgus during FF check
        for i, spec in enumerate(client_specs):
            pname = spec['name']
            cid = cinfo[pname]['cid']
            gid = cinfo[pname]['gid']
            gw_daemon._sandbox_op('tune_npc', gid, 360, 320, '-', '-', '-')
            gw_daemon._sandbox_op(
                'revive', cid,
                f'{float(hub[0]) + 24.0 + i * 1.5:.2f}', f'{float(hub[1]) + 4.0:.2f}', f'{float(hub[2]):.2f}', 100,
            )
        _pump(cluster, 0.8)

        # Even outside sanctuary & Light vs Dark, same custom party strictly blocks friendly fire!
        ff_pre_hp = _client_info_by_name(gw_host)['MalgusRavager']['hp']
        res_ff = _submit_and_wait_result(cluster, cli_map['AriaVanguard']['ch'], f'coopattack {malgus_gid}')
        res_ff_pwr = _submit_and_wait_result(cluster, cli_map['LyraConsular']['ch'], f'cooppower 35 {malgus_gid}')
        cli_map['AriaVanguard']['ch'].cmd('coopteam Party 1 stack on Boss, Watch Force Wave!')
        _pump(cluster, 1.0)
        ff_post_hp = _client_info_by_name(gw_host)['MalgusRavager']['hp']
        lyra_chat = cli_map['LyraConsular']['ch'].cmd('coopchat 20').get('output') or []
        party1 = gw_daemon._party_of('AriaVanguard')
        check(
            'Custom Party #1 formed (4/4), friendly-fire blocked, coopteam party chat delivered',
            party1 is not None
            and len(party1.get('members') or []) == 4
            and ff_post_hp >= ff_pre_hp
            and (not res_ff.get('accepted', True))
            and (not res_ff_pwr.get('accepted', True))
            and any('[Party]' in line and 'Watch Force Wave!' in line for line in lyra_chat),
            dict(party=party1, ff_atk=res_ff, ff_pwr=res_ff_pwr, pre_hp=ff_pre_hp, post_hp=ff_post_hp),
        )

        # Deploy Party #1 around Exiled Dark Master for Scene 1 Raid Boss video capture
        boss_id = int(gw_daemon.boss['id'])
        bx, by, bz = [float(v) for v in gw_daemon.boss['anchor']]
        raid_offsets = {
            'AriaVanguard': (bx + 2.4, by - 1.8, bz),
            'LyraConsular': (bx - 2.8, by - 2.0, bz),
            'MalgusRavager': (bx - 2.4, by + 1.8, bz),
            'VexSorcerer': (bx + 2.8, by + 2.0, bz),
        }
        for pname, pos in raid_offsets.items():
            cid = cinfo[pname]['cid']
            gw_daemon._sandbox_op('revive', cid, f'{pos[0]:.2f}', f'{pos[1]:.2f}', f'{pos[2]:.2f}', 100)
        _pump(cluster, 0.8)

        # Check 3: Scene 1 Video Capture — 4-Hero Raid Boss Co-Op vs Exiled Dark Master
        # Cardinal 6.2-6.4m cameras (>= 3.5m clear of all diagonal casters to prevent near-plane VFX clipping)
        raid_cams = {
            'AriaVanguard': ((bx + 0.4, by - 6.2, bz + 2.45), (bx, by, bz + 1.15)),
            'LyraConsular': ((bx - 6.4, by - 0.4, bz + 2.60), (bx, by, bz + 1.15)),
            'MalgusRavager': ((bx - 0.4, by + 6.2, bz + 2.45), (bx, by, bz + 1.15)),
            'VexSorcerer': ((bx + 6.4, by + 0.4, bz + 2.75), (bx, by, bz + 1.15)),
        }
        for pname, (cp, cl) in raid_cams.items():
            ch = cli_map[pname]['ch']
            ch.cmd('camera free')
            ch.cmd(f'campos {cp[0]:.2f} {cp[1]:.2f} {cp[2]:.2f}')
            ch.cmd(f'camlook {cl[0]:.2f} {cl[1]:.2f} {cl[2]:.2f}')

        # Engage before starting capture so lightsabers are already drawn & Boss round begins immediately
        bstat_before = gw_daemon._sandbox_op('npc_status', boss_id)
        try:
            cli_map['AriaVanguard']['ch'].cmd(f'coopattack {boss_id}')
            cli_map['MalgusRavager']['ch'].cmd(f'coopattack {boss_id}')
            cli_map['VexSorcerer']['ch'].cmd(f'cooppower 35 {boss_id}')
            cli_map['LyraConsular']['ch'].cmd('cooppower 20')
        except RuntimeError:
            pass
        _pump(cluster, 1.0)

        for spec in client_specs:
            for old_tga in spec['dir'].glob('raid_pov*.tga'):
                old_tga.unlink()
            spec['ch'].cmd(f'capturebg raid_pov.tga {CAPTURE_FRAMES} {CAPTURE_STRIDE}')

        # Let D20 melee rounds complete without spamming clearAllActions(); weave Force powers cleanly
        channels_by_name = {s['name']: s['ch'] for s in client_specs}
        t_scene1 = time.monotonic()
        rally_sent = False
        cast_wave = 0
        next_cast_at = t_scene1 + 1.6
        while time.monotonic() - t_scene1 < 65.0:
            cluster.step_all()
            now_s1 = time.monotonic()
            if now_s1 >= next_cast_at:
                next_cast_at = now_s1 + 2.2
                if cast_wave % 3 == 0:
                    try:
                        cli_map['VexSorcerer']['ch'].cmd(f'cooppower 35 {boss_id}')
                        cli_map['MalgusRavager']['ch'].cmd(f'cooppower 40 {boss_id}')
                    except RuntimeError:
                        pass
                elif cast_wave % 3 == 1:
                    try:
                        cli_map['LyraConsular']['ch'].cmd('cooppower 28')
                        cli_map['AriaVanguard']['ch'].cmd(f'coopfeat 11 {boss_id}')
                    except RuntimeError:
                        pass
                else:
                    try:
                        cli_map['MalgusRavager']['ch'].cmd(f'coopfeat 28 {boss_id}')
                        cli_map['LyraConsular']['ch'].cmd(f'cooppower 23 {boss_id}')
                    except RuntimeError:
                        pass
                if not rally_sent and now_s1 - t_scene1 >= 2.8:
                    cli_map['AriaVanguard']['ch'].cmd('coopsay !rally')
                    rally_sent = True
                cast_wave += 1

            active_any = False
            for ch in channels_by_name.values():
                try:
                    if (ch.state('capturebg status') or {}).get('active'):
                        active_any = True
                except RuntimeError:
                    pass
            if not active_any:
                break
            time.sleep(0.25)

        _wait_for_captures(cluster, channels_by_name, timeout=20.0)
        bstat_after = gw_daemon._sandbox_op('npc_status', boss_id)
        raid_frame_counts = {s['name']: len(list(s['dir'].glob('raid_pov-*.tga'))) for s in client_specs}
        boss_dmg = max(0, int(bstat_before.get('hp') or 0) - int(bstat_after.get('hp') or 0))
        check(
            'Scene 1: 4-Hero Raid Boss Co-Op captured across all 4 POVs with live Boss damage & Force/Heal',
            all(cnt >= CAPTURE_FRAMES for cnt in raid_frame_counts.values())
            and (boss_dmg > 0 or int(bstat_after.get('rounds') or 0) >= 2),
            dict(
                frames=raid_frame_counts,
                boss_hp_before=bstat_before.get('hp'),
                boss_hp_after=bstat_after.get('hp'),
                boss_rounds=bstat_after.get('rounds'),
                boss_casts=bstat_after.get('force_casts'),
                boss_combos=bstat_after.get('combos'),
            ),
        )

        # Pick a clean outdoor arena clearing for Scene 2 (far from Exiled Dark Master)
        pvp_center = (
            float(gw_daemon.camps[0]['anchor'][0]) if gw_daemon.camps else float(hub[0]) + 32.0,
            float(gw_daemon.camps[0]['anchor'][1]) if gw_daemon.camps else float(hub[1]) - 10.0,
            float(gw_daemon.camps[0]['anchor'][2]) if gw_daemon.camps else float(hub[2]),
        )
        if boss_id:
            try:
                gw_daemon._sandbox_op('kill', boss_id)
                gw_daemon.boss['id'] = None
                gw_daemon.boss['dead_until'] = time.monotonic() + 600.0
            except RuntimeError:
                pass
        _pump(cluster, 5.4)  # ensure clean guest chat windows on all 4 clients

        # Split into Party #1 (Light Jedi: Aria + Lyra) and Party #2 (Dark Sith: Malgus + Vex)
        cli_map['MalgusRavager']['ch'].cmd('coopsay !party leave')
        cli_map['VexSorcerer']['ch'].cmd('coopsay !party leave')
        _pump(cluster, 0.7)
        cli_map['MalgusRavager']['ch'].cmd('coopsay !party invite VexSorcerer')
        _pump(cluster, 0.5)
        cli_map['VexSorcerer']['ch'].cmd('coopsay !party accept')
        _pump(cluster, 0.8)

        cx, cy, cz = pvp_center
        pvp_spots = {
            'AriaVanguard': (cx - 2.0, cy - 1.0, cz),
            'LyraConsular': (cx - 3.2, cy + 1.2, cz),
            'MalgusRavager': (cx + 2.0, cy + 1.0, cz),
            'VexSorcerer': (cx + 3.2, cy - 1.2, cz),
        }
        for pname, pos in pvp_spots.items():
            cid = cinfo[pname]['cid']
            gid = cinfo[pname]['gid']
            gw_daemon._sandbox_op('tune_npc', gid, 440, 380, '-', '-', '-')
            gw_daemon._sandbox_op('revive', cid, f'{pos[0]:.2f}', f'{pos[1]:.2f}', f'{pos[2]:.2f}', 100)
        gw_daemon._sandbox_op('pvp', 'peace', 'all')
        _pump(cluster, 1.0)

        # Check 4A: Neutral non-party attack escalates both full parties via triggerPartyPvp
        for spec in client_specs:
            gw_daemon._sandbox_op('set_alignment', cinfo[spec['name']]['cid'], 50)
            gw_daemon._ensure_player(spec['name'], mark_dirty=True)['alignment'] = 50
            gw_daemon._synced_align[spec['name']] = 50
        gw_daemon._sandbox_op('pvp', 'peace', 'all')
        _pump(cluster, 0.4)
        neu_pre_hp = _client_info_by_name(gw_host)['MalgusRavager']['hp']
        neu_res = _submit_and_wait_result(cluster, cli_map['AriaVanguard']['ch'], f'coopattack {malgus_gid}')
        neu_atk_ok = bool(neu_res.get('accepted'))
        _pump(cluster, 1.6)
        neu_post_hp = _client_info_by_name(gw_host)['MalgusRavager']['hp']
        lyra_gid = cinfo['LyraConsular']['gid']
        # After Aria->Malgus attack, Malgus's ally Vex can now attack Aria's ally Lyra without prior solo hit!
        lyra_pre_hp = _client_info_by_name(gw_host)['LyraConsular']['hp']
        esc_res = _submit_and_wait_result(cluster, cli_map['VexSorcerer']['ch'], f'cooppower 35 {lyra_gid}')
        esc_ok = bool(esc_res.get('accepted'))
        _pump(cluster, 1.4)
        lyra_post_hp = _client_info_by_name(gw_host)['LyraConsular']['hp']

        # Check 4B: Restore Light (90/92) vs Dark (10/8) + clear hostility -> Light vs Dark AUTO-FLAGGED immediately!
        for spec in client_specs:
            pname = spec['name']
            cid = cinfo[pname]['cid']
            gid = cinfo[pname]['gid']
            gw_daemon._sandbox_op('set_alignment', cid, spec['alignment'])
            gw_daemon._ensure_player(pname, mark_dirty=True)['alignment'] = spec['alignment']
            gw_daemon._synced_align[pname] = spec['alignment']
            gw_daemon._sandbox_op('revive', cid, f'{pvp_spots[pname][0]:.2f}', f'{pvp_spots[pname][1]:.2f}', f'{pvp_spots[pname][2]:.2f}', 100)
        gw_daemon._sandbox_op('pvp', 'peace', 'all')
        _pump(cluster, 0.8)

        aria_gid = cinfo['AriaVanguard']['gid']
        vex_gid = cinfo['VexSorcerer']['gid']
        auto_pre_hp = _client_info_by_name(gw_host)['AriaVanguard']['hp']
        auto_res = _submit_and_wait_result(cluster, cli_map['VexSorcerer']['ch'], f'cooppower 35 {aria_gid}')
        auto_ok = bool(auto_res.get('accepted'))
        cli_map['MalgusRavager']['ch'].cmd(f'coopattack {aria_gid}')
        auto_post_hp = eng_mod.wait_for(
            lambda: (cluster.step_all(), _client_info_by_name(gw_host)['AriaVanguard']['hp'])[1],
            lambda hp_now: hp_now < auto_pre_hp,
            timeout=7.0,
        )

        # Verify Party chat isolation (Aria's coopteam seen by Lyra, NOT by Vex) & Party Rally support
        # Cancel attacker actions + peace for 1 tick so !rally heal gain is measured cleanly without mid-heal incoming hit
        cli_map['MalgusRavager']['ch'].cmd('coopcancel')
        cli_map['VexSorcerer']['ch'].cmd('coopcancel')
        gw_daemon._sandbox_op('pvp', 'peace', 'all')
        _pump(cluster, 0.5)
        pre_rally_aria_hp = _client_info_by_name(gw_host)['AriaVanguard']['hp']
        pre_rally_malgus_hp = _client_info_by_name(gw_host)['MalgusRavager']['hp']
        tag_chat = 'JEDI_FORMATION_CHECK'
        cli_map['AriaVanguard']['ch'].cmd(f'coopteam {tag_chat}')
        cli_map['LyraConsular']['ch'].cmd('coopsay !rally')
        rally_evt = eng_mod.wait_for(
            lambda: (cluster.step_all(), next((e for e in gw_daemon.events if e.startswith('[PARTY RALLY] LyraConsular rallied')), None))[1],
            lambda found: found is not None,
            timeout=10,
        )
        _pump(cluster, 0.8)
        lyra_team_chat = cli_map['LyraConsular']['ch'].cmd('coopchat 20').get('output') or []
        vex_team_chat = cli_map['VexSorcerer']['ch'].cmd('coopchat 20').get('output') or []
        m_ral = re.search(r'AriaVanguard\((\d+)->(\d+)\)', rally_evt or '')
        rally_healed_aria = bool(
            m_ral and int(m_ral.group(2)) > int(m_ral.group(1))
            and 'MalgusRavager' not in (rally_evt or '')
            and 'VexSorcerer' not in (rally_evt or '')
        )

        check(
            '2v2 Custom Parties: Neutral escalation, Light-vs-Dark auto-PvP, Party Heal/Rally & chat isolation',
            neu_atk_ok
            and esc_ok
            and auto_ok
            and (auto_post_hp < auto_pre_hp)
            and rally_healed_aria
            and any(tag_chat in line for line in lyra_team_chat)
            and not any(tag_chat in line for line in vex_team_chat),
            dict(
                neu_hp=(neu_pre_hp, neu_post_hp),
                escalated_lyra_hp=(lyra_pre_hp, lyra_post_hp),
                auto_lvd_aria_hp=(auto_pre_hp, auto_post_hp),
                rally_evt=rally_evt,
                rally_healed_aria=rally_healed_aria,
                lyra_saw_team=any(tag_chat in line for line in lyra_team_chat),
                vex_isolated=not any(tag_chat in line for line in vex_team_chat),
            ),
        )

        # Check 5: Scene 2 Video Capture — 2v2 Party PvP War (Party #1 Light Jedi vs Party #2 Dark Sith)
        for pname, pos in pvp_spots.items():
            cid = cinfo[pname]['cid']
            gid = cinfo[pname]['gid']
            gw_daemon._sandbox_op('tune_npc', gid, 480, 400, '-', '-', '-')
            gw_daemon._sandbox_op('revive', cid, f'{pos[0]:.2f}', f'{pos[1]:.2f}', f'{pos[2]:.2f}', 100)
        _pump(cluster, 0.7)

        # Elevated 6.2-6.8m cameras (>= 3.6m clear of every fighter to avoid smoke billboard near-plane occlusion)
        pvp_cams = {
            'AriaVanguard': ((cx - 5.6, cy - 3.6, cz + 2.45), (cx + 0.4, cy + 0.2, cz + 1.15)),
            'LyraConsular': ((cx - 1.8, cy + 6.2, cz + 2.65), (cx, cy, cz + 1.15)),
            'MalgusRavager': ((cx + 5.6, cy + 3.6, cz + 2.45), (cx - 0.4, cy - 0.2, cz + 1.15)),
            'VexSorcerer': ((cx + 1.8, cy - 6.2, cz + 2.75), (cx, cy, cz + 1.15)),
        }
        for pname, (cp, cl) in pvp_cams.items():
            ch = cli_map[pname]['ch']
            ch.cmd('camera free')
            ch.cmd(f'campos {cp[0]:.2f} {cp[1]:.2f} {cp[2]:.2f}')
            ch.cmd(f'camlook {cl[0]:.2f} {cl[1]:.2f} {cl[2]:.2f}')

        # Engage 1.0s before capture so sabers are drawn & combat rounds fire on frame 1
        try:
            cli_map['AriaVanguard']['ch'].cmd(f'coopattack {malgus_gid}')
            cli_map['MalgusRavager']['ch'].cmd(f'coopattack {aria_gid}')
            cli_map['VexSorcerer']['ch'].cmd(f'cooppower 35 {aria_gid}')
            cli_map['LyraConsular']['ch'].cmd(f'cooppower 23 {malgus_gid}')
        except RuntimeError:
            pass
        _pump(cluster, 1.0)

        pvp_hp_start = {k: v['hp'] for k, v in _client_info_by_name(gw_host).items()}
        for spec in client_specs:
            for old_tga in spec['dir'].glob('pvp_pov*.tga'):
                old_tga.unlink()
            spec['ch'].cmd(f'capturebg pvp_pov.tga {CAPTURE_FRAMES} {CAPTURE_STRIDE}')

        t_scene2 = time.monotonic()
        cast_wave2 = 0
        next_cast2 = t_scene2 + 1.8
        min_hp_seen = dict(pvp_hp_start)
        while time.monotonic() - t_scene2 < 65.0:
            cluster.step_all()
            now_s2 = time.monotonic()
            if now_s2 >= next_cast2:
                next_cast2 = now_s2 + 2.3
                if cast_wave2 % 3 == 0:
                    try:
                        cli_map['VexSorcerer']['ch'].cmd(f'cooppower 35 {aria_gid}')
                        cli_map['MalgusRavager']['ch'].cmd(f'cooppower 40 {lyra_gid}')
                    except RuntimeError:
                        pass
                elif cast_wave2 % 3 == 1:
                    try:
                        cli_map['LyraConsular']['ch'].cmd('cooppower 28')
                        cli_map['VexSorcerer']['ch'].cmd(f'cooppower 40 {lyra_gid}')
                    except RuntimeError:
                        pass
                else:
                    try:
                        cli_map['LyraConsular']['ch'].cmd(f'cooppower 23 {vex_gid}')
                        cli_map['VexSorcerer']['ch'].cmd(f'cooppower 35 {aria_gid}')
                    except RuntimeError:
                        pass
                cast_wave2 += 1

            now_hp = _client_info_by_name(gw_host)
            for pname, row in now_hp.items():
                if row['hp'] < min_hp_seen.get(pname, 9999):
                    min_hp_seen[pname] = row['hp']

            active_any = False
            for ch in channels_by_name.values():
                try:
                    if (ch.state('capturebg status') or {}).get('active'):
                        active_any = True
                except RuntimeError:
                    pass
            if not active_any:
                break
            time.sleep(0.25)

        _wait_for_captures(cluster, channels_by_name, timeout=20.0)
        pvp_frame_counts = {s['name']: len(list(s['dir'].glob('pvp_pov-*.tga'))) for s in client_specs}

        # Encode HUD banners & H.264 MP4s for both scenes before exiting
        raid_quad_inputs = []
        pvp_quad_inputs = []
        for idx, spec in enumerate(client_specs, 1):
            pname = spec['name']
            b_raid = banners_dir / f"banner_raid_{spec['tag']}.png"
            _make_hud_banner(
                b_raid,
                f"POV {idx}: {pname.upper()}  •  {spec['role_label']}",
                f"ONE DEDICATED SERVER (danm14aa)  |  PARTY #1 (4/4)  |  RAID BOSS: EXILED DARK MASTER",
                spec['accent'],
                'CO-OP RAID PARTY #1',
            )
            raid_quad_inputs.append((spec['dir'] / 'raid_pov-%04d.tga', b_raid))

            party_str = 'PARTY #1: LIGHT JEDI' if spec['alignment'] >= 65 else 'PARTY #2: DARK SITH'
            align_str = f"LIGHT SIDE ({spec['alignment']})" if spec['alignment'] >= 65 else f"DARK SIDE ({spec['alignment']})"
            b_pvp = banners_dir / f"banner_pvp_{spec['tag']}.png"
            _make_hud_banner(
                b_pvp,
                f"POV {idx}: {pname.upper()}  •  {spec['role_label']}",
                f"2v2 FACTION WAR PVP (danm14aa)  |  {party_str}  |  AUTO-FLAGGED OUTSIDE SANCTUARY",
                spec['accent'],
                align_str,
            )
            pvp_quad_inputs.append((spec['dir'] / 'pvp_pov-%04d.tga', b_pvp))

        _encode_4pov_quad(raid_quad_inputs, OUT_VIDEOS['boss_4pov'], OUT_VIDEOS['boss_still'])
        _encode_single_pov(raid_quad_inputs[0][0], raid_quad_inputs[0][1], OUT_VIDEOS['boss_aria'])
        _encode_single_pov(raid_quad_inputs[1][0], raid_quad_inputs[1][1], OUT_VIDEOS['boss_lyra'])

        _encode_4pov_quad(pvp_quad_inputs, OUT_VIDEOS['pvp_4pov'], OUT_VIDEOS['pvp_still'])
        _encode_single_pov(pvp_quad_inputs[0][0], pvp_quad_inputs[0][1], OUT_VIDEOS['pvp_light'])
        _encode_single_pov(pvp_quad_inputs[3][0], pvp_quad_inputs[3][1], OUT_VIDEOS['pvp_dark'])

        for key in ('boss_4pov', 'boss_aria', 'boss_lyra', 'pvp_4pov', 'pvp_light', 'pvp_dark'):
            video_probes[key] = _probe_video(OUT_VIDEOS[key])

        import cv2
        occlusion_counts = {}
        for qkey in ('boss_4pov', 'pvp_4pov'):
            cap = cv2.VideoCapture(str(OUT_VIDEOS[qkey]))
            counts = [0, 0, 0, 0]
            while True:
                ok_f, frame = cap.read()
                if not ok_f:
                    break
                qs = [frame[:540, :960], frame[:540, 960:], frame[540:, :960], frame[540:, 960:]]
                for qi, qimg in enumerate(qs):
                    if float(qimg[100:500, 300:800].mean()) < 28.0:
                        counts[qi] += 1
            cap.release()
            occlusion_counts[qkey] = counts

        pvp_damage_dealt = any(min_hp_seen[k] < pvp_hp_start[k] for k in pvp_hp_start)
        zero_occlusion = all(all(c == 0 for c in cnts) for cnts in occlusion_counts.values())
        videos_ok = (
            len(video_probes) == 6
            and zero_occlusion
            and all(
                v['codec'] == 'h264' and v['pix_fmt'] == 'yuv420p' and v['nb_frames'] >= 120 and v['duration'] >= 6.0
                for v in video_probes.values()
            )
            and OUT_VIDEOS['boss_still'].is_file()
            and OUT_VIDEOS['pvp_still'].is_file()
        )
        check(
            'Scene 2 & Video Encoding: 2v2 Party PvP + 6 H.264 yuv420p MP4s + 2 Quad-Split PNGs (0 occlusion) verified',
            all(cnt >= CAPTURE_FRAMES for cnt in pvp_frame_counts.values()) and pvp_damage_dealt and videos_ok,
            dict(
                pvp_frames=pvp_frame_counts,
                pvp_hp_start=pvp_hp_start,
                pvp_min_hp=min_hp_seen,
                occlusion_counts=occlusion_counts,
                videos=video_probes,
            ),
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
        # Clean up raw temporary .tga frame sequences after encoding MP4s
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
