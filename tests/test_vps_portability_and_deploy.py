"""Unit & Negative Tests for VPS-1 (Cross-OS Portability) & VPS-2 (Hetzner / WAN Deploy Kit)."""
from __future__ import annotations

import json
from pathlib import Path
import re
import shutil
import subprocess
import sys

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'tools'))

from kotor_player2 import (  # noqa: E402
    diagnostics as diag_mod,
    engine as eng_mod,
    games as games_mod,
    network_access as net_mod,
    sandbox_cluster as cluster_mod,
)
import wan_client_probe  # noqa: E402


def _find_ps_shell() -> str:
    shell = shutil.which('pwsh') or shutil.which('powershell')
    assert shell, 'Neither pwsh nor powershell found on PATH'
    return shell


def test_engine_binary_name_and_engine_set_linux_sha(tmp_path: Path):
    assert eng_mod.engine_binary_name('nt') == 'engine.exe'
    assert eng_mod.engine_binary_name('posix') == 'engine'

    fork_dir = tmp_path / 'play' / 'fork'
    fork_dir.mkdir(parents=True)
    win_sha = 'a' * 64
    lin_sha = 'b' * 64
    manifest = fork_dir / 'engine.json'
    manifest.write_text(json.dumps({
        'name': 'cross-os-test',
        'sha256': win_sha,
        'linux_sha256': lin_sha,
        'party_seats': 1,
        'guest_brain': True,
    }), encoding='utf-8')

    win_set = eng_mod.engine_set(tmp_path, os_name='nt')
    pos_set = eng_mod.engine_set(tmp_path, os_name='posix')
    assert win_set['sha256'] == win_sha
    assert win_set['binary_name'] == 'engine.exe'
    assert pos_set['sha256'] == lin_sha
    assert pos_set['binary_name'] == 'engine'

    # Negative: malformed linux_sha256 must raise ValueError
    manifest.write_text(json.dumps({
        'name': 'bad-linux-sha',
        'sha256': win_sha,
        'linux_sha256': 'not-a-sha256',
    }), encoding='utf-8')
    with pytest.raises(ValueError, match='linux_sha256'):
        eng_mod.engine_set(tmp_path, os_name='posix')


def test_process_running_posix_kill_paths(monkeypatch):
    assert eng_mod.process_running(0) is False
    assert eng_mod.process_running(-5) is False

    monkeypatch.setattr(eng_mod.os, 'name', 'posix', raising=False)
    calls = []

    def fake_kill_alive(pid, sig):
        calls.append((pid, sig))

    monkeypatch.setattr(eng_mod.os, 'kill', fake_kill_alive)
    assert eng_mod.process_running(4321) is True
    assert calls == [(4321, 0)]

    def fake_kill_eperm(_pid, _sig):
        raise PermissionError('owned by another user')

    monkeypatch.setattr(eng_mod.os, 'kill', fake_kill_eperm)
    assert eng_mod.process_running(4321) is True

    def fake_kill_gone(_pid, _sig):
        raise ProcessLookupError('no such process')

    monkeypatch.setattr(eng_mod.os, 'kill', fake_kill_gone)
    assert eng_mod.process_running(4321) is False


def test_build_shard_launch_plan_posix_vs_windows(tmp_path: Path):
    cmd = ['/srv/runtime/engine', '--dedicated']
    rt = tmp_path / 'runtime'

    # Windows leaves cmd & env untouched
    win_cmd, win_env = cluster_mod.build_shard_launch_plan(cmd, rt, {'FOO': 'bar'}, os_name='nt')
    assert win_cmd == cmd
    assert win_env == {'FOO': 'bar'}

    # True Null-RHI (--dedicated / --nullrhi) on headless POSIX runs natively without xvfb-run or Mesa GL
    lin_cmd, lin_env = cluster_mod.build_shard_launch_plan(
        cmd, rt, {'LD_LIBRARY_PATH': '/usr/local/lib'}, os_name='posix', which_fn=lambda tool: '/usr/bin/' + tool
    )
    assert lin_cmd == cmd
    assert lin_env['ALSOFT_DRIVERS'] == 'null'
    assert 'LIBGL_ALWAYS_SOFTWARE' not in lin_env
    assert 'MESA_GL_VERSION_OVERRIDE' not in lin_env
    assert lin_env['LD_LIBRARY_PATH'].startswith(str(rt) + ':')

    # Non-Null-RHI --headless visual runs (or explicit KOTOR_LEGACY_XVFB=1) still inject xvfb-run + Mesa llvmpipe
    vis_cmd = ['/srv/runtime/engine', '--headless']
    xvfb_cmd, xvfb_env = cluster_mod.build_shard_launch_plan(
        vis_cmd, rt, {'LD_LIBRARY_PATH': '/usr/local/lib'}, os_name='posix', which_fn=lambda tool: '/usr/bin/' + tool
    )
    assert xvfb_cmd[0] == 'xvfb-run'
    assert xvfb_cmd[-2:] == vis_cmd
    assert xvfb_env['LIBGL_ALWAYS_SOFTWARE'] == '1'
    assert xvfb_env['MESA_GL_VERSION_OVERRIDE'] == '4.0'
    assert xvfb_env['MESA_GLSL_VERSION_OVERRIDE'] == '400'
    assert xvfb_env['LD_LIBRARY_PATH'].startswith(str(rt) + ':')

    legacy_cmd, legacy_env = cluster_mod.build_shard_launch_plan(
        cmd, rt, {'KOTOR_LEGACY_XVFB': '1'}, os_name='posix', which_fn=lambda tool: '/usr/bin/' + tool
    )
    assert legacy_cmd[0] == 'xvfb-run'
    assert legacy_env['LIBGL_ALWAYS_SOFTWARE'] == '1'

    # POSIX visual run with an existing DISPLAY=:99 keeps software GL defaults without wrapping xvfb-run twice
    disp_cmd, disp_env = cluster_mod.build_shard_launch_plan(
        vis_cmd, rt, {'DISPLAY': ':99'}, os_name='posix', which_fn=lambda _tool: '/usr/bin/xvfb-run'
    )
    assert disp_cmd == vis_cmd
    assert disp_env['LD_LIBRARY_PATH'] == str(rt)


def test_games_find_child_ci_and_k2_validation(tmp_path: Path, monkeypatch):
    k2_dir = tmp_path / 'k2-mixed'
    k2_dir.mkdir()
    (k2_dir / 'CHITIN.KEY').write_bytes(b'KEY ')
    (k2_dir / 'DIALOG.TLK').write_bytes(b'TLK ')
    (k2_dir / 'SWKOTOR2.EXE').write_bytes(b'MZ')
    (k2_dir / 'DATA').mkdir()
    (k2_dir / 'Modules').mkdir()

    found = games_mod.find_child_ci(k2_dir, 'chitin.key')
    assert found is not None and found.exists() and found.name.lower() == 'chitin.key'
    assert games_mod.is_valid_k2_install(k2_dir) is True
    assert games_mod.check_game_source('k2', k2_dir) is None

    # Exercise the POSIX case-sensitive fallback scan explicitly even on Windows NTFS
    orig_exists = Path.exists
    monkeypatch.setattr(Path, 'exists', lambda p: False if p == (k2_dir / 'chitin.key') else orig_exists(p))
    assert games_mod.find_child_ci(k2_dir, 'chitin.key').name == 'CHITIN.KEY'
    monkeypatch.undo()

    # Negative: K1-only folder (has swkotor.exe, lacks swkotor2.exe) must fail K2 checks
    k1_dir = tmp_path / 'k1-only'
    k1_dir.mkdir()
    (k1_dir / 'CHITIN.KEY').write_bytes(b'KEY ')
    (k1_dir / 'DIALOG.TLK').write_bytes(b'TLK ')
    (k1_dir / 'SWKOTOR.EXE').write_bytes(b'MZ')
    (k1_dir / 'data').mkdir()
    (k1_dir / 'modules').mkdir()

    assert games_mod.is_valid_k2_install(k1_dir) is False
    err = games_mod.check_game_source('k2', k1_dir)
    assert err and 'KotOR I' in err


def test_diagnostics_linux_ram_and_firewall_hints(tmp_path: Path):
    meminfo = tmp_path / 'meminfo'
    meminfo.write_text(
        'MemTotal:       16384000 kB\n'
        'MemFree:         2048000 kB\n'
        'MemAvailable:   12288000 kB\n',
        encoding='utf-8',
    )
    total_mb, avail_mb = diag_mod._linux_ram_mb(meminfo)
    assert total_mb == 16000
    assert avail_mb == 12000

    mgr = net_mod.NetworkAccessManager()
    assert 'netsh advfirewall' in mgr.firewall_cli_hint(27016, os_name='nt')
    assert mgr.firewall_cli_hint(27016, os_name='posix') == 'sudo ufw allow 27016/udp comment "KotOR Unscripted Persistent Galaxy"'


def test_sync_game_data_ps1_dry_run_and_missing_data_rejection(tmp_path: Path):
    ps = _find_ps_shell()
    script = ROOT / 'tools' / 'vps' / 'sync_game_data.ps1'

    k1 = tmp_path / 'k1'
    k2 = tmp_path / 'k2'
    for folder, exe in ((k1, 'swkotor.exe'), (k2, 'swkotor2.exe')):
        (folder / 'data').mkdir(parents=True)
        (folder / 'modules').mkdir(parents=True)
        (folder / 'chitin.key').write_bytes(b'KEY')
        (folder / 'dialog.tlk').write_bytes(b'TLK')
        (folder / exe).write_bytes(b'MZ')

    ok = subprocess.run(
        [
            ps, '-NoProfile', '-NonInteractive', '-File', str(script),
            '-TargetHost', 'kotorhost@example.invalid',
            '-Mode', 'combined',
            '-RemoteOs', 'linux',
            '-K1Dir', str(k1),
            '-K2Dir', str(k2),
            '-DryRun',
        ],
        capture_output=True,
        text=True,
        timeout=20,
    )
    assert ok.returncode == 0, ok.stderr
    assert '[DRY-RUN] Mode=combined RemoteOs=linux' in ok.stdout
    assert 'scp -r' in ok.stdout
    assert 'swkotor2.exe' in ok.stdout

    # Negative: missing K2 chitin.key must fail non-zero
    (k2 / 'chitin.key').unlink()
    bad = subprocess.run(
        [
            ps, '-NoProfile', '-NonInteractive', '-File', str(script),
            '-TargetHost', 'kotorhost@example.invalid',
            '-Mode', 'combined',
            '-K1Dir', str(k1),
            '-K2Dir', str(k2),
            '-DryRun',
        ],
        capture_output=True,
        text=True,
        timeout=20,
    )
    assert bad.returncode != 0
    assert 'chitin.key' in (bad.stderr + bad.stdout).lower()


def test_wan_client_probe_dry_run_and_invalid_host_rejection():
    with pytest.raises(ValueError, match='Invalid --host'):
        wan_client_probe.parse_target_endpoint('missing-port')
    with pytest.raises(ValueError, match='Invalid --host port'):
        wan_client_probe.parse_target_endpoint('203.0.113.10:99999')

    ok = subprocess.run(
        [
            sys.executable, str(ROOT / 'tools' / 'wan_client_probe.py'),
            '--host', '203.0.113.10:27016',
            '--galaxy-mode', 'combined',
            '--zone', 'manm26aa',
            '--dry-run',
        ],
        capture_output=True,
        text=True,
        timeout=20,
    )
    assert ok.returncode == 0, ok.stderr
    payload = json.loads(ok.stdout.strip().splitlines()[-1])
    assert payload['ok'] is True
    assert payload['dry_run'] is True
    assert payload['endpoint'] == '203.0.113.10:27016'
    assert payload['galaxy_mode'] == 'combined'

    bad = subprocess.run(
        [
            sys.executable, str(ROOT / 'tools' / 'wan_client_probe.py'),
            '--host', 'no-port-here',
            '--dry-run',
        ],
        capture_output=True,
        text=True,
        timeout=20,
    )
    assert bad.returncode != 0
    bad_payload = json.loads(bad.stdout.strip().splitlines()[-1])
    assert bad_payload['ok'] is False


def test_hetzner_bash_and_systemd_templates_hygiene():
    vps_dir = ROOT / 'tools' / 'vps'
    for fname in ('setup_hetzner_ubuntu.sh', 'xvfb-kotor.service.template', 'kotor-unscripted-mmo.service.template'):
        raw = (vps_dir / fname).read_bytes()
        assert b'\r' not in raw, f'{fname} must use LF line endings only'

    sh_text = (vps_dir / 'setup_hetzner_ubuntu.sh').read_text(encoding='utf-8')
    assert 'PORT="27016"' in sh_text
    assert 'GALAXY_MODE="combined"' in sh_text
    assert '--parallel "$JOBS"' in sh_text
    assert 'linux_sha256' in sh_text

    svc_text = (vps_dir / 'kotor-unscripted-mmo.service.template').read_text(encoding='utf-8')
    assert '--single-port-mux' in svc_text
    assert 'ALSOFT_DRIVERS=null' in svc_text
    assert 'Requires=xvfb-kotor.service' not in svc_text
    assert 'LIBGL_ALWAYS_SOFTWARE=1' not in svc_text
    # Ensure zero hardcoded user paths or non-documentation public IPs
    assert not re.search(r'(?:C:\\\\Users|G:\\\\DEV_ENV|/home/[A-Za-z]+)', sh_text + svc_text)

    # Ensure root .gitattributes enforces LF on Linux shell scripts and systemd templates
    gitattrs = (ROOT / '.gitattributes').read_text(encoding='utf-8')
    assert '*.sh text eol=lf' in gitattrs
    assert '*.service.template text eol=lf' in gitattrs
    if (ROOT / '.git').exists() and shutil.which('git'):
        attr_chk = subprocess.run(
            [
                'git', '-C', str(ROOT), 'check-attr', 'eol', '--',
                'tools/vps/setup_hetzner_ubuntu.sh',
                'tools/vps/kotor-unscripted-mmo.service.template',
                'tools/vps/xvfb-kotor.service.template',
            ],
            capture_output=True, text=True, timeout=10,
        )
        assert attr_chk.returncode == 0
        for fname in ('setup_hetzner_ubuntu.sh', 'kotor-unscripted-mmo.service.template', 'xvfb-kotor.service.template'):
            assert f'tools/vps/{fname}: eol: lf' in attr_chk.stdout
