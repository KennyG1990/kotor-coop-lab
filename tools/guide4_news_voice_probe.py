"""GUIDE-4: how Player2 words world news, through the real server code.

Each round posts a set of world events on a real server (the krayt stirring and surfacing, a world boss roaming and
fallen, an invasion, a territory change, Revan waking) and records what players would hear: the three remarks locals
use in passing (kept only if clean, at most 72 characters and naming the place) and a contact's comlink call (kept only
if clean, naming the place, and giving the way there in order). A line that fails is replaced by the written one, and
the probe records both.

usage: python tools/guide4_news_voice_probe.py --out <folder> [--rounds 3]
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'tests'))
sys.path.insert(0, str(ROOT / 'tools'))
os.environ.setdefault('NO_PROXY', '127.0.0.1,localhost')

from kotor_player2 import leads as leads_mod, sandbox_server as sbx_srv, world_news as news_mod  # noqa: E402
from test_sandbox_server import _make_fake_mod_root  # noqa: E402
import guide3_lead_testers as g3  # noqa: E402

PERSONA = dict(name='Vessa', style='a curious newcomer')

# (label, zone the listener is in, world_event keywords). Calls are only made for news on the listener's planet.
PLAN = (
    ('krayt stirring', 'tat_m17aa', dict(kind='krayt', phase='stirring', zone_id='tat_m18aa', key='krayt:probe',
                                          name='the krayt dragon', what='the ground is shaking under the Dune Sea')),
    ('krayt surfaced', 'tat_m17aa', dict(kind='krayt', phase='surfaced', zone_id='tat_m18aa', key='krayt:probe',
                                          name='the krayt dragon', what='the krayt dragon has surfaced in the Dune Sea')),
    ('boss roaming', 'tar_m02aa', dict(kind='boss', phase='awake', zone_id='tar_m03aa', key='boss:probe',
                                        name='Swoop Syndicate Enforcer', pos=(40.0, 60.0, 0.0),
                                        what='Swoop Syndicate Enforcer is roaming the Lower City Streets')),
    ('boss fallen', 'tar_m02aa', dict(kind='boss', phase='fallen', zone_id='tar_m03aa', key='boss:probe',
                                       name='Swoop Syndicate Enforcer',
                                       what='Swoop Syndicate Enforcer was brought down in the Lower City Streets')),
    ('invasion', 'manm26aa', dict(kind='galaxy_event', phase='fighting', zone_id='manm26ab', key='invasion:probe',
                                   name='Sith raiders', what='Sith raiders have landed and are fighting the guards')),
    ('territory', 'tat_m17aa', dict(kind='conquest', phase='active', zone_id='tar_m03aa', key='conquest:probe',
                                     galaxy_wide=True,
                                     what='the Exchange took control of the Lower City Streets from the Vulkars')),
    ('revan', 'manm26aa', dict(kind='flashpoint', phase='awake', zone_id='raid_star_forge', key='revan:probe',
                               galaxy_wide=True, name='Darth Revan',
                               what='Darth Revan has been seen aboard the Star Forge')),
)


def _wait(daemon, router, pred, limit=40.0):
    end = time.monotonic() + limit
    while time.monotonic() < end and not pred():
        if hasattr(router, 'drain_completed'):
            router.drain_completed()
        daemon.step()
        time.sleep(0.25)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument('--out', required=True)
    ap.add_argument('--rounds', type=int, default=3)
    args = ap.parse_args()
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8', errors='replace')
    out_dir = Path(args.out).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    rows = []
    with tempfile.TemporaryDirectory(prefix='guide4_voice_') as td:
        tmp = Path(td)
        cfg = sbx_srv.SandboxServerConfig(zone_id='tat_m17aa', ai_provider='player2').clean()
        router = sbx_srv.SandboxAiRouter(_make_fake_mod_root(tmp / 'router'), cfg, ai_cooldown_sec=0.2)
        if not router.ping().get('ok'):
            print('Player2 not reachable', flush=True)
            return 2
        for rnd in range(args.rounds):
            for label, zid, ev in PLAN:
                run = g3.Run(tmp / f'r{rnd}_{label.replace(" ", "_")}', zid, PERSONA, leads_on=False, router=router)
                d = run.daemon
                d.rng.seed(2000 + 31 * rnd)
                item = d.world_event(**dict(ev, key=f"{ev['key']}:{rnd}"))
                _wait(d, router, lambda: d._news().items.get(item['id'], {}).get('remarks')
                      or any(e.get('kind') == 'remarks' and e.get('id') == item['id'] for e in getattr(d, 'cue_log', [])))
                log = [e for e in getattr(d, 'cue_log', []) if e.get('id') == item['id']]
                rem = next((e for e in log if e.get('kind') == 'remarks'), {})
                kept = list(rem.get('lines') or [])
                row = dict(round=rnd, event=label, zone=zid, reach=news_mod.reach(item, zid),
                           remark_source=rem.get('source', 'none'), remark_model=rem.get('model', ''),
                           remarks_kept=kept, remarks_kept_n=len(kept),
                           remarks_all_clean=all(leads_mod.is_clean(r) for r in kept),
                           remarks_all_short=all(len(r) <= news_mod.BARK_MAX for r in kept),
                           fallback_remark=news_mod.fallback_bark(item, zid, d.rng))
                if 'call' in news_mod.cues_for(item, zid) and item['phase'] not in news_mod.END_WORDS:
                    before = len(run.host.direct_messages)
                    d._send_event_call(run.name, run.guest, item)
                    _wait(d, router, lambda: any(e.get('kind') == 'call' and e.get('id') == item['id']
                                                 for e in getattr(d, 'cue_log', [])))
                    call = next((e for e in getattr(d, 'cue_log', []) if e.get('kind') == 'call'
                                 and e.get('id') == item['id']), {})
                    said = [m for _who, m in run.host.direct_messages[before:]]
                    words = ' '.join(str(m).split('] ', 1)[-1] for m in said)    # what the caller said, without the tag
                    row.update(call_source=call.get('source', 'none'), call_model=call.get('model', ''),
                               call_line=call.get('line', ''), call_said=said, call_words=words,
                               call_clean=leads_mod.is_clean(words),
                               call_names_place=news_mod._names_place(words, item),
                               call_invents_meeting=any(w in words.lower() for w in ('meet me', 'skiff', 'speeder',
                                                                                      'ridge', 'rendezvous')))
                rows.append(row)
                print(f"{label:15s} {zid} remarks[{row['remark_source']}] kept={len(kept)} {kept}"
                      + (f"\n{'':15s} call[{row.get('call_source')}] {row.get('call_line')}" if 'call_line' in row else ''),
                      flush=True)
        router.shutdown(wait=False)
    by_event = {}
    for r in rows:
        e = by_event.setdefault(r['event'], dict(n=0, remarks_by_model=0, remarks_kept=0, calls=0, calls_by_model=0,
                                                 calls_clean_and_placed=0))
        e['n'] += 1
        e['remarks_by_model'] += int(r['remark_source'] not in ('fallback', 'none', ''))
        e['remarks_kept'] += r['remarks_kept_n']
        if 'call_line' in r:
            e['calls'] += 1
            e['calls_by_model'] += int(r['call_source'] not in ('fallback', 'none', ''))
            e['calls_clean_and_placed'] += int(bool(r['call_clean'] and r['call_names_place']))
            e['calls_inventing_a_meeting'] = e.get('calls_inventing_a_meeting', 0) + int(bool(r['call_invents_meeting']))
    summary = dict(stamp=stamp, rounds=args.rounds, by_event=by_event)
    (out_dir / f'{stamp}-news-voice.json').write_text(json.dumps(dict(summary=summary, rows=rows), indent=2,
                                                                 ensure_ascii=False), encoding='utf-8')
    print('SUMMARY ' + json.dumps(summary), flush=True)
    return 0


if __name__ == '__main__':
    rc = main()
    sys.stdout.flush()
    os._exit(rc)
