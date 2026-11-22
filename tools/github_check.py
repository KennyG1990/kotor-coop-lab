"""Run the companion's no-game live checks in GitHub's cloud through OpenRouter, with the repository secret
OPENROUTER_API_KEY, and bring the results home (.github/workflows/openrouter-live.yml).

The key stays in GitHub: this tool never sees it. It tags the commit you are on (it must already be pushed), waits
for the run that tag starts, and downloads what the companions said into local/github-runs/<tag>/. Needs the GitHub
CLI (gh), signed in. The hidden-game checks need the game and are not run there.

  python tools/github_check.py                                   # the usual checks on openai/gpt-oss-120b
  python tools/github_check.py --models openai/gpt-6-luna anthropic/claude-haiku-5.5   # one job per model
  python tools/github_check.py --checks gate diary                # only these checks
  python tools/github_check.py --no-wait                         # start it and come back later
  python tools/github_check.py --models X --every 60 --hours 24 --budget 10   # a run each hour for a day, at most $10

With --every, a run starts every so many minutes (or as soon as the last one ends, if it took longer) until --hours
have passed or the dollars the runs report spending reach --budget. Each round is written to
local/github-runs/soak-<start>.jsonl as it ends.
"""
import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import re
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
WORKFLOW = 'openrouter-live.yml'


def git(*args):
    return subprocess.run(['git', *args], cwd=ROOT, check=True, capture_output=True, text=True).stdout.strip()


def gh(*args, check=True):
    return subprocess.run(['gh', *args], cwd=ROOT, check=check, capture_output=True, text=True)


def one_run(models, checks, wait=True):
    """Start one run and, with wait, see it through. Returns (exit code, round summary dict)."""
    head = git('rev-parse', 'HEAD')
    branch = git('rev-parse', '--abbrev-ref', 'HEAD')
    pushed = git('ls-remote', 'origin', f'refs/heads/{branch}').split()
    if not pushed or pushed[0] != head:
        print(f'{branch} at {head[:7]} is not what GitHub has; push it first.')
        return 2, None
    tag = time.strftime('openrouter-check-%Y%m%dT%H%M%S', time.gmtime())
    note = '\n'.join(['OpenRouter live checks', ''] + ([f"MODELS={' '.join(models)}"] if models else [])
                     + ([f"CHECKS={' '.join(checks)}"] if checks else []))
    git('tag', '-a', tag, '-m', note, head)
    git('push', 'origin', f'refs/tags/{tag}')
    print(f'Started {tag} on {branch} at {head[:7]}.', flush=True)
    run_id = None
    for _ in range(30):                      # the run shows up a few seconds after the push
        found = gh('run', 'list', '--workflow', WORKFLOW, '--branch', tag, '--limit', '1', '--json', 'databaseId',
                   '--jq', '.[0].databaseId', check=False).stdout.strip()
        if found:
            run_id = found
            break
        time.sleep(4)
    if not run_id:
        print('No run appeared for the tag. Look at the Actions page of the repository.')
        return 1, None
    url = gh('run', 'view', run_id, '--json', 'url', '--jq', '.url').stdout.strip()
    print(f'Run {run_id}: {url}', flush=True)
    if not wait:
        print(f'Later: gh run download {run_id} --dir local/github-runs/{tag}')
        return 0, None
    watched = subprocess.run(['gh', 'run', 'watch', run_id, '--exit-status', '--interval', '30'], cwd=ROOT,
                             capture_output=True, text=True)
    out = ROOT / 'local' / 'github-runs' / tag
    out.mkdir(parents=True, exist_ok=True)
    gh('run', 'download', run_id, '--dir', str(out), check=False)
    summaries = sorted(out.rglob('summary.txt'))
    jobs = []
    for summary in summaries:
        text = summary.read_text(encoding='utf-8')
        print(text, flush=True)
        model = re.search(r'^model: (.+)$', text, re.M)
        spent = re.search(r'^spent: \$([0-9.]+)', text, re.M)
        jobs.append(dict(model=model.group(1) if model else None, spent=float(spent.group(1)) if spent else None,
                         passed=re.findall(r'^(\w+): passed', text, re.M), failed=re.findall(r'^(\w+): failed', text, re.M)))
    if not summaries:
        print('No summary came back.')
    print(f'Results: {out}', flush=True)
    return (0 if watched.returncode == 0 else 1), dict(tag=tag, run=run_id, url=url, jobs=jobs)


def main():
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8', errors='replace')
    parser = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    parser.add_argument('--no-wait', action='store_true', help='start the run and do not wait for it')
    parser.add_argument('--models', nargs='+', default=[], help='OpenRouter model ids, one job each')
    parser.add_argument('--checks', nargs='+', default=[], help='check names (gate, diary, mood_line, ...)')
    parser.add_argument('--every', type=float, default=0, help='minutes between the starts of runs (repeat)')
    parser.add_argument('--hours', type=float, default=24, help='with --every: how long to keep going')
    parser.add_argument('--budget', type=float, default=0, help='with --every: stop once the runs report this many dollars spent')
    args = parser.parse_args()
    chosen = ' '.join(args.models + args.checks)
    if any(not c.isalnum() and c not in '_./:- ' for c in chosen):
        print('Unexpected characters in the models or checks.')
        return 2
    if not args.every:
        code, _ = one_run(args.models, args.checks, wait=not args.no_wait)
        return code
    began = time.monotonic()
    log = ROOT / 'local' / 'github-runs' / time.strftime('soak-%Y%m%dT%H%M%S.jsonl', time.gmtime())
    log.parent.mkdir(parents=True, exist_ok=True)
    spent, rounds, failures = 0.0, 0, 0
    while time.monotonic() - began < args.hours * 3600:
        if args.budget and spent >= args.budget:
            print(f'Budget reached: ${spent:.2f} of ${args.budget:.2f}.', flush=True)
            break
        started = time.monotonic()
        code, got = one_run(args.models, args.checks)
        rounds += 1
        failures += code != 0
        cost = sum(j['spent'] or 0 for j in (got or {}).get('jobs', []))
        spent += cost
        with log.open('a', encoding='utf-8') as f:
            f.write(json.dumps(dict(at=datetime.now(timezone.utc).isoformat(), round=rounds, code=code, spent=cost,
                                    total=spent, **(got or {}))) + '\n')
        print(f'Round {rounds}: {"ok" if code == 0 else "with failures"}, ${cost:.4f} (total ${spent:.4f}). Log: {log}', flush=True)
        if code == 2:
            break                                 # nothing was started: the branch is not pushed
        time.sleep(max(0.0, args.every * 60 - (time.monotonic() - started)))
    print(f'Done: {rounds} rounds, {failures} with failures, ${spent:.4f} reported spent. Log: {log}', flush=True)
    return 0 if not failures else 1


if __name__ == '__main__':
    sys.exit(main())
