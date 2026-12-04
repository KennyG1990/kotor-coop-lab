"""GitHub / Git remote + packaged release auto-update manager.

Supports both developer Git checkouts and packaged standalone installs:
- Developer Git checkout: polls GitHub Commits API or direct Git remote URL and applies fast-forward pulls cleanly.
- Packaged `.exe` install: polls GitHub Releases API (`/releases/latest`) for a newer `KotOR-Unscripted-Setup-*.exe`
  asset, downloads to a temporary staging directory outside the install root, verifies the `KOTORUNS` trailer, and
  launches `--unpack-to <root> --stop-running --save-install-dir --delay-ms 1500`.
"""
import json
import os
from pathlib import Path
import re
import struct
import subprocess
import tempfile
import urllib.error
from urllib.parse import urlparse
import urllib.request

SHA_RE = re.compile(r'^[0-9a-fA-F]{40}$')

ALLOWED_DOWNLOAD_HOSTS = frozenset({
    'github.com',
    'api.github.com',
    'objects.githubusercontent.com',
    'release-assets.githubusercontent.com',
    'github-releases.githubusercontent.com',
})
MAX_INSTALLER_BYTES = 260 * 1024 * 1024
INSTALLER_TRAILER_MAGIC = b'KOTORUNS'
_SETUP_ASSET_RE = re.compile(r'^KotOR-Unscripted-Setup-.*\.exe$', re.IGNORECASE)


def verify_setup_exe_trailer(exe_path) -> tuple:
    """Verify `[uint64 zip_offset][uint64 zip_size]["KOTORUNS"]` footer on a setup executable."""
    path = Path(exe_path)
    try:
        if not path.is_file():
            return False, 'missing_file'
        total = path.stat().st_size
        if total < 64 or total > MAX_INSTALLER_BYTES:
            return False, f'invalid_size:{total}'
        with path.open('rb') as fh:
            fh.seek(total - 24)
            tail = fh.read(24)
        if len(tail) != 24 or tail[16:] != INSTALLER_TRAILER_MAGIC:
            return False, 'missing_kotoruns_trailer'
        zip_off, zip_sz = struct.unpack('<QQ', tail[:16])
        if zip_off <= 0 or zip_sz <= 22 or (zip_off + zip_sz + 24) != total:
            return False, 'corrupt_trailer_bounds'
        return True, ''
    except OSError as exc:
        return False, f'io_error:{exc}'


class GitHubUpdateManager:
    """Safely check and apply fast-forward or release-installer updates."""

    def __init__(
        self,
        repo_dir,
        *,
        github_repo='KennyG1990/kotor-coop-lab',
        branch='main',
        remote_url='',
        allow_dirty=False,
        timeout=8.0,
        release_api_url='',
        allow_local_release_url=False,
        installer_launcher=None,
        staging_dir=None,
    ):
        self.repo_dir = Path(repo_dir).resolve()
        self.github_repo = str(github_repo or 'KennyG1990/kotor-coop-lab').strip()
        self.branch = str(branch or 'main').strip()
        self.remote_url = str(remote_url or '').strip()
        self.allow_dirty = bool(allow_dirty)
        self.timeout = max(1.0, float(timeout))
        self.release_api_url = str(release_api_url or '').strip()
        self.allow_local_release_url = bool(allow_local_release_url)
        self.installer_launcher = installer_launcher
        self.staging_dir = Path(staging_dir).resolve() if staging_dir is not None else None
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

    def _is_allowed_url(self, url: str) -> bool:
        parsed = urlparse(str(url or '').strip())
        scheme = parsed.scheme.lower()
        host = (parsed.hostname or '').lower()
        if not host:
            return False
        if self.allow_local_release_url and host in ('127.0.0.1', 'localhost') and scheme in ('http', 'https'):
            return True
        return scheme == 'https' and host in ALLOWED_DOWNLOAD_HOSTS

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

    def _fetch_latest_release(self) -> tuple:
        if self.remote_url and not self.release_api_url:
            return None, 'skipped_with_git_remote'
        api_url = self.release_api_url or (
            f'https://api.github.com/repos/{self.github_repo}/releases/latest'
            if self.github_repo and '/' in self.github_repo
            else ''
        )
        if not api_url or not self._is_allowed_url(api_url):
            return None, 'invalid_release_api_url'
        req = urllib.request.Request(
            api_url,
            headers={
                'Accept': 'application/vnd.github+json',
                'User-Agent': 'kotor-coop-lab-updater/1.0',
            },
        )
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                if not self._is_allowed_url(resp.geturl()):
                    return None, 'disallowed_redirect_host'
                payload = json.loads(resp.read(2 * 1024 * 1024).decode('utf-8'))
        except (OSError, ValueError, urllib.error.URLError) as exc:
            return None, f'release_api_error:{exc}'
        if not isinstance(payload, dict):
            return None, 'invalid_release_payload'
        tag = str(payload.get('tag_name') or '').strip()
        if not tag:
            return None, 'missing_release_tag'
        matched_asset = None
        for asset in (payload.get('assets') or ()):
            if not isinstance(asset, dict):
                continue
            aname = str(asset.get('name') or '').strip()
            aurl = str(asset.get('browser_download_url') or '').strip()
            asize = int(asset.get('size') or 0)
            if _SETUP_ASSET_RE.match(aname) and aurl:
                matched_asset = dict(name=aname, url=aurl, size=asize)
                break
        return dict(
            tag_name=tag,
            name=str(payload.get('name') or tag),
            html_url=str(payload.get('html_url') or f'https://github.com/{self.github_repo}/releases/latest'),
            asset=matched_asset,
        ), ''

    def check_for_update(self) -> dict:
        info = self._build_version_info()
        packaged = not self.is_git_checkout()
        release_tag = str(info.get('release_tag', '')).strip()
        local_sha = self.current_head().lower()

        if packaged and (not self.remote_url or self.release_api_url):
            rel, _rel_err = self._fetch_latest_release()
            if rel:
                latest_tag = rel['tag_name']
                if release_tag and latest_tag == release_tag:
                    res = dict(
                        ok=True,
                        update_available=False,
                        packaged_install=True,
                        update_mode='release_installer',
                        local_sha=local_sha,
                        remote_sha=local_sha or latest_tag,
                        release_tag=release_tag,
                        latest_release_tag=latest_tag,
                        release_url=rel['html_url'],
                        summary=f'up_to_date ({latest_tag})',
                        blocked_reason='',
                    )
                    self.last_check = res
                    return res
                asset = rel.get('asset')
                if asset and self._is_allowed_url(asset['url']):
                    res = dict(
                        ok=True,
                        update_available=True,
                        packaged_install=True,
                        update_mode='release_installer',
                        local_sha=local_sha,
                        remote_sha=latest_tag,
                        release_tag=release_tag,
                        latest_release_tag=latest_tag,
                        asset_name=asset['name'],
                        asset_url=asset['url'],
                        asset_size=asset['size'],
                        release_url=rel['html_url'],
                        summary=f'GitHub Release {latest_tag} ({asset["name"]})',
                        blocked_reason='',
                    )
                    self.last_check = res
                    return res
                res = dict(
                    ok=True,
                    update_available=True,
                    packaged_install=True,
                    update_mode='manual_release',
                    local_sha=local_sha,
                    remote_sha=latest_tag,
                    release_tag=release_tag,
                    latest_release_tag=latest_tag,
                    release_url=rel['html_url'],
                    summary=f'GitHub Release {latest_tag} (download manually)',
                    blocked_reason='packaged_install_download_release',
                )
                self.last_check = res
                return res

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

    def _download_staged_installer(self, url: str, asset_name: str) -> tuple:
        if not self._is_allowed_url(url):
            return None, 'disallowed_download_host'
        stage_root = self.staging_dir or (Path(tempfile.gettempdir()) / 'kotor_unscripted_updates')
        stage_root.mkdir(parents=True, exist_ok=True)
        safe_name = re.sub(r'[^A-Za-z0-9._-]+', '_', Path(asset_name).name)
        if not safe_name.lower().endswith('.exe'):
            safe_name += '.exe'
        dest = stage_root / safe_name
        part = stage_root / f'{safe_name}.part'
        req = urllib.request.Request(
            url,
            headers={
                'Accept': 'application/octet-stream',
                'User-Agent': 'kotor-coop-lab-updater/1.0',
            },
        )
        total = 0
        try:
            with urllib.request.urlopen(req, timeout=max(30.0, self.timeout * 4.0)) as resp:
                if not self._is_allowed_url(resp.geturl()):
                    return None, 'disallowed_redirect_host'
                with part.open('wb') as out:
                    while True:
                        chunk = resp.read(64 * 1024)
                        if not chunk:
                            break
                        total += len(chunk)
                        if total > MAX_INSTALLER_BYTES:
                            out.close()
                            part.unlink(missing_ok=True)
                            return None, 'installer_exceeds_size_limit'
                        out.write(chunk)
            ok_trailer, why = verify_setup_exe_trailer(part)
            if not ok_trailer:
                part.unlink(missing_ok=True)
                return None, f'invalid_installer_payload:{why}'
            part.replace(dest)
            return dest, ''
        except (OSError, ValueError, urllib.error.URLError) as exc:
            part.unlink(missing_ok=True)
            return None, f'download_failed:{exc}'

    def apply_update(self) -> dict:
        old_sha = self.current_head().lower()
        if not self.is_git_checkout():
            check = self.check_for_update()
            if not check.get('ok'):
                return dict(
                    ok=False,
                    updated=False,
                    old_sha=old_sha,
                    new_sha=old_sha,
                    error=check.get('error') or 'check_failed',
                    release_url=f'https://github.com/{self.github_repo}/releases/latest',
                    status=self.status_dict(),
                )
            if not check.get('update_available'):
                return dict(
                    ok=True,
                    updated=False,
                    old_sha=old_sha,
                    new_sha=old_sha,
                    old_tag=check.get('release_tag', ''),
                    new_tag=check.get('latest_release_tag', check.get('release_tag', '')),
                    error='',
                )
            if check.get('update_mode') != 'release_installer' or not check.get('asset_url'):
                return dict(
                    ok=False,
                    updated=False,
                    old_sha=old_sha,
                    new_sha=old_sha,
                    error='packaged_install_download_release',
                    release_url=check.get('release_url') or f'https://github.com/{self.github_repo}/releases/latest',
                    status=self.status_dict(),
                )
            staged_exe, dl_err = self._download_staged_installer(
                check['asset_url'], check.get('asset_name') or 'KotOR-Unscripted-Setup.exe'
            )
            if staged_exe is None:
                err_code = 'invalid_installer_payload' if str(dl_err).startswith('invalid_installer_payload') else str(dl_err or 'download_failed')
                return dict(
                    ok=False,
                    updated=False,
                    old_sha=old_sha,
                    new_sha=old_sha,
                    error=err_code,
                    detail=dl_err,
                    release_url=check.get('release_url', ''),
                )
            cmd_args = [
                str(staged_exe),
                '--unpack-to', str(self.repo_dir),
                '--stop-running',
                '--save-install-dir',
                '--delay-ms', '1500',
            ]
            if self.installer_launcher is not None:
                self.installer_launcher(staged_exe, cmd_args)
            else:
                flags = (getattr(subprocess, 'DETACHED_PROCESS', 0x00000008) | getattr(subprocess, 'CREATE_NEW_PROCESS_GROUP', 0x00000200)) if os.name == 'nt' else 0
                subprocess.Popen(cmd_args, creationflags=flags, close_fds=True)
            new_tag = str(check.get('latest_release_tag') or '')
            return dict(
                ok=True,
                updated=True,
                installer_launched=True,
                update_mode='release_installer',
                old_sha=old_sha,
                new_sha=new_tag or old_sha,
                old_tag=str(check.get('release_tag') or ''),
                new_tag=new_tag,
                staged_installer=str(staged_exe),
                error='',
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
