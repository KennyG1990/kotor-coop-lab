"""GUIDE-3: how often Player2 words each kind of lead so that it names the right person and place, cleanly.

Each round builds one lead of every form with the real server code (a courier with work, a faction envoy in a safe hub,
a comlink call from the field, a rank call, a datapad off a fallen raider, a bounty notice), hands it to the model
through the live router exactly as play does, and records what the player would hear: the model's line if it passed
the checks (names the person and the place or planet, no menu or command words), otherwise the code's own line.

usage: python tools/guide3_lead_voice_probe.py --out <folder> [--rounds 4]
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'tests'))
sys.path.insert(0, str(ROOT / 'tools'))
os.environ.setdefault('NO_PROXY', '127.0.0.1,localhost')

from kotor_player2 import factions as factions_mod, leads as leads_mod, sandbox_server as sbx_srv  # noqa: E402
from test_sandbox_server import _make_fake_mod_root  # noqa: E402
import guide3_lead_testers as g3  # noqa: E402

PERSONA = dict(name='Vessa', style='a curious newcomer')


def _build(run, form):
    d, guest = run.daemon, run.guest
    prec = d._ensure_player(run.name, mark_dirty=True)
    prec['lead_book'] = {}
    now = d._lead_clock()
    gm = 'k1'
    if form == 'work':
        return d._work_lead(run.name, guest, d.quest_broker, 3, now)
    if form == 'notice':
        prec['quests_completed'] = 1
        prec['active_dynamic_quests'] = []
        return d._notice_lead(run.name, guest, d.quest_broker, 4, now, 'notice:probe')
    if form == 'rank':
        spec = factions_mod.FACTION_BY_ID['hunters_lodge']
        idx = 1
        title = spec.ranks[idx][1]
        return leads_mod.rank_lead(d.rng, now, spec, gm, idx, title, level=5)
    spec = leads_mod.pick_faction(prec, 5, gm, here_zone=d.zone, rng=d.rng, installed=d._lead_installed)
    if form == 'datapad':
        lead = leads_mod.recruit_lead(d.rng, now, prec, spec, gm, key=f'datapad:{spec.faction_id}', form='datapad',
                                      level=5, reason='found on a fallen Vulkar Raider')
        lead['camp'] = 'Vulkar Raider'
        lead['contact'] = dict(name='', title='', faction=spec.name, faction_id=spec.faction_id)
        return lead
    return d._recruit(prec, spec, gm, key=f'level:5:{form}', level=5, now=now, reason='has made a name in the field')


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument('--out', required=True)
    ap.add_argument('--rounds', type=int, default=4)
    args = ap.parse_args()
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8', errors='replace')
    out_dir = Path(args.out).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    rows = []
    plan = (('work', 'tat_m17aa'), ('emissary', 'tat_m17aa'), ('call', 'tar_m03aa'), ('rank', 'tar_m03aa'),
            ('datapad', 'tar_m03aa'), ('notice', 'tar_m02aa'))
    with tempfile.TemporaryDirectory(prefix='guide3_voice_') as td:
        tmp = Path(td)
        cfg = sbx_srv.SandboxServerConfig(zone_id='tat_m17aa', ai_provider='player2').clean()
        router = sbx_srv.SandboxAiRouter(_make_fake_mod_root(tmp / 'router'), cfg, ai_cooldown_sec=0.2)
        if not router.ping().get('ok'):
            print('Player2 not reachable', flush=True)
            return 2
        for rnd in range(args.rounds):
            for form, zid in plan:
                run = g3.Run(tmp / f'r{rnd}_{form}', zid, PERSONA, leads_on=True, router=router)
                run.daemon._lead_state()['next_tick'] = float('inf')    # only the lead built here
                run.daemon.rng.seed(1000 + 17 * rnd)                       # a different messenger and faction each round
                lead = _build(run, form)
                if lead is None:
                    rows.append(dict(round=rnd, form=form, zone=zid, error='no lead could be built'))
                    continue
                run.daemon._deliver_lead(run.name, run.guest, lead, run.daemon._lead_clock())
                run.settle(1.0)
                rec = leads_mod.find(run.daemon._ensure_player(run.name), lead['id']) or lead
                said = [m for who, m in run.host.direct_messages if who in ('7', run.name)]
                row = dict(round=rnd, form=form, kind=rec.get('kind'), zone=zid, source=rec.get('source'),
                           model=rec.get('model', ''), line=rec.get('line'), rejected=rec.get('rejected_model_line', ''),
                           target=(rec.get('target') or {}).get('npc_name'), place=(rec.get('target') or {}).get('place'),
                           route=rec.get('route', ''), said=said[-2:], barks=[b for b in run.host.said if b][-1:])
                row['model_used'] = row['source'] not in ('fallback', 'pending', None)
                row['points'] = leads_mod.points_to(str(row['line'] or ''), rec)
                row['clean'] = leads_mod.is_clean(str(row['line'] or ''))
                rows.append(row)
                print(f"{form:9s} {row['source']:9s} points={row['points']} clean={row['clean']} | {row['line']}"
                      + (f"  [rejected: {row['rejected']}]" if row['rejected'] else ''), flush=True)
        router.shutdown(wait=False)
    by_form = {}
    for r in rows:
        f = by_form.setdefault(r['form'], dict(n=0, model_used=0, points=0, clean=0, rejected=0))
        f['n'] += 1
        f['model_used'] += int(bool(r.get('model_used')))
        f['points'] += int(bool(r.get('points')))
        f['clean'] += int(bool(r.get('clean')))
        f['rejected'] += int(bool(r.get('rejected')))
    summary = dict(stamp=stamp, rounds=args.rounds, by_form=by_form)
    (out_dir / f'{stamp}-lead-voice.json').write_text(json.dumps(dict(summary=summary, rows=rows), indent=2,
                                                                 ensure_ascii=False), encoding='utf-8')
    print('SUMMARY ' + json.dumps(summary), flush=True)
    return 0


if __name__ == '__main__':
    rc = main()
    sys.stdout.flush()
    os._exit(rc)
