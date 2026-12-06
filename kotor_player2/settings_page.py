"""The mod's own page in KotOR's Options (`Options -> Companions`), powered by C++ `ModMenuScreen` (`modmenu`).

Exposes all 15 mod settings in one native Old Republic menu — never inside companion dialogue:
  - Companion Autonomy & Combat (`equipment`, `level_ups`, `fights`, `heals`)
  - Companion Speech, Voice & Thoughts (`speaks_first`, `tts`, `stt`, `thoughts`)
  - Companion HUD, Background Life & Cap (`notices`, `background`, `joules_cap`, plus companion reset)
  - Global Mod & Joule Budget (`joules_per_day`, `calls_per_minute`, `background_share`, `joule_floor`)

Obeys C++ `ModMenuModel::parse` invariants (`button <= 24`, `title <= 40`, `back <= 16`, `1..5` rows of `1..64` chars,
`text <= 2000` chars).
"""
import base64
import json
from pathlib import Path
import textwrap

from . import settings as mod
from .backend import openrouter_key_set, provider
from .budget import apply_settings
from .profile import ProfileStore

BUTTON = 'Companions'
TITLE = 'Companion settings'
RESET = 'Restore all defaults'
RESET_COMPANION = 'Restore companion defaults'
BACK_TO_HUB = '< Back to Companion Settings'
SECTIONS = ('hub', 'autonomy', 'speech', 'life', 'global')
SECTION_KEYS = dict(
    autonomy=('equipment', 'level_ups', 'fights', 'heals'),
    speech=('speaks_first', 'tts', 'stt', 'thoughts'),
    life=('notices', 'background', 'joules_cap'),
)
HUB_NAV = (
    ('autonomy', 'Autonomy & Combat >'),
    ('speech', 'Speech, Voice & Thoughts >'),
    ('life', 'HUD, Background & Cap >'),
    ('global', 'Global Mod & Joule Budget >'),
)
SECTION_HEADINGS = dict(
    autonomy='Autonomy & Combat',
    speech='Speech & Voice',
    life='Life & Cap',
    global_title='Global Mod & Joule Budget',
)
LOOK_SECONDS = 0.5
OPEN_LOOK_SECONDS = 0.15  # faster polling while ModMenuScreen is open so clicks flip immediately
REDRAW_SECONDS = 5       # how often what the page says of today's joules is brought up to date
REFUSALS = 3             # refused this many times in a row: an engine without the page
DESC_WRAP_WIDTH = 44     # keeps LB_DESC text cleanly inside the right border of optionsmain.gui


def _clip_utf8(value, max_bytes: int) -> str:
    """Truncate text so its UTF-8 byte length matches C++ `ModMenuModel::parse` limits."""
    limit = max(0, int(max_bytes))
    raw = str(value or '').encode('utf-8')
    if len(raw) <= limit:
        return str(value or '')
    return raw[:limit].decode('utf-8', errors='ignore')


def _wrap_desc(lines, width=DESC_WRAP_WIDTH):
    wrapped = []
    for line in lines:
        s = str(line or '').rstrip()
        if not s:
            wrapped.append('')
            continue
        sub_indent = '  ' if s.startswith('- ') else ''
        wrapped.extend(textwrap.wrap(s, width=width, subsequent_indent=sub_indent, break_long_words=False) or [s])
    return _clip_utf8('\n'.join(wrapped), 2000)


def _utf8_len(value: str) -> int:
    return len(value.encode('utf-8'))


def _validate_spec(spec):
    assert isinstance(spec.get('button'), str) and 1 <= _utf8_len(spec['button']) <= 24, spec.get('button')
    assert isinstance(spec.get('title'), str) and 1 <= _utf8_len(spec['title']) <= 40, spec.get('title')
    assert isinstance(spec.get('back'), str) and 1 <= _utf8_len(spec['back']) <= 16, spec.get('back')
    assert isinstance(spec.get('text'), str) and _utf8_len(spec['text']) <= 2000, _utf8_len(spec.get('text') or '')
    rows = spec.get('rows')
    assert isinstance(rows, list) and 1 <= len(rows) <= 5, rows
    for row in rows:
        assert isinstance(row, str) and 1 <= _utf8_len(row) <= 64, row
    return spec


def _budget_lines(*, spent=None, daily=None, balance=None, companions=(), service='player2', has_key=False,
                  openrouter_spend='', day_share=None):
    lines = []
    if service == 'openrouter':
        lines.append('Model service: OpenRouter, with your own key and model (local/player2/openrouter.json). '
                     + ('Your key is set.' if has_key else 'No key is set yet: until it is, the companions cannot answer.'))
        if openrouter_spend:
            lines.append(str(openrouter_spend))
        lines.append('The daily budget below is counted a call at a time.')
    if daily:
        lines.append(f'Player2 today: {spent or 0:g} of {daily:g} joules spent.')
        if spent is not None:
            if spent >= daily:
                lines.append('Daily cap reached: companions stay quiet until tomorrow.')
            elif day_share is not None and day_share <= 0:
                lines.append('Background lore is turned off in Global Mod settings.')
            elif day_share and spent >= daily * day_share:
                lines.append(f'Background lore paused for today ({day_share:.0%} soft cap hit; chat still works).')
    if balance is not None:
        lines.append(f'Your Player2 balance: {balance:,.0f} joules.')
    for name, cap, theirs in companions:
        own = f', at most {cap:g} of their own' if cap else ''
        lines.append(f'{name}: {theirs:g} joules today{own}.')
    return lines


def page(
    chosen,
    *,
    section='hub',
    companion=None,
    companion_name='Companion',
    companion_names=(),
    spent=None,
    daily=None,
    balance=None,
    companions=(),
    service='player2',
    has_key=False,
    openrouter_spend='',
):
    """Build the `ModMenuSpec` dict (`button`, `title`, `text`, `rows`, `back`) for `section`."""
    section = section if section in SECTIONS else 'hub'
    comp = mod.companion_snapshot(companion)
    who = (str(companion_name or 'Companion').strip() or 'Companion')
    short_who = who[:18]
    names = [str(n).strip() for n in (companion_names or ()) if str(n).strip()]

    if section == 'hub':
        tail = f'Companion: {who[:38]} (switch)' if len(names) > 1 else RESET
        rows = [label for _, label in HUB_NAV] + [tail]
        title = TITLE
        lines = [
            f'All companion and mod settings live here and in the Launcher — never inside dialogue.',
            f'Editing companion: {who}' + (f" ({', '.join(names)})" if len(names) > 1 else '') + '.',
            '',
            f"Autonomy: gear ({mod.companion_label('equipment', comp['equipment'])}), "
            f"levels ({mod.companion_label('level_ups', comp['level_ups'])}), "
            f"fight ({mod.companion_label('fights', comp['fights'])}), "
            f"medpacs ({mod.companion_label('heals', comp['heals'])}).",
            f"Speech & Voice: unprompted ({mod.companion_label('speaks_first', comp['speaks_first'])}), "
            f"TTS ({mod.companion_label('tts', comp['tts'])}), "
            f"mic STT ({mod.companion_label('stt', comp['stt'])}), "
            f"thoughts ({mod.companion_label('thoughts', comp['thoughts'])}).",
            f"Life & Cap: notices ({mod.companion_label('notices', comp['notices'])}), "
            f"background ({mod.companion_label('background', comp['background'])}), "
            f"own cap ({mod.companion_label('joules_cap', comp['joules_cap'])}).",
            f"Global Budget: {mod.label('joules_per_day', chosen['joules_per_day'])} joules/day, "
            f"{mod.label('calls_per_minute', chosen['calls_per_minute'])} calls/min, "
            f"background {mod.label('background_share', chosen['background_share'])}.",
        ]
        telemetry = _budget_lines(
            spent=spent, daily=daily, balance=balance, companions=companions, service=service, has_key=has_key,
            openrouter_spend=openrouter_spend, day_share=chosen.get('background_share'),
        )
        if telemetry:
            lines += [''] + telemetry
    elif section in SECTION_KEYS:
        keys = SECTION_KEYS[section]
        rows = [f'{mod.companion_title(k)}: {mod.companion_label(k, comp[k])}' for k in keys]
        if section == 'life':
            rows.append(RESET_COMPANION)
        rows.append(BACK_TO_HUB)
        title = _clip_utf8(f'{short_who}: {SECTION_HEADINGS[section]}', 40)
        lines = [f"{who}'s own settings ({SECTION_HEADINGS[section]}). Click a row to cycle its value:", '']
        desc_by_key = {k: desc for k, _, _, _, desc in mod.COMPANION}
        for k in keys:
            lines.append(f'- {mod.companion_title(k)} [{mod.companion_label(k, comp[k])}]: {desc_by_key[k]}')
        if section == 'life':
            telemetry = _budget_lines(
                spent=spent, daily=daily, balance=balance, companions=companions, service=service, has_key=has_key,
                openrouter_spend=openrouter_spend, day_share=chosen.get('background_share'),
            )
            if telemetry:
                lines += [''] + telemetry
    else:
        rows = [f'{t}: {mod.label(k, chosen[k])}' for k, t, _ in mod.GLOBAL] + [BACK_TO_HUB]
        title = SECTION_HEADINGS['global_title']
        lines = ['Shared across every companion in this game together. Click a row to cycle its limit:', '']
        lines.extend(
            _budget_lines(
                spent=spent, daily=daily, balance=balance, companions=companions, service=service, has_key=has_key,
                openrouter_spend=openrouter_spend, day_share=chosen.get('background_share'),
            )
        )
        lines += [
            '',
            'Background thinking covers autobiography chapters, fight appraisals, goals, and journal entries on a '
            'companion\'s own time. Direct replies to you always come first.',
        ]

    back_label = 'Close' if section == 'hub' else 'Exit to Options'
    return _validate_spec(dict(button=BUTTON, title=title, text=_wrap_desc(lines), rows=rows, back=back_label))


def choose(store, row):
    """Cycle one of the 4 global settings (`0..3`) or reset global defaults (`4`)."""
    if 0 <= row < len(mod.GLOBAL):
        return store.cycle(mod.GLOBAL[row][0])
    if row == len(mod.GLOBAL):
        return store.reset()
    return store.snapshot()


class SettingsPage:
    """Keeps `Options -> Companions` current and handles hub/sub-page navigation + live setting updates."""

    def __init__(self, root, host_cmd, budget=None, controllers=None):
        self.store = mod.GlobalSettings(root)
        self.root = Path(root)
        self.host_cmd, self.budget = host_cmd, budget
        self.controllers = controllers
        self._fallback_profile = None
        self.section = 'hub'
        self.active_index = 0
        self.last_opens = None
        self.menu_open = False
        self.shown = None          # the page as last sent
        self.looked = float('-inf')
        self.unsupported = False   # an engine without modmenu: nothing to do
        self.drawn = float('-inf')
        self.refusals = 0

    def _targets(self):
        if callable(self.controllers):
            live = [c for c in (self.controllers() or ()) if getattr(c, 'profile', None) is not None]
            if live:
                return [('controller', c) for c in live]
        if self._fallback_profile is None:
            self._fallback_profile = ProfileStore(self.root / 'local' / 'player2' / 'profile.json')
        return [('profile', self._fallback_profile)]

    @staticmethod
    def _display_name(snap):
        if not isinstance(snap, dict):
            return 'Next Companion'
        raw = str(snap.get('name') or '').strip()
        if not snap.get('sheet') and raw in ('', 'Companion'):
            return 'Next Companion'
        return raw or 'Next Companion'

    def _active_target(self):
        targets = self._targets()
        self.active_index = self.active_index % len(targets)
        kind, obj = targets[self.active_index]
        snap = obj.profile.snapshot() if kind == 'controller' else obj.snapshot()
        names = []
        for t_kind, t_obj in targets:
            t_snap = t_obj.profile.snapshot() if t_kind == 'controller' else t_obj.snapshot()
            names.append(self._display_name(t_snap))
        return (kind, obj), snap, self._display_name(snap), names

    def _apply_companion(self, target, key, value):
        kind, obj = target
        if kind == 'controller' and hasattr(obj, 'apply_companion_setting'):
            obj.apply_companion_setting(key, value)
            return obj.profile.snapshot()
        prof = obj.profile if kind == 'controller' else obj
        snap = prof.configure({key: value})
        if self.budget is not None and key in ('joules_cap', 'background'):
            try:
                self.budget.member(
                    snap.get('name') or 'Companion',
                    joules_cap=snap.get('joules_cap'),
                    background=snap.get('background', True),
                )
            except (ValueError, AttributeError):
                pass
        return snap

    def _reset_companion(self, target):
        kind, obj = target
        prof = obj.profile if kind == 'controller' else obj
        before = mod.companion_snapshot(prof.snapshot())
        snap = prof.snapshot()
        for key, default in mod.COMPANION_DEFAULTS.items():
            if not mod._same_choice(before[key], default):
                snap = self._apply_companion(target, key, default)
        return snap

    def current(self):
        chosen = self.store.snapshot()
        _, comp_snap, comp_name, comp_names = self._active_target()
        service = provider(self.root)
        has_key = openrouter_key_set(self.root) if service == 'openrouter' else False
        or_spend = ''
        if service == 'openrouter':
            from .openrouter_catalog import spend_summary
            or_spend = spend_summary(self.root).get('text') or ''
        if self.budget is None:
            return page(
                chosen,
                section=self.section,
                companion=comp_snap,
                companion_name=comp_name,
                companion_names=comp_names,
                service=service,
                has_key=has_key,
                openrouter_spend=or_spend,
            )
        seen = self.budget.snapshot()
        mine = [(who, limits.get('cap'), limits.get('spent', 0)) for who, limits in sorted(seen.get('by', {}).items())]
        return page(
            chosen,
            section=self.section,
            companion=comp_snap,
            companion_name=comp_name,
            companion_names=comp_names,
            spent=seen.get('spent_today'),
            daily=seen.get('daily'),
            balance=seen.get('balance'),
            companions=mine,
            service=service,
            has_key=has_key,
            openrouter_spend=or_spend,
        )

    def _send(self, spec):
        word = base64.b64encode(json.dumps(spec).encode('utf-8')).decode('ascii')
        self.host_cmd('modmenu set ' + word)
        self.shown = spec

    def _pick(self, row):
        """Handle one clicked row (`0..4`). Returns `(navigated, mutated_global_or_companion)`."""
        target, comp_snap, _, comp_names = self._active_target()
        if self.section == 'hub':
            if 0 <= row < len(HUB_NAV):
                self.section = HUB_NAV[row][0]
                return True, None
            if row == 4:
                if len(comp_names) > 1:
                    self.active_index = (self.active_index + 1) % len(comp_names)
                    return True, None
                global_now = self.store.reset()
                if self.budget is not None:
                    apply_settings(self.budget, global_now)
                self._reset_companion(target)
                return True, global_now
            return False, None

        if self.section in SECTION_KEYS:
            keys = SECTION_KEYS[self.section]
            if 0 <= row < len(keys):
                key = keys[row]
                now_val = mod.companion_snapshot(comp_snap)[key]
                nxt = mod.next_companion_value(key, now_val)
                self._apply_companion(target, key, nxt)
                return True, self.store.snapshot()
            if self.section == 'life' and row == len(keys):
                self._reset_companion(target)
                return True, self.store.snapshot()
            back_row = len(keys) + (1 if self.section == 'life' else 0)
            if row == back_row:
                self.section = 'hub'
                return True, None
            return False, None

        if self.section == 'global':
            if 0 <= row < len(mod.GLOBAL):
                global_now = self.store.cycle(mod.GLOBAL[row][0])
                if self.budget is not None:
                    apply_settings(self.budget, global_now)
                return True, global_now
            if row == len(mod.GLOBAL):
                self.section = 'hub'
                return True, None
        return False, None

    def tick(self, now):
        """Poll `modmenu state` (`0.15s` while open, `0.5s` while closed). Returns global settings when mutated."""
        interval = OPEN_LOOK_SECONDS if self.menu_open else LOOK_SECONDS
        if self.unsupported or now - self.looked < interval:
            return None
        self.looked = now
        changed = None
        redrawn = False
        try:
            if self.shown is None or now - self.drawn >= REDRAW_SECONDS:
                self.drawn = now
                spec = self.current()
                if spec != self.shown:
                    self._send(spec)
            state = json.loads(''.join(self.host_cmd('modmenu state').get('output', [])))
            self.menu_open = bool(state.get('open', False))
            picks = [r for r in (state.get('picks') or []) if type(r) is int]
            opens = state.get('opens')
            if type(opens) is int and self.last_opens is not None and opens != self.last_opens and not picks:
                if self.section != 'hub':
                    self.section = 'hub'
                    redrawn = True
            if type(opens) is int:
                self.last_opens = opens
            for row in picks:
                moved, mutated = self._pick(row)
                redrawn = redrawn or moved
                if mutated is not None:
                    changed = mutated
            if redrawn or changed is not None:
                self._send(self.current())
            self.refusals = 0
        except (RuntimeError, OSError) as error:
            self.shown = None
            self.refusals += 1
            if self.refusals >= REFUSALS and 'modmenu' in str(error):
                self.unsupported = True
        except ValueError:
            pass
        except (AttributeError, TypeError):
            self.unsupported = True    # no game control to speak to (a test's stand-in)
        return changed

    def close(self):
        """Take the page away (the program is ending; the button goes with it)."""
        try:
            if self.shown is not None and not self.unsupported:
                self.host_cmd('modmenu off')
        except (RuntimeError, OSError, ValueError):
            pass
        self.shown = None
