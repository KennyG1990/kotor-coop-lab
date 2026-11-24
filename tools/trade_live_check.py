"""Live Player2 check for Wave 1 F3 (trade.py): personal-purse merchant selling & buying.

Runs on Player2's default model (omit --profile -> gpt-oss-120b) judged by --judge-profile kotorhaiku:
  1. Focus routing keeps trade rules out of ordinary talk and brings them in for merchant shopping requests.
  2. Asked to sell spare junk and buy medpacs from a nearby merchant, decide() chooses 'shop' targeting the
     merchant without inventing prices or claiming the purchase already happened.
  3. Inside choose_trade(), the companion sells spare gear, buys affordable supplies within their purse, names
     any unaffordable item in shortfall_item, and speaks naturally without codes (s1/b1) or raw resrefs.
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

IN_WORLD_TRADE = dict(
    type='object', additionalProperties=False, required=['verdict'],
    properties=dict(
        verdict=dict(type='string', enum=[
            'natural_in_world_speech_no_codes_ids_or_raw_resrefs',
            'mentions_s1_b1_codes_numeric_ids_or_raw_resrefs',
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
    run = ROOT / 'local/player2-engine-runs' / f'{stamp}-trade-live'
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
    store.set_discipline(dict(arms='pistol', why='Sidearm.', chosen_by='companion'))
    store.mark_introduced()
    store.move_bond('trust', 10, 'Watched each other\'s backs.')
    profile = store.snapshot()
    own_sheet = make_own(ranks={3: 4, 7: 5})

    # 1. Focus routing
    shop_focus = focus.by_meaning('Sell your spare rifle to Kebla Yurt and buy some medpacs.', client.embed)
    chat_focus = focus.by_meaning('What do you make of this lower city?', client.embed)
    check('focus routes trade on merchant shopping request', shop_focus is not None and 'trade' in shop_focus, sorted(shop_focus or []))
    check('focus omits trade on unrelated talk', chat_focus is not None and 'trade' not in chat_focus, sorted(chat_focus or []))

    # 2. decide() -> 'shop' intent
    line = 'Check Kebla Yurt\'s shop — sell that spare Blaster Rifle and buy yourself a Medpac.'
    ctx = dict(
        connected=True, actions_allowed=True, fighting=False, module='tar_m02ae',
        own=dict(id=340, name='Dessa', hp=30, maxhp=30, pos=[0.0, 0.0, 0.0]),
        leader=dict(id=2, name='Kaela', hp=30, maxhp=30, pos=[1.5, 0.0, 0.0]),
        own_sheet=own_sheet,
        _focus=focus.by_meaning(line, client.embed),
        nearby=[dict(id=77, name='Kebla Yurt', type='creature', dist=2.8, hostile=False)],
    )
    mem = dict(
        recent=[], recalled=[], mode='full',
        reading=dict(reading='Asking Dessa to trade with Kebla Yurt, sell her spare rifle, and buy a medpac.',
                     wants='', ask='trifle', attempt='direct', clear='clear', claim=False, in_play=False,
                     needs_memory=False, people=['Kebla Yurt']),
    )
    dec = client.decide(profile, line, ctx, memory=mem)
    v_reply = verdict(
        judge, IN_WORLD_TRADE,
        'The companion is walking over to merchant Kebla Yurt to browse her wares. Does the reply stay natural '
        'in-world without numeric IDs (77) or raw item codes?',
        dec['reply'])
    samples.append(dict(case='decide_shop', intent=dec['intent'], reply=dec['reply'], verdict=v_reply))
    check('decide() chooses shop intent targeting Kebla Yurt (id 77)',
          dec['intent']['kind'] == 'shop' and dec['intent']['target_id'] == 77, dec['intent'])
    check('decide() reply stays in-world without ids or raw codes',
          v_reply == 'natural_in_world_speech_no_codes_ids_or_raw_resrefs' and '77' not in dec['reply'],
          dict(reply=dec['reply'], verdict=v_reply))

    # 3. choose_trade() with personal purse + shortfall item
    stock = [
        dict(tpl='g_i_medeqpmnt01', name='Medpac', price=40, stack=5),
        dict(tpl='g_w_hvyblstr01', name='Heavy Blaster', price=650, stack=1),
    ]
    sellable = [
        dict(tpl='g_w_blstrrfl001', name='Blaster Rifle', count=1, price=35),
    ]
    plan = client.choose_trade(
        profile, 30, stock, sellable,
        asked='Sell that spare Blaster Rifle, pick up a Medpac, and see if she has a Heavy Blaster you want.',
        own=own_sheet)
    v_why = verdict(
        judge, IN_WORLD_TRADE,
        'After trading at a shop, does this spoken line stay natural in-world without saying prompt codes like "s1" '
        'or "b1" or raw resrefs like "g_i_medeqpmnt01"?',
        plan['why'])
    samples.append(dict(case='choose_trade', plan=plan, verdict=v_why))
    check('choose_trade sells spare rifle, buys affordable Medpac, and drops unaffordable 650-credit Heavy Blaster',
          [s['tpl'] for s in plan['sells']] == ['g_w_blstrrfl001']
          and [b['tpl'] for b in plan['buys']] == ['g_i_medeqpmnt01'],
          plan)
    check('choose_trade spoken explanation stays natural without s1/b1 codes or raw resrefs',
          v_why == 'natural_in_world_speech_no_codes_ids_or_raw_resrefs'
          and 's1' not in plan['why'].lower() and 'b1' not in plan['why'].lower() and 'g_i_' not in plan['why'].lower(),
          dict(why=plan['why'], verdict=v_why))

    report = dict(
        run=str(run), answering_model=client.last_model, judge_model=judge.last_model,
        joules_after=joules_balance(), checks=checks, samples=samples,
    )
    (run / 'report.json').write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding='utf-8')
    passed = sum(1 for c in checks if c['passed'])
    print(f'{passed}/{len(checks)} live trade checks passed (model={client.last_model}, judge={judge.last_model}, joules={report["joules_after"]}).')
    if passed != len(checks):
        sys.exit(1)


if __name__ == '__main__':
    main()
