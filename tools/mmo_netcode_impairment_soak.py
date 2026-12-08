"""Automated WAN Lag, Packet-Loss, Jitter & Mid-Combat Reconnect Netcode Soak Suite (`NET-2`).

Verifies against isolated headless Combined K1+K2 `ClusterUdpMux` clusters (`visible=False`,
ephemeral UDP port != 27015, `REONE_COOP_LOOPBACK=1`) across 3 simulated GNS WAN profiles:
  1. `clean`      (`0ms` lag / `0ms` jitter / `0%` loss)
  2. `wan_normal` (`90ms` lag / `20ms` jitter / `2%` loss)
  3. `wan_harsh`  (`150ms` lag / `40ms` jitter / `8%` loss)

For every profile proves:
  - All 4 clients (`SoakVanguard`, `SoakSentinel`, `SoakSage`, `SoakShadow`) connect through `ClusterUdpMux`.
  - Concurrent K1 <-> K2 shard transfers (`tar_m02aa` <-> `301nar`) succeed while peers stay active.
  - Multi-client combat engagement replicates hits cleanly without session drops or shard stalls.
  - Abrupt mid-combat `kill()` of Client 2 (`SoakSentinel`):
      * Rejects an unauthenticated duplicate-name impostor cleanly (`requires/already registered`).
      * Restores Client 2's exact seat via `rejoinToken` (`coop_rejoin.json`) with XP/credits/items intact.

Negative checks:
  - `--coop-fake-loss-pct 100` prevents connection cleanly without crashing host or client.
  - Live connected client routed through a 100% bidirectional UDP blackhole relay drops to
    disconnected state with `"Lost the connection to the host."` within `<= 16s` (`kTimeoutConnectedMs = 12s`)
    without hanging its control loop or crashing the dedicated shard.
  - `orphan_engine_count == 0` after teardown.
"""
from __future__ import annotations

from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import select
import shutil
import socket
import subprocess
import sys
import threading
import time

ROOT = Path(__file__).resolve().parents[1]
for _p in (ROOT, ROOT / 'tools'):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

from kotor_player2 import (  # noqa: E402
    engine as eng_mod,
    sandbox_cluster as sbx_clu,
    sandbox_server as sbx_srv,
)
from kotor_player2.profile import ProfileStore  # noqa: E402
import mmo_combined_k1_k2_poc_harness as poc_h  # noqa: E402
import mmo_systematic_overhaul_harness as msys  # noqa: E402
from sandbox_client import build_client_args  # noqa: E402

VALIDATION_JSON = ROOT / 'validation' / '2026-12-07-netcode-impairment-soak.json'

PROFILES = [
    dict(name='clean', lag_ms=0, loss_pct=0.0, jitter_ms=0),
    dict(name='wan_normal', lag_ms=90, loss_pct=2.0, jitter_ms=20),
    dict(name='wan_harsh', lag_ms=150, loss_pct=8.0, jitter_ms=40),
]

CLIENTS_SPEC = [
    dict(tag='c1', name='SoakVanguard', class_name='soldier', gender='male'),
    dict(tag='c2', name='SoakSentinel', class_name='scout', gender='female'),
    dict(tag='c3', name='SoakSage', class_name='scoundrel', gender='female'),
    dict(tag='c4', name='SoakShadow', class_name='soldier', gender='female'),
]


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
            capture_output=True,
            text=True,
            check=False,
        )
        return sum(1 for ln in res.stdout.splitlines() if 'engine.exe' in ln.lower())
    res = subprocess.run(['pgrep', '-x', 'engine'], capture_output=True, text=True, check=False)
    return len([ln for ln in res.stdout.splitlines() if ln.strip()])


def _try_channel(port: int):
    try:
        return eng_mod.Channel(port)
    except (OSError, RuntimeError):
        return None


class _ToggleableUdpRelay:
    """In-process localhost UDP forwarder supporting instant bidirectional 100% blackhole."""

    def __init__(self, backend_host: str, backend_port: int):
        self.backend = (str(backend_host), int(backend_port))
        self.blackhole = False
        self.packets_forwarded = 0
        self.packets_dropped = 0
        self._stop = False
        self._front = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self._front.bind(('127.0.0.1', _pick_udp_port()))
        self._front.setblocking(False)
        self.port = int(self._front.getsockname()[1])
        self._peers: dict[tuple[str, int], socket.socket] = {}
        self._lock = threading.Lock()
        self._thread = threading.Thread(target=self._run, name='net2-udp-relay', daemon=True)
        self._thread.start()

    def _run(self):
        while not self._stop:
            with self._lock:
                socks = [self._front, *self._peers.values()]
                back_to_client = {sock: addr for addr, sock in self._peers.items()}
            try:
                readable, _, _ = select.select(socks, [], [], 0.04)
            except (OSError, ValueError):
                break
            for sock in readable:
                try:
                    data, addr = sock.recvfrom(65535)
                except OSError:
                    continue
                if sock is self._front:
                    with self._lock:
                        back = self._peers.get(addr)
                        if back is None:
                            back = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
                            back.bind(('127.0.0.1', 0))
                            back.setblocking(False)
                            self._peers[addr] = back
                    if self.blackhole:
                        self.packets_dropped += 1
                    else:
                        try:
                            back.sendto(data, self.backend)
                            self.packets_forwarded += 1
                        except OSError:
                            pass
                else:
                    client_addr = back_to_client.get(sock)
                    if client_addr is None:
                        continue
                    if self.blackhole:
                        self.packets_dropped += 1
                    else:
                        try:
                            self._front.sendto(data, client_addr)
                            self.packets_forwarded += 1
                        except OSError:
                            pass

    def close(self):
        self._stop = True
        self._thread.join(timeout=2.0)
        with self._lock:
            for sock in [self._front, *self._peers.values()]:
                try:
                    sock.close()
                except OSError:
                    pass
            self._peers.clear()


def _launch_soak_client(
    cdir: Path,
    iso_k1: Path,
    iso_k2: Path,
    name: str,
    address: str,
    log_path_base: Path,
    cluster,
    procs: list,
    log_files: list,
    channels: list,
    *,
    lag_ms: int = 0,
    loss_pct: float = 0.0,
    jitter_ms: int = 0,
    startup_timeout: float = 75.0,
):
    for attempt in range(1, 3):
        cport = eng_mod.available_port(socket.SOCK_STREAM)
        cmd = build_client_args(
            cdir / 'engine.exe',
            iso_k1,
            name,
            address,
            visible=False,
            control_port=cport,
            resolution='1024x768',
            display_mode='borderless',
            galaxy_mode='combined',
            start_zone='tar_m02aa',
            k1_dir=iso_k1,
            k2_dir=iso_k2,
            fake_lag_ms=lag_ms,
            fake_loss_pct=loss_pct,
            fake_jitter_ms=jitter_ms,
        )
        log_path = Path(f'{log_path_base}_a{attempt}.log')
        clog = log_path.open('ab')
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
            if cluster is not None:
                cluster.step_all()
            ch = _try_channel(cport)
            if ch is not None:
                channels.append(ch)
                return proc, ch, log_path
            if proc.poll() is not None:
                break
            time.sleep(0.25)
        if proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=5)
            except Exception:
                proc.kill()
    raise TimeoutError(f'Soak client {name} failed control-port startup')


def _close_channel_safely(ch, channels: list):
    if ch in channels:
        channels.remove(ch)
    for fn in (lambda: ch.cmd('quit'), lambda: ch.close()):
        try:
            fn()
        except Exception:
            pass


def _wait_joined_guest(cluster, ch: eng_mod.Channel, prof_path: Path, name: str, class_name: str, gender: str, timeout: float = 80.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        cluster.step_all()
        try:
            st = ch.state() or {}
        except RuntimeError:
            time.sleep(0.20)
            continue
        if st.get('state') == 'joined':
            if not (st.get('guest') or {}).get('sent'):
                prof = ProfileStore(prof_path)
                prio = list(prof.snapshot()['build']['skill_priority'])
                prof.configure({
                    'name': name,
                    'build': {'class_name': class_name, 'gender': gender, 'skill_priority': prio},
                })
                eng_mod.create_guest(ch, prof.snapshot())
            break
        time.sleep(0.22)
    else:
        raise TimeoutError(f'{name} did not reach joined state within {timeout}s')

    poc_h._wait_epoch_ready(cluster, ch, 'tar_m02aa', 'k1', timeout=timeout)


def _client_info(host_ch: eng_mod.Channel, pname: str, daemon=None) -> dict | None:
    net = host_ch.state('netstatus') or {}
    for c in (net.get('clients') or ()):
        g = c.get('guest') or {}
        name = str(g.get('name') or c.get('name') or '')
        if name.lower() == pname.lower():
            raw_items = g.get('items')
            items_count = int(raw_items or 0) if isinstance(raw_items, int) else len(raw_items or ())
            inv_resrefs = []
            if daemon is not None:
                try:
                    inv = daemon._sandbox_op('inventory', pname)
                    inv_resrefs = sorted(str(it.get('resref') or '') for it in (inv.get('items') or ()))
                except RuntimeError:
                    inv_resrefs = []
            return dict(
                cid=int(c.get('id') or 0),
                gid=int(g.get('id') or 0),
                hp=int(g.get('hp') or 0),
                xp=int(g.get('xp') or 0),
                credits=int(g.get('credits') or 0),
                items_count=items_count,
                items=inv_resrefs,
            )
    return None


def _run_profile_soak(
    prof: dict,
    run: Path,
    iso_k1: Path,
    iso_k2: Path,
    eset: dict,
    check,
    include_negative_blackhole: bool = False,
) -> dict:
    pname = prof['name']
    lag_ms = int(prof['lag_ms'])
    loss_pct = float(prof['loss_pct'])
    jitter_ms = int(prof['jitter_ms'])

    prof_dir = run / f'profile_{pname}'
    cluster_dir = prof_dir / 'cluster-state'
    cluster_dir.mkdir(parents=True, exist_ok=True)
    mux_port = _pick_udp_port()

    cfg = sbx_srv.SandboxServerConfig(
        server_name=f'NET-2 Soak ({pname})',
        port=mux_port,
        max_players=8,
        galaxy_mode='combined',
        zone_id='tar_m02aa',
        bot_count=0,
        xp_multiplier=1.0,
        authoritative_vault=True,
        single_port_mux=True,
        allow_player_chat_commands=False,
        idle_shard_ttl_sec=240,
    ).clean()

    procs = []
    log_files = []
    channels = []
    relay = None
    cluster = None
    metrics = dict(
        profile=pname,
        lag_ms=lag_ms,
        loss_pct=loss_pct,
        jitter_ms=jitter_ms,
    )
    try:
        cluster = sbx_clu.SandboxClusterCoordinator(
            ROOT, cluster_dir, cfg, seed=140 + hash(pname) % 50, loopback_only=True, isolated_runtime=True,
        )
        gw = cluster.boot_gateway()
        gw_daemon = gw['daemon']
        gw_host = gw['host']
        addr = f'127.0.0.1:{mux_port}'

        clients = {}
        t_join0 = time.monotonic()
        for spec in CLIENTS_SPEC:
            cdir = prof_dir / spec['tag']
            eng_mod.copy_runtime(eset['join'], cdir)
            proc, ch, clog = _launch_soak_client(
                cdir, iso_k1, iso_k2, spec['name'], addr,
                prof_dir / f"{spec['tag']}_client", cluster, procs, log_files, channels,
                lag_ms=lag_ms, loss_pct=loss_pct, jitter_ms=jitter_ms,
            )
            clients[spec['name']] = dict(spec=spec, cdir=cdir, proc=proc, ch=ch, log=clog)

        for spec in CLIENTS_SPEC:
            ent = clients[spec['name']]
            _wait_joined_guest(
                cluster, ent['ch'], prof_dir / f"{spec['tag']}_prof.json",
                spec['name'], spec['class_name'], spec['gender'], timeout=85.0,
            )
        join_sec = round(time.monotonic() - t_join0, 2)
        metrics['join_4_clients_sec'] = join_sec

        # Pump cluster so [ARRIVAL] starter kits settle BEFORE grant/set_level & vault snapshot
        msys._pump_cluster(cluster, 1.0)

        # Grant legal Lv 6 stats & gear (within hostCheckGuest baseHp <= 30*level+30) so K1<->K2 vault parity holds
        for spec in CLIENTS_SPEC:
            info = _client_info(gw_host, spec['name'])
            assert info is not None and info['cid'] > 0
            gw_daemon._sandbox_op('grant', info['cid'], 12000, 450, 'g_w_vbroswrd01,g_a_clothes01')
            gw_daemon._sandbox_op('set_level', spec['name'], 6)
        gw_daemon._save_players()
        gw_daemon.sync_vault_snapshots()
        msys._pump_cluster(cluster, 1.0)

        join_ok = True
        for spec in CLIENTS_SPEC:
            st = clients[spec['name']]['ch'].state() or {}
            ds = clients[spec['name']]['ch'].state('dumpstate') or {}
            if (
                st.get('state') != 'joined'
                or not st.get('loaded')
                or not (st.get('sheet') or {}).get('valid')
                or (st.get('slot') or {}).get('status') != 'guest'
                or str(ds.get('module') or '').lower() != 'tar_m02aa'
            ):
                join_ok = False
                break
        check(
            f'net2_{pname}_4_clients_join_mux',
            join_ok and cluster._udp_mux is not None,
            dict(join_sec=join_sec, mux_port=mux_port),
        )

        # 2. Concurrent K1 <-> K2 shard transfers (Client 1 & Client 2 to 301nar while 3 & 4 stay on tar_m02aa)
        c1_name, c2_name = CLIENTS_SPEC[0]['name'], CLIENTS_SPEC[1]['name']
        g1 = gw_daemon._find_guest_by_name((gw_host.state('netstatus') or {}).get('clients'), c1_name)
        g2 = gw_daemon._find_guest_by_name((gw_host.state('netstatus') or {}).get('clients'), c2_name)
        assert g1 is not None and g2 is not None
        ok_t1 = cluster.request_player_transfer(gw_daemon, g1, '301nar')
        ok_t2 = cluster.request_player_transfer(gw_daemon, g2, '301nar')
        poc_h._wait_epoch_ready(cluster, clients[c1_name]['ch'], '301nar', 'k2', timeout=90.0)
        poc_h._wait_epoch_ready(cluster, clients[c2_name]['ch'], '301nar', 'k2', timeout=90.0)
        msys._pump_cluster(cluster, 0.8)

        # Confirm Clients 3 & 4 remained joined cleanly on K1 gateway while K2 transfer happened
        c3_mod = str((clients[CLIENTS_SPEC[2]['name']]['ch'].state('dumpstate') or {}).get('module') or '').lower()
        c4_mod = str((clients[CLIENTS_SPEC[3]['name']]['ch'].state('dumpstate') or {}).get('module') or '').lower()

        nar_shard = cluster.shards['301nar']
        nar_daemon, nar_host = nar_shard['daemon'], nar_shard['host']
        nar_g1 = nar_daemon._find_guest_by_name((nar_host.state('netstatus') or {}).get('clients'), c1_name)
        nar_g2 = nar_daemon._find_guest_by_name((nar_host.state('netstatus') or {}).get('clients'), c2_name)
        assert nar_g1 is not None and nar_g2 is not None
        ok_r1 = cluster.request_player_transfer(nar_daemon, nar_g1, 'tar_m02aa')
        ok_r2 = cluster.request_player_transfer(nar_daemon, nar_g2, 'tar_m02aa')
        poc_h._wait_epoch_ready(cluster, clients[c1_name]['ch'], 'tar_m02aa', 'k1', timeout=90.0)
        poc_h._wait_epoch_ready(cluster, clients[c2_name]['ch'], 'tar_m02aa', 'k1', timeout=90.0)
        hsnap = cluster.write_cluster_status().get('health') or {}
        metrics['mux_transfer_matches'] = int(hsnap.get('mux_transfer_matches') or 0)
        metrics['mux_transfer_mismatches'] = int(hsnap.get('mux_transfer_mismatches') or 0)
        metrics['max_step_ms'] = round(float(getattr(cluster, 'max_step_ms', 0.0) or 0.0), 2)
        check(
            f'net2_{pname}_concurrent_k1_k2_transfers',
            ok_t1 and ok_t2 and ok_r1 and ok_r2
            and c3_mod == 'tar_m02aa' and c4_mod == 'tar_m02aa'
            and int(hsnap.get('mux_transfer_matches') or 0) >= 4
            and int(hsnap.get('mux_transfer_mismatches') or 0) == 0,
            dict(c3_mod=c3_mod, c4_mod=c4_mod, mux_matches=hsnap.get('mux_transfer_matches'), mux_mismatches=hsnap.get('mux_transfer_mismatches')),
        )

        # 3. Multi-client combat round replication under profile impairment
        arena = tuple(gw_daemon.districts.get('hub_plaza') or (12.0, 12.0, 0.0))
        for idx, spec in enumerate(CLIENTS_SPEC):
            off = (-1.6 + idx * 0.9, -1.2 if idx % 2 == 0 else 1.2, 0.0)
            gw_daemon._move_guest(spec['name'], (arena[0] + off[0], arena[1] + off[1], arena[2]))
        spawned = gw_daemon._sandbox_op(
            'spawn', 'g_thug01', f'{arena[0]:.2f}', f'{arena[1]:.2f}', f'{arena[2]:.2f}', 1, 0,
        )
        mob_id = int(spawned['id'])
        gw_daemon._sandbox_op('tune_npc', mob_id, 500, 0, 'skirmisher', '-', '-', 8, '0.25')
        msys._pump_cluster(cluster, 0.5)
        for spec in CLIENTS_SPEC:
            try:
                clients[spec['name']]['ch'].cmd(f'coopattack {mob_id}')
            except RuntimeError:
                pass
        combat_hp_dropped = False
        mob_hp_min = 500
        last_attack = time.monotonic()
        deadline = time.monotonic() + 26.0
        while time.monotonic() < deadline:
            cluster.step_all()
            st_mob = gw_daemon._sandbox_op('npc_status', mob_id)
            cur_hp = int(st_mob.get('hp') or 0)
            mob_hp_min = min(mob_hp_min, cur_hp)
            if cur_hp < 500:
                combat_hp_dropped = True
                break
            if time.monotonic() - last_attack >= 3.0:
                last_attack = time.monotonic()
                for spec in CLIENTS_SPEC:
                    try:
                        clients[spec['name']]['ch'].cmd(f'coopattack {mob_id}')
                    except RuntimeError:
                        pass
            time.sleep(0.18)

        # Snapshot coopnetstat across all 4 clients during combat
        netstats_ok = True
        net_drops = {}
        for spec in CLIENTS_SPEC:
            ns = clients[spec['name']]['ch'].state('coopnetstat') or {}
            net_drops[spec['name']] = int(ns.get('snapshotsDropped') or 0)
            if ns.get('state') != 'joined':
                netstats_ok = False
        metrics['combat_mob_hp_min'] = mob_hp_min
        metrics['snapshots_dropped'] = net_drops
        check(
            f'net2_{pname}_multi_client_combat_replication',
            combat_hp_dropped and netstats_ok,
            dict(mob_hp_min=mob_hp_min, net_drops=net_drops),
        )

        # 4. Mid-combat abrupt kill() of Client 2 + Impostor Rejection + rejoinToken Seat Reclaim
        c2_before = _client_info(gw_host, c2_name, daemon=gw_daemon)
        assert c2_before is not None
        p_c2 = clients[c2_name]['proc']
        ch_c2_old = clients[c2_name]['ch']
        p_c2.kill()
        p_c2.wait(timeout=6)
        _close_channel_safely(ch_c2_old, channels)
        msys._pump_cluster(cluster, 0.5)

        # Negative check: duplicate name impostor WITHOUT rejoinToken must be rejected cleanly
        imp_dir = prof_dir / 'c2_impostor'
        eng_mod.copy_runtime(eset['join'], imp_dir)
        imp_port = eng_mod.available_port(socket.SOCK_STREAM)
        imp_cmd = build_client_args(
            imp_dir / 'engine.exe',
            iso_k1,
            c2_name,
            addr,
            visible=False,
            control_port=imp_port,
            resolution='800x600',
            display_mode='borderless',
            galaxy_mode='combined',
            start_zone='tar_m02aa',
            k1_dir=iso_k1,
            k2_dir=iso_k2,
            fake_lag_ms=lag_ms,
            fake_loss_pct=loss_pct,
            fake_jitter_ms=jitter_ms,
        )
        imp_log_path = prof_dir / 'c2_impostor.log'
        imp_clog = imp_log_path.open('ab')
        log_files.append(imp_clog)
        imp_proc = subprocess.Popen(
            imp_cmd, cwd=str(imp_dir), stdout=imp_clog, stderr=subprocess.STDOUT,
            env=dict(os.environ, REONE_COOP_LOOPBACK='1'),
            creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0),
        )
        procs.append(imp_proc)
        imp_rejected = False
        imp_detail = ''
        imp_deadline = time.monotonic() + 35.0
        while time.monotonic() < imp_deadline:
            cluster.step_all()
            rej = eng_mod.parse_client_reject_from_log([imp_dir / 'engine.log', imp_log_path])
            if rej.get('reason') or (imp_proc.poll() is not None):
                imp_rejected = bool(rej.get('reason')) or (imp_proc.poll() != 0)
                imp_detail = rej.get('message') or rej.get('reason') or f'exit={imp_proc.poll()}'
                break
            time.sleep(0.18)
        if imp_proc.poll() is None:
            imp_proc.terminate()
            try:
                imp_proc.wait(timeout=4)
            except Exception:
                imp_proc.kill()

        # Genuine Client 2 relaunch from ORIGINAL c2_dir (preserving coop_rejoin.json token)
        c2_new_proc, c2_new_ch, _ = _launch_soak_client(
            clients[c2_name]['cdir'], iso_k1, iso_k2, c2_name, addr,
            prof_dir / 'c2_rejoin_client', cluster, procs, log_files, channels,
            lag_ms=lag_ms, loss_pct=loss_pct, jitter_ms=jitter_ms,
        )
        _wait_joined_guest(
            cluster, c2_new_ch, prof_dir / f"{CLIENTS_SPEC[1]['tag']}_prof.json",
            c2_name, CLIENTS_SPEC[1]['class_name'], CLIENTS_SPEC[1]['gender'], timeout=85.0,
        )
        c2_after = _client_info(gw_host, c2_name, daemon=gw_daemon)
        try:
            gw_daemon._sandbox_op('kill', mob_id)
        except Exception:
            pass
        check(
            f'net2_{pname}_kill_impostor_reject_and_rejoin_reclaim',
            imp_rejected
            and c2_after is not None
            and int(c2_before['xp']) > 0
            and int(c2_before['credits']) > 0
            and len(c2_before['items']) > 0
            and int(c2_after['hp']) > 0
            and int(c2_after['xp']) == int(c2_before['xp'])
            and int(c2_after['credits']) == int(c2_before['credits'])
            and c2_after['items'] == c2_before['items'],
            dict(
                imp_rejected=imp_rejected,
                imp_detail=imp_detail,
                before=c2_before,
                after=c2_after,
            ),
        )

        # 5. Negative blackhole + 100% FakeLoss checks (run once on clean profile)
        if include_negative_blackhole:
            # 5a. --coop-fake-loss-pct 100 prevents false join cleanly
            loss100_dir = prof_dir / 'c_loss100'
            eng_mod.copy_runtime(eset['join'], loss100_dir)
            lport = eng_mod.available_port(socket.SOCK_STREAM)
            lcmd = build_client_args(
                loss100_dir / 'engine.exe', iso_k1, 'Loss100Probe', addr,
                visible=False, control_port=lport, resolution='800x600',
                galaxy_mode='combined', k1_dir=iso_k1, k2_dir=iso_k2,
                fake_lag_ms=0, fake_loss_pct=100.0, fake_jitter_ms=0,
            )
            llog_path = prof_dir / 'loss100_client.log'
            llog = llog_path.open('ab')
            log_files.append(llog)
            lproc = subprocess.Popen(
                lcmd, cwd=str(loss100_dir), stdout=llog, stderr=subprocess.STDOUT,
                env=dict(os.environ, REONE_COOP_LOOPBACK='1'),
                creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0),
            )
            procs.append(lproc)
            lch = eng_mod.wait_for(lambda: _try_channel(lport), lambda c: c is not None, timeout=35.0)
            channels.append(lch)
            never_joined = True
            t_end = time.monotonic() + 7.5
            while time.monotonic() < t_end:
                cluster.step_all()
                lst = lch.state() or {}
                if lst.get('state') == 'joined':
                    never_joined = False
                    break
                time.sleep(0.25)
            _close_channel_safely(lch, channels)
            if lproc.poll() is None:
                lproc.terminate()
                lproc.wait(timeout=5)
            llog_txt = '\n'.join(
                p.read_text(encoding='utf-8', errors='replace')
                for p in (loss100_dir / 'engine.log', llog_path)
                if p.is_file()
            )
            check(
                'net2_fake_loss_100pct_prevents_join',
                never_joined and ('100.000000% send loss' in llog_txt or '100%' in llog_txt),
                dict(never_joined=never_joined, has_loss_log=('100.000000% send loss' in llog_txt)),
            )

            # 5b. Live connected -> 100% UDP blackhole drops cleanly <= 16s with "Lost the connection to the host."
            relay = _ToggleableUdpRelay('127.0.0.1', mux_port)
            bh_dir = prof_dir / 'c_blackhole'
            eng_mod.copy_runtime(eset['join'], bh_dir)
            bh_proc, bh_ch, bh_log = _launch_soak_client(
                bh_dir, iso_k1, iso_k2, 'BlackholeProbe', f'127.0.0.1:{relay.port}',
                prof_dir / 'blackhole_client', cluster, procs, log_files, channels,
                lag_ms=0, loss_pct=0.0, jitter_ms=0,
            )
            _wait_joined_guest(cluster, bh_ch, prof_dir / 'bh_prof.json', 'BlackholeProbe', 'soldier', 'male', timeout=65.0)
            msys._pump_cluster(cluster, 0.5)

            relay.blackhole = True
            t_bh = time.monotonic()
            dropped_elapsed = None
            max_poll_ms = 0.0
            last_state = {}
            while time.monotonic() - t_bh <= 17.0:
                cluster.step_all()
                p0 = time.monotonic()
                try:
                    last_state = bh_ch.state() or {}
                except RuntimeError:
                    last_state = {}
                max_poll_ms = max(max_poll_ms, (time.monotonic() - p0) * 1000.0)
                if last_state.get('state') in ('reconnecting', 'disconnected'):
                    dropped_elapsed = round(time.monotonic() - t_bh, 2)
                    break
                time.sleep(0.25)

            bh_log_txt = '\n'.join(
                p.read_text(encoding='utf-8', errors='replace')
                for p in (bh_dir / 'engine.log', bh_log)
                if p.is_file()
            )
            lost_msg = str(last_state.get('failure') or '') + ' ' + str(last_state.get('lastNotice') or '')
            has_lost_msg = (
                'lost the connection to the host' in lost_msg.lower()
                or 'connection to the host lost' in lost_msg.lower()
                or 'lost the connection to the host' in bh_log_txt.lower()
            )
            gw_alive = bool((gw_host.state('netstatus') or {}).get('clients') is not None)
            _close_channel_safely(bh_ch, channels)
            if bh_proc.poll() is None:
                bh_proc.terminate()
                bh_proc.wait(timeout=5)
            check(
                'net2_100pct_blackhole_clean_disconnect_within_budget',
                dropped_elapsed is not None
                and dropped_elapsed <= 16.0
                and has_lost_msg
                and max_poll_ms < 1500.0
                and gw_alive
                and relay.packets_dropped > 0,
                dict(
                    dropped_elapsed_s=dropped_elapsed,
                    state_at_drop=last_state.get('state'),
                    max_ctrl_poll_ms=round(max_poll_ms, 1),
                    has_lost_msg=has_lost_msg,
                    packets_dropped=relay.packets_dropped,
                    gw_alive=gw_alive,
                ),
            )
    finally:
        if relay is not None:
            relay.close()
        for ch in list(channels):
            _close_channel_safely(ch, channels)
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

    return metrics


def main() -> int:
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8', errors='replace')
    os.environ['REONE_COOP_LOOPBACK'] = '1'
    VALIDATION_JSON.parent.mkdir(parents=True, exist_ok=True)

    stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    run = ROOT / 'local' / 'player2-engine-runs' / f'{stamp}-net2-impairment-soak'
    run.mkdir(parents=True, exist_ok=True)

    checks = []
    profile_metrics = {}

    def check(name: str, passed, detail=None):
        ok = bool(passed)
        checks.append(dict(name=name, passed=ok, detail=_sanitize_value(detail)))
        print(f"[{'PASS' if ok else 'FAIL'}] {name}: {json.dumps(_sanitize_value(detail), ensure_ascii=False)[:420]}", flush=True)
        return ok

    eset = eng_mod.engine_set(ROOT)
    iso_k1 = msys._build_isolated_game_dir(ROOT / 'test-install', run / 'iso_k1')
    iso_k2 = msys._build_isolated_game_dir(ROOT / 'games' / 'k2', run / 'iso_k2')

    for idx, prof in enumerate(PROFILES):
        profile_metrics[prof['name']] = _run_profile_soak(
            prof, run, iso_k1, iso_k2, eset, check,
            include_negative_blackhole=(idx == 0),
        )

    time.sleep(0.6)
    orphans = _count_engine_processes()
    check('net2_orphan_engine_count_zero', orphans == 0, dict(orphan_engine_count=orphans))

    passed_all = bool(checks) and all(c['passed'] for c in checks)
    sanitized = dict(
        date='2026-12-07',
        suite='NET-2 GNS WAN Lag/Loss/Jitter & Mid-Combat Reconnect Soak',
        all_passed=passed_all,
        passed_count=sum(1 for c in checks if c['passed']),
        total_count=len(checks),
        orphan_engine_count=orphans,
        profiles=_sanitize_value(profile_metrics),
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
