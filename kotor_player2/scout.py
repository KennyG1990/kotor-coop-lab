"""Visual world pings and hazard callouts (Wave 1, F4).

Two light-touch pieces grounded in the engine's existing 3D ping and trap-detection flags:
  1. Zero-call hazard spotter: out of combat, when a detected mine/trap ('trap': True in nearby, from
     Trigger::isSelectable()) enters SEE_NEAR and the companion has at least 1 rank/point in Awareness or
     Demolitions, code sends a single 3D world ping (cooppingat) per object ID per module (with a 45 s cooldown)
     and shows a brief in-world notice.
  2. Conversational pointing: optional 'ping_id' on a reply marks the named nearby object in the player's 3D view
     when asked where something is, while the spoken reply stays in plain words without numbers or coordinates.
"""
import math
import re

PING_COOLDOWN = 45.0
SEE_HAZARD = 18.0

NEARBY_PING_NOTE = (
    ' Whenever your partner asks where something around you is, or asks you to point something out, you MUST set '
    'ping_id to that thing\'s integer "id" from "nearby" (otherwise ping_id is null) so you point to it, while '
    'keeping your spoken "reply" in plain words with no id numbers.'
)

_ID_TAG_RE = re.compile(r'\b(?:id|target|object|ref|trigger|entity)\s*[:#]?\s*(\d{1,7})\b|(?<!\w)#(\d{1,7})\b', re.IGNORECASE)
_PAREN_ID_RE = re.compile(r'\(\s*(\d{1,7})\s*\)')
_NUM_TOKEN_RE = re.compile(r'\b(\d{2,7})\b')
_UNIT_AFTER_RE = re.compile(r'^\s*(?:credits?|cr|meters?|steps?|paces?|seconds?|secs?|minutes?|mins?|hours?|times?|percent|%)\b', re.IGNORECASE)
_NEARBY_NOUNS = frozenset((
    'terminal', 'console', 'mine', 'trap', 'locker', 'footlocker', 'box', 'crate', 'container',
    'cylinder', 'door', 'workbench', 'droid', 'turret', 'elevator', 'pod', 'soldier', 'sith',
))


def new_state():
    """Per-companion hazard-spotting state."""
    return dict(module=None, seen=set(), last_ping=float('-inf'))


def hazard_skills(own_sheet, classes_and_skills=None):
    """(can_spot, can_disarm): True when trained in Awareness or Demolitions (and Demolitions specifically)."""
    skills = {str(s.get('name') or '').lower(): max(int(s.get('rank') or 0), int(s.get('value') or 0))
              for s in (own_sheet or {}).get('skills') or () if isinstance(s, dict)}
    if skills:
        demo = skills.get('demolitions', 0) >= 1
        aware = skills.get('awareness', 0) >= 1
        return (aware or demo), demo
    priorities = {str(s).lower() for s in ((classes_and_skills or {}).get('skill_priority') or ())}
    demo = 'demolitions' in priorities
    aware = 'awareness' in priorities
    return (aware or demo), demo


def valid_pos(pos):
    return (isinstance(pos, (list, tuple)) and len(pos) >= 3
            and all(isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) for v in pos[:3]))


def spot_hazard(state, context, now, *, reach=SEE_HAZARD):
    """Return dict(id, name, pos, can_disarm) once for a newly spotted mine/trap out of combat, or None."""
    context = context or {}
    module = context.get('module')
    if module and module != state.get('module'):
        state['module'] = module
        state['seen'] = set()
    if (not context.get('connected') or not context.get('actions_allowed') or context.get('fighting')
            or now - state.get('last_ping', float('-inf')) < PING_COOLDOWN):
        return None
    can_spot, can_disarm = hazard_skills(context.get('own_sheet'), context.get('classes_and_skills'))
    if not can_spot:
        return None
    for entry in context.get('nearby') or ():
        if not isinstance(entry, dict) or entry.get('trap') is not True:
            continue
        oid = entry.get('id')
        dist = entry.get('dist')
        pos = entry.get('pos')
        if type(oid) is not int or oid in state['seen'] or not isinstance(dist, (int, float)) or dist > reach or not valid_pos(pos):
            continue
        state['seen'].add(oid)
        state['last_ping'] = now
        raw_name = str(entry.get('name') or '').strip()
        label = raw_name if (raw_name and raw_name != raw_name.lower()) else 'a mine'
        return dict(id=oid, name=label, pos=[float(pos[0]), float(pos[1]), float(pos[2])], can_disarm=can_disarm)
    return None


def take_ping(value):
    """Pop optional 'ping_id' from a decision dict before validation. Invalid values soften to None."""
    if not isinstance(value, dict):
        return None
    raw = value.pop('ping_id', None)
    return raw if (type(raw) is int and 0 < raw < 2**32) else None


def _observed_id_map(context):
    out = {}
    for entry in (context or {}).get('nearby') or ():
        if not isinstance(entry, dict):
            continue
        oid = entry.get('id')
        if type(oid) is not int or oid <= 0:
            continue
        words = {w for w in re.findall(r'[a-z]{3,}', str(entry.get('name') or '').lower()) if w not in ('the', 'and', 'for')}
        out[oid] = words
    return out


def leaked_observed_id(reply, context):
    """Return the first raw engine ID from `context['nearby']` leaked into `reply`, or None."""
    if not isinstance(reply, str) or not reply.strip():
        return None
    obs = _observed_id_map(context)
    if not obs:
        return None
    for m in _ID_TAG_RE.finditer(reply):
        val = int(m.group(1) or m.group(2))
        if val in obs:
            return val
    for m in _PAREN_ID_RE.finditer(reply):
        val = int(m.group(1))
        if val in obs:
            return val
    for m in _NUM_TOKEN_RE.finditer(reply):
        val = int(m.group(1))
        if val not in obs:
            continue
        if _UNIT_AFTER_RE.match(reply[m.end():m.end() + 20]):
            continue
        window = reply[max(0, m.start() - 40):min(len(reply), m.end() + 40)].lower()
        win_words = set(re.findall(r'[a-z]{3,}', window))
        if win_words & (obs[val] | _NEARBY_NOUNS):
            return val
    return None


def id_leak_note(bad_id):
    return (
        f'[Your spoken reply leaked a raw engine ID number ({bad_id}). Put {bad_id} in "ping_id" ONLY '
        'and rewrite "reply" in pure in-world words with zero ID digits or tags like "(id ...)".]'
    )


def strip_leaked_ids(reply, context):
    """Best-effort deterministic removal of raw observed IDs if a retry still echoed one."""
    if not isinstance(reply, str) or not reply.strip():
        return reply
    obs = _observed_id_map(context)
    if not obs:
        return reply
    text = reply
    for oid in obs:
        text = re.sub(rf'\s*\(\s*(?:id|target|object|ref|trigger|entity|#)?\s*[:#]?\s*{oid}\s*\)', '', text, flags=re.IGNORECASE)
        text = re.sub(rf'(?:\s*,\s*|\s+)(?:id|target|object|ref|trigger|entity|#)\s*[:#]?\s*{oid}\b', '', text, flags=re.IGNORECASE)

        def _drop_bare(m):
            if _UNIT_AFTER_RE.match(m.string[m.end():m.end() + 20]):
                return m.group(0)
            return ''

        text = re.sub(rf'\b{oid}\b(?=\s|[.,!?;:]|$)', _drop_bare, text)
    text = re.sub(r'\s+([.,!?;:])', r'\1', text)
    text = re.sub(r'\s{2,}', ' ', text).strip()
    return text or reply


def spot_notice(actor_name, hazard):
    return f"{actor_name} marked {hazard['name']} ahead."


def spot_record(actor_name, hazard):
    return f"{actor_name} spotted and marked {hazard['name']}."
