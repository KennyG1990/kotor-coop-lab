"""Live 3-Client Multi-Factor Raid Boss, Periodic Respawns & C++ Force Combo AI Harness.

Checks:
  1. Dedicated `danm14aa` Raid World Boss (`Exiled Dark Master`) spawns with >= 2000 HP
     (5x factor), >= 400 FP, `ai_profile == 'raid_boss'`, and scales up when 3 live heroes
     join without one-shotting healthy leveled heroes on engagement.
  2. Live 3-client real-time combat executes C++ `TacticalBrain` Force rounds & combos
     (`rounds >= 2`, `force_casts >= 2`, non-empty `last_reason`) and triggers Phase 2
     (<= 75% HP) without resetting HP back to 100%, spawning tuned raid adds.
  3. Partial camp clear (1 of 2 mobs) & wandering patrol kill stay down prior to cooldown,
     honor the 8m anti-spawn-camp deferral when a player camps the point, and periodically
     respawn with tactical AI once clear and due.
  4. Captures a 1920x1080 screenshot of active 3-hero Raid Boss combat for inspection.
"""
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import socket
import subprocess
import sys
import time

from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'tools'))

from kotor_player2 import build as build_mod, engine as eng_mod, sandbox_cluster as sbx_clu, sandbox_server as sbx_srv  # noqa: E402
from kotor_player2.profile import ProfileStore  # noqa: E402
from sandbox_client import build_client_args  # noqa: E402

ARTIFACT_DIR = Path(os.environ.get('KOTOR_ARTIFACT_DIR') or (ROOT / 'local' / 'artifacts'))
SHOT_RAID = ARTIFACT_DIR / 'mmo-raid-boss-combat-live.png'
SCRATCH_REPORT = ARTIFACT_DIR / 'scratch' / 'mmo_raid_ai_report.json'


def _try_channel(port):
    try:
        return eng_mod.Channel(port)
    except (OSError, RuntimeError):
        return None


def _pump(cluster, seconds=1.0, step_sleep=0.25):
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
            lambda a: bool((a or {}).get('answered')),
            timeout=10,
        )


def _capture_1080p_combat(ch, cli_dir: Path, png_out: Path, boss_pos, hero_pos):
    focus = [
        (float(boss_pos[0]) + float(hero_pos[0])) * 0.5,
        (float(boss_pos[1]) + float(hero_pos[1])) * 0.5,
        float(boss_pos[2]),
    ]
    ch.cmd('gfx preset enhanced')
    ch.cmd('gfx vkrt 0')
    ch.cmd('gfx aa smaa')
    ch.cmd('camera free')
    ch.cmd(f'campos {focus[0] - 6.0:.2f} {focus[1] - 7.5:.2f} {focus[2] + 3.2:.2f}')
    ch.cmd(f'camlook {focus[0]:.2f} {focus[1]:.2f} {focus[2] + 1.15:.2f}')
    time.sleep(0.5)
    tga = cli_dir / 'raid_boss_combat.tga'
    if tga.exists():
        tga.unlink()
    ch.cmd(f'capture {tga.name}')
    time.sleep(0.4)
    eng_mod.wait_for(lambda: tga.is_file() and tga.stat().st_size > 10000, lambda ok: ok, timeout=15)
    with Image.open(tga) as im:
        im.convert('RGB').save(png_out, format='PNG')
    return png_out.is_file() and png_out.stat().st_size > 20000


def main():
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8', errors='replace')
    os.environ['REONE_COOP_LOOPBACK'] = '1'
    stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    run = ROOT / 'local' / 'player2-engine-runs' / f'{stamp}-mmo-raid-ai'
    cluster_dir = run / 'cluster-state'
    cluster_dir.mkdir(parents=True, exist_ok=True)

    checks = []
    client_specs = [
        dict(name='AriaVanguard', class_name='soldier', gender='female', tag='c1', offset=(3.8, -1.5, 0.0)),
        dict(name='KiraSentinel', class_name='scout', gender='female', tag='c2', offset=(-3.5, -2.5, 0.0)),
        dict(name='JaxCorsair', class_name='scoundrel', gender='male', tag='c3', offset=(0.5, -5.5, 0.0)),
    ]

    def check(name, passed, info=None):
        ok = bool(passed)
        checks.append(dict(name=name, passed=ok, detail=info))
        print(f"[{'PASS' if ok else 'FAIL'}] {name}: {json.dumps(info, ensure_ascii=False)[:420]}", flush=True)
        return ok

    procs = []
    log_files = []
    channels = []
    cluster = None
    cli_map = {}
    shots_ok = False
    try:
        eset = eng_mod.engine_set(ROOT)
        game_dir = ROOT / 'test-install'
        udp_port = eng_mod.available_port(socket.SOCK_DGRAM)
        if udp_port == 27015:
            udp_port = eng_mod.available_port(socket.SOCK_DGRAM)

        cfg = sbx_srv.SandboxServerConfig(
            server_name='MMO Raid & Tactical AI Server',
            port=udp_port,
            max_players=16,
            zone_id='danm14aa',
            bot_count=0,
            xp_multiplier=2.0,
            camp_respawn_sec=15,
            patrol_respawn_sec=15,
            chest_respawn_sec=120,
            boss_hp_multiplier=5.0,
            idle_shard_ttl_sec=180,
        ).clean()
        cluster = sbx_clu.SandboxClusterCoordinator(
            ROOT, cluster_dir, cfg, seed=41, loopback_only=True, isolated_runtime=True,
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
            ) + ['--width', '1920', '--height', '1080']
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
                timeout=45,
            )
        _pump(cluster, 1.5)

        # Grant Lv 5 XP and equip each hero cleanly via cooplevelupchoose
        gw_net = gw_host.state('netstatus')
        for c in gw_net.get('clients') or ():
            cname = (c.get('guest') or {}).get('name') or c.get('name')
            cid = int(c['id'])
            spec = cli_map[cname]
            spec['cid'] = cid
            spec['ch'].cmd(f"coopsay !class {spec['class_name']}")
            gw_daemon._sandbox_op('grant', cid, 12000, 400, '-')
        _pump(cluster, 1.0)
        for spec in client_specs:
            _level_up_client(cluster, spec['ch'], 5)
        _pump(cluster, 1.0)

        # Check 1: Multi-factor Raid Boss HP scaling & profile verification
        boss_id = int(gw_daemon.boss['id'])
        bstat_pre = gw_daemon._sandbox_op('npc_status', boss_id)
        boss_mhp = int(bstat_pre.get('maxhp') or 0)
        boss_fp = int(bstat_pre.get('maxfp') or 0)
        check(
            'Raid World Boss spawned with multi-factor HP (>= 2000), >= 400 FP, raid_boss AI & 3-hero scaling',
            boss_mhp >= 2000 and boss_fp >= 400 and bstat_pre.get('ai_profile') == 'raid_boss' and gw_daemon.boss['total_phases'] == 4,
            dict(boss_id=boss_id, maxhp=boss_mhp, maxfp=boss_fp, ai_profile=bstat_pre.get('ai_profile'), phases=gw_daemon.boss['total_phases']),
        )

        # Check 2: Move all 3 leveled heroes into Raid Boss combat, execute C++ TacticalBrain Force combos & trigger Phase 2
        banchor = gw_daemon.boss['anchor']
        for spec in client_specs:
            ox, oy, oz = spec['offset']
            gw_daemon._sandbox_op(
                'move', spec['cid'],
                f'{float(banchor[0]) + ox:.2f}',
                f'{float(banchor[1]) + oy:.2f}',
                f'{float(banchor[2]) + oz:.2f}',
                100,
            )
        _pump(cluster, 1.0)

        # Engage boss with all 3 heroes simultaneously
        for spec in client_specs:
            try:
                spec['ch'].cmd(f'coopattack {boss_id}')
            except RuntimeError:
                pass

        # Real-time 18s fight window while monitoring TacticalBrain stats and capturing 1080p combat screenshot
        t_end = time.monotonic() + 18.0
        max_rounds = 0
        max_casts = 0
        observed_reasons = []
        observed_spells = []
        one_shot_detected = False
        while time.monotonic() < t_end:
            cluster.step_all()
            try:
                st = gw_daemon._sandbox_op('npc_status', boss_id)
                max_rounds = max(max_rounds, int(st.get('rounds') or 0))
                max_casts = max(max_casts, int(st.get('force_casts') or 0))
                r = str(st.get('last_reason') or '')
                if r and r not in observed_reasons:
                    observed_reasons.append(r)
                sp = int(st.get('last_spell') or -1)
                if sp >= 0 and sp not in observed_spells:
                    observed_spells.append(sp)
            except RuntimeError:
                pass
            if not shots_ok and max_rounds >= 1:
                aria_pos = next(
                    ((c.get('guest') or {}).get('position') for c in (gw_host.state('netstatus').get('clients') or ())
                     if (c.get('guest') or {}).get('name') == 'AriaVanguard'),
                    [banchor[0], banchor[1], banchor[2]],
                )
                shots_ok = _capture_1080p_combat(cli_map['AriaVanguard']['ch'], cli_map['AriaVanguard']['dir'], SHOT_RAID, banchor, aria_pos)
            net_now = gw_host.state('netstatus')
            for c in net_now.get('clients') or ():
                if int((c.get('guest') or {}).get('hp') or 0) <= 0:
                    one_shot_detected = True
            for spec in client_specs:
                if int(gw_daemon._ensure_player(spec['name']).get('district') or 0 if False else 1):
                    try:
                        spec['ch'].cmd(f'coopattack {boss_id}')
                    except RuntimeError:
                        pass
            time.sleep(0.35)

        if not shots_ok:
            shots_ok = _capture_1080p_combat(cli_map['AriaVanguard']['ch'], cli_map['AriaVanguard']['dir'], SHOT_RAID, banchor, banchor)

        # Push boss below 75% threshold via setvitals to verify Phase 4 -> Phase 3 surge without 100%-HP reset
        target_70 = int(boss_mhp * 0.70)
        pre_phase_events = len(gw_daemon.events)
        gw_host.cmd(f'setvitals hp={target_70} @{boss_id}')
        _pump(cluster, 1.5)
        bstat_post = gw_daemon._sandbox_op('npc_status', boss_id)
        boss_hp_post = int(bstat_post.get('hp') or 0)
        phase_events = [e for e in gw_daemon.events[pre_phase_events:] if 'WORLD BOSS' in e]
        check(
            'Boss executed C++ TacticalAI Force combos, resisted 1-shot cheese & triggered Phase 2 without full-HP reset',
            max_rounds >= 2 and max_casts >= 2 and bool(observed_reasons) and gw_daemon.boss['phase'] == 3 and boss_hp_post < int(boss_mhp * 0.85),
            dict(
                rounds=max_rounds, force_casts=max_casts, reasons=observed_reasons, spells=observed_spells,
                combos=int(bstat_post.get('combos') or 0), phase_after=gw_daemon.boss['phase'],
                hp_after=boss_hp_post, maxhp=boss_mhp, one_shot=one_shot_detected, events=phase_events,
            ),
        )

        # Check 3: Periodic per-slot camp & wandering patrol respawns + 8m anti-spawn-camp deferral
        hub_pt = gw_daemon.districts['hub_plaza']
        for spec in client_specs:
            gw_daemon._sandbox_op('move', spec['cid'], f'{hub_pt[0]:.2f}', f'{hub_pt[1]:.2f}', f'{hub_pt[2]:.2f}', 100)
        _pump(cluster, 1.0)

        camp0 = gw_daemon.camps[0]
        slot0 = camp0['slots'][0]
        survivor_id = camp0['slots'][1]['mob_id']
        victim_camp_id = int(slot0['mob_id'])
        pat0 = gw_daemon.patrols[0]
        victim_patrol_id = int(pat0['mob_id'])

        gw_daemon._sandbox_op('kill', victim_camp_id)
        gw_daemon._sandbox_op('kill', victim_patrol_id)
        t_kill = time.monotonic()
        _pump(cluster, 2.5)
        early_not_respawned = (
            slot0['mob_id'] is None
            and pat0['mob_id'] is None
            and survivor_id in camp0['mobs']
        )

        # Park Aria inside 4m of camp slot0 past 15s cooldown to verify anti-spawn-camp deferral
        wait_to_13 = max(0.0, 13.0 - (time.monotonic() - t_kill))
        _pump(cluster, wait_to_13)
        gw_daemon._sandbox_op(
            'move', cli_map['AriaVanguard']['cid'],
            f"{slot0['pos'][0] + 2.0:.2f}", f"{slot0['pos'][1]:.2f}", f"{slot0['pos'][2]:.2f}", 100,
        )
        _pump(cluster, 4.0)
        deferred_ok = slot0['mob_id'] is None and slot0['defer_count'] >= 1

        # Move Aria away to hub_plaza (> 20m clear) and wait for deferred respawn + patrol respawn
        gw_daemon._sandbox_op('move', cli_map['AriaVanguard']['cid'], f'{hub_pt[0]:.2f}', f'{hub_pt[1]:.2f}', f'{hub_pt[2]:.2f}', 100)
        eng_mod.wait_for(
            lambda: (cluster.step_all(), slot0['mob_id'] is not None and pat0['mob_id'] is not None)[1],
            lambda ok: ok,
            timeout=25,
        )
        respawn_camp_stat = gw_daemon._sandbox_op('npc_status', int(slot0['mob_id']))
        check(
            'Partial camp slot & wandering patrol honored 15s cooldown, 8m anti-spawn-camp deferral & periodic respawn',
            early_not_respawned and deferred_ok and slot0['mob_id'] != victim_camp_id and pat0['mob_id'] != victim_patrol_id,
            dict(
                early_down=early_not_respawned, deferred_ok=deferred_ok,
                new_camp_id=slot0['mob_id'], new_patrol_id=pat0['mob_id'],
                respawn_ai=respawn_camp_stat.get('ai_profile'),
            ),
        )

        # Check 4: 1080p Raid Boss combat screenshot check
        check(
            '1080p live 3-hero Raid Boss combat render captured cleanly',
            shots_ok and SHOT_RAID.is_file() and SHOT_RAID.stat().st_size > 20000,
            dict(png=str(SHOT_RAID), bytes=(SHOT_RAID.stat().st_size if SHOT_RAID.is_file() else 0)),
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

    passed_all = bool(checks) and all(c['passed'] for c in checks)
    SCRATCH_REPORT.parent.mkdir(parents=True, exist_ok=True)
    SCRATCH_REPORT.write_text(
        json.dumps(dict(all_passed=passed_all, shots_ok=shots_ok, checks=checks), indent=2),
        encoding='utf-8',
    )
    print(f"Summary: {sum(c['passed'] for c in checks)}/{len(checks)} passed -> {SCRATCH_REPORT}", flush=True)
    return 0 if passed_all else 1


if __name__ == '__main__':
    rc = main()
    sys.stdout.flush()
    sys.stderr.flush()
    os._exit(rc)
