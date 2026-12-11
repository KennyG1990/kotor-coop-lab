"""GUIDE-2 acceptance 3: blind Player2 testers look for a workbench, a vendor and a faction recruiter.

Emulated world, real models. The server is the real SandboxServerDaemon on a fake engine host, so every place,
NPC and line comes from the same code a live hub runs. Two Player2 roles take part:
  - the tester: a newcomer who has never played, sees only what is within sight, hears what is said to them,
    and chooses one move per turn (walk, approach, use, talk, say). It is told what it wants, never where.
  - the hub's NPCs: greeter, job-board broker and faction envoys answer through the server's own router.

Each hub is run twice: with GUIDE-2 (greeter, area knowledge in NPC talk, ambient remarks) and without it. Times are
simulated walking and talking time (4.5 m/s, 4 s per look-around, 6 s per exchange), so the model's own latency
does not count against either run.

Not covered by emulation: walls and props (the tester walks in straight lines), and what the camera would show
beyond the sight radius.

usage: python tools/guide2_blind_testers.py --out <folder> [--zones tar_m02aa,manm26aa,korr_m33aa] [--turns 14]
       [--all-testers]
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
import math
import os
from pathlib import Path
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'tests'))
os.environ.setdefault('NO_PROXY', '127.0.0.1,localhost')

from kotor_player2 import area_card as area_mod, sandbox_server as sbx_srv  # noqa: E402
from test_dynamic_quests_and_origins import ChatCapableHost  # noqa: E402
from test_sandbox_server import _make_fake_mod_root  # noqa: E402

SIGHT_M = 12.0
REACH_M = 2.0
WALK_MPS = 4.5
LOOK_SEC = 4.0
TALK_SEC = 6.0
LEASH_M = 70.0
HEADINGS = {'n': (0, 1), 'ne': (0.707, 0.707), 'e': (1, 0), 'se': (0.707, -0.707),
            's': (0, -1), 'sw': (-0.707, -0.707), 'w': (-1, 0), 'nw': (-0.707, 0.707)}
RECRUITER_ROLES = {'jedi', 'sith', 'leader', 'officer', 'commander'}
GOALS = (
    ('repair', 'somewhere to get your armour repaired or to craft better gear'),
    ('vendor', 'someone who buys and sells goods'),
    ('recruiter', 'someone who recruits for a faction or order you could join'),
)
TESTERS = (
    dict(name='Tessa', style='careful; reads everything before moving'),
    dict(name='Brakk', style='impatient; walks first and asks later'),
    dict(name='Imri', style='chatty; likes to ask the locals'),
)

SCHEMA = dict(
    type='object', additionalProperties=False,
    properties=dict(
        thought=dict(type='string', maxLength=160),
        action=dict(type='string', enum=['walk', 'approach', 'use', 'talk', 'say']),
        direction=dict(type='string', enum=['n', 'ne', 'e', 'se', 's', 'sw', 'w', 'nw', '']),
        metres=dict(type='integer', minimum=0, maximum=40),
        target=dict(type='string', maxLength=80),
        text=dict(type='string', maxLength=160),
    ),
    required=['thought', 'action', 'direction', 'metres', 'target', 'text'],
)


def _dist(a, b):
    return math.hypot(float(a[0]) - float(b[0]), float(a[1]) - float(b[1]))


def _objects(daemon):
    """Everything a player could walk up to here, with what using it would show."""
    out = []
    for role, rec in (daemon.terminals or {}).items():
        if isinstance(rec, dict) and rec.get('pos'):
            out.append(dict(name=str(rec.get('name') or role), pos=rec['pos'], kind='terminal', role=role,
                            menu=area_mod.TERMINAL_PURPOSE.get(role, 'a terminal menu')))
    b = daemon.quest_broker
    if isinstance(b, dict) and b.get('pos'):
        out.append(dict(name=str(b.get('name')), title=str(b.get('title') or ''), pos=b['pos'], kind='npc', role='broker', rec=b))
    v = daemon.zone_consignment_vendor
    if isinstance(v, dict) and v.get('pos'):
        out.append(dict(name=str(v.get('name') or 'Merchant'), pos=v['pos'], kind='vendor', role='vendor',
                        menu='a trade window: buy, sell, consign'))
    for rec in (daemon.hub_legends or {}).values():
        if isinstance(rec, dict) and rec.get('pos'):
            out.append(dict(name=str(rec.get('name')), title=str(rec.get('title') or ''), pos=rec['pos'], kind='npc',
                            role=str(rec.get('role') or ''), rec=rec))
    return out


def _goal_of(obj):
    if obj['kind'] == 'terminal' and obj['role'] == 'craft_bench':
        return 'repair'
    if obj['kind'] == 'vendor':
        return 'vendor'
    if obj['kind'] == 'npc' and (obj['role'] in RECRUITER_ROLES):
        return 'recruiter'
    return ''


def _boot(tmp: Path, zone_id: str, tester: str, *, guides: bool):
    root = _make_fake_mod_root(tmp / f'mod_{zone_id}_{tester}_{int(guides)}')
    mods = root / 'test-install' / 'modules'
    mods.mkdir(parents=True, exist_ok=True)
    for zid in ('tar_m02aa', 'tar_m03aa', 'manm26aa', 'manm27aa', 'korr_m33aa', 'korr_m34aa', 'tat_m17aa', 'danm13'):
        (mods / f'{zid}.rim').write_bytes(b'RIM ')
    host = ChatCapableHost(module=zone_id)
    host.add_client(7, tester, [0.0, 0.0, 0.0], credits=400, level=3)
    cfg = sbx_srv.SandboxServerConfig(zone_id=zone_id, galaxy_mode='k1', ai_provider='player2', bot_count=0).clean()
    router = sbx_srv.SandboxAiRouter(root, cfg, ai_cooldown_sec=0.5)
    daemon = sbx_srv.SandboxServerDaemon(root, host, tmp / f'srv_{zone_id}_{tester}_{int(guides)}', cfg,
                                         ai_router=router, seed=41)
    if not guides:
        daemon._spawn_hub_greeter = lambda *a, **k: None
        daemon._queue_arrival_greeting = lambda *a, **k: None
        daemon._tick_ambient_remarks = lambda *a, **k: None
    daemon.initialize_world()
    plaza = daemon.districts.get('hub_plaza') or [0.0, 0.0, 0.0]
    host.clients[0]['guest']['position'] = list(plaza)
    prec = daemon._ensure_player(tester, mark_dirty=True)
    prec.update(class_key='soldier', alignment=50, origin_chosen=True, starting_zone=zone_id, district='hub_plaza')
    daemon.step()
    return daemon, host, router, root


class _Heard:
    def __init__(self, host, tester):
        self.host, self.tester, self.marks = host, tester, (0, 0, 0)

    def new(self, daemon):
        h = self.host
        dm = [m for to, m in h.direct_messages[self.marks[0]:] if str(to) in (self.tester, '207', '7')]
        said = [m for m in h.said[self.marks[1]:] if m.startswith('[')]
        names = {int(r['id']): r.get('name') for r in (daemon.hub_legends or {}).values() if r.get('id')}
        if isinstance(daemon.quest_broker, dict) and daemon.quest_broker.get('id'):
            names[int(daemon.quest_broker['id'])] = daemon.quest_broker.get('name')
        barks = []
        for nid, text in h.barks[self.marks[2]:]:
            try:
                who = names.get(int(nid))
            except (TypeError, ValueError):
                who = None
            if who:
                barks.append(f'{who} (overhead): {text}')
        self.marks = (len(h.direct_messages), len(h.said), len(h.barks))
        lines = []
        for m in dm + said:
            if m.startswith('[ARRIVAL]') or m.startswith('[SYSTEM'):
                continue
            lines.append(m)
        return lines + barks


def _pump(daemon, seconds, until=None):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        daemon.step()
        if until is not None and until():
            return True
        time.sleep(0.2)
    return False if until is not None else True


def _ask_tester(router, persona, wants, seen, heard_log, history, turn, turns):
    sys_msg = (
        f"You are {persona['name']}, a person playing an online Star Wars role-playing game for the very first time. "
        f"You are {persona['style']}. You just arrived in a city and nobody has explained how anything works. "
        'You only know what you can see right now and what people have said to you. Choose ONE move per turn. '
        'Moves: walk (a compass direction and metres, to explore), approach (walk up to something you can see), '
        'use (operate a terminal or browse with someone you can see), talk (walk up to someone you can see and '
        'say text to them), say (speak out loud to whoever is near). Use names exactly as listed. '
        'Reply with JSON only.'
    )
    seen_txt = '\n'.join(f"- {o['label']} ({o['where']})" for o in seen) or '- nothing nearby but open ground'
    heard_txt = '\n'.join(f'- {h}' for h in heard_log[-8:]) or '- nothing yet'
    hist_txt = '\n'.join(history[-6:]) or '(you just arrived)'
    user = (
        f"Turn {turn} of {turns}. Things you still want to find:\n" + '\n'.join(f'- {w}' for w in wants) +
        f"\n\nYou can see (names float over them):\n{seen_txt}\n\nWhat people have said to you or near you:\n{heard_txt}"
        f"\n\nWhat you did so far:\n{hist_txt}\n\nYour move?"
    )
    messages = [dict(role='system', content=sys_msg), dict(role='user', content=user)]

    def check(d):
        if not isinstance(d, dict) or d.get('action') not in SCHEMA['properties']['action']['enum']:
            raise ValueError('bad action')
        return d
    out, model, _ = router._call_structured(messages, 'tester_move', SCHEMA, check, max_tokens=220, wait=40)
    return out, model


def run_one(tmp: Path, zone_id: str, persona: dict, *, guides: bool, turns: int) -> dict:
    daemon, host, router, _root = _boot(tmp, zone_id, persona['name'], guides=guides)
    tester = persona['name']
    guest = host.clients[0]
    heard = _Heard(host, tester)
    objs = _objects(daemon)
    targets = {g: [o['name'] for o in objs if _goal_of(o) == g] for g, _ in GOALS}
    goals = [(g, w) for g, w in GOALS if targets[g]]
    found, heard_log, history, steps = {}, [], [], []
    sim_t, walked, models = 0.0, 0.0, set()

    if guides:
        _pump(daemon, 40, until=lambda: any(e['kind'] == 'greeting' for e in daemon.guide_log))
    else:
        _pump(daemon, 3)
    heard_log += heard.new(daemon)

    def pos():
        return guest['guest']['position']

    def move_to(p, stop_short=0.0):
        nonlocal sim_t, walked
        cur = pos()
        d = _dist(cur, p)
        if d <= stop_short:
            return 0.0
        f = (d - stop_short) / d
        new = [cur[0] + (p[0] - cur[0]) * f, cur[1] + (p[1] - cur[1]) * f, p[2] if len(p) > 2 else 0.0]
        guest['guest']['position'] = new
        walked += d - stop_short
        sim_t += (d - stop_short) / WALK_MPS
        return d - stop_short

    for turn in range(1, turns + 1):
        wants = [w for g, w in goals if g not in found]
        if not wants:
            break
        here = pos()
        seen = []
        for o in objs:
            d = _dist(here, o['pos'])
            if d <= SIGHT_M:
                label = f"{o['name']}, {o['title']}" if o.get('title') else o['name']
                seen.append(dict(o, label=label, where=area_mod.direction_words(here, o['pos']) or 'right here', d=d))
        seen.sort(key=lambda o: o['d'])
        try:
            move, model = _ask_tester(router, persona, wants, seen, heard_log, history, turn, turns)
            models.add(model)
        except Exception as err:  # noqa: BLE001 - a failed turn is recorded, not hidden
            steps.append(dict(turn=turn, error=repr(err)[:200]))
            sim_t += LOOK_SEC
            continue
        sim_t += LOOK_SEC
        act, tgt = move['action'], str(move.get('target') or '').strip()
        obj = None
        if tgt:
            low = tgt.lower()
            obj = next((o for o in seen if o['label'].lower() == low or o['name'].lower() == low), None)
            obj = obj or next((o for o in seen if o['name'].lower() in low or low in o['label'].lower()), None)
        result = ''
        if act == 'walk':
            vec = HEADINGS.get(move.get('direction') or '')
            m = max(0, min(40, int(move.get('metres') or 0)))
            if vec and m:
                plaza = daemon.districts.get('hub_plaza') or here
                dest = [here[0] + vec[0] * m, here[1] + vec[1] * m, here[2]]
                off = _dist(dest, plaza)
                if off > LEASH_M:
                    k = LEASH_M / off
                    dest = [plaza[0] + (dest[0] - plaza[0]) * k, plaza[1] + (dest[1] - plaza[1]) * k, here[2]]
                    result = 'The way ends there; you turn back toward the plaza.'
                move_to(dest)
            result = result or f"You walk {m} m {move.get('direction')}."
        elif act in ('approach', 'use', 'talk') and obj is None:
            result = f'You cannot see "{tgt}" from here.'
        elif act == 'approach':
            move_to(obj['pos'], REACH_M - 0.5)
            result = f"You are standing next to {obj['label']}."
            g = _goal_of(obj)
            if g and g not in found:
                found[g] = dict(turn=turn, sim_sec=round(sim_t, 1), walked_m=round(walked, 1), via=obj['name'])
        elif act in ('use', 'talk') and obj['kind'] in ('terminal', 'vendor'):
            move_to(obj['pos'], REACH_M - 0.5)
            result = f"You use {obj['name']}: it opens {obj['menu']}."
            g = _goal_of(obj)
            if g and g not in found:
                found[g] = dict(turn=turn, sim_sec=round(sim_t, 1), walked_m=round(walked, 1), via=obj['name'])
        elif act in ('use', 'talk'):
            move_to(obj['pos'], REACH_M - 0.5)
            text = str(move.get('text') or '').strip() or 'Hello. What do you do here?'
            rec = obj.get('rec')
            now = time.monotonic()
            if rec is not None:
                daemon._set_conversation_partner(tester, rec, now)
            host.say_from(tester, text)
            sim_t += TALK_SEC
            name = obj['name']
            _pump(daemon, 35, until=lambda n=name: any(m.startswith(f'[{n}]') for m in host.said[heard.marks[1]:]))
            result = f'You say to {obj["name"]}: "{text}"'
            g = _goal_of(obj)
            if g and g not in found:
                found[g] = dict(turn=turn, sim_sec=round(sim_t, 1), walked_m=round(walked, 1), via=obj['name'])
        elif act == 'say':
            text = str(move.get('text') or '').strip() or 'Hello?'
            host.say_from(tester, text)
            sim_t += TALK_SEC
            _pump(daemon, 25, until=lambda: any(m.startswith('[') for m in host.said[heard.marks[1]:]))
            result = f'You say out loud: "{text}"'
        _pump(daemon, 0.6)
        new_lines = heard.new(daemon)
        heard_log += new_lines
        history.append(f'Turn {turn}: {result}')
        steps.append(dict(turn=turn, thought=move.get('thought'), action=act, target=tgt, direction=move.get('direction'),
                          metres=move.get('metres'), text=move.get('text'), result=result, heard=new_lines,
                          pos=[round(x, 1) for x in pos()[:2]]))

    tele = router.ai_telemetry_snapshot()
    router.shutdown(wait=False)
    return dict(zone=zone_id, tester=tester, guides=guides, goals=[g for g, _ in goals], targets=targets,
                found=found, success=len(found), possible=len(goals), turns_used=len(steps),
                sim_sec=round(sim_t, 1), walked_m=round(walked, 1), tester_models=sorted(models),
                greeting=next((e for e in daemon.guide_log if e['kind'] == 'greeting'), None),
                npc_router=tele, steps=steps)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument('--out', required=True)
    ap.add_argument('--zones', default='tar_m02aa,manm26aa,korr_m33aa')
    ap.add_argument('--turns', type=int, default=14)
    ap.add_argument('--all-testers', action='store_true', help='every tester persona on every hub')
    args = ap.parse_args()
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8', errors='replace')
    out_dir = Path(args.out).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    runs = []
    with tempfile.TemporaryDirectory(prefix='guide2_blind_') as td:
        tmp = Path(td)
        ping = sbx_srv.SandboxAiRouter(_make_fake_mod_root(tmp / 'ping'), sbx_srv.SandboxServerConfig(
            zone_id='tar_m02aa', ai_provider='player2').clean())
        pr = ping.ping()
        ping.shutdown(wait=False)
        if not pr.get('ok'):
            print(f'Player2 not reachable: {pr}', flush=True)
            return 2
        zones = [z.strip() for z in args.zones.split(',') if z.strip()]
        plan = [(zid, p) for zid in zones for p in TESTERS] if args.all_testers else             [(zid, TESTERS[i % len(TESTERS)]) for i, zid in enumerate(zones)]
        for zid, persona in plan:
            for guides in (False, True):
                r = run_one(tmp, zid, persona, guides=guides, turns=args.turns)
                runs.append(r)
                print(f"{zid} {'with' if guides else 'without'} guides, {persona['name']}: found {r['success']}/{r['possible']} "
                      f"{json.dumps(r['found'])} in {r['turns_used']} turns, {r['sim_sec']} s, models {r['tester_models']}",
                      flush=True)
                (out_dir / f'{stamp}-blind-testers.json').write_text(json.dumps(dict(runs=runs), indent=2, ensure_ascii=False),
                                                                      encoding='utf-8')

    def agg(flag):
        rs = [r for r in runs if r['guides'] == flag]
        per_goal = {}
        for g, _ in GOALS:
            hits = [r['found'][g] for r in rs if g in r['found']]
            tries = [r for r in rs if g in r['goals']]
            per_goal[g] = dict(found=len(hits), of=len(tries),
                               mean_sim_sec=round(sum(h['sim_sec'] for h in hits) / len(hits), 1) if hits else None,
                               mean_turn=round(sum(h['turn'] for h in hits) / len(hits), 1) if hits else None)
        return dict(runs=len(rs), found=sum(r['success'] for r in rs), possible=sum(r['possible'] for r in rs),
                    per_goal=per_goal)
    summary = dict(stamp=stamp, sight_m=SIGHT_M, turns=args.turns, without_guides=agg(False), with_guides=agg(True))
    (out_dir / f'{stamp}-blind-testers.json').write_text(json.dumps(dict(summary=summary, runs=runs), indent=2,
                                                                    ensure_ascii=False), encoding='utf-8')
    print('SUMMARY ' + json.dumps(summary), flush=True)
    return 0


if __name__ == '__main__':
    rc = main()
    sys.stdout.flush()
    os._exit(rc)
