"""Zero-Cheat Live Persistent Galaxy Playtester & `NoCheatClientProxy` Guard.

This harness strictly separates *player-action verification* from admin/console shortcuts:
  - Clients are wrapped in `NoCheatClientProxy`, which rejects any cheat/admin verb
    (`setvitals`, `kill`, `warp`, `additem`, `giveitem`, `givecredits`, `setlevel`,
    `addxp`, `setskill`, `addfeat`, `addspell`, `setalignment`, `coopsandbox`,
    `cooplegend`, `spawn`, `jump`, `tp`) and any `!` chat command (`coopsay !...`).
  - `click <oid> now` enforces live proximity (`<= max_interact_m` in `dumpstate 300`).
  - Movement uses real co-op client RPC `coopmove x y [0|1]` pathfinding with
    sub-60m leg waypoints (`kCoopMaxCommandRange`) and explicit stuck detection
    (`walk_to`), with zero host-side teleports or direct HP mutations.
  - All telemetry/screenshots default under `ROOT / 'local' / 'runs' / 'mmo_zero_cheat_playtest'`
    (overridable via `KOTOR_ARTIFACT_DIR`) and every check states the exact behavior run.
"""
from __future__ import annotations

from datetime import datetime, timezone
import json
import math
import os
from pathlib import Path
import re
import socket
import subprocess
import sys
import time

from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
if str(ROOT / 'tools') not in sys.path:
    sys.path.insert(0, str(ROOT / 'tools'))

from kotor_player2 import engine as eng_mod, games as games_mod, sandbox_cluster as sbx_clu, sandbox_server as sbx_srv  # noqa: E402
from kotor_player2.profile import ProfileStore  # noqa: E402
from sandbox_client import build_client_args  # noqa: E402

ARTIFACT_DIR = Path(
    os.environ.get('KOTOR_ARTIFACT_DIR')
    or (ROOT / 'local' / 'runs' / 'mmo_zero_cheat_playtest')
)

FORBIDDEN_CHEAT_VERBS = frozenset({
    'setvitals',
    'kill',
    'warp',
    'additem',
    'giveitem',
    'givecredits',
    'setlevel',
    'addxp',
    'setskill',
    'addfeat',
    'addspell',
    'setalignment',
    'coopsandbox',
    'cooplegend',
    'spawn',
    'jump',
    'tp',
    'restorevitals',
    'cheat',
    'god',
})

_ALLOWED_STATE_PREFIXES = (
    '',
    'dumpstate',
    'netstatus',
    'talkstate',
    'cooplevelupoptions',
    'coopresult',
)

_SAFE_GUI_TAG_RE = re.compile(r'^[A-Za-z0-9_]+$')
_SAFE_TGA_RE = re.compile(r'^[A-Za-z0-9_.-]+\.tga$')


class CheatViolationError(RuntimeError):
    """Raised when automated playtest code attempts a cheat, admin shortcut, or out-of-range click."""


def _leader_pos_from_dump(ds: dict | None) -> tuple[float, float, float] | None:
    if not isinstance(ds, dict):
        return None
    lpos = ds.get('leaderPos')
    if isinstance(lpos, (list, tuple)) and len(lpos) >= 2:
        try:
            z = float(lpos[2]) if len(lpos) >= 3 else 0.0
            return (float(lpos[0]), float(lpos[1]), z)
        except (TypeError, ValueError):
            pass
    lid = ds.get('leader')
    party = ds.get('party') or ()
    for member in party:
        if not isinstance(member, dict):
            continue
        if lid is None or member.get('id') == lid:
            pos = member.get('pos')
            if isinstance(pos, (list, tuple)) and len(pos) >= 2:
                try:
                    z = float(pos[2]) if len(pos) >= 3 else 0.0
                    return (float(pos[0]), float(pos[1]), z)
                except (TypeError, ValueError):
                    pass
    return None


def _leader_record_from_dump(ds: dict | None) -> dict | None:
    if not isinstance(ds, dict):
        return None
    lid = ds.get('leader')
    for member in ds.get('party') or ():
        if isinstance(member, dict) and (lid is None or member.get('id') == lid):
            return member
    return None


def _dist_2d(a: tuple[float, float] | list[float], b: tuple[float, float] | list[float]) -> float:
    return math.hypot(float(a[0]) - float(b[0]), float(a[1]) - float(b[1]))


def _find_nearby_obj(ds: dict | None, oid: int) -> dict | None:
    if not isinstance(ds, dict):
        return None
    for obj in ds.get('nearby') or ():
        if isinstance(obj, dict):
            try:
                if int(obj.get('id') or 0) == oid:
                    return obj
            except (TypeError, ValueError):
                continue
    return None


def _host_id_for_local(ds: dict | None, local_id: int) -> int | None:
    if not isinstance(ds, dict) or local_id <= 0:
        return None
    coop = ds.get('coop') if isinstance(ds.get('coop'), dict) else {}
    for entry in coop.get('objects') or ():
        if not isinstance(entry, dict):
            continue
        try:
            if int(entry.get('local') or 0) == int(local_id):
                hid = int(entry.get('id') or 0)
                return hid if hid > 0 else None
        except (TypeError, ValueError):
            continue
    return None


def _step_point(
    cur_pos: tuple[float, float, float] | list[float],
    target_xy: tuple[float, float],
    max_step_m: float,
) -> tuple[float, float]:
    tx, ty = float(target_xy[0]), float(target_xy[1])
    dist = _dist_2d(cur_pos, (tx, ty))
    if max_step_m > 0.0 and dist > max_step_m:
        ratio = max_step_m / dist
        return (
            float(cur_pos[0]) + (tx - float(cur_pos[0])) * ratio,
            float(cur_pos[1]) + (ty - float(cur_pos[1])) * ratio,
        )
    return (tx, ty)


class NoCheatClientProxy:
    """Enforces zero-cheat, proximity-checked player actions around an engine Channel."""

    def __init__(self, channel, *, max_interact_m: float = 5.5):
        self._ch = channel
        self.max_interact_m = float(max_interact_m)
        self.command_log: list[str] = []

    def state(self, what: str | None = None):
        if what is None:
            return self._ch.state()
        q = ' '.join(str(what).split()).strip()
        verb = q.split(' ', 1)[0].lower() if q else ''
        if verb not in _ALLOWED_STATE_PREFIXES:
            raise CheatViolationError(f'Forbidden state query outside player read-only set: {what!r}')
        return self._ch.state(what)

    def close(self) -> None:
        if hasattr(self._ch, 'close'):
            self._ch.close()

    def _validate_and_maybe_check_click(self, line: str) -> str:
        raw = ' '.join(str(line or '').split()).strip()
        if not raw:
            raise CheatViolationError('Empty command is disallowed.')
        parts = raw.split(' ')
        verb = parts[0].lower()

        if verb in FORBIDDEN_CHEAT_VERBS:
            raise CheatViolationError(f'Forbidden cheat/admin verb attempted: {raw!r}')

        if verb == 'coopsay':
            body = raw[len(parts[0]):].strip()
            if not body:
                raise CheatViolationError('Empty coopsay text is disallowed.')
            if body.startswith('!'):
                raise CheatViolationError(f'Slash/bang player command blocked by zero-cheat proxy: {raw!r}')
            return raw

        if verb == 'modmenu':
            if len(parts) == 2 and parts[1].lower() == 'state':
                return raw
            raise CheatViolationError(f'Only read-only `modmenu state` is allowed; got {raw!r}')

        if verb == 'coopmove':
            if '@' in raw:
                raise CheatViolationError(f'Host `@target` override disallowed on coopmove: {raw!r}')
            if len(parts) not in (3, 4):
                raise CheatViolationError(f'Invalid coopmove syntax: {raw!r}')
            try:
                mx = float(parts[1])
                my = float(parts[2])
            except ValueError as err:
                raise CheatViolationError(f'Non-numeric coopmove coordinates: {raw!r}') from err
            if not (math.isfinite(mx) and math.isfinite(my)):
                raise CheatViolationError(f'Non-finite coopmove coordinates: {raw!r}')
            if len(parts) == 4 and parts[3] not in ('0', '1'):
                raise CheatViolationError(f'Unexpected coopmove run flag (expected 0 or 1): {raw!r}')
            return raw

        if verb == 'click':
            if '@' in raw or len(parts) != 3 or parts[2].lower() != 'now':
                raise CheatViolationError(f'click must be `click <oid> now` without `@tag`: {raw!r}')
            try:
                oid = int(parts[1])
            except ValueError as err:
                raise CheatViolationError(f'Non-integer click target id: {raw!r}') from err
            if oid <= 0:
                raise CheatViolationError(f'Invalid click target id: {raw!r}')
            ds = self.state('dumpstate 300') or {}
            obj = _find_nearby_obj(ds, oid)
            if obj is None:
                raise CheatViolationError(f'click target {oid} is not in live nearby dumpstate 300')
            dist = None
            if obj.get('dist') is not None:
                try:
                    dist = float(obj['dist'])
                except (TypeError, ValueError):
                    dist = None
            if dist is None:
                lpos = _leader_pos_from_dump(ds)
                opos = obj.get('pos')
                if lpos is not None and isinstance(opos, (list, tuple)) and len(opos) >= 2:
                    dist = _dist_2d(lpos, opos)
            if dist is None or not math.isfinite(dist):
                raise CheatViolationError(f'Cannot verify proximity to click target {oid}')
            if dist > self.max_interact_m:
                raise CheatViolationError(
                    f'Out-of-range click blocked ({dist:.2f}m > {self.max_interact_m:.2f}m) on oid={oid}'
                )
            return raw

        if verb == 'guiclick':
            if len(parts) != 2 or not _SAFE_GUI_TAG_RE.match(parts[1]):
                raise CheatViolationError(f'Invalid guiclick control tag: {raw!r}')
            return raw

        if verb in ('closescreen', 'quit'):
            if len(parts) != 1:
                raise CheatViolationError(f'Unexpected args for {verb}: {raw!r}')
            return raw

        if verb == 'key':
            if len(parts) != 2 or not _SAFE_GUI_TAG_RE.match(parts[1]):
                raise CheatViolationError(f'Invalid key name: {raw!r}')
            return raw

        if verb == 'coopattack':
            if len(parts) != 2:
                raise CheatViolationError(f'Usage: coopattack <oid>: {raw!r}')
            try:
                oid = int(parts[1])
            except ValueError as err:
                raise CheatViolationError(f'Non-integer coopattack target: {raw!r}') from err
            if oid <= 0:
                raise CheatViolationError(f'Invalid coopattack target: {raw!r}')
            return raw

        if verb == 'cooplevelupchoose':
            if len(parts) != 2 or not parts[1]:
                raise CheatViolationError(f'Invalid cooplevelupchoose syntax: {raw!r}')
            return raw

        if verb in ('gfx', 'camera'):
            if len(parts) < 2:
                raise CheatViolationError(f'Missing arguments for {verb}: {raw!r}')
            return raw

        if verb == 'capture':
            if len(parts) != 2 or not _SAFE_TGA_RE.match(parts[1]) or '..' in parts[1]:
                raise CheatViolationError(f'capture requires a bare .tga filename: {raw!r}')
            return raw

        raise CheatViolationError(f'Command not on player-action allowlist: {raw!r}')

    def cmd(self, line: str):
        validated = self._validate_and_maybe_check_click(line)
        self.command_log.append(validated)
        return self._ch.cmd(validated)

    def walk_to(
        self,
        cluster,
        target_pos,
        *,
        arrival_m: float = 3.2,
        timeout_s: float = 25.0,
        stuck_window_s: float = 4.5,
        min_progress_m: float = 0.35,
        max_step_m: float = 40.0,
        pump_fn=None,
    ) -> dict:
        """Walk the real character toward `target_pos` using `coopmove x y 1` in <=60m legs, stopping if stuck."""
        tx, ty = float(target_pos[0]), float(target_pos[1])
        t0 = time.monotonic()
        ds0 = self.state('dumpstate') or {}
        start_pos = _leader_pos_from_dump(ds0)
        if start_pos is None:
            return dict(
                reached=False,
                stuck=True,
                reason='missing_leader_pos',
                final_dist=None,
                elapsed_s=0.0,
                samples=0,
                start_pos=None,
                end_pos=None,
            )
        start_dist = _dist_2d(start_pos, (tx, ty))
        if start_dist <= arrival_m:
            return dict(
                reached=True,
                stuck=False,
                reason='already_in_range',
                final_dist=round(start_dist, 3),
                elapsed_s=0.0,
                samples=1,
                start_pos=list(start_pos),
                end_pos=list(start_pos),
            )

        sx, sy = _step_point(start_pos, (tx, ty), max_step_m)
        self.cmd(f'coopmove {sx:.2f} {sy:.2f} 1')
        window_start_t = t0
        window_start_pos = start_pos
        last_move_issue_t = t0
        samples = 1
        cur_pos = start_pos
        cur_dist = start_dist

        while (time.monotonic() - t0) < timeout_s:
            if callable(pump_fn):
                pump_fn(0.25)
            else:
                if cluster is not None:
                    cluster.step_all()
                time.sleep(0.25)

            ds = self.state('dumpstate') or {}
            if ds.get('paused'):
                try:
                    self.cmd('key Space')
                except RuntimeError:
                    pass
            pos = _leader_pos_from_dump(ds)
            if pos is None:
                continue
            cur_pos = pos
            cur_dist = _dist_2d(cur_pos, (tx, ty))
            samples += 1
            if cur_dist <= arrival_m:
                return dict(
                    reached=True,
                    stuck=False,
                    reason='arrived',
                    final_dist=round(cur_dist, 3),
                    elapsed_s=round(time.monotonic() - t0, 3),
                    samples=samples,
                    start_pos=list(start_pos),
                    end_pos=list(cur_pos),
                )

            now_t = time.monotonic()
            moved_window = _dist_2d(cur_pos, window_start_pos)
            if moved_window >= min_progress_m:
                window_start_t = now_t
                window_start_pos = cur_pos
            elif (now_t - window_start_t) >= stuck_window_s:
                return dict(
                    reached=False,
                    stuck=True,
                    reason=f'moved_{moved_window:.2f}m_in_{now_t - window_start_t:.1f}s',
                    final_dist=round(cur_dist, 3),
                    elapsed_s=round(now_t - t0, 3),
                    samples=samples,
                    start_pos=list(start_pos),
                    end_pos=list(cur_pos),
                )

            if (now_t - last_move_issue_t) >= 2.2:
                sx, sy = _step_point(cur_pos, (tx, ty), max_step_m)
                try:
                    self.cmd(f'coopmove {sx:.2f} {sy:.2f} 1')
                except RuntimeError:
                    pass
                last_move_issue_t = now_t

        return dict(
            reached=cur_dist <= arrival_m,
            stuck=(cur_dist > arrival_m),
            reason='timeout',
            final_dist=round(cur_dist, 3),
            elapsed_s=round(time.monotonic() - t0, 3),
            samples=samples,
            start_pos=list(start_pos),
            end_pos=list(cur_pos),
        )


def _try_channel(port: int):
    try:
        return eng_mod.Channel(port)
    except (OSError, RuntimeError):
        return None


def _ephemeral_udp_port() -> int:
    port = eng_mod.available_port(socket.SOCK_DGRAM)
    while 27000 <= port <= 27045:
        port = eng_mod.available_port(socket.SOCK_DGRAM)
    return port


def _spawn_player_client(
    cdir: Path,
    game_dir: Path,
    name: str,
    address: str,
    log_path: Path,
    *,
    class_name: str,
    gender: str,
    cluster,
    procs: list,
    log_files: list,
    channels: list,
    pump_fn,
    run_dir: Path,
    galaxy_mode: str = 'k1',
    k1_dir: Path | None = None,
    k2_dir: Path | None = None,
    reuse_existing_guest: bool = False,
) -> tuple[subprocess.Popen, NoCheatClientProxy]:
    eset = eng_mod.engine_set(ROOT)
    eng_mod.copy_runtime(eset['join'], cdir)
    for attempt in range(1, 3):
        cport = eng_mod.available_port(socket.SOCK_STREAM)
        cmd = build_client_args(
            cdir / 'engine.exe',
            game_dir,
            name,
            address,
            visible=False,
            control_port=cport,
            resolution='1280x720',
            display_mode='windowed',
            galaxy_mode=galaxy_mode,
            k1_dir=k1_dir,
            k2_dir=k2_dir,
        )
        clog = Path(f'{log_path}_a{attempt}.log').open('ab')
        log_files.append(clog)
        proc = subprocess.Popen(
            cmd,
            cwd=str(cdir),
            stdout=clog,
            stderr=subprocess.STDOUT,
            env=dict(os.environ, REONE_COOP_LOOPBACK='1'),
            creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0),
        )
        procs.append(proc)
        deadline = time.monotonic() + 50.0
        raw_ch = None
        while time.monotonic() < deadline:
            pump_fn(0.20)
            if proc.poll() is not None:
                break
            raw_ch = _try_channel(cport)
            if raw_ch is not None:
                break
        if raw_ch is None:
            if proc.poll() is None:
                proc.terminate()
            continue
        channels.append(raw_ch)
        proxy = NoCheatClientProxy(raw_ch)

        join_deadline = time.monotonic() + 35.0
        while time.monotonic() < join_deadline:
            pump_fn(0.20)
            st = proxy.state() or {}
            if st.get('state') == 'joined':
                break
        if not reuse_existing_guest and not ((proxy.state() or {}).get('guest') or {}).get('sent'):
            prof = ProfileStore(run_dir / f'profile_{name}.json')
            prio = list(prof.snapshot()['build']['skill_priority'])
            prof.configure({
                'name': name,
                'build': {'class_name': class_name, 'gender': gender, 'skill_priority': prio},
            })
            eng_mod.create_guest(raw_ch, prof.snapshot())
        return proc, proxy
    raise RuntimeError(f'Client {name} failed to start and connect cleanly')


def _wait_player_loaded(proxy: NoCheatClientProxy, expected_mod: str, pump_fn, *, timeout_s: float = 75.0) -> tuple[dict, dict]:
    deadline = time.monotonic() + timeout_s
    last_st, last_ds = {}, {}
    while time.monotonic() < deadline:
        pump_fn(0.20)
        try:
            st = proxy.state() or {}
            ds = proxy.state('dumpstate') or {}
        except RuntimeError:
            continue
        last_st, last_ds = st, ds
        if st.get('state') == 'rejected' or st.get('progress') == 'failed':
            raise RuntimeError(f'Client rejected or failed while loading {expected_mod}: {st}')
        mod = str(ds.get('module') or '').strip().lower()
        slot = st.get('slot') or {}
        screen = str(ds.get('screen') or '')
        if (
            mod == str(expected_mod).lower()
            and st.get('state') == 'joined'
            and st.get('loaded')
            and (st.get('sheet') or {}).get('valid')
            and slot.get('status') == 'guest'
            and int(slot.get('id') or 0) > 0
            and screen in ('in_game', 'in_game_menu')
        ):
            return st, ds
    raise TimeoutError(f'Client never loaded {expected_mod}: last_st={last_st}, last_ds_screen={last_ds.get("screen")}')


def _capture_png(proxy: NoCheatClientProxy, cli_dir: Path, name: str, out_png: Path) -> dict:
    tga_name = f'{name}.tga'
    tga_path = cli_dir / tga_name
    if tga_path.exists():
        tga_path.unlink()
    try:
        proxy.cmd('gfx preset enhanced')
        proxy.cmd('gfx vkrt 0')
    except RuntimeError:
        pass
    proxy.cmd(f'capture {tga_name}')
    eng_mod.wait_for(lambda: tga_path.is_file() and tga_path.stat().st_size > 10000, lambda ok: ok, timeout=15)
    with Image.open(tga_path) as im:
        rgb = im.convert('RGB')
        w, h = rgb.size
        samples = list(rgb.getdata())[::max(1, (w * h) // 4000)]
        mr = round(sum(p[0] for p in samples) / max(1, len(samples)), 1)
        mg = round(sum(p[1] for p in samples) / max(1, len(samples)), 1)
        mb = round(sum(p[2] for p in samples) / max(1, len(samples)), 1)
        out_png.parent.mkdir(parents=True, exist_ok=True)
        rgb.save(out_png, format='PNG')
    return dict(file=out_png.name, width=w, height=h, bytes=out_png.stat().st_size, mean_rgb=[mr, mg, mb])


def _read_modmenu_state(proxy: NoCheatClientProxy) -> dict:
    try:
        res = proxy.cmd('modmenu state')
        raw = ''.join(res.get('output', ()))
        return json.loads(raw) if raw else {}
    except Exception:
        return {}


def _clear_onboarding_menus(proxy: NoCheatClientProxy, cdir: Path, shot_dir: Path, pump_fn, *, prefix: str) -> dict:
    """Inspect any arrival ModMenu screens and click through them using `guiclick` only."""
    menus_seen: list[dict] = []
    first_shot = None
    deadline = time.monotonic() + 20.0
    while time.monotonic() < deadline:
        pump_fn(0.40)
        ds = proxy.state('dumpstate') or {}
        if ds.get('paused'):
            try:
                proxy.cmd('key Space')
            except RuntimeError:
                pass
        scr = str(ds.get('screen') or '')
        if scr == 'in_game':
            return dict(reached_in_game=True, menus_seen=menus_seen, first_shot=first_shot)
        if scr == 'in_game_menu':
            mm = _read_modmenu_state(proxy)
            if mm.get('open'):
                menus_seen.append(dict(
                    active=mm.get('active'),
                    open=mm.get('open'),
                    opens=mm.get('opens'),
                    version=mm.get('version'),
                ))
                if first_shot is None:
                    first_shot = _capture_png(proxy, cdir, f'{prefix}_menu', shot_dir / f'{prefix}_arrival_menu.png')
                proxy.cmd('guiclick BTN_BACK')
            else:
                proxy.cmd('guiclick BTN_EXIT')
    final_ds = proxy.state('dumpstate') or {}
    return dict(
        reached_in_game=(final_ds.get('screen') == 'in_game'),
        final_screen=final_ds.get('screen'),
        menus_seen=menus_seen,
        first_shot=first_shot,
    )


def _shutdown_processes(procs: list, channels: list, log_files: list, cluster) -> int:
    for ch in channels:
        try:
            ch.cmd('quit')
        except Exception:
            pass
        try:
            ch.close()
        except Exception:
            pass
    deadline = time.monotonic() + 4.0
    for p in procs:
        if p.poll() is None:
            rem = max(0.1, deadline - time.monotonic())
            try:
                p.wait(timeout=rem)
            except Exception:
                p.terminate()
    for p in procs:
        if p.poll() is None:
            try:
                p.kill()
                p.wait(timeout=2.0)
            except Exception:
                pass
    if cluster is not None:
        try:
            cluster.shutdown()
        except Exception:
            pass
    for lf in log_files:
        try:
            lf.close()
        except Exception:
            pass
    return sum(1 for p in procs if p.poll() is None)


def _summarize_step_latencies(latencies_ms: list[float]) -> dict:
    if not latencies_ms:
        return dict(count=0, mean_ms=0.0, p95_ms=0.0, max_ms=0.0, stalls_over_100ms=0)
    ordered = sorted(latencies_ms)
    idx95 = min(len(ordered) - 1, int(round(0.95 * (len(ordered) - 1))))
    return dict(
        count=len(ordered),
        mean_ms=round(sum(ordered) / len(ordered), 2),
        p95_ms=round(ordered[idx95], 2),
        max_ms=round(ordered[-1], 2),
        stalls_over_100ms=sum(1 for x in ordered if x > 100.0),
    )


_LOG_ERR_RE = re.compile(r'(?i)(traceback \(most recent call last\)|\[err\]|\berr\s+\[|fatal:)')


def _scan_logs_for_errors(run_dir: Path) -> list[str]:
    hits: list[str] = []
    for log_p in sorted(run_dir.rglob('*.log')):
        text = log_p.read_text(encoding='utf-8', errors='ignore')
        for idx, line in enumerate(text.splitlines(), 1):
            if _LOG_ERR_RE.search(line):
                rel = log_p.relative_to(run_dir).as_posix()
                hits.append(f'{rel}:{idx}: {line[:180]}')
    return hits[:40]


def run_zero_cheat_playtest(out_dir: Path | None = None) -> dict:
    """Execute real client/server gameplay walkthroughs without cheats or console shortcuts."""
    os.environ['REONE_COOP_LOOPBACK'] = '1'
    out = Path(out_dir) if out_dir is not None else ARTIFACT_DIR
    out.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    run = ROOT / 'local' / 'player2-engine-runs' / f'{stamp}-zero-cheat-playtest'
    run.mkdir(parents=True, exist_ok=True)

    checks: list[dict] = []
    shots: dict[str, dict] = {}
    step_latencies_ms: list[float] = []
    orphans_total = 0

    def check(name: str, passed: bool, detail=None) -> bool:
        ok = bool(passed)
        checks.append(dict(name=name, passed=ok, detail=detail))
        print(f"[{'PASS' if ok else 'FAIL'}] {name}: {json.dumps(detail, ensure_ascii=False)[:320]}", flush=True)
        return ok

    def make_pump(cl_ref):
        def _pump(step_s: float = 0.25):
            if cl_ref[0] is not None:
                t0 = time.monotonic()
                cl_ref[0].step_all()
                step_latencies_ms.append((time.monotonic() - t0) * 1000.0)
            time.sleep(step_s)
        return _pump

    # ------------------------------------------------------------------
    # PHASE A: Taris Hub Arrival -> Onboarding Menu -> Walk & Interact ->
    #          Organic Ebon Hawk Boarding -> Disconnect & Rejoin
    # ------------------------------------------------------------------
    cluster_ref = [None]
    pump_a = make_pump(cluster_ref)
    procs_a: list[subprocess.Popen] = []
    logs_a: list = []
    chans_a: list[eng_mod.Channel] = []

    try:
        hub_dir = run / 'phase_a_hub'
        (hub_dir / 'cluster-state').mkdir(parents=True, exist_ok=True)
        galaxy_mode = games_mod.default_mmo_galaxy_mode(ROOT)
        k1_path, k1_ok = games_mod.copied_game_dir(ROOT, 'k1')
        k1_dir = k1_path if k1_ok else (ROOT / 'test-install')
        k2_path, k2_ok = games_mod.copied_game_dir(ROOT, 'k2')
        k2_dir = k2_path if (k2_ok or games_mod.is_valid_k2_install(k2_path)) else None

        udp_a = _ephemeral_udp_port()
        cfg_a = sbx_srv.SandboxServerConfig(
            server_name='Zero-Cheat Hub Playtest',
            port=udp_a,
            max_players=8,
            galaxy_mode=galaxy_mode,
            zone_id='tar_m02aa',
            bot_count=0,
            enforce_raid_level_gate=True,
            shard_port_span=12,
            single_port_mux=False,
        ).clean()
        cluster_a = sbx_clu.SandboxClusterCoordinator(
            ROOT,
            hub_dir / 'cluster-state',
            cfg_a,
            seed=101,
            loopback_only=True,
            isolated_runtime=True,
            game_dir=k1_dir,
            k2_game_dir=k2_dir,
            keep_store_open=True,
        )
        cluster_ref[0] = cluster_a
        cluster_a.boot_gateway()
        addr_a = f'127.0.0.1:{udp_a}'

        proc_bot_a, bot_a = _spawn_player_client(
            hub_dir / 'c_a', k1_dir, 'PlayBotA', addr_a, hub_dir / 'PlayBotA',
            class_name='soldier', gender='male', cluster=cluster_a, procs=procs_a,
            log_files=logs_a, channels=chans_a, pump_fn=pump_a, run_dir=hub_dir,
            galaxy_mode=galaxy_mode, k1_dir=k1_dir, k2_dir=k2_dir,
        )
        proc_bot_b, bot_b = _spawn_player_client(
            hub_dir / 'c_b', k1_dir, 'PlayBotB', addr_a, hub_dir / 'PlayBotB',
            class_name='scout', gender='female', cluster=cluster_a, procs=procs_a,
            log_files=logs_a, channels=chans_a, pump_fn=pump_a, run_dir=hub_dir,
            galaxy_mode=galaxy_mode, k1_dir=k1_dir, k2_dir=k2_dir,
        )

        st_a, ds_a = _wait_player_loaded(bot_a, 'tar_m02aa', pump_a)
        _wait_player_loaded(bot_b, 'tar_m02aa', pump_a)
        for _ in range(10):
            pump_a(0.30)

        shots['01_taris_arrival'] = _capture_png(bot_a, hub_dir / 'c_a', 'shot_01_taris_arrival', out / '01_taris_arrival.png')
        onb_a = _clear_onboarding_menus(bot_a, hub_dir / 'c_a', out, pump_a, prefix='02_a')
        onb_b = _clear_onboarding_menus(bot_b, hub_dir / 'c_b', out, pump_a, prefix='02_b')
        if onb_a.get('first_shot'):
            shots['02_arrival_menu'] = onb_a['first_shot']
        check(
            'Act 1: Two new players connected to Taris Hub and clicked through arrival menus cleanly without cheats',
            onb_a.get('reached_in_game') and onb_b.get('reached_in_game'),
            dict(
                a_menus=onb_a.get('menus_seen'),
                b_menus=onb_b.get('menus_seen'),
                a_shot=shots.get('01_taris_arrival'),
            ),
        )

        # Act 2: Inspect nearby MMO stations from client dumpstate 300, physically walk to them, and click
        ds300 = bot_a.state('dumpstate 300') or {}
        nearby = [o for o in (ds300.get('nearby') or ()) if isinstance(o, dict)]
        station_tags = ('mmo_workbench', 'mmo_vendor', 'mmo_bank', 'mmo_quest_broker', 'mmo_ebon_board')
        found_stations = []
        for tag in station_tags:
            match = next((o for o in nearby if tag in str(o.get('tag') or '').lower()), None)
            if match is not None:
                found_stations.append(match)
        found_stations.sort(key=lambda o: float(o.get('dist') or 999.0))

        walk_results = []
        station_menu_ok = False
        station_menu_detail = {}
        for st_obj in found_stations[:2]:
            wres = bot_a.walk_to(cluster_a, st_obj['pos'], arrival_m=3.5, timeout_s=28.0, pump_fn=pump_a)
            walk_results.append(dict(tag=st_obj.get('tag'), oid=st_obj.get('id'), **wres))
            if wres.get('reached') and not station_menu_ok:
                bot_a.cmd(f"click {int(st_obj['id'])} now")
                m_deadline = time.monotonic() + 8.0
                while time.monotonic() < m_deadline:
                    pump_a(0.30)
                    cds = bot_a.state('dumpstate') or {}
                    if cds.get('screen') == 'in_game_menu':
                        mm = _read_modmenu_state(bot_a)
                        if not mm.get('open'):
                            continue
                        shots['03_station_menu'] = _capture_png(bot_a, hub_dir / 'c_a', 'shot_03_station_menu', out / '03_station_menu.png')
                        bot_a.cmd('guiclick BTN_BACK')
                        pump_a(0.45)
                        after_ds = bot_a.state('dumpstate') or {}
                        after_mm = _read_modmenu_state(bot_a)
                        dumped_to_options = (after_ds.get('screen') == 'in_game_menu' and not after_mm.get('open'))
                        if dumped_to_options:
                            bot_a.cmd('guiclick BTN_EXIT')
                            pump_a(0.45)
                        final_ds = bot_a.state('dumpstate') or {}
                        final_mm = _read_modmenu_state(bot_a)
                        station_menu_ok = (final_ds.get('screen') == 'in_game' and not final_mm.get('open'))
                        station_menu_detail = dict(
                            station=st_obj.get('tag'),
                            active=mm.get('active'),
                            open=mm.get('open'),
                            opens=mm.get('opens'),
                            version=mm.get('version'),
                            dumped_to_options_on_back=dumped_to_options,
                            returned_to_game=station_menu_ok,
                        )
                        break

        check(
            'Act 2: PlayBotA walked to live hub stations via coopmove without getting stuck and opened/backed out of real click menu',
            bool(walk_results) and all(w.get('reached') and not w.get('stuck') for w in walk_results) and station_menu_ok,
            dict(found_tags=[o.get('tag') for o in found_stations], walks=walk_results, menu=station_menu_detail),
        )

        # Act 3: Organic Ebon Hawk boarding by walking to mmo_ebon_board and clicking row 0
        ds_cur = bot_a.state('dumpstate 300') or {}
        board_obj = next(
            (o for o in (ds_cur.get('nearby') or ()) if 'mmo_ebon_board' in str(o.get('tag') or '').lower()),
            None,
        )
        ebon_ok = False
        ebon_detail: dict = dict(board_visible=board_obj is not None)
        if board_obj is not None:
            w_board = bot_a.walk_to(cluster_a, board_obj['pos'], arrival_m=3.5, timeout_s=30.0, pump_fn=pump_a)
            ebon_detail['walk'] = w_board
            if w_board.get('reached'):
                bot_a.cmd(f"click {int(board_obj['id'])} now")
                menu_opened = False
                mm_board: dict = {}
                md = time.monotonic() + 10.0
                while time.monotonic() < md:
                    pump_a(0.25)
                    if (bot_a.state('dumpstate') or {}).get('screen') == 'in_game_menu':
                        mm_board = _read_modmenu_state(bot_a)
                        if mm_board.get('open'):
                            menu_opened = True
                            break
                ebon_detail['menu_opened'] = menu_opened
                if menu_opened:
                    shots['03b_ebon_menu'] = _capture_png(bot_a, hub_dir / 'c_a', 'shot_03b_ebon_menu', out / '03b_ebon_menu.png')
                    ebon_detail['menu_state'] = {
                        k: mm_board.get(k) for k in ('active', 'open', 'opens', 'version')
                    }
                    bot_a.cmd('guiclick BTN_GAMEPLAY')
                    try:
                        _st_e, ds_e = _wait_player_loaded(bot_a, 'ebo_m12aa', pump_a, timeout_s=75.0)
                        shots['04_ebon_hawk'] = _capture_png(bot_a, hub_dir / 'c_a', 'shot_04_ebon_hawk', out / '04_ebon_hawk.png')
                        ebon_ok = (str(ds_e.get('module') or '').lower() == 'ebo_m12aa')
                        ebon_detail['arrived_module'] = ds_e.get('module')
                    except (TimeoutError, RuntimeError) as err:
                        ebon_detail['transfer_error'] = str(err)
        check(
            'Act 3: PlayBotA walked to Ebon Hawk Terminal, clicked row 0 via guiclick, and boarded ebo_m12aa without !travel',
            ebon_ok,
            ebon_detail,
        )

        # Act 4: Real disconnect via `quit` and clean reconnect
        bot_a.cmd('quit')
        bot_a.close()
        wait_exit = time.monotonic() + 8.0
        while proc_bot_a.poll() is None and time.monotonic() < wait_exit:
            pump_a(0.20)
        exited_clean = proc_bot_a.poll() is not None
        if not exited_clean:
            proc_bot_a.terminate()

        _proc_a2, bot_a2 = _spawn_player_client(
            hub_dir / 'c_a', k1_dir, 'PlayBotA', addr_a, hub_dir / 'PlayBotA_rejoin',
            class_name='soldier', gender='male', cluster=cluster_a, procs=procs_a,
            log_files=logs_a, channels=chans_a, pump_fn=pump_a, run_dir=hub_dir,
            galaxy_mode=galaxy_mode, k1_dir=k1_dir, k2_dir=k2_dir,
            reuse_existing_guest=True,
        )
        expected_rejoin_mod = 'ebo_m12aa' if ebon_ok else 'tar_m02aa'
        rejoin_ok = False
        rejoin_detail: dict = dict(exited_clean=exited_clean, expected_mod=expected_rejoin_mod)
        try:
            _st_r, ds_r = _wait_player_loaded(bot_a2, expected_rejoin_mod, pump_a, timeout_s=45.0)
            shots['05_rejoined'] = _capture_png(bot_a2, hub_dir / 'c_a', 'shot_05_rejoined', out / '05_rejoined.png')
            gw_clients = ((cluster_a.shards[expected_rejoin_mod]['host'].state('netstatus') or {}).get('clients') or ()) if expected_rejoin_mod in cluster_a.shards else ()
            names_seen = [str((c.get('guest') or {}).get('name') or c.get('name') or '') for c in gw_clients]
            rejoin_ok = (str(ds_r.get('module') or '').lower() == expected_rejoin_mod) and names_seen.count('PlayBotA') <= 1
            rejoin_detail['module'] = ds_r.get('module')
            rejoin_detail['shard_clients'] = names_seen
        except TimeoutError as err:
            rejoin_detail['error'] = str(err)
        check(
            'Act 4: PlayBotA disconnected via quit and rejoined live shard cleanly without duplicate sessions',
            exited_clean and rejoin_ok,
            rejoin_detail,
        )
    finally:
        orphans_total += _shutdown_processes(procs_a, chans_a, logs_a, cluster_ref[0])

    # ------------------------------------------------------------------
    # PHASE B: Frontier Combat Without `setvitals` or `kill` (`tar_m03aa`)
    # ------------------------------------------------------------------
    cluster_ref_b = [None]
    pump_b = make_pump(cluster_ref_b)
    procs_b: list[subprocess.Popen] = []
    logs_b: list = []
    chans_b: list[eng_mod.Channel] = []

    try:
        front_dir = run / 'phase_b_frontier'
        (front_dir / 'cluster-state').mkdir(parents=True, exist_ok=True)
        udp_b = _ephemeral_udp_port()
        cfg_b = sbx_srv.SandboxServerConfig(
            server_name='Zero-Cheat Frontier Playtest',
            port=udp_b,
            max_players=8,
            galaxy_mode=galaxy_mode,
            zone_id='tar_m03aa',
            bot_count=0,
            enforce_raid_level_gate=True,
            shard_port_span=12,
            single_port_mux=False,
        ).clean()
        cluster_b = sbx_clu.SandboxClusterCoordinator(
            ROOT,
            front_dir / 'cluster-state',
            cfg_b,
            seed=202,
            loopback_only=True,
            isolated_runtime=True,
            game_dir=k1_dir,
            k2_game_dir=k2_dir,
            keep_store_open=True,
        )
        cluster_ref_b[0] = cluster_b
        cluster_b.boot_gateway()
        addr_b = f'127.0.0.1:{udp_b}'

        _pfa, fbot_a = _spawn_player_client(
            front_dir / 'c_a', k1_dir, 'FrontBotA', addr_b, front_dir / 'FrontBotA',
            class_name='soldier', gender='male', cluster=cluster_b, procs=procs_b,
            log_files=logs_b, channels=chans_b, pump_fn=pump_b, run_dir=front_dir,
            galaxy_mode=galaxy_mode, k1_dir=k1_dir, k2_dir=k2_dir,
        )
        _pfb, fbot_b = _spawn_player_client(
            front_dir / 'c_b', k1_dir, 'FrontBotB', addr_b, front_dir / 'FrontBotB',
            class_name='scout', gender='female', cluster=cluster_b, procs=procs_b,
            log_files=logs_b, channels=chans_b, pump_fn=pump_b, run_dir=front_dir,
            galaxy_mode=galaxy_mode, k1_dir=k1_dir, k2_dir=k2_dir,
        )
        _wait_player_loaded(fbot_a, 'tar_m03aa', pump_b)
        _wait_player_loaded(fbot_b, 'tar_m03aa', pump_b)
        _clear_onboarding_menus(fbot_a, front_dir / 'c_a', out, pump_b, prefix='06_fa')
        _clear_onboarding_menus(fbot_b, front_dir / 'c_b', out, pump_b, prefix='06_fb')

        ds_f = fbot_a.state('dumpstate 300') or {}
        hostiles = [
            o for o in (ds_f.get('nearby') or ())
            if isinstance(o, dict) and o.get('type') == 'creature' and o.get('hostile') and not o.get('dead')
        ]
        hostiles.sort(key=lambda o: float(o.get('dist') or 999.0))

        combat_ok = False
        combat_detail: dict = dict(hostiles_found=len(hostiles))
        if hostiles:
            tgt = hostiles[0]
            tgt_id = int(tgt['id'])
            tgt_hp_pre = int(tgt.get('hp') or 0)
            w_fa = fbot_a.walk_to(cluster_b, tgt['pos'], arrival_m=4.5, timeout_s=45.0, pump_fn=pump_b)
            w_fb = fbot_b.walk_to(cluster_b, tgt['pos'], arrival_m=5.0, timeout_s=45.0, pump_fn=pump_b)
            combat_detail['walks'] = dict(a=w_fa, b=w_fb, target_tag=tgt.get('tag'), target_hp_pre=tgt_hp_pre)

            if not (w_fa.get('reached') or w_fb.get('reached')):
                shots['06_frontier_combat'] = _capture_png(
                    fbot_a, front_dir / 'c_a', 'shot_06_frontier_combat', out / '06_frontier_combat.png',
                )
            else:
                pre_a = _leader_record_from_dump(fbot_a.state('dumpstate')) or {}
                pre_b = _leader_record_from_dump(fbot_b.state('dumpstate')) or {}
                hp_a_pre = int(pre_a.get('hp') or 0)
                hp_b_pre = int(pre_b.get('hp') or 0)
                ds_now_a = fbot_a.state('dumpstate 300') or {}
                ds_now_b = fbot_b.state('dumpstate 300') or {}
                host_id_a = _host_id_for_local(ds_now_a, tgt_id)
                tgt_b_obj = next(
                    (o for o in (ds_now_b.get('nearby') or ())
                     if isinstance(o, dict) and str(o.get('tag') or '') == str(tgt.get('tag') or '') and not o.get('dead')),
                    None,
                )
                tgt_b_local = int(tgt_b_obj['id']) if tgt_b_obj is not None else 0
                host_id_b = _host_id_for_local(ds_now_b, tgt_b_local) if tgt_b_local else host_id_a
                combat_detail['target_host_id'] = host_id_a or host_id_b
                attack_errors: list[str] = []
                for label, bot_i, hid, lid in (
                    ('a', fbot_a, host_id_a, tgt_id),
                    ('b', fbot_b, host_id_b, tgt_b_local),
                ):
                    try:
                        if hid:
                            bot_i.cmd(f'coopattack {int(hid)}')
                        elif lid:
                            bot_i.cmd(f'click {int(lid)} now')
                    except (RuntimeError, CheatViolationError) as err:
                        attack_errors.append(f'{label}: {err}')
                if attack_errors:
                    combat_detail['attack_errors'] = attack_errors

                paused_seen = False
                shot_taken = False
                t_end = time.monotonic() + 14.0
                tgt_min_hp = tgt_hp_pre
                tgt_dead = False
                while time.monotonic() < t_end:
                    pump_b(0.30)
                    ds_tick = fbot_a.state('dumpstate 300') or {}
                    if ds_tick.get('paused'):
                        paused_seen = True
                    cur_tgt = _find_nearby_obj(ds_tick, tgt_id)
                    if cur_tgt is not None:
                        tgt_min_hp = min(tgt_min_hp, int(cur_tgt.get('hp') or 0))
                        if cur_tgt.get('dead'):
                            tgt_dead = True
                    if not shot_taken and time.monotonic() >= (t_end - 9.0):
                        shots['06_frontier_combat'] = _capture_png(
                            fbot_a, front_dir / 'c_a', 'shot_06_frontier_combat', out / '06_frontier_combat.png',
                        )
                        shot_taken = True
                    if tgt_dead:
                        break
                if not shot_taken:
                    shots['06_frontier_combat'] = _capture_png(
                        fbot_a, front_dir / 'c_a', 'shot_06_frontier_combat', out / '06_frontier_combat.png',
                    )
                post_a = _leader_record_from_dump(fbot_a.state('dumpstate')) or {}
                post_b = _leader_record_from_dump(fbot_b.state('dumpstate')) or {}
                hp_a_post = int(post_a.get('hp') or 0)
                hp_b_post = int(post_b.get('hp') or 0)
                hp_changed = (tgt_min_hp < tgt_hp_pre) or tgt_dead or (hp_a_post != hp_a_pre) or (hp_b_post != hp_b_pre)
                combat_ok = (not paused_seen) and hp_changed
                combat_detail.update(
                    paused_seen=paused_seen,
                    target_hp_post=tgt_min_hp,
                    target_dead=tgt_dead,
                    bot_a_hp=(hp_a_pre, hp_a_post),
                    bot_b_hp=(hp_b_pre, hp_b_post),
                )
        check(
            'Act 5: Two Lv1 bots walked into Lower City hostile range and exchanged unpaused real-time combat hits (zero setvitals/kill)',
            combat_ok,
            combat_detail,
        )
    finally:
        orphans_total += _shutdown_processes(procs_b, chans_b, logs_b, cluster_ref_b[0])

    log_errors = _scan_logs_for_errors(run)
    check(
        'Act 6: Zero orphan processes spawned by run and zero Traceback/[ERR]/FATAL lines in server/client logs',
        orphans_total == 0 and not log_errors,
        dict(orphans=orphans_total, log_error_count=len(log_errors), sample_errors=log_errors[:10]),
    )

    lat_summary = _summarize_step_latencies(step_latencies_ms)
    report = dict(
        date=datetime.now(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ'),
        harness='mmo_zero_cheat_playtest',
        passed=all(c['passed'] for c in checks),
        checks_passed=sum(1 for c in checks if c['passed']),
        checks_total=len(checks),
        step_all_latency_ms=lat_summary,
        shots=shots,
        checks=checks,
    )
    report_path = out / 'report.json'
    report_path.write_text(json.dumps(report, indent=2), encoding='utf-8')
    print(f"[REPORT] {report['checks_passed']}/{report['checks_total']} passed | step_all p95={lat_summary['p95_ms']}ms max={lat_summary['max_ms']}ms -> {report_path}")
    return report


def main() -> int:
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8', errors='replace')
    rep = run_zero_cheat_playtest()
    return 0 if rep['passed'] else 1


if __name__ == '__main__':
    sys.exit(main())
