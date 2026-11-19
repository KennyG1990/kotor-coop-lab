"""Recall's hand-set weights and cut-offs, each taken away in turn, on both line sets (night-run queue item 5).

The model's readings are not asked for again: they are replayed from earlier reader test bed runs (their result.json),
so each variant searches with the very same plans and the same embeddings, and any difference is the weight's alone.
A weight that can go without losing a line on either set is a candidate to remove; one that costs lines stays, with
the numbers that justify it.

  python tools/recall_ablation.py MAIN_RUN_DIR HOLDOUT_RUN_DIR
"""
import argparse
import json
from pathlib import Path
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'tests'))
sys.path.insert(0, str(ROOT / 'tools'))
import journey  # noqa: E402
import reader_lines  # noqa: E402
from reader_test_bed import verdict  # noqa: E402
from kotor_player2 import recall  # noqa: E402
from kotor_player2.player2 import EMBED_MODEL, Player2Client  # noqa: E402
from kotor_player2.reader import plan_from_reading  # noqa: E402
from kotor_player2.recall import plan_from_words  # noqa: E402
from kotor_player2.record import Record  # noqa: E402

# Each variant: the module values it sets, everything else as shipped.
VARIANTS = {
    'as shipped': {},
    'no spread cut (meaning)': dict(MEANING_SPREAD=9.0),
    'no meaning floor': dict(MEANING_FLOOR=0.0),
    'meaning not capped (range 0.7)': dict(MEANING_RANGE=0.7),
}


def main():
    parser = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    parser.add_argument('main_run')
    parser.add_argument('holdout_run')
    args = parser.parse_args()
    profile = json.loads((ROOT / 'local/player2/profile.json').read_text(encoding='utf-8'))
    client = Player2Client(profile['game_client_id'])
    cache = {}

    def embed(texts):
        missing = [t for t in texts if t not in cache]
        if missing:
            for text, vector in zip(missing, client.embed(missing)):
                cache[text] = vector
        return [cache[t] for t in texts]

    shipped = {name: getattr(recall, name) for v in VARIANTS.values() for name in v}
    table = {}
    (ROOT / 'local/unit-tests').mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=ROOT / 'local/unit-tests', ignore_cleanup_errors=True) as temp:
        record = Record(Path(temp) / 'journey.record.sqlite')
        ids, now = journey.build(record)
        while True:
            waiting = record.without_vectors(EMBED_MODEL, 100)
            if not waiting:
                break
            vectors = embed([w['text'] for w in waiting])
            record.store_vectors(EMBED_MODEL, len(vectors[0]), {w['id']: recall.unit(v).tobytes() for w, v in zip(waiting, vectors)})
        index = recall.VectorIndex()
        for label, run, lines in (('main', args.main_run, reader_lines.LINES), ('holdout', args.holdout_run, reader_lines.HOLDOUT)):
            rows = json.loads((Path(run) / 'result.json').read_text(encoding='utf-8'))['rows']
            models = sorted({(r['reader'] or {}).get('model') or '-' for r in rows})
            for planner in ('reader', 'words'):
                print(f'{label}, planned by the reader: {len(rows)} readings replayed from {Path(run).name} '
                      f'(read by {", ".join(models)})' if planner == 'reader' else
                      f'{label}, planned by the words of the line (recall.plan_from_words: situations, keyword mode):')
                for name, values in VARIANTS.items():
                    for key, value in shipped.items():
                        setattr(recall, key, values.get(key, value))
                    right, lost, gained, returned, tight = 0, [], [], 0, 0
                    for row in rows:
                        item = lines[row['number'] - 1]
                        assert item['line'] == row['line'], (row['number'], row['line'])
                        reading = (row['reader'] or {}).get('reading')
                        if planner == 'reader' and not reading:
                            continue
                        plan = (plan_from_reading(record, reading, item['line'], now) if planner == 'reader'
                                else plan_from_words(record, item['line'], now))
                        found = recall.search(record, plan, now, embed=embed, model=EMBED_MODEL, index=index)
                        got = verdict(item['answer'], found, ids)
                        right += got == 'right'
                        returned += len(found['entries'])
                        tight += verdict(item['answer'], recall.search(record, plan, now, limit=3, embed=embed, model=EMBED_MODEL,
                                                                       index=index), ids) == 'right'
                        base = table.get((label, planner, 'as shipped', row['number']))
                        table[(label, planner, name, row['number'])] = got
                        if base == 'right' and got != 'right':
                            lost.append(f"{row['number']} ({got}) {item['line'][:60]}")
                        elif base and base != 'right' and got == 'right':
                            gained.append(f"{row['number']} {item['line'][:60]}")
                    print(f'  {name:<32} {right:>3} of {len(rows)} right, {tight:>3} with three slots, {returned:>3} entries returned'
                          + (f'; lost {len(lost)}' if lost else '') + (f'; gained {len(gained)}' if gained else ''))
                    for x in lost:
                        print(f'      - {x}')
                    for x in gained:
                        print(f'      + {x}')
            for key, value in shipped.items():
                setattr(recall, key, value)
    return 0


if __name__ == '__main__':
    sys.exit(main())
