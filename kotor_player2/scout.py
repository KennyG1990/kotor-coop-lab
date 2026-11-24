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

PING_COOLDOWN = 45.0
SEE_HAZARD = 18.0

NEARBY_PING_NOTE = (
    ' Whenever your partner asks where something around you is, or asks you to point something out, you MUST set '
    'ping_id to that thing\'s integer "id" from "nearby" (otherwise ping_id is null) so you point to it, while '
    'keeping your spoken "reply" in plain words with no id numbers.'
)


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


def spot_notice(actor_name, hazard):
    return f"{actor_name} marked {hazard['name']} ahead."


def spot_record(actor_name, hazard):
    return f"{actor_name} spotted and marked {hazard['name']}."
