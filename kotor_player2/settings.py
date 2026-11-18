"""The mod's own settings: the ones every companion in the game shares (the owner, 2026-11-16: "add joule options to
the mod setup ... identify the difference between global mod settings and companion specific settings, especially now
that we have up to two different companions, they don't have to share the same settings").

  for the whole mod    here, in local/player2/settings.json, changed on the game's own Options page (its Companions
                       button, modmenu.py): how many joules a day all of them may spend together, how many calls a
                       minute, when background thinking stops, and a balance below which nothing is called.
  for each companion   in that companion's profile, changed in conversation with them ([How we work together],
                       talk.SETTINGS): what they wear and learn, how they fight, medpacs, speaking first, private
                       thoughts, notices, their life between conversations, and their own share of the day's joules.
"""
import copy
import json
import os
from pathlib import Path
import threading

# key, title, choices (value, label). The first choice is not the default; DEFAULTS is.
GLOBAL = (
    ('joules_per_day', 'Joules a day', ((100, '100'), (150, '150'), (200, '200'), (300, '300'), (500, '500'))),
    ('calls_per_minute', 'Calls a minute, each companion', ((3, '3'), (6, '6'), (10, '10'), (20, '20'))),
    ('background_share', 'Background thinking', ((0.25, 'to a quarter of the day'), (0.5, 'to half the day'),
                                                 (0.75, 'to three quarters'), (0.0, 'off'))),
    ('joule_floor', 'Stop below a balance of', ((None, 'no floor'), (500, '500'), (1000, '1,000'), (2000, '2,000'))),
)
# The owner's numbers of 2026-11-16: under 200 joules a real day, 6 calls a minute, background to half the day. No
# floor in play unless the player sets one (the test tools keep their own of 1,000).
DEFAULTS = dict(joules_per_day=200, calls_per_minute=6, background_share=0.5, joule_floor=None)
FILE = Path('local') / 'player2' / 'settings.json'


def choices(key):
    return next(c for k, _, c in GLOBAL if k == key)


def title(key):
    return next(t for k, t, _ in GLOBAL if k == key)


def label(key, value):
    return next((text for v, text in choices(key) if v == value), str(value))


class GlobalSettings:
    """The settings every companion shares, kept in root/local/player2/settings.json. A value that is not one of its
    choices (a hand-edited file) is read as the default."""

    def __init__(self, root):
        self.path = Path(root) / FILE
        self.lock = threading.Lock()
        self.data = dict(DEFAULTS)
        try:
            kept = json.loads(self.path.read_text(encoding='utf-8')) if self.path.stat().st_size < 64 * 1024 else {}
        except (OSError, ValueError):
            kept = {}
        if isinstance(kept, dict):
            for key, _, options in GLOBAL:
                if key in kept and any(kept[key] == v and type(kept[key]) is type(v) for v, _ in options):
                    self.data[key] = kept[key]

    def snapshot(self):
        with self.lock:
            return copy.deepcopy(self.data)

    def set(self, key, value):
        """Change one; raises ValueError when it is not one of that setting's choices."""
        if key not in DEFAULTS:
            raise ValueError('Unknown mod setting.')
        if not any(value == v and type(value) is type(v) for v, _ in choices(key)):
            raise ValueError(f'{title(key)} cannot be {value!r}.')
        with self.lock:
            self.data[key] = value
            self._save()
            return copy.deepcopy(self.data)

    def cycle(self, key):
        """The next of that setting's choices, as a button that steps through them does."""
        options = [v for v, _ in choices(key)]
        now = self.snapshot()[key]
        at = next((i for i, v in enumerate(options) if v == now and type(v) is type(now)), -1)
        return self.set(key, options[(at + 1) % len(options)])

    def reset(self):
        with self.lock:
            self.data = dict(DEFAULTS)
            self._save()
            return copy.deepcopy(self.data)

    def _save(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix('.tmp')
        tmp.write_text(json.dumps(self.data, indent=2) + '\n', encoding='utf-8')
        os.replace(tmp, self.path)
