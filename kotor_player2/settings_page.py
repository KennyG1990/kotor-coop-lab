"""The mod's own page in the game's Options: a Companions button beside the game's own, opening a page with the
settings every companion shares (settings.py). The owner, 2026-11-16: "see if you can add an independent mod setting
UI element inside the games native UI so we don't have to set the mod settings in a conversation."

The engine shows the page and keeps the clicks (its modmenu command; it does nothing until this sets a page). Here
a click steps that setting to its next choice, keeps it, gives the shared budget the new numbers at once, and shows
the page again. Each companion's own choices stay in conversation with them.
"""
import base64
import json

from . import settings as mod
from .backend import openrouter_choice, provider
from .budget import apply_settings
from .talk import HOW_WE_WORK

BUTTON = 'Companions'
TITLE = 'Companion settings'
RESET = 'Restore the defaults'
LOOK_SECONDS = 0.5
REDRAW_SECONDS = 5       # how often what the page says of today's joules is brought up to date
REFUSALS = 3             # refused this many times in a row: an engine without the page


def page(chosen, *, spent=None, daily=None, balance=None, companions=(), service='player2', has_key=False):
    """What the engine's modmenu shows: dict(button, title, text, rows, back). companions: [(name, own cap or None,
    spent today by them)]."""
    rows = [f'{title}: {mod.label(key, chosen[key])}' for key, title, _ in mod.GLOBAL] + [RESET]
    lines = ['These are for every companion in this game together.', '']
    if service == 'openrouter':
        lines.append('Model service: OpenRouter, with your own key and model (local/player2/openrouter.json). '
                     + ('Your key is set.' if has_key else 'No key is set yet: until it is, the companions cannot answer.'))
        lines.append('The day below is counted the same way, a call at a time.')
    if daily:
        lines.append(f'Player2 today: {spent or 0:g} of {daily:g} joules spent.')
    if balance is not None:
        lines.append(f'Your Player2 balance: {balance:,.0f} joules.')
    for name, cap, theirs in companions:
        own = f', at most {cap:g} of their own' if cap else ''
        lines.append(f'{name}: {theirs:g} joules today{own}.')
    lines += ['', 'Background thinking is what a companion does on its own time: chapters of its life, opinions, '
              'hidden goals. Replies to you always come first.', '',
              f'Each companion\'s own choices (what they wear, how they fight, their own joules a day) are made with '
              f'them: talk to them and choose {HOW_WE_WORK}.']
    return dict(button=BUTTON, title=TITLE, text='\n'.join(lines)[:2000], rows=rows, back='Close')


def choose(store, row):
    """A click on a row of the page: the setting on it steps to its next choice, or all go back to the defaults."""
    if row < len(mod.GLOBAL):
        return store.cycle(mod.GLOBAL[row][0])
    if row == len(mod.GLOBAL):
        return store.reset()
    return store.snapshot()


class SettingsPage:
    """Keeps the page in the game's Options current, and acts on its clicks. host_cmd: one console command on the
    host's game, returning its result (engine.Control.cmd); budget: the budget every companion shares, or None."""

    def __init__(self, root, host_cmd, budget=None):
        self.store = mod.GlobalSettings(root)
        self.root = root
        self.host_cmd, self.budget = host_cmd, budget
        self.shown = None          # the page as last sent
        self.looked = float('-inf')
        self.unsupported = False   # an engine without modmenu: nothing to do
        self.drawn = float('-inf')
        self.refusals = 0

    def current(self):
        chosen = self.store.snapshot()
        service = provider(self.root)
        has_key = bool(openrouter_choice(self.root)[0]) if service == 'openrouter' else False
        if self.budget is None:
            return page(chosen, service=service, has_key=has_key)
        seen = self.budget.snapshot()
        mine = [(who, limits.get('cap'), limits.get('spent', 0)) for who, limits in sorted(seen.get('by', {}).items())]
        return page(chosen, spent=seen.get('spent_today'), daily=seen.get('daily'), balance=seen.get('balance'), companions=mine,
                    service=service, has_key=has_key)

    def _send(self, spec):
        word = base64.b64encode(json.dumps(spec).encode('utf-8')).decode('ascii')
        self.host_cmd('modmenu set ' + word)
        self.shown = spec

    def tick(self, now):
        """One look, at most every LOOK_SECONDS. Returns the settings when a click changed them, else None."""
        if self.unsupported or now - self.looked < LOOK_SECONDS:
            return None
        self.looked = now
        changed = None
        try:
            if self.shown is None or now - self.drawn >= REDRAW_SECONDS:
                self.drawn = now
                spec = self.current()
                if spec != self.shown:
                    self._send(spec)
            state = json.loads(''.join(self.host_cmd('modmenu state').get('output', [])))
            for row in state.get('picks') or []:
                if type(row) is int:
                    changed = choose(self.store, row)
            if changed is not None:
                if self.budget is not None:
                    apply_settings(self.budget, changed)
                self._send(self.current())
            self.refusals = 0
        except (RuntimeError, OSError) as error:
            # A game being restarted, or one whose engine has no such page. The page is sent again once it answers.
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
