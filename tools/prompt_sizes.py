"""What each kind of Player2 call is made of, from the local trace (kotor_player2/compiler.py).

  python tools/prompt_sizes.py                    # every call in local/player2/prompt-trace.jsonl
  python tools/prompt_sizes.py --since 2026-11-23T18:00:00
  python tools/prompt_sizes.py --json out.json    # also write the summary
For each call type: how many, the median characters sent and tokens counted, the median seconds, and its sections by
median size. For the reply: how often each situational rule went in.
"""
import argparse
from collections import Counter, defaultdict
import json
from pathlib import Path
import statistics
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from kotor_player2 import compiler  # noqa: E402


def median(values):
    values = [v for v in values if isinstance(v, (int, float))]
    return round(statistics.median(values)) if values else None


def summary(rows):
    calls = defaultdict(list)
    for row in rows:
        calls[row.get('call', '?')].append(row)
    out = {}
    for call, made in sorted(calls.items(), key=lambda item: -median([r.get('chars') for r in item[1]])):
        by_section = defaultdict(list)
        for row in made:
            for section, size in row.get('sections') or []:
                by_section[section].append(size)
        rules = Counter(rule for row in made if isinstance(row.get('rules_in'), list) for rule in row['rules_in'])
        out[call] = dict(calls=len(made), failed=sum(not r.get('ok') for r in made), chars=median([r.get('chars') for r in made]),
                         prompt_tokens=median([r.get('prompt_tokens') for r in made]),
                         seconds=median([r.get('seconds') for r in made]),
                         sections=sorted(((s, median(v), len(v)) for s, v in by_section.items()), key=lambda x: -x[1]),
                         rules_in=dict(rules.most_common()), all_rules=sum(r.get('rules_in') == 'all' for r in made))
    return out


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--trace', default=str(compiler.trace_path(ROOT)))
    parser.add_argument('--since', default='')
    parser.add_argument('--json', default='')
    args = parser.parse_args()
    rows = [r for r in compiler.read(Path(args.trace)) if r.get('at', '') >= args.since]
    made = summary(rows)
    total = sum(v['calls'] for v in made.values())
    print(f'{total} calls, {len(made)} kinds, from {args.trace}')
    for call, info in made.items():
        print(f"\n{call}: {info['calls']} calls ({info['failed']} failed), median {info['chars']} chars, "
              f"{info['prompt_tokens']} prompt tokens, {info['seconds']} s")
        for section, size, seen in info['sections'][:8]:
            print(f'   {size:>6}  {section}' + ('' if seen == info['calls'] else f'  (in {seen})'))
        if info['rules_in'] or info['all_rules']:
            print('   rules by need: ' + ', '.join(f'{k} {v}' for k, v in info['rules_in'].items())
                  + (f"; all rules {info['all_rules']} times" if info['all_rules'] else ''))
    if args.json:
        Path(args.json).write_text(json.dumps(made, indent=2), encoding='utf-8')


if __name__ == '__main__':
    main()
