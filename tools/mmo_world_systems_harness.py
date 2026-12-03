"""End-to-End Hidden-Engine Verification Harness for:
1. Native 4K UHD (3840x2160) & Monitor Max Refresh Rate (`displaymodes` + offscreen FBO capture)
2. Synchronized 4-Phase Day/Night Cycle (`Dawn` -> `Day` -> `Dusk` -> `Night`)
3. Hostile NPC Voice Fallback & Styled Overhead Combat Speech Pills
4. Live GitHub Auto-Update + Rolling Restart WITHOUT Client Disconnect (Hanging Banner -> Auto-Rejoin)

All engine instances run strictly isolated (`visible=False`, ephemeral UDP port != 27015,
REONE_COOP_LOOPBACK='1', isolated ProfileStore/temp state dir).
"""
import argparse
import json
from pathlib import Path
import shutil
import socket
import subprocess
import sys
import tempfile
import time

from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from kotor_player2 import engine as eng_mod, sandbox as sandbox_mod  # noqa: E402
from kotor_player2 import sandbox_cluster as sbx_clu, sandbox_server as sbx_srv  # noqa: E402


def _capture_png(ch: eng_mod.Channel, tmp_tga: Path, out_png: Path, label: str = '') -> tuple:
    if tmp_tga.exists():
        tmp_tga.unlink()
    ch.cmd(f'capture {tmp_tga}')
    deadline = time.monotonic() + 10.0
    while not tmp_tga.exists() and time.monotonic() < deadline:
        time.sleep(0.08)
    if not tmp_tga.exists():
        raise RuntimeError(f'Capture did not produce {tmp_tga}')
    with Image.open(tmp_tga) as im:
        rgb = im.convert('RGB')
        w, h = rgb.size
        samples = list(rgb.getdata())[::max(1, (w * h) // 5000)]
        mr = sum(p[0] for p in samples) / max(1, len(samples))
        mg = sum(p[1] for p in samples) / max(1, len(samples))
        mb = sum(p[2] for p in samples) / max(1, len(samples))
        if label:
            draw = ImageDraw.Draw(rgb)
            draw.rectangle((14, 14, min(w - 14, 14 + len(label) * 9 + 24), 48), fill=(10, 14, 24))
            draw.text((24, 23), label, fill=(240, 245, 255))
        rgb.save(out_png)
    return dict(width=w, height=h, mean_rgb=[round(mr, 2), round(mg, 2), round(mb, 2)])


def _compose_grid(tiles: list, out_path: Path, cols: int = 2, tile_size: tuple = (640, 360)):
    tw, th = tile_size
    hdr_h = 34
    rows = (len(tiles) + cols - 1) // cols
    sheet = Image.new('RGB', (tw * cols, (th + hdr_h) * rows), (10, 12, 18))
    draw = ImageDraw.Draw(sheet)
    for idx, (img_path, title) in enumerate(tiles):
        r, c = divmod(idx, cols)
        x0 = c * tw
        y0 = r * (th + hdr_h)
        draw.rectangle((x0, y0, x0 + tw - 1, y0 + hdr_h - 1), fill=(14, 18, 30))
        draw.text((x0 + 14, y0 + 10), title, fill=(255, 224, 128))
        with Image.open(img_path) as im:
            resized = im.convert('RGB').resize((tw, th), Image.Resampling.LANCZOS)
        sheet.paste(resized, (x0, y0 + hdr_h))
    sheet.save(out_path)


def _step_cluster_for(cluster: sbx_clu.SandboxClusterCoordinator, seconds: float):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        cluster.step_all()
        time.sleep(0.18)


def run_verification(out_dir: Path) -> dict:
    out_dir.mkdir(parents=True, exist_ok=True)
    game_dir = ROOT / 'test-install'
    eset = eng_mod.engine_set(ROOT)
    results = {}

    with tempfile.TemporaryDirectory() as tmp:
        troot = Path(tmp)
        repo_bare = troot / 'remote.git'
        seed_repo = troot / 'seed'
        srv_repo = troot / 'srv_repo'

        # Local git repo + bare upstream so auto-update runs real git ls-remote & merge --ff-only
        subprocess.run(['git', 'init', '--bare', str(repo_bare)], check=True, capture_output=True)
        subprocess.run(['git', 'clone', str(repo_bare), str(seed_repo)], check=True, capture_output=True)
        subprocess.run(['git', '-C', str(seed_repo), 'checkout', '-b', 'main'], check=True, capture_output=True)
        subprocess.run(['git', '-C', str(seed_repo), 'config', 'user.email', 'mmo@test.local'], check=True)
        subprocess.run(['git', '-C', str(seed_repo), 'config', 'user.name', 'MMOBot'], check=True)
        (seed_repo / 'BUILD_TAG.txt').write_text('patch-1.0\n', encoding='utf-8')
        subprocess.run(['git', '-C', str(seed_repo), 'add', 'BUILD_TAG.txt'], check=True)
        subprocess.run(['git', '-C', str(seed_repo), 'commit', '-m', 'patch-1.0'], check=True, capture_output=True)
        subprocess.run(['git', '-C', str(seed_repo), 'push', '-u', 'origin', 'main'], check=True, capture_output=True)
        subprocess.run(['git', 'clone', '-b', 'main', str(repo_bare), str(srv_repo)], check=True, capture_output=True)
        subprocess.run(['git', '-C', str(srv_repo), 'config', 'user.email', 'srv@test.local'], check=True)
        subprocess.run(['git', '-C', str(srv_repo), 'config', 'user.name', 'SrvBot'], check=True)

        udp_port = eng_mod.available_port(socket.SOCK_DGRAM)
        while udp_port == 27015:
            udp_port = eng_mod.available_port(socket.SOCK_DGRAM)

        cfg = sbx_srv.SandboxServerConfig(
            zone_id='danm14aa',
            port=udp_port,
            max_players=16,
            bot_count=0,
            day_night_cycle_sec=1200.0,
            initial_world_hour=12.5,
            auto_update_enabled=False,
            github_repo='local/mmo-patch',
            github_branch='main',
            github_remote_url=str(repo_bare),
        ).clean()

        cluster_dir = troot / 'cluster'
        cluster = sbx_clu.SandboxClusterCoordinator(
            ROOT, cluster_dir, cfg, loopback_only=True, isolated_runtime=True,
        )
        # Swap updater target repo onto isolated temporary repo clone
        from kotor_player2 import github_updater as upd_mod
        cluster.updater = upd_mod.GitHubUpdateManager(
            srv_repo,
            github_repo='local/mmo-patch',
            branch='main',
            remote_url=str(repo_bare),
        )

        client_proc = None
        client_log = None
        client_ch = None
        try:
            cluster.boot_gateway()
            cdir = troot / 'client_aria'
            eng_mod.copy_runtime(eset['join'], cdir)
            c_ctrl = eng_mod.available_port(socket.SOCK_STREAM)
            client_cmd = [
                str(cdir / 'engine.exe'),
                '--game', str(game_dir),
                '--hud', 'k1',
                '--coop-mode', 'free',
                '--coop-name', 'Aria',
                '--join', f'127.0.0.1:{udp_port}',
                '--control-port', str(c_ctrl),
                '--width', '1280',
                '--height', '720',
                '--refresh-rate', '0',
                '--borderless', '1',
                '--enhanced', '1',
                '--headless', '1',
                '--run-unfocused', '1',
                '--logsev', '3',
                '--musicvol', '0', '--voicevol', '0', '--soundvol', '0', '--movievol', '0',
            ]
            client_log = (troot / 'client-aria.log').open('wb')
            client_proc = subprocess.Popen(
                client_cmd, cwd=str(cdir), stdout=client_log, stderr=subprocess.STDOUT,
                creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0),
            )
            deadline = time.monotonic() + 35.0
            while time.monotonic() < deadline:
                if client_proc.poll() is not None:
                    raise RuntimeError(f'Client exited early: {client_proc.returncode}')
                try:
                    client_ch = eng_mod.Channel(c_ctrl)
                    break
                except OSError:
                    time.sleep(0.25)
            if client_ch is None:
                raise TimeoutError('Client control port never opened.')

            deadline = time.monotonic() + 45.0
            joined_ok = False
            guest_created = False
            while time.monotonic() < deadline:
                cluster.step_all()
                st = client_ch.state('dumpstate')
                net = client_ch.state('netstatus')
                if not guest_created and net.get('state') == 'joined':
                    if not (net.get('guest') or {}).get('sent'):
                        try:
                            client_ch.cmd('coopnewguest 0 Aria')
                        except RuntimeError:
                            pass
                    guest_created = True
                if st.get('module') == 'danm14aa' and net.get('state') == 'joined' and st.get('screen') == 'in_game':
                    joined_ok = True
                    break
                time.sleep(0.25)
            if not joined_ok:
                raise TimeoutError('Client did not join danm14aa in time.')
            _step_cluster_for(cluster, 1.0)

            # 1. Native 4K UHD (3840x2160) & displaymodes enumeration
            dm_lines = client_ch.cmd('displaymodes').get('output') or []
            dm_json = json.loads(dm_lines[-1]) if dm_lines else {}
            client_ch.cmd('gfx resolution 3840x2160@0')
            _step_cluster_for(cluster, 0.8)
            gfx_lines = client_ch.cmd('gfx').get('output') or []
            gfx_state = json.loads(gfx_lines[-1]) if gfx_lines else {}
            png_4k = out_dir / 'mmo-4k-uhd-capture.png'
            meta_4k = _capture_png(client_ch, troot / 'cap4k.tga', png_4k)
            assert meta_4k['width'] == 3840 and meta_4k['height'] == 2160, meta_4k
            assert max(meta_4k['mean_rgb']) > 12.0, f'4K frame appears black: {meta_4k}'
            results['uhd_4k'] = dict(capture=meta_4k, gfx=gfx_state, displaymodes_count=len(dm_json.get('modes') or ()), desktop_max_hz=dm_json.get('maxRefreshRate'))
            client_ch.cmd('gfx resolution 1280x720@0')
            _step_cluster_for(cluster, 0.5)

            # 2. Synchronized 4-Phase Day/Night Cycle
            client_ch.cmd('gfx atmosphere 1')
            daemon = cluster.shards['danm14aa']['daemon']
            phase_tiles = []
            phase_stats = {}
            for pname, hr in (('Dawn (06:00)', 6.0), ('Midday (12:30)', 12.5), ('Golden Dusk (18:15)', 18.25), ('Starlit Night (00:30)', 0.5)):
                daemon.broadcast_world_clock(hr, enabled=True)
                _step_cluster_for(cluster, 0.75)
                tile_png = troot / f"phase_{pname.split()[0].lower()}.png"
                st_tile = _capture_png(client_ch, troot / f"cap_{pname.split()[0].lower()}.tga", tile_png)
                phase_tiles.append((tile_png, f'Dantooine {pname}'))
                phase_stats[pname] = st_tile
            png_dn = out_dir / 'mmo-day-night-4phase.png'
            _compose_grid(phase_tiles, png_dn, cols=2, tile_size=(640, 360))
            day_rgb = phase_stats['Midday (12:30)']['mean_rgb']
            night_rgb = phase_stats['Starlit Night (00:30)']['mean_rgb']
            dusk_rgb = phase_stats['Golden Dusk (18:15)']['mean_rgb']
            assert sum(abs(a - b) for a, b in zip(day_rgb, night_rgb)) > 15.0, (day_rgb, night_rgb)
            assert dusk_rgb[0] > night_rgb[0], (dusk_rgb, night_rgb)
            results['day_night'] = phase_stats

            # Restore Noon for crisp combat & restart captures
            daemon.broadcast_world_clock(12.5, enabled=True)
            _step_cluster_for(cluster, 0.5)

            # 3. Hostile NPC Voice Fallback + Styled Overhead Combat Speech
            host_ch = cluster.shards['danm14aa']['host']
            host_net = host_ch.state('netstatus')
            aria_entry = next((c for c in (host_net.get('clients') or ()) if (c.get('guest') or {}).get('name') == 'Aria'), {})
            aria_pos = (aria_entry.get('guest') or {}).get('position')
            assert isinstance(aria_pos, (list, tuple)) and len(aria_pos) >= 3, f'Missing Aria guest position: {host_net}'
            aria_host_id = int((aria_entry.get('guest') or {}).get('id') or 0)
            c_dump = client_ch.state('dumpstate 80')
            c_controlled = int((client_ch.state('coopdump') or {}).get('controlled') or 0)
            import math as _m
            fx, fy = 0.0, 1.0
            for cand in (c_dump.get('nearby') or []):
                cid_cand = int(cand.get('id') or 0)
                cpos = cand.get('pos')
                if cid_cand and cid_cand not in (aria_host_id, c_controlled) and cand.get('type') == 'creature' and isinstance(cpos, (list, tuple)) and len(cpos) >= 2:
                    dx, dy = float(cpos[0]) - float(aria_pos[0]), float(cpos[1]) - float(aria_pos[1])
                    dist = _m.hypot(dx, dy)
                    if 4.0 <= dist <= 28.0:
                        fx, fy = dx / dist, dy / dist
                        break
            sx, sy, sz = float(aria_pos[0]) + fx * 4.2, float(aria_pos[1]) + fy * 4.2, float(aria_pos[2])
            spawned_boss = daemon._spawn_hostile_creature('g_darkjedi005', (sx, sy, sz), boss_buff=True, tier='raid_boss')
            assert spawned_boss and spawned_boss[0], f'Failed to spawn hostile Dark Jedi: {spawned_boss}'
            sith_host_id = int(spawned_boss[0])
            # Nudge Aria slightly toward the Sith so camera + character orient squarely toward him
            try:
                tx, ty = float(aria_pos[0]) + fx * 0.7, float(aria_pos[1]) + fy * 0.7
                client_ch.cmd(f'coopmove {tx:.2f} {ty:.2f} 0')
            except Exception:
                pass
            _step_cluster_for(cluster, 1.0)
            bark_line = 'Strike together if you dare face the Dark Side!'
            host_ch.cmd(f'coopsandbox npc_bark {sith_host_id} 11 2 8.0 {bark_line}')
            _step_cluster_for(cluster, 0.55)
            ib_out = client_ch.cmd('coopsandbox inspect_barks').get('output') or []
            ib_json = json.loads(ib_out[-1]) if ib_out else {}
            assert int(ib_json.get('barksReceived') or 0) >= 1, ib_json
            assert int(ib_json.get('activeSpeechCount') or 0) >= 1, ib_json
            png_bark = out_dir / 'mmo-npc-overhead-bark.png'
            meta_bark = _capture_png(client_ch, troot / 'capbark.tga', png_bark)
            results['npc_bark'] = dict(inspect=ib_json, capture=meta_bark)

            # 4. Live GitHub Auto-Update & Rolling Restart Without Client Disconnect
            pre_png = troot / 'restart_before.png'
            mid_png = troot / 'restart_hang.png'
            post_png = troot / 'restart_after.png'
            _capture_png(client_ch, troot / 'cap_pre.tga', pre_png)
            net_before = client_ch.state('netstatus')
            hnet_before = host_ch.state('netstatus')
            pos_before = (((next((c for c in (hnet_before.get('clients') or ()) if (c.get('guest') or {}).get('name') == 'Aria'), {})).get('guest') or {}).get('position'))

            # Push commit patch-2.0 to remote bare repo
            (seed_repo / 'BUILD_TAG.txt').write_text('patch-2.0\n', encoding='utf-8')
            subprocess.run(['git', '-C', str(seed_repo), 'commit', '-am', 'patch-2.0 auto-update'], check=True, capture_output=True)
            subprocess.run(['git', '-C', str(seed_repo), 'push', 'origin', 'main'], check=True, capture_output=True)

            # Broadcast restart warning & tear down shard while keeping udp_port reserved until capture
            host_ch.cmd('coopsandbox prepare_restart 180 GitHub Patch v2.0 installing...')
            time.sleep(0.55)
            old_shard = cluster.shards.pop('danm14aa')
            cluster._close_shard(old_shard)

            hang_captured = False
            hang_state = {}
            for _ in range(25):
                nst = client_ch.state('netstatus')
                dst = client_ch.state('dumpstate')
                if nst.get('reconnecting') and nst.get('serverRestarting') and dst.get('screen') == 'in_game':
                    time.sleep(0.15)
                    _capture_png(client_ch, troot / 'cap_mid.tga', mid_png)
                    hang_state = nst
                    hang_captured = True
                    break
                time.sleep(0.2)
            assert hang_captured, f'Client did not enter non-disconnecting ServerRestarting state: {client_ch.state("netstatus")}'

            # Apply clean --ff-only update & reboot gateway on exact same UDP port!
            upd_res = cluster.updater.apply_update()
            assert upd_res.get('ok') and upd_res.get('updated'), upd_res
            new_gw = cluster.boot_gateway()
            host_ch = new_gw['host']

            rejoined = False
            rejoin_net = {}
            deadline = time.monotonic() + 45.0
            while time.monotonic() < deadline:
                cluster.step_all()
                rejoin_net = client_ch.state('netstatus')
                dst = client_ch.state('dumpstate')
                if rejoin_net.get('state') == 'joined' and int(rejoin_net.get('hostRestartRejoins') or 0) >= 1 and dst.get('screen') == 'in_game':
                    _step_cluster_for(cluster, 1.0)
                    _capture_png(client_ch, troot / 'cap_post.tga', post_png)
                    rejoined = True
                    break
                time.sleep(0.25)
            assert rejoined, f'Client did not auto-rejoin after server reboot: {rejoin_net}'
            hnet_after = host_ch.state('netstatus')
            pos_after = (((next((c for c in (hnet_after.get('clients') or ()) if (c.get('guest') or {}).get('name') == 'Aria'), {})).get('guest') or {}).get('position'))
            assert (srv_repo / 'BUILD_TAG.txt').read_text(encoding='utf-8').strip() == 'patch-2.0'

            png_restart = out_dir / 'mmo-server-restart-hang-and-rejoin.png'
            _compose_grid(
                [
                    (pre_png, '1. Connected In-Game (Patch 1.0)'),
                    (mid_png, '2. Server Updating - Holding Connection'),
                    (post_png, '3. Auto-Rejoined (Patch 2.0) - Zero Disconnect'),
                ],
                png_restart,
                cols=3,
                tile_size=(640, 360),
            )
            results['auto_update_restart'] = dict(
                update=upd_res,
                hang_state=dict(reconnecting=hang_state.get('reconnecting'), serverRestarting=hang_state.get('serverRestarting'), message=hang_state.get('serverRestartMessage')),
                rejoin_state=dict(state=rejoin_net.get('state'), hostRestartRejoins=rejoin_net.get('hostRestartRejoins')),
                pos_before=pos_before,
                pos_after=pos_after,
                guest_xp_before=(net_before.get('guest') or {}).get('xp'),
                guest_xp_after=(rejoin_net.get('guest') or {}).get('xp'),
            )
            results['ok'] = True
            return results
        finally:
            if client_ch is not None:
                try:
                    client_ch.cmd('quit')
                except Exception:
                    pass
                try:
                    client_ch.close()
                except Exception:
                    pass
            if client_proc is not None and client_proc.poll() is None:
                try:
                    client_proc.wait(timeout=8)
                except subprocess.TimeoutExpired:
                    client_proc.terminate()
                    try:
                        client_proc.wait(timeout=4)
                    except Exception:
                        client_proc.kill()
            if client_log is not None:
                client_log.close()
            cluster.shutdown()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--out-dir', required=True, help='Output directory for the 4 visual proof PNGs.')
    args = parser.parse_args()
    res = run_verification(Path(args.out_dir))
    print(json.dumps(res, indent=2), flush=True)
    return 0 if res.get('ok') else 1


if __name__ == '__main__':
    sys.exit(main())
