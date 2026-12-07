"""Live 2-Client Headless Verification Harness for MMO-BUG-7 & MMO-BUG-8.

Verifies across real `--dedicated` headless shards + 2 live `engine.exe` clients (`visible=False`):
  1. Server config starter knobs (`starting_credits=777`, `starting_level=5`) grant once on
     first login and do NOT double-grant across shard transfers (`tar_m02aa -> tar_m03aa`).
  2. Server `pvp_enabled=True` keeps Landing Zone Sanctuary (`tar_m02aa`) safe, makes
     non-party guests automatically hostile outside Sanctuary (`tar_m03aa`) via C++
     `coopattack`, blocks friendly-fire when grouped into a Party, and disarms cleanly
     when `pvp_enabled` is flipped to `False`.
  3. Server `death_credit_penalty_pct=10` deducts 10% medical fee on Medbay evacuation in
     combat zones without going negative.
  4. Dynamic Quest placeable display names start with the real title (zero `"0 "` prefix),
     unpartied `HunterB` clicking `HunterA`'s `dq_corpse_*` is blocked (`another spacer`),
     murder bribery syncs live C++ alignment (`set_alignment`), and casual `"ready?"` chat
     triggers zero NPC inquiry spam.
"""
from __future__ import annotations

from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import socket
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'tools'))

import mmo_systematic_overhaul_harness as mmo_h  # noqa: E402
from kotor_player2 import (  # noqa: E402
    engine as eng_mod,
    games as games_mod,
    sandbox_cluster as sbx_clu,
    sandbox_server as sbx_srv,
)
from kotor_player2.profile import ProfileStore  # noqa: E402

ARTIFACT_DIR = Path(os.environ.get('KOTOR_ARTIFACT_DIR') or (ROOT / 'local' / 'artifacts'))
SCRATCH_REPORT = ARTIFACT_DIR / 'scratch' / 'mmo_bughunt_config_pvp_dq_report.json'


def _pump(cluster, seconds: float = 0.8, step_sleep: float = 0.16):
    deadline = time.monotonic() + float(seconds)
    while time.monotonic() < deadline:
        cluster.step_all()
        time.sleep(step_sleep)


def _submit_and_wait_result(cluster, ch: eng_mod.Channel, cmd_str: str, timeout: float = 8.0) -> dict:
    res = ch.cmd(cmd_str)
    m = re.search(r'seq=(\d+)', ' '.join(res.get('output', [])))
    if not m:
        return dict(ok=bool(res.get('ok', True)), answered=False, accepted=False, raw=res)
    seq = m.group(1)
    ans = eng_mod.wait_for(
        lambda s=seq: (cluster.step_all(), ch.state(f'coopresult {s}'))[1],
        lambda a: bool(a and not a.get('pending')),
        timeout=timeout,
    )
    return dict(ans or {}, ok=True, seq=seq)


def _host_json(host_ch: eng_mod.Channel, cmd_text: str) -> dict:
    res = host_ch.cmd(cmd_text) or {}
    out = res.get('output') or []
    if not out:
        return {}
    try:
        parsed = json.loads(out[-1])
        return parsed if isinstance(parsed, dict) else {}
    except (ValueError, TypeError):
        return {}


def _inv_credits(host_ch: eng_mod.Channel, who: str) -> int:
    res = _host_json(host_ch, f'coopsandbox inventory {who}')
    return int(res.get('credits') or 0)


def _guest_gid(host_ch: eng_mod.Channel, who: str) -> int:
    for c in (host_ch.state('netstatus') or {}).get('clients') or ():
        g = c.get('guest') or {}
        if str(g.get('name') or c.get('name') or '').lower() == who.lower():
            return int(g.get('id') or 0)
    return 0


def _pvp_row(daemon, who: str) -> dict:
    st = daemon._sandbox_op('pvp', 'status') or {}
    for row in st.get('guests') or ():
        if str(row.get('name') or '').lower() == who.lower():
            return row
    return {}


def main():
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8', errors='replace')
    os.environ['REONE_COOP_LOOPBACK'] = '1'
    stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    run = ROOT / 'local' / 'player2-engine-runs' / f'{stamp}-bughunt-pvp-dq'
    cluster_dir = run / 'cluster-state'
    cluster_dir.mkdir(parents=True, exist_ok=True)

    checks = []

    def check(name: str, passed: bool, detail=None):
        ok = bool(passed)
        checks.append(dict(name=name, passed=ok, detail=detail))
        print(f"[{'PASS' if ok else 'FAIL'}] {name}: {json.dumps(detail, ensure_ascii=False)[:320]}", flush=True)
        return ok

    procs = []
    log_files = []
    channels = []
    cluster = None
    try:
        eset = eng_mod.engine_set(ROOT)
        iso_k1 = mmo_h._build_isolated_game_dir(ROOT / 'test-install', run / 'isolated-k1')
        gmode = games_mod.default_mmo_galaxy_mode(ROOT)
        k2_dir = Path(games_mod.copied_game_dir(ROOT, 'k2')[0]) if gmode in ('combined', 'k2') else None

        udp_port = eng_mod.available_port(socket.SOCK_DGRAM)
        while 27000 <= udp_port <= 27045:
            udp_port = eng_mod.available_port(socket.SOCK_DGRAM)

        cfg = sbx_srv.SandboxServerConfig(
            server_name='BugHunt Config PvP DQ Server',
            port=udp_port,
            max_players=8,
            galaxy_mode=gmode,
            zone_id='tar_m02aa',
            bot_count=0,
            starting_credits=777,
            starting_level=5,
            death_credit_penalty_pct=10,
            loot_drop_multiplier=2.0,
            enemy_scaling_per_player=0.5,
            pvp_enabled=True,
            shard_port_span=14,
            single_port_mux=False,
        ).clean()

        cluster = sbx_clu.SandboxClusterCoordinator(
            ROOT, cluster_dir, cfg,
            seed=5150, loopback_only=True, isolated_runtime=True,
            game_dir=iso_k1, k2_game_dir=k2_dir,
        )
        gw = cluster.boot_gateway()
        gw_daemon = gw['daemon']
        gw_host = gw['host']

        clients_cfg = [
            ('HunterA', 'c1', 'soldier', 'male'),
            ('HunterB', 'c2', 'scout', 'female'),
        ]
        chans = {}
        for pname, tag, cls_name, gender in clients_cfg:
            cdir = run / tag
            eng_mod.copy_runtime(eset['join'], cdir)
            _p, ch = mmo_h._launch_client_with_retry(
                cdir, iso_k1, pname, f'127.0.0.1:{udp_port}',
                ['--width', '1280', '--height', '720'],
                run / f'{tag}_{pname}', cluster, procs, log_files, channels,
            )
            eng_mod.wait_for(ch.state, lambda st: st.get('state') == 'joined', timeout=40)
            if not (ch.state().get('guest') or {}).get('sent'):
                prof = ProfileStore(run / f'profile_{tag}.json')
                prio = list(prof.snapshot()['build']['skill_priority'])
                prof.configure({'name': pname, 'build': {'class_name': cls_name, 'gender': gender, 'skill_priority': prio}})
                eng_mod.create_guest(ch, prof.snapshot())
            chans[pname] = ch

        c1, c2 = chans['HunterA'], chans['HunterB']
        mmo_h._wait_clients_ready(cluster, [c1, c2], 'tar_m02aa', timeout=60.0)
        _pump(cluster, 1.2)

        # 1. Starter credits & starting_level applied on arrival without double-granting
        cr_a = _inv_credits(gw_host, 'HunterA')
        cr_b = _inv_credits(gw_host, 'HunterB')
        st_a = c1.state() or {}
        st_b = c2.state() or {}
        sh_a = c1.state('coopsheet') or {}
        sh_b = c2.state('coopsheet') or {}
        lvl_a = int((st_a.get('sheet') or {}).get('level') or (sh_a.get('level') or 0) or (st_a.get('guest') or {}).get('level') or 0)
        lvl_b = int((st_b.get('sheet') or {}).get('level') or (sh_b.get('level') or 0) or (st_b.get('guest') or {}).get('level') or 0)
        check(
            'starting_credits_and_level_applied_once',
            cr_a == 777 and cr_b == 777 and lvl_a >= 5 and lvl_b >= 5,
            dict(cr=(cr_a, cr_b), lvl=(lvl_a, lvl_b), sheet_a=sh_a.get('level'), sheet_b=sh_b.get('level')),
        )

        # 2. Landing Zone Sanctuary blocks PvP attack even when pvp_enabled=True
        gid_b_gw = _guest_gid(gw_host, 'HunterB')
        row_a_sanc = _pvp_row(gw_daemon, 'HunterA')
        atk_sanc = _submit_and_wait_result(cluster, c1, f'coopattack {gid_b_gw}')
        _pump(cluster, 0.5)
        check(
            'sanctuary_blocks_open_world_pvp_attack',
            bool(row_a_sanc.get('sanctuary')) and not atk_sanc.get('accepted', True),
            dict(sanctuary=row_a_sanc.get('sanctuary'), atk=atk_sanc),
        )

        # 3. Dynamic Quest placeable names clean + isolation + bribe alignment sync + casual '?' silence
        pre_events_len = len(gw_daemon.events)
        c1.cmd('coopsay ready?')
        _pump(cluster, 1.2)
        chat_after_q = '\n'.join(gw_host.cmd('coopchat 25').get('output') or ())
        check(
            'casual_question_mark_no_npc_spam',
            gw_daemon.quest_broker is None or f"[{gw_daemon.quest_broker['name']}]" not in chat_after_q,
            dict(chat_tail=chat_after_q[-200:], events_delta=len(gw_daemon.events) - pre_events_len),
        )

        c1.cmd('coopsay !jobs murder')
        _pump(cluster, 1.6)
        prec_a = gw_daemon._ensure_player('HunterA')
        mq = next((q for q in (prec_a.get('active_dynamic_quests') or []) if q.get('archetype') == 'murder_investigation'), None)
        qid = (mq or {}).get('qid', '')
        sp = gw_daemon.dq_spawns.get(qid) or {}
        corpse_obj_on_c2 = mmo_h._find_client_object(c2, f'dq_corpse_{qid}')
        corpse_name_ok = bool(corpse_obj_on_c2) and not str(corpse_obj_on_c2.get('name') or '').startswith(('0 ', '1 '))

        # HunterB (not in party) clicks HunterA's corpse -> blocked cleanly!
        if corpse_obj_on_c2:
            c2_pos = (corpse_obj_on_c2.get('pos') or [10.0, 10.0, 0.0])
            gw_daemon._move_guest('HunterB', (float(c2_pos[0]) + 1.0, float(c2_pos[1]), float(c2_pos[2])))
            _pump(cluster, 0.4)
            c2.cmd(f"click {int(corpse_obj_on_c2['id'])} now")
            _pump(cluster, 1.4)
        prec_a = gw_daemon._ensure_player('HunterA')
        mq = next((q for q in (prec_a.get('active_dynamic_quests') or []) if q.get('qid') == qid), {})
        chat_iso = '\n'.join(gw_host.cmd('coopchat 30').get('output') or ())
        check(
            'dq_placeable_name_clean_and_bystander_blocked',
            corpse_name_ok and (not mq.get('corpse_examined')) and ('belongs to HunterA' in chat_iso),
            dict(corpse_obj=corpse_obj_on_c2, corpse_examined=mq.get('corpse_examined'), chat_hit=('belongs to HunterA' in chat_iso)),
        )

        # Complete HunterA's murder via bribe -> syncs Dark alignment via C++ `set_alignment` (no missing op!)
        mq['corpse_examined'] = True
        mq['evidence_examined'] = True
        gw_daemon._complete_dynamic_quest('HunterA', gw_daemon._find_guest_by_name(gw_host.state('netstatus').get('clients'), 'HunterA'), mq, resolution='bribe')
        _pump(cluster, 0.8)
        row_a_align = _pvp_row(gw_daemon, 'HunterA')
        cr_a_pre_travel = _inv_credits(gw_host, 'HunterA')
        check(
            'dq_bribe_syncs_cpp_alignment_without_op_typo',
            int(row_a_align.get('good_evil') or 50) < 50,
            dict(good_evil=row_a_align.get('good_evil'), prec_align=gw_daemon._ensure_player('HunterA').get('alignment'), cr=cr_a_pre_travel),
        )

        # 4. Travel to tar_m03aa: no double stipend, Open-World PvP ON -> Party OFF -> RCON pvp_enabled=False OFF
        c1.cmd('coopsay !travel tar_m03aa')
        c2.cmd('coopsay !travel tar_m03aa')
        mmo_h._wait_clients_ready(cluster, [c1, c2], 'tar_m03aa', timeout=75.0)
        _pump(cluster, 1.2)

        wild_shard = cluster.shards['tar_m03aa']
        wild_daemon = wild_shard['daemon']
        wild_host = wild_shard['host']
        cr_a_wild = _inv_credits(wild_host, 'HunterA')
        gid_b_wild = _guest_gid(wild_host, 'HunterB')

        # Place both near hub_plaza-adjacent safe offset outside sanctuary (>24m from hub_plaza)
        hub_w = wild_daemon.districts.get('frontier_camp') or wild_daemon.districts.get('hub_plaza') or (30.0, 30.0, 0.0)
        p1_spot = wild_daemon._safe_point((float(hub_w[0]), float(hub_w[1]), float(hub_w[2])), clearance=1.0)
        p2_spot = wild_daemon._safe_point((float(p1_spot[0]) + 1.8, float(p1_spot[1]), float(p1_spot[2])), clearance=1.0)
        wild_daemon._move_guest('HunterA', p1_spot)
        wild_daemon._move_guest('HunterB', p2_spot)
        _pump(cluster, 1.0)

        row_a_wild = _pvp_row(wild_daemon, 'HunterA')
        atk_open = _submit_and_wait_result(cluster, c1, f'coopattack {gid_b_wild}')
        check(
            'wilds_open_world_pvp_hostile_and_no_double_stipend',
            cr_a_wild == cr_a_pre_travel
            and (not row_a_wild.get('sanctuary'))
            and bool(row_a_wild.get('ffa'))
            and bool(atk_open.get('accepted')),
            dict(cr_a_wild=cr_a_wild, cr_a_pre_travel=cr_a_pre_travel, row_a=row_a_wild, atk_open=atk_open),
        )

        # Party protects teammates from open_world_pvp
        c1.cmd('coopsay !party create')
        _pump(cluster, 0.5)
        c1.cmd('coopsay !party invite HunterB')
        _pump(cluster, 0.5)
        c2.cmd('coopsay !party accept')
        _pump(cluster, 0.9)
        atk_party = _submit_and_wait_result(cluster, c1, f'coopattack {gid_b_wild}')
        check(
            'party_shields_open_world_pvp',
            not atk_party.get('accepted', True),
            dict(atk_party=atk_party),
        )

        # Disband party, disable config.pvp_enabled live -> coopattack blocked & ffa cleared
        c2.cmd('coopsay !party leave')
        c1.cmd('coopsay !party leave')
        wild_daemon.config.pvp_enabled = False
        _pump(cluster, 1.0)
        row_a_off = _pvp_row(wild_daemon, 'HunterA')
        atk_off = _submit_and_wait_result(cluster, c1, f'coopattack {gid_b_wild}')
        check(
            'live_pvp_disabled_clears_open_world_ffa',
            (not row_a_off.get('ffa')) and (not atk_off.get('accepted', True)),
            dict(row_a_off=row_a_off, atk_off=atk_off),
        )

        # 5. Medbay death_credit_penalty_pct=10 deducts fee on evacuation in wilds
        cr_pre_death = _inv_credits(wild_host, 'HunterB')
        expected_fee = int(round(cr_pre_death * 10 / 100.0))
        wild_host.cmd(f'coopsandbox kill {gid_b_wild}')
        deadline_med = time.monotonic() + 8.0
        cr_post_death = cr_pre_death
        while time.monotonic() < deadline_med:
            cluster.step_all()
            cr_post_death = _inv_credits(wild_host, 'HunterB')
            if cr_post_death != cr_pre_death:
                break
            time.sleep(0.2)
        check(
            'death_credit_penalty_pct_deducted_on_medbay_evac',
            cr_pre_death > 0 and cr_post_death == max(0, cr_pre_death - expected_fee),
            dict(pre=cr_pre_death, post=cr_post_death, expected_fee=expected_fee),
        )

        report = dict(
            version='bughunt-wave13',
            timestamp_utc=datetime.now(timezone.utc).isoformat(),
            passed=all(c['passed'] for c in checks),
            passed_count=sum(1 for c in checks if c['passed']),
            total_count=len(checks),
            checks=checks,
        )
        SCRATCH_REPORT.parent.mkdir(parents=True, exist_ok=True)
        SCRATCH_REPORT.write_text(json.dumps(report, indent=2), encoding='utf-8')
        print(json.dumps(report, indent=2), flush=True)
        if not report['passed']:
            raise SystemExit(1)
    finally:
        for ch in channels:
            try:
                ch.cmd('quit')
            except Exception:
                pass
        for p in procs:
            try:
                if p.poll() is None:
                    p.terminate()
                    p.wait(timeout=4)
            except Exception:
                try:
                    p.kill()
                except Exception:
                    pass
        for lf in log_files:
            try:
                lf.close()
            except Exception:
                pass
        if cluster is not None:
            try:
                cluster.shutdown()
            except Exception:
                pass


if __name__ == '__main__':
    main()
    os._exit(0)
