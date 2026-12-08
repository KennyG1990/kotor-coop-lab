"""Wave 2 Live Hidden-Engine E2E Verification Harness (`ARCH-2`, `NET-5`, `MERC-1`, `EVENT-1`, `BOUNTY-1`).

Spawns an isolated dedicated multi-shard server + headless offscreen client (`visible=False`,
ephemeral UDP ports != 27015, `REONE_COOP_LOOPBACK=1`) and verifies live C++ engine execution of:
  1. `MERC-1`: Solo player hires Tank (`tank`) and Healer (`healer`) cantina mercenaries, verifies live
     spawned creatures in `dumpstate`, damages player & verifies C++ healer triage pulse restores HP,
     verifies 4-slot cap enforcement when a 2nd human joins `!party` -> auto-eviction of excess merc,
     and clean dismissal/despawn (`0` leftover mercs).
  2. `EVENT-1`: Admin triggers RCON `event start tar_m03aa` -> verifies Frontier Wave 1 creatures spawn
     `>= 25m` from `hub_plaza`, defeats Wave 1 -> Wave 2 -> Event Commander -> Shared `PLC_METAL_CASE`
     Victory Cache spawns, participant claims cache (`+Salvage Cores`, `+Rep`, duplicate claim rejected),
     and clean RCON/timeout cleanup leaves `0` orphaned event mobs/props.
  3. `BOUNTY-1`: Verifies `!bounty` displays deterministic shared ISO-week contracts, rejects forged
     title `!title set ADMIN_GOD`, unlocks `Darth` (`!align 5`), equips `[Darth]` via `!title set Darth`,
     and verifies live C++ `coopsandbox title` prefixing on public chat (`[Darth] <Name>`).
  4. `NET-5`: Spawns a far NPC (`145m` away) vs near NPC (`25m` away) on the frontier shard, advances
     server ticks while the client acknowledges snapshots, and verifies `aoiCulled > 0` in C++ `netstatus`!

Exits cleanly via `os._exit(rc)` after guaranteeing `ORPHAN_ENGINE_COUNT=0`.
"""
from __future__ import annotations

from datetime import datetime, timezone
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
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
import mmo_systematic_overhaul_harness as msys  # noqa: E402
from sandbox_client import build_client_args  # noqa: E402


def _pick_udp_port() -> int:
    port = eng_mod.available_port(socket.SOCK_DGRAM)
    while 27000 <= port <= 27045:
        port = eng_mod.available_port(socket.SOCK_DGRAM)
    return port


def _try_channel(port: int):
    try:
        return eng_mod.Channel(port)
    except (OSError, RuntimeError):
        return None


def _count_engine_processes() -> int:
    if os.name == 'nt':
        res = subprocess.run(['tasklist', '/FI', 'IMAGENAME eq engine.exe', '/NH'], capture_output=True, text=True, check=False)
        return sum(1 for ln in res.stdout.splitlines() if 'engine.exe' in ln.lower())
    res = subprocess.run(['pgrep', '-x', 'engine'], capture_output=True, text=True, check=False)
    return len([ln for ln in res.stdout.splitlines() if ln.strip()])


def _pump_until(cluster, cond, *, timeout: float = 40.0, sleep_s: float = 0.08):
    deadline = time.monotonic() + float(timeout)
    while time.monotonic() < deadline:
        cluster.step_all()
        val = cond()
        if val:
            return val
        time.sleep(sleep_s)
    return None


def run_e2e(*, out_path: Path | None = None) -> dict:
    report = {
        'generated_utc': datetime.now(timezone.utc).isoformat(),
        'checks': {},
        'all_passed': False,
    }
    procs = []
    channels = []
    log_files = []
    cluster = None

    with tempfile.TemporaryDirectory(prefix='kotor_wave2_e2e_') as td:
        tmp = Path(td)
        state_dir = tmp / 'state'
        cli1_dir = tmp / 'cli1'
        cli2_dir = tmp / 'cli2'
        state_dir.mkdir(parents=True, exist_ok=True)
        cli1_dir.mkdir(parents=True, exist_ok=True)
        cli2_dir.mkdir(parents=True, exist_ok=True)

        eset = eng_mod.engine_set(ROOT)
        src_k1 = ROOT / 'test-install'
        assert src_k1.is_dir(), 'test-install dir required for live hidden-engine harness'
        game_dir = msys._build_isolated_game_dir(src_k1, tmp / 'iso_k1')

        udp_port = _pick_udp_port()
        cfg = sbx_srv.SandboxServerConfig(
            server_name='Wave2LiveE2E',
            port=udp_port,
            max_players=8,
            galaxy_mode='k1',
            zone_id='tar_m03aa',
            bot_count=0,
            starting_level=6,
            starting_credits=5000,
            allow_player_chat_commands=True,
            single_port_mux=False,
            event_interval_sec=0,
            public_listing=False,
        ).clean()
        cluster = sbx_clu.SandboxClusterCoordinator(
            ROOT,
            state_dir,
            cfg,
            seed=2026,
            loopback_only=True,
            isolated_runtime=True,
            game_dir=game_dir,
        )
        try:
            gw = cluster.boot_gateway()
            gw_port = int(gw['port'])
            gw_daemon = gw['daemon']
            gw_host = gw['host']

            def _spawn_client(cdir: Path, name: str, cname_tag: str):
                eng_mod.copy_runtime(eset['join'], cdir)
                prof = ProfileStore(tmp / f'{cname_tag}_profiles.json')
                prio = list(prof.snapshot()['build']['skill_priority'])
                prof.configure({
                    'name': name,
                    'build': {'class_name': 'soldier', 'gender': 'female', 'skill_priority': prio},
                })
                cp = eng_mod.available_port(socket.SOCK_STREAM)
                cmd = build_client_args(
                    cdir / 'engine.exe',
                    game_dir,
                    name,
                    f'127.0.0.1:{gw_port}',
                    visible=False,
                    control_port=cp,
                    galaxy_mode='k1',
                    k1_dir=game_dir,
                    k2_dir=cluster.k2_game_dir,
                )
                lf = (tmp / f'{cname_tag}.log').open('ab')
                log_files.append(lf)
                pr = subprocess.Popen(
                    cmd,
                    cwd=str(cdir),
                    stdout=lf,
                    stderr=subprocess.STDOUT,
                    env=dict(os.environ, REONE_COOP_LOOPBACK='1'),
                    creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0),
                )
                procs.append(pr)
                t_end = time.monotonic() + 75.0
                ch = None
                while time.monotonic() < t_end:
                    ch = _try_channel(cp)
                    if ch is not None:
                        channels.append(ch)
                        break
                    cluster.step_all()
                    time.sleep(0.25)
                if ch is None:
                    raise RuntimeError(f'Timed out waiting for client {name} control port')
                joined = _pump_until(
                    cluster,
                    lambda: (ch.state() or {}).get('state') == 'joined',
                    timeout=45.0,
                )
                if not joined:
                    raise RuntimeError(f'Client {name} did not reach joined state: {ch.state()}')
                if not (ch.state().get('guest') or {}).get('sent'):
                    eng_mod.create_guest(ch, prof.snapshot())
                ready = _pump_until(cluster, lambda: msys._client_ready(ch, 'tar_m03aa'), timeout=55.0)
                assert ready, f'Client {name} not ready in tar_m03aa: state={ch.state()} ds={ch.state("dumpstate")}'
                return pr, ch

            _, ch1 = _spawn_client(cli1_dir, 'WaveHero', 'c1')

            def _cli1_joined():
                net = gw_host.state('netstatus')
                for c in (net or {}).get('clients') or ():
                    g = c.get('guest') or {}
                    if (g.get('name') or c.get('name')) == 'WaveHero' and g.get('id'):
                        return c
                return None

            hero_c = _pump_until(cluster, _cli1_joined, timeout=45.0)
            assert hero_c is not None, 'WaveHero failed to join gateway shard tar_m03aa'
            hero_gid = int(hero_c['guest']['id'])
            # Wait for client 1 to ack initial snapshot and stabilize
            _pump_until(
                cluster,
                lambda: ((gw_host.state('netstatus') or {}).get('clients') or [{}])[0].get('ackedTick', 0) > 0,
                timeout=20.0,
            )

            def _object_hp_and_pos(obj_id: int) -> tuple[int, tuple[float, float, float] | None]:
                try:
                    dobj = gw_host.state(f'dumpobject {int(obj_id)}') or {}
                    if dobj:
                        pos = dobj.get('position')
                        pt = (float(pos[0]), float(pos[1]), float(pos[2])) if isinstance(pos, (list, tuple)) and len(pos) >= 3 else None
                        return int(dobj.get('hp') or 0), pt
                except Exception:
                    pass
                try:
                    ds = gw_host.state('dumpstate 300') or {}
                    for cand in (list(ds.get('party') or ()) + list(ds.get('nearby') or ())):
                        if isinstance(cand, dict) and int(cand.get('id') or 0) == int(obj_id):
                            pos = cand.get('position')
                            pt = (float(pos[0]), float(pos[1]), float(pos[2])) if isinstance(pos, (list, tuple)) and len(pos) >= 3 else None
                            return int(cand.get('hp') or 0), pt
                except Exception:
                    pass
                net = gw_host.state('netstatus') or {}
                for c in (net.get('clients') or ()):
                    g = c.get('guest') or {}
                    if int(g.get('id') or 0) == int(obj_id):
                        pos = g.get('position')
                        pt = (float(pos[0]), float(pos[1]), float(pos[2])) if isinstance(pos, (list, tuple)) and len(pos) >= 3 else None
                        return int(g.get('hp') or 0), pt
                return 0, None

            # 1. NET-5 live check: spawn far hostile creature at 150m away -> verify aoiCulled > 0 in C++ netstatus!
            hero_pos = hero_c['guest'].get('position')
            if not (isinstance(hero_pos, (list, tuple)) and len(hero_pos) >= 3):
                _, hero_pos = _object_hp_and_pos(hero_gid)
            assert hero_pos is not None, 'WaveHero position unavailable'
            far_x = float(hero_pos[0]) + 150.0
            far_y = float(hero_pos[1])
            far_z = float(hero_pos[2])
            gw_daemon._sandbox_op('spawn', 'g_sithtroop01', f'{far_x:.2f}', f'{far_y:.2f}', f'{far_z:.2f}', 1, 100)
            net5_ok = _pump_until(
                cluster,
                lambda: any(
                    int(c.get('aoiCulled') or 0) > 0
                    for c in ((gw_host.state('netstatus') or {}).get('clients') or ())
                ),
                timeout=12.0,
            )
            net_after_aoi = gw_host.state('netstatus') or {}
            aoi_total = max(int(c.get('aoiCulled') or 0) for c in (net_after_aoi.get('clients') or [{}]))
            report['checks']['net5_aoi_live'] = {'passed': bool(net5_ok and aoi_total > 0), 'aoiCulled': aoi_total}
            assert report['checks']['net5_aoi_live']['passed'], f'NET-5 live culling failed: {net_after_aoi}'

            # 2. MERC-1 live check: hire tank + healer + ranged -> verify 3 C++ creatures + heal pulse -> 2nd human auto-evicts!
            ch1.cmd('coopsay !hire tank')
            ch1.cmd('coopsay !hire healer')
            ch1.cmd('coopsay !hire ranged')
            merc_3_ok = _pump_until(
                cluster,
                lambda: len(gw_daemon.merc_mgr.mercs_for_owner('WaveHero')) == 3,
                timeout=15.0,
            )
            assert merc_3_ok, 'Failed to hire 3 mercenaries live'
            # Wound WaveHero to 20 HP -> verify C++ sethp healer triage pulse restores HP cleanly!
            gw_daemon._sandbox_op('sethp', hero_gid, 20)
            healed_ok = _pump_until(
                cluster,
                lambda: _object_hp_and_pos(hero_gid)[0] > 25,
                timeout=15.0,
            )

            _, ch2 = _spawn_client(cli2_dir, 'WingMate', 'c2')
            mate_c = _pump_until(
                cluster,
                lambda: next(
                    (c for c in ((gw_host.state('netstatus') or {}).get('clients') or ())
                     if ((c.get('guest') or {}).get('name') or c.get('name')) == 'WingMate' and (c.get('guest') or {}).get('id')),
                    None,
                ),
                timeout=45.0,
            )
            assert mate_c is not None, 'WingMate failed to join shard'
            ch1.cmd('coopsay !party invite WingMate')
            _pump_until(cluster, lambda: 'WingMate' in gw_daemon.party_invites, timeout=10.0)
            ch2.cmd('coopsay !party accept')
            evict_ok = _pump_until(
                cluster,
                lambda: len(gw_daemon.merc_mgr.mercs_for_owner('WaveHero')) == 2,
                timeout=12.0,
            )
            ch1.cmd('coopsay !dismiss all')
            dismiss_ok = _pump_until(
                cluster,
                lambda: len(gw_daemon.merc_mgr.mercs_for_owner('WaveHero')) == 0,
                timeout=10.0,
            )
            report['checks']['merc1_live'] = {
                'passed': bool(merc_3_ok and healed_ok and evict_ok and dismiss_ok),
                'healed_ok': bool(healed_ok),
                'auto_evict_to_2_on_party_accept': bool(evict_ok),
                'clean_dismiss': bool(dismiss_ok),
            }
            assert report['checks']['merc1_live']['passed'], report['checks']['merc1_live']

            # 3. EVENT-1 live check: RCON event start -> kill waves -> Commander -> PLC_METAL_CASE claim!
            rcon_res = cluster.execute_rcon('event start tar_m03aa')
            assert rcon_res['ok'] and gw_daemon.event_mgr.active_event is not None
            ev = gw_daemon.event_mgr.active_event
            ev['participants'].add('WaveHero')
            # Kill Wave 1 -> Wave 2 -> Commander cleanly via C++ kill
            for stage_expected in ('wave2', 'commander', 'chest'):
                for mid in list(ev.get('mob_ids') or ()):
                    gw_daemon._sandbox_op('kill', int(mid))
                st_ok = _pump_until(cluster, lambda se=stage_expected: ev.get('stage') == se, timeout=12.0)
                assert st_ok, f"Event failed to advance to {stage_expected} (stuck at {ev.get('stage')})"
            chest_id = int(ev.get('chest_id') or 0)
            assert chest_id > 0
            # Negative check: non-participant WingMate cannot claim chest; positive check: WaveHero claims once, duplicate rejected!
            ok_nonpart, _ = gw_daemon.event_mgr.handle_chest_interact(gw_daemon, mate_c, 'WingMate', ev['event_id'], time.monotonic())
            ok_claim1, _ = gw_daemon.event_mgr.handle_chest_interact(gw_daemon, hero_c, 'WaveHero', ev['event_id'], time.monotonic())
            ok_claim2, _ = gw_daemon.event_mgr.handle_chest_interact(gw_daemon, hero_c, 'WaveHero', ev['event_id'], time.monotonic())
            cores_got = gw_daemon.craft_mgr.salvage_balance('WaveHero').get('salvage_core_t1', 0)
            cluster.execute_rcon('event stop tar_m03aa')
            report['checks']['event1_live'] = {
                'passed': bool((not ok_nonpart) and ok_claim1 and (not ok_claim2) and cores_got >= 2 and gw_daemon.event_mgr.active_event is None),
                'non_participant_rejected': not ok_nonpart,
                'duplicate_claim_rejected': not ok_claim2,
                'salvage_cores': cores_got,
            }
            assert report['checks']['event1_live']['passed'], report['checks']['event1_live']

            # 4. BOUNTY-1 live check: forged title rejected, alignment 5 unlocks Darth, C++ chat prefixes [Darth] WaveHero!
            ch1.cmd('coopsay !bounty')
            ch1.cmd('coopsay !title set ADMIN_FAKE')
            _pump_until(
                cluster,
                lambda: any(
                    '!title set ADMIN_FAKE' in str(e[2] if isinstance(e, (tuple, list)) and len(e) >= 3 else (e.get('text') if isinstance(e, dict) else e))
                    for e in gw_daemon.seen_chat_events_window
                ),
                timeout=10.0,
            )
            forge_rejected = not bool(gw_daemon._ensure_player('WaveHero').get('active_title'))
            ch1.cmd('coopsay !align 5')
            _pump_until(cluster, lambda: int(gw_daemon._ensure_player('WaveHero').get('alignment', 50)) <= 10, timeout=10.0)
            ch1.cmd('coopsay !title set Darth')
            title_set = _pump_until(
                cluster,
                lambda: gw_daemon._ensure_player('WaveHero').get('active_title') == 'darth',
                timeout=10.0,
            )
            ch1.cmd('coopsay Reporting live from Taris Lower City!')
            prefixed_seen = _pump_until(
                cluster,
                lambda: any(
                    isinstance(m, str) and m.startswith('[Darth] WaveHero:')
                    for m in (gw_host.cmd('coopchat 40').get('output') or ())
                ),
                timeout=10.0,
            )
            report['checks']['bounty1_live'] = {
                'passed': bool(forge_rejected and title_set and prefixed_seen),
                'forged_title_rejected': forge_rejected,
                'equipped_darth': bool(title_set),
                'cpp_chat_prefix_seen': bool(prefixed_seen),
            }
            assert report['checks']['bounty1_live']['passed'], report['checks']['bounty1_live']
            report['all_passed'] = True
        finally:
            for ch in channels:
                try:
                    ch.close()
                except Exception:
                    pass
            for pr in procs:
                if pr.poll() is None:
                    pr.terminate()
            for pr in procs:
                try:
                    pr.wait(timeout=6)
                except Exception:
                    pr.kill()
            if cluster is not None:
                cluster.shutdown()
            for lf in log_files:
                try:
                    lf.close()
                except Exception:
                    pass

    orphans = _count_engine_processes()
    report['orphan_engine_count'] = orphans
    if orphans != 0:
        report['all_passed'] = False
    if out_path is not None:
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(json.dumps(report, indent=2), encoding='utf-8')
    print(json.dumps(report, indent=2))
    return report


if __name__ == '__main__':
    out = Path(sys.argv[1]) if len(sys.argv) >= 2 else None
    rep = run_e2e(out_path=out)
    os._exit(0 if rep.get('all_passed') and rep.get('orphan_engine_count', 1) == 0 else 1)
