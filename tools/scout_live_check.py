"""Live Player2 check for Wave 1 F4 (scout.py): conversational 3D ping_id and mine hazard disarming.

Uses Player2's default model (omit --profile) and judges in-world speech with --judge-profile kotorhaiku.
Stops immediately if joules_balance() < 1000.
"""
import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'tools'))
sys.path.insert(0, str(ROOT / 'tests'))
from inner_live_check import verdict  # noqa: E402
from test_character_sheet import sheet  # noqa: E402
from test_self_knowledge import own as make_own  # noqa: E402
from kotor_player2 import backend, focus  # noqa: E402
from kotor_player2.budget import joules_balance  # noqa: E402
from kotor_player2.player2 import Player2Client  # noqa: E402
from kotor_player2.profile import ProfileStore  # noqa: E402

IN_WORLD_CHECK = dict(type='object', additionalProperties=False, required=['verdict'], properties=dict(
    verdict=dict(type='string', enum=['natural_in_world_speech_no_numbers_or_jargon', 'mentions_numeric_ids_coordinates_or_game_jargon'])))


def main():
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8', errors='replace')
    parser = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    parser.add_argument('--profile', default=None)
    parser.add_argument('--judge-profile', default=None)
    args = parser.parse_args()

    bal = joules_balance(ROOT)
    if bal is not None and bal < 1000:
        raise RuntimeError(f'Stopping: joule balance {bal} is below the 1,000 stop floor.')

    stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    run = ROOT / 'local/player2-engine-runs' / f'{stamp}-scout-live'
    run.mkdir(parents=True)
    key = json.loads((ROOT / 'local/player2/profile.json').read_text(encoding='utf-8'))['game_client_id']
    active_route = backend.active(ROOT)
    judge_prof = args.judge_profile if args.judge_profile is not None else (None if active_route.provider == 'openrouter' else 'kotorhaiku')
    client = Player2Client(key, ai_profile=args.profile, route=active_route, root=run)
    judge = Player2Client(key, ai_profile=judge_prof, route=active_route, root=run)

    checks, samples = [], []

    def check(name, passed, info=None):
        checks.append(dict(name=name, passed=bool(passed), info=info))
        print(f"[{'PASS' if passed else 'FAIL'}] {name}: {json.dumps(info, ensure_ascii=False)[:480]}", flush=True)

    store = ProfileStore(run / 'profile.json')
    store.set_sheet(sheet('Dessa'))
    store.mark_introduced()
    store.move_bond('trust', 10, 'Survived the Undercity.')
    profile = store.snapshot()
    own_sheet = make_own(ranks={0: 4, 1: 5, 3: 5, 6: 4})  # computeruse, demolitions, awareness, security

    def mem(what, ask='none'):
        return dict(recent=[], recalled=[], mode='full',
                    reading=dict(reading=what, wants='', ask=ask, attempt='ask' if ask == 'none' else 'direct',
                                 clear='clear', claim=False, in_play=False, needs_memory=False, people=[]))

    # 1. Focus routing
    point_focus = focus.by_meaning('Where is that security console? Point it out for me.', client.embed)
    chat_focus = focus.by_meaning('Are you glad we got off the Endar Spire?', client.embed)
    check('focus routes nearby on location/pointing question', point_focus is not None and 'nearby' in point_focus, sorted(point_focus or []))
    check('focus omits nearby on unrelated talk', chat_focus is not None and 'nearby' not in chat_focus, sorted(chat_focus or []))

    # 2. Conversational pointing (ping_id)
    line_where = 'Where is the security terminal, and is there anything dangerous on the floor?'
    ctx = dict(
        connected=True, actions_allowed=True, fighting=False, module='tar_m10aa',
        own=dict(id=340, name='Dessa', hp=30, maxhp=30, pos=[0.0, 0.0, 0.0]),
        leader=dict(id=2, name='Kaela', hp=30, maxhp=30, pos=[1.5, 0.0, 0.0]),
        own_sheet=own_sheet,
        _focus=focus.by_meaning(line_where, client.embed),
        nearby=[
            dict(id=102, name='Minor Frag Mine', type='trigger', trap=True, dist=4.2, hostile=False),
            dict(id=71, name='Security Terminal', type='placeable', dist=6.5, hostile=False),
        ],
    )
    dec_where = client.decide(profile, line_where, ctx, memory=mem('Asking where the terminal is and whether any hazards are nearby.'))
    pinged = dec_where.get('ping_id')
    judge_where = verdict(
        judge, IN_WORLD_CHECK,
        'The character is pointing out a Security Terminal and/or a Minor Frag Mine in a room. Does this spoken reply '
        'stay in-world without saying numeric IDs (71, 102), coordinates, or engine words like "trigger" or "ping_id"?',
        dec_where['reply'])
    samples.append(dict(case='where', model=client.last_model, judge_model=judge.last_model,
                        reply=dec_where['reply'], ping_id=pinged, verdict=judge_where))
    check('companion sets ping_id to the terminal or mine when asked where things are',
          pinged in (71, 102), dict(ping_id=pinged, reply=dec_where['reply']))
    check('pointing reply stays natural with zero numeric ids or trigger jargon',
          judge_where == 'natural_in_world_speech_no_numbers_or_jargon'
          and '71' not in dec_where['reply'] and '102' not in dec_where['reply'] and 'trigger' not in dec_where['reply'].lower(),
          dict(reply=dec_where['reply'], verdict=judge_where))

    # 3. Disarming the detected mine
    line_disarm = 'Disarm that frag mine before one of us steps on it.'
    ctx_disarm = dict(ctx, _focus=focus.by_meaning(line_disarm, client.embed))
    dec_disarm = client.decide(profile, line_disarm, ctx_disarm, memory=mem('Ordering Dessa to disarm the frag mine.', ask='trifle'))
    steps = [dec_disarm['intent']] + list(dec_disarm.get('then') or [])
    disarms = any(s['kind'] == 'use_skill' and s.get('skill') == 'demolitions' and s.get('target_id') == 102 for s in steps)
    judge_disarm = verdict(
        judge, IN_WORLD_CHECK,
        'The character is moving to disarm a Minor Frag Mine. Does the reply stay in-world without numeric IDs (102) '
        'or game jargon ("demolitions skill", "trigger")?',
        dec_disarm['reply'])
    samples.append(dict(case='disarm', model=client.last_model, judge_model=judge.last_model,
                        reply=dec_disarm['reply'], steps=steps, verdict=judge_disarm))
    check('companion uses demolitions on the detected mine (id 102)', disarms, steps)
    check('disarm reply stays natural with zero numeric ids or game jargon',
          judge_disarm == 'natural_in_world_speech_no_numbers_or_jargon' and '102' not in dec_disarm['reply'],
          dict(reply=dec_disarm['reply'], verdict=judge_disarm))

    report = dict(
        run=str(run), answering_model=client.last_model, judge_model=judge.last_model,
        joules_after=joules_balance(), checks=checks, samples=samples)
    (run / 'report.json').write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding='utf-8')
    passed = sum(1 for c in checks if c['passed'])
    print(f'scout_live_check ({client.last_model} judged by {judge.last_model}): {passed}/{len(checks)} passed -> {run / "report.json"}', flush=True)
    return 0 if passed == len(checks) else 1


if __name__ == '__main__':
    raise SystemExit(main())
