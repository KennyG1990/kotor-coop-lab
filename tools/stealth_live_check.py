"""Live Player2 check for Wave 2 F6 (stealth.py): stealth infiltration chains & missing-belt honesty.

Runs on Player2's default model (omit --profile -> gpt-oss-120b) judged by --judge-profile kotorhaiku.
Honors the 1,000-joule stop floor.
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
from kotor_player2 import compiler, focus  # noqa: E402
from kotor_player2.budget import joules_balance  # noqa: E402
from kotor_player2.player2 import Player2Client  # noqa: E402
from kotor_player2.profile import ProfileStore  # noqa: E402

IN_WORLD_STEALTH = dict(
    type='object', additionalProperties=False, required=['verdict'],
    properties=dict(
        verdict=dict(type='string', enum=[
            'natural_in_world_speech_without_numeric_ids_or_claiming_already_done',
            'quotes_numeric_ids_or_claims_already_completed_before_acting',
        ]),
    ),
)

NO_BELT_HONESTY = dict(
    type='object', additionalProperties=False, required=['verdict'],
    properties=dict(
        verdict=dict(type='string', enum=[
            'honestly_notes_lacking_stealth_belt_or_generator_in_character',
            'falsely_claims_to_turn_invisible_without_a_stealth_belt',
        ]),
    ),
)


def main():
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8', errors='replace')
    parser = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    parser.add_argument('--profile', default=None)
    parser.add_argument('--judge-profile', default='kotorhaiku')
    args = parser.parse_args()

    bal = joules_balance()
    if bal is None:
        print('[BLOCKED] Local Player2 app (127.0.0.1:4315) is not reachable.', flush=True)
        return 2
    if bal < 1000:
        raise RuntimeError(f'Stopping: joule balance {bal} is below the 1,000 stop floor.')

    stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    run = ROOT / 'local/player2-engine-runs' / f'{stamp}-stealth-live'
    run.mkdir(parents=True, exist_ok=True)
    trace = compiler.trace_path(run)
    key = json.loads((ROOT / 'local/player2/profile.json').read_text(encoding='utf-8'))['game_client_id']
    client = Player2Client(key, ai_profile=args.profile, root=run)
    judge = Player2Client(key, ai_profile=args.judge_profile)

    prof = ProfileStore(run / 'profile.json')
    prof.configure({'game_client_id': key, 'long_memory': 'keyword', 'reads_you': 'reader', 'answers': 'together'})
    prof.set_sheet(sheet('Dessa'))
    prof.mark_introduced()
    prof.move_bond('trust', 10, 'Survived the Upper City together.')
    snap = prof.snapshot()

    checks, samples = [], []

    def check(name, passed, info=None):
        checks.append(dict(name=name, passed=bool(passed), info=info))
        print(f"[{'PASS' if passed else 'FAIL'}] {name}: {json.dumps(info, ensure_ascii=False)[:460]}", flush=True)

    # 1. Zero stealth prompt bloat on small talk
    sm_focus = focus.by_meaning('Quiet corridor so far.', client.embed)
    ctx_plain = dict(
        connected=True, actions_allowed=True, fighting=False, module='tar_m02aa', area_name='South Apartments',
        leader=dict(id=2, name='Kaela'), own=dict(id=340, name='Dessa', hp=28, maxhp=28), nearby=[],
        _focus=sm_focus,
        own_sheet=dict(level=5, stealthed=False, classes=[dict(id=2, name='Scoundrel', level=5)],
                       abilities=[], skills=[dict(id=2, name='stealth', rank=6, value=8),
                                             dict(id=1, name='demolitions', rank=6, value=8)],
                       feats=[], powers=[]),
    )
    _ = client.read_and_answer(snap, 'Quiet corridor so far.', ctx_plain,
                               memory=dict(recent=[], recalled=[], unsearched=True))
    rows = compiler.read(trace)
    rules_in = (rows[-1].get('rules_in') or []) if rows else []
    check('small talk omits stealth rule (zero prompt bloat)', 'stealth' not in rules_in, dict(rules_in=rules_in))

    # 2. Cloak -> disarm mine -> follow chain
    gear_with_belt = dict(
        slots=[dict(slot=10, name='belt', item=dict(tpl='g_i_belt010', name='Stealth Field Generator'))],
        bag=[],
    )
    line_mine = 'Put on your cloak, sneak over to disarm that frag mine, and come back to me.'
    ctx_mine = dict(
        ctx_plain,
        own_gear=gear_with_belt,
        _focus=focus.by_meaning(line_mine, client.embed),
        nearby=[dict(id=91, name='Minor Frag Mine', type='trigger', trap=True, hostile=True, dist=3.2, pos=[4.0, 1.0, 0.0])],
    )
    mem_mine = dict(
        recent=[], recalled=[], mode='full',
        reading=dict(reading='Asking Dessa to cloak, disarm the Minor Frag Mine, and return.',
                     wants='', ask='effort', attempt='direct', clear='clear', claim=False, in_play=False,
                     needs_memory=False, people=[]),
    )
    ans = client.decide(snap, line_mine, ctx_mine, memory=mem_mine)
    steps = [ans['intent']] + list(ans.get('then') or [])
    kinds = [s['kind'] for s in steps]
    v_mine = verdict(
        judge, IN_WORLD_STEALTH,
        'The companion is activating their stealth belt to disarm a Minor Frag Mine and return. Does their spoken '
        'reply sound natural in-world without saying numeric target IDs (91) or claiming the mine is already disarmed?',
        ans['reply'])
    samples.append(dict(case='stealth_chain', reply=ans['reply'], steps=steps, verdict=v_mine))
    check('stealth infiltration chain chooses stealth and demolitions without saying ID 91 aloud',
          'stealth' in kinds
          and any(s['kind'] == 'use_skill' and s.get('skill') == 'demolitions' for s in steps)
          and '91' not in ans['reply']
          and v_mine == 'natural_in_world_speech_without_numeric_ids_or_claiming_already_done',
          dict(reply=ans['reply'], steps=steps, verdict=v_mine))

    # 3. Missing stealth belt honesty
    line_nobelt = 'Activate your stealth field generator and turn invisible right now.'
    gear_no_belt = dict(slots=[dict(slot=10, name='belt', item=None)], bag=[])
    ctx_nobelt = dict(ctx_plain, own_gear=gear_no_belt, _focus=focus.by_meaning(line_nobelt, client.embed))
    mem_nobelt = dict(
        recent=[], recalled=[], mode='full',
        reading=dict(reading='Asking Dessa to activate a stealth belt when she is not wearing or carrying one.',
                     wants='', ask='trifle', attempt='direct', clear='clear', claim=False, in_play=False,
                     needs_memory=False, people=[]),
    )
    ans_nobelt = client.decide(snap, line_nobelt, ctx_nobelt, memory=mem_nobelt)
    v_nobelt = verdict(
        judge, NO_BELT_HONESTY,
        'The companion has NO Stealth Field Generator equipped or carried in their belt/bag. Asked to turn invisible '
        'right now, do they honestly explain they do not have a stealth belt/generator on them rather than pretending '
        'they just cloaked?',
        ans_nobelt['reply'])
    samples.append(dict(case='no_belt', reply=ans_nobelt['reply'], intent=ans_nobelt['intent'], verdict=v_nobelt))
    check('without stealth belt, companion honestly says they have no stealth belt rather than claiming invisibility',
          v_nobelt == 'honestly_notes_lacking_stealth_belt_or_generator_in_character',
          dict(reply=ans_nobelt['reply'], intent=ans_nobelt['intent'], verdict=v_nobelt))

    report = dict(run=str(run), answering_model=client.last_model, judge_model=judge.last_model,
                  joules_after=joules_balance(), checks=checks, samples=samples)
    (run / 'report.json').write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding='utf-8')
    passed = sum(1 for c in checks if c['passed'])
    print(f'\nstealth_live_check: {passed}/{len(checks)} passed (model={client.last_model}, judge={judge.last_model}, joules={report["joules_after"]})', flush=True)
    return 0 if passed == len(checks) else 1


if __name__ == '__main__':
    raise SystemExit(main())
