"""Live Emulated Multi-Step Quests Voiced Unscripted by Player2 Backend (`STORY-2`).

Demonstrates and verifies the core separation:
  - Engine/Python deterministically invents 100% of quest parameters, stage graphs, items, clues,
    guilt flags, and inventory/stage gating.
  - Local Player2 backend (`gpt-oss-120b` via `SandboxAiRouter.voice_quest_beat`) voices every NPC
    beat naturally from canonical state packets with zero hardcoded dialogue scripts.

Runs 4 full multi-step quests sequentially over real `SandboxServerDaemon` + `ChatCapableHost`
emulation and saves transcripts + telemetry to:
  kotor-coop/validation/2026-12-07-emulated-player2-quest-voicing.json
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import random
import shutil
import sys
import tempfile
import time

os.environ.setdefault('NO_PROXY', '127.0.0.1,localhost')

ROOT = Path(__file__).resolve().parents[1]
TESTS_DIR = ROOT / 'tests'
for _p in (ROOT, TESTS_DIR):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

from kotor_player2 import (  # noqa: E402
    dynamic_quests as dq_mod,
    factions as fac_mod,
    sandbox as sandbox_mod,
    sandbox_server as sbx_srv,
    story_director as story_mod,
)
from test_dynamic_quests_and_origins import ChatCapableHost  # noqa: E402
from test_sandbox_server import _make_fake_mod_root  # noqa: E402

REPORT_PATH = ROOT / 'validation' / '2026-12-07-emulated-player2-quest-voicing.json'


def _prepare_combined_root(tmp_dir: Path) -> Path:
    root = _make_fake_mod_root(tmp_dir / 'mod')
    k1_mod = root / 'test-install' / 'modules'
    k2_mod = root / 'games' / 'k2' / 'modules'
    k1_mod.mkdir(parents=True, exist_ok=True)
    k2_mod.mkdir(parents=True, exist_ok=True)
    for zid in ('tar_m02aa', 'tar_m03aa', 'korr_m33aa', 'korr_m36aa', 'manm26aa', 'manm27aa'):
        (k1_mod / f'{zid}.rim').write_bytes(b'RIM ')
    for zid in ('402dxn', '401dxn', '301nar'):
        (k2_mod / f'{zid}.rim').write_bytes(b'RIM ')
    return root


def _drain_beats(daemon, expected_total: int, *, timeout_sec: float = 45.0) -> float:
    deadline = time.monotonic() + timeout_sec
    max_step = 0.0
    while time.monotonic() < deadline:
        t0 = time.monotonic()
        daemon.step()
        dt = time.monotonic() - t0
        if dt > max_step:
            max_step = dt
        beats = list(getattr(daemon, '_last_voiced_beats', ()))
        if len(beats) >= expected_total and daemon.ai_router.inflight_count() == 0:
            break
        time.sleep(0.08)
    return round(max_step, 4)


def _boot_scenario_daemon(tmp_root: Path, mod_root: Path, *, zone_id: str, galaxy_mode: str,
                          player_name: str, class_key: str, alignment: int, level: int,
                          credits: int = 750, seed: int = 101):
    host = ChatCapableHost(module=zone_id)
    host.add_client(7, player_name, [10.0, 20.0, 0.0], credits=credits, level=level)
    cfg = sbx_srv.SandboxServerConfig(
        zone_id=zone_id,
        galaxy_mode=galaxy_mode,
        ai_provider='player2',
        bot_count=0,
        starting_credits=credits,
        starting_level=level,
    ).clean()
    router = sbx_srv.SandboxAiRouter(mod_root, cfg, ai_cooldown_sec=0.5)
    srv_dir = tmp_root / f'srv_{zone_id}_{player_name}'
    daemon = sbx_srv.SandboxServerDaemon(
        mod_root, host, srv_dir, cfg, ai_router=router, seed=seed,
    )
    daemon.initialize_world()
    daemon.step()
    prec = daemon._ensure_player(player_name, mark_dirty=True)
    prec['class_key'] = class_key
    prec['alignment'] = int(alignment)
    prec['origin_chosen'] = True
    prec['starting_zone'] = zone_id
    daemon._dirty_players.add(player_name)
    daemon._save_players()
    return daemon, host, host.clients[0], router


def _verify_scenario_beats(beats: list[dict], expected_kinds: list[str], scenario_name: str):
    assert beats, f'{scenario_name}: zero voiced beats captured'
    got_kinds = [b['beat_kind'] for b in beats]
    for ek in expected_kinds:
        assert got_kinds.count(ek) >= expected_kinds.count(ek), (
            f'{scenario_name}: missing beat {ek!r} in {got_kinds}'
        )
    for b in beats:
        assert b['source'] == 'player2', (
            f"{scenario_name}: beat {b['beat_kind']} fell back to {b['source']} (error={b.get('error', '')!r})"
        )
        assert 1 <= b['wire_chars'] <= 180, f"{scenario_name}: wire_chars={b['wire_chars']}"
        assert 1 <= b['wire_bytes'] <= 200, f"{scenario_name}: wire_bytes={b['wire_bytes']}"
        assert '*' not in b['spoken'], f"{scenario_name}: stage direction asterisk leaked in {b['spoken']!r}"


def _run_heirloom(tmp_dir: Path, mod_root: Path) -> dict:
    daemon, host, guest, router = _boot_scenario_daemon(
        tmp_dir, mod_root,
        zone_id='tar_m02aa', galaxy_mode='k1',
        player_name='MiraSol', class_key='scoundrel', alignment=78, level=4, seed=41,
    )
    try:
        zspec = sandbox_mod.ZONE_BY_ID['tar_m02aa']
        hq = dq_mod.build_deterministic_quest(zspec, 'stolen_heirloom_recovery', player_level=4, rng=random.Random(101))
        daemon._accept_dynamic_quest('MiraSol', guest, hq)
        max_step = _drain_beats(daemon, 1)
        live_q = daemon._ensure_player('MiraSol')['active_dynamic_quests'][-1]
        qid = live_q['qid']

        # Click Thief -> Persuade option (row 1)
        thief_id = int(daemon.dq_spawns[qid]['thief_id'])
        host.interactions.append(dict(clientId=7, player='MiraSol', role=f'dq_thief_{qid}', targetId=thief_id))
        daemon.step()
        host.say_from('MiraSol', '!_menu 1')
        max_step = max(max_step, _drain_beats(daemon, 2))

        # Negative path: turnin BEFORE looting drop MUST be refused
        ok_pre, pre_msg = daemon._handle_dynamic_quest_turnin('MiraSol', guest, live_q)
        assert not ok_pre and ('MISSING ITEM' in pre_msg or 'BLOCKED' in pre_msg), pre_msg

        # Loot dropped pack -> verify real C++ inventory -> Patron turn-in -> take_item consumed
        drop_id = int(daemon.dq_spawns[qid]['drop_id'])
        host.interactions.append(dict(clientId=7, player='MiraSol', role=f'dq_drop_{qid}', targetId=drop_id))
        daemon.step()
        inv_pre = daemon._sandbox_op('inventory', '7')
        req_tpl = str(live_q['required_item_tpl']).lower()
        cnt_pre = sum(1 for it in inv_pre.get('items', ()) if str(it.get('resref') or '').lower() == req_tpl)
        assert cnt_pre >= 1, f'Expected looted {req_tpl} in inventory'

        patron_id = int(daemon.dq_spawns[qid]['patron_id'])
        host.interactions.append(dict(clientId=7, player='MiraSol', role=f'dq_patron_{qid}', targetId=patron_id))
        max_step = max(max_step, _drain_beats(daemon, 3))
        inv_post = daemon._sandbox_op('inventory', '7')
        cnt_post = sum(1 for it in inv_post.get('items', ()) if str(it.get('resref') or '').lower() == req_tpl)
        assert live_q['completed'] is True
        assert cnt_post == cnt_pre - 1, f'Expected take_item {cnt_pre} -> {cnt_post}'

        beats = list(daemon._last_voiced_beats)
        _verify_scenario_beats(beats, ['quest_briefing', 'confront_persuade', 'quest_complete'], 'heirloom')
        return dict(
            scenario='1. Stolen Heirloom Recovery (Taris)',
            archetype=live_q['archetype'],
            player='MiraSol (Light Lv4 Scoundrel)',
            invented_params=dict(
                title=live_q['title'],
                target_thief=live_q['target_name'],
                stolen_item=f"{live_q['required_item_label']} ({req_tpl})",
                resolution_method=live_q.get('resolution_method'),
                negative_turnin_blocked=pre_msg,
                take_item_verified=f'{cnt_pre} -> {cnt_post}',
            ),
            max_step_sec=max_step,
            beats=beats,
        )
    finally:
        router.shutdown(wait=False)


def _run_murder(tmp_dir: Path, mod_root: Path) -> dict:
    daemon, host, guest, router = _boot_scenario_daemon(
        tmp_dir, mod_root,
        zone_id='korr_m33aa', galaxy_mode='k1',
        player_name='KaelVex', class_key='sentinel', alignment=18, level=7, seed=42,
    )
    try:
        zspec = sandbox_mod.ZONE_BY_ID['korr_m33aa']
        mq = dq_mod.build_deterministic_quest(zspec, 'murder_investigation', player_level=7, rng=random.Random(202))
        daemon._accept_dynamic_quest('KaelVex', guest, mq)
        max_step = _drain_beats(daemon, 1)
        live_q = daemon._ensure_player('KaelVex')['active_dynamic_quests'][-1]
        qid = live_q['qid']
        sp = daemon.dq_spawns[qid]

        # Inspect Corpse & Evidence Clue first
        host.interactions.append(dict(clientId=7, player='KaelVex', role=f'dq_corpse_{qid}', targetId=int(sp['corpse_id'])))
        host.interactions.append(dict(clientId=7, player='KaelVex', role=f'dq_clue_{qid}', targetId=int(sp['clue_id'])))
        daemon.step()
        assert live_q.get('corpse_examined') and live_q.get('evidence_examined')

        # Question innocent suspect #1 (alibi) then confront guilty suspect with discovered forensics
        inn_idx = int(live_q['innocent_index'])
        cul_idx = int(live_q['culprit_index'])
        s_ids = list(sp['suspect_ids'])
        host.interactions.append(dict(clientId=7, player='KaelVex', role=f'dq_suspect_{qid}_{inn_idx}', targetId=int(s_ids[inn_idx])))
        daemon.step()
        host.say_from('KaelVex', '!_menu 0')  # Ask Alibi
        max_step = max(max_step, _drain_beats(daemon, 2))

        host.interactions.append(dict(clientId=7, player='KaelVex', role=f'dq_suspect_{qid}_{cul_idx}', targetId=int(s_ids[cul_idx])))
        daemon.step()
        host.say_from('KaelVex', '!_menu 1')  # Confront with Forensics
        max_step = max(max_step, _drain_beats(daemon, 3))

        # Deliver righteous verdict -> Arbitrator closing reaction
        host.say_from('KaelVex', f'!verdict {cul_idx + 1}')
        max_step = max(max_step, _drain_beats(daemon, 4))
        assert live_q['completed'] is True and live_q['outcome'] == 'righteous_conviction'

        beats = list(daemon._last_voiced_beats)
        _verify_scenario_beats(beats, ['quest_briefing', 'suspect_alibi', 'suspect_confront', 'quest_complete'], 'murder')
        culprit_name = live_q['suspects'][cul_idx]['name']
        innocent_name = live_q['suspects'][inn_idx]['name']
        briefing_beat = next(b for b in beats if b['beat_kind'] == 'quest_briefing')
        br_low = briefing_beat['spoken'].lower()
        if culprit_name.lower() in br_low:
            assert innocent_name.lower() in br_low, (
                f"Briefing singled out culprit {culprit_name!r} without innocent suspect {innocent_name!r}: {briefing_beat['spoken']!r}"
            )
        assert not any(w in br_low for w in ('guilty', 'culprit', 'did it', 'killer is')), (
            f"Spoiler phrase leaked in briefing: {briefing_beat['spoken']!r}"
        )
        return dict(
            scenario='2. Murder Investigation (Korriban)',
            archetype=live_q['archetype'],
            player='KaelVex (Dark Lv7 Sentinel)',
            invented_params=dict(
                title=live_q['title'],
                victim=live_q['victim_name'],
                innocent_suspect=live_q['suspects'][inn_idx]['name'],
                guilty_culprit=culprit_name,
                evidence=live_q['evidence_label'],
                clues_found=list(live_q.get('clues_found') or ()),
                outcome=live_q['outcome'],
            ),
            max_step_sec=max_step,
            beats=beats,
        )
    finally:
        router.shutdown(wait=False)


def _run_mediation(tmp_dir: Path, mod_root: Path) -> dict:
    daemon, host, guest, router = _boot_scenario_daemon(
        tmp_dir, mod_root,
        zone_id='manm26aa', galaxy_mode='k1',
        player_name='TalenRye', class_key='consular', alignment=54, level=6, seed=43,
    )
    try:
        zspec = sandbox_mod.ZONE_BY_ID['manm26aa']
        dq = dq_mod.build_deterministic_quest(zspec, 'faction_diplomacy_mediation', player_level=6, rng=random.Random(303))
        daemon._accept_dynamic_quest('TalenRye', guest, dq)
        max_step = _drain_beats(daemon, 1)
        live_q = daemon._ensure_player('TalenRye')['active_dynamic_quests'][-1]
        qid = live_q['qid']

        # Interview both disputants -> spawns Charter Terminal -> click Charter Terminal -> spawns Arbiter Console -> rule truce
        d_ids = list(daemon.dq_spawns[qid]['disputant_ids'])
        host.interactions.append(dict(clientId=7, player='TalenRye', role=f'dq_disp_{qid}_0', targetId=int(d_ids[0])))
        host.interactions.append(dict(clientId=7, player='TalenRye', role=f'dq_disp_{qid}_1', targetId=int(d_ids[1])))
        max_step = max(max_step, _drain_beats(daemon, 3))

        prop_id = int(daemon.dq_spawns[qid]['prop_id'])
        host.interactions.append(dict(clientId=7, player='TalenRye', role=f'dq_prop_{qid}', targetId=prop_id))
        daemon.step()

        nex_id = int(daemon.dq_spawns[qid]['nexus_id'])
        host.interactions.append(dict(clientId=7, player='TalenRye', role=f'dq_nexus_{qid}', targetId=nex_id))
        daemon.step()
        host.say_from('TalenRye', '!_menu 0')  # Broker Mutual Truce (+Light)
        max_step = max(max_step, _drain_beats(daemon, 4))
        assert live_q['completed'] is True

        beats = list(daemon._last_voiced_beats)
        _verify_scenario_beats(beats, ['quest_briefing', 'disputant_plea', 'disputant_plea', 'quest_complete'], 'mediation')
        return dict(
            scenario='3. Faction Diplomacy Mediation (Manaan)',
            archetype=live_q['archetype'],
            player='TalenRye (Gray Lv6 Consular)',
            invented_params=dict(
                title=live_q['title'],
                disputants=list(live_q.get('disputants') or ()),
                outcome=live_q['outcome'],
            ),
            max_step_sec=max_step,
            beats=beats,
        )
    finally:
        router.shutdown(wait=False)


def _run_mandalorian_induction(tmp_dir: Path, mod_root: Path) -> dict:
    daemon, host, guest, router = _boot_scenario_daemon(
        tmp_dir, mod_root,
        zone_id='402dxn', galaxy_mode='combined',
        player_name='OrdoVek', class_key='soldier', alignment=48, level=5, seed=44,
    )
    try:
        leader_key, leader_rec = next(
            (k, rec) for k, rec in daemon.hub_legends.items()
            if rec.get('faction_id') == 'mandalorians' and rec.get('role') == 'leader'
        )
        # Click Mandalore HQ Leader -> HQ Greeting voiced -> pick Option 0 -> Start Induction Trial -> Challenger Taunt
        host.interactions.append(dict(
            clientId=7, player='OrdoVek',
            role=f"hqnpc_{leader_key[:24]}", targetId=int(leader_rec['id']),
        ))
        max_step = _drain_beats(daemon, 1)
        host.say_from('OrdoVek', '!_menu 0')  # Start Rite of the Resol'nare
        max_step = max(max_step, _drain_beats(daemon, 3))

        live_q = next(
            q for q in daemon._ensure_player('OrdoVek')['active_dynamic_quests']
            if q.get('faction_induction_id') == 'mandalorians'
        )
        qid = live_q['qid']
        champ_id = int(daemon.dq_spawns[qid]['champion_id'])
        # Defeat Clan Challenger Vexor in proving ground -> drops proof pack
        host.cmd(f'coopsandbox kill {champ_id}')
        daemon.step()

        # Negative turn-in check BEFORE picking up Beskar Oath Belt
        host.say_from('OrdoVek', '!turnin')
        daemon.step()
        assert 'mandalorians' not in daemon._ensure_player('OrdoVek')['affiliations']

        # Pick up Beskar Oath Belt -> verify inventory -> Turn in to Mandalore -> Oath completion voiced
        drop_id = int(daemon.dq_spawns[qid]['drop_id'])
        host.interactions.append(dict(clientId=7, player='OrdoVek', role=f'dq_drop_{qid}', targetId=drop_id))
        daemon.step()
        req_tpl = str(live_q['required_item_tpl']).lower()
        inv_pre = daemon._sandbox_op('inventory', '7')
        cnt_pre = sum(1 for it in inv_pre.get('items', ()) if str(it.get('resref') or '').lower() == req_tpl)
        assert cnt_pre >= 1

        host.say_from('OrdoVek', '!turnin')
        max_step = max(max_step, _drain_beats(daemon, 4))
        inv_post = daemon._sandbox_op('inventory', '7')
        cnt_post = sum(1 for it in inv_post.get('items', ()) if str(it.get('resref') or '').lower() == req_tpl)
        prec = daemon._ensure_player('OrdoVek')
        assert live_q['completed'] is True
        assert 'mandalorians' in prec['affiliations']
        assert cnt_post == cnt_pre - 1

        beats = list(daemon._last_voiced_beats)
        _verify_scenario_beats(beats, ['hq_greeting', 'quest_briefing', 'confront_attack', 'quest_complete'], 'mandalore')
        return dict(
            scenario='4. Mandalorian Lore Induction (Dxun Camp 402dxn)',
            archetype=live_q['archetype'],
            player='OrdoVek (Unaligned Lv5 Soldier)',
            invented_params=dict(
                title=live_q['title'],
                leader=leader_rec['name'],
                challenger=live_q['target_name'],
                proof_item=f"{live_q['required_item_label']} ({req_tpl})",
                take_item_verified=f'{cnt_pre} -> {cnt_post}',
                final_affiliations=prec['affiliations'],
                reputation=prec.get('reputation'),
            ),
            max_step_sec=max_step,
            beats=beats,
        )
    finally:
        router.shutdown(wait=False)


def main():
    tmp_dir = Path(tempfile.mkdtemp(prefix='p2_emulated_quests_'))
    try:
        mod_root = _prepare_combined_root(tmp_dir)
        ping_router = sbx_srv.SandboxAiRouter(
            mod_root,
            sbx_srv.SandboxServerConfig(zone_id='tar_m02aa', ai_provider='player2').clean(),
        )
        ping_res = ping_router.ping()
        ping_router.shutdown(wait=False)
        if not ping_res.get('ok'):
            raise RuntimeError(f"Live Player2 backend required, ping failed: {ping_res}")

        scenarios = [
            _run_heirloom(tmp_dir, mod_root),
            _run_murder(tmp_dir, mod_root),
            _run_mediation(tmp_dir, mod_root),
            _run_mandalorian_induction(tmp_dir, mod_root),
        ]
        all_beats = [b for s in scenarios for b in s['beats']]
        summary = dict(
            date='2026-12-07',
            suite='STORY-2 Live Emulated Multi-Step Quests (Player2 Unscripted Voicing)',
            player2_model=ping_res.get('model_used'),
            ping_ms=ping_res.get('latency_ms'),
            scenarios_passed=len(scenarios),
            total_beats_voiced=len(all_beats),
            fallback_count=sum(1 for b in all_beats if b['source'] != 'player2'),
            max_server_step_sec=max(s['max_step_sec'] for s in scenarios),
            max_wire_chars=max(b['wire_chars'] for b in all_beats),
            max_wire_bytes=max(b['wire_bytes'] for b in all_beats),
            all_passed=all(b['source'] == 'player2' and b['wire_chars'] <= 180 and b['wire_bytes'] <= 200 for b in all_beats),
            scenarios=scenarios,
        )
        REPORT_PATH.parent.mkdir(parents=True, exist_ok=True)
        REPORT_PATH.write_text(json.dumps(summary, indent=2), encoding='utf-8')

        print(f"\n=== PLAYER2 EMULATED QUESTS ({summary['player2_model']}, ping={summary['ping_ms']}ms) ===")
        for sc in scenarios:
            print(f"\n--- {sc['scenario']} | {sc['player']} | max_step={sc['max_step_sec']}s ---")
            print(f"  [ENGINE PARAMS] {json.dumps(sc['invented_params'], ensure_ascii=True)}")
            for b in sc['beats']:
                bark_tag = f" | BARK='{b['npc_bark']}'" if b['npc_bark'] else ''
                print(
                    f"  [{b['beat_kind']} | {b['source']}:{b['latency_ms']}ms | {b['mood']} | {b['wire_chars']}c/{b['wire_bytes']}B] "
                    f"[{b['speaker']}] {b['spoken']}{bark_tag}"
                )
        print(f"\nSaved report -> {REPORT_PATH.name} | beats={summary['total_beats_voiced']} | fallbacks={summary['fallback_count']}")
        if not summary['all_passed']:
            raise SystemExit(1)
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)


if __name__ == '__main__':
    main()
