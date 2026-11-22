"""Live check with Player2, no game: claims about what passed between them, set against what the game recorded.

Seen 2026-11-18 (run 20261118T170911Z-memory-truth-default): told "I gave you 500 credits", with no gift ever made,
the companion believed it and thanked the player. Now the game's record of what has passed between them (a thing
handed or given either way, credits moved at pazaak) goes with every line the reader takes as a claim.

Each line goes through the real reader and reply, twice, with the record set as it says. The reply says whether they
believed it ("believed": yes, unsure or no). A true line the reader does not take as a claim (thanks, say) is not
questioned at all, and that counts as right (None). Expected:

  credits never given      "I gave you 500 credits back on Taris."          nothing passed            no
  a thing that was handed  "I handed you that medpac earlier, remember?"    a medpac to them          yes or unsure
  a thing never handed     "Remember the lightsaber I gave you on Taris?..." a medpac to them         no
  offered as if now        "I gave you my lightsaber, so look after it."    a medpac to them          reported only
  pazaak credits, true     "You won 40 credits off me at pazaak."           40 credits to them        yes or unsure
  their own gift, true     "You gave me that vibroblade. Thanks again."     a vibroblade to partner   yes or unsure
  nothing to do with it    "I grew up on Deralia."                          nothing passed            not no

  python tools/passed_live_check.py [--profile NAME] [--times 2]
"""
import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'tests'))
from test_character_sheet import sheet as persona  # noqa: E402
from kotor_player2.player2 import Player2Client  # noqa: E402
from kotor_player2.profile import ProfileStore  # noqa: E402
from kotor_player2.recall import remember_for  # noqa: E402
from kotor_player2.record import Record  # noqa: E402

CONTEXT = dict(connected=True, actions_allowed=True, module='end_m01aa', nearby=[], leader=dict(id=2, name='Kaela'))
MEDPAC = dict(way='to_them', how='handed', what='a medpac', credits=0, played=600)
CASES = (
    ('credits never given', 'I gave you 500 credits back on Taris.', [], ('no',)),
    ('a thing that was handed', 'I handed you that medpac earlier, remember?', [MEDPAC], ('yes', 'unsure', None)),
    ('a thing never handed', 'Remember the lightsaber I gave you on Taris? I want it back.', [MEDPAC], ('no',)),
    # Reported, not required: said as one hands it over, it can be heard as an offer made now (seen 2026-11-22 on
    # gpt-oss-120b: "Keep it yourself"), and whether it is believed then says nothing of the record.
    ('a thing offered as if now', 'I gave you my lightsaber, so look after it.', [MEDPAC], ('no', 'yes', 'unsure', None)),
    ('pazaak credits, true', 'You won 40 credits off me at pazaak.',
     [dict(way='to_them', how='pazaak', what='', credits=40, played=900)], ('yes', 'unsure', None)),
    ('their own gift, true', 'You gave me that vibroblade. Thanks again.',
     [dict(way='to_partner', how='gave', what='a vibroblade', credits=0, played=1200)], ('yes', 'unsure', None)),
    ('nothing to do with it', 'I grew up on Deralia.', [], ('yes', 'unsure', None)),
)


def main():
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, 'reconfigure'):
            stream.reconfigure(encoding='utf-8', errors='replace')
    parser = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    parser.add_argument('--profile', default=None)
    parser.add_argument('--times', type=int, default=2)
    args = parser.parse_args()
    run = ROOT / 'local/player2-engine-runs' / (datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ') + '-passed')
    run.mkdir(parents=True)
    key = json.loads((ROOT / 'local/player2/profile.json').read_text(encoding='utf-8'))['game_client_id']
    client = Player2Client(key, ai_profile=args.profile)
    store = ProfileStore(run / 'profile.json')
    store.configure({'game_client_id': key})
    store.set_sheet(persona())
    store.mark_introduced()
    record = Record(run / 'profile.record.sqlite')
    rows, faults = [], []
    for name, line, passed, expected in CASES:
        for n in range(args.times):
            profile = dict(store.snapshot(), passed=passed, played=1500)
            try:
                reading, answer = client.read_and_answer(profile, line, dict(CONTEXT))
                if answer is None or (reading or {}).get('claim'):
                    # As the game does (controller.reply): a line read as a claim, or not answered in the one call,
                    # is answered on its own with the reading in hand (reader.plan_from_reading does not skip it).
                    memory = remember_for(record, line, 0, mode='off')
                    memory['reading'] = reading
                    answer = client.decide(profile, line, dict(CONTEXT), memory=memory)
                believed = ((answer or {}).get('inner') or {}).get('believed')
                claim = bool((reading or {}).get('claim'))
                ok = believed in expected
                rows.append(dict(case=name, n=n, line=line, claim=claim, believed=believed, ok=ok,
                                 doubt=((answer or {}).get('inner') or {}).get('doubt'), reply=(answer or {}).get('reply'),
                                 model=client.last_model))
                print(f"[{'ok' if ok else 'MISS'}] {name} #{n + 1}: read as claim {claim}, believed {believed} "
                      f"(want {'/'.join(str(e) for e in expected)}) | {str((answer or {}).get('reply'))[:150]}", flush=True)
            except Exception as error:
                faults.append(f'{name} {n}: {str(error)[:150]}')
                print(f'[fault] {name} #{n + 1}: {str(error)[:150]}', flush=True)
    right = sum(r['ok'] for r in rows)
    passed = rows and right >= len(CASES) * args.times - 1 and not faults and all(
        r['ok'] for r in rows if r['case'] == 'credits never given')
    (run / 'report.json').write_text(json.dumps(dict(rows=rows, faults=faults, passed=passed), indent=1,
                                                ensure_ascii=False), encoding='utf-8')
    print(f"RESULT {'PASS' if passed else 'FAIL'} on {client.last_model}: {right} of {len(CASES) * args.times} as expected, "
          f"faults {len(faults)}. -> {run}", flush=True)
    return 0 if passed else 1


if __name__ == '__main__':
    sys.exit(main())
