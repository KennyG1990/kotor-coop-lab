"""CHAOS-1 Phase A Multi-Client Endurance, Concurrency Chaos & Visual Regression Soak.

Exercises up to 8 concurrent headless (`visible=False`) clients across multiple Null-RHI
Persistent Galaxy shards (`tar_m02aa`, `tat_m17aa`, `ebo_m12aa`) covering:
- `RACE-4` alien species appearances + HUD portrait OpenGL FBO capture
- `ARENA-1` Holodeck combat duel + `FORMS-1` form grant/set + `FORCE-1` Force Lightsabers
  + `PHYS-3` Force Repulse (zero reward leakage check)
- `REVIVE-1` downed co-op ally channeled revive under boss ground telegraph
- Multi-shard cross-zone warps and ENet kill -> duplicate-impostor reject -> `rejoinToken` reclaim
- Concurrent bank deposit/withdraw, shop buy/sell, and consumable crafting (`RACE-1`/`STRESS-1`)
- Post-warmup Null-RHI host RSS plateau (`< 15%`) and `LOAD-1` NDJSON telemetry checks

Explicitly excludes retired `MOUNT-1` swoop mounts and retired `F2`/`F3` form hotkeys.
"""
from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
import json
import math
import os
from pathlib import Path
import random
import shutil
import socket
import subprocess
import sys
import tempfile
import time

from PIL import Image, ImageDraw
import psutil

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
if str(ROOT / 'tools') not in sys.path:
    sys.path.insert(0, str(ROOT / 'tools'))

from kotor_player2 import (  # noqa: E402
    diagnostics as diag_mod,
    engine as eng_mod,
    games as games_mod,
    mmo_crafting as craft_mod,
    mmo_economy as econ_mod,
    sandbox_cluster as sbx_clu,
    sandbox_server as sbx_srv,
)
from kotor_player2.profile import ProfileStore  # noqa: E402
import mmo_combined_k1_k2_poc_harness as poc_h  # noqa: E402
import mmo_systematic_overhaul_harness as msys  # noqa: E402
import mmo_scale32_soak as scale32  # noqa: E402
from tools.sandbox_client import build_client_args  # noqa: E402


RSS_GROWTH_LIMIT_PCT = 15.0
RETIRED_FEATURES_FORBIDDEN = ('swoop_mount', 'toggle_mount', 'f2_form_hotkey', 'f3_form_hotkey')

CHAOS_ROSTER: tuple[dict, ...] = (
    dict(tag='c1', name='ChaosTwilek', class_name='soldier', gender='female', species='twilek', skin=0, head='twilek_f', render_fbo=True),
    dict(tag='c2', name='ChaosChiss', class_name='scout', gender='female', species='chiss', skin=0, head='pfha01', render_fbo=True),
    dict(tag='c3', name='ChaosZabrak', class_name='soldier', gender='male', species='zabrak', skin=1, head='p_baodurh', render_fbo=False),
    dict(tag='c4', name='ChaosCathar', class_name='scoundrel', gender='female', species='cathar', skin=0, head='p_juhanih', render_fbo=False),
    dict(tag='c5', name='ChaosDuros', class_name='scout', gender='male', species='duros', skin=0, head='-', render_fbo=False),
    dict(tag='c6', name='ChaosWookiee', class_name='soldier', gender='female', species='wookiee', skin=0, head='-', render_fbo=False),
    dict(tag='c7', name='ChaosHumanA', class_name='scoundrel', gender='male', species='human', skin=0, head='pmha01', render_fbo=False),
    dict(tag='c8', name='ChaosHumanB', class_name='scout', gender='female', species='human', skin=0, head='pfha01', render_fbo=False),
)


def plan_chaos_schedule(seed: int, target_clients: int) -> dict:
    """Build a deterministic Phase A chaos workload plan without any retired mount/hotkey actions."""
    count = max(2, min(len(CHAOS_ROSTER), int(target_clients)))
    rng = random.Random(int(seed))
    warp_targets = ['tat_m17aa', 'ebo_m12aa']
    rng.shuffle(warp_targets)
    roster = [dict(CHAOS_ROSTER[idx]) for idx in range(count)]
    return dict(
        seed=int(seed),
        client_count=count,
        roster=roster,
        warp_targets=warp_targets,
        holodeck_preset='sith_duelist',
        form_id=264,
        force_powers={'lightsabers': 309, 'repulse': 306},
        excluded_features=list(RETIRED_FEATURES_FORBIDDEN),
        economy_ops_per_worker=3,
        reconnect_targets=[r['name'] for r in roster[2:4]] or [roster[1]['name']],
    )


def evaluate_rss_plateau(samples: list[dict], *, key: str = 'gw_rss_mb', max_growth_pct: float = RSS_GROWTH_LIMIT_PCT) -> dict:
    """Measure post-warmup Null-RHI RSS drift across steady-state samples."""
    vals = [float(s.get(key) or 0.0) for s in samples if float(s.get(key) or 0.0) > 0.0]
    if len(vals) < 2:
        return dict(ok=True, count=len(vals), baseline_mb=(vals[0] if vals else 0.0), peak_mb=(vals[0] if vals else 0.0), growth_pct=0.0, limit_pct=max_growth_pct)
    warmup = max(0, min(len(vals) - 2, len(vals) // 4))
    window = vals[warmup:]
    base = window[0]
    peak = max(window)
    growth_pct = round(((peak - base) / max(1.0, base)) * 100.0, 2)
    return dict(
        ok=growth_pct < float(max_growth_pct),
        count=len(vals),
        warmup_index=warmup,
        baseline_mb=round(base, 2),
        peak_mb=round(peak, 2),
        growth_pct=growth_pct,
        limit_pct=float(max_growth_pct),
    )


def sanitize_chaos_report(obj):
    """Recursively scrub machine paths and sensitive tokens from a chaos report object."""
    if isinstance(obj, dict):
        return {k: sanitize_chaos_report(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [sanitize_chaos_report(v) for v in obj]
    if isinstance(obj, str):
        return diag_mod.scrub_sensitive_text(obj)
    return obj


def build_contact_sheet(frame_entries: list[tuple[str, Path]], out_path: Path) -> dict:
    """Compose up to 4 rendered FBO PNG frames into a labeled 2x2 verification contact sheet."""
    out_path = Path(out_path).resolve()
    out_path.parent.mkdir(parents=True, exist_ok=True)
    tile_w, tile_h = 640, 360
    label_h = 28
    cols = 2
    rows = max(1, (len(frame_entries) + cols - 1) // cols)
    sheet = Image.new('RGB', (cols * tile_w, rows * (tile_h + label_h)), (14, 18, 28))
    draw = ImageDraw.Draw(sheet)
    saved_labels: list[str] = []

    for idx, (label, fpath) in enumerate(frame_entries):
        col = idx % cols
        row = idx // cols
        x0 = col * tile_w
        y0 = row * (tile_h + label_h)
        with Image.open(fpath) as im:
            resized = im.convert('RGB').resize((tile_w, tile_h), Image.Resampling.LANCZOS)
            sheet.paste(resized, (x0, y0))
        draw.rectangle((x0, y0 + tile_h, x0 + tile_w, y0 + tile_h + label_h), fill=(22, 30, 46))
        draw.text((x0 + 10, y0 + tile_h + 7), str(label), fill=(242, 208, 128))
        saved_labels.append(str(label))

    sheet.save(out_path)
    return dict(
        path=diag_mod.scrub_sensitive_text(str(out_path)),
        width=sheet.width,
        height=sheet.height,
        frame_count=len(saved_labels),
        labels=saved_labels,
    )


def _try_channel(port: int) -> eng_mod.Channel | None:
    try:
        return eng_mod.Channel(port, timeout=15)
    except OSError:
        return None


def _close_channel_safely(ch: eng_mod.Channel | None) -> None:
    if ch is None:
        return
    for fn in (lambda: ch.cmd('quit'), ch.close):
        try:
            fn()
        except Exception:
            pass


def _pump(cluster: sbx_clu.SandboxClusterCoordinator, seconds: float = 0.6, step_sleep: float = 0.14) -> None:
    deadline = time.monotonic() + float(seconds)
    while time.monotonic() < deadline:
        cluster.step_all()
        time.sleep(step_sleep)


def _client_info(host_ch: eng_mod.Channel, pname: str) -> tuple[int, int]:
    ns = host_ch.state('netstatus') or {}
    target = str(pname or '').strip().lower()
    for c in (ns.get('clients') or ()):
        g = c.get('guest') or {}
        if str(g.get('name') or '').strip().lower() == target:
            return int(c.get('id') or 0), int(g.get('id') or 0)
    return 0, 0


def _launch_chaos_client(
    cdir: Path,
    iso_k1: Path,
    iso_k2: Path,
    spec: dict,
    addr: str,
    prof_path: Path,
    telemetry_path: Path,
    cluster: sbx_clu.SandboxClusterCoordinator,
    procs: list[subprocess.Popen],
    log_files: list,
    channels: list[eng_mod.Channel],
    *,
    nullrhi_override: bool | None = None,
) -> tuple[subprocess.Popen, eng_mod.Channel]:
    cport = eng_mod.available_port(socket.SOCK_STREAM)
    use_nullrhi = (not spec.get('render_fbo', False)) if nullrhi_override is None else bool(nullrhi_override)
    cmd = build_client_args(
        cdir / 'engine.exe',
        iso_k1,
        spec['name'],
        addr,
        visible=False,
        control_port=cport,
        resolution='1280x720' if not use_nullrhi else '800x600',
        display_mode='borderless',
        galaxy_mode='combined',
        start_zone='tar_m02aa',
        k1_dir=iso_k1,
        k2_dir=iso_k2,
        load_telemetry_path=telemetry_path,
    )
    if use_nullrhi and '--nullrhi' not in cmd:
        cmd.append('--nullrhi')
    log_path = telemetry_path.with_suffix('.log')
    clog = log_path.open('ab')
    log_files.append(clog)
    env = dict(os.environ, REONE_COOP_LOOPBACK='1', ALSOFT_DRIVERS='null', REONE_DEDICATED_NO_AUDIO='1')
    proc = subprocess.Popen(
        cmd,
        cwd=str(cdir),
        stdout=clog,
        stderr=subprocess.STDOUT,
        env=env,
        creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0),
    )
    procs.append(proc)
    ch = eng_mod.wait_for(
        lambda: (cluster.step_all(), _try_channel(cport))[1],
        lambda c: c is not None,
        timeout=55.0,
    )
    channels.append(ch)
    eng_mod.wait_for(
        lambda: (cluster.step_all(), ch.state())[1],
        lambda s: (s or {}).get('state') == 'joined',
        timeout=45.0,
    )
    if not ((ch.state() or {}).get('guest') or {}).get('sent'):
        prof = ProfileStore(prof_path)
        prio = list(prof.snapshot()['build']['skill_priority'])
        prof.configure({
            'name': spec['name'],
            'build': {'class_name': spec['class_name'], 'gender': spec['gender'], 'skill_priority': prio},
        })
        eng_mod.create_guest(ch, prof.snapshot())

    def _ready() -> bool:
        cluster.step_all()
        if proc.poll() is not None:
            raise RuntimeError(f"Client {spec['name']} exited prematurely with code {proc.returncode}")
        st = ch.state() or {}
        ds = ch.state('dumpstate') or {}
        return (
            st.get('state') == 'joined'
            and bool(st.get('loaded'))
            and bool((st.get('sheet') or {}).get('valid'))
            and ds.get('screen') == 'in_game'
            and str(ds.get('module') or '').lower() == 'tar_m02aa'
        )

    ok = eng_mod.wait_for(_ready, bool, timeout=75.0)
    if not ok:
        raise TimeoutError(f"Client {spec['name']} failed to finish joining tar_m02aa")
    return proc, ch


def _capture_frame(ch: eng_mod.Channel, cdir: Path, stem: str, out_path: Path) -> Path:
    tga = cdir / f'{stem}.tga'
    if tga.exists():
        tga.unlink()
    ch.cmd(f'capture {stem}.tga')
    deadline = time.monotonic() + 14.0
    while time.monotonic() < deadline and (not tga.is_file() or tga.stat().st_size < 10000):
        time.sleep(0.15)
    if not tga.is_file() or tga.stat().st_size < 10000:
        raise RuntimeError(f'Empty FBO TGA capture: {tga}')
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with Image.open(tga) as im:
        im.convert('RGB').save(out_path)
    return out_path


def run_chaos_soak(
    *,
    target_clients: int = 8,
    min_free_ram_mb: int = 1200,
    seed: int = 20261210,
    soak_sec: float = 12.0,
    out_json: Path | None = None,
    out_contact_sheet: Path | None = None,
) -> dict:
    """Execute CHAOS-1 Phase A multi-zone chaos soak and return a sanitized validation report."""
    plan = plan_chaos_schedule(seed, target_clients)
    baseline_pids, _ = scale32._engine_pids()
    baseline_set = set(baseline_pids)

    stamp = datetime.now(timezone.utc).strftime('%Y%m%d_%H%M%S')
    run_dir = ROOT / 'local' / 'player2-engine-runs' / f'chaos1_soak_{stamp}'
    run_dir.mkdir(parents=True, exist_ok=True)
    cluster_dir = run_dir / 'cluster'
    frames_dir = run_dir / 'frames'
    frames_dir.mkdir(parents=True, exist_ok=True)

    report: dict = dict(
        schema_version=1,
        spec='CHAOS-1',
        phase='A',
        date=datetime.now(timezone.utc).strftime('%Y-%m-%d'),
        started_utc=datetime.now(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ'),
        seed=plan['seed'],
        target_clients=plan['client_count'],
        min_free_ram_mb=int(min_free_ram_mb),
        excluded_features=list(plan['excluded_features']),
        status='FAILED',
        headroom_stop_reason='',
        checks={},
        telemetry={},
        rss_samples=[],
        contact_sheet={},
        errors=[],
    )

    cluster: sbx_clu.SandboxClusterCoordinator | None = None
    procs: list[subprocess.Popen] = []
    channels: list[eng_mod.Channel] = []
    log_files: list = []
    cdirs: list[Path] = []
    clients: dict[str, dict] = {}
    proc_cache: dict[int, psutil.Process] = {}

    def record_check(name: str, passed: bool, detail=None) -> None:
        report['checks'][name] = dict(passed=bool(passed), detail=detail)
        if not passed:
            raise AssertionError(f'CHAOS-1 check failed: {name} -> {detail}')

    try:
        eset = eng_mod.engine_set(ROOT)
        k2_ok, k2_reason, _ = games_mod.validate_galaxy_installs(ROOT, 'combined')
        if not k2_ok:
            raise RuntimeError(k2_reason or 'Combined K1+K2 install required for CHAOS-1 soak')

        iso_k1 = msys._build_isolated_game_dir(ROOT / 'test-install', run_dir / 'iso_k1')
        iso_k2 = msys._build_isolated_game_dir(ROOT / 'games' / 'k2', run_dir / 'iso_k2')

        gw_port = scale32._pick_udp_port()
        cfg = sbx_srv.SandboxServerConfig(
            server_name='CHAOS-1 Persistent Galaxy Soak',
            port=gw_port,
            max_players=32,
            max_galaxy_players=64,
            shard_port_span=32,
            single_port_mux=True,
            galaxy_mode='combined',
            zone_id='tar_m02aa',
            bot_count=0,
            council_enabled=False,
            public_listing=False,
            allow_player_chat_commands=False,
        ).clean()

        cluster = sbx_clu.SandboxClusterCoordinator(
            ROOT,
            cluster_dir,
            cfg,
            seed=plan['seed'],
            loopback_only=True,
            isolated_runtime=True,
            game_dir=iso_k1,
            k2_game_dir=iso_k2,
        )
        gw = cluster.boot_gateway()
        gw_host: eng_mod.Channel = gw['host']
        gw_daemon = cluster.shards['tar_m02aa']['daemon']
        gw_proc = gw.get('proc') or cluster.shards['tar_m02aa']['proc']
        gw_pid = int(gw_proc.pid)
        cluster._udp_mux.max_sessions_per_ip = max(32, plan['client_count'] + 8)
        cluster._udp_mux.max_pps_per_ip = 8000

        # 1. Boot up to 8 clients respecting RAM safety threshold
        addr = f'127.0.0.1:{gw_port}'
        psutil.cpu_percent(interval=None)
        scale32._proc_metrics(gw_pid, proc_cache)

        for sp in plan['roster']:
            free_ram_mb = round(psutil.virtual_memory().available / (1024.0 * 1024.0), 1)
            if free_ram_mb < float(min_free_ram_mb):
                report['headroom_stop_reason'] = f"before_{sp['tag']}: free_ram_mb={free_ram_mb} < {min_free_ram_mb}"
                break
            cdir = run_dir / sp['tag']
            eng_mod.copy_runtime(eset['join'], cdir)
            cdirs.append(cdir)
            prof_path = run_dir / f"prof_{sp['tag']}.json"
            telem_path = run_dir / f"load-telemetry-{sp['tag']}.ndjson"
            proc, ch = _launch_chaos_client(
                cdir, iso_k1, iso_k2, sp, addr, prof_path, telem_path,
                cluster, procs, log_files, channels,
            )
            clients[sp['name']] = dict(
                spec=sp, cdir=cdir, proc=proc, ch=ch, prof_path=prof_path, telem_path=telem_path,
            )
            scale32._proc_metrics(int(proc.pid), proc_cache)

        record_check('clients_booted', len(clients) >= 4, dict(connected=len(clients), target=plan['client_count'], headroom=report['headroom_stop_reason']))

        # 2. RACE-4 species appearance customization & FBO portrait/HUD frame #1
        c1_entry = clients[plan['roster'][0]['name']]
        c2_entry = clients[plan['roster'][1]['name']]
        c1_ch, c2_ch = c1_entry['ch'], c2_entry['ch']
        c1_cid, c1_gid = _client_info(gw_host, c1_entry['spec']['name'])
        c2_cid, c2_gid = _client_info(gw_host, c2_entry['spec']['name'])
        assert c1_gid > 0 and c2_gid > 0

        res1 = c1_ch.cmd(f"setspecies {c1_entry['spec']['species']} {c1_entry['spec']['skin']} 0 {c1_entry['spec']['head']}") or {}
        res2 = c2_ch.cmd(f"setspecies {c2_entry['spec']['species']} {c2_entry['spec']['skin']} 0 {c2_entry['spec']['head']}") or {}
        sp1_out = json.loads((res1.get('output') or ['{}'])[-1])
        sp2_out = json.loads((res2.get('output') or ['{}'])[-1])
        _pump(cluster, 0.7)
        frame1 = _capture_frame(c1_ch, c1_entry['cdir'], 'chaos_01_species', frames_dir / '01_species.png')
        record_check('race4_species_and_hud_fbo', bool(sp1_out.get('ok')) and bool(sp2_out.get('ok')), dict(c1=sp1_out.get('tier'), c2=sp2_out.get('tier')))

        # 3. ARENA-1 Holodeck + FORMS-1 + FORCE-1 (Lightsabers + Repulse) + PHYS-3 + zero reward leakage
        gw_daemon._sandbox_op('set_level', c1_entry['spec']['name'], 30)
        gw_daemon._sandbox_op('tune_npc', c1_gid, 2600, 600, '-', '-', '-')
        gw_daemon._sandbox_op('sethp', c1_gid, 2600)
        gw_daemon._sandbox_op('grant', c1_cid, 100000, 0, 'g_w_lghtsbr01,g_a_jedirobe01')
        gw_host.cmd(f'form grant {plan["form_id"]} @{c1_gid}')
        gw_host.cmd(f'form set {plan["form_id"]} @{c1_gid}')
        gw_host.cmd(f'selectobjectbyid {c1_gid}')
        for equip_cmd in ('equipslot g_a_jedirobe01 armor', 'equipslot g_w_lghtsbr01 rightweapon'):
            try:
                gw_host.cmd(equip_cmd)
            except RuntimeError:
                pass
        gw_host.cmd(f'addspell {plan["force_powers"]["lightsabers"]}')
        gw_host.cmd(f'addspell {plan["force_powers"]["repulse"]}')
        _pump(cluster, 0.7)

        ns_clients = (gw_host.state('netstatus') or {}).get('clients') or []
        c1_live = gw_daemon._find_guest_by_name(ns_clients, c1_entry['spec']['name'])
        assert c1_live is not None, f"Missing live netstatus client for {c1_entry['spec']['name']}"
        c1_cr_before, _ = econ_mod.inspect_inventory(gw_daemon, c1_live, c1_entry['spec']['name'])
        ok_hd, msg_hd = gw_daemon.holodeck_mgr.start_bout(
            gw_daemon, c1_entry['spec']['name'],
            c1_live,
            plan['holodeck_preset'], clients=ns_clients, now=time.monotonic(),
        )
        _pump(cluster, 1.0)
        c1_ch.cmd(f'cooppower {plan["force_powers"]["lightsabers"]}')
        boss_ids = sorted(gw_daemon.holodeck_mgr.active_mob_ids())
        if boss_ids:
            c1_ch.cmd(f'cooppower {plan["force_powers"]["repulse"]} {int(boss_ids[0])}')
        _pump(cluster, 0.9)
        frame2 = _capture_frame(c1_ch, c1_entry['cdir'], 'chaos_02_holodeck_force', frames_dir / '02_holodeck_force.png')
        gw_daemon.holodeck_mgr.stop_session(gw_daemon, reason='CHAOS-1 End', now=time.monotonic())
        _pump(cluster, 0.5)
        c1_cr_after, _ = econ_mod.inspect_inventory(gw_daemon, c1_live, c1_entry['spec']['name'])
        record_check('arena1_forms1_force1_zero_reward_leak', bool(ok_hd) and c1_cr_after == c1_cr_before, dict(msg=msg_hd, credits_before=c1_cr_before, credits_after=c1_cr_after))

        # 4. REVIVE-1 downed ally hold-E revive under boss ground telegraph
        ns_now = gw_host.state('netstatus') or {}
        c1_pos = list((next(c for c in ns_now['clients'] if int((c.get('guest') or {}).get('id') or 0) == c1_gid)['guest']).get('position') or [10.0, 10.0, 0.0])
        c2_pos = list((next(c for c in ns_now['clients'] if int((c.get('guest') or {}).get('id') or 0) == c2_gid)['guest']).get('position') or [11.2, 10.0, 0.0])
        dist_12 = math.dist(c1_pos[:2], c2_pos[:2])
        if dist_12 > 1.8:
            frac = 1.2 / dist_12
            gw_daemon._move_guest(
                c2_entry['spec']['name'],
                (c1_pos[0] + (c2_pos[0] - c1_pos[0]) * frac, c1_pos[1] + (c2_pos[1] - c1_pos[1]) * frac, c1_pos[2]),
            )
        gw_daemon._sandbox_op('telegraph', 'chaos_tg_revive', 'circle', f'{float(c1_pos[0]) + 0.5:.2f}', f'{float(c1_pos[1]):.2f}', f'{float(c1_pos[2]):.2f}', '2.2', '0', '360', 12000, 'hazard', '0')
        _pump(cluster, 0.5)
        gw_daemon._sandbox_op('kill', c2_gid)
        _pump(cluster, 0.5)
        c1_ch.cmd(f'cooprevive start {c2_gid}')
        _pump(cluster, 1.1)
        frame3 = _capture_frame(c1_ch, c1_entry['cdir'], 'chaos_03_revive_telegraph', frames_dir / '03_revive_telegraph.png')

        def _c2_revived() -> bool:
            cluster.step_all()
            ns = gw_host.state('netstatus') or {}
            for c in (ns.get('clients') or ()):
                g = c.get('guest') or {}
                if int(g.get('id') or 0) == c2_gid and int(g.get('hp') or 0) > 0:
                    return True
            return False

        revived_ok = bool(eng_mod.wait_for(_c2_revived, bool, timeout=10.0))
        gw_daemon._sandbox_op('telegraph_clear', 'chaos_tg_revive')
        record_check('revive1_channeled_revive_under_telegraph', revived_ok, dict(c2_gid=c2_gid))

        # 5. Multi-shard cross-zone warps (tar_m02aa -> tat_m17aa & ebo_m12aa -> back)
        for z in plan['warp_targets']:
            cluster.ensure_shard(z)
        _pump(cluster, 0.6)
        c2_guest_rec = gw_daemon._find_guest_by_name((gw_host.state('netstatus') or {}).get('clients'), c2_entry['spec']['name'])
        assert cluster.request_player_transfer(gw_daemon, c2_guest_rec, 'ebo_m12aa')
        poc_h._wait_epoch_ready(cluster, c2_ch, 'ebo_m12aa', 'k1', timeout=75.0)
        _pump(cluster, 0.7)
        frame4 = _capture_frame(c2_ch, c2_entry['cdir'], 'chaos_04_warp_ebon_hawk', frames_dir / '04_warp_ebon_hawk.png')
        ebo_shard = cluster.shards['ebo_m12aa']
        ebo_g2 = ebo_shard['daemon']._find_guest_by_name((ebo_shard['host'].state('netstatus') or {}).get('clients'), c2_entry['spec']['name'])
        assert cluster.request_player_transfer(ebo_shard['daemon'], ebo_g2, 'tar_m02aa')
        poc_h._wait_epoch_ready(cluster, c2_ch, 'tar_m02aa', 'k1', timeout=75.0)
        record_check('multi_zone_cross_shard_warps', True, dict(warped='ebo_m12aa', prewarmed=plan['warp_targets']))

        # 6. Disconnect/Reconnect storm + Duplicate Impostor Negative Check + rejoinToken Seat Reclaim
        rejoin_name = plan['reconnect_targets'][0]
        r_entry = clients[rejoin_name]
        r_entry['proc'].kill()
        r_entry['proc'].wait(timeout=6)
        _close_channel_safely(r_entry['ch'])
        _pump(cluster, 0.6)

        # Negative check: fresh dir WITHOUT coop_rejoin.json must be rejected cleanly
        imp_dir = run_dir / 'impostor_probe'
        eng_mod.copy_runtime(eset['join'], imp_dir)
        cdirs.append(imp_dir)
        imp_port = eng_mod.available_port(socket.SOCK_STREAM)
        imp_telem = run_dir / 'load-telemetry-impostor.ndjson'
        imp_cmd = build_client_args(
            imp_dir / 'engine.exe', iso_k1, rejoin_name, addr,
            visible=False, control_port=imp_port, resolution='800x600',
            display_mode='borderless', galaxy_mode='combined', start_zone='tar_m02aa',
            k1_dir=iso_k1, k2_dir=iso_k2, load_telemetry_path=imp_telem,
        )
        imp_cmd.append('--nullrhi')
        imp_log = (run_dir / 'impostor.log').open('ab')
        log_files.append(imp_log)
        imp_proc = subprocess.Popen(
            imp_cmd, cwd=str(imp_dir), stdout=imp_log, stderr=subprocess.STDOUT,
            env=dict(os.environ, REONE_COOP_LOOPBACK='1', ALSOFT_DRIVERS='null', REONE_DEDICATED_NO_AUDIO='1'),
            creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0),
        )
        procs.append(imp_proc)
        imp_rejected = False
        imp_deadline = time.monotonic() + 30.0
        while time.monotonic() < imp_deadline:
            cluster.step_all()
            rej = eng_mod.parse_client_reject_from_log([imp_dir / 'engine.log', run_dir / 'impostor.log'])
            if rej.get('reason') or (imp_proc.poll() is not None):
                imp_rejected = bool(rej.get('reason')) or (imp_proc.poll() != 0)
                break
            time.sleep(0.15)
        if imp_proc.poll() is None:
            imp_proc.kill()
            imp_proc.wait(timeout=3)

        # Genuine relaunch from original cdir (preserves coop_rejoin.json)
        new_proc, new_ch = _launch_chaos_client(
            r_entry['cdir'], iso_k1, iso_k2, r_entry['spec'], addr, r_entry['prof_path'],
            run_dir / f"load-telemetry-{r_entry['spec']['tag']}-rejoin.ndjson",
            cluster, procs, log_files, channels,
        )
        r_entry['proc'] = new_proc
        r_entry['ch'] = new_ch
        record_check('reconnect_impostor_reject_and_rejoin_reclaim', imp_rejected, dict(rejoined=rejoin_name, impostor_rejected=imp_rejected))

        # 7. Concurrent Bank / Shop / Crafting Concurrency + Sustained Null-RHI RSS Soak
        econ_ns = (gw_host.state('netstatus') or {}).get('clients') or []
        econ_guest = gw_daemon._find_guest_by_name(econ_ns, c1_entry['spec']['name'])
        assert econ_guest is not None, 'Missing live econ_guest'
        gw_daemon._sandbox_op('grant', c1_cid, 0, 10000, '-')
        wallet0, _ = econ_mod.inspect_inventory(gw_daemon, econ_guest, c1_entry['spec']['name'])
        bank_before = int(gw_daemon._ensure_player(c1_entry['spec']['name'], refresh_from_disk=True).get('bank_credits') or 0)
        medpac_spec = econ_mod.resolve_shop_item('medpac', game_id='k1')
        assert medpac_spec is not None
        assert econ_mod.sell_value_for(medpac_spec.resref, game_id='k1', price_multiplier=1.0) < econ_mod.buy_price_for(medpac_spec, price_multiplier=1.0)

        with gw_daemon.craft_mgr.lock:
            gw_daemon.craft_mgr._load_unlocked()
            rec = gw_daemon.craft_mgr._ensure_crafter_unlocked(c1_entry['spec']['name'])
            rec['materials'].append({'family': 'biopolymer', 'qty': 6, 'stats': {'purity': 600, 'potency': 600, 'stability': 600, 'yield': 600}})
            gw_daemon.craft_mgr._save_unlocked()

        econ_errors: list[str] = []

        def _bank_worker() -> int:
            net_delta = 0
            for _ in range(plan['economy_ops_per_worker']):
                ok_d, msg_d = econ_mod.bank_deposit(gw_daemon, econ_guest, c1_entry['spec']['name'], '250')
                if ok_d:
                    net_delta -= 250
                else:
                    econ_errors.append(msg_d)
                ok_w, msg_w = econ_mod.bank_withdraw(gw_daemon, econ_guest, c1_entry['spec']['name'], '100')
                if ok_w:
                    net_delta += 100
                else:
                    econ_errors.append(msg_w)
            return net_delta

        def _shop_worker() -> int:
            net_delta = 0
            buy_p = econ_mod.buy_price_for(medpac_spec, price_multiplier=1.0)
            sell_p = econ_mod.sell_value_for(medpac_spec.resref, game_id='k1', price_multiplier=1.0)
            for _ in range(plan['economy_ops_per_worker']):
                ok_b, msg_b = econ_mod.buy_item(gw_daemon, econ_guest, c1_entry['spec']['name'], 'medpac', 1)
                if ok_b:
                    net_delta -= buy_p
                    ok_s, msg_s = econ_mod.sell_item(gw_daemon, econ_guest, c1_entry['spec']['name'], medpac_spec.resref, 1)
                    if ok_s:
                        net_delta += sell_p
                    else:
                        econ_errors.append(msg_s)
                else:
                    econ_errors.append(msg_b)
            return net_delta

        def _craft_worker() -> int:
            net_delta = 0
            fee = int(craft_mod.CONSUMABLE_RECIPES['medpac']['craft_cost'])
            for _ in range(2):
                ok_c, msg_c, _ = gw_daemon.craft_mgr.craft_consumable(gw_daemon, econ_guest, c1_entry['spec']['name'], 'medpac')
                if ok_c:
                    net_delta -= fee
                else:
                    econ_errors.append(msg_c)
            return net_delta

        with ThreadPoolExecutor(max_workers=3) as pool:
            f_bank = pool.submit(_bank_worker)
            f_shop = pool.submit(_shop_worker)
            f_craft = pool.submit(_craft_worker)
            soak_end = time.monotonic() + float(soak_sec)
            while time.monotonic() < soak_end:
                cluster.step_all()
                gm = scale32._proc_metrics(gw_pid, proc_cache)
                report['rss_samples'].append(dict(gw_rss_mb=gm['rss_mb'], gw_cpu_pct=gm['cpu_pct'], dropped=int(cluster._udp_mux.packets_dropped)))
                time.sleep(0.5)
            expected_wallet_delta = f_bank.result() + f_shop.result() + f_craft.result()

        time.sleep(0.3)
        wallet1, _ = econ_mod.inspect_inventory(gw_daemon, econ_guest, c1_entry['spec']['name'])
        prec_after = gw_daemon._ensure_player(c1_entry['spec']['name'], refresh_from_disk=True)
        bank_after = int(prec_after.get('bank_credits') or 0)
        record_check(
            'concurrent_bank_shop_craft_conservation',
            not econ_errors and wallet1 == wallet0 + expected_wallet_delta and bank_after == bank_before + plan['economy_ops_per_worker'] * (250 - 100),
            dict(wallet0=wallet0, wallet1=wallet1, expected_delta=expected_wallet_delta, bank_before=bank_before, bank_after=bank_after, errors=econ_errors),
        )

        rss_eval = evaluate_rss_plateau(report['rss_samples'])
        record_check('nullrhi_host_rss_plateau', bool(rss_eval['ok']), rss_eval)

        # 8. Audit LOAD-1 NDJSON streams across shards & clients
        ndjson_files = sorted(list(cluster_dir.glob('load-telemetry-*.ndjson')) + list(run_dir.glob('load-telemetry-*.ndjson')))
        stream_summaries = {}
        telemetry_clean = True
        for np in ndjson_files:
            if 'impostor' in np.name:
                continue
            snap = sbx_clu.read_load_telemetry(np, cursor=0, max_events=50)
            stream_summaries[np.name] = dict(ready=snap['ready'], fatal=snap['fatal'], error_count=snap['error_count'], loaded_count=snap['loaded_count'])
            if snap['fatal'] or int(snap['error_count']) > 0:
                telemetry_clean = False
        report['telemetry'] = stream_summaries
        record_check('load1_telemetry_streams_clean', telemetry_clean and bool(stream_summaries), dict(stream_count=len(stream_summaries)))

        # 9. Build labeled 2x2 OpenGL FBO Contact Sheet
        sheet_target = Path(out_contact_sheet) if out_contact_sheet else (frames_dir / 'chaos1_contact_sheet.png')
        report['contact_sheet'] = build_contact_sheet(
            [
                ('1. RACE-4 Twilek/Chiss + HUD Portraits', frame1),
                ('2. ARENA-1 Holodeck + Force Lightsabers + Repulse', frame2),
                ('3. REVIVE-1 Hold-E Under Telegraph', frame3),
                ('4. Cross-Shard Warp (ebo_m12aa)', frame4),
            ],
            sheet_target,
        )
        record_check('contact_sheet_generated', report['contact_sheet']['frame_count'] == 4, report['contact_sheet'])
        report['status'] = 'VERIFIED'
    except Exception as exc:
        report['status'] = 'FAILED'
        report['errors'].append(f'{type(exc).__name__}: {exc}')
    finally:
        for ch in list(channels):
            _close_channel_safely(ch)
        if cluster is not None:
            try:
                cluster.shutdown()
            except Exception as exc:
                report['errors'].append(f'cluster.shutdown: {exc}')
        for p in procs:
            try:
                if p.poll() is None:
                    p.terminate()
                    p.wait(timeout=4)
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
        for cd in cdirs:
            try:
                shutil.rmtree(cd, ignore_errors=True)
            except Exception:
                pass
        time.sleep(0.5)
        after_pids, _ = scale32._engine_pids()
        leftover_pids = [pid for pid in after_pids if pid not in baseline_set]
        for pid in leftover_pids:
            try:
                psutil.Process(pid).kill()
            except Exception:
                pass
        time.sleep(0.3)
        final_pids, _ = scale32._engine_pids()
        orphan_count = sum(1 for pid in final_pids if pid not in baseline_set)
        report['orphan_engine_count'] = orphan_count
        if orphan_count > 0:
            report['status'] = 'FAILED'
            report['errors'].append(f'ORPHAN_ENGINE_COUNT={orphan_count}')

    sanitized = sanitize_chaos_report(report)
    if out_json:
        out_p = Path(out_json)
        out_p.parent.mkdir(parents=True, exist_ok=True)
        out_p.write_text(json.dumps(sanitized, indent=2) + '\n', encoding='utf-8')
    return sanitized


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description='Run CHAOS-1 Phase A multi-client endurance soak.')
    ap.add_argument('--target-clients', type=int, default=8)
    ap.add_argument('--min-free-ram-mb', type=int, default=1200)
    ap.add_argument('--seed', type=int, default=20261210)
    ap.add_argument('--soak-sec', type=float, default=12.0)
    ap.add_argument('--out-json', type=Path, default=None)
    ap.add_argument('--out-contact-sheet', type=Path, default=None)
    args = ap.parse_args(argv)
    res = run_chaos_soak(
        target_clients=args.target_clients,
        min_free_ram_mb=args.min_free_ram_mb,
        seed=args.seed,
        soak_sec=args.soak_sec,
        out_json=args.out_json,
        out_contact_sheet=args.out_contact_sheet,
    )
    print(json.dumps(dict(status=res['status'], checks=len(res['checks']), orphan_engine_count=res['orphan_engine_count'], errors=res['errors']), indent=2))
    return 0 if res['status'] == 'VERIFIED' else 1


if __name__ == '__main__':
    raise SystemExit(main())
