"""Recall test set: a long invented journey and fixed questions with known answers.

Builds about thirty hours of play (tests/journey.py) in a throwaway record, asks each question,
and reports how often the right memory came back, and how often something came back for a
place the party never went. Run it after any change to recall and compare the numbers.

  python tools/recall_check.py           # words only: no Player2 call
  python tools/recall_check.py --live    # also by meaning, with real Player2 embeddings
"""
import json
from pathlib import Path
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'tests'))
import journey  # noqa: E402
from kotor_player2.player2 import EMBED_MODEL, Player2Client  # noqa: E402
from kotor_player2.recall import VectorIndex, recall, unit  # noqa: E402
from kotor_player2.record import Record  # noqa: E402


def ask(record, ids, now, **options):
    rows = []
    for question, answer, kind in journey.QUESTIONS:
        began = time.perf_counter()
        found = recall(record, question, now, **options)
        took = (time.perf_counter() - began) * 1000
        got = [e['id'] for e in found['entries']]
        if answer is None:
            verdict = 'right' if not got and found['unknown'] else ('partly' if found['unknown'] else 'WRONG')
        elif isinstance(answer, str):
            world = answer.split(':', 1)[1]
            verdict = 'right' if got and all(e['planet'] == world for e in found['entries']) else 'WRONG'
        else:
            verdict = 'right' if all(ids[key] in got for key in answer) else 'missed'
        rows.append(dict(question=question, kind=kind, verdict=verdict, returned=len(got), ms=round(took, 1)))
    return rows


def report(title, rows):
    print('\n' + title)
    for row in rows:
        print(f"  {row['verdict']:<7} {row['kind']:<18} {row['returned']} back in {row['ms']:>6} ms  {row['question']}")
    answerable = [r for r in rows if r['kind'] != 'never been there']
    absent = [r for r in rows if r['kind'] == 'never been there']
    print(f"  found {sum(r['verdict'] == 'right' for r in answerable)} of {len(answerable)} answerable; "
          f"said nothing for {sum(r['verdict'] == 'right' for r in absent)} of {len(absent)} places never visited")
    return dict(found=sum(r['verdict'] == 'right' for r in answerable), answerable=len(answerable),
                abstained=sum(r['verdict'] == 'right' for r in absent), absent=len(absent))


def main():
    live = '--live' in sys.argv[1:]
    (ROOT / 'local/unit-tests').mkdir(parents=True, exist_ok=True)   # on the project's own drive, not the system's
    with tempfile.TemporaryDirectory(dir=ROOT / 'local/unit-tests', ignore_cleanup_errors=True) as temp:
        record = Record(Path(temp) / 'journey.record.sqlite')
        began = time.perf_counter()
        ids, now = journey.build(record)
        print(f'journey: {record.count()} entries over {now / 3600:.0f} hours of play, '
              f'{len(record.planets_visited())} worlds, written in {time.perf_counter() - began:.1f} s')
        summary = dict(words=report('BY WORDS ONLY', ask(record, ids, now)))
        if live:
            profile = json.loads((ROOT / 'local/player2/profile.json').read_text(encoding='utf-8'))
            client = Player2Client(profile['game_client_id'])
            began = time.perf_counter()
            indexed = 0
            while True:
                waiting = record.without_vectors(EMBED_MODEL, 100)
                if not waiting:
                    break
                vectors = client.embed([w['text'] for w in waiting])
                record.store_vectors(EMBED_MODEL, len(vectors[0]), {w['id']: unit(v).tobytes() for w, v in zip(waiting, vectors)})
                indexed += len(waiting)
            print(f'\nindexed {indexed} entries by meaning with Player2 in {time.perf_counter() - began:.1f} s')
            summary['meaning'] = report('BY WORDS AND MEANING (real Player2 embeddings)',
                                        ask(record, ids, now, embed=client.embed, model=EMBED_MODEL, index=VectorIndex()))
        record.close()
    print('\n' + json.dumps(summary))
    return 0


if __name__ == '__main__':
    sys.exit(main())
