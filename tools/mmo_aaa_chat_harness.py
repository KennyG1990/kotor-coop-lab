"""End-to-End Hidden-Engine Verification Harness for AAA MMO HoloCom Chat Window.

Proves across real `--dedicated` headless shards + 3 live `1920x1080` `engine.exe` clients (`visible=False`):
  1. Interactive HoloCom chat input (`coopchatui open /g`, `channel`, `filter`, `pin`, `hide`, `clear`).
  2. Spatial `Local` (`<= 35m`) proximity chat + negative `65m` isolation check.
  3. Strike `Party` chat + off-party isolation check.
  4. Real live D20 `Combat` log (`AttackBuffer::executeAttack` `[Combat]` line with `(d20 ... vs Def ...)`).
  5. `Server` channel broadcasts.
  6. Multi-shard `Global` (galaxy-wide `tar_m02aa -> tar_m03aa & danm13`) AND `Planet` (same-planet `tar_m02aa -> tar_m03aa` only + negative Dantooine `danm13` exclusion check).
  7. Channel filter toggling + hide/disappear with live unread badge counter (`[HoloChat (N) ^]`) + restore reset.
  8. Captures & inspects 3 `1920x1080` PNGs:
     - `mmo-chat-all-channels-open.png`
     - `mmo-chat-filtered-channels.png`
     - `mmo-chat-hidden-minimal.png`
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
    sandbox_cluster as sbx_clu,
    sandbox_server as sbx_srv,
)
from kotor_player2.profile import ProfileStore  # noqa: E402

ARTIFACT_DIR = Path(os.environ.get('KOTOR_ARTIFACT_DIR') or (ROOT / 'local' / 'artifacts'))
SHOT_ALL_OPEN = ARTIFACT_DIR / 'mmo-chat-all-channels-open.png'
SHOT_FILTERED = ARTIFACT_DIR / 'mmo-chat-filtered-channels.png'
SHOT_HIDDEN = ARTIFACT_DIR / 'mmo-chat-hidden-minimal.png'
SCRATCH_REPORT = ARTIFACT_DIR / 'scratch' / 'mmo_aaa_chat_report.json'


def _chat_ui(ch: eng_mod.Channel, cmd: str = 'status') -> dict:
    return ch.state(f'coopchatui {cmd}')


def _wait_chat_contains(cluster, ch: eng_mod.Channel, needle: str, channel_filter: str | None = None, timeout: float = 12.0) -> dict | None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        mmo_h._pump_cluster(cluster, 0.35)
        st = _chat_ui(ch, 'status')
        for row in st.get('visible') or ():
            if needle in str(row.get('text') or ''):
                if channel_filter is None or row.get('channel') == channel_filter:
                    return row
    return None


def main():
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8', errors='replace')
    os.environ['REONE_COOP_LOOPBACK'] = '1'
    stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    run = ROOT / 'local' / 'player2-engine-runs' / f'{stamp}-aaa-mmo-chat'
    cluster_dir = run / 'cluster-state'
    cluster_dir.mkdir(parents=True, exist_ok=True)

    checks = []

    def check(name, passed, detail=None):
        ok = bool(passed)
        checks.append(dict(name=name, passed=ok, detail=detail))
        print(f"[{'PASS' if ok else 'FAIL'}] {name}: {json.dumps(detail, ensure_ascii=False)[:320]}", flush=True)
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
            server_name='AAA MMO Chat Cluster',
            port=udp_port,
            max_players=16,
            zone_id='tar_m02aa',
            bot_count=0,
            xp_multiplier=1.0,
            authoritative_vault=True,
            jedi_unlock_level=8,
            shard_port_span=14,
            single_port_mux=False,
        ).clean()

        cluster = sbx_clu.SandboxClusterCoordinator(
            ROOT, cluster_dir, cfg,
            seed=2042, loopback_only=True, isolated_runtime=True,
            game_dir=iso_game_dir,
        )
        gw = cluster.boot_gateway()
        gw_daemon = gw['daemon']
        gw_host = gw['host']

        # Pre-boot Taris Lower City (same planet Taris) and Dantooine Enclave (different planet)
        tar_low = cluster.ensure_shard('tar_m03aa')
        dan = cluster.ensure_shard('danm13')
        dan_port = int(dan['port'])

        # Launch 3 live 1920x1080 clients: Alice (tar_m02aa), Bob (tar_m02aa -> tar_m03aa), Cara (danm13)
        specs = [
            dict(name='Alice', tag='c1', cls='soldier', gender='female', addr=f'127.0.0.1:{udp_port}', zone='tar_m02aa'),
            dict(name='Bob', tag='c2', cls='scoundrel', gender='male', addr=f'127.0.0.1:{udp_port}', zone='tar_m02aa'),
            dict(name='Cara', tag='c3', cls='scout', gender='female', addr=f'127.0.0.1:{dan_port}', zone='danm13'),
        ]
        for s in specs:
            cdir = run / s['tag']
            s['dir'] = cdir
            eng_mod.copy_runtime(eset['join'], cdir)
            _p, ch = mmo_h._launch_client_with_retry(
                cdir, iso_game_dir, s['name'], s['addr'],
                ['--width', '1920', '--height', '1080'],
                run / f"{s['tag']}_{s['name']}", cluster, procs, log_files, channels,
            )
            s['ch'] = ch
            eng_mod.wait_for(ch.state, lambda st: st.get('state') == 'joined', timeout=30)
            if not (ch.state().get('guest') or {}).get('sent'):
                prof = ProfileStore(run / f"profile_{s['tag']}.json")
                prio = list(prof.snapshot()['build']['skill_priority'])
                prof.configure({'name': s['name'], 'build': {'class_name': s['cls'], 'gender': s['gender'], 'skill_priority': prio}})
                eng_mod.create_guest(ch, prof.snapshot())
            eng_mod.wait_for(lambda c=ch, z=s['zone']: mmo_h._client_ready(c, z), lambda ok: ok, timeout=45)
            mmo_h._pump_cluster(cluster, 0.7)

        c1, c2, c3 = specs[0]['ch'], specs[1]['ch'], specs[2]['ch']
        c1.cmd('camera third')
        mmo_h._pump_cluster(cluster, 0.6)

        # Normalize chat UI state
        for c in (c1, c2, c3):
            _chat_ui(c, 'clear')
            _chat_ui(c, 'filter all')
            _chat_ui(c, 'hide 0')
            _chat_ui(c, 'pin 1')

        # 1. Input bar open + prefix + channel persistence check
        st_open = _chat_ui(c1, 'open Watching_starport_traffic')
        check('chat_input_box_open_and_text',
              st_open.get('open') is True and st_open.get('text') == 'Watching_starport_traffic',
              st_open)
        _chat_ui(c1, 'channel global')
        check('chat_default_channel_saved', _chat_ui(c1, 'status').get('sendChannel') == 'global', _chat_ui(c1, 'status'))
        _chat_ui(c1, 'close')

        # 2. Local spatial proximity (<= 35m vs 65m negative)
        alice_g = gw_daemon._find_guest_by_name((gw_host.state('netstatus') or {}).get('clients'), 'Alice')
        apos = (alice_g.get('guest') or {}).get('position') or [0.0, 0.0, 0.0]
        gw_daemon._move_guest('Bob', (apos[0] + 10.0, apos[1], apos[2]))
        mmo_h._pump_cluster(cluster, 0.6)
        c1.cmd('coopchatsay local Rally near Upper City cantina door')
        bob_near = _wait_chat_contains(cluster, c2, 'Rally near Upper City cantina door', 'local')
        check('local_within_35m_delivered', bob_near is not None, bob_near)

        gw_daemon._move_guest('Bob', (apos[0] + 68.0, apos[1], apos[2]))
        mmo_h._pump_cluster(cluster, 0.6)
        c1.cmd('coopchatsay local Secret_68m_whisper_test')
        mmo_h._pump_cluster(cluster, 1.5)
        bob_vis = _chat_ui(c2, 'status').get('visible') or []
        check('local_beyond_35m_isolated_negative',
              not any('Secret_68m_whisper_test' in str(r.get('text') or '') for r in bob_vis),
              bob_vis)

        # 3. Party channel (same shard + cross-party exclusion)
        c1.cmd('coopsay !party invite Bob')
        mmo_h._pump_cluster(cluster, 0.7)
        c2.cmd('coopsay !party accept')
        mmo_h._pump_cluster(cluster, 0.7)
        c1.cmd('coopchatsay party Form up by the Taris turbo-lift')
        bob_party = _wait_chat_contains(cluster, c2, 'Form up by the Taris turbo-lift', 'party')
        mmo_h._pump_cluster(cluster, 0.8)
        cara_vis = _chat_ui(c3, 'status').get('visible') or []
        check('party_chat_delivered_and_isolated',
              bob_party is not None and not any('Form up by the Taris turbo-lift' in str(r.get('text') or '') for r in cara_vis),
              dict(bob_party=bob_party, cara_count=len(cara_vis)))

        # 4. Live D20 Combat Log (host AttackBuffer::executeAttack -> MmoChatChannel::Combat)
        gw_daemon._move_guest('Bob', (apos[0] + 2.2, apos[1], apos[2]))
        mmo_h._pump_cluster(cluster, 0.5)
        bob_g = gw_daemon._find_guest_by_name((gw_host.state('netstatus') or {}).get('clients'), 'Bob')
        alice_gid = int((alice_g.get('guest') or {})['id'])
        bob_gid = int((bob_g.get('guest') or {})['id'])
        gw_host.cmd(f'coopduel start {alice_gid} {bob_gid}')
        mmo_h._pump_cluster(cluster, 0.4)
        c1.cmd(f'coopattack {bob_gid}')
        combat_row = _wait_chat_contains(cluster, c1, '(d20 ', 'combat', timeout=16.0)
        try:
            gw_host.cmd('coopduel end')
        except Exception:
            pass
        check('live_combat_d20_log', combat_row is not None and '(d20 ' in str(combat_row.get('text') or ''), combat_row)

        # 5. Server channel broadcast
        gw_daemon._say('[SERVER] Daily Mandalorian & Foundry raid resets in 10m.')
        srv_row = _wait_chat_contains(cluster, c1, 'raid resets in 10m', 'server')
        check('server_channel_broadcast', srv_row is not None, srv_row)

        # 6. Redirect Bob -> tar_m03aa (same planet Taris, different shard) and prove Global vs Planet cross-shard routing!
        bob_entry = gw_daemon._find_guest_by_name((gw_host.state('netstatus') or {}).get('clients'), 'Bob')
        gw_daemon._travel_to_zone('Bob', 'tar_m03aa', guest_entry=bob_entry)
        mmo_h._wait_clients_ready(cluster, [c2], 'tar_m03aa', timeout=45.0)
        _chat_ui(c2, 'clear')
        _chat_ui(c3, 'clear')
        mmo_h._pump_cluster(cluster, 0.8)

        c1.cmd('coopchatsay global LFG Star Forge 4-player Strike Team!')
        bob_g = _wait_chat_contains(cluster, c2, 'LFG Star Forge', 'global', timeout=14.0)
        cara_g = _wait_chat_contains(cluster, c3, 'LFG Star Forge', 'global', timeout=14.0)
        check('global_cross_planet_relay', bob_g is not None and cara_g is not None, dict(bob=bob_g, cara=cara_g))

        c1.cmd('coopchatsay planet Taris Lower City Black Vulkar alert')
        bob_p = _wait_chat_contains(cluster, c2, 'Black Vulkar alert', 'planet', timeout=14.0)
        mmo_h._pump_cluster(cluster, 1.5)
        cara_after_p = _chat_ui(c3, 'status').get('visible') or []
        check('planet_same_planet_only_isolated_from_dantooine',
              bob_p is not None and not any('Black Vulkar alert' in str(r.get('text') or '') for r in cara_after_p),
              dict(bob=bob_p, cara_lines=cara_after_p))

        # 7. Capture 3 x 1920x1080 Screenshots on c1 (Alice) + filter & hide/unread verification!
        _chat_ui(c1, 'filter all')
        _chat_ui(c1, 'pin 1')
        _chat_ui(c1, 'open LFM_Sith_Base_')
        mmo_h._pump_cluster(cluster, 0.5)
        shots['all_open'] = mmo_h._capture_png(c1, specs[0]['dir'], 'chat_all_open', SHOT_ALL_OPEN)
        check('shot_all_open_captured', shots['all_open']['bytes'] > 25000 and max(shots['all_open']['mean_rgb']) > 12, shots['all_open'])
        _chat_ui(c1, 'close')

        # Filter off Combat + Global + Server -> only Planet, Local, Party visible!
        _chat_ui(c1, 'filter combat 0')
        _chat_ui(c1, 'filter global 0')
        _chat_ui(c1, 'filter server 0')
        filt_st = _chat_ui(c1, 'status')
        filt_chs = {str(r.get('channel')) for r in (filt_st.get('visible') or ())}
        check('channel_filter_toggles_hide_excluded',
              not (filt_chs & {'combat', 'global', 'server'}) and len(filt_st.get('visible') or ()) >= 2,
              dict(enabled=filt_st.get('enabled'), shown_channels=sorted(filt_chs)))
        shots['filtered'] = mmo_h._capture_png(c1, specs[0]['dir'], 'chat_filtered', SHOT_FILTERED)
        check('shot_filtered_captured', shots['filtered']['bytes'] > 25000 and max(shots['filtered']['mean_rgb']) > 12, shots['filtered'])

        # Restore all channels, hide window, send 2 new messages -> unread badge increments -> capture -> restore!
        _chat_ui(c1, 'filter all')
        _chat_ui(c1, 'hide 1')
        c2.cmd('coopchatsay global Returning to Taris Upper cantina now')
        gw_daemon._say('[SUPPLY] Republic Medpack crate dropped outside cantina.')
        mmo_h._wait_clients_ready(cluster, [c1], 'tar_m02aa', timeout=10.0)
        deadline = time.monotonic() + 10.0
        hidden_st = {}
        while time.monotonic() < deadline:
            mmo_h._pump_cluster(cluster, 0.4)
            hidden_st = _chat_ui(c1, 'status')
            if int(hidden_st.get('unread') or 0) >= 2:
                break
        check('chat_hidden_counts_unread_messages',
              hidden_st.get('hidden') is True and int(hidden_st.get('unread') or 0) >= 2,
              hidden_st)
        shots['hidden'] = mmo_h._capture_png(c1, specs[0]['dir'], 'chat_hidden_minimal', SHOT_HIDDEN)
        check('shot_hidden_captured', shots['hidden']['bytes'] > 25000 and max(shots['hidden']['mean_rgb']) > 12, shots['hidden'])

        restored_st = _chat_ui(c1, 'hide 0')
        check('chat_restore_clears_unread',
              restored_st.get('hidden') is False and int(restored_st.get('unread') or 0) == 0,
              restored_st)
    finally:
        for ch in channels:
            try:
                ch.cmd('quit')
                ch.close()
            except Exception:
                pass
        if cluster is not None:
            try:
                cluster.shutdown()
            except Exception:
                pass
        for p in procs:
            try:
                if p.poll() is None:
                    p.terminate()
            except Exception:
                pass
        for f in log_files:
            try:
                f.close()
            except Exception:
                pass

    all_ok = all(c['passed'] for c in checks) and len(checks) >= 12
    SCRATCH_REPORT.parent.mkdir(parents=True, exist_ok=True)
    SCRATCH_REPORT.write_text(json.dumps({'ok': all_ok, 'checks': checks, 'shots': shots}, indent=2), encoding='utf-8')
    print(f'SUMMARY: ok={all_ok} passed={sum(c["passed"] for c in checks)}/{len(checks)}', flush=True)
    sys.stdout.flush()
    os._exit(0 if all_ok else 1)


if __name__ == '__main__':
    main()
