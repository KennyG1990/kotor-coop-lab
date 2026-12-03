"""Live multi-process verification of Arma-style Dedicated Real-Time Sandbox Server + Remote Client.

Spawns two independent OS processes over localhost UDP:
  1. `play/fork/host/engine.exe --dedicated --coop-no-pause --coop-host-only-scenes` + `SandboxServerDaemon`
  2. `play/fork/join/engine.exe` remote client joining via `--join 127.0.0.1:<udp>`

Verifies 8 end-to-end checks over real ENet replication + renders & exports client PNG.
"""
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import time

from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'tools'))

from kotor_player2 import engine as eng_mod, sandbox_server as sbx_srv  # noqa: E402
from kotor_player2.profile import ProfileStore  # noqa: E402
from sandbox_client import build_client_args  # noqa: E402
from sandbox_server import build_dedicated_args, wait_for_dedicated_world  # noqa: E402

SCREENSHOT_OUT = Path(os.environ.get('KOTOR_ARTIFACT_DIR') or (ROOT / 'local' / 'artifacts')) / 'dedicated-client-live.png'


def _gear_tpls(gear):
    tpls = set()
    for it in (gear or {}).get('bag') or ():
        if isinstance(it, dict) and it.get('tpl'):
            tpls.add(str(it['tpl']).lower())
    for sl in (gear or {}).get('slots') or ():
        item = (sl or {}).get('item') or {}
        if item.get('tpl'):
            tpls.add(str(item['tpl']).lower())
    return tpls


def _sheet_ids(sheet, key):
    vals = set()
    for x in (sheet or {}).get(key) or ():
        if isinstance(x, dict) and x.get('id') is not None:
            vals.add(int(x['id']))
        elif isinstance(x, int):
            vals.add(x)
    return vals


def main():
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8', errors='replace')
    os.environ['REONE_COOP_LOOPBACK'] = '1'
    stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    run = ROOT / 'local' / 'player2-engine-runs' / f'{stamp}-dedicated-sandbox'
    srv_dir = run / 'server'
    cli_dir = run / 'client'
    srv_state_dir = run / 'server-state'
    srv_state_dir.mkdir(parents=True, exist_ok=True)

    checks = []

    def check(name, passed, info=None):
        ok = bool(passed)
        checks.append(dict(name=name, passed=ok, detail=info))
        print(f"[{'PASS' if ok else 'FAIL'}] {name}: {json.dumps(info, ensure_ascii=False)[:500]}", flush=True)
        return ok

    srv_proc = cli_proc = None
    srv_host = cli = None
    srv_log = cli_log = None
    screenshot_ok = False
    try:
        eset = eng_mod.engine_set(ROOT)
        eng_mod.copy_runtime(eset['host'], srv_dir)
        eng_mod.copy_runtime(eset['join'], cli_dir)
        game_dir = ROOT / 'test-install'

        udp_port = eng_mod.available_port(socket.SOCK_DGRAM)
        if udp_port == 27015:
            raise RuntimeError('Refusing default play port 27015.')
        srv_cport = eng_mod.available_port(socket.SOCK_STREAM)
        cli_cport = eng_mod.available_port(socket.SOCK_STREAM)

        cfg = sbx_srv.SandboxServerConfig(
            port=udp_port,
            zone_id='danm13',
            bot_count=2,
            xp_multiplier=1.0,
            jedi_unlock_level=8,
            camp_respawn_sec=90,
            chest_respawn_sec=240,
        ).clean()

        srv_cmd = build_dedicated_args(srv_dir / 'engine.exe', game_dir, cfg, srv_cport)
        srv_log = (run / 'server.log').open('ab')
        srv_proc = subprocess.Popen(
            srv_cmd,
            cwd=str(srv_dir),
            stdout=srv_log,
            stderr=subprocess.STDOUT,
            env=dict(os.environ, REONE_COOP_LOOPBACK='1'),
            creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0),
        )
        srv_host = eng_mod.wait_for(
            lambda: _try_channel(srv_cport),
            lambda ch: ch is not None,
            timeout=45,
        )
        wait_for_dedicated_world(srv_host, 'danm13', timeout=65)
        daemon = sbx_srv.SandboxServerDaemon(ROOT, srv_host, srv_state_dir, cfg, seed=31)
        boot = daemon.initialize_world()

        # Process 2: Separate Client connecting over UDP
        cli_cmd = build_client_args(
            cli_dir / 'engine.exe',
            game_dir,
            'KaelTester',
            f'127.0.0.1:{udp_port}',
            visible=False,
            control_port=cli_cport,
        )
        cli_log = (run / 'client.log').open('ab')
        cli_proc = subprocess.Popen(
            cli_cmd,
            cwd=str(cli_dir),
            stdout=cli_log,
            stderr=subprocess.STDOUT,
            creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0),
        )
        cli = eng_mod.wait_for(
            lambda: _try_channel(cli_cport),
            lambda ch: ch is not None,
            timeout=45,
        )
        net = eng_mod.wait_for(cli.state, lambda s: s.get('state') == 'joined', timeout=30)
        if not (net.get('guest') or {}).get('sent'):
            profile = ProfileStore(run / 'client-profile.json')
            profile.configure({'name': 'KaelTester'})
            eng_mod.create_guest(cli, profile.snapshot())
        eng_mod.wait_for(
            lambda: (daemon.step(), cli.state())[1],
            lambda s: (s.get('sheet') or {}).get('valid') and s.get('loaded'),
            timeout=40,
        )
        for _ in range(3):
            daemon.step()
            time.sleep(0.3)

        # Check 1: Arma-style Client/Server separation over UDP
        dstat = srv_host.state('dedicated status')
        snet = srv_host.state('netstatus')
        clients = snet.get('clients') or []
        check('Dedicated server running headless and separate client joined over UDP',
              dstat.get('state') == 'running' and dstat.get('module') == 'danm13' and len(clients) == 1,
              dict(dedicated=dstat.get('state'), module=dstat.get('module'), clients=len(clients)))

        # Check 2: Real-Time Combat (No Pause enforced by --coop-no-pause)
        try:
            cli.cmd('cooppause 1')
        except RuntimeError:
            pass
        time.sleep(0.8)
        daemon.step()
        check('Pause blocked in real-time Sandbox Server (--coop-no-pause)',
              not srv_host.state('dumpstate').get('paused') and not cli.state().get('paused'),
              dict(srv_paused=srv_host.state('dumpstate').get('paused'), cli_paused=cli.state().get('paused')))

        # Check 3: Static containers stripped & randomized loot seeded
        check('Static containers stripped and randomized chests seeded',
              daemon.containers_stripped >= 1 and daemon.containers_seeded >= 1,
              dict(stripped=daemon.containers_stripped, seeded=daemon.containers_seeded))

        # Check 4: Hostile camp mobs + 5-phase World Boss spawned & replicated to Client coopdump
        cdump = cli.state('coopdump')
        replicated_ids = {int(o['id']) for o in (cdump.get('objects') or ()) if isinstance(o, dict) and o.get('id')}
        boss_id = daemon.boss['id']
        camp_mobs = [mid for camp in daemon.camps for mid in camp['mobs']]
        check('Hostile camp mobs & 5-phase World Boss replicated to Client',
              bool(boss_id) and boss_id in replicated_ids and any(m in replicated_ids for m in camp_mobs),
              dict(boss_id=boss_id, camp_mobs=len(camp_mobs), replicated_objects=len(replicated_ids)))

        # Check 5: Camp kill grants server-authoritative XP replicated to Guest
        if camp_mobs:
            mob_id = camp_mobs[0]
            try:
                srv_host.cmd(f'selectobjectbyid {int(mob_id)}')
                srv_host.cmd('kill')
            finally:
                srv_host.cmd('selectleader')
            for _ in range(4):
                daemon.step()
                time.sleep(0.35)
        guest_xp = int(((srv_host.state('netstatus').get('clients') or [{}])[0].get('guest') or {}).get('xp') or 0)
        check('Killing camp mob awards XP synchronized to guest',
              guest_xp >= 200,
              dict(guest_xp=guest_xp))

        # Check 6: Negative check — Level-1 player sending !jedi is refused
        cli.cmd('coopsay !jedi')
        for _ in range(5):
            daemon.step()
            time.sleep(0.35)
        kael_rec = daemon.players.get('KaelTester') or {}
        check('Level-8 Trial Gate refuses Level-1 player (!jedi)',
              not kael_rec.get('awakened') and any('Earn Level 8' in e for e in daemon.events),
              dict(awakened=kael_rec.get('awakened'), events=daemon.events[-3:]))

        # Check 7: Promote player to Level 8 (28000 XP), wait for hostSyncGuest replication, pass !jedi Trial -> coopawaken + Saber/Robe
        gid = int((srv_host.state('netstatus')['clients'][0].get('guest') or {})['id'])
        try:
            srv_host.cmd(f'selectobjectbyid {gid}')
            srv_host.cmd('givexp 28000')
        finally:
            srv_host.cmd('selectleader')
        eng_mod.wait_for(
            lambda: int(((srv_host.state('netstatus').get('clients') or [{}])[0].get('guest') or {}).get('xp') or 0),
            lambda xp_val: xp_val >= 28000,
            timeout=8,
        )
        cli.cmd('coopsay !jedi')
        for _ in range(5):
            daemon.step()
            if 'KaelTester' in daemon.trials:
                break
            time.sleep(0.35)
        trial_spawned = 'KaelTester' in daemon.trials
        if trial_spawned:
            champ_id = daemon.trials['KaelTester']['champion_id']
            try:
                srv_host.cmd(f'selectobjectbyid {int(champ_id)}')
                srv_host.cmd('kill')
            finally:
                srv_host.cmd('selectleader')
            for _ in range(5):
                daemon.step()
                time.sleep(0.35)

        deadline = time.monotonic() + 5.0
        sheet, gear_tpls, feat_ids, spell_ids = {}, set(), set(), set()
        while time.monotonic() < deadline:
            sheet = cli.state('coopsheet')
            gear_tpls = _gear_tpls(cli.state('coopgear'))
            feat_ids = _sheet_ids(sheet, 'feats')
            spell_ids = _sheet_ids(sheet, 'powers') | _sheet_ids(sheet, 'spells')
            if 116 in feat_ids and spell_ids and 'g_w_lghtsbr01' in gear_tpls and 'g_a_jedirobe01' in gear_tpls:
                break
            time.sleep(0.3)
        check('Level-8 Trial victory awakens Force, grants Jedi feats, Lightsaber & Robes on Client',
              trial_spawned and daemon.players['KaelTester'].get('awakened')
              and 116 in feat_ids and bool(spell_ids)
              and 'g_w_lghtsbr01' in gear_tpls and 'g_a_jedirobe01' in gear_tpls,
              dict(trial_spawned=trial_spawned, awakened=daemon.players['KaelTester'].get('awakened'),
                   has_force_sensitive=(116 in feat_ids), spells=sorted(spell_ids),
                   has_saber=('g_w_lghtsbr01' in gear_tpls), has_robe=('g_a_jedirobe01' in gear_tpls)))

        # Check 8: 5-Phase World Boss Enrage + Final Kill drops Raid Unique Loot on Client
        srv_host.cmd(f'setvitals hp=5 @{int(boss_id)}')
        daemon.step()
        phase_triggered = daemon.boss['phase'] == 4
        # Burn remaining phases to final kill
        for _ in range(4):
            cur_id = daemon.boss['id']
            if cur_id is None:
                break
            if daemon.boss['phase'] > 1:
                srv_host.cmd(f'setvitals hp=5 @{int(cur_id)}')
                daemon.step()
            else:
                try:
                    srv_host.cmd(f'selectobjectbyid {int(cur_id)}')
                    srv_host.cmd('kill')
                finally:
                    srv_host.cmd('selectleader')
                daemon.step()
        valid_uniques = {tpl for tpl, _ in sbx_srv.WORLD_BOSS_UNIQUE_LOOT}
        dropped = []
        drop_deadline = time.monotonic() + 5.0
        while time.monotonic() < drop_deadline:
            gear_after_boss = _gear_tpls(cli.state('coopgear'))
            dropped = sorted(gear_after_boss & valid_uniques)
            if dropped:
                break
            time.sleep(0.3)
        check('5-phase World Boss transitions phases & delivers raid unique to Client',
              phase_triggered and daemon.boss_kills >= 1 and bool(dropped),
              dict(phase_triggered=phase_triggered, boss_kills=daemon.boss_kills, raid_loot=dropped))

        # Capture Client live rendered OpenGL view
        cli.cmd('capture dedicated-client-dantooine.tga')
        tgas = list(cli_dir.rglob('dedicated-client-dantooine.tga'))
        if tgas:
            img = Image.open(tgas[0]).convert('RGB')
            SCREENSHOT_OUT.parent.mkdir(parents=True, exist_ok=True)
            img.save(SCREENSHOT_OUT)
            px = list(img.getdata())[::120]
            luma = sum(r + g + b for r, g, b in px) / max(1, len(px) * 3)
            screenshot_ok = img.size[0] >= 320 and luma > 2.0
            check('Captured non-black rendered Remote Client OpenGL view', screenshot_ok,
                  dict(size=img.size, mean_luma=round(luma, 2), png=str(SCREENSHOT_OUT)))
        else:
            check('Captured non-black rendered Remote Client OpenGL view', False, 'TGA missing')

    except Exception as error:
        check('Unhandled exception in dedicated_sandbox_bot_check', False, repr(error))
    finally:
        for ch, cmd_str, proc in ((cli, 'quit', cli_proc), (srv_host, 'dedicated shutdown', srv_proc)):
            if ch is not None:
                try:
                    ch.cmd(cmd_str)
                except Exception:
                    pass
                try:
                    ch.close()
                except Exception:
                    pass
            if proc is not None and proc.poll() is None:
                try:
                    proc.wait(timeout=10)
                except Exception:
                    proc.terminate()
                    proc.wait(timeout=6)
        for h in (cli_log, srv_log):
            if h is not None:
                h.close()
        eng_mod._discard_engine_copies(wait=15)

    passed_n = sum(1 for c in checks if c['passed'])
    failed_n = len(checks) - passed_n
    (run / 'result.json').write_text(json.dumps(dict(passed=passed_n, failed=failed_n, checks=checks), indent=2), encoding='utf-8')
    print(f"RESULT: {passed_n} passed, {failed_n} failed (run={run.name})", flush=True)
    return 0 if failed_n == 0 else 1


def _try_channel(port):
    try:
        return eng_mod.Channel(port)
    except OSError:
        return None


if __name__ == '__main__':
    rc = main()
    sys.stdout.flush()
    os._exit(rc)
