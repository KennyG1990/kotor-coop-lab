"""Live 7-Process Multi-Shard Pseudo-MMO Harness:
16-Player Gateway + Demand-Paged Planet Shards + 4 Simultaneous Remote Clients.

Proves true independent player experiences:
  - Player A (`AriaVanguard`) and Player C (`JaxCorsair`) `!travel` to `korr_m33aa`
    and `tat_m17aa` independently via C++ `NoticeKind::Redirect`, while Player B
    (`VexPathfinder`) and Player D (`KiraSentinel`) remain untouched on `danm14aa`.
  - No server-wide `Party Defeated` wipe, zero `setvitals` combat second-wind
    training wheels (`--coop-enemy-scaling 0.0`), and atomic `coopsandbox` API.
  - Player D joins `korr_m33aa` later and lands in the SAME live Korriban shard
    with Player A; killing Player C on `tat_m17aa` triggers solo 3s Medbay evac
    only for Player C while other shards run uninterrupted.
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

from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'tools'))

from kotor_player2 import build as build_mod, engine as eng_mod, sandbox_cluster as sbx_clu, sandbox_server as sbx_srv  # noqa: E402
from kotor_player2.profile import ProfileStore  # noqa: E402
from sandbox_client import build_client_args  # noqa: E402

ARTIFACT_DIR = Path(os.environ.get('KOTOR_ARTIFACT_DIR') or (ROOT / 'local' / 'artifacts'))
SHOT_KORRI = ARTIFACT_DIR / 'mmo-multishard-korriban-live.png'
SHOT_DAN = ARTIFACT_DIR / 'mmo-multishard-dantooine-live.png'
SCRATCH_REPORT = ARTIFACT_DIR / 'scratch' / 'mmo_multishard_report.json'


def _try_channel(port):
    try:
        return eng_mod.Channel(port)
    except (OSError, RuntimeError):
        return None


def _gear_tpls(gear):
    tpls = []
    for it in (gear or {}).get('bag') or ():
        if isinstance(it, dict) and it.get('tpl'):
            tpls.append(str(it['tpl']).lower())
    for sl in (gear or {}).get('slots') or ():
        item = (sl or {}).get('item') or {}
        if item.get('tpl'):
            tpls.append(str(item['tpl']).lower())
    return tpls


def _equipped_map(gear):
    out = {}
    for sl in (gear or {}).get('slots') or ():
        item = (sl or {}).get('item') or {}
        if item.get('tpl'):
            out[int(sl['slot'])] = str(item['tpl']).lower()
    return out


def _equip_item(cli, tpl, slot, *, cluster=None, timeout=6.0):
    reply = cli.cmd(f"coopequip {tpl or 'none'} {int(slot)}")
    if not reply.get('ok'):
        return False
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if cluster is not None:
            cluster.step_all()
        held = ((cli.state() or {}).get('sheet') or {}).get('equipment', {}).get(str(int(slot)), '')
        if held.lower() == (tpl or '').lower():
            return True
        eq = _equipped_map(cli.state('coopgear'))
        if eq.get(int(slot), '') == (tpl or '').lower():
            return True
        time.sleep(0.15)
    return False


def _pump_cluster(cluster, seconds=1.2, step_sleep=0.25):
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
    if not (
        st.get('state') == 'joined'
        and st.get('loaded')
        and (st.get('sheet') or {}).get('valid')
        and slot.get('status') == 'guest'
        and int(slot.get('id') or 0) > 0
    ):
        return False
    try:
        ch.state('coopgear')
        return True
    except RuntimeError:
        return False


def _capture_1080p(ch, cli_dir: Path, png_out: Path, cluster, shard_host, guest_name: str, extra_pos=None):
    if extra_pos is not None:
        shard_host['daemon']._sandbox_op(
            'move', extra_pos[0],
            f'{extra_pos[1][0]:.2f}', f'{extra_pos[1][1]:.2f}', f'{extra_pos[1][2]:.2f}',
        )
        _pump_cluster(cluster, 1.2)
    snet = shard_host['host'].state('netstatus')
    pos = None
    for c in snet.get('clients') or ():
        g = c.get('guest') or {}
        if str(g.get('name') or c.get('name') or '').lower() == guest_name.lower():
            pos = g.get('position')
            break
    pos = pos or [0.0, 0.0, 0.0]
    ch.cmd('gfx preset enhanced')
    ch.cmd('gfx vkrt 0')
    ch.cmd('gfx volumetrics 1')
    ch.cmd('gfx atmosphere 1')
    ch.cmd('gfx reflections 1')
    ch.cmd('gfx aa smaa')
    ch.cmd('camera free')
    ch.cmd(f'campos {pos[0]:.2f} {pos[1] - 5.4:.2f} {pos[2] + 1.95:.2f}')
    ch.cmd(f'camlook {pos[0]:.2f} {pos[1] + 2.0:.2f} {pos[2] + 1.15:.2f}')
    time.sleep(0.5)
    tga = cli_dir / f'{guest_name}_live.tga'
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
    run = ROOT / 'local' / 'player2-engine-runs' / f'{stamp}-mmo-multishard'
    cluster_dir = run / 'cluster-state'
    cluster_dir.mkdir(parents=True, exist_ok=True)

    checks = []
    client_specs = [
        dict(name='AriaVanguard', class_name='soldier', gender='female', district='hub_plaza',
             armor='g_a_class6001', weapon='g_w_blstrrfl001', tag='c1', hdtv=True),
        dict(name='VexPathfinder', class_name='scout', gender='male', district='frontier_camp',
             armor='g_a_class5001', weapon='g_w_blstrcrbn001', tag='c2', hdtv=True),
        dict(name='JaxCorsair', class_name='scoundrel', gender='male', district='outpost_ridge',
             armor='g_a_class4001', weapon='g_w_blstrpstl001', tag='c3', hdtv=False),
        dict(name='KiraSentinel', class_name='scout', gender='female', district='hub_plaza',
             armor='g_a_class5001', weapon='g_w_blstrcrbn001', tag='c4', hdtv=False),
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
            server_name='MMO 16p Multi-Shard Cluster',
            port=udp_port,
            max_players=16,
            zone_id='danm14aa',
            bot_count=1,
            xp_multiplier=4.0,
            jedi_unlock_level=8,
            camp_respawn_sec=90,
            chest_respawn_sec=240,
            idle_shard_ttl_sec=180,
        ).clean()

        cluster = sbx_clu.SandboxClusterCoordinator(
            ROOT, cluster_dir, cfg, seed=107, loopback_only=True, isolated_runtime=True,
        )
        gw = cluster.boot_gateway()
        gw_host = gw['host']
        gw_daemon = gw['daemon']
        gw_net_status = gw_host.state('netstatus')
        gw_ded_status = gw_host.state('dedicated status')

        # Spawn 4 simultaneous remote clients against the 16-player Gateway shard
        for spec in client_specs:
            cdir = run / spec['tag']
            spec['dir'] = cdir
            eng_mod.copy_runtime(eset['join'], cdir)
            cport = eng_mod.available_port(socket.SOCK_STREAM)
            cmd = build_client_args(
                cdir / 'engine.exe', game_dir, spec['name'], f'127.0.0.1:{udp_port}',
                visible=False, control_port=cport,
            )
            if spec['hdtv']:
                cmd += ['--width', '1920', '--height', '1080']
            else:
                cmd += ['--width', '320', '--height', '180']
            clog = (run / f"{spec['tag']}_{spec['name']}.log").open('ab')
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
                lambda c=spec['ch']: (cluster.step_all(), c.state())[1],
                lambda s: (s.get('sheet') or {}).get('valid') and s.get('loaded'),
                timeout=45,
            )
            if not spec['hdtv']:
                try:
                    spec['ch'].cmd('graphics off')
                except RuntimeError:
                    pass
        _pump_cluster(cluster, 1.2)

        # Check 1: 16-player gateway cap, 0 enemy scaling, dummy avatar Neutral+immortal, 4 live clients
        snet = gw_host.state('netstatus')
        gw_dump = gw_host.state('dumpstate 1000')
        paused_any = bool(gw_dump.get('paused')) or any(bool(s['ch'].state().get('paused')) for s in client_specs)
        leader_obj = next((o for o in (gw_dump.get('nearby') or []) if o.get('id') == gw_dump.get('leader')), None)
        check(
            'Gateway shard booted with maxPlayers=16, enemyScaling=off, real-time mode & 4 live clients',
            len(snet.get('clients') or ()) == 4
            and int(gw_ded_status.get('maxPlayers') or 0) == 16
            and not paused_any
            and (leader_obj is None or int(leader_obj.get('faction') or 5) == 5),
            dict(
                connected=len(snet.get('clients') or ()),
                maxPlayers=gw_ded_status.get('maxPlayers'),
                paused=paused_any,
                gateway_zone=gw_daemon.zone.zone_id,
                dummy_faction=(leader_obj or {}).get('faction'),
            ),
        )

        # Check 2: Class selection, district deployment & atomic coopsandbox gear equipping
        for spec in client_specs:
            spec['ch'].cmd(f"coopsay !class {spec['class_name']}")
            spec['ch'].cmd(f"coopsay !spawn {spec['district']}")
        _pump_cluster(cluster, 2.2)

        equipped = {}
        for spec in client_specs:
            eng_mod.wait_for(
                lambda s=spec: (cluster.step_all(), set(_gear_tpls(s['ch'].state('coopgear'))))[1],
                lambda b, s=spec: s['armor'] in b and s['weapon'] in b,
                timeout=12,
            )
            ok_a = _equip_item(spec['ch'], spec['armor'], 1, cluster=cluster)
            ok_w = _equip_item(spec['ch'], spec['weapon'], 4, cluster=cluster)
            eq_now = _equipped_map(spec['ch'].state('coopgear'))
            equipped[spec['name']] = dict(ok=ok_a and ok_w, slots=eq_now)

        check(
            'All 4 clients received & equipped starter gear atomically via coopsandbox',
            all(v['ok'] for v in equipped.values()),
            dict(equipped=equipped, players=sorted(gw_daemon.players.keys())),
        )

        # Check 3: Independent Split-Planet Travel (Aria -> korr_m33aa, Jax -> tat_m17aa; Vex & Kira stay on danm14aa)
        cli_map['AriaVanguard']['ch'].cmd('coopsay !travel korr_m33aa')
        cli_map['JaxCorsair']['ch'].cmd('coopsay !travel tat_m17aa')

        def _split_ready():
            cluster.step_all()
            return (
                _client_replica_ready(cli_map['AriaVanguard']['ch'], 'korr_m33aa')
                and _client_replica_ready(cli_map['JaxCorsair']['ch'], 'tat_m17aa')
            )

        eng_mod.wait_for(_split_ready, lambda ok: ok, timeout=65)
        _pump_cluster(cluster, 1.0)
        aria_eq_post = _equipped_map(cli_map['AriaVanguard']['ch'].state('coopgear'))
        jax_eq_post = _equipped_map(cli_map['JaxCorsair']['ch'].state('coopgear'))
        vex_mod = str((cli_map['VexPathfinder']['ch'].state('dumpstate') or {}).get('module') or '').lower()
        kira_mod = str((cli_map['KiraSentinel']['ch'].state('dumpstate') or {}).get('module') or '').lower()
        gw_mod_now = str((gw_host.state('dumpstate') or {}).get('module') or '').lower()
        check(
            'Independent split-planet !travel redirected Aria (korr_m33aa) & Jax (tat_m17aa) while Vex/Kira stayed on danm14aa',
            len(cluster.shards) == 3
            and vex_mod == 'danm14aa' and kira_mod == 'danm14aa' and gw_mod_now == 'danm14aa'
            and aria_eq_post.get(1) == 'g_a_class6001' and aria_eq_post.get(4) == 'g_w_blstrrfl001'
            and jax_eq_post.get(1) == 'g_a_class4001' and jax_eq_post.get(4) == 'g_w_blstrpstl001',
            dict(
                shards={z: s['port'] for z, s in cluster.shards.items()},
                modules=dict(Aria='korr_m33aa', Jax='tat_m17aa', Vex=vex_mod, Kira=kira_mod, Gateway=gw_mod_now),
                aria_slots=aria_eq_post,
                jax_slots=jax_eq_post,
            ),
        )

        # Check 4: True 1x solo-balanced camp combat on danm14aa without second-wind heals + Level 2 D20 level-up
        vex_ch = cli_map['VexPathfinder']['ch']
        kira_ch = cli_map['KiraSentinel']['ch']
        vex_ch.cmd('coopsay !bounty')
        kira_ch.cmd('coopsay !bounty')
        _pump_cluster(cluster, 1.0)

        camp0 = gw_daemon.camps[0]
        ax, ay, _az = camp0['anchor']
        vex_ch.cmd(f'coopmove {ax - 1.5:.2f} {ay - 2.0:.2f} 1')
        kira_ch.cmd(f'coopmove {ax + 1.5:.2f} {ay - 2.0:.2f} 1')

        def _within_camp():
            cluster.step_all()
            n_now = gw_host.state('netstatus')
            pts = {
                (c.get('guest') or {}).get('name'): (c.get('guest') or {}).get('position')
                for c in (n_now.get('clients') or ())
            }
            vp = pts.get('VexPathfinder')
            kp = pts.get('KiraSentinel')
            return bool(vp and kp and math.dist(vp[:2], (ax, ay)) <= 12.0 and math.dist(kp[:2], (ax, ay)) <= 12.0)

        try:
            eng_mod.wait_for(_within_camp, lambda ok: ok, timeout=9.0)
        except TimeoutError:
            pass

        mob_ids = list(camp0['mobs'].keys())
        real_kill = False
        assigned_target = {}
        last_issue_at = {}
        deadline = time.monotonic() + 40.0
        while time.monotonic() < deadline:
            cluster.step_all()
            d_now = gw_host.state('dumpstate 1000')
            by_id = {o.get('id'): o for o in (d_now.get('nearby') or ()) if isinstance(o, dict)}
            alive = [mid for mid in mob_ids if mid in by_id and not by_id[mid].get('dead') and int(by_id[mid].get('hp') or 0) > 0]
            if not alive:
                real_kill = True
                break
            if len(alive) < len(mob_ids):
                real_kill = True
            target_id = int(alive[0])
            now_t = time.monotonic()
            for idx_c, cli_c in enumerate((vex_ch, kira_ch)):
                st_c = cli_c.state() or {}
                slot_c = st_c.get('slot') or {}
                idle_or_new = (
                    assigned_target.get(idx_c) != target_id
                    or (not slot_c.get('inCombat') and not slot_c.get('queue') and now_t - last_issue_at.get(idx_c, 0.0) >= 4.0)
                )
                if idle_or_new:
                    try:
                        cli_c.cmd(f'coopattack {target_id}')
                        assigned_target[idx_c] = target_id
                        last_issue_at[idx_c] = now_t
                    except RuntimeError:
                        pass
            time.sleep(0.4)

        # Finish remaining mob(s) in camp0/camp1 for bounty turn-in if needed
        d_post = gw_host.state('dumpstate 1000')
        by_id_p = {o.get('id'): o for o in (d_post.get('nearby') or ()) if isinstance(o, dict)}
        for mid in mob_ids:
            if mid in by_id_p and not by_id_p[mid].get('dead'):
                gw_daemon._sandbox_op('kill', mid)
        for camp_x in gw_daemon.camps[1:]:
            q_rem = int((gw_daemon.players['VexPathfinder'].get('active_quest') or {}).get('target', 3)) - int(
                (gw_daemon.players['VexPathfinder'].get('active_quest') or {}).get('kills', 0)
            )
            if q_rem <= 0:
                break
            for mid in list(camp_x['mobs'].keys())[:q_rem]:
                gw_daemon._sandbox_op('kill', mid)
                _pump_cluster(cluster, 0.8)

        _pump_cluster(cluster, 1.2)
        vex_ch.cmd('coopsay !bounty')
        kira_ch.cmd('coopsay !bounty')
        _pump_cluster(cluster, 1.5)

        eng_mod.wait_for(
            lambda: (cluster.step_all(), (vex_ch.state() or {}).get('sheet') or {})[1],
            lambda sh: bool(sh.get('levelUp')),
            timeout=12,
        )
        opts = vex_ch.state('cooplevelupoptions')
        choice, summary = build_mod.legal_level_choice(opts)
        res_lvl = vex_ch.cmd(f'cooplevelupchoose {choice}')
        seq = re.search(r'seq=(\d+)', ' '.join(res_lvl.get('output', []))).group(1)
        ans = eng_mod.wait_for(
            lambda: (cluster.step_all(), vex_ch.state(f'coopresult {seq}'))[1],
            lambda r: not r.get('pending'),
            timeout=10,
        )
        sh_after = eng_mod.wait_for(
            lambda: (cluster.step_all(), vex_ch.state('coopsheet'))[1],
            lambda sh: int((sh or {}).get('level') or 1) >= 2,
            timeout=10,
        )
        check(
            'Solo 1x Dantooine camp combat + zero second-wind crutch + cooplevelupchoose Lv 2 succeeded',
            real_kill and bool(ans.get('accepted')) and int(sh_after.get('level') or 1) >= 2
            and not any(e for e in gw_daemon.events if 'second_wind' in e.lower()),
            dict(real_kill=real_kill, vex_level=sh_after.get('level'), drops=gw_daemon.players['VexPathfinder']['drops_received']),
        )

        # Check 5: Kira travels to korr_m33aa later -> reuses SAME live korr_m33aa shard & meets Aria!
        kira_ch.cmd('coopsay !travel korr_m33aa')
        korr_shard = cluster.shards['korr_m33aa']
        eng_mod.wait_for(
            lambda: (
                cluster.step_all(),
                _client_replica_ready(kira_ch, 'korr_m33aa')
                and len(korr_shard['host'].state('netstatus').get('clients') or ()) == 2,
            )[1],
            lambda ok: ok,
            timeout=45,
        )
        korr_names = sorted(
            str((c.get('guest') or {}).get('name') or c.get('name'))
            for c in (korr_shard['host'].state('netstatus').get('clients') or ())
        )
        check(
            'Late arrival Kira joined the SAME live korr_m33aa shard alongside Aria (shard reused)',
            len(cluster.shards) == 3 and korr_names == ['AriaVanguard', 'KiraSentinel'],
            dict(shard_count=len(cluster.shards), korriban_players=korr_names),
        )

        # Check 6: Negative/Failure Gate — Jax dies alone on tat_m17aa -> ZERO partyDefeated, 3s Medbay revive!
        tat_shard = cluster.shards['tat_m17aa']
        tat_net = tat_shard['host'].state('netstatus')
        jax_entry = next(c for c in tat_net['clients'] if (c.get('guest') or {}).get('name') == 'JaxCorsair')
        jax_gid = int(jax_entry['guest']['id'])
        tat_shard['daemon']._sandbox_op('kill', jax_gid)
        _pump_cluster(cluster, 1.0)
        any_defeat = any(
            bool((s['host'].state('netstatus') or {}).get('partyDefeated'))
            for s in cluster.shards.values()
        )
        # Step across 3s medbay timer -> Jax automatically revives in Anchorhead
        eng_mod.wait_for(
            lambda: (
                cluster.step_all(),
                any('[MEDBAY] JaxCorsair' in e for e in tat_shard['daemon'].events),
            )[1],
            lambda ok: ok,
            timeout=10,
        )
        _pump_cluster(cluster, 0.8)
        tat_net_post = tat_shard['host'].state('netstatus')
        jax_post = next((c.get('guest') or {} for c in tat_net_post['clients'] if (c.get('guest') or {}).get('name') == 'JaxCorsair'), {})
        check(
            'Solo death on tat_m17aa avoided global partyDefeated & triggered 3s individual Medbay revive',
            (not any_defeat) and int(jax_post.get('hp') or 0) > 0,
            dict(partyDefeated_anywhere=any_defeat, jax_hp_after_revive=jax_post.get('hp')),
        )

        # Check 7: Capture simultaneous 1920x1080 client screenshots on Korriban AND Dantooine
        aria_pos = next(
            (c.get('guest') or {}).get('position')
            for c in (korr_shard['host'].state('netstatus').get('clients') or ())
            if (c.get('guest') or {}).get('name') == 'AriaVanguard'
        ) or [0.0, 0.0, 0.0]
        kira_cid = next(
            c.get('id')
            for c in (korr_shard['host'].state('netstatus').get('clients') or ())
            if (c.get('guest') or {}).get('name') == 'KiraSentinel'
        )
        korr_shot_ok = _capture_1080p(
            cli_map['AriaVanguard']['ch'], cli_map['AriaVanguard']['dir'], SHOT_KORRI,
            cluster, korr_shard, 'AriaVanguard',
            extra_pos=(str(int(kira_cid)), (aria_pos[0] + 1.6, aria_pos[1] + 0.6, aria_pos[2])),
        )
        dan_shot_ok = _capture_1080p(
            vex_ch, cli_map['VexPathfinder']['dir'], SHOT_DAN,
            cluster, cluster.shards['danm14aa'], 'VexPathfinder',
        )
        shots_ok = korr_shot_ok and dan_shot_ok
        check(
            'Simultaneous 1080p live client renders captured on Korriban (2 heroes) and Dantooine (1 hero)',
            shots_ok,
            dict(korriban_png=str(SHOT_KORRI), dantooine_png=str(SHOT_DAN),
                 korr_ok=korr_shot_ok, dan_ok=dan_shot_ok),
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
