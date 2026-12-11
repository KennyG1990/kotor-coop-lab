"""GUIDE-3 acceptance 3: fresh Player2 testers with no instructions find work and a faction by following leads.

Emulated world, real models, real server code in every zone. Each run starts a brand-new level-3 character at a hub,
with nothing explained. The tester (Player2) sees only what is within sight, hears what is said to them, reads any
screen a terminal or a person opens, and makes one move per turn: walk, approach, use, talk, say, choose (a numbered
row on the open screen), close, comlink (the device every player carries) or wait. Travel is real: the docking-bay
and transit terminals open the server's own menus, boarding the ship loads the ship, its galaxy map and ramp fly it,
and each new zone is the real server booted for that zone around the same saved player.

Measured, with and without GUIDE-3 leads (GUIDE-2 greeters are on in both): whether and when the tester takes a
first contract and starts joining a faction, and which leads reached them and were followed.

Time is simulated (4.5 m/s walking, 4 s per look-around, 6 s per exchange, 3 s per screen pick, 40 s per zone load,
30 s per wait), so model latency counts against neither side; leads run on the same simulated clock.

Not covered by emulation: walls and props (straight-line walking), combat (nothing fights, so contracts cannot be
finished and levels do not rise), and what the camera would show beyond the sight radius.

usage: python tools/guide3_lead_testers.py --out <folder> [--zones tat_m17aa,manm26aa,tar_m02aa] [--turns 40]
       [--all-testers] [--only with|without]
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

from kotor_player2 import (  # noqa: E402
    area_card as area_mod,
    leads as leads_mod,
    mmo_comlink as comlink_mod,
    sandbox as sbx_mod,
    sandbox_server as sbx_srv,
)
from test_dynamic_quests_and_origins import ChatCapableHost  # noqa: E402
from test_sandbox_server import _make_fake_mod_root  # noqa: E402
import guide2_blind_testers as g2  # noqa: E402

START_LEVEL = 3
MENU_SEC = 3.0
TRAVEL_SEC = 40.0
WAIT_SEC = 30.0
CLOCK_BASE = 2_000_000.0
TESTERS = g2.TESTERS
MOVES = ['walk', 'approach', 'use', 'talk', 'say', 'choose', 'close', 'comlink', 'journal', 'wait']
SCHEMA = dict(
    type='object', additionalProperties=False,
    properties=dict(
        thought=dict(type='string', maxLength=200),
        action=dict(type='string', enum=MOVES),
        direction=dict(type='string', enum=['n', 'ne', 'e', 'se', 's', 'sw', 'w', 'nw', '']),
        metres=dict(type='integer', minimum=0, maximum=40),
        target=dict(type='string', maxLength=80),
        text=dict(type='string', maxLength=160),
        row=dict(type='integer', minimum=0, maximum=9),
    ),
    required=['thought', 'action', 'direction', 'metres', 'target', 'text', 'row'],
)


def _objects(daemon):
    """Everything a player could walk up to in this zone, with the interaction a click would raise."""
    out = []
    for role, rec in (daemon.terminals or {}).items():
        if isinstance(rec, dict) and rec.get('pos'):
            out.append(dict(name=str(rec.get('name') or role), pos=rec['pos'], kind='terminal', click=role, tid=int(rec.get('id') or 0)))
    b = daemon.quest_broker
    if isinstance(b, dict) and b.get('pos'):
        out.append(dict(name=str(b.get('name')), title=str(b.get('title') or ''), pos=b['pos'], kind='npc', click='quest_broker',
                        tid=int(b.get('id') or 0), rec=b))
    v = daemon.zone_consignment_vendor
    if isinstance(v, dict) and v.get('pos'):
        out.append(dict(name=str(v.get('name') or 'Merchant'), pos=v['pos'], kind='vendor', click=''))
    for tag, rec in (daemon.hub_legends or {}).items():
        if isinstance(rec, dict) and rec.get('pos'):
            out.append(dict(name=str(rec.get('name')), title=str(rec.get('title') or ''), pos=rec['pos'], kind='npc',
                            click=f'hqnpc_{tag[:24]}', tid=int(rec.get('id') or 0), rec=rec))
    return out


class Run:
    def __init__(self, tmp: Path, zone_id: str, persona: dict, *, leads_on: bool, router):
        self.tmp, self.persona, self.leads_on, self.router = tmp, persona, leads_on, router
        self.name = persona['name']
        self.root = _make_fake_mod_root(tmp / 'mod')
        mods = self.root / 'test-install' / 'modules'
        mods.mkdir(parents=True, exist_ok=True)
        for zid in sbx_mod.ZONE_BY_ID:
            (mods / f'{zid}.rim').write_bytes(b'RIM ')
        self.sim_t = 0.0
        self.walked = 0.0
        self.menu = None
        self.travel_to = None
        self.daemon = None
        self.zones = []
        self.heard_log = []
        self.boot(zone_id, first=True)

    # --- the world ---

    def _on_travel(self, daemon, guest_entry, zid):
        self.travel_to = zid
        return True

    def _capture_menu(self, cid, spec, actions):
        self.menu = (spec, list(actions))
        return True

    def boot(self, zone_id: str, *, first: bool = False):
        if self.daemon is not None:
            self.heard_log += self.heard.new(self.daemon)
            self.daemon._save_players()
        host = ChatCapableHost(module=zone_id)
        host.add_client(7, self.name, [0.0, 0.0, 0.0], credits=400, level=START_LEVEL)
        cfg = sbx_srv.SandboxServerConfig(zone_id=zone_id, galaxy_mode='k1', ai_provider='player2', bot_count=0).clean()
        daemon = sbx_srv.SandboxServerDaemon(self.root, host, self.tmp / 'srv', cfg, ai_router=self.router,
                                             seed=41 + len(self.zones), transfer_callback=self._on_travel)
        daemon._lead_clock = lambda: CLOCK_BASE + self.sim_t
        if not self.leads_on:
            daemon._tick_leads = lambda *a, **k: None
            daemon._leads_on_kill = lambda *a, **k: None
        daemon.send_remote_menu = self._capture_menu
        daemon.initialize_world()
        arrival = daemon.districts.get('hub_plaza') or [0.0, 0.0, 0.0]
        host.clients[0]['guest']['position'] = list(arrival)
        if first:
            prec = daemon._ensure_player(self.name, mark_dirty=True)
            prec.update(class_key='soldier', alignment=50, origin_chosen=True, starting_zone=zone_id, district='hub_plaza',
                        background_offered=True)
        self.daemon, self.host = daemon, host
        self.guest = host.clients[0]
        self.heard = g2._Heard(host, self.name)
        self.menu = None
        self.zones.append(zone_id)
        daemon.step()
        g2._pump(daemon, 1.0)

    def pos(self):
        return self.guest['guest']['position']

    def move_to(self, p, stop_short=0.0):
        cur = self.pos()
        d = g2._dist(cur, p)
        if d <= stop_short:
            return
        f = (d - stop_short) / d
        self.guest['guest']['position'] = [cur[0] + (p[0] - cur[0]) * f, cur[1] + (p[1] - cur[1]) * f,
                                           p[2] if len(p) > 2 else 0.0]
        self.walked += d - stop_short
        self.sim_t += (d - stop_short) / g2.WALK_MPS

    def settle(self, seconds=1.0):
        """Let the server run; wait out any lead still being worded, and the walk of an envoy coming over."""
        d = self.daemon
        g2._pump(d, seconds)
        prec = d._ensure_player(self.name)
        end = time.monotonic() + 40.0
        while time.monotonic() < end:
            st = d._lead_state()
            pending_word = any(r.get('source') == 'pending' for r in leads_mod.book(prec)['leads'])
            if st['pending']:
                due = max(p['due'] for p in st['pending'])
                self.sim_t = max(self.sim_t, due - CLOCK_BASE)
            if not pending_word and not st['pending']:
                break
            d.step()
            time.sleep(0.2)

    def click(self, obj):
        self.daemon._poll_interactions(self.host.clients, {}, 0.0, polled_events=[
            dict(clientId=7, player=self.name, role=obj['click'], targetId=int(obj.get('tid') or 0))])

    # --- what the tester knows ---

    def visible(self):
        here = self.pos()
        seen = []
        for o in _objects(self.daemon):
            d = g2._dist(here, o['pos'])
            if d <= g2.SIGHT_M:
                label = f"{o['name']}, {o['title']}" if o.get('title') else o['name']
                seen.append(dict(o, label=label, where=area_mod.direction_words(here, o['pos']) or 'right here', d=d))
        seen.sort(key=lambda o: o['d'])
        return seen

    def journal_text(self):
        """What the native journal shows: the leads and the contracts, as the server writes them there."""
        from kotor_player2 import dynamic_quests as dq_mod
        prec = self.daemon._ensure_player(self.name)
        entries = []
        for q in prec.get('active_dynamic_quests') or ():
            if isinstance(q, dict):
                p = dq_mod.format_dynamic_quest_journal(q, notify=False)
                entries.append(f"{p.get('title')}: {' '.join(str(p.get('text') or '').split())[:300]}")
        for lead in reversed(leads_mod.book(prec)['leads']):
            p = leads_mod.journal_payload(lead, notify=False)
            if not p.get('completed'):
                entries.append(f"{p.get('title')}: {' '.join(str(p.get('text') or '').split())[:300]}")
        return ' | '.join(entries[:5]) or 'It is empty.'

    def progress(self):
        prec = self.daemon._ensure_player(self.name)
        qs = [q for q in (prec.get('active_dynamic_quests') or ()) if isinstance(q, dict)]
        work = next((q for q in qs if not q.get('faction_induction_id')), None)
        joining = next((q for q in qs if q.get('faction_induction_id')), None)
        return prec, work, joining


def _ask(router, persona, zone_label, seen, menu, heard, history, turn, turns):
    sys_msg = (
        f"You are {persona['name']}, a person playing an online Star Wars role-playing game for the very first time. "
        f"You are {persona['style']}. You have just arrived and nobody has explained how anything works. You would "
        'like to get started: find something worth doing, earn some credits, and find people to belong to. '
        'You only know what you can see, what people have said to you, and what is on any screen in front of you. '
        'Choose ONE move per turn. Moves: walk (a compass direction and metres), approach (walk up to something you can '
        'see), use (operate a terminal you can see, or click on a person to deal with them), talk (walk up to someone '
        'you can see and say text to them), say (speak out loud to whoever is near), choose (pick a numbered row on '
        'the open screen; give its number as row), close (close the open screen), comlink (open the comlink device '
        'every player carries), journal (read your quest journal), wait (let a little time pass). Use names exactly '
        'as listed. Reply with JSON only.'
    )
    seen_txt = '\n'.join(f"- {o['label']} ({o['where']})" for o in seen) or '- nothing nearby but open ground'
    if menu:
        spec = menu[0]
        screen = (f"{spec.get('title')}\n{str(spec.get('text') or '').strip()[:600]}\nRows:\n"
                  + '\n'.join(f'  {r}' for r in spec.get('rows') or ()))
    else:
        screen = 'none'
    heard_txt = '\n'.join(f'- {h}' for h in heard[-10:]) or '- nothing yet'
    hist_txt = '\n'.join(history[-8:]) or '(you just arrived)'
    user = (f"Turn {turn} of {turns}. Where you are: {zone_label}.\n\nYou can see (names float over them):\n{seen_txt}\n\n"
            f"Screen open in front of you:\n{screen}\n\nWhat people have said to you or near you (latest last):\n{heard_txt}"
            f"\n\nWhat you did so far:\n{hist_txt}\n\nYour move?")
    messages = [dict(role='system', content=sys_msg), dict(role='user', content=user)]

    def check(d):
        if not isinstance(d, dict) or d.get('action') not in MOVES:
            raise ValueError('bad action')
        return d
    out, model, _ = router._call_structured(messages, 'tester_move', SCHEMA, check, max_tokens=300, wait=45)
    return out, model


def run_one(tmp: Path, zone_id: str, persona: dict, *, leads_on: bool, turns: int) -> dict:
    cfg = sbx_srv.SandboxServerConfig(zone_id=zone_id, galaxy_mode='k1', ai_provider='player2').clean()
    router = sbx_srv.SandboxAiRouter(_make_fake_mod_root(tmp / 'router'), cfg, ai_cooldown_sec=0.5)
    run = Run(tmp, zone_id, persona, leads_on=leads_on, router=router)
    history, steps, models, found = [], [], set(), {}
    run.settle(2.0)
    run.heard_log += run.heard.new(run.daemon)

    for turn in range(1, turns + 1):
        prec, work, joining = run.progress()
        if work and 'work' not in found:
            found['work'] = dict(turn=turn - 1, sim_sec=round(run.sim_t, 1), zone=run.daemon.zone.zone_id, title=work.get('title'))
        if (joining or prec.get('affiliations')) and 'faction' not in found:
            fid = (joining or {}).get('faction_induction_id') or (prec.get('affiliations') or [''])[0]
            led = any(r.get('faction_id') == fid and r.get('kind') == 'recruit' for r in leads_mod.book(prec)['leads'])
            found['faction'] = dict(turn=turn - 1, sim_sec=round(run.sim_t, 1), zone=run.daemon.zone.zone_id, faction=fid,
                                    pointed_by_lead=led)
        if 'work' in found and 'faction' in found:
            break
        seen = run.visible()
        try:
            move, model = _ask(router, persona, run.daemon.zone.label, seen, run.menu, run.heard_log, history, turn, turns)
            models.add(model)
        except Exception as err:  # noqa: BLE001 - a failed turn is recorded, not hidden
            steps.append(dict(turn=turn, error=repr(err)[:200]))
            run.sim_t += g2.LOOK_SEC
            continue
        run.sim_t += g2.LOOK_SEC
        act, tgt = move['action'], str(move.get('target') or '').strip()
        obj = None
        if tgt:
            low = tgt.lower()
            obj = next((o for o in seen if o['label'].lower() == low or o['name'].lower() == low), None)
            obj = obj or next((o for o in seen if o['name'].lower() in low or low in o['label'].lower()), None)
        result = ''
        if act == 'walk':
            vec = g2.HEADINGS.get(move.get('direction') or '')
            m = max(0, min(40, int(move.get('metres') or 0)))
            here = run.pos()
            if vec and m:
                plaza = run.daemon.districts.get('hub_plaza') or here
                dest = [here[0] + vec[0] * m, here[1] + vec[1] * m, here[2]]
                off = g2._dist(dest, plaza)
                if off > g2.LEASH_M:
                    k = g2.LEASH_M / off
                    dest = [plaza[0] + (dest[0] - plaza[0]) * k, plaza[1] + (dest[1] - plaza[1]) * k, here[2]]
                    result = 'The way ends there; you turn back.'
                run.move_to(dest)
            result = result or f"You walk {m} m {move.get('direction')}."
        elif act in ('approach', 'use', 'talk') and obj is None:
            result = f'You cannot see "{tgt}" from here.'
        elif act == 'approach':
            run.move_to(obj['pos'], g2.REACH_M - 0.5)
            result = f"You are standing next to {obj['label']}."
        elif act == 'use':
            run.move_to(obj['pos'], g2.REACH_M - 0.5)
            run.menu = None
            if obj['kind'] == 'vendor':
                result = f"You browse {obj['name']}'s wares: things to buy and sell."
            else:
                run.click(obj)
                run.settle(1.0)
                result = (f"You use {obj['name']}: a screen opens ({run.menu[0].get('title')})." if run.menu
                          else f"You use {obj['name']}.")
        elif act == 'talk':
            run.move_to(obj['pos'], g2.REACH_M - 0.5)
            text = str(move.get('text') or '').strip() or 'Hello. What do you do here?'
            if obj.get('rec') is not None:
                run.daemon._set_conversation_partner(run.name, obj['rec'], time.monotonic())
            run.host.say_from(run.name, text)
            run.sim_t += g2.TALK_SEC
            name = obj['name']
            g2._pump(run.daemon, 35, until=lambda n=name: any(m.startswith(f'[{n}') for m in run.host.said[run.heard.marks[1]:]))
            result = f'You say to {name}: "{text}"'
        elif act == 'say':
            text = str(move.get('text') or '').strip() or 'Hello?'
            run.host.say_from(run.name, text)
            run.sim_t += g2.TALK_SEC
            g2._pump(run.daemon, 25, until=lambda: any(m.startswith('[') for m in run.host.said[run.heard.marks[1]:]))
            result = f'You say out loud: "{text}"'
        elif act == 'choose':
            if not run.menu:
                result = 'There is no screen open.'
            else:
                spec, actions = run.menu
                idx = int(move.get('row') or 0) - 1
                if 0 <= idx < len(actions):
                    label = (spec.get('rows') or [''] * (idx + 1))[idx]
                    run.menu = None
                    run.sim_t += MENU_SEC
                    try:
                        actions[idx]()
                    except Exception as err:  # noqa: BLE001 - the server's own action; record what broke
                        result = f'Nothing happens ({type(err).__name__}).'
                    run.settle(1.0)
                    result = result or (f'You pick "{label}".'
                                        + (f" A screen opens ({run.menu[0].get('title')})." if run.menu else ''))
                else:
                    result = 'That row is not on the screen.'
        elif act == 'close':
            run.menu = None
            result = 'You close the screen.'
        elif act == 'comlink':
            run.menu = None
            comlink_mod.open_main_comlink(run.daemon, 7, run.name, run.guest)
            run.sim_t += MENU_SEC
            result = 'You open your comlink.'
        elif act == 'journal':
            run.menu = None
            run.sim_t += MENU_SEC
            result = 'You read your journal. ' + run.journal_text()
        elif act == 'wait':
            run.sim_t += WAIT_SEC
            result = 'You wait a while.'
        if run.travel_to:
            dest = run.travel_to
            run.travel_to = None
            run.sim_t += TRAVEL_SEC
            run.boot(dest)
            result += f' You travel to {run.daemon.zone.label}.'
        run.settle(0.6)
        new_lines = run.heard.new(run.daemon)
        run.heard_log += new_lines
        history.append(f'Turn {turn}: {result}')
        steps.append(dict(turn=turn, zone=run.daemon.zone.zone_id, thought=move.get('thought'), action=act, target=tgt,
                          row=move.get('row'), text=move.get('text'), result=result, heard=new_lines,
                          sim_sec=round(run.sim_t, 1)))
    prec, work, joining = run.progress()
    if work and 'work' not in found:
        found['work'] = dict(turn=turns, sim_sec=round(run.sim_t, 1), zone=run.daemon.zone.zone_id, title=work.get('title'))
    if (joining or prec.get('affiliations')) and 'faction' not in found:
        fid = (joining or {}).get('faction_induction_id') or (prec.get('affiliations') or [''])[0]
        found['faction'] = dict(turn=turns, sim_sec=round(run.sim_t, 1), zone=run.daemon.zone.zone_id, faction=fid,
                                pointed_by_lead=any(r.get('faction_id') == fid for r in leads_mod.book(prec)['leads']))
    leads = [dict(id=r.get('id'), kind=r.get('kind'), form=r.get('form'), faction=r.get('faction_id', ''),
                  target=(r.get('target') or {}).get('npc_name'), place=(r.get('target') or {}).get('place'),
                  route=r.get('route', ''), status=r.get('status'), source=r.get('source'), model=r.get('model', ''),
                  at_sim_sec=round(float(r.get('at') or CLOCK_BASE) - CLOCK_BASE, 1), line=r.get('line'),
                  rejected_model_line=r.get('rejected_model_line', ''))
             for r in leads_mod.book(prec)['leads']]
    tele = router.ai_telemetry_snapshot()
    router.shutdown(wait=False)
    return dict(zone=zone_id, tester=run.name, leads_on=leads_on, found=found, success=len(found), turns_used=len(steps),
                sim_sec=round(run.sim_t, 1), walked_m=round(run.walked, 1), zones=run.zones, tester_models=sorted(models),
                leads=leads, npc_router=tele, steps=steps)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument('--out', required=True)
    ap.add_argument('--zones', default='tat_m17aa,manm26aa,tar_m02aa')
    ap.add_argument('--turns', type=int, default=40)
    ap.add_argument('--all-testers', action='store_true', help='every tester persona on every hub')
    ap.add_argument('--only', choices=['with', 'without'], default=None)
    args = ap.parse_args()
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8', errors='replace')
    out_dir = Path(args.out).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    out_file = out_dir / f'{stamp}-lead-testers.json'
    runs = []
    with tempfile.TemporaryDirectory(prefix='guide3_blind_') as td:
        tmp = Path(td)
        ping = sbx_srv.SandboxAiRouter(_make_fake_mod_root(tmp / 'ping'), sbx_srv.SandboxServerConfig(
            zone_id='tar_m02aa', ai_provider='player2').clean())
        pr = ping.ping()
        ping.shutdown(wait=False)
        if not pr.get('ok'):
            print(f'Player2 not reachable: {pr}', flush=True)
            return 2
        zones = [z.strip() for z in args.zones.split(',') if z.strip()]
        plan = ([(zid, p) for zid in zones for p in TESTERS] if args.all_testers
                else [(zid, TESTERS[i % len(TESTERS)]) for i, zid in enumerate(zones)])
        flags = {'with': (True,), 'without': (False,)}.get(args.only, (False, True))
        for n, (zid, persona) in enumerate(plan):
            for leads_on in flags:
                r = run_one(tmp / f'run{n}_{int(leads_on)}', zid, persona, leads_on=leads_on, turns=args.turns)
                runs.append(r)
                print(f"{zid} {'with' if leads_on else 'without'} leads, {persona['name']}: {json.dumps(r['found'])} "
                      f"in {r['turns_used']} turns, {r['sim_sec']} s, zones {r['zones']}, leads "
                      f"{[(x['kind'], x['form'], x['status'], x['source']) for x in r['leads']]}", flush=True)
                out_file.write_text(json.dumps(dict(runs=runs), indent=2, ensure_ascii=False), encoding='utf-8')

    def agg(flag):
        rs = [r for r in runs if r['leads_on'] == flag]
        per = {}
        for g in ('work', 'faction'):
            hits = [r['found'][g] for r in rs if g in r['found']]
            per[g] = dict(found=len(hits), of=len(rs),
                          mean_sim_sec=round(sum(h['sim_sec'] for h in hits) / len(hits), 1) if hits else None,
                          mean_turn=round(sum(h['turn'] for h in hits) / len(hits), 1) if hits else None)
        per['faction_pointed_by_lead'] = sum(1 for r in rs if (r['found'].get('faction') or {}).get('pointed_by_lead'))
        per['leads_fired'] = sum(len(r['leads']) for r in rs)
        per['leads_worded_by_model'] = sum(1 for r in rs for x in r['leads'] if x['source'] not in ('fallback', 'pending'))
        return dict(runs=len(rs), **per)
    summary = dict(stamp=stamp, turns=args.turns, start_level=START_LEVEL, without_leads=agg(False), with_leads=agg(True))
    out_file.write_text(json.dumps(dict(summary=summary, runs=runs), indent=2, ensure_ascii=False), encoding='utf-8')
    print('SUMMARY ' + json.dumps(summary), flush=True)
    return 0


if __name__ == '__main__':
    rc = main()
    sys.stdout.flush()
    os._exit(rc)
