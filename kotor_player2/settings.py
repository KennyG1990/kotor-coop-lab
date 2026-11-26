"""The mod's own settings: global settings shared across the mod (`local/player2/settings.json`) and per-companion
settings stored in each companion's profile (`local/player2/profile.json`).

Both sets are configured in the same two dedicated mod settings surfaces — never inside companion conversations:
  1. In-game KotOR `Options -> Companions` (`settings_page.py`, via C++ `ModMenuScreen`).
  2. The KotOR: Unscripted Launcher (`launcher_ui.html` / `launcher_app.py`, `Mod & Companion Settings` modal).
"""
import copy
import json
import os
from pathlib import Path
import threading

# Global settings: key, title, choices ((value, label), ...). DEFAULTS holds the default value for each key.
GLOBAL = (
    ('joules_per_day', 'Joules a day', ((100, '100'), (150, '150'), (200, '200'), (300, '300'), (500, '500'))),
    ('calls_per_minute', 'Calls a minute, each companion', ((3, '3'), (6, '6'), (10, '10'), (20, '20'))),
    ('background_share', 'Background thinking', ((0.25, 'to a quarter of the day'), (0.5, 'to half the day'),
                                                 (0.75, 'to three quarters'), (0.0, 'off'))),
    ('joule_floor', 'Stop below a balance of', ((None, 'no floor'), (500, '500'), (1000, '1,000'), (2000, '2,000'))),
)

DEFAULTS = dict(joules_per_day=200, calls_per_minute=6, background_share=0.5, joule_floor=None)
FILE = Path('local') / 'player2' / 'settings.json'

# Per-companion settings formerly exposed inside `[How we work together]` in conversation (`talk.py`).
# Each tuple is `(key, short_title, choices, section, description)` where `f"{short_title}: {choice_label}"`
# is strictly <= 64 chars so every row fits KotOR's native `ModMenuScreen` (`kRowLength = 64`).
COMPANION = (
    (
        'equipment',
        'What they wear',
        (('companion', 'companion chooses'), ('player', 'you choose')),
        'autonomy',
        'Whether your companion picks and equips their own gear or leaves equipment decisions to you.',
    ),
    (
        'level_ups',
        'Level-up choices',
        (('companion', 'companion chooses'), ('player', 'you choose')),
        'autonomy',
        'Whether your companion spends their own attributes, skills, feats, and powers at level-up.',
    ),
    (
        'fights',
        'In a fight',
        ((True, 'use all they have'), (False, 'plain attacks only')),
        'autonomy',
        'Let them use trained feats, Force powers, and items in combat, or restrict to basic attacks.',
    ),
    (
        'heals',
        'Medpacs when hurt',
        ((True, 'they use them'), (False, 'leave them alone')),
        'autonomy',
        'Allow your companion to use medpacs or healing powers automatically when badly wounded.',
    ),
    (
        'speaks_first',
        'Speak unprompted',
        (('sometimes', 'sometimes'), ('never', 'never')),
        'speech',
        'Allow occasional unprompted remarks on arrivals, quiet stretches, and canon NPC whispers.',
    ),
    (
        'tts',
        'Spoken voice (TTS)',
        ((True, 'on'), (False, 'off')),
        'speech',
        'Speak companion dialogue aloud through local Player2 Text-to-Speech.',
    ),
    (
        'stt',
        'Microphone speech (STT)',
        ((False, 'off'), (True, 'on')),
        'speech',
        'Show `[Speak or type something else]` in conversation to talk via your microphone.',
    ),
    (
        'thoughts',
        'Private thoughts',
        ((True, 'on'), (False, 'off')),
        'speech',
        'Include your companion\'s unspoken inner thoughts in each decision turn.',
    ),
    (
        'notices',
        'Relationship notices',
        ((True, 'on'), (False, 'off')),
        'life',
        'Show HUD notices when trust, regard, owed favours, or grudges shift.',
    ),
    (
        'background',
        'Life between talks',
        ((True, 'on'), (False, 'off')),
        'life',
        'Write autobiography chapters, fight appraisals, goals, and diary entries in the background.',
    ),
    (
        'joules_cap',
        'Own joules a day',
        ((None, 'no own limit'), (25, '25'), (50, '50'), (100, '100')),
        'life',
        'Optional daily Player2 joule cap dedicated to this individual companion.',
    ),
)

COMPANION_DEFAULTS = dict(
    equipment='companion',
    level_ups='companion',
    fights=True,
    heals=True,
    speaks_first='sometimes',
    tts=True,
    stt=False,
    thoughts=True,
    notices=True,
    background=True,
    joules_cap=None,
)

# Recorded in `record.py` when a setting touching the companion's autonomy/conduct is changed.
SETTING_NOTED = {
    ('equipment', 'player'): '{partner} decided to choose what {name} wears from now on.',
    ('equipment', 'companion'): '{partner} left what {name} wears to {name} again.',
    ('level_ups', 'player'): '{partner} decided to choose what {name} learns at each new level from now on.',
    ('level_ups', 'companion'): '{partner} left what {name} learns at each new level to {name} again.',
    ('fights', False): '{partner} asked {name} to hold back in a fight: plain attacks only, no feats, powers or grenades.',
    ('fights', True): '{partner} told {name} to fight with all they have again.',
    ('heals', False): '{partner} asked {name} to leave the medpacs alone.',
    ('heals', True): '{partner} told {name} to use the medpacs again when one of them is badly hurt.',
    ('background', False): '{partner} asked {name} to keep their thinking to the times the two of them talk.',
    ('background', True): '{partner} left {name} free to think things over on their own time again.',
}


def _same_choice(a, b):
    return a == b and type(a) is type(b)


def choices(key):
    return next(c for k, _, c in GLOBAL if k == key)


def title(key):
    return next(t for k, t, _ in GLOBAL if k == key)


def label(key, value):
    return next((text for v, text in choices(key) if _same_choice(v, value)), str(value))


def companion_choices(key):
    return next(c for k, _, c, _, _ in COMPANION if k == key)


def companion_title(key):
    return next(t for k, t, _, _, _ in COMPANION if k == key)


def companion_label(key, value):
    return next((text for v, text in companion_choices(key) if _same_choice(v, value)), str(value))


def valid_companion_value(key, value):
    if key not in COMPANION_DEFAULTS:
        return False
    return any(_same_choice(v, value) for v, _ in companion_choices(key))


def next_companion_value(key, current):
    opts = [v for v, _ in companion_choices(key)]
    at = next((i for i, v in enumerate(opts) if _same_choice(v, current)), 0)
    return opts[(at + 1) % len(opts)]


def companion_snapshot(profile_dict):
    """Extract clean `{key: value}` for all 11 per-companion settings from a profile snapshot."""
    snap = profile_dict if isinstance(profile_dict, dict) else {}
    out = {}
    for key, default in COMPANION_DEFAULTS.items():
        val = snap.get(key, default)
        out[key] = val if valid_companion_value(key, val) else default
    return out


def ui_schema():
    """Structured metadata for rendering both global and companion settings in `launcher_ui.html`."""
    return dict(
        companion=[
            dict(
                key=key,
                title=short_title,
                section=section,
                description=desc,
                default=COMPANION_DEFAULTS[key],
                choices=[dict(value=v, label=lbl) for v, lbl in opts],
            )
            for key, short_title, opts, section, desc in COMPANION
        ],
        global_settings=[
            dict(
                key=key,
                title=short_title,
                default=DEFAULTS[key],
                choices=[dict(value=v, label=lbl) for v, lbl in opts],
            )
            for key, short_title, opts in GLOBAL
        ],
    )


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
                if key in kept and any(_same_choice(kept[key], v) for v, _ in options):
                    self.data[key] = kept[key]

    def snapshot(self):
        with self.lock:
            return copy.deepcopy(self.data)

    def set(self, key, value):
        """Change one; raises ValueError when it is not one of that setting's choices."""
        if key not in DEFAULTS:
            raise ValueError('Unknown mod setting.')
        if not any(_same_choice(value, v) for v, _ in choices(key)):
            raise ValueError(f'{title(key)} cannot be {value!r}.')
        with self.lock:
            self.data[key] = value
            self._save()
            return copy.deepcopy(self.data)

    def cycle(self, key):
        """The next of that setting's choices, as a button that steps through them does."""
        options = [v for v, _ in choices(key)]
        now = self.snapshot()[key]
        at = next((i for i, v in enumerate(options) if _same_choice(v, now)), -1)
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
