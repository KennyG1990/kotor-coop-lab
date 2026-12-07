"""Unit and negative-path tests for pure-Python GitHub Release publisher (`tools/publish_release.py`)."""
import importlib.util
import io
import json
from pathlib import Path
import pytest
import subprocess
import sys
import urllib.error
from urllib.parse import parse_qs, urlparse

ROOT = Path(__file__).resolve().parents[1]


def _load_publish_release():
    spec = importlib.util.spec_from_file_location('publish_release', ROOT / 'tools' / 'publish_release.py')
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


pub = _load_publish_release()


class _FakeResponse(io.BytesIO):
    def __init__(self, body: bytes, status: int = 200):
        super().__init__(body)
        self.status = status

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        return False


def test_validate_tag_and_repo_reject_bad_inputs():
    assert pub.validate_tag('v0.7.0') == 'v0.7.0'
    assert pub.validate_tag('v0.8.0-rc1') == 'v0.8.0-rc1'
    assert pub.validate_repo('KennyG1990/kotor-unscripted') == 'KennyG1990/kotor-unscripted'
    with pytest.raises(ValueError):
        pub.validate_tag('not a tag!')
    with pytest.raises(ValueError):
        pub.validate_repo('invalid repo slug')


def test_resolve_github_token_env_and_git_credential_fallback():
    assert pub.resolve_github_token(env={'GITHUB_TOKEN': 'tok_env_123'}) == 'tok_env_123'
    fake_proc = subprocess.CompletedProcess(
        args=['git', 'credential', 'fill'],
        returncode=0,
        stdout='protocol=https\nhost=github.com\nusername=KennyG1990\npassword=tok_cred_456\n',
        stderr='',
    )
    assert pub.resolve_github_token(env={}, runner=lambda *a, **kw: fake_proc) == 'tok_cred_456'
    empty_proc = subprocess.CompletedProcess(args=['git', 'credential', 'fill'], returncode=1, stdout='', stderr='')
    with pytest.raises(RuntimeError, match='missing_github_token'):
        pub.resolve_github_token(env={}, runner=lambda *a, **kw: empty_proc)


def test_collect_release_assets_and_missing_failure(tmp_path):
    with pytest.raises(FileNotFoundError):
        pub.collect_release_assets(tmp_path, 'v0.7.0')
    (tmp_path / 'KotOR-Unscripted-Setup-v0.7.0.exe').write_bytes(b'MZsetup')
    (tmp_path / 'KotOR-Unscripted-v0.7.0.zip').write_bytes(b'PKzip')
    sdir = tmp_path / 'KotOR-Unscripted-v0.7.0-sources'
    sdir.mkdir()
    (sdir / 'ffmpeg.tar.gz').write_bytes(b'src1')
    assets = pub.collect_release_assets(tmp_path, 'v0.7.0')
    assert [p.name for p in assets] == [
        'KotOR-Unscripted-Setup-v0.7.0.exe',
        'KotOR-Unscripted-v0.7.0.zip',
        'ffmpeg.tar.gz',
    ]


def test_upsert_release_creates_updates_and_replaces_existing_assets(tmp_path):
    setup = tmp_path / 'KotOR-Unscripted-Setup-v0.7.0.exe'
    archive = tmp_path / 'KotOR-Unscripted-v0.7.0.zip'
    setup.write_bytes(b'EXE_BYTES')
    archive.write_bytes(b'ZIP_BYTES')

    calls = []
    mode = {'exists': False}

    def fake_opener(req, timeout=30.0):
        method = req.get_method()
        calls.append((method, req.full_url, req.data))
        if method == 'GET' and '/releases/tags/v0.7.0' in req.full_url:
            if not mode['exists']:
                raise urllib.error.HTTPError(req.full_url, 404, 'Not Found', {}, io.BytesIO(b'{"message":"Not Found"}'))
            return _FakeResponse(json.dumps({
                'id': 42,
                'html_url': 'https://github.com/KennyG1990/kotor-unscripted/releases/tag/v0.7.0',
                'assets': [{'id': 901, 'name': setup.name}],
            }).encode('utf-8'))
        if method == 'POST' and req.full_url.endswith('/releases'):
            body = json.loads(req.data.decode('utf-8'))
            assert body['make_latest'] == 'true'
            assert body['prerelease'] is False
            return _FakeResponse(json.dumps({
                'id': 42,
                'html_url': 'https://github.com/KennyG1990/kotor-unscripted/releases/tag/v0.7.0',
                'assets': [],
            }).encode('utf-8'), status=201)
        if method == 'PATCH' and req.full_url.endswith('/releases/42'):
            return _FakeResponse(json.dumps({
                'id': 42,
                'html_url': 'https://github.com/KennyG1990/kotor-unscripted/releases/tag/v0.7.0',
                'assets': [{'id': 901, 'name': setup.name}],
            }).encode('utf-8'))
        if method == 'DELETE' and req.full_url.endswith('/releases/assets/901'):
            return _FakeResponse(b'', status=204)
        if method == 'POST' and '/releases/42/assets' in req.full_url:
            qname = parse_qs(urlparse(req.full_url).query)['name'][0]
            return _FakeResponse(json.dumps({'id': 902, 'name': qname}).encode('utf-8'), status=201)
        raise AssertionError(f'Unexpected call: {method} {req.full_url}')

    # 1. Create fresh release
    res1 = pub.upsert_release_and_assets(
        repo='KennyG1990/kotor-unscripted',
        tag='v0.7.0',
        title='KotOR: Unscripted v0.7.0',
        notes='Initial Latest release',
        assets=[setup, archive],
        token='tok_test',
        opener=fake_opener,
    )
    assert res1['ok'] is True
    assert res1['release_id'] == 42
    assert [a['name'] for a in res1['uploaded_assets']] == [setup.name, archive.name]

    # 2. Idempotent re-publish patches release & deletes old matching asset before upload
    calls.clear()
    mode['exists'] = True
    res2 = pub.upsert_release_and_assets(
        repo='KennyG1990/kotor-unscripted',
        tag='v0.7.0',
        title='KotOR: Unscripted v0.7.0',
        notes='Updated Latest release',
        assets=[setup, archive],
        token='tok_test',
        opener=fake_opener,
    )
    assert res2['ok'] is True
    methods = [c[0] for c in calls]
    assert methods == ['GET', 'PATCH', 'DELETE', 'POST', 'POST']


def test_dry_run_exits_zero_without_token_or_network(capsys):
    rc = pub.main(['--tag', 'v0.7.0', '--dry-run'])
    assert rc == 0
    out = capsys.readouterr().out
    assert '[DRY-RUN] Release pipeline for KennyG1990/kotor-unscripted tag v0.7.0' in out
    assert "make_latest='true'" in out or 'make_latest=true' in out
