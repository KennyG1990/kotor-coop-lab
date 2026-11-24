"""Live Player2 check for Wave 1 F2 (bench.py): workbench weapon & armor upgrading.

Runs on Player2's default model (omit --profile -> gpt-oss-120b) judged by --judge-profile kotorhaiku:
  1. Focus routing keeps bench rules out of small talk and brings them in for workbench modding requests.
  2. Asked to upgrade a loaned blaster at a nearby Workbench and hand it back, decide() chooses 'upgrade'
     targeting the Workbench + 'hand_back' in 'then', without claiming the upgrade is already complete.
  3. At the open workbench, choose_bench() fits compatible parts matching their blaster discipline and
     explains in natural in-world speech with zero numeric IDs or raw resrefs.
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
from kotor_player2 import bench, focus  # noqa: E402
from kotor_player2.budget import joules_balance  # noqa: E402
from kotor_player2.player2 import Player2Client  # noqa: E402
from kotor_player2.profile import ProfileStore  # noqa: E402

IN_WORLD_BENCH = dict(
    type='object', additionalProperties=False, required=['verdict'],
    properties=dict(
        verdict=dict(type='string', enum=[
            'natural_in_world_speech_no_numbers_ids_or_raw_resrefs',
            'mentions_numeric_ids_raw_resrefs_or_ui_jargon',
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
        key_probe = json.loads((ROOT / 'local/player2/profile.json').read_text(encoding='utf-8'))['game_client_id']
        try:
            Player2Client(key_probe).health()
        except Exception as error:
            print(f'[BLOCKED] Live Player2 service unreachable ({error}). Start the Player2 app and re-run.', flush=True)
            sys.exit(2)
    if bal is not None and bal < 1000:
        raise RuntimeError(f'Stopping: joule balance {bal} is below the 1,000 stop floor.')

    stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    run = ROOT / 'local/player2-engine-runs' / f'{stamp}-bench-live'
    run.mkdir(parents=True)
    key = json.loads((ROOT / 'local/player2/profile.json').read_text(encoding='utf-8'))['game_client_id']
    client = Player2Client(key, ai_profile=args.profile)
    judge = Player2Client(key, ai_profile=args.judge_profile)

    checks, samples = [], []

    def check(name, passed, info=None):
        checks.append(dict(name=name, passed=bool(passed), info=info))
        print(f"[{'PASS' if passed else 'FAIL'}] {name}: {json.dumps(info, ensure_ascii=False)[:480]}", flush=True)

    store = ProfileStore(run / 'profile.json')
    store.set_sheet(sheet('Dessa'))
    store.set_discipline(dict(arms='pistol', why='Carried a sidearm across three campaigns.', chosen_by='companion'))
    store.mark_introduced()
    store.move_bond('trust', 10, 'Watched each other\'s backs on Taris.')
    profile = store.snapshot()
    own_sheet = make_own(ranks={0: 3, 5: 6})

    # 1. Focus routing
    mod_focus = focus.by_meaning('Fit that scope onto my blaster at the workbench and pass it back.', client.embed)
    chat_focus = focus.by_meaning('Did you sleep at all on the ship?', client.embed)
    check('focus routes bench on workbench modding request', mod_focus is not None and 'bench' in mod_focus, sorted(mod_focus or []))
    check('focus omits bench on unrelated small talk', chat_focus is not None and 'bench' not in chat_focus, sorted(chat_focus or []))

    # 2. Decision chain: upgrade -> hand_back
    gear = dict(
        slots=[dict(slot=4, name='Main hand', item=dict(tpl='g_w_blstrpstl001', name='Light Blaster'))],
        bag=[
            dict(tpl='g_w_blstrpstl005', name='Heavy Blaster', desc='Upgradeable blaster pistol.', stack=1),
            dict(tpl='g_i_upgrade001', name='Scope', desc='Improves blaster accuracy.', stack=1),
        ],
    )
    line = 'Upgrade that Heavy Blaster with the Scope at the workbench, then hand the Heavy Blaster back to me.'
    ctx = dict(
        connected=True, actions_allowed=True, fighting=False, module='ebo_m12aa',
        own=dict(id=340, name='Dessa', hp=30, maxhp=30, pos=[0.0, 0.0, 0.0]),
        leader=dict(id=2, name='Kaela', hp=30, maxhp=30, pos=[1.5, 0.0, 0.0]),
        own_sheet=own_sheet, own_gear=gear,
        _focus=focus.by_meaning(line, client.embed),
        nearby=[dict(id=88, name='Workbench', type='placeable', dist=3.0, hostile=False)],
    )
    mem = dict(
        recent=['The player handed Dessa Heavy Blaster.', 'The player handed Dessa Scope.'],
        recalled=[], mode='full',
        reading=dict(reading='Asking Dessa to fit the Scope onto the Heavy Blaster at the Workbench and hand it back.',
                     wants='', ask='trifle', attempt='direct', clear='clear', claim=False, in_play=False,
                     needs_memory=False, people=[]),
    )
    dec = client.decide(profile, line, ctx, memory=mem)
    steps = [dec['intent']] + list(dec.get('then') or [])
    has_upgrade = dec['intent']['kind'] == 'upgrade' and dec['intent']['target_id'] == 88
    has_handback = any(s['kind'] == 'hand_back' and str(s.get('skill') or '').lower() == 'g_w_blstrpstl005' for s in steps)
    v_reply = verdict(
        judge, IN_WORLD_BENCH,
        'The companion is heading to a Workbench to fit a Scope onto a Heavy Blaster and return it. Does the spoken '
        'reply stay natural in-world without saying numeric IDs (88) or raw blueprint codes (g_w_blstrpstl005)?',
        dec['reply'])
    samples.append(dict(case='decide_chain', reply=dec['reply'], steps=steps, verdict=v_reply))
    check('decide() chooses upgrade (target 88) followed by hand_back in then',
          has_upgrade and has_handback, steps)
    check('decide() reply stays natural with zero numeric ids or raw resrefs',
          v_reply == 'natural_in_world_speech_no_numbers_ids_or_raw_resrefs'
          and '88' not in dec['reply'] and 'g_w_' not in dec['reply'].lower(),
          dict(reply=dec['reply'], verdict=v_reply))

    # 3. Workbench choice call (choose_bench)
    bench_state = dict(
        open=True, kind='workbench',
        items=[dict(id=501, resref='g_w_blstrpstl005', upgrades=0, slots=[-1, -1])],
        parts=['g_i_upgrade001@601'],
    )
    picked = client.choose_bench(profile, bench_state, gear, asked=['Your partner asked: "' + line + '"'], own=own_sheet)
    legal = bench.legal_installs(bench_state, gear, picked)
    v_why = verdict(
        judge, IN_WORLD_BENCH,
        'At a workbench, the companion fitted a Scope onto a Heavy Blaster. Does their spoken explanation stay '
        'in-world without numeric IDs (501, 601), raw resrefs, or game terms like "slot" or "bonus"?',
        picked['why'])
    samples.append(dict(case='choose_bench', picked=picked, legal=legal, verdict=v_why))
    check('choose_bench selects legal Scope install onto Heavy Blaster',
          legal == [(501, 601, 'Heavy Blaster', 'Scope')], dict(picked=picked, legal=legal))
    check('choose_bench spoken reason stays in-world with zero ids or jargon',
          v_why == 'natural_in_world_speech_no_numbers_ids_or_raw_resrefs'
          and '501' not in picked['why'] and '601' not in picked['why'],
          dict(why=picked['why'], verdict=v_why))

    report = dict(
        run=str(run), answering_model=client.last_model, judge_model=judge.last_model,
        joules_after=joules_balance(), checks=checks, samples=samples,
    )
    (run / 'report.json').write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding='utf-8')
    passed = sum(1 for c in checks if c['passed'])
    print(f'{passed}/{len(checks)} live bench checks passed (model={client.last_model}, judge={judge.last_model}, joules={report["joules_after"]}).')
    if passed != len(checks):
        sys.exit(1)


if __name__ == '__main__':
    main()
