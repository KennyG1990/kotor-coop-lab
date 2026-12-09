"""Launcher-side join-code validation, redacted rejoin-seat inspection, and engine CLI builders.

Parity reference:
- `engine/src/libs/net/joincode.cpp` (`normalizeJoinCode`, `displayJoinCode`, `parseServiceAddress`)
- `engine/tools/coopserver/joincode.py` (`ALPHABET`, `LENGTH`, `normalize`, `display`)
- `engine/src/libs/game/coopsession.cpp` (`coop_rejoin.json` serialization)
"""
from __future__ import annotations

import json
from pathlib import Path
import socket
import time

from . import engine as engine_mod
from . import games as games_mod
from . import sandbox as sandbox_mod

ALPHABET = '23456789ABCDEFGHJKMNPQRSTUVWXYZ'  # 31 chars (excludes 0, 1, O, I, L)
LOOKALIKE_CHARS = frozenset('01OIL')
LENGTH = 8
DEFAULT_COOP_SERVER_PORT = 27200
DEFAULT_COOP_UDP_PORT = 27015
DEFAULT_BUILTIN_TURN_PORT = 27210
COOP_MODES = ('free', 'story')
_MAX_REJOIN_STORE_BYTES = 256 * 1024


class JoinCodeValidationError(ValueError):
    """Input validation error tagged with the failing form field name."""

    def __init__(self, message: str, *, field: str = 'join_code'):
        super().__init__(message)
        self.field = str(field or 'join_code')


def normalize_join_code(raw: str) -> str | None:
    """Return canonical 8-char uppercase code or None if invalid (mirrors net::normalizeJoinCode)."""
    if not isinstance(raw, str) or len(raw) > 16:
        return None
    s = raw.strip().upper()
    if s.count('-') > 1:
        return None
    s = s.replace('-', '')
    if len(s) != LENGTH or any(ch not in ALPHABET for ch in s):
        return None
    return s


def display_join_code(code: str) -> str:
    """Format canonical 8-char join code as XXXX-XXXX."""
    clean = str(code or '').strip().upper()
    if len(clean) != LENGTH:
        return clean
    return f'{clean[:4]}-{clean[4:]}'


def validate_join_code(raw: str) -> tuple[str, str]:
    """Validate and normalize a join code into `(canonical_8, display_XXXX_XXXX)` or raise JoinCodeValidationError."""
    if not isinstance(raw, str) or not raw.strip():
        raise JoinCodeValidationError(
            'Enter an 8-character join code (format XXXX-XXXX, e.g. K7QM-4TXR).',
            field='join_code',
        )
    if len(raw) > 16:
        raise JoinCodeValidationError(
            'Join code is too long (expected format XXXX-XXXX, 8 characters).',
            field='join_code',
        )
    trimmed = raw.strip().upper()
    if trimmed.count('-') > 1:
        raise JoinCodeValidationError(
            'Join code can include at most one hyphen (format XXXX-XXXX).',
            field='join_code',
        )
    compact = trimmed.replace('-', '')
    bad_lookalikes = sorted({ch for ch in compact if ch in LOOKALIKE_CHARS})
    if bad_lookalikes:
        raise JoinCodeValidationError(
            f"Invalid character(s) {', '.join(bad_lookalikes)}: 0, O, 1, I, L are never used in join codes (look-alike protection).",
            field='join_code',
        )
    if len(compact) != LENGTH or any(ch not in ALPHABET for ch in compact):
        raise JoinCodeValidationError(
            'Invalid join code. Enter 8 characters (XXXX-XXXX) using digits 2-9 and letters A-Z (excluding 0, 1, O, I, L).',
            field='join_code',
        )
    return compact, display_join_code(compact)


def validate_coop_server(raw: str) -> tuple[str, str, int]:
    """Validate `--coop-server` `host[:port]` (mirrors net::parseServiceAddress) and block flag injection."""
    if not isinstance(raw, str):
        raise JoinCodeValidationError(
            'Enter a Co-Op Server address (host or host:port, default port 27200), or enable Built-In Local Relay.',
            field='coop_server',
        )
    text = raw.strip()
    if not text:
        raise JoinCodeValidationError(
            'Enter a Co-Op Server address (host or host:port, default port 27200), or enable Built-In Local Relay.',
            field='coop_server',
        )
    for prefix in ('kc://', 'tcp://'):
        if text.lower().startswith(prefix) and len(text) > len(prefix):
            text = text[len(prefix):]
            break
    while text.endswith('/'):
        text = text[:-1]
    if not text or len(text) > 253 or any(ch.isspace() or ord(ch) < 32 for ch in text):
        raise JoinCodeValidationError(
            'Co-Op Server address must be host or host:port without spaces or control characters.',
            field='coop_server',
        )

    port = DEFAULT_COOP_SERVER_PORT
    host_name = text
    if text.startswith('['):
        end_br = text.find(']')
        if end_br <= 1:
            raise JoinCodeValidationError(
                'Co-Op Server IPv6 address must use valid [addr] or [addr]:port syntax.',
                field='coop_server',
            )
        host_name = text[1:end_br]
        rest = text[end_br + 1:]
        if rest:
            if not rest.startswith(':'):
                raise JoinCodeValidationError(
                    'Co-Op Server address has unexpected characters after ].',
                    field='coop_server',
                )
            digits = rest[1:]
            if not digits or len(digits) > 5 or not digits.isdigit():
                raise JoinCodeValidationError(
                    'Co-Op Server port must be a number between 1 and 65535.',
                    field='coop_server',
                )
            port = int(digits)
            if port < 1 or port > 65535:
                raise JoinCodeValidationError(
                    'Co-Op Server port must be between 1 and 65535.',
                    field='coop_server',
                )
    else:
        colon = text.rfind(':')
        if colon != -1:
            digits = text[colon + 1:]
            if not digits or len(digits) > 5 or not digits.isdigit():
                raise JoinCodeValidationError(
                    'Co-Op Server must be host or host:port with a numeric port (1-65535).',
                    field='coop_server',
                )
            port = int(digits)
            if port < 1 or port > 65535:
                raise JoinCodeValidationError(
                    'Co-Op Server port must be between 1 and 65535.',
                    field='coop_server',
                )
            host_name = text[:colon]
            if not host_name or '[' in host_name or ']' in host_name:
                raise JoinCodeValidationError(
                    'Co-Op Server host name is invalid.',
                    field='coop_server',
                )

    if not host_name or host_name.startswith('-'):
        raise JoinCodeValidationError(
            'Co-Op Server host name is invalid and cannot start with a hyphen.',
            field='coop_server',
        )
    if not all(ch.isalnum() or ch in '.-:' for ch in host_name) or not any(ch.isalnum() for ch in host_name):
        raise JoinCodeValidationError(
            'Co-Op Server host contains unsupported characters.',
            field='coop_server',
        )
    formatted_host = f'[{host_name}]' if ':' in host_name else host_name
    return f'{formatted_host}:{port}', host_name, port


def validate_coop_mode(raw: str) -> tuple[str, int]:
    """Validate `--coop-mode` ('free' -> 7 guests / 8p, 'story' -> 2 guests / 3p)."""
    mode = str(raw or 'free').strip().lower()
    if mode not in COOP_MODES:
        raise JoinCodeValidationError(
            f"Co-Op mode must be 'free' (up to 8 players) or 'story' (up to 3 players), got {raw!r}.",
            field='coop_mode',
        )
    return mode, (7 if mode == 'free' else 2)


def validate_host_port(raw) -> int:
    """Validate host UDP bind port (`1..65535`)."""
    if isinstance(raw, bool):
        raise JoinCodeValidationError('Host UDP port must be between 1 and 65535.', field='host_port')
    try:
        port = int(DEFAULT_COOP_UDP_PORT if raw in (None, '') else raw)
    except (TypeError, ValueError) as exc:
        raise JoinCodeValidationError('Host UDP port must be a valid integer (1-65535).', field='host_port') from exc
    if port < 1 or port > 65535:
        raise JoinCodeValidationError('Host UDP port must be between 1 and 65535.', field='host_port')
    return port


def redact_session_key(session_key: str) -> tuple[str, str]:
    """Redact `sessionKey` (`code:XXXXXXXX` or `addr:host:port`) so codes/hosts never leak."""
    raw = str(session_key or '').strip()
    if raw.startswith('code:'):
        suffix = raw[5:].strip()
        clean = normalize_join_code(suffix) or suffix.replace('-', '').upper()
        prefix = clean[:2] if len(clean) >= 2 else (clean[:1] if clean else '')
        return 'code', f'code:{prefix}******'
    if raw.startswith('addr:'):
        addr = raw[5:].strip()
        if ':' in addr:
            maybe_port = addr.rsplit(':', 1)[1]
            if maybe_port.isdigit():
                return 'addr', f'addr:***:{maybe_port}'
        return 'addr', 'addr:***'
    return 'other', 'session:******'


def _candidate_rejoin_files(root: Path, extra_dirs=()) -> list[Path]:
    root = Path(root)
    candidates: list[Path] = []
    scan_roots = [
        root / 'local' / 'coop-join',
        root / 'local' / 'coop-host',
        root / 'play' / 'fork' / 'join',
        root / 'local' / 'sandbox-client',
    ]
    for extra in extra_dirs or ():
        if extra:
            scan_roots.append(Path(extra))

    for base in scan_roots:
        if base.is_symlink() or not base.exists():
            continue
        if base.is_file():
            if base.name == 'coop_rejoin.json':
                candidates.append(base)
            continue
        if not base.is_dir():
            continue
        direct = base / 'coop_rejoin.json'
        if direct.exists():
            candidates.append(direct)
        try:
            for child in sorted(base.iterdir()):
                if child.is_dir() and not child.is_symlink():
                    nested = child / 'coop_rejoin.json'
                    if nested.exists():
                        candidates.append(nested)
        except OSError:
            continue

    seen: set[Path] = set()
    unique: list[Path] = []
    for path in candidates:
        try:
            resolved = path.resolve()
        except OSError:
            continue
        if resolved not in seen:
            seen.add(resolved)
            unique.append(resolved)
    return unique


def inspect_rejoin_stores(root: Path, *, now: int | None = None, extra_dirs=()) -> dict:
    """Inspect local `coop_rejoin.json` stores safely without ever returning raw `token` or full join codes."""
    now_ts = int(time.time()) if now is None else int(now)
    active_entries: list[dict] = []
    seen_keys: set[tuple[str, str, int]] = set()
    expired_count = 0

    for store_file in _candidate_rejoin_files(root, extra_dirs=extra_dirs):
        try:
            if store_file.is_symlink() or not store_file.is_file():
                continue
            if store_file.stat().st_size > _MAX_REJOIN_STORE_BYTES:
                continue
            raw_obj = json.loads(store_file.read_text(encoding='utf-8'))
        except (OSError, ValueError):
            continue
        if not isinstance(raw_obj, dict):
            continue

        for raw_key, entry in raw_obj.items():
            if not isinstance(raw_key, str) or not isinstance(entry, dict):
                continue
            tok = entry.get('token')
            expires = entry.get('expires')
            if not isinstance(tok, str) or not tok.strip():
                continue
            if isinstance(expires, bool) or not isinstance(expires, (int, float)):
                continue
            exp_ts = int(expires)
            if exp_ts <= now_ts:
                expired_count += 1
                continue
            if '|' in raw_key:
                sess_key, player_raw = raw_key.rsplit('|', 1)
            else:
                sess_key, player_raw = raw_key, 'Player'
            kind, sess_hint = redact_session_key(sess_key)
            player_name = sandbox_mod.sanitize_player_name(player_raw or 'Player')
            dedup = (sess_hint, player_name, exp_ts)
            if dedup in seen_keys:
                continue
            seen_keys.add(dedup)
            active_entries.append({
                'kind': kind,
                'session_hint': sess_hint,
                'player_name': player_name,
                'expires_at': exp_ts,
                'expires_in_sec': max(0, exp_ts - now_ts),
                'token_present': True,
                'token_redacted': 'REDACTED',
            })

    active_entries.sort(key=lambda item: item['expires_at'], reverse=True)
    active_count = len(active_entries)
    available = active_count > 0
    if available:
        summary = f'Seat token ready for {active_count} recent session(s) — auto-reconnect preserved in local store (token redacted).'
    elif expired_count > 0:
        summary = f'Saved seat token(s) expired ({expired_count}); joining creates a fresh seat token.'
    else:
        summary = 'No saved seat token yet — joining with a code automatically stores a local reconnect seat.'
    return {
        'available': available,
        'active_count': active_count,
        'expired_count': expired_count,
        'entries': active_entries,
        'summary': summary,
    }


def _sanitize_password(raw: str) -> str:
    pw = str(raw or '').strip()
    if any(ord(ch) < 32 for ch in pw):
        raise JoinCodeValidationError('Room password contains invalid control characters.', field='password')
    if len(pw) > 128:
        raise JoinCodeValidationError('Room password is too long (max 128 characters).', field='password')
    return pw


def build_coop_host_args(
    exe_path,
    game_dir,
    player_name: str,
    coop_server: str,
    *,
    host_port: int = DEFAULT_COOP_UDP_PORT,
    coop_mode: str = 'free',
    relay_only: bool = False,
    password: str = '',
    control_port: int = 0,
    ask_join: bool = True,
    visible: bool = True,
    enhanced: bool = True,
    k2_dir=None,
) -> list[str]:
    """Build deterministic `engine.exe` CLI arguments for hosting via `--coop-server` join code."""
    mode, _ = validate_coop_mode(coop_mode)
    clean_srv, _, _ = validate_coop_server(coop_server)
    port = validate_host_port(host_port)
    clean_name = sandbox_mod.sanitize_player_name(player_name or 'Host')
    clean_pw = _sanitize_password(password)
    use_k2 = bool(k2_dir and games_mod.is_valid_k2_install(k2_dir))
    hud_profile = 'k2' if use_k2 else 'k1'
    args = [
        str(exe_path),
        '--game', str(game_dir),
        '--hud', hud_profile,
        '--coop-mode', mode,
        '--coop-name', clean_name,
        '--host', str(port),
        '--coop-server', clean_srv,
        '--coop-ask-join', '1' if ask_join else '0',
        '--run-unfocused', '1',
        '--enhanced', '1' if enhanced else '0',
        '--headless', '0' if visible else '1',
        '--logsev', '2',
    ]
    if enhanced:
        args += ['--anisofilter', '4']
    if use_k2:
        args += ['--k2game', str(k2_dir), '--k2merge', '1']
    if relay_only:
        args.append('--coop-relay-only')
    if clean_pw:
        args += ['--coop-password', clean_pw]
    if int(control_port or 0) > 0:
        args += ['--control-port', str(int(control_port))]
    if visible:
        args += engine_mod.window_arguments()
    else:
        args += ['--musicvol', '0', '--voicevol', '0', '--soundvol', '0', '--movievol', '0']
    return args


def build_coop_join_args(
    exe_path,
    game_dir,
    player_name: str,
    join_code: str,
    coop_server: str,
    *,
    coop_mode: str = 'free',
    relay_only: bool = False,
    password: str = '',
    control_port: int = 0,
    visible: bool = True,
    enhanced: bool = True,
    k2_dir=None,
) -> list[str]:
    """Build deterministic `engine.exe` CLI arguments for joining via `--join XXXX-XXXX --coop-server`."""
    _, display_code = validate_join_code(join_code)
    mode, _ = validate_coop_mode(coop_mode)
    clean_srv, _, _ = validate_coop_server(coop_server)
    clean_name = sandbox_mod.sanitize_player_name(player_name or 'Wanderer')
    clean_pw = _sanitize_password(password)
    use_k2 = bool(k2_dir and games_mod.is_valid_k2_install(k2_dir))
    hud_profile = 'k2' if use_k2 else 'k1'
    args = [
        str(exe_path),
        '--game', str(game_dir),
        '--hud', hud_profile,
        '--coop-mode', mode,
        '--coop-name', clean_name,
        '--join', display_code,
        '--coop-server', clean_srv,
        '--run-unfocused', '1',
        '--enhanced', '1' if enhanced else '0',
        '--headless', '0' if visible else '1',
        '--logsev', '2',
    ]
    if enhanced:
        args += ['--anisofilter', '4']
    if use_k2:
        args += ['--k2game', str(k2_dir), '--k2merge', '1']
    if relay_only:
        args.append('--coop-relay-only')
    if clean_pw:
        args += ['--coop-password', clean_pw]
    if int(control_port or 0) > 0:
        args += ['--control-port', str(int(control_port))]
    if visible:
        args += engine_mod.window_arguments()
    else:
        args += ['--musicvol', '0', '--voicevol', '0', '--soundvol', '0', '--movievol', '0']
    return args


def probe_coopserver_ping(host: str, port: int, timeout: float = 1.0) -> bool:
    """Return True when a TCP `coopserver.py` instance replies to `{"op":"ping"}` with `pong`."""
    try:
        with socket.create_connection((str(host), int(port)), timeout=timeout) as sock:
            sock.settimeout(timeout)
            sock.sendall(b'{"op":"ping"}\n')
            buf = b''
            while b'\n' not in buf and len(buf) < 4096:
                chunk = sock.recv(1024)
                if not chunk:
                    break
                buf += chunk
            line = buf.split(b'\n', 1)[0].decode('utf-8', 'replace').strip()
            if not line:
                return False
            parsed = json.loads(line)
            return isinstance(parsed, dict) and parsed.get('op') == 'pong'
    except (OSError, ValueError):
        return False
