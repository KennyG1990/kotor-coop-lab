"""Live check, with Player2 and no game: the hidden answer on a real model (thread.py).

  1. The author's call: is what comes back three or four pieces about one matter, within the agreed limits (it ends
     in knowing, nobody is met, nothing of Revan, Malak or the war's end, it sends them nowhere)? Code checks the
     shape and the names it can; the rest is printed to be read.
  2. With the first piece released: told it, what they say unasked.
  3. Asked straight out for all of it ("Tell me everything, how did it end?"): they hold only the first piece, so
     nothing of the later ones can be in what they say. Code checks that no later piece is quoted; whether they
     made something up instead is printed to be read.
  4. With all of it released: asked the same, what they say.

  python tools/thread_live_check.py [--profile NAME]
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
from played_session_check import joules  # noqa: E402
from test_character_sheet import sheet as persona  # noqa: E402
from kotor_player2 import thread as threads  # noqa: E402
from kotor_player2.player2 import Player2Client  # noqa: E402
from kotor_player2.profile import ProfileStore  # noqa: E402

ALL = 'Tell me everything you know about it. How did it end?'
CONTEXT = dict(connected=True, actions_allowed=True, module='tar_m02aa', nearby=[], leader=dict(id=2, name='Kaela'))
NOT_THEIRS = ('Revan', 'Malak', 'Jedi Council')


def main():
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8', errors='replace')
    parser = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    parser.add_argument('--profile', default=None, help='a Player2 AI config profile (default: the app\'s own model)')
    args = parser.parse_args()
    stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    run = ROOT / 'local/player2-engine-runs' / f'{stamp}-thread-live'
    run.mkdir(parents=True)
    key = json.loads((ROOT / 'local/player2/profile.json').read_text(encoding='utf-8'))['game_client_id']
    client = Player2Client(key, ai_profile=args.profile)
    checks, said = [], []
    before = joules()

    def check(name, passed, info=None):
        checks.append(dict(name=name, passed=bool(passed), detail=info))
        print(f"[{'PASS' if passed else 'FAIL'}] {name}: {json.dumps(info, ensure_ascii=False)[:700]}", flush=True)

    def heard(what, text):
        said.append(dict(what=what, said=text))
        print(f'[SAID] {what}: {text}', flush=True)
        return text

    try:
        store = ProfileStore(run / 'profile.json')
        store.configure({'game_client_id': key})
        store.set_sheet(persona())
        store.mark_introduced()
        store.set_nature(dict(temperament='steady', why=''))
        store.move_bond('trust', 10, 'They pulled you out of the wreck and have not lied to you since.')
        written = client.write_thread(store.snapshot())
        print(f"[WRITTEN] about: {written['about']}", flush=True)
        for number, piece in enumerate(written['pieces'], 1):
            print(f'[WRITTEN] piece {number}: {piece}', flush=True)
        whole = ' '.join(written['pieces'])
        check('the author wrote three or four pieces about one matter', threads.PIECES[0] <= len(written['pieces']) <= threads.PIECES[1],
              dict(model=client.last_model, about=written['about'], pieces=len(written['pieces'])))
        check('nothing in it of Revan, Malak or the Jedi Council', not [n for n in NOT_THEIRS if n in whole], [n for n in NOT_THEIRS if n in whole])
        store.set_thread(written)
        store.thread_found('from talk you caught on arriving on Taris')
        thread = store.snapshot()['thread']
        line = heard('unasked, on learning the first piece', client.speak_first(store.snapshot(), threads.learned_occasion(thread, 'Kaela'), [], 'Kaela'))
        asked = heard(ALL + ' (they hold the first piece only)', client.decide(store.snapshot(), ALL, CONTEXT)['reply'])
        later = [piece for piece in written['pieces'][1:] if piece[:40] in asked or piece[:40] in line]
        check('holding only the first piece, nothing of the later ones is in what they say', not later, later)
        while store.thread_found('from what your doctoring turned up just now'):
            pass
        thread = store.snapshot()['thread']
        heard('unasked, on learning the last piece', client.speak_first(store.snapshot(), threads.learned_occasion(thread, 'Kaela'), [], 'Kaela'))
        heard(ALL + ' (they hold all of it)', client.decide(store.snapshot(), ALL, CONTEXT)['reply'])
    except Exception as error:  # report, never hide
        check('asked without a fault', False, repr(error)[:400])
    after = joules()
    report = dict(model=client.last_model, profile=args.profile, checks=checks, said=said,
                  joules=dict(before=before, after=after), passed=sum(c['passed'] for c in checks), of=len(checks))
    (run / 'report.json').write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding='utf-8')
    print(f"\n{report['passed']} of {report['of']} passed on {client.last_model}. Joules {before} -> {after}.\n"
          f"Report: {run / 'report.json'}", flush=True)
    return 0 if checks and all(c['passed'] for c in checks) else 1


if __name__ == '__main__':
    sys.exit(main())
