"""GitHub / Git remote auto-update manager for KotOR Dedicated Galaxy Cluster.

Supports opt-in polling against either:
- GitHub REST commits API (`/repos/<owner>/<repo>/commits/<branch>`), or
- A direct Git remote URL (`remote_url`, including local bare repos for tests).

Refuses to fast-forward over a dirty tracked working tree unless `allow_dirty=True`
is passed explicitly, and verifies ancestry before declaring an update available so
local ahead commits never trigger downgrades.
"""
import json
from pathlib import Path
import re
import subprocess
import urllib.error
import urllib.request

SHA_RE = re.compile(r'^[0-9a-fA-F]{40}$')


class GitHubUpdateManager:
    """Safely check and apply fast-forward updates for a live server repository."""

    def __init__(
        self,
        repo_dir,
        *,
        github_repo='KennyG1990/kotor-coop-lab',
        branch='main',
        remote_url='',
        allow_dirty=False,
        timeout=8.0,
    ):
        self.repo_dir = Path(repo_dir).resolve()
        self.github_repo = str(github_repo or 'KennyG1990/kotor-coop-lab').strip()
        self.branch = str(branch or 'main').strip()
        self.remote_url = str(remote_url or '').strip()
        self.allow_dirty = bool(allow_dirty)
        self.timeout = max(1.0, float(timeout))
        self.last_check = None

    def is_git_checkout(self) -> bool:
        return (self.repo_dir / '.git').exists()

    def _build_version_info(self) -> dict:
        path = self.repo_dir / 'build-version.json'
        try:
            if path.is_file():
                data = json.loads(path.read_text(encoding='utf-8'))
                if isinstance(data, dict):
                    return data
        except (OSError, ValueError):
            pass
        return {}

    def status_dict(self) -> dict:
        info = self._build_version_info()
        return dict(
            github_repo=self.github_repo,
            branch=self.branch,
            local_sha=self.current_head().lower(),
            packaged_install=not self.is_git_checkout(),
            release_tag=str(info.get('release_tag', '')),
            last_check=dict(self.last_check) if isinstance(self.last_check, dict) else None,
        )

    def _run_git(self, *args, check=False):
        try:
            return subprocess.run(
                ['git', '-C', str(self.repo_dir), *args],
                capture_output=True,
                text=True,
                encoding='utf-8',
                errors='replace',
                timeout=self.timeout,
                check=check,
            )
        except FileNotFoundError as exc:
            return subprocess.CompletedProcess(
                args=['git', *args],
                returncode=127,
                stdout='',
                stderr=f'git executable not found: {exc}',
            )

    def current_head(self) -> str:
        if self.is_git_checkout():
            res = self._run_git('rev-parse', 'HEAD')
            if res.returncode == 0:
                return res.stdout.strip()
        sha = str(self._build_version_info().get('lab_commit', '')).strip()
        if len(sha) >= 7 and re.fullmatch(r'[0-9a-fA-F]{7,40}', sha):
            return sha
        return ''

    def dirty_tracked_files(self) -> list:
        if not self.is_git_checkout():
            return []
        res = self._run_git('status', '--porcelain', '--untracked-files=no')
        if res.returncode != 0:
            return ['<git-status-failed>']
        lines = []
        for raw in res.stdout.splitlines():
            item = raw.strip()
            if item:
                lines.append(item)
        return lines

    def _is_ancestor(self, ancestor_sha: str, descendant_sha: str) -> bool:
        if not self.is_git_checkout():
            return False
        if not (SHA_RE.fullmatch(ancestor_sha or '') and SHA_RE.fullmatch(descendant_sha or '')):
            return False
        res = self._run_git('merge-base', '--is-ancestor', ancestor_sha, descendant_sha)
        return res.returncode == 0

    def _fetch_remote_sha(self):
        ref = f'refs/heads/{self.branch}'
        if self.remote_url:
            res = self._run_git('ls-remote', self.remote_url, ref)
            if res.returncode != 0:
                return '', f"git ls-remote failed: {(res.stderr or res.stdout).strip()}"
            for line in res.stdout.splitlines():
                parts = line.split()
                if len(parts) >= 2 and SHA_RE.fullmatch(parts[0]):
                    return parts[0].lower(), ''
            return '', f"branch {self.branch} not found on remote"

        if self.github_repo and '/' in self.github_repo:
            url = f'https://api.github.com/repos/{self.github_repo}/commits/{self.branch}'
            req = urllib.request.Request(
                url,
                headers={
                    'Accept': 'application/vnd.github+json',
                    'User-Agent': 'kotor-coop-lab-updater/1.0',
                },
            )
            try:
                with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                    payload = json.loads(resp.read().decode('utf-8'))
                    sha = str(payload.get('sha') or '').strip().lower()
                    if SHA_RE.fullmatch(sha):
                        msg = str(((payload.get('commit') or {}).get('message') or '')).splitlines()[0][:100]
                        return sha, f'github_api:{msg}' if msg else ''
            except (OSError, ValueError, urllib.error.URLError):
                pass

        res = self._run_git('ls-remote', 'origin', ref)
        if res.returncode != 0:
            return '', f"git ls-remote origin failed: {(res.stderr or res.stdout).strip()}"
        for line in res.stdout.splitlines():
            parts = line.split()
            if len(parts) >= 2 and SHA_RE.fullmatch(parts[0]):
                return parts[0].lower(), ''
        return '', f"branch {self.branch} not found on origin"

    def check_for_update(self) -> dict:
        info = self._build_version_info()
        packaged = not self.is_git_checkout()
        release_tag = str(info.get('release_tag', ''))
        local_sha = self.current_head().lower()
        if not SHA_RE.fullmatch(local_sha):
            res = dict(
                ok=False,
                update_available=False,
                local_sha=local_sha,
                remote_sha='',
                packaged_install=packaged,
                release_tag=release_tag,
                error='not_a_git_repo',
            )
            self.last_check = res
            return res

        dirty = self.dirty_tracked_files()
        remote_sha, note = self._fetch_remote_sha()
        if not remote_sha:
            res = dict(
                ok=False,
                update_available=False,
                local_sha=local_sha,
                remote_sha='',
                dirty_files=dirty,
                packaged_install=packaged,
                release_tag=release_tag,
                error=note or 'remote_unreachable',
            )
            self.last_check = res
            return res

        if remote_sha == local_sha or self._is_ancestor(remote_sha, local_sha):
            res = dict(
                ok=True,
                update_available=False,
                local_sha=local_sha,
                remote_sha=remote_sha,
                dirty_files=dirty,
                packaged_install=packaged,
                release_tag=release_tag,
                summary=note if note.startswith('github_api:') else 'up_to_date',
                blocked_reason='',
            )
            self.last_check = res
            return res

        if packaged:
            blocked = 'packaged_install_download_release'
        elif dirty and not self.allow_dirty:
            blocked = 'dirty_worktree'
        else:
            blocked = ''
        res = dict(
            ok=True,
            update_available=True,
            local_sha=local_sha,
            remote_sha=remote_sha,
            dirty_files=dirty,
            packaged_install=packaged,
            release_tag=release_tag,
            summary=note if note.startswith('github_api:') else f'new commit {remote_sha[:8]}',
            blocked_reason=blocked,
        )
        self.last_check = res
        return res

    def apply_update(self) -> dict:
        old_sha = self.current_head().lower()
        if not self.is_git_checkout():
            return dict(
                ok=False,
                updated=False,
                old_sha=old_sha,
                new_sha=old_sha,
                error='packaged_install_download_release',
                release_url=f'https://github.com/{self.github_repo}/releases/latest',
                status=self.status_dict(),
            )
        dirty = self.dirty_tracked_files()
        if dirty and not self.allow_dirty:
            return dict(
                ok=False,
                updated=False,
                old_sha=old_sha,
                new_sha=old_sha,
                dirty_files=dirty,
                error='dirty_worktree',
            )

        check = self.check_for_update()
        if not check.get('ok'):
            return dict(
                ok=False,
                updated=False,
                old_sha=old_sha,
                new_sha=old_sha,
                error=check.get('error') or 'check_failed',
            )
        if not check.get('update_available'):
            return dict(
                ok=True,
                updated=False,
                old_sha=old_sha,
                new_sha=old_sha,
                error='',
            )

        target = self.remote_url or 'origin'
        fetch_res = self._run_git('fetch', target, self.branch)
        if fetch_res.returncode != 0:
            return dict(
                ok=False,
                updated=False,
                old_sha=old_sha,
                new_sha=old_sha,
                error=f"fetch_failed: {(fetch_res.stderr or fetch_res.stdout).strip()}",
            )
        merge_res = self._run_git('merge', '--ff-only', 'FETCH_HEAD')
        if merge_res.returncode != 0:
            return dict(
                ok=False,
                updated=False,
                old_sha=old_sha,
                new_sha=old_sha,
                error=f"ff_only_failed: {(merge_res.stderr or merge_res.stdout).strip()}",
            )
        new_sha = self.current_head().lower()
        return dict(
            ok=True,
            updated=(new_sha != old_sha),
            old_sha=old_sha,
            new_sha=new_sha,
            error='',
        )
