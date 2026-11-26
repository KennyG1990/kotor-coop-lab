"""Deterministic filters and guards from Wave 8 hidden-campaign & field playtest telemetry.

Keeps non-creature popups, computer menus, cutscene stunt modules, paraphrase loops,
and single-box area-search stalls out of live companion play while preserving existing contracts.
"""
import re

_BRACKET_RE = re.compile(r'\[[^\]]*\]')
_WORD_RE = re.compile(r"[a-z0-9']+")

_NON_PERSON_NAMES = frozenset({
    'door', 'locked door', 'security door', 'blast door', 'heavy door', 'apartment door',
    'escape pod', 'pod', 'footlocker', 'metal box', 'plasteel cylinder', 'wicker bin',
    'crate', 'locker', 'lockbox', 'corpse', 'remains', 'rubble', 'skeleton',
    'security terminal', 'computer panel', 'computer console', 'control panel', 'terminal',
    'workbench', 'kolto tank', 'bacta tank', 'desk', 'bed',
})

_NON_CREATURE_TYPES = frozenset({
    'door', 'placeable', 'trigger', 'waypoint', 'sound', 'store', 'encounter', 'area',
})

_TUTORIAL_PHRASES = (
    'left-click',
    'right-click',
    'mouse button',
    'edges of the screen',
    'party selection',
    'character record',
    'target menu',
    'action queue',
    'quickbar',
    'journal screen',
    'map screen',
    'equip screen',
    'press spacebar',
    'computer slicing tutorial',
)

_TERMINAL_EXACT = frozenset({
    'log out.', 'log out', 'return to root menu.', 'return to main menu.',
    'select terminal function.', 'access denied.',
})

_TERMINAL_VERBS = (
    'view ', 'access ', 'overload ', 'unlock ', 'open ', 'disable ', 'activate ',
    'deactivate ', 'shut down ', 'display ', 'list ', 'return to ', 'query ',
)

_TERMINAL_NOUNS = (
    'module', 'camera', 'conduit', 'system', 'turret', 'droid', 'lock', 'door',
    'grid', 'terminal', 'menu', 'log', 'bay', 'section', 'corridor', 'pod',
    'status', 'files', 'records', 'bulkhead', 'vent', 'shield',
)

_STOPWORDS = frozenset({
    'about', 'after', 'again', 'along', 'also', 'always', 'another', 'around', 'away',
    'back', 'been', 'before', 'being', 'between', 'both', 'bring', 'came', 'cannot',
    'catch', 'come', 'coming', 'could', 'does', 'doing', 'done', 'down', 'each',
    'easy', 'echo', 'either', 'else', 'even', 'ever', 'every', 'feel', 'FINAL',
    'finally', 'find', 'first', 'from', 'getting', 'give', 'going', 'good', 'have',
    'having', 'hear', 'heard', 'here', 'hold', 'into', 'just', 'keep', 'know',
    'last', 'leave', 'left', 'like', 'little', 'long', 'look', 'looking', 'made',
    'make', 'maybe', 'might', 'more', 'most', 'much', 'must', 'need', 'never',
    'next', 'nothing', 'once', 'only', 'open', 'other', 'over', 'part', 'past',
    'place', 'quiet', 'quite', 'really', 'right', 'said', 'same', 'seem', 'seen',
    'shall', 'should', 'since', 'some', 'someone', 'something', 'spot', 'stay',
    'still', 'such', 'sure', 'take', 'taken', 'tell', 'than', 'that', 'their',
    'them', 'then', 'there', 'these', 'they', 'thing', 'things', 'think', 'thinking',
    'this', 'those', 'though', 'through', 'time', 'today', 'together', 'told',
    'took', 'toward', 'turn', 'under', 'until', 'upon', 'very', 'want', 'well',
    'were', 'what', 'when', 'where', 'which', 'while', 'will', 'with', 'without',
    'would', 'your',
})

_STEM_MAP = {
    'breathe': 'breath',
    'breathing': 'breath',
    'coughed': 'cough',
    'coughing': 'cough',
    'coughs': 'cough',
    'twelfth': 'twelve',
    'fights': 'fight',
    'fighting': 'fight',
    'fought': 'fight',
    'dunes': 'dune',
}

_SEARCH_VERBS = (
    'search', 'explore', 'loot', 'scavenge', 'sweep', 'ransack', 'rummage',
    'check', 'look through', 'go through', 'open',
)

_AREA_OR_PLURAL = (
    'area', 'room', 'around', 'here', 'place', 'quarters', 'apartment', 'barracks',
    'containers', 'boxes', 'crates', 'lockers', 'footlockers', 'cylinders', 'chests',
    'gear', 'supplies', 'everything', 'every ', 'all the ',
)


def is_stunt_or_untitled(module='', area=''):
    """True for KotOR scripted fighter/ship cutscene stunt modules (`stunt_*`) and `Untitled` placeholder areas."""
    mod = str(module or '').strip().lower()
    ar = str(area or '').strip().lower()
    return mod.startswith('stunt_') or ar == 'untitled'


def is_non_person_speaker(speaker, obj=None, nearby=(), party=()):
    """True when `speaker` is a placeable, door, trigger, terminal, or transition rather than a character."""
    if isinstance(obj, dict):
        kind = str(obj.get('type') or '').strip().lower()
        if kind in _NON_CREATURE_TYPES:
            return True
    clean = ' '.join(str(speaker or '').split()).strip()
    if not clean:
        return True
    low = clean.lower()
    if low in _NON_PERSON_NAMES or low.startswith('to '):
        return True
    # Check live party/nearby objects: if an object with this exact name is non-creature (and no creature shares it)
    saw_non_creature = False
    for p in list(party or ()) + list(nearby or ()):
        if not isinstance(p, dict):
            continue
        pname = ' '.join(str(p.get('name') or '').split()).strip().lower()
        if pname != low:
            continue
        ptype = str(p.get('type') or 'creature').strip().lower()
        if ptype == 'creature':
            return False
        if ptype in _NON_CREATURE_TYPES:
            saw_non_creature = True
    return saw_non_creature


def is_pure_bracket_popup(words):
    """True when `words` consists solely of `[bracketed UI notifications]` with no spoken dialogue outside `[]`."""
    text = str(words or '').strip()
    if not text or '[' not in text:
        return False
    outside = _BRACKET_RE.sub(' ', text).strip(' \t\r\n.,;:-—!?')
    return len(outside) == 0


def is_computer_or_tutorial_line(words, *, by_player=False, include_tutorials=True):
    """True for KotOR computer-terminal menu selections, `[Computer]` actions, and fourth-wall UI tutorials."""
    clean = ' '.join(str(words or '').split()).strip()
    if not clean:
        return True
    low = clean.lower()
    if low.startswith('[computer]') or low in _TERMINAL_EXACT or low == 'computer slicing tutorial':
        return True
    if include_tutorials and any(phrase in low for phrase in _TUTORIAL_PHRASES):
        return True
    if clean == clean.upper() and any(ch.isalpha() for ch in clean) and len(clean) >= 8:
        if any(tok in clean for tok in ('TUTORIAL', 'TERMINAL', 'SYSTEM', 'MENU', 'SCREEN', 'LOCKDOWN')):
            return True
    if by_player and low.startswith(_TERMINAL_VERBS):
        tokens = set(_WORD_RE.findall(low))
        if not (tokens & {'i', 'me', 'my', 'we', 'us', 'our', 'you', 'your', 'please', 'kellar'}):
            if any(noun in low for noun in _TERMINAL_NOUNS):
                return True
    return False


def should_skip_witness_line(speaker, words, *, by_player=False, nearby=(), party=()):
    """True when `Witness.see()` should ignore a game-log line as UI/placeable/computer clutter."""
    if is_non_person_speaker(speaker, nearby=nearby, party=party):
        return True
    if is_pure_bracket_popup(words):
        return True
    if is_computer_or_tutorial_line(words, by_player=by_player, include_tutorials=False):
        return True
    return False


def _content_stems(text, ignore_names=()):
    raw_tokens = _WORD_RE.findall(str(text or '').lower())
    ignored = {str(n).strip().lower() for n in (ignore_names or ()) if n}
    stems = set()
    for tok in raw_tokens:
        tok = tok.strip("'")
        if "'" in tok:
            tok = tok.split("'", 1)[0]
        if len(tok) < 4 or tok in _STOPWORDS or tok in ignored:
            continue
        mapped = _STEM_MAP.get(tok)
        if mapped:
            stems.add(mapped)
            continue
        if len(tok) >= 6 and tok.endswith('ing'):
            tok = tok[:-3]
        elif len(tok) >= 5 and tok.endswith('ed'):
            tok = tok[:-2]
        elif len(tok) >= 5 and tok.endswith('s') and not tok.endswith('ss'):
            tok = tok[:-1]
        mapped = _STEM_MAP.get(tok, tok)
        if len(mapped) >= 4 and mapped not in _STOPWORDS and mapped not in ignored:
            stems.add(mapped)
    return raw_tokens, stems


def near_duplicate_line(reply, history, most=8, ignore_names=()):
    """Detect semantic/content-word paraphrase loops across the companion's recent spoken turns.

    Short lines (< 10 words) are left strictly to exact-match checking so brief functional answers
    ("I'm not a medic, but I patched you up.") never collide with earlier short answers.
    """
    r_words, r_stems = _content_stems(reply, ignore_names=ignore_names)
    if len(r_words) < 10 or len(r_stems) < 3:
        return None
    own = [t for t in (history or ()) if isinstance(t, dict) and t.get('role') == 'assistant'][-most:]
    for prev in reversed(own):
        content = prev.get('content') or ''
        p_words, p_stems = _content_stems(content, ignore_names=ignore_names)
        if len(p_words) < 10 or len(p_stems) < 3:
            continue
        shared = r_stems & p_stems
        if len(shared) < 3:
            continue
        if not any(len(s) >= 5 for s in shared):
            continue
        smaller = min(len(r_stems), len(p_stems))
        union = len(r_stems | p_stems) or 1
        if len(shared) >= 4 and (len(shared) / union >= 0.34 or len(shared) / smaller >= 0.50):
            return content
        if len(shared) >= 3 and len(shared) / smaller >= 0.50:
            return content
    return None


def is_area_loot_order(message):
    """True when `message` asks the companion to search/explore a room or area for containers/gear (multi-target)."""
    if not isinstance(message, str) or not message.strip() or message.lstrip().startswith('['):
        return False
    low = ' '.join(message.lower().split())
    if any(neg in low for neg in ("don't ", 'do not ', 'stop ', 'leave it', 'never mind')):
        return False
    has_verb = any(v in low for v in _SEARCH_VERBS)
    has_scope = any(s in low for s in _AREA_OR_PLURAL)
    return has_verb and has_scope


def unchecked_unlocked_containers(nearby, exclude_ids=()):
    """Return visible unlocked, non-empty containers in `nearby` (excluding corpse bags and `exclude_ids`)."""
    skip = set(exclude_ids or ())
    out = []
    for obj in (nearby or ()):
        if not isinstance(obj, dict):
            continue
        oid = obj.get('id')
        if oid is None or oid in skip:
            continue
        if not obj.get('container') or obj.get('locked') or obj.get('empty'):
            continue
        if str(obj.get('tag') or '').lower() == 'body bag':
            continue
        out.append(obj)
    return out
