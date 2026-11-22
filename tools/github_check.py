"""Run the companion's no-game live checks in GitHub's cloud through OpenRouter, with the repository secret
OPENROUTER_API_KEY, and bring the results home (.github/workflows/openrouter-live.yml).

The key stays in GitHub: this tool never sees it. It tags the commit you are on (it must already be pushed), waits
for the run that tag starts, and downloads what the companions said into local/github-runs/<tag>/. Needs the GitHub
CLI (gh), signed in. The hidden-game checks need the game and are not run there.

  python tools/github_check.py            # the usual checks on openai/gpt-oss-120b
  python tools/github_check.py --no-wait  # start it and come back later
"""
import argparse
from pathlib import Path
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
WORKFLOW = 'openrouter-live.yml'


def git(*args):
    return subprocess.run(['git', *args], cwd=ROOT, check=True, capture_output=True, text=True).stdout.strip()


def gh(*args, check=True):
    return subprocess.run(['gh', *args], cwd=ROOT, check=check, capture_output=True, text=True)


def main():
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8', errors='replace')
    parser = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    parser.add_argument('--no-wait', action='store_true', help='start the run and do not wait for it')
    args = parser.parse_args()
    head = git('rev-parse', 'HEAD')
    branch = git('rev-parse', '--abbrev-ref', 'HEAD')
    pushed = git('ls-remote', 'origin', f'refs/heads/{branch}').split()
    if not pushed or pushed[0] != head:
        print(f'{branch} at {head[:7]} is not what GitHub has; push it first.')
        return 2
    tag = time.strftime('openrouter-check-%Y%m%dT%H%M%S', time.gmtime())
    git('tag', tag, head)
    git('push', 'origin', f'refs/tags/{tag}')
    print(f'Started {tag} on {branch} at {head[:7]}.')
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
        return 1
    url = gh('run', 'view', run_id, '--json', 'url', '--jq', '.url').stdout.strip()
    print(f'Run {run_id}: {url}')
    if args.no_wait:
        print(f'Later: gh run download {run_id} --dir local/github-runs/{tag}')
        return 0
    watched = subprocess.run(['gh', 'run', 'watch', run_id, '--exit-status', '--interval', '30'], cwd=ROOT,
                             capture_output=True, text=True)
    out = ROOT / 'local' / 'github-runs' / tag
    out.mkdir(parents=True, exist_ok=True)
    gh('run', 'download', run_id, '--dir', str(out), check=False)
    summary = next(out.rglob('summary.txt'), None)
    print(summary.read_text(encoding='utf-8') if summary else 'No summary came back.')
    print(f'Results: {out}')
    return 0 if watched.returncode == 0 else 1


if __name__ == '__main__':
    sys.exit(main())
