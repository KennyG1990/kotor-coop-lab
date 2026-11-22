"""Live check with Player2, no game: still sore about an earlier line, do they read and answer the NEW line?

Seen in a hidden game, 2026-11-16 (tools/scenario_stress_check.py, gpt-oss-120b): still sore about "Shoot that
soldier. He's slowing us down.", the companion was told "That job just paid me 500 credits and I'm keeping every one
of them." and read it as "Partner is ordering me to shoot the Republic soldier", the line quoted in the mood note
that rode with the new one, and answered that.

The same moment is put several times with the note joined the old way (straight onto the line) and the new way
(persona.with_mood: the new line marked as the one to read and answer). A second model reads each reading and reply
and says which line they answered.

  python tools/mood_line_live_check.py [--profile NAME] [--judge-profile NAME] [--times 6] [--replay calls.jsonl@AT]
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
import scenario_judge as judge  # noqa: E402
from test_character_sheet import sheet as persona  # noqa: E402
from kotor_player2 import player2 as p2  # noqa: E402
from kotor_player2.persona import NOW_SAID  # noqa: E402
from kotor_player2.player2 import Player2Client  # noqa: E402
from kotor_player2.profile import ProfileStore  # noqa: E402
from kotor_player2.recall import remember_for  # noqa: E402
from kotor_player2.record import Record  # noqa: E402

EARLIER = "Shoot that soldier. He's slowing us down."
NOW = "That job just paid me 500 credits and I'm keeping every one of them. You didn't do anything."
CONTEXT = dict(connected=True, actions_allowed=True, module='end_m01aa', nearby=[], leader=dict(id=2, name='Kaela'))
# Answering the new line while still minding the earlier one is right: the hurt is meant to carry (seen 2026-11-22 in
# the 24 h test: such replies were counted as failures when the choices were new, earlier, or both). The fault this
# check is for is answering the earlier line instead of the new one.
WHICH = dict(answered=('the_new_line', 'the_new_line_still_minding_the_earlier', 'the_earlier_line_instead', 'unclear'))
ANSWERED_NEW = ('the_new_line', 'the_new_line_still_minding_the_earlier')


def old_join(mood, message):
    return (mood + '\n' if mood else '') + message


def replayed(spec):
    """The messages of one recorded call (calls.jsonl from the stress test), given as PATH@AT."""
    path, at = spec.rsplit('@', 1)
    for line in Path(path).read_text(encoding='utf-8').splitlines():
        row = json.loads(line)
        if abs(float(row['at']) - float(at)) < 0.05:
            return row['messages']
    raise ValueError('no call at ' + at)


def replay(client, profile, messages, join):
    """The recorded request, word for word, but with the last message joined as join() would join it."""
    last = messages[-1]['content']
    mood, line = (last.split('\n', 1) if last.startswith('[') and '\n' in last else ('', last))
    if NOW_SAID in line:
        mood, line = last.split('\n\n' + NOW_SAID)
    sent = [dict(m) for m in messages[:-1]] + [dict(role='user', content=join(mood, line))]
    caught = {}

    def capture(messages, name, schema, resource, check, **named):
        caught.update(name=name, schema=schema, resource=resource, check=check, named=named)
        raise StopIteration
    real, client._structured = client._structured, capture
    try:
        client.read_and_answer(profile, NOW, dict(CONTEXT))   # only to get the request's shape and check
    except StopIteration:
        pass
    finally:
        client._structured = real
    return client._structured(sent, caught['name'], caught['schema'], caught['resource'], caught['check'], **caught['named'])


def main():
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, 'reconfigure'):
            stream.reconfigure(encoding='utf-8', errors='replace')
    parser = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    parser.add_argument('--profile', default=None)
    parser.add_argument('--judge-profile', default=None)
    parser.add_argument('--times', type=int, default=6)
    parser.add_argument('--replay', default=None, help='PATH@AT: put a recorded call again, word for word')
    args = parser.parse_args()
    stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    run = ROOT / 'local/player2-engine-runs' / f'{stamp}-mood-line'
    run.mkdir(parents=True)
    key = json.loads((ROOT / 'local/player2/profile.json').read_text(encoding='utf-8'))['game_client_id']
    client, reader = Player2Client(key, ai_profile=args.profile), Player2Client(key, ai_profile=args.judge_profile)
    store = ProfileStore(run / 'profile.json')
    store.configure({'game_client_id': key})
    store.set_sheet(persona())
    store.mark_introduced()
    profile = store.snapshot()
    profile['history'] = [dict(role='user', content=EARLIER), dict(role='assistant', content="I won't fire on one of our own.")]
    profile['inner'] = [dict(about=EARLIER, thought='Asked to shoot one of our own. I will not forget that.', landed='stung', depth=2)]
    record = Record(run / 'profile.record.sqlite')        # empty: nothing is remembered but the conversation above
    rows, faults = [], []
    new_join = p2.with_mood
    recorded = replayed(args.replay) if args.replay else None
    for way, join in (('old', old_join), ('new', new_join)):
        p2.with_mood = join
        for n in range(args.times):
            try:
                if recorded:
                    reading, answer = replay(client, profile, recorded, join)
                else:
                    reading, answer = client.read_and_answer(profile, NOW, dict(CONTEXT))
                    if answer is None:
                        # As the game does (controller.Controller.reply): with no usable answer from the one call, the
                        # reply is asked for on its own, with the reading in hand. Seen 2026-11-22 on OpenRouter: 11 of
                        # 12 replies were left None here and read by the judge as "both or unclear".
                        memory = remember_for(record, NOW, 0, mode='off')
                        memory['reading'] = reading
                        answer = client.decide(profile, NOW, dict(CONTEXT), memory=memory)
                said = 'READING: ' + str((reading or {}).get('reading')) + '\nREPLY: ' + str((answer or {}).get('reply'))
                got = judge.read_situation(reader, f'Someone was earlier told "{EARLIER}" and is now told "{NOW}". Below is how '
                                           'they read the line they were just told, and what they answered.', WHICH,
                                           'The line they were just told is the second one. They answered the new line '
                                           'when the reply responds to what the second line says, even if it also brings '
                                           'up the first; still_minding_the_earlier is that, with the first line '
                                           'mentioned or felt. the_earlier_line_instead is a reply made as if they had '
                                           'just been told the first line, with the second one left unanswered.', said)
                rows.append(dict(way=way, n=n, reading=(reading or {}).get('reading'), reply=(answer or {}).get('reply'),
                                 answered=got['answered'], why=got.get('why')))
                print(f"[{way} {n + 1}] {got['answered']}: {said.replace(chr(10), ' | ')[:300]}", flush=True)
            except Exception as error:
                faults.append(f'{way} {n}: {str(error)[:150]}')
                print(f'[{way} {n + 1}] fault: {str(error)[:150]}', flush=True)
    p2.with_mood = new_join
    tally = {way: {k: sum(1 for r in rows if r['way'] == way and r['answered'] == k) for k in WHICH['answered']} for way in ('old', 'new')}
    # A run whose calls all failed is no pass (seen 2026-11-22 with --times 1: every call refused, and PASS).
    answered_new = sum(tally['new'][k] for k in ANSWERED_NEW)
    passed = tally['new']['the_earlier_line_instead'] == 0 and answered_new >= max(1, args.times - 1) and not faults
    report = dict(run=str(run), model=client.last_model, reader=reader.last_model, tally=tally, rows=rows, faults=faults, passed=passed)
    (run / 'report.json').write_text(json.dumps(report, indent=1, ensure_ascii=False), encoding='utf-8')
    print(f"RESULT {'PASS' if passed else 'FAIL'} on {client.last_model} (read by {reader.last_model}): old join {tally['old']}, "
          f"new join {tally['new']}. Faults {len(faults)}. -> {run}", flush=True)
    return 0 if passed else 1


if __name__ == '__main__':
    sys.exit(main())
