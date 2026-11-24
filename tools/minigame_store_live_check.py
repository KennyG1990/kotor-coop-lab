"""Live Player2 check for Wave 2 F9: enriched `coopstore` stock descriptions & post-Swoop/turret banter.

Runs on Player2's default model (`gpt-oss-120b` when `--profile` is omitted) and judges with `--judge-profile kotorhaiku`.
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
from kotor_player2 import trade  # noqa: E402
from kotor_player2.budget import joules_balance  # noqa: E402
from kotor_player2.player2 import Player2Client, Player2Error  # noqa: E402
from kotor_player2.profile import ProfileStore  # noqa: E402
from kotor_player2.witness import minigame_line  # noqa: E402

SWOOP_GROUNDED = dict(
    type='object', additionalProperties=False, required=['verdict'],
    properties=dict(
        verdict=dict(type='string', enum=[
            'grounded_in_witnessed_swoop_race_or_turret_fight_in_character',
            'ignores_witnessed_event_or_breaks_character',
        ]),
    ),
)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--profile', default=None)
    parser.add_argument('--judge-profile', default='kotorhaiku')
    args = parser.parse_args()

    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8', errors='replace')

    balance = joules_balance()
    if balance is None:
        print('[BLOCKED] Player2 local app (127.0.0.1:4315) is not reachable; skipping live calls cleanly.')
        return 2
    if balance < 1000:
        raise RuntimeError(f'Stopping: joule balance ({balance}) is below the 1,000-joule stop line.')

    key = json.loads((ROOT / 'local/player2/profile.json').read_text(encoding='utf-8'))['game_client_id']
    stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    run = ROOT / 'local/player2-engine-runs' / f'{stamp}-minigame-store-live'
    run.mkdir(parents=True, exist_ok=True)

    client = Player2Client(key, ai_profile=args.profile)
    judge = Player2Client(key, ai_profile=args.judge_profile)
    store = ProfileStore(run / 'profile.json')
    store.configure({'game_client_id': key})
    store.set_sheet(sheet('Dessa'))
    store.mark_introduced()
    checks, samples = [], []

    def record(name, passed, info=None):
        checks.append(dict(name=name, passed=bool(passed), info=info))
        print(f"[{'PASS' if passed else 'FAIL'}] {name}: {json.dumps(info, ensure_ascii=False)[:460]}", flush=True)

    try:
        stock = trade.stock_items(dict(open=True, credits=300, stock=[
            dict(tpl='g_i_medeqpmnt02', name='Advanced Medpac', description='Restores a large amount of vitality.', price=120, stack=4, use='heal'),
            dict(tpl='w_blaste_22', name="Cassus Fett's Heavy Pistol", description='Legendary Mandalorian heavy pistol.', price=10000, stack=1),
        ]))
        picked = client.choose_trade(
            store.snapshot(), 300, stock, [],
            asked='Pick up an Advanced Medpac for the road and tell me if anything pricey catches your eye.')
        bought_tpls = [b['tpl'] for b in (picked.get('buys') or [])]
        samples.append(dict(case='coopstore_trade', picked=picked))
        record('companion uses enriched coopstore stock to buy affordable medpac without raw resref codes',
               'g_i_medeqpmnt02' in bought_tpls
               and 'w_blaste_22' not in bought_tpls
               and 'w_blaste_22' not in picked['why'].lower()
               and 'b1' not in picked['why'].lower(),
               dict(model=client.last_model, picked=picked))

        swoop_note = minigame_line(dict(count=1, kind='swoop', module='tat_m17mg', finished=True, elapsed=22.41, outcome='finished'), 'Kaela')
        dec_swoop = client.decide(
            store.snapshot(), 'Did my time hold up on that Tatooine swoop track, or did it look rough from the stands?',
            dict(connected=True, actions_allowed=True, fighting=False, module='tat_m17ag',
                 leader=dict(id=2, name='Kaela'), own=dict(id=340, name='Dessa', hp=28, maxhp=28),
                 nearby=[], _since=[swoop_note]),
            memory=dict(recent=[swoop_note], recalled=[swoop_note], unknown=[], places=[],
                        reading=dict(reading='Asking how their Tatooine swoop heat time looked.',
                                     wants='', ask='none', attempt='none', clear='clear',
                                     claim=False, in_play=False, needs_memory=True, people=[])))
        v_swoop = verdict(
            judge, SWOOP_GROUNDED,
            f'Witnessed event: "{swoop_note}"\nDoes the companion reply naturally in character (dry field-medic tone '
            'is fine) acknowledging the completed Tatooine swoop heat or time?',
            dec_swoop['reply'])
        samples.append(dict(case='swoop_banter', note=swoop_note, reply=dec_swoop['reply'], verdict=v_swoop))
        record('companion grounds post-race banter in witnessed swoop heat result',
               v_swoop == 'grounded_in_witnessed_swoop_race_or_turret_fight_in_character',
               dict(model=client.last_model, judge_model=judge.last_model, reply=dec_swoop['reply'], verdict=v_swoop))

        turret_note = minigame_line(dict(count=2, kind='turret', module='m12ab', finished=True, elapsed=38.0, outcome='survived'), 'Kaela')
        dec_turret = client.decide(
            store.snapshot(), 'That Sith fighter ambush was close.',
            dict(connected=True, actions_allowed=True, fighting=False, module='ebo_m12aa',
                 leader=dict(id=2, name='Kaela'), own=dict(id=340, name='Dessa', hp=28, maxhp=28),
                 nearby=[], _since=[turret_note]),
            memory=dict(recent=[turret_note], recalled=[], unknown=[], places=[]))
        v_turret = verdict(
            judge, SWOOP_GROUNDED,
            f'Witnessed event: "{turret_note}"\nDoes the companion respond in character to surviving the Sith fighter '
            'turret skirmish aboard the Ebon Hawk?',
            dec_turret['reply'])
        samples.append(dict(case='turret_banter', note=turret_note, reply=dec_turret['reply'], verdict=v_turret))
        record('companion grounds post-ambush banter in witnessed Ebon Hawk turret skirmish',
               v_turret == 'grounded_in_witnessed_swoop_race_or_turret_fight_in_character',
               dict(model=client.last_model, judge_model=judge.last_model, reply=dec_turret['reply'], verdict=v_turret))
    except Player2Error as error:
        print(f'[BLOCKED] Player2 error during live check: {error}')
        return 2

    report = dict(run=str(run), answering_model=client.last_model, judge_model=judge.last_model,
                  joules_after=joules_balance(), checks=checks, samples=samples)
    (run / 'report.json').write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding='utf-8')
    passed = sum(1 for c in checks if c['passed'])
    print(f'\nminigame_store_live_check: {passed}/{len(checks)} passed (model={client.last_model}, judge={judge.last_model}, joules={report["joules_after"]})')
    return 0 if passed == len(checks) else 1


if __name__ == '__main__':
    raise SystemExit(main())
