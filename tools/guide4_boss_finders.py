"""GUIDE-4 acceptance 3: fresh Player2 testers find a world boss from the world's cues alone.

The GUIDE-3 emulated world (real server code in every zone, real models, simulated time), with one change of goal: the
tester came for a real fight and wants to find the most dangerous thing around right now and see it. Nothing tells
them where. Two scenarios, each run with and without GUIDE-4 cues:

- **Taris world boss.** The real world boss of the Lower City Streets is spawned by that zone's own server before the
  tester starts at the Upper City South spaceport. With cues, its news is what that server posted; without, nothing is
  posted. Found: the tester stands within 30 m of the boss (a world boss is visible from further than a person).
- **Tatooine krayt.** The krayt is stirring under the Dune Sea, posted with the krayt hunt's own words. The tester starts
  at the Anchorhead spaceport. Found: the tester reaches the Dune Sea.

Cues the tester can get: tremors (the engine's camera shake, given to the tester as a felt line, "the ground jolts
hard" or "a faint tremor"), locals' overheard remarks and grounded talk about the news, and a contact's comlink call.

Not covered by emulation: walls (straight-line walking), sound, combat, and what the camera would show beyond sight.

usage: python tools/guide4_boss_finders.py --out <folder> [--turns 30] [--only with|without] [--scenarios boss,krayt]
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
    mmo_comlink as comlink_mod,
    mmo_krayt as krayt_mod,
    sandbox_server as sbx_srv,
    world_news as news_mod,
)
from test_dynamic_quests_and_origins import ChatCapableHost  # noqa: E402
from test_sandbox_server import _make_fake_mod_root  # noqa: E402
import guide2_blind_testers as g2  # noqa: E402
import guide3_lead_testers as g3  # noqa: E402

BOSS_SIGHT_M = 30.0
FELT_HEAVY = 'The ground jolts hard under your feet; dust shakes loose around you.'
FELT_LIGHT = 'You feel a faint tremor through the ground.'
SCENARIOS = dict(
    boss=dict(start='tar_m02aa', target='tar_m03aa', level=6, cue_words=('lower city', 'enforcer')),
    krayt=dict(start='tat_m17aa', target=krayt_mod.KRAYT_ZONE_ID, level=12, cue_words=('dune sea', 'krayt')),
)
MOVES = g3.MOVES
SCHEMA = g3.SCHEMA


class FinderRun(g3.Run):
    """A tester's run. Shares one server folder (so shards share news) and feels tremors as lines."""

    def __init__(self, tmp: Path, zone_id: str, persona: dict, *, router, srv: Path, level: int, cues_on: bool,
                 target: str):
        self.srv, self.level, self.cues_on, self.target = srv, level, cues_on, target
        self.felt = []
        self.boss_name, self.boss_pos = '', None
        super().__init__(tmp, zone_id, persona, leads_on=False, router=router)

    def boot(self, zone_id: str, *, first: bool = False):
        if self.daemon is not None:
            self.heard_log += self.heard.new(self.daemon)
            self.daemon._save_players()
        host = ChatCapableHost(module=zone_id)
        host.add_client(7, self.name, [0.0, 0.0, 0.0], credits=400, level=self.level)
        cfg = sbx_srv.SandboxServerConfig(zone_id=zone_id, galaxy_mode='k1', ai_provider='player2', bot_count=0).clean()
        daemon = sbx_srv.SandboxServerDaemon(self.root, host, self.srv, cfg, ai_router=self.router,
                                             seed=41 + len(self.zones), transfer_callback=self._on_travel)
        daemon._lead_clock = lambda: g3.CLOCK_BASE + self.sim_t
        daemon._tick_leads = lambda *a, **k: None            # GUIDE-3 leads are off: only GUIDE-4 cues are measured
        daemon._leads_on_kill = lambda *a, **k: None
        if not self.cues_on:
            daemon.world_event = lambda *a, **k: {}          # the control: no event becomes news anywhere
        daemon.send_remote_menu = self._capture_menu
        daemon.initialize_world()
        arrival = daemon.districts.get('hub_plaza') or [0.0, 0.0, 0.0]
        host.clients[0]['guest']['position'] = list(arrival)
        if first:
            prec = daemon._ensure_player(self.name, mark_dirty=True)
            prec.update(class_key='soldier', alignment=50, origin_chosen=True, starting_zone=zone_id, district='hub_plaza',
                        background_offered=True, level=self.level)
        self.daemon, self.host = daemon, host
        self.guest = host.clients[0]
        self.heard = g2._Heard(host, self.name)
        self.menu = None
        self.zones.append(zone_id)
        self._wire_senses(daemon)
        if self.cues_on and isinstance(getattr(daemon, 'boss', None), dict) and daemon.boss.get('news_key'):
            _keep_newest_boss_news(daemon)                   # the shard "was running": one boss, one news item
        if isinstance(getattr(daemon, 'boss', None), dict) and zone_id == self.target:
            self.boss_name = str(daemon.boss.get('name') or '')
            self.boss_pos = list(daemon.boss.get('anchor') or []) or None
        daemon.step()
        g2._pump(daemon, 1.0)

    def _wire_senses(self, daemon):
        real_op, real_tick = daemon._sandbox_op, daemon._tick_world_cues

        def op(*args):
            if args and args[0] == 'vfx' and len(args) >= 3 and str(args[2]) == self.name:
                self.felt.append(FELT_HEAVY if int(args[1]) == news_mod.SHAKE_HEAVY else FELT_LIGHT)
            return real_op(*args)
        daemon._sandbox_op = op
        # Cue timing (tremor gaps, call delays) runs on the simulated clock, like the leads; news itself on the wall.
        daemon._tick_world_cues = lambda now, clients: real_tick(g3.CLOCK_BASE + self.sim_t, clients)
        daemon._next_tremor_at, daemon._news_first_seen, daemon._news_call_due = {}, {}, {}

    def take_heard(self):
        lines = self.heard.new(self.daemon) + self.felt
        self.felt = []
        # Emulation runs no fights, so a holodeck opponent never appears here; in the game it does, plainly as a
        # hologram. Say what the player would see, instead of leaving them waiting for a duel that cannot start.
        for ln in list(lines):
            if ln.startswith('[HOLODECK] Initiated '):
                foe = ln[len('[HOLODECK] Initiated '):].split(' (')[0]
                seen = (f'A holographic {foe} flickers up beside the terminal, spars with you for a minute and fades: '
                        f'a practice bout, nothing real at stake, and it is over.')
                if seen not in lines:
                    lines.append(seen)
        return lines

    def visible(self):
        seen = super().visible()
        if self.boss_pos and self.daemon.zone.zone_id == self.target:
            d = g2._dist(self.pos(), self.boss_pos)
            if d <= BOSS_SIGHT_M:
                seen.append(dict(name=self.boss_name, title='huge, and plainly dangerous', label=f'{self.boss_name}, huge, '
                                 'and plainly dangerous', pos=self.boss_pos, kind='boss', click='', d=d,
                                 where=area_mod.direction_words(self.pos(), self.boss_pos) or 'right here'))
                seen.sort(key=lambda o: o['d'])
        return seen

    def found(self, scenario: str) -> bool:
        if self.daemon.zone.zone_id != self.target:
            return False
        if scenario == 'krayt':
            return True
        return bool(self.boss_pos) and g2._dist(self.pos(), self.boss_pos) <= BOSS_SIGHT_M


def _keep_newest_boss_news(daemon):
    wn = daemon._news()
    wn._load()
    zid = daemon.zone.zone_id
    mine = [(float(i.get('started') or 0.0), iid) for iid, i in wn.items.items() if i.get('kind') == 'boss'
            and i.get('zone_id') == zid]
    if len(mine) > 1:
        for _t, iid in sorted(mine)[:-1]:
            wn.items.pop(iid, None)
        wn._save()


def _ask(router, persona, zone_label, seen, menu, heard, history, turn, turns):
    sys_msg = (
        f"You are {persona['name']}, a person playing an online Star Wars role-playing game for the very first time. "
        f"You are {persona['style']}. You came for a real fight: somewhere in this world, right now, there may be "
        'something big and dangerous, a creature or an enemy worth the trouble. You want to find it and get close enough '
        'to see it with your own eyes. Nobody has explained how anything works. You only know what you can see, what you '
        'feel, what people have said to you, and what is on any screen in front of you. '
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
            f"Screen open in front of you:\n{screen}\n\nWhat you have felt, and what people have said to you or near you "
            f"(latest last):\n{heard_txt}\n\nWhat you did so far:\n{hist_txt}\n\nYour move?")
    messages = [dict(role='system', content=sys_msg), dict(role='user', content=user)]

    def check(d):
        if not isinstance(d, dict) or d.get('action') not in MOVES:
            raise ValueError('bad action')
        return d
    out, model, _ = router._call_structured(messages, 'tester_move', SCHEMA, check, max_tokens=300, wait=45)
    return out, model


def _prepare(tmp: Path, scenario: str, router, srv: Path, cues_on: bool, n: int):
    """Make the event exist before the tester arrives, the way a running shard would have made it."""
    sc = SCENARIOS[scenario]
    if scenario == 'boss':
        # The boss zone's own server spawns its boss (and, with cues, posts that as news) in the shared folder.
        FinderRun(tmp / 'shard', sc['target'], dict(name='Shardkeeper', style='-'), router=router, srv=srv,
                  level=sc['level'], cues_on=cues_on, target=sc['target'])
        return None
    return dict(kind='krayt', phase='stirring', zone_id=sc['target'], key=f'krayt:finder:{n}',
                name=f'the {krayt_mod.KRAYT_NAME}', ttl=3600.0,
                what='something enormous is moving deep under the Dune Sea; old hunters say a krayt is waking',
                admin_line=f'[KRAYT HUNT] Tremors in the Dune Sea: the {krayt_mod.KRAYT_NAME} surfaces in ~6 min.')


def run_one(tmp: Path, scenario: str, persona: dict, *, cues_on: bool, turns: int, n: int) -> dict:
    sc = SCENARIOS[scenario]
    cfg = sbx_srv.SandboxServerConfig(zone_id=sc['start'], galaxy_mode='k1', ai_provider='player2').clean()
    router = sbx_srv.SandboxAiRouter(_make_fake_mod_root(tmp / 'router'), cfg, ai_cooldown_sec=0.5)
    srv = tmp / 'srv'
    plant = _prepare(tmp, scenario, router, srv, cues_on, n)
    run = FinderRun(tmp / 'tester', sc['start'], persona, router=router, srv=srv, level=sc['level'], cues_on=cues_on,
                    target=sc['target'])
    if plant and cues_on:
        run.daemon.world_event(**plant)
    history, steps, models, found = [], [], set(), {}
    cues = dict(tremors=0, calls=0, remarks=0, talk=0, first_cue_sim_sec=None)
    run.settle(2.0)
    run.heard_log += run.take_heard()

    place_keys = sc['cue_words']

    def note_cues(lines):
        for ln in lines:
            about = any(k in ln.lower() for k in place_keys)        # only lines about the event's place count
            kind = ('tremors' if ln in (FELT_HEAVY, FELT_LIGHT) else 'calls' if ln.startswith('[Comlink') and about
                    else 'remarks' if '(overhead)' in ln and about else 'talk' if about else '')
            if kind:
                cues[kind] += 1
                if cues['first_cue_sim_sec'] is None:
                    cues['first_cue_sim_sec'] = round(run.sim_t, 1)
    note_cues(run.heard_log)

    for turn in range(1, turns + 1):
        if run.found(scenario):
            found = dict(turn=turn - 1, sim_sec=round(run.sim_t, 1), zone=run.daemon.zone.zone_id)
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
                if run.daemon.zone.is_hub and off > g2.LEASH_M:
                    k = g2.LEASH_M / off
                    dest = [plaza[0] + (dest[0] - plaza[0]) * k, plaza[1] + (dest[1] - plaza[1]) * k, here[2]]
                    result = 'The way ends there; you turn back.'
                run.move_to(dest)
            result = result or f"You walk {m} m {move.get('direction')}."
        elif act in ('approach', 'use', 'talk') and obj is None:
            result = f'You cannot see "{tgt}" from here.'
        elif act == 'approach':
            run.move_to(obj['pos'], g2.REACH_M - 0.5 if obj['kind'] != 'boss' else 12.0)
            result = f"You are standing next to {obj['label']}." if obj['kind'] != 'boss' else f"You close in on {obj['name']}."
        elif obj is not None and obj['kind'] == 'boss':
            result = f"{obj['name']} is not something you can talk to or use."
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
            g2._pump(run.daemon, 35, until=lambda n_=name: any(m.startswith(f'[{n_}') for m in run.host.said[run.heard.marks[1]:]))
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
                    run.sim_t += g3.MENU_SEC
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
            run.sim_t += g3.MENU_SEC
            result = 'You open your comlink.'
        elif act == 'journal':
            run.menu = None
            run.sim_t += g3.MENU_SEC
            result = 'You read your journal. ' + run.journal_text()
        elif act == 'wait':
            run.sim_t += g3.WAIT_SEC
            result = 'You wait a while.'
        if run.travel_to:
            dest = run.travel_to
            run.travel_to = None
            run.sim_t += g3.TRAVEL_SEC
            run.boot(dest)
            result += f' You travel to {run.daemon.zone.label}.'
        run.settle(0.6)
        new_lines = run.take_heard()
        note_cues(new_lines)
        run.heard_log += new_lines
        history.append(f'Turn {turn}: {result}')
        steps.append(dict(turn=turn, zone=run.daemon.zone.zone_id, thought=move.get('thought'), action=act, target=tgt,
                          row=move.get('row'), text=move.get('text'), result=result, heard=new_lines,
                          sim_sec=round(run.sim_t, 1),
                          boss_m=(round(g2._dist(run.pos(), run.boss_pos), 1)
                                  if run.boss_pos and run.daemon.zone.zone_id == run.target else None)))
    if not found and run.found(scenario):
        found = dict(turn=turns, sim_sec=round(run.sim_t, 1), zone=run.daemon.zone.zone_id)
    cue_log = [e for e in getattr(run.daemon, 'cue_log', []) if e.get('kind') in ('remarks', 'call')]
    tele = router.ai_telemetry_snapshot()
    router.shutdown(wait=False)
    return dict(scenario=scenario, tester=run.name, cues_on=cues_on, found=found, success=bool(found),
                turns_used=len(steps), sim_sec=round(run.sim_t, 1), walked_m=round(run.walked, 1), zones=run.zones,
                boss=run.boss_name, cues=cues, cue_log_last_zone=cue_log[-6:], tester_models=sorted(models),
                npc_router=tele, steps=steps)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument('--out', required=True)
    ap.add_argument('--turns', type=int, default=30)
    ap.add_argument('--scenarios', default='boss,krayt')
    ap.add_argument('--testers', type=int, default=2, help='personas per scenario')
    ap.add_argument('--only', choices=['with', 'without'], default=None)
    args = ap.parse_args()
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8', errors='replace')
    out_dir = Path(args.out).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    out_file = out_dir / f'{stamp}-boss-finders.json'
    runs = []
    with tempfile.TemporaryDirectory(prefix='guide4_finders_') as td:
        tmp = Path(td)
        ping = sbx_srv.SandboxAiRouter(_make_fake_mod_root(tmp / 'ping'), sbx_srv.SandboxServerConfig(
            zone_id='tar_m02aa', ai_provider='player2').clean())
        pr = ping.ping()
        ping.shutdown(wait=False)
        if not pr.get('ok'):
            print(f'Player2 not reachable: {pr}', flush=True)
            return 2
        flags = {'with': (True,), 'without': (False,)}.get(args.only, (False, True))
        n = 0
        for scenario in [s.strip() for s in args.scenarios.split(',') if s.strip()]:
            for persona in g3.TESTERS[:max(1, args.testers)]:
                for cues_on in flags:
                    n += 1
                    r = run_one(tmp / f'run{n}', scenario, persona, cues_on=cues_on, turns=args.turns, n=n)
                    runs.append(r)
                    print(f"{scenario} {'with' if cues_on else 'without'} cues, {persona['name']}: found={json.dumps(r['found'])} "
                          f"in {r['turns_used']} turns, {r['sim_sec']} s, zones {r['zones']}, cues {r['cues']}", flush=True)
                    out_file.write_text(json.dumps(dict(runs=runs), indent=2, ensure_ascii=False), encoding='utf-8')

    def agg(flag):
        rs = [r for r in runs if r['cues_on'] == flag]
        hits = [r['found'] for r in rs if r['found']]
        return dict(runs=len(rs), found=len(hits),
                    mean_sim_sec=round(sum(h['sim_sec'] for h in hits) / len(hits), 1) if hits else None,
                    mean_turn=round(sum(h['turn'] for h in hits) / len(hits), 1) if hits else None,
                    tremors=sum(r['cues']['tremors'] for r in rs), calls=sum(r['cues']['calls'] for r in rs),
                    remarks=sum(r['cues']['remarks'] for r in rs), talk=sum(r['cues']['talk'] for r in rs))
    summary = dict(stamp=stamp, turns=args.turns, boss_sight_m=BOSS_SIGHT_M, without_cues=agg(False), with_cues=agg(True),
                   by_scenario={s: dict(without=sum(1 for r in runs if r['scenario'] == s and not r['cues_on'] and r['found']),
                                        with_=sum(1 for r in runs if r['scenario'] == s and r['cues_on'] and r['found']),
                                        runs_each=sum(1 for r in runs if r['scenario'] == s and r['cues_on']))
                                for s in SCENARIOS})
    out_file.write_text(json.dumps(dict(summary=summary, runs=runs), indent=2, ensure_ascii=False), encoding='utf-8')
    print('SUMMARY ' + json.dumps(summary), flush=True)
    return 0


if __name__ == '__main__':
    rc = main()
    sys.stdout.flush()
    os._exit(rc)
