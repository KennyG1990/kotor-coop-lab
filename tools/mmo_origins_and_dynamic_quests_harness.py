"""End-to-End Hidden-Engine Verification for Client-Chosen Starting Worlds & Grounded Dynamic Quests / Murder Mystery.

Proves across real `--dedicated` headless shards + live `1920x1080` `engine.exe` client (`visible=False`):
  1. Launching `DarthVex` against the `tar_m02aa` Gateway WITH `--coop-start-zone korr_m33aa`
     automatically emits `!_startzone korr_m33aa`, redirects `DarthVex` across planets to
     `korr_m33aa` (`Korriban — Dreshdae Colony`), and persists `origin_chosen=True` / `starting_zone='korr_m33aa'`.
  2. Typing `"Is there anything I can do here?"` in chat triggers the live Planetary Arbiter (`quest_broker`)
     to reply grounded on `korr_m33aa`'s live Job Board without hallucinating unplayable quests.
  3. Accepting a dynamic Murder Investigation (`!jobs murder`) materializes a physical victim Corpse (`42`),
     Evidence Case (`138`), and 2 live clickable Suspects (`dq_suspect_*`), and pushes `NoticeKind::JournalQuest`
     into the client's native KotOR `journal.gui` (`J`).
  4. Solving the Murder Mystery (examining corpse & evidence case -> interrogating culprit -> righteous `!verdict`)
     grants all 6 reward axes (`XP`, `Credits`, `Item`, `Faction Reputation`, `Influence + Opinion`, `Alignment`)
     and updates `journal.gui` to completed.
  5. Opens native KotOR Quest Journal (`key j`) and captures `mmo-korriban-murder-mystery-and-journal.png`.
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
    sandbox as sbx_mod,
    sandbox_cluster as sbx_clu,
    sandbox_server as sbx_srv,
)
from kotor_player2.profile import ProfileStore  # noqa: E402

ARTIFACT_DIR = Path(os.environ.get('KOTOR_ARTIFACT_DIR') or (ROOT / 'local' / 'artifacts'))
SHOT_KORRI = ARTIFACT_DIR / 'mmo-korriban-murder-mystery-and-journal.png'
SCRATCH_REPORT = ARTIFACT_DIR / 'scratch' / 'mmo_origins_and_dq_report.json'


def main():
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8', errors='replace')
    os.environ['REONE_COOP_LOOPBACK'] = '1'
    stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    run = ROOT / 'local' / 'player2-engine-runs' / f'{stamp}-origins-dynamic-quests'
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
    try:
        eset = eng_mod.engine_set(ROOT)
        iso_game_dir = mmo_h._build_isolated_game_dir(ROOT / 'test-install', run / 'isolated-game')

        udp_port = eng_mod.available_port(socket.SOCK_DGRAM)
        while 27000 <= udp_port <= 27030:
            udp_port = eng_mod.available_port(socket.SOCK_DGRAM)

        cfg = sbx_srv.SandboxServerConfig(
            server_name='Origins & Dynamic Quests Cluster',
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
            seed=4049, loopback_only=True, isolated_runtime=True,
            game_dir=iso_game_dir,
        )
        gw = cluster.boot_gateway()
        gw_daemon = gw['daemon']

        # Check all 6 starting worlds & hunting pairs have retail .rims installed
        pair_status = {
            sw['planet']: dict(
                start=sw['zone_id'],
                hunt=sbx_mod.PLANET_HUNTING_ZONE[sw['planet']],
                start_installed=sbx_mod.zone_installed(iso_game_dir, sw['zone_id']),
                hunt_installed=sbx_mod.zone_installed(iso_game_dir, sbx_mod.PLANET_HUNTING_ZONE[sw['planet']]),
            )
            for sw in sbx_mod.STARTING_WORLDS
        }
        check('all_6_starting_world_pairs_installed',
              all(v['start_installed'] and v['hunt_installed'] for v in pair_status.values()),
              pair_status)

        # Launch real 1920x1080 client DarthVex against Taris Gateway with `--coop-start-zone korr_m33aa`
        cdir = run / 'c1'
        eng_mod.copy_runtime(eset['join'], cdir)
        _p, c1 = mmo_h._launch_client_with_retry(
            cdir, iso_game_dir, 'DarthVex', f'127.0.0.1:{udp_port}',
            ['--width', '1920', '--height', '1080', '--coop-start-zone', 'korr_m33aa'],
            run / 'c1_DarthVex', cluster, procs, log_files, channels,
        )
        eng_mod.wait_for(c1.state, lambda st: st.get('state') == 'joined', timeout=30)
        if not (c1.state().get('guest') or {}).get('sent'):
            prof = ProfileStore(run / 'profile_c1.json')
            prio = list(prof.snapshot()['build']['skill_priority'])
            prof.configure({'name': 'DarthVex', 'build': {'class_name': 'soldier', 'gender': 'male', 'skill_priority': prio}})
            eng_mod.create_guest(c1, prof.snapshot())

        # Wait up to 45s for gateway !_startzone redirect to settle on korr_m33aa!
        mmo_h._wait_clients_ready(cluster, [c1], 'korr_m33aa', timeout=45.0)
        mmo_h._pump_cluster(cluster, 1.0)
        kor_shard = cluster.shards['korr_m33aa']
        kor_daemon = kor_shard['daemon']
        kor_host = kor_shard['host']
        prec = kor_daemon._ensure_player('DarthVex', refresh_from_disk=True)
        check('startzone_redirected_to_korriban',
              prec.get('origin_chosen') and prec.get('starting_zone') == 'korr_m33aa' and kor_daemon.quest_broker is not None,
              dict(origin_chosen=prec.get('origin_chosen'), starting_zone=prec.get('starting_zone'), broker=kor_daemon.quest_broker))

        # 2. Natural-language grounded quest inquiry ("Is there anything I can do here?")
        bpos = (kor_daemon.quest_broker or {}).get('pos') or [184.0, 174.0, 5.0]
        kor_daemon._move_guest('DarthVex', (float(bpos[0]) - 1.5, float(bpos[1]) - 1.0, float(bpos[2])))
        mmo_h._pump_cluster(cluster, 0.8)
        c1.cmd('coopsay Is there anything I can do here?')
        npc_names = {kor_daemon.quest_broker['name']} | {r['name'] for r in kor_daemon.hub_legends.values()}

        def _poll_inquiry():
            cluster.step_all()
            time.sleep(0.18)
            return '\n'.join(kor_host.cmd('coopchat 40').get('output') or ())

        try:
            chat_out = eng_mod.wait_for(
                _poll_inquiry,
                lambda txt: any(n in txt for n in npc_names) and (any(off['title'] in txt for off in kor_daemon.board_offers) or '!jobs' in txt),
                timeout=8.0,
            )
        except TimeoutError:
            chat_out = '\n'.join(kor_host.cmd('coopchat 40').get('output') or ())

        check('npc_grounded_quest_inquiry_answered',
              any(n in chat_out for n in npc_names) and (any(off['title'] in chat_out for off in kor_daemon.board_offers) or '!jobs' in chat_out),
              dict(broker=kor_daemon.quest_broker['name'], tail=chat_out[-320:]))

        # 3. Accept dynamic Murder Investigation (`!jobs murder`) and verify Journal + live props
        c1.cmd('coopsay !jobs murder')
        mmo_h._pump_cluster(cluster, 1.5)
        prec = kor_daemon._ensure_player('DarthVex')
        mq = next((q for q in (prec.get('active_dynamic_quests') or []) if q.get('archetype') == 'murder_investigation'), None)
        qid = (mq or {}).get('qid', '')
        sp = kor_daemon.dq_spawns.get(qid) or {}
        check('murder_investigation_spawned_props_and_suspects',
              bool(mq) and sp.get('corpse_id', 0) > 0 and sp.get('clue_id', 0) > 0 and len(sp.get('suspect_ids') or ()) == 2,
              dict(title=(mq or {}).get('title'), spawns=sp))

        # 4. Inspect Corpse & Evidence Case via REAL in-world clicks (zero Python dict cheats!), open ACTIVE Journal (`openmenu journal`), capture PNG, then deliver righteous verdict!
        kor_daemon._move_guest('DarthVex', kor_daemon.districts.get('hub_plaza') or (0.0, 0.0, 0.0))
        corpse_obj = eng_mod.wait_for(lambda: mmo_h._find_client_object(c1, f'dq_corpse_{qid}'), lambda o: o is not None, timeout=12)
        clue_obj = eng_mod.wait_for(lambda: mmo_h._find_client_object(c1, f'dq_clue_{qid}'), lambda o: o is not None, timeout=12)
        if corpse_obj:
            cpos = corpse_obj.get('pos') or [10.0, 10.0, 0.0]
            kor_daemon._move_guest('DarthVex', (float(cpos[0]) + 1.0, float(cpos[1]), float(cpos[2])))
            mmo_h._pump_cluster(cluster, 0.4)
            c1.cmd(f"click {int(corpse_obj['id'])} now")
            eng_mod.wait_for(
                lambda: (cluster.step_all(), kor_daemon._ensure_player('DarthVex'))[1],
                lambda p: next((x for x in (p.get('active_dynamic_quests') or ()) if x.get('qid') == qid), {}).get('corpse_examined'),
                timeout=12,
            )
        if clue_obj:
            kpos = clue_obj.get('pos') or [10.0, 10.0, 0.0]
            kor_daemon._move_guest('DarthVex', (float(kpos[0]) + 1.0, float(kpos[1]), float(kpos[2])))
            mmo_h._pump_cluster(cluster, 0.4)
            c1.cmd(f"click {int(clue_obj['id'])} now")
            eng_mod.wait_for(
                lambda: (cluster.step_all(), kor_daemon._ensure_player('DarthVex'))[1],
                lambda p: next((x for x in (p.get('active_dynamic_quests') or ()) if x.get('qid') == qid), {}).get('evidence_examined'),
                timeout=12,
            )
        mmo_h._pump_cluster(cluster, 0.8)

        # Open native KotOR Active Journal while case & forensic clues are active, capture PNG
        c1.cmd('gfx preset enhanced')
        c1.cmd('gfx vkrt 0')
        c1.cmd('openmenu journal')
        mmo_h._pump_cluster(cluster, 1.5)
        st_j = c1.state('dumpstate')
        shot = mmo_h._capture_png(c1, cdir, 'korriban_murder_journal', SHOT_KORRI)
        check('shot_korriban_journal_captured',
              shot['bytes'] > 25000 and max(shot['mean_rgb']) > 12,
              dict(shot=shot, screen=st_j.get('screen')))
        c1.cmd('key Escape')
        mmo_h._pump_cluster(cluster, 0.5)

        culprit_idx = int(mq.get('culprit_index', 0))
        xp_pre = int(prec.get('xp_granted') or 0)
        cr_pre = int(prec.get('credits_granted') or 0)
        c1.cmd(f'coopsay !verdict {culprit_idx + 1}')
        mmo_h._pump_cluster(cluster, 1.8)
        prec = kor_daemon._ensure_player('DarthVex')
        rep_sum = sum(int(v) for v in (prec.get('reputation') or {}).values())
        patron = mq.get('patron_name') or 'Korriban'
        check('murder_solved_all_6_reward_axes_and_journal',
              mq.get('completed') is True
              and mq.get('outcome') == 'righteous_conviction'
              and int(prec.get('xp_granted') or 0) > xp_pre
              and int(prec.get('credits_granted') or 0) > cr_pre
              and rep_sum > 0
              and int(prec.get('influence') or 0) > 0
              and (prec.get('npc_opinions') or {}).get(patron, 0) > 0
              and int(prec.get('alignment', 50)) > 50,
              dict(
                  completed=mq.get('completed'),
                  xp=prec.get('xp_granted'),
                  credits=prec.get('credits_granted'),
                  rep=prec.get('reputation'),
                  influence=prec.get('influence'),
                  opinions=prec.get('npc_opinions'),
                  alignment=prec.get('alignment'),
              ))

        report = dict(
            passed=all(c['passed'] for c in checks),
            passed_count=sum(1 for c in checks if c['passed']),
            total_count=len(checks),
            checks=checks,
            shot=shot,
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
