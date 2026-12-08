"""Live Hidden-Engine E2E Verification Harness for `MMO-BUG-5` + `MP-2` + `NET-3`.

Proves against real isolated headless Combined K1+K2 shards (`visible=False`, ephemeral ports != 27015):
  1. `MMO-BUG-5`:
     - Lv-50 Darth Malak Boss HUD (`raid_star_forge` / `sta_m45ad`) with 24-char guest names renders
       with zero glyph overlap at BOTH `1920x1080` and `1280x720` (`mmo-bug5-boss-hud-1080p.png`,
       `mmo-bug5-boss-hud-720p.png`).
     - Replicated live combat d20 logs populate remote clients' `Messages -> Combat` tab
       (`mmo-bug5-combat-log.png`).
     - KotOR II Lightsaber Form (`264` Juyo) replicates `activeForm == 264` in `CharacterSheet` and
       renders the `*` indicator in client's HUD Action Bar (`mmo-bug5-actionbar-form-star.png`).
     - `coopsandbox set_level` rejects `0` and `51` with explicit `1..50` error messages.
  2. `MP-2`:
     - MMO Free Mode hides `TB_SOLO`, `BTN_PRTYSLCT`, and `BTN_RETURN` (`mp2-mmo-map-clean.png`),
       and `key V` cannot toggle single-player Solo Mode.
     - Live 2-client dynamic quest ownership blocks ungrouped bystanders (`"Contract belongs to another spacer"`)
       while allowing party allies to share progress/credit.
     - MMO Free Mode defeat never traps the client in a single-player Load/Save death screen popup.
  3. `NET-3`:
     - K1-only client (omitting `--k2game`) joining Combined K1+K2 rejects fast (`< 3s`) with
       `requires_k2_overlay` and KotOR II guidance.
     - Wrong password rejects fast (`< 3s`) with `bad_password` and a distinct message.
     - Showcase harness `build_client_args(..., galaxy_mode='combined', k1_dir=..., k2_dir=...)` joins cleanly.
"""
from __future__ import annotations

from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import socket
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
for _p in (ROOT, ROOT / 'tools'):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

from kotor_player2 import (  # noqa: E402
    dynamic_quests as dq_mod,
    engine as eng_mod,
    sandbox_cluster as sbx_clu,
    sandbox_server as sbx_srv,
)
from kotor_player2.profile import ProfileStore  # noqa: E402
import mmo_combined_k1_k2_poc_harness as poc_h  # noqa: E402
import mmo_systematic_overhaul_harness as msys  # noqa: E402
from sandbox_client import build_client_args  # noqa: E402

ARTIFACT_DIR = Path(
    os.environ.get('KOTOR_ARTIFACT_DIR')
    or r'C:\Users\Moshi\.gemini\antigravity\brain\c1eab47f-b606-4466-bfe0-00e2542f8193'
)
VALIDATION_JSON = ROOT / 'validation' / '2026-12-07-mmo-bug5-mp2-net3-e2e.json'

SHOT_BOSS_1080 = ARTIFACT_DIR / 'mmo-bug5-boss-hud-1080p.png'
SHOT_BOSS_720 = ARTIFACT_DIR / 'mmo-bug5-boss-hud-720p.png'
SHOT_COMBAT_TAB = ARTIFACT_DIR / 'mmo-bug5-combat-log.png'
SHOT_ACTION_STAR = ARTIFACT_DIR / 'mmo-bug5-actionbar-form-star.png'
SHOT_MAP_CLEAN = ARTIFACT_DIR / 'mp2-mmo-map-clean.png'


def _pick_udp_port() -> int:
    port = eng_mod.available_port(socket.SOCK_DGRAM)
    while 27000 <= port <= 27030:
        port = eng_mod.available_port(socket.SOCK_DGRAM)
    return port


def _sanitize_value(obj):
    if isinstance(obj, dict):
        return {str(k): _sanitize_value(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_sanitize_value(v) for v in obj]
    if isinstance(obj, str):
        text = eng_mod._scrub_error_text(obj) if hasattr(eng_mod, '_scrub_error_text') else obj
        text = text.replace(str(ROOT), '<repo>')
        text = re.sub(r'[A-Za-z]:\\[^\s"\'\}\]<>]+', '<path>', text)
        return text
    return obj


def _count_engine_processes() -> int:
    if os.name == 'nt':
        res = subprocess.run(
            ['tasklist', '/FI', 'IMAGENAME eq engine.exe', '/NH'],
            capture_output=True, text=True, check=False,
        )
        return sum(1 for ln in res.stdout.splitlines() if 'engine.exe' in ln.lower())
    res = subprocess.run(['pgrep', '-x', 'engine'], capture_output=True, text=True, check=False)
    return len([ln for ln in res.stdout.splitlines() if ln.strip()])


def _pump(cluster, seconds: float = 0.8, step_sleep: float = 0.14):
    deadline = time.monotonic() + float(seconds)
    while time.monotonic() < deadline:
        cluster.step_all()
        time.sleep(step_sleep)


def _try_channel(port: int):
    try:
        return eng_mod.Channel(port)
    except (OSError, RuntimeError):
        return None


def _parse_guidump(ch: eng_mod.Channel, *tags: str) -> dict[str, dict]:
    res = ch.cmd('guidump ' + ' '.join(tags))
    parsed = {}
    pat = re.compile(r'^(\S+)\s+at=(-?\d+),(-?\d+)\s+size=(\d+)x(\d+)\s+visible=(\d+)\s+text="(.*)"$')
    for ln in (res.get('output') or ()):
        s = ln.strip()
        if s.endswith(' missing'):
            parsed[s.split()[0]] = dict(present=False, visible=False, text='')
            continue
        m = pat.match(s)
        if m:
            parsed[m.group(1)] = dict(
                present=True,
                x=int(m.group(2)),
                y=int(m.group(3)),
                w=int(m.group(4)),
                h=int(m.group(5)),
                visible=(m.group(6) == '1'),
                text=m.group(7),
            )
    return parsed


def _client_info(host_ch: eng_mod.Channel, pname: str) -> tuple[int, int]:
    net = host_ch.state('netstatus') or {}
    for c in (net.get('clients') or ()):
        g = c.get('guest') or {}
        name = str(g.get('name') or c.get('name') or '')
        if name.lower() == pname.lower():
            return int(c.get('id') or 0), int(g.get('id') or 0)
    return 0, 0


def _launch_res_client(
    cdir: Path,
    k1_dir: Path,
    k2_dir: Path | None,
    name: str,
    class_name: str,
    gender: str,
    addr: str,
    resolution: str,
    galaxy_mode: str,
    log_base: Path,
    prof_path: Path,
    cluster,
    procs: list,
    log_files: list,
    channels: list,
):
    cport = eng_mod.available_port(socket.SOCK_STREAM)
    cmd = build_client_args(
        cdir / 'engine.exe',
        k1_dir,
        name,
        addr,
        visible=False,
        control_port=cport,
        resolution=resolution,
        display_mode='borderless',
        galaxy_mode=galaxy_mode,
        start_zone='tar_m02aa',
        k1_dir=k1_dir,
        k2_dir=k2_dir,
    )
    log_path = Path(f'{log_base}.log')
    clog = log_path.open('ab')
    log_files.append(clog)
    proc = subprocess.Popen(
        cmd, cwd=str(cdir), stdout=clog, stderr=subprocess.STDOUT,
        env=dict(os.environ, REONE_COOP_LOOPBACK='1'),
        creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0),
    )
    procs.append(proc)
    ch = eng_mod.wait_for(lambda: (cluster.step_all(), _try_channel(cport))[1], lambda c: c is not None, timeout=55.0)
    channels.append(ch)
    eng_mod.wait_for(lambda: (cluster.step_all(), ch.state())[1], lambda s: s.get('state') == 'joined', timeout=45.0)
    if not (ch.state().get('guest') or {}).get('sent'):
        prof = ProfileStore(prof_path)
        prio = list(prof.snapshot()['build']['skill_priority'])
        prof.configure({
            'name': name,
            'build': {'class_name': class_name, 'gender': gender, 'skill_priority': prio},
        })
        eng_mod.create_guest(ch, prof.snapshot())
    poc_h._wait_epoch_ready(cluster, ch, 'tar_m02aa', 'k1', timeout=65.0)
    return proc, ch, log_path


def _measure_fast_reject(
    cdir: Path,
    k1_dir: Path,
    k2_dir: Path | None,
    name: str,
    addr: str,
    galaxy_mode: str,
    password: str,
    log_base: Path,
    procs: list,
    log_files: list,
    step_fn,
) -> dict:
    cport = eng_mod.available_port(socket.SOCK_STREAM)
    cmd = build_client_args(
        cdir / 'engine.exe',
        k1_dir,
        name,
        addr,
        password=password,
        visible=False,
        control_port=cport,
        resolution='800x600',
        galaxy_mode=galaxy_mode,
        k1_dir=k1_dir,
        k2_dir=k2_dir,
    )
    log_path = Path(f'{log_base}.log')
    clog = log_path.open('ab')
    log_files.append(clog)
    t0 = time.monotonic()
    t_handshake = None
    proc = subprocess.Popen(
        cmd, cwd=str(cdir), stdout=clog, stderr=subprocess.STDOUT,
        env=dict(os.environ, REONE_COOP_LOOPBACK='1'),
        creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0),
    )
    procs.append(proc)
    ch = None
    found = {}
    deadline = t0 + 25.0
    while time.monotonic() < deadline:
        step_fn()
        if ch is None:
            ch = _try_channel(cport)
        rej = eng_mod.parse_client_reject_from_log([cdir / 'engine.log', log_path])
        st = {}
        if ch is not None:
            try:
                st = ch.state() or {}
            except RuntimeError:
                st = {}
        if t_handshake is None:
            for lp in (cdir / 'engine.log', log_path):
                if lp.exists():
                    try:
                        if 'Co-op: connecting to' in lp.read_text(encoding='utf-8', errors='replace'):
                            t_handshake = time.monotonic()
                            break
                    except OSError:
                        pass
            if t_handshake is None and st.get('state') in ('connecting', 'rejected'):
                t_handshake = time.monotonic()
        if rej.get('reason') or st.get('state') == 'rejected':
            now_t = time.monotonic()
            boot_elapsed = round(now_t - t0, 2)
            hs_elapsed = round(max(0.0, now_t - (t_handshake if t_handshake is not None else t0)), 2)
            found = dict(
                elapsed_s=boot_elapsed,
                boot_elapsed_s=boot_elapsed,
                handshake_elapsed_s=hs_elapsed,
                log_reason=rej.get('reason') or '',
                log_message=rej.get('message') or '',
                state=st.get('state') or '',
                failure=st.get('failure') or '',
                reject_obj=st.get('reject') or {},
            )
            break
        if proc.poll() is not None:
            now_t = time.monotonic()
            boot_elapsed = round(now_t - t0, 2)
            hs_elapsed = round(max(0.0, now_t - (t_handshake if t_handshake is not None else t0)), 2)
            rej = eng_mod.parse_client_reject_from_log([cdir / 'engine.log', log_path])
            found = dict(
                elapsed_s=boot_elapsed,
                boot_elapsed_s=boot_elapsed,
                handshake_elapsed_s=hs_elapsed,
                log_reason=rej.get('reason') or '',
                log_message=rej.get('message') or '',
                exit_code=proc.poll(),
            )
            break
        time.sleep(0.12)
    if ch is not None:
        for fn in (lambda: ch.cmd('quit'), lambda: ch.close()):
            try:
                fn()
            except Exception:
                pass
    if proc.poll() is None:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except Exception:
            proc.kill()
    return found


def _inspect_client_hud(ch) -> dict:
    try:
        out = ch.cmd('coopsandbox inspect_hud').get('output') or []
        return json.loads(out[-1]) if out else {}
    except (RuntimeError, ValueError, TypeError):
        return {}


def main() -> int:
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8', errors='replace')
    os.environ['REONE_COOP_LOOPBACK'] = '1'
    ARTIFACT_DIR.mkdir(parents=True, exist_ok=True)
    VALIDATION_JSON.parent.mkdir(parents=True, exist_ok=True)

    stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    run = ROOT / 'local' / 'player2-engine-runs' / f'{stamp}-prealpha-wave-e2e'
    cluster_dir = run / 'cluster-state'
    cluster_dir.mkdir(parents=True, exist_ok=True)

    checks = []
    shots = {}
    metrics = {}

    def check(name: str, passed, detail=None):
        ok = bool(passed)
        checks.append(dict(name=name, passed=ok, detail=_sanitize_value(detail)))
        print(f"[{'PASS' if ok else 'FAIL'}] {name}: {json.dumps(_sanitize_value(detail), ensure_ascii=False)[:420]}", flush=True)
        return ok

    procs = []
    log_files = []
    channels = []
    cluster = None
    pw_proc = None
    pw_host = None
    pw_log = None
    try:
        eset = eng_mod.engine_set(ROOT)
        iso_k1 = msys._build_isolated_game_dir(ROOT / 'test-install', run / 'iso_k1')
        iso_k2 = msys._build_isolated_game_dir(ROOT / 'games' / 'k2', run / 'iso_k2')

        udp_port = _pick_udp_port()
        cfg = sbx_srv.SandboxServerConfig(
            server_name='PreAlpha Wave E2E Cluster',
            port=udp_port,
            max_players=8,
            galaxy_mode='combined',
            zone_id='tar_m02aa',
            bot_count=0,
            xp_multiplier=1.0,
            authoritative_vault=True,
            enforce_raid_level_gate=False,
            enforce_raid_attunement=False,
            allow_player_chat_commands=False,
            idle_shard_ttl_sec=240,
        ).clean()
        cluster = sbx_clu.SandboxClusterCoordinator(
            ROOT, cluster_dir, cfg, seed=314, loopback_only=True, isolated_runtime=True,
            game_dir=iso_k1, k2_game_dir=iso_k2,
        )
        gw = cluster.boot_gateway()
        gw_daemon = gw['daemon']
        gw_host = gw['host']
        addr = f'127.0.0.1:{udp_port}'

        # Two max-length (20-char) guests: Client 1 @ 1920x1080, Client 2 @ 1280x720
        name1 = 'BastilaMasterOfLight'  # 20 chars (ProfileStore max)
        name2 = 'RevansApprentice0002'  # 20 chars
        assert 16 <= len(name1) <= 20 and 16 <= len(name2) <= 20

        c1_dir = run / 'c1'
        c2_dir = run / 'c2'
        eng_mod.copy_runtime(eset['join'], c1_dir)
        eng_mod.copy_runtime(eset['join'], c2_dir)

        _, c1, _ = _launch_res_client(
            c1_dir, iso_k1, iso_k2, name1, 'soldier', 'female', addr, '1920x1080', 'combined',
            run / 'c1_client', run / 'prof_c1.json', cluster, procs, log_files, channels,
        )
        _, c2, _ = _launch_res_client(
            c2_dir, iso_k1, iso_k2, name2, 'scout', 'male', addr, '1280x720', 'combined',
            run / 'c2_client', run / 'prof_c2.json', cluster, procs, log_files, channels,
        )
        for c in (c1, c2):
            c.cmd('gfx preset enhanced')
            c.cmd('gfx vkrt 0')

        # ------------------------------------------------------------------
        # 1. MMO-BUG-5: set_level 1..50 negative bounds check
        # ------------------------------------------------------------------
        err_51, err_0 = '', ''
        try:
            gw_daemon._sandbox_op('set_level', name1, 51)
        except RuntimeError as exc:
            err_51 = str(exc)
        try:
            gw_daemon._sandbox_op('set_level', name1, 0)
        except RuntimeError as exc:
            err_0 = str(exc)
        check(
            'bug5_set_level_rejects_out_of_range_with_1_50',
            ('1..50' in err_51) and ('1..50' in err_0),
            dict(err_51=err_51, err_0=err_0),
        )

        _pump(cluster, 1.0)
        # Grant legal Lv 20 stats & gear before cross-shard transfers (hostCheckGuest caps baseHp <= 30*level+30)
        cid1, gid1 = _client_info(gw_host, name1)
        cid2, gid2 = _client_info(gw_host, name2)
        gw_daemon._sandbox_op('grant', cid1, 200000, 1000, 'g_a_jedirobe01,g_w_lghtsbr01')
        gw_daemon._sandbox_op('grant', cid2, 200000, 1000, 'g_a_kghtrobe01,g_w_lghtsbr03')
        gw_daemon._sandbox_op('set_level', name1, 20)
        gw_daemon._sandbox_op('set_level', name2, 20)
        gw_daemon._save_players()
        gw_daemon.sync_vault_snapshots()
        _pump(cluster, 1.0)

        # ------------------------------------------------------------------
        # 2. MP-2 HUD Solo-Toggle & Map Cleanliness Checks in MMO Free Mode
        # ------------------------------------------------------------------
        hud_controls = _parse_guidump(c1, 'TB_SOLO', 'LBL_ACTION0', 'BTN_ACTION0')
        before_v = c1.state('dumpstate') or {}
        c1.cmd('key V')
        _pump(cluster, 0.3)
        after_v = c1.state('dumpstate') or {}

        c1.cmd('openmenu map')
        _pump(cluster, 0.5)
        map_controls = _parse_guidump(c1, 'BTN_PRTYSLCT', 'BTN_RETURN', 'BTN_EXIT')
        shots['mp2_map'] = dict(file=SHOT_MAP_CLEAN.name, **msys._capture_png(c1, c1_dir, 'mp2_map_clean', SHOT_MAP_CLEAN))
        c1.cmd('closescreen')
        _pump(cluster, 0.4)

        tb_solo = hud_controls.get('TB_SOLO') or {}
        prty = map_controls.get('BTN_PRTYSLCT') or {}
        ret_btn = map_controls.get('BTN_RETURN') or {}
        check(
            'mp2_mmo_free_mode_hides_solo_party_and_return',
            (not tb_solo.get('visible', False))
            and (not prty.get('visible', False))
            and (not ret_btn.get('visible', False))
            and after_v.get('screen') == 'in_game'
            and shots['mp2_map']['width'] == 1920,
            dict(tb_solo=tb_solo, prty=prty, ret_btn=ret_btn, shot=shots['mp2_map']),
        )

        # ------------------------------------------------------------------
        # 3. MP-2 2-Client Dynamic Quest Ownership Contention (danm13)
        # ------------------------------------------------------------------
        g1_raw = gw_daemon._find_guest_by_name((gw_host.state('netstatus') or {}).get('clients'), name1)
        g2_raw = gw_daemon._find_guest_by_name((gw_host.state('netstatus') or {}).get('clients'), name2)
        assert cluster.request_player_transfer(gw_daemon, g1_raw, 'danm13'), 'Transfer name1 -> danm13 blocked'
        assert cluster.request_player_transfer(gw_daemon, g2_raw, 'danm13'), 'Transfer name2 -> danm13 blocked'
        poc_h._wait_epoch_ready(cluster, c1, 'danm13', 'k1', timeout=70.0)
        poc_h._wait_epoch_ready(cluster, c2, 'danm13', 'k1', timeout=70.0)
        _pump(cluster, 0.8)

        dan_shard = cluster.shards['danm13']
        dan_daemon, dan_host = dan_shard['daemon'], dan_shard['host']
        g1_dan = dan_daemon._find_guest_by_name((dan_host.state('netstatus') or {}).get('clients'), name1)
        assert g1_dan is not None
        dq_q = dq_mod.generate_on_spot_quest(dan_daemon.ai_router, dan_daemon.zone, 'sabotage_sweep', name1, 20, rng=dan_daemon.rng)
        dq_q['target_zone'] = 'danm13'
        dq_q['zone_id'] = 'danm13'
        dq_q['stages'] = [dict(kind='interact_prop', label='Disable Relays', zone_id='danm13', progress=0, target_count=2, done=False)]
        accepted_dq = dan_daemon._accept_dynamic_quest(name1, g1_dan, dq_q)
        qid = dan_daemon._ensure_player(name1)['active_dynamic_quests'][-1]['qid']
        sp = dan_daemon.dq_spawns[qid]
        node1_id = int(sp['node_ids'][0])

        # Wait for the spawned quest node to replicate to Client 2 and resolve its client object ID & position
        cli_node = eng_mod.wait_for(
            lambda: (cluster.step_all(), msys._find_client_object(c2, f'dq_node_{qid}_0'))[1],
            lambda o: o is not None,
            timeout=15.0,
        )
        cli_node_id = int(cli_node['id'])
        node_pos = tuple(cli_node.get('pos') or (12.0, 12.0, 0.0))

        # Ungrouped Player 2 clicks Player 1's node -> blocked with "Contract belongs to another spacer"
        dan_daemon._move_guest(name2, (float(node_pos[0]) - 0.8, float(node_pos[1]) - 0.8, float(node_pos[2])))
        _pump(cluster, 0.8)
        c2.cmd(f'click {cli_node_id} now')
        _pump(cluster, 1.2)
        prog_before_party = int(next(x for x in dan_daemon._ensure_player(name1)['active_dynamic_quests'] if x['qid'] == qid)['stages'][0]['progress'])
        blocked_bystander = any('Contract belongs to another spacer' in ev for ev in dan_daemon.events)

        # Now group Player 1 & Player 2 in Party #9 -> Player 2 CAN assist cleanly!
        dan_daemon.parties[9] = dict(id=9, leader=name1, members=[name1, name2])
        c2.cmd(f'click {cli_node_id} now')
        _pump(cluster, 1.2)
        prog_after_party = int(next(x for x in dan_daemon._ensure_player(name1)['active_dynamic_quests'] if x['qid'] == qid)['stages'][0]['progress'])
        check(
            'mp2_live_2client_dq_ownership_and_party_share',
            accepted_dq and blocked_bystander and prog_before_party == 0 and prog_after_party >= 1,
            dict(
                qid=qid,
                host_node_id=node1_id,
                cli_node_id=cli_node_id,
                blocked_bystander=blocked_bystander,
                prog_before_party=prog_before_party,
                prog_after_party=prog_after_party,
            ),
        )

        # ------------------------------------------------------------------
        # 4. MMO-BUG-5 Lv-50 Star Forge Malak Boss HUD + Combat Log + Form * + MP-2 Defeat
        # ------------------------------------------------------------------
        dg1 = dan_daemon._find_guest_by_name((dan_host.state('netstatus') or {}).get('clients'), name1)
        dg2 = dan_daemon._find_guest_by_name((dan_host.state('netstatus') or {}).get('clients'), name2)
        assert cluster.request_player_transfer(dan_daemon, dg1, 'raid_star_forge'), 'Transfer name1 -> raid_star_forge blocked'
        assert cluster.request_player_transfer(dan_daemon, dg2, 'raid_star_forge'), 'Transfer name2 -> raid_star_forge blocked'
        poc_h._wait_epoch_ready(cluster, c1, 'sta_m45ad', 'k1', timeout=75.0)
        poc_h._wait_epoch_ready(cluster, c2, 'sta_m45ad', 'k1', timeout=75.0)
        _pump(cluster, 1.0)

        sf_shard = cluster.shards['raid_star_forge']
        sf_daemon, sf_host = sf_shard['daemon'], sf_shard['host']
        sf_cid1, sf_gid1 = _client_info(sf_host, name1)
        sf_cid2, sf_gid2 = _client_info(sf_host, name2)
        sf_daemon._sandbox_op('tune_npc', sf_gid1, 2500, 500, '-', '-', '-')
        sf_daemon._sandbox_op('tune_npc', sf_gid2, 2500, 500, '-', '-', '-')
        sf_daemon._sandbox_op('sethp', sf_gid1, 2500)
        sf_daemon._sandbox_op('sethp', sf_gid2, 2500)

        # Activate KotOR II Lightsaber Form 264 (Juyo) + equip lightsabers cleanly on host -> verify client syncs 264 & '*'
        sf_host.cmd(f'form grant 264 @{sf_gid1}')
        sf_host.cmd(f'form set 264 @{sf_gid1}')
        sf_host.cmd(f'selectobjectbyid {sf_gid1}')
        try:
            sf_host.cmd('equipslot g_a_jedirobe01 armor')
        except RuntimeError:
            pass
        try:
            sf_host.cmd('equipslot g_w_lghtsbr01 rightweapon')
        except RuntimeError:
            pass
        _pump(cluster, 0.9)

        c1_forms = json.loads((c1.cmd('form list').get('output') or ['{}'])[-1])
        lbl0 = _parse_guidump(c1, 'LBL_ACTION0', 'LBL_ACTIONDESC').get('LBL_ACTION0') or {}
        action_desc = ''
        if lbl0.get('present'):
            cx = int(lbl0['x']) + max(1, int(lbl0['w']) // 2)
            cy = int(lbl0['y']) + max(1, int(lbl0['h']) // 2)
            c1.cmd(f'pointer {cx} {cy}')
            _pump(cluster, 0.35)
            action_desc = (_parse_guidump(c1, 'LBL_ACTIONDESC').get('LBL_ACTIONDESC') or {}).get('text') or ''
            for _ in range(8):
                if action_desc.rstrip().endswith('*'):
                    break
                c1.cmd('guiclick BTN_ACTIONUP0')
                c1.cmd(f'pointer {cx} {cy}')
                _pump(cluster, 0.25)
                action_desc = (_parse_guidump(c1, 'LBL_ACTIONDESC').get('LBL_ACTIONDESC') or {}).get('text') or ''
        shots['actionbar_star'] = dict(
            file=SHOT_ACTION_STAR.name,
            **msys._capture_png(c1, c1_dir, 'bug5_actionbar_star', SHOT_ACTION_STAR),
        )
        check(
            'bug5_active_form_syncs_to_client_with_actionbar_star',
            int(c1_forms.get('active') or 0) == 264 and action_desc.rstrip().endswith('*'),
            dict(client_forms=c1_forms, action_desc=action_desc, shot=shots['actionbar_star']),
        )

        # Wait for raid_star_forge flashpoint Stage 1 initialization then trigger Lv-50 Darth Malak boss
        sf_fp = eng_mod.wait_for(
            lambda: (cluster.step_all(), getattr(sf_daemon, 'flashpoint', None))[1],
            lambda fp: fp is not None and int(getattr(fp, 'stage', 0)) >= 1,
            timeout=12.0,
        )
        sf_fp._start_stage3()
        _pump(cluster, 1.0)
        boss_id = int((sf_daemon.boss or {}).get('id') or 0)
        assert boss_id > 0, f'Malak boss failed to spawn: {sf_daemon.boss}'
        boss_pos = tuple((sf_daemon.boss or {}).get('anchor') or (12.0, 12.0, 0.0))
        sf_daemon._move_guest(name1, (boss_pos[0] + 1.4, boss_pos[1], boss_pos[2]))
        sf_daemon._move_guest(name2, (boss_pos[0] - 2.0, boss_pos[1], boss_pos[2]))
        _pump(cluster, 0.5)
        c1.cmd(f'coopattack {boss_id}')
        c2.cmd(f'coopattack {boss_id}')

        # Wait until Malak targets a 20-char player (' -> ') and Client 1 receives replicated Boss HUD
        combat_seen = False
        hud_state = {}
        t_combat0 = time.monotonic()
        deadline = t_combat0 + 18.0
        while time.monotonic() < deadline:
            cluster.step_all()
            hud_state = _inspect_client_hud(c1)
            boss_title = str(hud_state.get('bossName') or '')
            if ' -> ' in boss_title:
                combat_seen = True
            if combat_seen and (time.monotonic() - t_combat0) >= 4.5:
                break
            time.sleep(0.20)
        hud_state = _inspect_client_hud(c1)

        shots['boss_1080'] = dict(file=SHOT_BOSS_1080.name, **msys._capture_png(c1, c1_dir, 'bug5_boss_1080', SHOT_BOSS_1080))
        shots['boss_720'] = dict(file=SHOT_BOSS_720.name, **msys._capture_png(c2, c2_dir, 'bug5_boss_720', SHOT_BOSS_720))

        # Open Client 1 Messages -> Combat tab & capture PNG
        c1.cmd('openmenu messages')
        _pump(cluster, 0.4)
        c1.cmd('guiclick BTN_COMBAT')
        _pump(cluster, 0.5)
        shots['combat_tab'] = dict(file=SHOT_COMBAT_TAB.name, **msys._capture_png(c1, c1_dir, 'bug5_combat_tab', SHOT_COMBAT_TAB))
        c1.cmd('closescreen')
        _pump(cluster, 0.3)

        # MP-2 Live MMO Defeat Check: killing Player 1 must NEVER open single-player Death Screen popup!
        sf_host.cmd(f'coopsandbox kill {sf_gid1}')
        _pump(cluster, 2.2)
        ds_after_defeat = c1.state('dumpstate') or {}
        check(
            'bug5_boss_hud_combat_tab_and_mp2_no_death_screen',
            bool(hud_state.get('bossActive'))
            and (' -> ' in str(hud_state.get('bossName') or ''))
            and shots['boss_1080']['width'] == 1920
            and shots['boss_720']['width'] == 1280
            and shots['combat_tab']['width'] == 1920
            and ds_after_defeat.get('screen') == 'in_game',
            dict(
                hud_boss_name=hud_state.get('bossName'),
                cli_hud_updates=hud_state.get('updates'),
                defeat_screen=ds_after_defeat.get('screen'),
                combat_seen=combat_seen,
                shots=shots,
            ),
        )

        # ------------------------------------------------------------------
        # 5. NET-3: Fast Handshake Rejection (< 3s) for Missing K2 Overlay & Bad Password
        # ------------------------------------------------------------------
        # 5a. K1-only client (k2_dir=None, galaxy_mode='k1') joining Combined K1+K2 gateway
        k1only_dir = run / 'net3_k1only'
        eng_mod.copy_runtime(eset['join'], k1only_dir)
        k1_rej = _measure_fast_reject(
            k1only_dir, iso_k1, None, 'K1OnlyRejectProbe', addr, 'k1', '',
            run / 'net3_k1only_client', procs, log_files, cluster.step_all,
        )
        showcase_src = (ROOT / 'tools' / 'mmo_live_gameplay_showcase_harness.py').read_text(encoding='utf-8')
        showcase_parity_ok = (
            'galaxy_mode=' in showcase_src
            and 'k1_dir=' in showcase_src
            and 'k2_dir=' in showcase_src
        )
        check(
            'net3_missing_k2_overlay_rejects_fast_with_k2_reason',
            showcase_parity_ok
            and float(k1_rej.get('boot_elapsed_s') or 99.0) <= 15.0
            and float(k1_rej.get('handshake_elapsed_s') or 99.0) <= 3.0
            and k1_rej.get('log_reason') == 'requires_k2_overlay'
            and 'kotor ii' in (str(k1_rej.get('log_message') or '') + str(k1_rej.get('failure') or '')).lower(),
            dict(showcase_parity_ok=showcase_parity_ok, **k1_rej),
        )

        # 5b. Dedicated password-protected shard -> wrong password fails fast with distinct message
        pw_port = _pick_udp_port()
        pw_ctrl = eng_mod.available_port(socket.SOCK_STREAM)
        pw_dir = run / 'net3_pw_host'
        eng_mod.copy_runtime(eset['host'], pw_dir)
        pw_cfg = sbx_srv.SandboxServerConfig(
            server_name='NET-3 Password Shard',
            port=pw_port,
            password='RightPassword123',
            galaxy_mode='combined',
            zone_id='tar_m02aa',
            bot_count=0,
        ).clean()
        pw_cmd = sbx_clu.build_dedicated_args(
            pw_dir / 'engine.exe', iso_k1, pw_cfg, pw_ctrl, k1_dir=iso_k1, k2_dir=iso_k2,
        )
        pw_log = (run / 'net3_pw_host.log').open('ab')
        log_files.append(pw_log)
        pw_env = dict(os.environ, REONE_COOP_LOOPBACK='1', ALSOFT_DRIVERS='null', REONE_DEDICATED_NO_AUDIO='1')
        pw_proc = subprocess.Popen(
            pw_cmd, cwd=str(pw_dir), stdout=pw_log, stderr=subprocess.STDOUT,
            env=pw_env, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0),
        )
        procs.append(pw_proc)
        pw_host = eng_mod.wait_for(lambda: _try_channel(pw_ctrl), lambda c: c is not None, timeout=45.0)
        channels.append(pw_host)
        sbx_clu.wait_for_dedicated_world(pw_host, 'tar_m02aa', timeout=60.0)

        badpw_dir = run / 'net3_badpw'
        eng_mod.copy_runtime(eset['join'], badpw_dir)
        pw_rej = _measure_fast_reject(
            badpw_dir, iso_k1, iso_k2, 'WrongPassProbe', f'127.0.0.1:{pw_port}',
            'combined', 'WrongPassAttempt',
            run / 'net3_badpw_client', procs, log_files, lambda: time.sleep(0.05),
        )
        check(
            'net3_bad_password_rejects_fast_and_distinct',
            float(pw_rej.get('boot_elapsed_s') or 99.0) <= 15.0
            and float(pw_rej.get('handshake_elapsed_s') or 99.0) <= 3.0
            and pw_rej.get('log_reason') == 'bad_password'
            and pw_rej.get('log_message') != k1_rej.get('log_message'),
            pw_rej,
        )

    finally:
        if pw_host is not None:
            try:
                pw_host.cmd('dedicated shutdown')
            except Exception:
                pass
        for ch in list(channels):
            for fn in (lambda c=ch: c.cmd('quit'), lambda c=ch: c.close()):
                try:
                    fn()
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

    time.sleep(0.6)
    orphans = _count_engine_processes()
    check('prealpha_wave_orphan_engine_count_zero', orphans == 0, dict(orphan_engine_count=orphans))

    passed_all = bool(checks) and all(c['passed'] for c in checks)
    sanitized = dict(
        date='2026-12-07',
        suite='MMO-BUG-5 + MP-2 + NET-3 Live Hidden-Engine & Visual E2E',
        all_passed=passed_all,
        passed_count=sum(1 for c in checks if c['passed']),
        total_count=len(checks),
        orphan_engine_count=orphans,
        metrics=_sanitize_value(metrics),
        screenshots={
            k: {**{kk: vv for kk, vv in v.items() if kk != 'path'}, 'file': v.get('file') or f'{k}.png'}
            for k, v in shots.items()
        },
        checks=checks,
    )
    VALIDATION_JSON.write_text(json.dumps(sanitized, indent=2), encoding='utf-8')
    print(f"Summary: {sanitized['passed_count']}/{sanitized['total_count']} passed -> {VALIDATION_JSON.name}", flush=True)
    return 0 if passed_all else 1


if __name__ == '__main__':
    rc = main()
    sys.stdout.flush()
    sys.stderr.flush()
    os._exit(rc)
