"""Unit & Negative Tests for CFG-1 (Conan-Style Config & Presets) and VPS-3 (Dev Harness & Backups)."""
from __future__ import annotations

import json
from pathlib import Path
import shutil
import subprocess
import sys

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'tools' / 'vps'))

import dev_harness  # noqa: E402
from kotor_player2 import (  # noqa: E402
    sandbox_cluster as cluster_mod,
    sandbox_server as sbx_srv,
)


def _find_ps_shell() -> str:
    shell = shutil.which('pwsh') or shutil.which('powershell')
    assert shell, 'Neither pwsh nor powershell found on PATH'
    return shell


def test_conan_style_config_bounds_and_presets():
    cfg = sbx_srv.SandboxServerConfig(
        galaxy_mode='combined',
        enemy_scaling_per_player=9.9,
        enemy_hp_multiplier=0.01,
        credit_multiplier=25.0,
        vendor_price_multiplier=0.1,
        starting_level=99,
        death_credit_penalty_pct=99,
        pvp_enabled=True,
        motd='  Line one\nline two  ',
        rcon_port=27099,
    ).clean()
    assert cfg.enemy_scaling_per_player == 2.0
    assert cfg.enemy_hp_multiplier == 0.25
    assert cfg.credit_multiplier == 10.0
    assert cfg.vendor_price_multiplier == 0.25
    assert cfg.starting_level == 50
    assert cfg.death_credit_penalty_pct == 50
    assert cfg.pvp_enabled is True
    assert cfg.motd == 'Line one line two'
    assert cfg.rcon_port == 27099

    # Presets + negative unknown preset
    hc = sbx_srv.apply_server_preset(sbx_srv.SandboxServerConfig(galaxy_mode='combined'), 'hardcore')
    assert hc.enemy_scaling_per_player == 0.35
    assert hc.enemy_hp_multiplier == 1.75
    assert hc.pvp_enabled is True
    assert hc.death_credit_penalty_pct == 10

    with pytest.raises(ValueError, match='Unknown server preset'):
        sbx_srv.apply_server_preset(cfg, 'nightmare-bogus')


def test_build_dedicated_args_uses_enemy_scaling_and_example_config_loads(tmp_path: Path):
    example_path = ROOT / 'tools' / 'vps' / 'server-config.example.json'
    raw = json.loads(example_path.read_text(encoding='utf-8'))
    cfg = sbx_srv.SandboxServerConfig(**raw).clean()
    assert cfg.single_port_mux is True
    assert cfg.rcon_port == 27099

    cfg.enemy_scaling_per_player = 0.65
    args = cluster_mod.build_dedicated_args(
        tmp_path / 'engine', tmp_path / 'k1', cfg, 31000, k1_dir=tmp_path / 'k1', k2_dir=tmp_path / 'k2'
    )
    idx = args.index('--coop-enemy-scaling')
    assert args[idx + 1] == '0.65'


def test_cluster_rcon_config_set_errors_jsonl_and_negative_rejections(tmp_path: Path):
    cfg = sbx_srv.SandboxServerConfig(galaxy_mode='combined', password='TopSecretPass99').clean()
    coord = cluster_mod.SandboxClusterCoordinator(ROOT, tmp_path / 'srv', cfg)

    res_cfg = coord.execute_rcon('config')
    assert res_cfg['ok'] is True
    assert res_cfg['data']['password_set'] is True
    assert 'password' not in res_cfg['data']
    assert 'TopSecretPass99' not in json.dumps(res_cfg)

    res_set = coord.execute_rcon('set enemy_hp_multiplier 2.5')
    assert res_set['ok'] is True
    assert coord.config.enemy_hp_multiplier == 2.5

    # Negative: locked keys must raise ValueError
    with pytest.raises(ValueError, match='locked or unknown'):
        coord.execute_rcon('set password hacked')
    with pytest.raises(ValueError, match='locked or unknown'):
        coord.execute_rcon('set rcon_port 9999')

    # Error persistence + scrubbing in errors.jsonl
    coord._record_error('manm26aa', 'unit_test', r'Failed opening C:\Users\Alice\secret.txt key=sk-or-v1-secret123456')
    err_res = coord.execute_rcon('errors 5')
    assert err_res['ok'] is True
    assert err_res['data']['count'] == 1
    logged = (tmp_path / 'srv' / 'errors.jsonl').read_text(encoding='utf-8')
    assert 'Alice' not in logged
    assert 'sk-or-v1-' not in logged
    assert '<USER>' in logged and '<REDACTED_KEY>' in logged


def test_dev_harness_dry_run_and_non_loopback_refusal():
    assert dev_harness.validate_rcon_url('http://127.0.0.1:27099/rcon') == 'http://127.0.0.1:27099/rcon'
    with pytest.raises(ValueError, match='non-loopback'):
        dev_harness.validate_rcon_url('http://203.0.113.10:27099/rcon')
    assert dev_harness.validate_rcon_url('http://203.0.113.10:27099/rcon', allow_remote=True) == 'http://203.0.113.10:27099/rcon'

    ok = subprocess.run(
        [sys.executable, str(ROOT / 'tools' / 'vps' / 'dev_harness.py'), '--dry-run'],
        capture_output=True, text=True, timeout=15,
    )
    assert ok.returncode == 0
    payload = json.loads(ok.stdout.strip().splitlines()[-1])
    assert payload['ok'] is True
    assert 'errors' in payload['commands']
    assert 'animsync' in payload['commands']

    bad = subprocess.run(
        [sys.executable, str(ROOT / 'tools' / 'vps' / 'dev_harness.py'), '--rcon-url', 'http://203.0.113.10:27099/rcon', '--dry-run'],
        capture_output=True, text=True, timeout=15,
    )
    assert bad.returncode != 0


def test_backup_remote_host_ps1_dry_run_and_4gb_ram_guard(tmp_path: Path):
    ps = _find_ps_shell()
    script = ROOT / 'tools' / 'vps' / 'backup_remote_host.ps1'

    ok = subprocess.run(
        [
            ps, '-NoProfile', '-NonInteractive', '-File', str(script),
            '-TargetHost', 'kotorhost@example.invalid',
            '-RemotePath', '/opt/discord-bots',
            '-LocalDest', str(tmp_path / 'backups'),
            '-DryRun',
        ],
        capture_output=True, text=True, timeout=20,
    )
    assert ok.returncode == 0, ok.stderr
    assert 'tar -czf - -C' in ok.stdout
    assert 'discord-bots' in ok.stdout

    # Negative: refuse backing up root '/'
    bad = subprocess.run(
        [
            ps, '-NoProfile', '-NonInteractive', '-File', str(script),
            '-TargetHost', 'kotorhost@example.invalid',
            '-RemotePath', '/',
            '-LocalDest', str(tmp_path / 'backups'),
            '-DryRun',
        ],
        capture_output=True, text=True, timeout=20,
    )
    assert bad.returncode != 0

    sh_bytes = (ROOT / 'tools' / 'vps' / 'setup_hetzner_ubuntu.sh').read_bytes()
    assert b'\r' not in sh_bytes
    sh_text = sh_bytes.decode('utf-8')
    assert 'MEM_TOTAL_MB' in sh_text
    assert 'JOBS=1' in sh_text
    svc_bytes = (ROOT / 'tools' / 'vps' / 'kotor-unscripted-mmo.service.template').read_bytes()
    assert b'\r' not in svc_bytes
    assert '--rcon-port __RCON_PORT__' in svc_bytes.decode('utf-8')
