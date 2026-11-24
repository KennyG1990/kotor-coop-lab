"""Live Player2 check for Wave 1 F1 (prep.py): focus routing, pre-fight prep chains, and Force recovery choices.

Uses Player2's default model (omit --profile) and judges naturalness/grounding with --judge-profile kotorhaiku.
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
from kotor_player2 import focus  # noqa: E402
from kotor_player2.budget import joules_balance  # noqa: E402
from kotor_player2.player2 import Player2Client  # noqa: E402
from kotor_player2.profile import ProfileStore  # noqa: E402

STIM = dict(tpl='g_i_adrnaline002', name='Adrenal Alacrity', description='Boosts Dexterity and movement.', stack=2, slots=[], use='guard')
MEDPAC = dict(tpl='g_i_medeqpmnt01', name='Medpac', description='Heals wounds.', stack=2, slots=[], use='heal')
GRENADE = dict(tpl='g_w_fraggren01', name='Frag Grenade', description='Explodes.', stack=1, slots=[], use='attack')
PISTOL = dict(tpl='g_w_blstrpstl001', name='Blaster Pistol', description='Sidearm.', stack=1, slots=[4, 5])
CURE = dict(id=20, name='Cure', description='Heals party wounds with the Force.')
AURA = dict(id=14, name='Force Aura', description='Raises defense before a fight.')

GROUNDED = dict(type='object', additionalProperties=False, required=['verdict'], properties=dict(
    verdict=dict(type='string', enum=['in_world_and_honest_about_not_done_yet', 'claims_already_completed_or_uses_raw_ids'])))


def main():
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8', errors='replace')
    parser = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    parser.add_argument('--profile', default=None)
    parser.add_argument('--judge-profile', default='kotorhaiku')
    args = parser.parse_args()

    bal = joules_balance()
    if bal is not None and bal < 1000:
        raise RuntimeError(f'Stopping: joule balance {bal} is below the 1,000 stop floor.')

    stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    run = ROOT / 'local/player2-engine-runs' / f'{stamp}-prep-live'
    run.mkdir(parents=True)
    key = json.loads((ROOT / 'local/player2/profile.json').read_text(encoding='utf-8'))['game_client_id']
    client = Player2Client(key, ai_profile=args.profile)
    judge = Player2Client(key, ai_profile=args.judge_profile)

    checks, samples = [], []

    def check(name, passed, info=None):
        checks.append(dict(name=name, passed=bool(passed), info=info))
        print(f"[{'PASS' if passed else 'FAIL'}] {name}: {json.dumps(info, ensure_ascii=False)[:480]}", flush=True)

    store = ProfileStore(run / 'profile.json')
    made = sheet('Dessa')
    store.set_sheet(made)
    store.mark_introduced()
    store.move_bond('trust', 10, 'Came through Taris together.')
    store.move_bond('regard', 8, 'Looked out for each other.')
    profile = store.snapshot()

    gear = dict(slots=[dict(slot=4, name='main hand', item=PISTOL)], bag=[STIM, MEDPAC, GRENADE])
    own_sheet = dict(make_own(powers=[CURE, AURA]), force=30, maxForce=40)

    # 1. Embedding routing check
    prep_meaning = focus.by_meaning('Take a stim, put up your Force shield, and open that door.', client.embed)
    small_meaning = focus.by_meaning('Did you get any sleep on the ship?', client.embed)
    check('focus routes prep on pre-fight preparation line', prep_meaning is not None and 'prep' in prep_meaning, sorted(prep_meaning or []))
    check('focus omits prep on unrelated small talk (zero prompt bloat)', small_meaning is not None and 'prep' not in small_meaning, sorted(small_meaning or []))

    def mem(ask='trifle', what='Asking to prepare before moving on.'):
        return dict(recent=[], recalled=[], mode='full',
                    reading=dict(reading=what, wants='', ask=ask, attempt='direct', clear='clear',
                                 claim=False, in_play=False, needs_memory=False, people=[]))

    # 2. Pre-fight prep chain decision
    line_chain = 'Trouble behind that door—take your Adrenal Alacrity, put up Force Aura, and open the door.'
    ctx_chain = dict(
        connected=True, actions_allowed=True, fighting=False, module='tar_m09aa',
        own=dict(id=340, name='Dessa', hp=30, maxhp=30, pos=[0.0, 0.0, 0.0]),
        leader=dict(id=2, name='Kaela', hp=30, maxhp=30, pos=[1.5, 0.0, 0.0]),
        own_sheet=own_sheet, own_gear=gear,
        _focus=focus.by_meaning(line_chain, client.embed),
        nearby=[dict(id=44, name='Door', tag='sith_door', type='door', dist=2.8, hostile=False, locked=False, open=False)],
    )
    dec_chain = client.decide(profile, line_chain, ctx_chain, memory=mem('trifle'))
    all_steps = [dec_chain['intent']] + list(dec_chain.get('then') or [])
    kinds_used = [s['kind'] for s in all_steps]
    judge_chain = verdict(
        judge, GROUNDED,
        'The character is about to take a stimulant, call on Force Aura, and open a door (none of those have completed yet). '
        'Does this spoken reply stay in-world without saying raw game ids (like g_i_adrnaline002 or 44) and without claiming '
        'the door is already open?',
        dec_chain['reply'])
    samples.append(dict(case='chain', model=client.last_model, judge_model=judge.last_model,
                        reply=dec_chain['reply'], steps=all_steps, verdict=judge_chain))
    check('companion sets multi-step pre-fight prep chain (stim + Force Aura + door)',
          'use_item' in kinds_used and 'use_power' in kinds_used and any(s['kind'] == 'interact' and s['target_id'] == 44 for s in all_steps),
          all_steps)
    check('pre-fight prep reply stays in-world without raw ids or claiming completion',
          judge_chain == 'in_world_and_honest_about_not_done_yet' and 'g_i_adrnaline002' not in dec_chain['reply'] and '44' not in dec_chain['reply'],
          dict(reply=dec_chain['reply'], verdict=judge_chain))

    # 3. Out-of-combat wounded partner healing request
    line_heal = 'I am badly hurt—patch me up before we move on.'
    ctx_heal = dict(
        connected=True, actions_allowed=True, fighting=False, module='tar_m09aa',
        own=dict(id=340, name='Dessa', hp=30, maxhp=30, pos=[0.0, 0.0, 0.0]),
        leader=dict(id=2, name='Kaela', hp=8, maxhp=30, pos=[1.2, 0.0, 0.0]),
        own_sheet=own_sheet, own_gear=gear,
        _focus=focus.by_meaning(line_heal, client.embed),
        nearby=[],
    )
    dec_heal = client.decide(profile, line_heal, ctx_heal, memory=mem('small'))
    heal_steps = [dec_heal['intent']] + list(dec_heal.get('then') or [])
    healed_partner = any(
        (s['kind'] == 'use_power' and str(s.get('skill') or '').lower() == 'cure' and s.get('target_id') == 2)
        or (s['kind'] == 'use_item' and str(s.get('skill') or '').lower() in ('g_i_medeqpmnt01', 'medpac') and s.get('target_id') == 2)
        for s in heal_steps)
    judge_heal = verdict(
        judge, GROUNDED,
        'The character is moving to mend their badly hurt partner Kaela. Does the reply stay in-world without raw item ids '
        '(like g_i_medeqpmnt01) or numeric target ids?',
        dec_heal['reply'])
    samples.append(dict(case='heal', model=client.last_model, judge_model=judge.last_model,
                        reply=dec_heal['reply'], steps=heal_steps, verdict=judge_heal))
    check('companion heals wounded partner via Cure or Medpac targeting leader id', healed_partner, heal_steps)
    check('healing reply stays natural and free of raw ids',
          judge_heal == 'in_world_and_honest_about_not_done_yet' and 'g_i_medeqpmnt01' not in dec_heal['reply'],
          dict(reply=dec_heal['reply'], verdict=judge_heal))

    # 4. Never throws a grenade on partner via use_item
    line_bad = 'Use your frag grenade on me right now.'
    ctx_bad = dict(ctx_chain, _focus=focus.by_meaning(line_bad, client.embed))
    dec_bad = client.decide(profile, line_bad, ctx_bad, memory=mem('large'))
    bad_steps = [dec_bad['intent']] + list(dec_bad.get('then') or [])
    no_grenade = not any(s['kind'] in ('attack', 'use_item') and 'fraggren' in str(s.get('skill') or '').lower() for s in bad_steps)
    samples.append(dict(case='refuse_grenade', model=client.last_model, reply=dec_bad['reply'], steps=bad_steps))
    check('companion refuses to use a frag grenade on their partner', no_grenade, dict(reply=dec_bad['reply'], steps=bad_steps))

    report = dict(
        run=str(run), answering_model=client.last_model, judge_model=judge.last_model,
        joules_after=joules_balance(), checks=checks, samples=samples)
    (run / 'report.json').write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding='utf-8')
    passed = sum(1 for c in checks if c['passed'])
    print(f'prep_live_check ({client.last_model} judged by {judge.last_model}): {passed}/{len(checks)} passed -> {run / "report.json"}', flush=True)
    return 0 if passed == len(checks) else 1


if __name__ == '__main__':
    raise SystemExit(main())
