"""Live 2-Shard 2-Client Adversarial Stress, Breakage & QoL Playtest Harness.

Checks:
  1. 105-line chat ring-buffer flood + malformed/ambiguous command fuzzing (`!`, `!join x`,
     `!joined hidden_beks`, `!travel ???`, `!boguscmd`) causes zero replay storm,
     zero false joins, and zero duplicate command executions.
  2. Multi-shard round-trip state integrity under concurrent writes: Vex travels to
     `tar_m11aa` via friendly alias `!travel hidden beks`, joins `hidden_beks`, while Aria
     concurrently earns XP/saves on `danm14aa`, then Vex returns via `!travel dantooine`
     with `hidden_beks` affiliation and reputation >= 100 intact on `danm14aa`.
  3. Rival conflict guard (`!join exchange` blocks Lv 8 `!jedi`), `!abandon` despawns active
     Trial Champion cleanly, and completing the Trial syncs `maxForce >= 60` in client `coopsheet`.
  4. QoL commands (`!zones hq`, `!boss`, `!where`, `!rest` sanctuary gate & heal, `!unstuck`),
     clustered 2-hero Raid Boss combat (`combos >= 1` via C++ `TacticalBrain`, zero `SpeedMastery(37)`,
     zero 1-shot cheese), and 1920x1080 live render `mmo-adversarial-qol-live.png`.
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
SHOT_QOL = ARTIFACT_DIR / 'mmo-adversarial-qol-live.png'
SCRATCH_REPORT = ARTIFACT_DIR / 'scratch' / 'mmo_adversarial_qol_report.json'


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
            timeout=12,
        )


def _client_ids(host):
    out = {}
    for c in (host.state('netstatus') or {}).get('clients') or ():
        cname = (c.get('guest') or {}).get('name') or c.get('name')
        if cname and c.get('id') is not None:
            out[str(cname)] = int(c['id'])
    return out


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
    tga = cli_dir / 'adversarial_qol_combat.tga'
    if tga.exists():
        tga.unlink()
    ch.cmd(f'capture {tga.name}')
    time.sleep(0.4)
    eng_mod.wait_for(lambda: tga.is_file() and tga.stat().st_size > 10000, lambda ok: ok, timeout=15)
    with Image.open(tga) as im:
        Path(png_out).parent.mkdir(parents=True, exist_ok=True)
        im.convert('RGB').save(png_out, format='PNG')
    return png_out.is_file() and png_out.stat().st_size > 20000


def main():
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8', errors='replace')
    os.environ['REONE_COOP_LOOPBACK'] = '1'
    stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    run = ROOT / 'local' / 'player2-engine-runs' / f'{stamp}-mmo-adversarial-qol'
    cluster_dir = run / 'cluster-state'
    cluster_dir.mkdir(parents=True, exist_ok=True)

    checks = []
    client_specs = [
        dict(name='AriaVanguard', class_name='soldier', gender='female', tag='c1', offset=(2.8, -1.5, 0.0)),
        dict(name='VexPathfinder', class_name='scout', gender='male', tag='c2', offset=(3.6, -2.5, 0.0)),
    ]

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
    shots_ok = False
    try:
        eset = eng_mod.engine_set(ROOT)
        game_dir = ROOT / 'test-install'
        udp_port = eng_mod.available_port(socket.SOCK_DGRAM)
        if udp_port == 27015:
            udp_port = eng_mod.available_port(socket.SOCK_DGRAM)

        cfg = sbx_srv.SandboxServerConfig(
            server_name='MMO Adversarial QoL Test Server',
            port=udp_port,
            max_players=16,
            zone_id='danm14aa',
            bot_count=0,
            xp_multiplier=1.0,
            jedi_unlock_level=8,
            camp_respawn_sec=45,
            patrol_respawn_sec=45,
            chest_respawn_sec=120,
            boss_hp_multiplier=4.0,
            idle_shard_ttl_sec=240,
        ).clean()
        cluster = sbx_clu.SandboxClusterCoordinator(
            ROOT, cluster_dir, cfg, seed=53, loopback_only=True, isolated_runtime=True,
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
                galaxy_mode=cfg.galaxy_mode, k1_dir=game_dir, k2_dir=cluster.k2_game_dir,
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
        id_map = _client_ids(gw_host)
        aria_ch = cli_map['AriaVanguard']['ch']
        vex_ch = cli_map['VexPathfinder']['ch']

        # Check 1: Guest anti-spam rate-limiter + 105-line host ring-buffer wrap & command fuzzing
        for i in range(20):
            aria_ch.cmd(f'coopsay guest_flood_{i}')
        _pump(cluster, 0.8)
        accepted_flood = sum(1 for line in (gw_host.cmd('coopchat 100').get('output') or ()) if 'guest_flood_' in line)
        _pump(cluster, 5.3)  # wait out 5s CoopChatPolicy window

        for bad in ('!', '!join x', '!joined hidden_beks', '!boguscmd'):
            aria_ch.cmd(f'coopsay {bad}')
        vex_ch.cmd('coopsay !travel ???')
        _pump(cluster, 1.2)
        bogus_count_1 = sum(1 for e in gw_daemon.events if "unknown command '!boguscmd'" in e)

        for i in range(105):
            gw_host.cmd(f'coopsay [WORLD] ambient broadcast {i}')
        ring_len = len(gw_host.cmd('coopchat 100').get('output') or ())
        _pump(cluster, 1.2)
        bogus_count_2 = sum(1 for e in gw_daemon.events if "unknown command '!boguscmd'" in e)
        aria_affs_1 = list(gw_daemon._ensure_player('AriaVanguard').get('affiliations') or ())
        join_x_rejected = any("unknown faction 'x'" in e for e in gw_daemon.events)
        aria_mod_1 = str((aria_ch.state('dumpstate') or {}).get('module') or '').lower()
        vex_mod_1 = str((vex_ch.state('dumpstate') or {}).get('module') or '').lower()
        check(
            'Guest anti-spam rate-limit, 105-line ring-buffer wrap & command fuzzing produce zero replay/false joins/crashes',
            accepted_flood <= 5 and ring_len == 100 and (not aria_affs_1)
            and aria_mod_1 == 'danm14aa' and vex_mod_1 == 'danm14aa'
            and bogus_count_1 == 1 and bogus_count_2 == 1 and join_x_rejected,
            dict(accepted_flood=accepted_flood, ring_len=ring_len, aria_affs=aria_affs_1,
                 modules=[aria_mod_1, vex_mod_1], bogus_1=bogus_count_1, bogus_2=bogus_count_2,
                 join_x_rejected=join_x_rejected),
        )

        # Check 2: Multi-shard round-trip state integrity under concurrent writes (via Ebon Hawk cross-planet route)
        vex_ch.cmd('coopsay !travel danm13')
        eng_mod.wait_for(
            lambda: (cluster.step_all(), 'danm13' in cluster.shards and _client_replica_ready(vex_ch, 'danm13'))[1],
            lambda ok: ok,
            timeout=65,
        )
        vex_ch.cmd('coopsay !board')
        eng_mod.wait_for(
            lambda: (cluster.step_all(), 'ebo_m12aa' in cluster.shards and _client_replica_ready(vex_ch, 'ebo_m12aa'))[1],
            lambda ok: ok,
            timeout=65,
        )
        vex_ch.cmd('coopsay !travel tar_m02aa')
        eng_mod.wait_for(
            lambda: (cluster.step_all(), 'tar_m02aa' in cluster.shards and _client_replica_ready(vex_ch, 'tar_m02aa'))[1],
            lambda ok: ok,
            timeout=65,
        )
        vex_ch.cmd('coopsay !travel hidden beks')
        eng_mod.wait_for(
            lambda: (cluster.step_all(), 'tar_m11aa' in cluster.shards and _client_replica_ready(vex_ch, 'tar_m11aa'))[1],
            lambda ok: ok,
            timeout=65,
        )
        _pump(cluster, 5.2)  # clear 5s chat rate-limit before join & return flight
        tar_daemon = cluster.shards['tar_m11aa']['daemon']
        vex_ch.cmd('coopsay !join hidden beks')
        eng_mod.wait_for(
            lambda: (cluster.step_all(), tar_daemon._ensure_player('VexPathfinder'))[1],
            lambda p: 'hidden_beks' in p.get('affiliations', []),
            timeout=15,
        )
        # Concurrent XP/credit write on Gateway for Aria while Vex is away on Hidden Bek HQ
        aria_cid = _client_ids(gw_host)['AriaVanguard']
        gw_daemon._sandbox_op('grant', aria_cid, 32000, 500, '-')
        _pump(cluster, 1.5)
        aria_live_xp = next(
            (int((c.get('guest') or {}).get('xp') or 0)
             for c in (gw_host.state('netstatus').get('clients') or ())
             if (c.get('guest') or {}).get('name') == 'AriaVanguard'),
            0,
        )

        vex_ch.cmd('coopsay !travel tar_m02aa')
        eng_mod.wait_for(
            lambda: (cluster.step_all(), _client_replica_ready(vex_ch, 'tar_m02aa'))[1],
            lambda ok: ok,
            timeout=65,
        )
        vex_ch.cmd('coopsay !board')
        eng_mod.wait_for(
            lambda: (cluster.step_all(), _client_replica_ready(vex_ch, 'ebo_m12aa'))[1],
            lambda ok: ok,
            timeout=65,
        )
        vex_ch.cmd('coopsay !travel dantooine')
        eng_mod.wait_for(
            lambda: (cluster.step_all(), _client_replica_ready(vex_ch, 'danm13'))[1],
            lambda ok: ok,
            timeout=65,
        )
        vex_ch.cmd('coopsay !travel danm14aa')
        eng_mod.wait_for(
            lambda: (cluster.step_all(), _client_replica_ready(vex_ch, 'danm14aa'))[1],
            lambda ok: ok,
            timeout=65,
        )
        _pump(cluster, 1.2)
        prec_vex_rt = gw_daemon._ensure_player('VexPathfinder')
        vex_rep = int((prec_vex_rt.get('reputation') or {}).get('hidden_beks', 0))
        check(
            'Multi-shard round-trip (!travel hidden beks -> join -> !travel dantooine) preserves players.json without clobber',
            'hidden_beks' in (prec_vex_rt.get('affiliations') or ()) and vex_rep >= 100 and aria_live_xp >= 32000,
            dict(affiliations=prec_vex_rt.get('affiliations'), hidden_beks_rep=vex_rep, aria_live_xp=aria_live_xp),
        )
        # Keep Vex safely parked at hub_plaza sanctuary during Check 3 instead of frontier_camp mob packs
        hub_pt = gw_daemon.districts['hub_plaza']
        vex_cid_now = _client_ids(gw_host).get('VexPathfinder')
        if vex_cid_now is not None:
            gw_daemon._sandbox_op('revive', vex_cid_now, f'{float(hub_pt[0]):.2f}', f'{float(hub_pt[1]):.2f}', f'{float(hub_pt[2]):.2f}', 100)
            gw_daemon._ensure_player('VexPathfinder', mark_dirty=True)['district'] = 'hub_plaza'
            _pump(cluster, 0.5)

        # Check 3: Rival conflict guard (!join exchange blocks !jedi), !abandon cleanup, and baseFp >= 60 sync
        id_map = _client_ids(gw_host)
        aria_cid = id_map['AriaVanguard']
        vex_cid = id_map['VexPathfinder']
        _level_up_client(cluster, aria_ch, 8)
        gw_daemon._sandbox_op('grant', vex_cid, 32000, 500, '-')
        _pump(cluster, 1.0)
        _level_up_client(cluster, vex_ch, 8)

        # Burst 3A (3 guest commands <= 5/5s)
        aria_ch.cmd('coopsay !join exchange')
        eng_mod.wait_for(
            lambda: (cluster.step_all(), gw_daemon._ensure_player('AriaVanguard'))[1],
            lambda p: 'the_exchange' in p.get('affiliations', []),
            timeout=15,
        )
        aria_ch.cmd('coopsay !jedi')
        _pump(cluster, 1.2)
        rival_blocked = ('AriaVanguard' not in gw_daemon.trials) and any('[RIVAL CONFLICT]' in e for e in gw_daemon.events)

        aria_ch.cmd('coopsay !leave exchange')
        eng_mod.wait_for(
            lambda: (cluster.step_all(), gw_daemon._ensure_player('AriaVanguard'))[1],
            lambda p: 'the_exchange' not in p.get('affiliations', []),
            timeout=15,
        )
        _pump(cluster, 5.3)  # reset 5s CoopChatPolicy window before Burst 3B

        # Burst 3B (3 guest commands <= 5/5s)
        aria_ch.cmd('coopsay !jedi')
        eng_mod.wait_for(
            lambda: (cluster.step_all(), 'AriaVanguard' in gw_daemon.trials)[1],
            lambda ok: ok,
            timeout=15,
        )
        first_champ = int(gw_daemon.trials['AriaVanguard']['champion_id'])
        aria_ch.cmd('coopsay !abandon')
        eng_mod.wait_for(
            lambda: (cluster.step_all(), 'AriaVanguard' not in gw_daemon.trials)[1],
            lambda ok: ok,
            timeout=15,
        )
        abandon_gone = any('[ABANDON]' in e for e in gw_daemon.events)

        aria_ch.cmd('coopsay !jedi')
        eng_mod.wait_for(
            lambda: (cluster.step_all(), 'AriaVanguard' in gw_daemon.trials)[1],
            lambda ok: ok,
            timeout=15,
        )
        second_champ = int(gw_daemon.trials['AriaVanguard']['champion_id'])
        gw_daemon._sandbox_op('kill', second_champ)
        eng_mod.wait_for(
            lambda: (cluster.step_all(), gw_daemon._ensure_player('AriaVanguard'))[1],
            lambda p: p.get('awakened') and 'jedi_order' in p.get('affiliations', []),
            timeout=15,
        )
        _pump(cluster, 1.5)
        aria_sheet = aria_ch.state('coopsheet') or {}
        aria_max_fp = int(aria_sheet.get('maxForce') or 0)
        check(
            'Rival conflict guard blocks !jedi, !abandon cleans up Trial Champion & client baseFp syncs >= 60',
            rival_blocked and abandon_gone and second_champ != first_champ and aria_max_fp >= 60,
            dict(rival_blocked=rival_blocked, abandon_gone=abandon_gone, first_champ=first_champ, second_champ=second_champ, maxForce=aria_max_fp),
        )

        # Check 4: QoL commands (!zones hq, !boss, !where, !rest gate & heal, !unstuck) + Clustered 2-hero Boss combos + 1080p render
        _pump(cluster, 5.3)  # reset 5s CoopChatPolicy window before Burst 4A
        hub_pt = gw_daemon.districts['hub_plaza']
        # Clear active camp & patrol mobs before moving Aria 22m outside sanctuary so AFK aggro doesn't interrupt QoL check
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
        _pump(cluster, 0.6)
        gw_daemon._downed_players.clear()
        gw_daemon._sandbox_op('revive', aria_cid, f'{float(hub_pt[0]) + 22.0:.2f}', f'{float(hub_pt[1]):.2f}', f'{float(hub_pt[2]):.2f}', 100)
        _pump(cluster, 1.0)
        qol_seen = []
        for qcmd in ('!zones hq', '!boss', '!where', '!rest'):
            aria_ch.cmd(f'coopsay {qcmd}')
        _pump(cluster, 5.3)  # let Burst 4A finish and reset 5s window before Burst 4B
        # Negative !rest check in open-world hunting zone (danm14aa), then !unstuck
        qol_seen.extend(gw_daemon.events)
        aria_ch.cmd('coopsay !unstuck')
        _pump(cluster, 1.2)
        qol_seen.extend(gw_daemon.events)

        # Engage Exiled Dark Master with Aria + Vex clustered tightly (<= 1.5m apart), guaranteed revived at 100% HP
        boss_id = int(gw_daemon.boss['id'])
        banchor = gw_daemon.boss['anchor']
        bstat_pre = gw_daemon._sandbox_op('npc_status', boss_id)
        boss_mhp = int(bstat_pre.get('maxhp') or 0)
        gw_daemon._downed_players.clear()
        id_map = _client_ids(gw_host)
        for pname, cid in id_map.items():
            ox, oy, oz = cli_map[pname]['offset']
            gw_daemon._sandbox_op(
                'revive', cid,
                f'{float(banchor[0]) + ox:.2f}',
                f'{float(banchor[1]) + oy:.2f}',
                f'{float(banchor[2]) + oz:.2f}',
                100,
            )
        _pump(cluster, 0.8)
        for pname, cid in id_map.items():
            try:
                cli_map[pname]['ch'].cmd(f'coopattack {boss_id}')
            except RuntimeError:
                pass

        t_fight_start = time.monotonic()
        t_end = t_fight_start + 26.0
        max_rounds = 0
        max_casts = 0
        max_combos = 0
        observed_reasons = []
        observed_spells = []
        one_shot_detected = False
        while time.monotonic() < t_end:
            cluster.step_all()
            try:
                st = gw_daemon._sandbox_op('npc_status', boss_id)
                max_rounds = max(max_rounds, int(st.get('rounds') or 0))
                max_casts = max(max_casts, int(st.get('force_casts') or 0))
                max_combos = max(max_combos, int(st.get('combos') or 0))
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
                shots_ok = _capture_1080p_combat(aria_ch, cli_map['AriaVanguard']['dir'], SHOT_QOL, banchor, aria_pos)
            net_now = gw_host.state('netstatus')
            if (time.monotonic() - t_fight_start) < 4.5:
                for c in net_now.get('clients') or ():
                    if int((c.get('guest') or {}).get('hp') or 0) <= 0:
                        one_shot_detected = True
            for pname in id_map:
                try:
                    cli_map[pname]['ch'].cmd(f'coopattack {boss_id}')
                except RuntimeError:
                    pass
            if max_combos >= 1 and max_rounds >= 3 and shots_ok:
                break
            time.sleep(0.35)

        if not shots_ok:
            shots_ok = _capture_1080p_combat(aria_ch, cli_map['AriaVanguard']['dir'], SHOT_QOL, banchor, banchor)

        # Positive !rest check in Safe City Hub (danm13): travel back from hostile danm14aa and verify [REST] heals cleanly
        gw_daemon._downed_players.clear()
        gw_daemon._sandbox_op('revive', aria_cid, f'{float(hub_pt[0]):.2f}', f'{float(hub_pt[1]):.2f}', f'{float(hub_pt[2]):.2f}', 100)
        _pump(cluster, 5.2)  # clear 5s chat rate-limit before !travel danm13 + !rest
        aria_ch.cmd('coopsay !travel danm13')
        eng_mod.wait_for(
            lambda: (cluster.step_all(), 'danm13' in cluster.shards and _client_replica_ready(aria_ch, 'danm13'))[1],
            lambda ok: ok,
            timeout=65,
        )
        dan13_daemon = cluster.shards['danm13']['daemon']
        _pump(cluster, 1.0)
        aria_ch.cmd('coopsay !rest')
        _pump(cluster, 1.2)
        qol_seen.extend(dan13_daemon.events)
        qol_ok = (
            any('[ZONES]' in e and 'tar_m11aa' in e for e in qol_seen)
            and any('[BOSS]' in e for e in qol_seen)
            and any('[RADAR]' in e for e in qol_seen)
            and any('not in hostile open-world zones' in e for e in qol_seen)
            and any('[UNSTUCK]' in e for e in qol_seen)
            and any('[REST]' in e for e in qol_seen)
        )

        no_speed_mastery = 37 not in observed_spells
        check(
            'QoL suite (!zones/!boss/!where/!unstuck/!rest) + clustered 2-hero Force combos + 1080p render',
            qol_ok and boss_mhp >= 1500 and max_rounds >= 2 and max_casts >= 2 and max_combos >= 1 and no_speed_mastery and (not one_shot_detected) and shots_ok,
            dict(
                qol_ok=qol_ok,
                qol_tail=qol_seen[-6:],
                boss_maxhp=boss_mhp,
                rounds=max_rounds,
                force_casts=max_casts,
                combos=max_combos,
                reasons=observed_reasons,
                spells=observed_spells,
                no_speed_mastery=no_speed_mastery,
                one_shot=one_shot_detected,
                shots_ok=shots_ok,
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
