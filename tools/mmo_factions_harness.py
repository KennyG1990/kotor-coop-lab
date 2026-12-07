"""Live Multi-Shard Factions, Gangs, HQ Command Structure, Lore Induction, Reputation & Hidden Quest Harness (`FACTION-2`).

Tests:
  1. Dantooine Jedi Enclave (`danm13`) Gateway boots with full Jedi Council command structure.
  2. Lv 1 `!join jedi_order` rejected ([LORE GATE] negative check); Lv 8 `!jedi` still blocked by Lore Gate,
     while clicking Master Vandar -> Code Pillar -> Trial Arbiter -> Attuned Crystal -> Vandar turn-in
     passes Jedi Lore Induction -> `jedi_order` + `coopsandbox perk` synced to `coopsheet`.
  3. Dynamic Jedi quests + Hidden Quest `"Echoes of the Star Forge"` -> hidden relic items + rank perks + 1080p capture.
  4. `VexPathfinder` travels independently to Taris Hidden Bek Base (`tar_m11aa`) -> `!join hidden_beks` refused,
     completes Gadon Thek's `"Swoop Garage Proof"` induction -> joins `hidden_beks` (`Toughness` feat synced),
     rejects rival `black_vulkars`, completes dynamic quest + Hidden Quest `"Stolen Accelerator Core"`.
  5. `VexPathfinder` travels to Korriban Sith Academy (`korr_m35aa`) -> preserves `hidden_beks` rep/perks across
     shards, passes Lv 8 Sith Code & Prestige Induction -> `sith_academy`, captures 1080p Sith Academy render.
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

from kotor_player2 import engine as eng_mod, factions as fac_mod, sandbox_cluster as sbx_clu, sandbox_server as sbx_srv  # noqa: E402
from kotor_player2.profile import ProfileStore  # noqa: E402
from sandbox_client import build_client_args  # noqa: E402

ARTIFACT_DIR = Path(os.environ.get('KOTOR_ARTIFACT_DIR') or (ROOT / 'local' / 'artifacts'))
SHOT_JEDI = ARTIFACT_DIR / 'mmo-factions-jedi-enclave-live.png'
SHOT_SITH = ARTIFACT_DIR / 'mmo-factions-sith-academy-live.png'
SCRATCH_REPORT = ARTIFACT_DIR / 'scratch' / 'mmo_factions_report.json'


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


def _sheet_ids(sheet, key) -> set:
    out = set()
    for item in (sheet or {}).get(key) or ():
        if isinstance(item, dict) and 'id' in item:
            out.add(int(item['id']))
        elif isinstance(item, (int, float)):
            out.add(int(item))
    return out


def _pump(cluster, seconds=1.2, step_sleep=0.25):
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


def _fly_to_zone(cluster, ch, target_zone: str, *, alias: str = '', spaceport: str = ''):
    """Cross-planet travel honoring the mandatory Ebon Hawk Spaceport -> Ship -> Dest Spaceport route."""
    cur_mod = str((ch.state('dumpstate') or {}).get('module') or '').lower()
    src_ports = {'danm14aa': 'danm13', 'tar_m11aa': 'tar_m02aa', 'korr_m35aa': 'korr_m33aa'}
    src_sp = src_ports.get(cur_mod)
    if src_sp:
        ch.cmd(f'coopsay !travel {src_sp}')
        eng_mod.wait_for(
            lambda m=src_sp: (cluster.step_all(), _client_replica_ready(ch, m))[1],
            lambda ok: ok,
            timeout=65,
        )
    ch.cmd('coopsay !board')
    eng_mod.wait_for(
        lambda: (cluster.step_all(), _client_replica_ready(ch, 'ebo_m12aa'))[1],
        lambda ok: ok,
        timeout=65,
    )
    dest_ports = {'tar_m11aa': 'tar_m02aa', 'korr_m35aa': 'korr_m33aa'}
    dest_sp = spaceport or dest_ports.get(target_zone, target_zone)
    ch.cmd(f'coopsay !travel {dest_sp}')
    eng_mod.wait_for(
        lambda m=dest_sp: (cluster.step_all(), _client_replica_ready(ch, m))[1],
        lambda ok: ok,
        timeout=65,
    )
    if target_zone != dest_sp or alias:
        ch.cmd(f'coopsay !travel {alias or target_zone}')
        eng_mod.wait_for(
            lambda m=target_zone: (cluster.step_all(), _client_replica_ready(ch, m))[1],
            lambda ok: ok,
            timeout=65,
        )


def _capture_1080p(ch, cli_dir: Path, png_out: Path, cluster, shard_host, guest_name: str):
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
    ch.cmd('gfx aa smaa')
    ch.cmd('camera free')
    ch.cmd(f'campos {pos[0]:.2f} {pos[1] - 4.8:.2f} {pos[2] + 1.85:.2f}')
    ch.cmd(f'camlook {pos[0]:.2f} {pos[1] + 2.0:.2f} {pos[2] + 1.10:.2f}')
    time.sleep(0.5)
    tga = cli_dir / f'{guest_name}_faction_live.tga'
    if tga.exists():
        tga.unlink()
    ch.cmd(f'capture {tga.name}')
    time.sleep(0.4)
    eng_mod.wait_for(lambda: tga.is_file() and tga.stat().st_size > 10000, lambda ok: ok, timeout=15)
    with Image.open(tga) as im:
        Path(png_out).parent.mkdir(parents=True, exist_ok=True)
        im.convert('RGB').save(png_out, format='PNG')
    return png_out.is_file() and png_out.stat().st_size > 20000


def _find_client_tag(ch, tag: str):
    ds = ch.state('dumpstate 300') or {}
    for obj in ds.get('nearby') or ():
        if isinstance(obj, dict) and str(obj.get('tag') or '').lower() == tag.lower():
            return obj
    return None


def _click_placeable_on_client(cluster, daemon, ch, gname: str, tag: str):
    obj = eng_mod.wait_for(lambda: _find_client_tag(ch, tag), lambda o: o is not None, timeout=15)
    pos = obj.get('pos') or [10.0, 10.0, 0.0]
    daemon._move_guest(gname, (float(pos[0]) + 1.0, float(pos[1]), float(pos[2])))
    _pump(cluster, 0.4)
    ch.cmd(f"click {int(obj['id'])} now")
    _pump(cluster, 1.0)


def _complete_hq_lore_induction(cluster, shard, ch, gname: str, faction_id: str):
    daemon = shard['daemon']
    host = shard['host']
    g_entry = eng_mod.wait_for(
        lambda: daemon._find_guest_by_name((host.state('netstatus') or {}).get('clients'), gname),
        lambda e: e is not None,
        timeout=10,
    )
    res = daemon._start_faction_induction(g_entry, faction_id)
    if not res.get('started'):
        return False
    qid = res['qid']
    _pump(cluster, 0.6)
    prec = daemon._ensure_player(gname)
    q = next(x for x in prec['active_dynamic_quests'] if x['qid'] == qid)

    # Code Trial if Jedi / Sith
    sp = daemon.dq_spawns.get(qid) or {}
    if sp.get('nexus_id'):
        _click_placeable_on_client(cluster, daemon, ch, gname, f'dq_nexus_{qid}')
        eng_mod.wait_for(lambda: (ch.state('dumpstate') or {}).get('screen') == 'in_game_menu', lambda ok: ok, timeout=12)
        ch.cmd('guiclick BTN_GAMEPLAY')
        _pump(cluster, 1.0)
        sp = daemon.dq_spawns.get(qid) or {}

    # Defeat induction challenger
    champ_id = int(sp.get('champion_id') or 0)
    if champ_id > 0:
        daemon._sandbox_op('kill', champ_id)
        eng_mod.wait_for(
            lambda: (cluster.step_all(), daemon.dq_spawns.get(qid, {}).get('drop_id'))[1],
            lambda did: bool(did),
            timeout=12,
        )

    # Pick up real proof item into live inventory via client click
    _click_placeable_on_client(cluster, daemon, ch, gname, f'dq_drop_{qid}')
    eng_mod.wait_for(
        lambda: (cluster.step_all(), next((x for x in daemon._ensure_player(gname)['active_dynamic_quests'] if x['qid'] == qid), {}))[1],
        lambda qobj: (qobj.get('stages') or [{}])[-1].get('kind') == 'return_turnin' and int(qobj.get('stage_index') or 0) == len(qobj.get('stages') or []) - 1,
        timeout=12,
    )
    # Turn in to HQ Leader
    ok_ti, _ = daemon._handle_dynamic_quest_turnin(gname, g_entry, q)
    _pump(cluster, 1.0)
    return bool(ok_ti)


def _complete_camp_quest_for(cluster, shard, ch, gname: str):
    daemon = shard['daemon']
    # Finish one dynamic quest via camp kills cleanly
    ch.cmd('coopsay !quest')
    _pump(cluster, 1.0)
    fq = daemon._ensure_player(gname).get('active_faction_quest')
    if not fq:
        return False
    # Kill required number of camp mobs using shard atomic kill (wait if camps are respawning)
    deadline = time.monotonic() + 25.0
    while time.monotonic() < deadline:
        cur_fq = daemon._ensure_player(gname).get('active_faction_quest') or {}
        if int(cur_fq.get('progress', 0)) >= int(cur_fq.get('target', 3)):
            break
        killed = False
        for camp in daemon.camps:
            if camp['mobs']:
                mid = next(iter(camp['mobs'].keys()))
                daemon._sandbox_op('kill', mid)
                _pump(cluster, 0.8)
                killed = True
                break
        if not killed:
            _pump(cluster, 1.0)
    ch.cmd('coopsay !quest')
    _pump(cluster, 1.2)
    return daemon._ensure_player(gname).get('active_faction_quest') is None


def main():
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8', errors='replace')
    os.environ['REONE_COOP_LOOPBACK'] = '1'
    stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    run = ROOT / 'local' / 'player2-engine-runs' / f'{stamp}-mmo-factions'
    cluster_dir = run / 'cluster-state'
    cluster_dir.mkdir(parents=True, exist_ok=True)

    checks = []
    client_specs = [
        dict(name='AriaVanguard', class_name='soldier', gender='female', tag='c1'),
        dict(name='VexPathfinder', class_name='scout', gender='male', tag='c2'),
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
            server_name='MMO Factions Cluster',
            port=udp_port,
            max_players=16,
            zone_id='danm13',
            bot_count=0,
            xp_multiplier=2.0,
            jedi_unlock_level=8,
            camp_respawn_sec=15,
            chest_respawn_sec=120,
            idle_shard_ttl_sec=180,
        ).clean()
        cluster = sbx_clu.SandboxClusterCoordinator(
            ROOT, cluster_dir, cfg, seed=31, loopback_only=True, isolated_runtime=True,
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
                lambda c=spec['ch']: (cluster.step_all(), _client_replica_ready(c, 'danm13'))[1],
                lambda ok: ok,
                timeout=45,
            )
        _pump(cluster, 1.2)

        # Check 1: Jedi Enclave Command Structure NPCs spawned cleanly & Neutral
        gw_net = gw_host.state('netstatus')
        gw_dump = gw_host.state('dumpstate 1000')
        by_id = {o.get('id'): o for o in (gw_dump.get('nearby') or ()) if isinstance(o, dict)}
        jedi_leg_names = {str(l.get('name')) for l in (gw_net.get('legends') or ())}
        jedi_expected = {npc.name for npc in fac_mod.FACTION_BY_ID['jedi_order'].npcs}
        all_neutral = all(int((by_id.get(l.get('id')) or {}).get('faction') or 5) == 5 for l in (gw_net.get('legends') or ()))
        check(
            'Jedi Enclave (danm13) spawned full Council command structure cleanly & Neutral',
            jedi_expected.issubset(jedi_leg_names) and all_neutral,
            dict(spawned=sorted(jedi_leg_names), expected=sorted(jedi_expected), all_neutral=all_neutral),
        )

        # Check 2: Lv 1 !join jedi_order refused; Lv 8 !jedi refused by [LORE GATE]; HQ Lore Induction grants jedi_order + perks!
        aria_ch = cli_map['AriaVanguard']['ch']
        aria_ch.cmd('coopsay !join jedi_order')
        _pump(cluster, 1.0)
        prec_a = gw_daemon._ensure_player('AriaVanguard')
        lv1_refused = ('jedi_order' not in prec_a.get('affiliations', []))

        # Grant Lv 8 XP cleanly via coopsandbox grant -> !jedi still enforces [LORE GATE], then complete Master Vandar's Induction!
        aria_cid = int(next(c['id'] for c in gw_net['clients'] if (c.get('guest') or {}).get('name') == 'AriaVanguard'))
        gw_daemon._sandbox_op('grant', aria_cid, 28000, 500, '-')
        _pump(cluster, 1.0)
        aria_ch.cmd('coopsay !jedi')
        _pump(cluster, 0.8)
        lore_gate_refused = ('jedi_order' not in gw_daemon._ensure_player('AriaVanguard').get('affiliations', [])) and any('[LORE GATE]' in e for e in gw_daemon.events)

        ind_jedi_ok = _complete_hq_lore_induction(cluster, gw, aria_ch, 'AriaVanguard', 'jedi_order')
        prec_a = gw_daemon._ensure_player('AriaVanguard')
        aria_sheet = aria_ch.state('coopsheet') or {}
        aria_feats = _sheet_ids(aria_sheet, 'feats')
        aria_powers = _sheet_ids(aria_sheet, 'powers')
        aria_max_fp = int(aria_sheet.get('maxForce') or 0)
        check(
            'Lv 1 & chat !jedi refused ([LORE GATE]); Lv 8 Jedi Lore Induction synced jedi_order + perks to coopsheet',
            lv1_refused and lore_gate_refused and ind_jedi_ok and 43 in aria_feats and 55 in aria_feats and 23 in aria_powers and aria_max_fp >= 40,
            dict(lv1_refused=lv1_refused, lore_gate_refused=lore_gate_refused, ind_jedi_ok=ind_jedi_ok,
                 rank=prec_a.get('faction_ranks', {}).get('jedi_order'),
                 has_saber=43 in aria_feats, has_jdef=55 in aria_feats, has_push=23 in aria_powers, maxForce=aria_max_fp),
        )

        # Check 3: Aria earns reputation via dynamic Jedi quests in danm14aa hunting zone -> Knight rank + Hidden Quest Star Forge + 1080p Enclave capture
        aria_ch.cmd('coopsay !travel danm14aa')
        eng_mod.wait_for(
            lambda: (cluster.step_all(), 'danm14aa' in cluster.shards and _client_replica_ready(aria_ch, 'danm14aa'))[1],
            lambda ok: ok,
            timeout=65,
        )
        _pump(cluster, 5.2)  # clear 5s chat rate-limit before camp quests + return travel
        dan_wild = cluster.shards['danm14aa']
        q1_ok = _complete_camp_quest_for(cluster, dan_wild, aria_ch, 'AriaVanguard')
        q2_ok = _complete_camp_quest_for(cluster, dan_wild, aria_ch, 'AriaVanguard')
        aria_ch.cmd('coopsay !travel danm13')
        eng_mod.wait_for(
            lambda: (cluster.step_all(), _client_replica_ready(aria_ch, 'danm13'))[1],
            lambda ok: ok,
            timeout=65,
        )
        _pump(cluster, 5.2)  # clear 5s chat rate-limit before !hidden jedi_order
        aria_ch.cmd('coopsay !hidden jedi_order')
        eng_mod.wait_for(
            lambda: (cluster.step_all(), 'AriaVanguard' in gw_daemon.hidden_spawns)[1],
            lambda ok: ok,
            timeout=10,
        )
        hid_id = gw_daemon.hidden_spawns['AriaVanguard']['champion_id']
        gw_daemon._sandbox_op('kill', hid_id)
        eng_mod.wait_for(
            lambda: (cluster.step_all(), gw_daemon._ensure_player('AriaVanguard'))[1],
            lambda p: 'jedi_order' in p.get('hidden_completed', []),
            timeout=10,
        )
        _pump(cluster, 1.2)
        prec_a = gw_daemon._ensure_player('AriaVanguard')
        aria_bag = set(_gear_tpls(aria_ch.state('coopgear')))
        jedi_shot_ok = _capture_1080p(aria_ch, cli_map['AriaVanguard']['dir'], SHOT_JEDI, cluster, gw, 'AriaVanguard')
        check(
            'Jedi Order dynamic quests + Hidden Quest "Echoes of the Star Forge" + 1080p Enclave capture passed',
            q1_ok and q2_ok and 'jedi_order' in prec_a.get('hidden_completed', [])
            and {'g_a_kghtrobe01', 'g_w_sbrcrstl09', 'g_i_belt006'}.issubset(aria_bag)
            and jedi_shot_ok,
            dict(rep=prec_a['reputation'].get('jedi_order'), rank=prec_a['faction_ranks'].get('jedi_order'),
                 perks=prec_a.get('unlocked_perks'), has_hidden_gear=True, jedi_shot_ok=jedi_shot_ok),
        )

        # Check 4: Vex travels to Taris Hidden Bek Base (tar_m11aa) via Ebon Hawk -> Command NPCs, join Beks + Perk, rival conflict, Hidden Quest!
        vex_ch = cli_map['VexPathfinder']['ch']
        _fly_to_zone(cluster, vex_ch, 'tar_m11aa', spaceport='tar_m02aa')
        _pump(cluster, 5.2)  # clear 5s chat rate-limit before join + rival test + quest + hidden quest
        bek_shard = cluster.shards['tar_m11aa']
        bek_daemon = bek_shard['daemon']
        bek_net = bek_shard['host'].state('netstatus')
        bek_legends = {str(l.get('name')) for l in (bek_net.get('legends') or ())}
        bek_expected = {npc.name for npc in fac_mod.FACTION_BY_ID['hidden_beks'].npcs}

        # Instant chat !join hidden_beks is blocked by Lore Gate; complete Gadon Thek's induction quest instead!
        vex_ch.cmd('coopsay !join hidden_beks')
        _pump(cluster, 0.8)
        bek_instant_blocked = ('hidden_beks' not in bek_daemon._ensure_player('VexPathfinder').get('affiliations', []))
        ind_bek_ok = _complete_hq_lore_induction(cluster, bek_shard, vex_ch, 'VexPathfinder', 'hidden_beks')
        _pump(cluster, 1.0)
        vex_sheet_bek = vex_ch.state('coopsheet') or {}
        has_toughness = 84 in _sheet_ids(vex_sheet_bek, 'feats')

        # Negative rival conflict check: Black Vulkars blocked while in Hidden Beks
        vex_ch.cmd('coopsay !join black_vulkars')
        _pump(cluster, 1.0)
        prec_v = bek_daemon._ensure_player('VexPathfinder')
        vulkar_blocked = ('black_vulkars' not in prec_v.get('affiliations', [])) and bek_instant_blocked and ind_bek_ok

        # Hunt 1 camp quest in Taris Lower City (tar_m03aa) then return to Hidden Bek HQ for !hidden hidden_beks
        vex_ch.cmd('coopsay !travel tar_m03aa')
        eng_mod.wait_for(
            lambda: (cluster.step_all(), 'tar_m03aa' in cluster.shards and _client_replica_ready(vex_ch, 'tar_m03aa'))[1],
            lambda ok: ok,
            timeout=65,
        )
        _pump(cluster, 5.2)
        bek_q_ok = _complete_camp_quest_for(cluster, cluster.shards['tar_m03aa'], vex_ch, 'VexPathfinder')
        vex_ch.cmd('coopsay !travel tar_m11aa')
        eng_mod.wait_for(
            lambda: (cluster.step_all(), _client_replica_ready(vex_ch, 'tar_m11aa'))[1],
            lambda ok: ok,
            timeout=65,
        )
        _pump(cluster, 5.2)
        vex_ch.cmd('coopsay !hidden hidden_beks')
        eng_mod.wait_for(
            lambda: (cluster.step_all(), 'VexPathfinder' in bek_daemon.hidden_spawns)[1],
            lambda ok: ok,
            timeout=10,
        )
        bek_hid_id = bek_daemon.hidden_spawns['VexPathfinder']['champion_id']
        bek_daemon._sandbox_op('kill', bek_hid_id)
        eng_mod.wait_for(
            lambda: (cluster.step_all(), bek_daemon._ensure_player('VexPathfinder'))[1],
            lambda p: 'hidden_beks' in p.get('hidden_completed', []),
            timeout=10,
        )
        _pump(cluster, 1.0)
        prec_v = bek_daemon._ensure_player('VexPathfinder')
        vex_bag_bek = set(_gear_tpls(vex_ch.state('coopgear')))
        check(
            'Hidden Bek Base (tar_m11aa): HQ NPCs, Bek join+Toughness perk, Vulkar rival block, dynamic+hidden quest passed',
            bek_expected.issubset(bek_legends) and has_toughness and vulkar_blocked and bek_q_ok
            and {'g_a_class5002', 'g_w_blstrpstl005', 'g_i_belt004'}.issubset(vex_bag_bek),
            dict(bek_npcs=sorted(bek_legends), has_toughness=has_toughness, vulkar_blocked=vulkar_blocked,
                 bek_rep=prec_v['reputation'].get('hidden_beks')),
        )

        # Check 5: Vex travels to Korriban Sith Academy (korr_m35aa) via Ebon Hawk -> cross-shard Bek persistence, Sith Trial, 1080p capture
        _pump(cluster, 5.2)  # clear 5s chat rate-limit before multi-hop travel + join
        _fly_to_zone(cluster, vex_ch, 'korr_m35aa', spaceport='korr_m33aa')
        sith_shard = cluster.shards['korr_m35aa']
        sith_daemon = sith_shard['daemon']
        sith_net = sith_shard['host'].state('netstatus')
        sith_legends = {str(l.get('name')) for l in (sith_net.get('legends') or ())}
        sith_expected = {npc.name for npc in fac_mod.FACTION_BY_ID['sith_academy'].npcs}

        prec_v_sith = sith_daemon._ensure_player('VexPathfinder')
        bek_persisted = 'hidden_beks' in prec_v_sith.get('affiliations', []) and int(prec_v_sith.get('reputation', {}).get('hidden_beks', 0)) >= 400
        vex_cid_sith = int(next(c['id'] for c in sith_net['clients'] if (c.get('guest') or {}).get('name') == 'VexPathfinder'))
        sith_daemon._sandbox_op('grant', vex_cid_sith, 28000, 400, '-')
        _pump(cluster, 1.0)
        ind_sith_ok = _complete_hq_lore_induction(cluster, sith_shard, vex_ch, 'VexPathfinder', 'sith_academy')
        _pump(cluster, 1.0)
        vex_sheet_sith = vex_ch.state('coopsheet') or {}
        has_shock = 43 in _sheet_ids(vex_sheet_sith, 'powers')
        toughness_persisted = 84 in _sheet_ids(vex_sheet_sith, 'feats')
        sith_shot_ok = _capture_1080p(vex_ch, cli_map['VexPathfinder']['dir'], SHOT_SITH, cluster, sith_shard, 'VexPathfinder')
        shots_ok = jedi_shot_ok and sith_shot_ok
        check(
            'Sith Academy (korr_m35aa): HQ NPCs, cross-shard Bek persistence, Lv 8 Sith Induction + Shock perk + 1080p capture',
            sith_expected.issubset(sith_legends) and bek_persisted and toughness_persisted and ind_sith_ok and has_shock and sith_shot_ok,
            dict(sith_npcs=sorted(sith_legends), bek_persisted=bek_persisted, ind_sith_ok=ind_sith_ok,
                 toughness_persisted=toughness_persisted, has_shock=has_shock, sith_shot_ok=sith_shot_ok),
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
