"""HTTP backend & state machine for the unified KotOR: Unscripted Setup + Verifier + Daily Launcher.

Serves `launcher_ui.html`, the 16-slide convention hype deck (`/slides/*`), and JSON endpoints on `127.0.0.1:<port>` for:
- Multi-game profile catalog (`k1` active, `k2` Coming Soon)
- Source KotOR auto-detection, native Windows folder picker, and background SHA-256 game-data copying
- Deterministic 5-point post-install & pre-launch AI/voice readiness verification (including live LLM smoke ping)
- Guided OpenRouter encrypted key-locker setup, Player2 one-click launch, and live Companion TTS voice test
- Desktop shortcut creation and launching `tools/companion.py --play`
"""
from datetime import date
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import threading
import time
from urllib.parse import parse_qs, urlparse
import webbrowser

from . import backend
from . import budget as mod_budget
from . import epilogue
from . import games
from . import hype_deck
from . import install
from . import openrouter_catalog
from . import openrouter_setup
from . import preflight
from . import retire
from . import settings as mod_settings
from .locker import Locker, LockerError
from .profile import ProfileStore

UI_HTML_PATH = Path(__file__).resolve().parent / 'launcher_ui.html'


def find_app_browser():
    """Find Microsoft Edge or Chrome on Windows to open a clean chromeless `--app=` desktop window."""
    candidates = []
    for env_key in ('ProgramFiles(x86)', 'ProgramFiles', 'LOCALAPPDATA'):
        base = os.environ.get(env_key)
        if not base:
            continue
        candidates += [
            Path(base) / 'Microsoft' / 'Edge' / 'Application' / 'msedge.exe',
            Path(base) / 'Google' / 'Chrome' / 'Application' / 'chrome.exe',
        ]
    for path in candidates:
        if path.is_file():
            return path
    return None


def open_launcher_window(url):
    """Open `url` in a native-feeling chromeless desktop `--app` window (falling back to default browser)."""
    browser = find_app_browser()
    if browser is not None:
        profile_dir = Path(os.environ.get('LOCALAPPDATA', Path.home())) / 'KotOR-Unscripted-Launcher-UI'
        args = [
            str(browser),
            f'--app={url}',
            '--window-size=1240,820',
            f'--user-data-dir={profile_dir}',
            '--no-first-run',
            '--disable-extensions',
        ]
        flags = getattr(subprocess, 'CREATE_NO_WINDOW', 0)
        try:
            return subprocess.Popen(args, close_fds=True, creationflags=flags)
        except OSError:
            pass
    webbrowser.open(url)
    return None


def pick_folder_dialog(initial_dir='', title='Select your Star Wars: Knights of the Old Republic folder'):
    """Open a native Windows folder picker dialog via STA PowerShell (zero external dependencies)."""
    if os.name != 'nt':
        return None
    safe_title = title.replace("'", "''")
    safe_init = str(initial_dir or '').replace("'", "''")
    script = (
        "Add-Type -AssemblyName System.Windows.Forms; "
        "[System.Windows.Forms.Application]::EnableVisualStyles(); "
        "$dlg = New-Object System.Windows.Forms.FolderBrowserDialog; "
        f"$dlg.Description = '{safe_title}'; "
        "$dlg.ShowNewFolderButton = $false; "
        "$dlg.AutoUpgradeEnabled = $true; "
        f"if ('{safe_init}' -and (Test-Path -LiteralPath '{safe_init}')) {{ $dlg.SelectedPath = '{safe_init}' }}; "
        "$top = New-Object System.Windows.Forms.Form; $top.TopMost = $true; "
        "if ($dlg.ShowDialog($top) -eq [System.Windows.Forms.DialogResult]::OK) { "
        "[Console]::OutputEncoding = [System.Text.Encoding]::UTF8; Write-Output $dlg.SelectedPath }"
    )
    flags = getattr(subprocess, 'CREATE_NO_WINDOW', 0)
    try:
        completed = subprocess.run(
            ['powershell', '-NoProfile', '-Sta', '-Command', script],
            capture_output=True, text=True, encoding='utf-8', timeout=180, creationflags=flags,
        )
        chosen = (completed.stdout or '').strip()
        return chosen or None
    except (OSError, subprocess.SubprocessError):
        return None


def create_desktop_shortcut(root):
    """Create a `KotOR Unscripted.lnk` shortcut on the user's Desktop pointing to the installed launcher."""
    if os.name != 'nt':
        return False, 'Desktop shortcuts are only supported on Windows.'
    root = Path(root).resolve()
    exe_target = root / 'KotOR Unscripted.exe'
    cmd_target = root / 'Play KotOR Unscripted.cmd'
    if exe_target.is_file():
        target = exe_target
        args = ''
    elif cmd_target.is_file():
        target = cmd_target
        args = ''
    else:
        py = root / 'python' / 'python.exe'
        target = py if py.is_file() else Path(sys.executable)
        args = f'"{root / "tools" / "launcher.py"}"'

    desktop = Path(os.environ.get('USERPROFILE', str(Path.home()))) / 'Desktop'
    if not desktop.is_dir():
        return False, f'Desktop folder not found at {desktop}.'
    lnk_path = desktop / 'KotOR Unscripted.lnk'
    ico_path = root / 'kotor_player2' / 'media' / 'unscripted.ico'

    ps = (
        "$ws = New-Object -ComObject WScript.Shell; "
        f"$s = $ws.CreateShortcut('{str(lnk_path).replace(chr(39), chr(39)*2)}'); "
        f"$s.TargetPath = '{str(target).replace(chr(39), chr(39)*2)}'; "
        f"$s.WorkingDirectory = '{str(root).replace(chr(39), chr(39)*2)}'; "
        + (f"$s.Arguments = '{args.replace(chr(39), chr(39)*2)}'; " if args else '')
        + (f"$s.IconLocation = '{str(ico_path).replace(chr(39), chr(39)*2)},0'; " if ico_path.is_file() else '')
        + "$s.Description = 'Launch KotOR: Unscripted Setup & Companion'; $s.Save()"
    )
    flags = getattr(subprocess, 'CREATE_NO_WINDOW', 0)
    try:
        subprocess.run(['powershell', '-NoProfile', '-Command', ps], check=True, timeout=15, creationflags=flags)
        return True, f'Shortcut created on Desktop ({lnk_path.name}).'
    except (OSError, subprocess.SubprocessError) as error:
        return False, f'Could not create shortcut: {error}'


class LauncherState:
    """Thread-safe state controller for the Launcher HTTP server."""

    def __init__(self, root, *, client_factory=None, balance_fn=None, voice_client_factory=None,
                 folder_picker=pick_folder_dialog):
        self.root = Path(root).resolve()
        self._lock = threading.Lock()
        self._client_factory = client_factory
        self._balance_fn = balance_fn
        self._voice_client_factory = voice_client_factory
        self._folder_picker = folder_picker
        self.selected_game = 'k1'
        self.copy_job = dict(
            state='idle',          # idle | running | done | error
            phase='',
            files_done=0,
            files_total=0,
            bytes_done=0,
            bytes_total=0,
            current_file='',
            mb_per_sec=0.0,
            source='',
            destination='',
            error='',
            logs=[],
        )
        self.last_preflight = None
        self.game_proc = None
        self.companion_panel_url = ''

    def _preflight_kwargs(self, *, deep_ai=False, game_id=None):
        kw = dict(game_id=game_id or self.selected_game, deep_ai=deep_ai)
        if self._client_factory is not None:
            kw['client_factory'] = self._client_factory
        if self._balance_fn is not None:
            kw['balance_fn'] = self._balance_fn
        if self._voice_client_factory is not None:
            kw['voice_client_factory'] = self._voice_client_factory
        return kw

    def refresh_preflight(self, *, deep_ai=False, game_id=None):
        report = preflight.run_preflight(self.root, **self._preflight_kwargs(deep_ai=deep_ai, game_id=game_id))
        with self._lock:
            self.last_preflight = report
        return report

    def _read_companion_panel_url(self):
        srv = self.root / 'local' / 'player2' / 'server.json'
        if not srv.is_file():
            return ''
        try:
            data = json.loads(srv.read_text(encoding='utf-8'))
            return str(data.get('url') or '')
        except (OSError, ValueError):
            return ''

    def gallery_entries(self):
        """Return active + archived companion chronicles for the Launcher Chronicles modal & HTML exporter."""
        folder = self.root / 'local' / 'player2'
        out = []
        active_file = folder / 'companion.json'
        if active_file.is_file() and not active_file.is_symlink():
            try:
                prof = json.loads(active_file.read_text(encoding='utf-8'))
                if isinstance(prof, dict) and prof.get('sheet'):
                    entry = retire.build_gallery_entry(prof)
                    entry['is_active'] = True
                    entry['parted_at'] = dict(place='Active Campaign', module='')
                    out.append(entry)
            except (OSError, ValueError):
                pass
        for past in reversed(retire.load_gallery(folder)):
            item = dict(past)
            item['is_active'] = False
            out.append(item)
        return out

    def render_chronicle_card(self, index=0):
        entries = self.gallery_entries()
        if not entries:
            raise ValueError('No companion chronicles recorded yet — step into a campaign first!')
        idx = max(0, min(len(entries) - 1, int(index or 0)))
        entry = entries[idx]
        slug = ''.join(ch if ch.isalnum() else '-' for ch in str(entry.get('name') or 'companion').lower()).strip('-') or 'companion'
        return epilogue.render_chronicle_card_html(entry), f'{slug}-chronicle.html'

    def _budget_status(self, chosen):
        """Read today's local joule budget file without triggering network calls."""
        daily_now = float(chosen.get('joules_per_day') or mod_budget.DAILY_JOULES)
        share_now = float(chosen.get('background_share') if chosen.get('background_share') is not None else mod_budget.DAY_BACKGROUND_SHARE)
        spent_now = 0.0
        day_path = self.root / 'local' / 'player2' / 'joules-today.json'
        try:
            day = json.loads(day_path.read_text(encoding='utf-8'))
            if isinstance(day, dict) and day.get('date') == date.today().isoformat():
                calls_spent = float(day.get('calls') or 0) * mod_budget.CALL_JOULES
                fallen = 0.0
                start = day.get('start')
                with self._lock:
                    pf = self.last_preflight
                bal = (pf or {}).get('player2_balance')
                if isinstance(start, (int, float)) and isinstance(bal, (int, float)):
                    fallen = max(0.0, float(start) - float(bal))
                spent_now = round(max(fallen, calls_spent), 1)
        except (OSError, ValueError, TypeError):
            spent_now = 0.0
        exhausted = bool(daily_now and spent_now >= daily_now)
        paused_bg = bool(daily_now and (share_now <= 0 or spent_now >= daily_now * share_now))
        note = ''
        if exhausted:
            note = f"Today's daily budget ({daily_now:g} joules) is used up; companions stay quiet until tomorrow."
        elif paused_bg and share_now <= 0:
            note = 'Background lore is turned off (0% background share); direct chat still works.'
        elif paused_bg:
            note = (
                f'Background lore is paused for today ({spent_now:g} of {daily_now:g} joules spent — '
                f'past the {share_now:.0%} soft cap; direct chat still works).'
            )
        return dict(
            provider=backend.provider(self.root),
            spent_today=spent_now,
            daily=daily_now,
            background_share=share_now,
            background_paused=paused_bg,
            daily_exhausted=exhausted,
            note=note,
        )

    def get_mod_settings(self):
        """Return schema + current global (`settings.json`) and companion (`profile.json`) settings."""
        store = mod_settings.GlobalSettings(self.root)
        chosen = store.snapshot()
        prof_path = self.root / 'local' / 'player2' / 'profile.json'
        prof = ProfileStore(prof_path).snapshot() if prof_path.is_file() else {}
        return dict(
            schema=mod_settings.ui_schema(),
            global_settings=chosen,
            companion=mod_settings.companion_snapshot(prof),
            companion_name=(prof.get('name') or 'Companion'),
            has_companion=bool(prof.get('sheet')),
            budget_status=self._budget_status(chosen),
        )

    def update_mod_settings(self, payload):
        """Validate and persist global + per-companion settings atomically."""
        if not isinstance(payload, dict):
            raise ValueError('Settings request must be a JSON object.')
        store = mod_settings.GlobalSettings(self.root)
        prof_path = self.root / 'local' / 'player2' / 'profile.json'
        prof_path.parent.mkdir(parents=True, exist_ok=True)
        prof_store = ProfileStore(prof_path)
        if payload.get('reset') is True:
            store.reset()
            prof_store.configure(dict(mod_settings.COMPANION_DEFAULTS))
            return dict(
                ok=True,
                message='Restored all mod and companion settings to their defaults.',
                mod_settings=self.get_mod_settings(),
            )
        g_changes = payload.get('global_settings') if 'global_settings' in payload else {}
        c_changes = payload.get('companion') if 'companion' in payload else {}
        if not isinstance(g_changes, dict) or not isinstance(c_changes, dict):
            raise ValueError('Both global_settings and companion must be JSON objects.')
        for key, value in g_changes.items():
            if key not in mod_settings.DEFAULTS:
                raise ValueError(f'Unknown global mod setting: {key!r}.')
            if not any(mod_settings._same_choice(value, opt_val) for opt_val, _ in mod_settings.choices(key)):
                raise ValueError(f'{mod_settings.title(key)} cannot be {value!r}.')
        for key, value in c_changes.items():
            if key not in mod_settings.COMPANION_DEFAULTS:
                raise ValueError(f'Unknown companion setting: {key!r}.')
            if not mod_settings.valid_companion_value(key, value):
                raise ValueError(f'{mod_settings.companion_title(key)} cannot be {value!r}.')
        for key, value in g_changes.items():
            store.set(key, value)
        if c_changes:
            prof_store.configure(c_changes)
        return dict(
            ok=True,
            message='Mod & Companion settings saved.',
            mod_settings=self.get_mod_settings(),
        )

    def snapshot(self):
        with self._lock:
            pf = self.last_preflight
            copy_snap = dict(self.copy_job, logs=list(self.copy_job['logs'][-12:]))
            proc = self.game_proc
            running = proc is not None and proc.poll() is None
            selected = self.selected_game
        if pf is None:
            pf = self.refresh_preflight(deep_ai=False, game_id=selected)
        use_or, or_model, or_key = openrouter_setup.chosen(self.root)
        layers, efforts, usd_cap = backend.openrouter_layers_and_efforts(self.root)
        spend = openrouter_catalog.spend_summary(self.root)
        free_gb = round(shutil.disk_usage(self.root).free / (1024 ** 3), 1)
        panel_url = self._read_companion_panel_url() if running else ''
        return dict(
            root=str(self.root),
            selected_game=selected,
            free_gb=free_gb,
            games=games.catalog_snapshot(self.root),
            slides=hype_deck.slides_payload('/slides/'),
            preflight=pf,
            copy_job=copy_snap,
            ai_config=dict(
                provider=backend.provider(self.root),
                use_openrouter=use_or,
                openrouter_model=or_model or openrouter_setup.MODELS[0][0],
                openrouter_model_explicit=or_model,
                openrouter_key_hint=or_key,
                models=[dict(id=m[0], note=m[1], price=m[2]) for m in openrouter_setup.MODELS],
                layers=layers,
                efforts=efforts,
                layer_defs=list(openrouter_catalog.LAYERS),
                usd_hour_cap=usd_cap,
                spend=spend,
                models_status=openrouter_catalog.models_status_text(),
                keys_url=openrouter_setup.KEYS_PAGE,
                player2_url=preflight.PLAYER2_URL,
            ),
            game_running=running,
            companion_panel_url=panel_url,
            chronicles_count=len(self.gallery_entries()),
            mod_settings=self.get_mod_settings(),
        )

    def inspect_source_folder(self, folder, game_id='k1'):
        raw = str(folder or '').strip().strip('"')
        if not raw:
            return dict(valid=False, path='', reason='Select or paste your KotOR installation folder.')
        path = Path(raw)
        reason = games.check_game_source(game_id, path)
        free_bytes = shutil.disk_usage(self.root).free
        needed_gb = games.profile_for(game_id)['estimated_gb'] + games.profile_for(game_id)['headroom_gb']
        return dict(
            valid=(reason is None),
            path=str(path),
            reason=reason or 'Valid Knights of the Old Republic installation ready to copy (read-only).',
            free_gb=round(free_bytes / (1024 ** 3), 1),
            needed_gb=round(needed_gb, 1),
        )

    def start_copy(self, source_folder, *, game_id='k1', repair=False):
        spec = games.profile_for(game_id)
        if not spec['enabled']:
            raise ValueError(f'{spec["short_title"]} support is Coming Soon.')
        src = Path(str(source_folder or '').strip().strip('"'))
        reason = games.check_game_source(game_id, src)
        if reason:
            raise ValueError(reason)
        dest = self.root / spec['install_subdir']
        with self._lock:
            if self.copy_job['state'] == 'running':
                return dict(started=False, message='Game data copy is already in progress.')
            if dest.exists() and not repair and games.check_game_source(game_id, dest) is None:
                return dict(started=False, already_copied=True, message='Game data is already copied and verified.')
            self.copy_job = dict(
                state='running',
                phase='starting',
                files_done=0,
                files_total=0,
                bytes_done=0,
                bytes_total=0,
                current_file='',
                mb_per_sec=0.0,
                source=str(src),
                destination=str(dest),
                error='',
                logs=[f'Preparing isolated game copy from {src}...'],
            )

        def worker():
            try:
                if dest.exists() and (repair or games.check_game_source(game_id, dest) is not None):
                    # Preserve any player saves inside test-install/saves before repairing game data!
                    saved_backup = None
                    saves_dir = dest / 'saves'
                    if saves_dir.is_dir() and any(saves_dir.iterdir()):
                        saved_backup = self.root / 'local' / 'saves-repair-backup'
                        if saved_backup.exists():
                            shutil.rmtree(saved_backup)
                        shutil.copytree(saves_dir, saved_backup)
                    shutil.rmtree(dest)
                else:
                    saved_backup = None

                def log_line(msg):
                    with self._lock:
                        self.copy_job['logs'].append(str(msg))

                def on_prog(ev):
                    elapsed = max(0.001, float(ev.get('elapsed') or 0.001))
                    mb_s = (float(ev.get('bytes_done') or 0) / (1024 ** 2)) / elapsed
                    with self._lock:
                        self.copy_job.update(
                            phase=ev.get('phase', 'copying'),
                            files_done=int(ev.get('files_done') or 0),
                            files_total=int(ev.get('files_total') or 0),
                            bytes_done=int(ev.get('bytes_done') or 0),
                            bytes_total=int(ev.get('bytes_total') or 0),
                            current_file=str(ev.get('current_file') or ''),
                            mb_per_sec=round(mb_s, 1),
                        )

                install.copy_game(src, dest, progress=log_line, on_progress=on_prog)
                if saved_backup and saved_backup.is_dir():
                    target_saves = dest / 'saves'
                    target_saves.mkdir(exist_ok=True)
                    for item in saved_backup.iterdir():
                        shutil.move(str(item), str(target_saves / item.name))
                    shutil.rmtree(saved_backup, ignore_errors=True)
                with self._lock:
                    self.copy_job['phase'] = 'verifying'
                    self.copy_job['logs'].append('Running 5-point post-install & AI verification...')
                self.refresh_preflight(deep_ai=True, game_id=game_id)
                with self._lock:
                    self.copy_job['state'] = 'done'
                    self.copy_job['phase'] = 'done'
            except Exception as error:  # noqa: BLE001
                with self._lock:
                    self.copy_job['state'] = 'error'
                    self.copy_job['error'] = str(error)
                    self.copy_job['logs'].append('Error: ' + str(error))

        threading.Thread(target=worker, name='launcher-copy-worker', daemon=True).start()
        return dict(started=True, message='Copying and SHA-256 verifying KotOR I game data...')

    def configure_ai(self, payload):
        provider = str(payload.get('provider') or 'player2').strip().lower()
        if provider == 'player2':
            openrouter_setup.write_choice(self.root, False)
            pf = self.refresh_preflight(deep_ai=False)
            return dict(ok=True, message='Switched active AI backend to Player2.', preflight=pf)

        if provider != 'openrouter':
            raise ValueError('Provider must be "player2" or "openrouter".')

        model = str(payload.get('model') if 'model' in payload else openrouter_setup.MODELS[0][0]).strip()
        if model and not (backend.MODEL_NAME.fullmatch(model) and '/' in model):
            raise ValueError('Choose a valid OpenRouter model ID (such as anthropic/claude-haiku-5.5).')
        if not model and not payload.get('account_default'):
            model = openrouter_setup.MODELS[0][0]

        layers_arg = openrouter_setup._UNSET
        if payload.get('clear_layers') is True:
            layers_arg = {}
        elif 'layers' in payload:
            raw_layers = payload.get('layers')
            if not isinstance(raw_layers, dict):
                raise ValueError('layers must be a JSON object.')
            for lk, lm in raw_layers.items():
                if lk not in openrouter_catalog.LAYER_BY_KEY:
                    raise ValueError(f'Unknown OpenRouter layer: {lk!r}.')
                if isinstance(lm, str) and lm.strip() and not (backend.MODEL_NAME.fullmatch(lm.strip()) and '/' in lm.strip()):
                    raise ValueError(f'Invalid model ID {lm!r} for layer {lk}.')
            layers_arg = raw_layers

        efforts_arg = openrouter_setup._UNSET
        if payload.get('clear_layers') is True:
            efforts_arg = {}
        elif 'efforts' in payload:
            raw_efforts = payload.get('efforts')
            if not isinstance(raw_efforts, dict):
                raise ValueError('efforts must be a JSON object.')
            for lk, eff in raw_efforts.items():
                if lk not in openrouter_catalog.LAYER_BY_KEY:
                    raise ValueError(f'Unknown OpenRouter layer: {lk!r}.')
                if str(eff or 'auto').strip().lower() not in openrouter_catalog.EFFORTS:
                    raise ValueError(f'Invalid thinking effort {eff!r} for layer {lk}.')
            efforts_arg = raw_efforts

        cap_arg = payload['usd_hour_cap'] if 'usd_hour_cap' in payload else openrouter_setup._UNSET

        raw_key = str(payload.get('api_key') or '').strip()
        locker = Locker(self.root)
        if raw_key:
            try:
                if locker.exists() and not locker.locked():
                    locker.put('openrouter', raw_key)
                elif not locker.exists():
                    locker.put('openrouter', raw_key, new_passphrase='')
                else:
                    passphrase = str(payload.get('passphrase') or '')
                    locker.put('openrouter', raw_key, passphrase=passphrase)
            except LockerError as error:
                raise ValueError(str(error)) from error
        elif not locker.has('openrouter'):
            raise ValueError('Paste or capture your OpenRouter API key first (encrypted in your local key locker).')

        # Validate the key against OpenRouter before committing!
        openrouter_setup.check_key(self.root)
        openrouter_setup.write_choice(
            self.root, True, model,
            layers=layers_arg, efforts=efforts_arg, usd_hour_cap=cap_arg,
        )
        pf = self.refresh_preflight(deep_ai=True)
        chosen_label = model or 'Account Default'
        return dict(ok=True, message=f'OpenRouter verified & active ({chosen_label}).', preflight=pf)

    def launch_game(self, *, allow_unverified_ai=False):
        with self._lock:
            if self.game_proc is not None and self.game_proc.poll() is None:
                return dict(ok=True, already_running=True, message='KotOR: Unscripted is already running.')

        pf = self.refresh_preflight(deep_ai=False)
        by_id = {c['id']: c for c in pf['checks']}
        for must_pass in ('engine_integrity', 'runtime_deps', 'game_data', 'workspace_ready'):
            if by_id[must_pass]['status'] != 'pass':
                raise ValueError(f'Cannot launch yet: {by_id[must_pass]["label"]} — {by_id[must_pass]["summary"]}')
        if by_id['ai_service']['status'] == 'fail' and not allow_unverified_ai:
            raise ValueError(
                'AI service is not reachable yet (' + by_id['ai_service']['summary'] + '). '
                'Start Player2 or configure OpenRouter first so your companion has a voice and brain!'
            )

        bundled_py = self.root / 'python' / 'python.exe'
        py_exe = bundled_py if bundled_py.is_file() else Path(sys.executable)
        companion_script = self.root / 'tools' / 'companion.py'
        flags = getattr(subprocess, 'CREATE_NO_WINDOW', 0)
        log_path = self.root / 'local' / 'player2' / 'launcher-play.log'
        log_path.parent.mkdir(parents=True, exist_ok=True)
        out_handle = log_path.open('ab')
        try:
            proc = subprocess.Popen(
                [str(py_exe), str(companion_script), '--play'],
                cwd=str(self.root),
                stdout=out_handle,
                stderr=subprocess.STDOUT,
                close_fds=True,
                creationflags=flags,
            )
        finally:
            out_handle.close()
        with self._lock:
            self.game_proc = proc
        return dict(ok=True, pid=proc.pid, message='Launching KotOR: Unscripted! Stepping aboard...')


def make_launcher_server(state, port=0):
    """Create a localhost-only `ThreadingHTTPServer` serving the unified Setup & Launcher UI."""

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, fmt, *args):
            return  # keep background launcher quiet

        def _send_json(self, payload, status=HTTPStatus.OK):
            body = json.dumps(payload).encode('utf-8')
            self.send_response(status)
            self.send_header('Content-Type', 'application/json; charset=utf-8')
            self.send_header('Cache-Control', 'no-store')
            self.send_header('Content-Length', str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def _send_file(self, path, content_type):
            data = Path(path).read_bytes()
            self.send_response(HTTPStatus.OK)
            self.send_header('Content-Type', content_type)
            self.send_header('Cache-Control', 'public, max-age=300')
            self.send_header('Content-Length', str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self):
            parsed = urlparse(self.path)
            route = parsed.path
            if route in ('/', '/index.html'):
                html_bytes = UI_HTML_PATH.read_bytes()
                self.send_response(HTTPStatus.OK)
                self.send_header('Content-Type', 'text/html; charset=utf-8')
                self.send_header('Cache-Control', 'no-store')
                self.send_header('Content-Length', str(len(html_bytes)))
                self.end_headers()
                self.wfile.write(html_bytes)
                return
            if route.startswith('/slides/'):
                name = Path(route).name
                slide_file = (hype_deck.SLIDES_DIR / name).resolve()
                if slide_file.parent == hype_deck.SLIDES_DIR.resolve() and slide_file.is_file():
                    self._send_file(slide_file, 'image/jpeg')
                    return
                self.send_error(HTTPStatus.NOT_FOUND)
                return
            if route == '/api/state':
                self._send_json(state.snapshot())
                return
            if route == '/api/gallery':
                self._send_json(dict(ok=True, entries=state.gallery_entries()))
                return
            if route == '/api/mod-settings':
                self._send_json(dict(ok=True, **state.get_mod_settings()))
                return
            if route == '/api/chronicle-card':
                qs = parse_qs(parsed.query)
                try:
                    idx = int((qs.get('index') or ['0'])[0])
                    card_html, fname = state.render_chronicle_card(idx)
                except ValueError as error:
                    self._send_json(dict(ok=False, error=str(error)), HTTPStatus.NOT_FOUND)
                    return
                body_bytes = card_html.encode('utf-8')
                self.send_response(HTTPStatus.OK)
                self.send_header('Content-Type', 'text/html; charset=utf-8')
                if (qs.get('download') or ['0'])[0] == '1':
                    self.send_header('Content-Disposition', f'attachment; filename="{fname}"')
                self.send_header('Cache-Control', 'no-store')
                self.send_header('Content-Length', str(len(body_bytes)))
                self.end_headers()
                self.wfile.write(body_bytes)
                return
            if route == '/api/check-source':
                qs = parse_qs(parsed.query)
                folder = (qs.get('path') or [''])[0]
                gid = (qs.get('game') or ['k1'])[0]
                self._send_json(state.inspect_source_folder(folder, game_id=gid))
                return
            if route == '/api/openrouter/models':
                qs = parse_qs(parsed.query)
                force = (qs.get('refresh') or ['0'])[0] == '1'
                models_list, fetch_state, err = (
                    openrouter_catalog.fetch_models(force=True)
                    if force
                    else (openrouter_catalog.current_models(), 'cached', '')
                )
                view = openrouter_catalog.filter_models(
                    models_list,
                    cost=(qs.get('cost') or ['any'])[0],
                    kind=(qs.get('kind') or ['any'])[0],
                    q=(qs.get('q') or [''])[0],
                    sort=(qs.get('sort') or ['tested'])[0],
                    layer=(qs.get('layer') or [''])[0],
                    page=int((qs.get('page') or ['1'])[0] or 1),
                    per=int((qs.get('per') or ['12'])[0] or 12),
                )
                self._send_json(dict(
                    ok=True,
                    fetch_state=fetch_state,
                    error=err,
                    status=openrouter_catalog.models_status_text(),
                    **view,
                ))
                return
            self.send_error(HTTPStatus.NOT_FOUND)

        def do_POST(self):
            parsed = urlparse(self.path)
            route = parsed.path
            length = int(self.headers.get('Content-Length') or 0)
            raw = self.rfile.read(min(length, 64 * 1024)) if length > 0 else b'{}'
            try:
                body = json.loads(raw.decode('utf-8')) if raw else {}
            except ValueError:
                self._send_json(dict(ok=False, error='Invalid JSON request.'), HTTPStatus.BAD_REQUEST)
                return

            try:
                if route == '/api/verify':
                    deep = bool(body.get('deep', True))
                    gid = str(body.get('game_id') or state.selected_game)
                    report = state.refresh_preflight(deep_ai=deep, game_id=gid)
                    self._send_json(dict(ok=True, preflight=report))
                    return
                if route == '/api/browse-folder':
                    chosen = state._folder_picker(initial_dir=str(body.get('initial_dir') or ''))
                    if not chosen:
                        self._send_json(dict(ok=False, cancelled=True))
                        return
                    check = state.inspect_source_folder(chosen, game_id=str(body.get('game_id') or 'k1'))
                    self._send_json(dict(ok=True, cancelled=False, **check))
                    return
                if route == '/api/start-copy':
                    res = state.start_copy(
                        body.get('source'),
                        game_id=str(body.get('game_id') or 'k1'),
                        repair=bool(body.get('repair', False)),
                    )
                    self._send_json(dict(ok=True, **res))
                    return
                if route == '/api/start-player2':
                    ok, msg = preflight.start_player2_app()
                    time.sleep(1.2 if ok else 0.0)
                    pf = state.refresh_preflight(deep_ai=False)
                    self._send_json(dict(ok=ok, message=msg, preflight=pf))
                    return
                if route == '/api/configure-ai':
                    res = state.configure_ai(body)
                    self._send_json(res)
                    return
                if route == '/api/openrouter/key-clipboard':
                    res = openrouter_catalog.save_key_from_clipboard(
                        state.root, passphrase=(body.get('passphrase') or None)
                    )
                    self._send_json(dict(
                        ok=True,
                        message=f"Saved OpenRouter key ({res['hint']}) from clipboard & scrubbed clipboard.",
                        ai_config=state.snapshot()['ai_config'],
                        **res,
                    ))
                    return
                if route == '/api/openrouter/key-check':
                    res = openrouter_catalog.check_key_credits(state.root)
                    self._send_json(res)
                    return
                if route == '/api/openrouter/key-forget':
                    res = openrouter_catalog.forget_key(
                        state.root, passphrase=(body.get('passphrase') or None)
                    )
                    pf = state.refresh_preflight(deep_ai=False)
                    snap = state.snapshot()
                    self._send_json(dict(ok=True, message=res['message'], preflight=pf, ai_config=snap['ai_config']))
                    return
                if route == '/api/mod-settings':
                    res = state.update_mod_settings(body)
                    self._send_json(res)
                    return
                if route == '/api/test-voice':
                    res = preflight.preview_companion_voice(
                        state.root,
                        voice_client=(state._voice_client_factory() if state._voice_client_factory else None),
                    )
                    self._send_json(res)
                    return
                if route == '/api/create-shortcut':
                    ok, msg = create_desktop_shortcut(state.root)
                    self._send_json(dict(ok=ok, message=msg))
                    return
                if route == '/api/open-folder':
                    if os.name == 'nt':
                        os.startfile(str(state.root))  # noqa: S606
                    self._send_json(dict(ok=True))
                    return
                if route == '/api/open-url':
                    url = str(body.get('url') or '')
                    allowed = (
                        url in (preflight.PLAYER2_URL, openrouter_setup.KEYS_PAGE)
                        or url.startswith('http://127.0.0.1:')
                    )
                    if not allowed:
                        raise ValueError('Refused external URL outside approved endpoints.')
                    webbrowser.open(url)
                    self._send_json(dict(ok=True))
                    return
                if route == '/api/launch':
                    res = state.launch_game(allow_unverified_ai=bool(body.get('allow_unverified_ai', False)))
                    self._send_json(res)
                    return
                self.send_error(HTTPStatus.NOT_FOUND)
            except Exception as error:  # noqa: BLE001
                self._send_json(dict(ok=False, error=str(error)), HTTPStatus.BAD_REQUEST)

    return ThreadingHTTPServer(('127.0.0.1', int(port)), Handler)
