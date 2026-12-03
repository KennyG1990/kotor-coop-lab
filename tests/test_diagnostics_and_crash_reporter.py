"""Unit & Adversarial Negative Tests for Sanitized Crash Diagnostics & Mini PC UAC Fallback."""
import io
import json
from pathlib import Path
import sys
from urllib.parse import parse_qs, urlparse

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from kotor_player2 import diagnostics as diag_mod  # noqa: E402
from kotor_player2 import github_updater  # noqa: E402
from kotor_player2 import launcher_app  # noqa: E402
from kotor_player2 import sandbox_cluster  # noqa: E402
from kotor_player2 import sandbox_server  # noqa: E402
sys.path.insert(0, str(ROOT / 'tools'))
import package as package_mod  # noqa: E402


class _FakeHttpResponse(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        return False


def test_scrub_sensitive_text_blocks_all_secrets_paths_and_public_ips():
    raw = (
        r'C:\Users\KennyG\AppData\Local\Programs\KotOR Unscripted '
        '/home/alice/.config/kotor '
        'key=sk-or-v1-secret1234567890abcdef '
        'pat=github_pat_11AABBCC_SecretToken99999 '
        'gh=ghp_SecretClassicToken12345678 '
        '--password SuperSecretServerPass12 '
        '"rcon_token": "MyRconSecret88" '
        'WAN=179.194.88.42 LAN=192.168.0.123 Loop=127.0.0.1 Build=v0.6.0.1 '
        'GPU=Meta Virtual Monitor (drv 17.45.54.132)'
    )
    cleaned = diag_mod.scrub_sensitive_text(raw, extra_secrets=('CustomSecretToken77',))
    assert 'CustomSecretToken77' not in diag_mod.scrub_sensitive_text('tok=CustomSecretToken77', extra_secrets=('CustomSecretToken77',))
    for leaked in (
        'KennyG',
        'alice',
        'sk-or-v1',
        'github_pat_11AABBCC',
        'ghp_SecretClassicToken',
        'SuperSecretServerPass12',
        'MyRconSecret88',
        '179.194.88.42',
    ):
        assert leaked not in cleaned, f'Sensitive value leaked into sanitized output: {leaked}'
    # Keep LAN / Loopback / build & GPU driver versions intact for troubleshooting
    assert '192.168.0.123' in cleaned
    assert '127.0.0.1' in cleaned
    assert 'v0.6.0.1' in cleaned
    assert '(drv 17.45.54.132)' in cleaned


def test_program_files_detection_and_readonly_fallback(tmp_path, monkeypatch):
    pf_path = Path(r'C:\Program Files (x86)\KotOR Unscripted\KotOR Unscripted')
    assert diag_mod.is_program_files_path(pf_path) is True
    assert diag_mod.is_program_files_path(tmp_path) is False

    fake_local_app = tmp_path / 'LocalAppData'
    monkeypatch.setenv('LOCALAPPDATA', str(fake_local_app))
    resolved_dir, is_local, warning = diag_mod.resolve_sandbox_server_dir(
        tmp_path / 'ro_install',
        probe_fn=lambda _p: False,
    )
    assert is_local is False
    assert str(fake_local_app) in str(resolved_dir)
    assert resolved_dir.is_dir()
    assert 'UAC' in warning or 'redirected' in warning.lower()


def test_diagnostic_bundle_collects_system_info_and_redacts_secrets(tmp_path):
    root = tmp_path / 'install'
    (root / 'play' / 'fork' / 'host').mkdir(parents=True)
    for dll in diag_mod.CORE_AND_VC_DLLS:
        (root / 'play' / 'fork' / 'host' / dll).write_text('dll', encoding='utf-8')
    (root / 'play' / 'fork' / 'host' / 'engine.exe').write_bytes(b'MZ')
    (root / 'play' / 'fork' / 'engine.json').write_text(json.dumps({'sha256': 'abcd1234abcd1234', 'source_commit': 'f857a4d'}), encoding='utf-8')
    (root / 'test-install').mkdir()
    (root / 'test-install' / 'chitin.key').write_bytes(b'KEY')

    sdir = root / 'local' / 'sandbox-server'
    sdir.mkdir(parents=True)
    cfg = sandbox_server.SandboxServerConfig(password='MiniPcPass99').clean()
    sandbox_server.save_server_config(root, cfg)
    (sdir / 'launcher-server.log').write_text(
        'Booting on 179.194.12.34\nError: Dedicated shard (manm26aa) control port did not open.\n',
        encoding='utf-8',
    )
    sh_host = sdir / 'shard_manm26aa' / 'host'
    sh_host.mkdir(parents=True)
    (sdir / 'shard_manm26aa' / 'dedicated-engine.log').write_text('Starting dedicated engine\n', encoding='utf-8')
    (sh_host / 'engine.log').write_text('Engine::init: initializing game session\nFATAL: OpenGL timeout\n', encoding='utf-8')

    bundle = diag_mod.collect_diagnostic_bundle(
        root,
        sdir,
        exit_code=1,
        hw_probe_fn=lambda: {'cpu': 'Intel N100 Test CPU', 'gpus': [{'name': 'Intel UHD Graphics', 'driver': '31.0.101'}]},
    )
    si = bundle['system_info']
    assert si['cpu'] == 'Intel N100 Test CPU'
    assert si['k1_installed'] is True
    assert si['engine_exe_present'] is True
    assert all(si['dlls'].values())

    md = bundle['markdown']
    assert 'MiniPcPass99' not in md
    assert '179.194.12.34' not in md
    assert 'Engine::init: initializing game session' in md
    assert 'FATAL: OpenGL timeout' in md
    assert bundle['server_config']['password'] in ('<SET>', '<REDACTED>')

    url = diag_mod.build_github_issue_url(bundle, repo='KennyG1990/kotor-coop-lab')
    assert len(url) <= 7850
    qs = parse_qs(urlparse(url).query)
    assert 'body' in qs and 'title' in qs
    assert 'MiniPcPass99' not in url


def test_github_issue_url_truncation_and_api_deduplication(tmp_path):
    sdir = tmp_path / 'local' / 'sandbox-server'
    sdir.mkdir(parents=True)
    giant_bundle = dict(
        issue_title='[Server Diagnostics] manm26aa: TimeoutError',
        error_signature='deadbeef1234',
        markdown='LINE\n' * 10000,
    )
    url = diag_mod.build_github_issue_url(giant_bundle, max_url_len=4000)
    assert len(url) <= 4000
    assert 'truncated' in parse_qs(urlparse(url).query)['body'][0]

    calls = []

    def fake_opener(req, timeout=10.0):
        calls.append((req.full_url, req.headers.get('Authorization'), json.loads(req.data.decode('utf-8'))))
        return _FakeHttpResponse(json.dumps({'html_url': 'https://github.com/KennyG1990/kotor-coop-lab/issues/99', 'number': 99}).encode('utf-8'))

    res1 = diag_mod.upload_github_issue(
        giant_bundle,
        repo='KennyG1990/kotor-coop-lab',
        token='github_pat_testtoken123456',
        state_dir=sdir,
        opener=fake_opener,
        cooldown_sec=600.0,
    )
    assert res1['ok'] is True
    assert res1['deduplicated'] is False
    assert res1['issue_number'] == 99
    assert len(calls) == 1

    # Immediate identical crash must deduplicate cleanly without spamming GitHub API
    res2 = diag_mod.upload_github_issue(
        giant_bundle,
        repo='KennyG1990/kotor-coop-lab',
        token='github_pat_testtoken123456',
        state_dir=sdir,
        opener=fake_opener,
        cooldown_sec=600.0,
    )
    assert res2['ok'] is True
    assert res2['deduplicated'] is True
    assert len(calls) == 1

    # Verify FORBIDDEN list in tools/package.py blocks diagnostic secrets
    assert package_mod.forbidden(Path('github-diag-token.json')) is True
    assert package_mod.forbidden(Path('github-diag-uploads.json')) is True
    assert package_mod.forbidden(Path('latest-crash-report.json')) is True
    assert package_mod.skipped(Path('local/sandbox-server/crash-reports/crash-1.json')) is True


def test_default_spawn_shard_surfaces_engine_log_tail_on_early_exit(tmp_path, monkeypatch):
    root = tmp_path / 'root'
    host_dir = root / 'play' / 'fork' / 'host'
    host_dir.mkdir(parents=True)
    fake_exe = host_dir / 'engine.exe'
    fake_exe.write_bytes(b'FAKE_ENGINE_BYTES')
    import hashlib
    sha = hashlib.sha256(b'FAKE_ENGINE_BYTES').hexdigest()
    (root / 'play' / 'fork' / 'engine.json').write_text(json.dumps({'sha256': sha}), encoding='utf-8')
    (root / 'test-install').mkdir()
    (root / 'test-install' / 'chitin.key').write_bytes(b'KEY')

    state_dir = tmp_path / 'state'
    shard_dir = state_dir / 'shard_manm26aa'
    (shard_dir / 'host').mkdir(parents=True)
    (shard_dir / 'host' / 'engine.log').write_text('Engine::init: fatal GLSL compile stall\n', encoding='utf-8')

    cfg = sandbox_server.SandboxServerConfig(zone_id='manm26aa').clean()
    coord = sandbox_cluster.SandboxClusterCoordinator(root, state_dir, cfg, isolated_runtime=False)

    class _EarlyFailProc:
        returncode = 3
        pid = 12345

        def poll(self):
            return 3

        def terminate(self):
            pass

    def _fake_popen(cmd, cwd=None, stdout=None, stderr=None, env=None, creationflags=0):
        assert env['ALSOFT_DRIVERS'] == 'null'
        assert env['REONE_DEDICATED_NO_AUDIO'] == '1'
        stdout.write(b'MOCK DEDICATED STDERR FAILURE\n')
        return _EarlyFailProc()

    monkeypatch.setattr(sandbox_cluster.subprocess, 'Popen', _fake_popen)
    try:
        coord._default_spawn_shard(cfg, shard_dir)
        assert False, 'Expected RuntimeError'
    except RuntimeError as exc:
        msg = str(exc)
        assert 'MOCK DEDICATED STDERR FAILURE' in msg
        assert 'Engine::init: fatal GLSL compile stall' in msg


def test_launcher_state_diagnostics_endpoints_and_password_mask(tmp_path):
    root = tmp_path / 'root'
    (root / 'play' / 'fork' / 'host').mkdir(parents=True)
    (root / 'test-install').mkdir()
    (root / 'test-install' / 'chitin.key').write_bytes(b'KEY')

    class _DummyUpdater:
        branch = 'main'
        github_repo = 'KennyG1990/kotor-coop-lab'
        remote_url = ''

        def current_head(self):
            return 'deadbeef'

        def check_for_update(self):
            return {'ok': True, 'update_available': False}

    class _DummyNet:
        upnp_active = False

        def status_snapshot(self, port):
            return {'lan_ip': '192.168.0.50', 'port': port, 'upnp_active': False}

    state = launcher_app.LauncherState(root, updater=_DummyUpdater(), network_manager=_DummyNet())
    cfg = sandbox_server.SandboxServerConfig(password='HideThisPass').clean()
    sandbox_server.save_server_config(root, cfg)

    snap = state.sandbox_server_snapshot()
    assert 'HideThisPass' not in snap['cli_preview']
    assert '--password <REDACTED>' in snap['cli_preview']

    saved = state.report_sandbox_issue({'mode': 'save_settings', 'token': 'github_pat_TestTokenValue1234', 'auto_upload': True})
    assert saved['ok'] is True
    assert saved['token_configured'] is True

    diag = state.get_sandbox_diagnostics()
    assert diag['ok'] is True
    assert diag['token_configured'] is True
    assert 'github_pat_TestTokenValue1234' not in diag['bundle']['markdown']
    assert 'HideThisPass' not in diag['bundle']['markdown']

    browser_rep = state.report_sandbox_issue({'mode': 'open_browser', 'open_browser': False, 'reason': 'Test failure'})
    assert browser_rep['ok'] is True
    assert Path(browser_rep['json_path']).is_file() or state.sandbox_server_dir.joinpath('latest-crash-report.json').is_file()
