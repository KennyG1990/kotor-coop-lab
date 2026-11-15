"""Seeing to wounds: what a companion in this game does without being asked.

Found in the gap audit of 2026-11-14: the game's own companions use a medpac when one of the party is badly hurt, and
this one never did. The engine could use an item for them all along; nothing ever asked it to.

It is a reflex and not a decision: a fight does not wait the seconds a model takes to answer. The game says who is
badly hurt and which of the things they carry heal (the engine fork's coopgear marks each with what using it does,
sorted as the game sorts them for its own companions); code only puts the two together. What they did goes into
their record, so that they know of it and can speak of it truthfully.
"""
from .persona import HURT_BADLY

AGAIN = 8        # seconds before anyone is seen to again: the game takes a round to use a thing and show it
HOLD = 4         # seconds they are not walked after their partner once they have gone to use it
BRAIN_WAIT = 6   # seconds a wound is left to the game's brain first, where that fights for them: it sees to wounds too
BODIES = (('leader', False), ('own', True))    # their partner first when both are as badly off


def healing(gear):
    """The things they carry that heal, by the game's own sorting, as it lists them."""
    return [item for item in (gear or {}).get('bag') or [] if isinstance(item, dict) and item.get('use') == 'heal' and item.get('tpl')]


def state_of(body):
    """(how much of their health is left, hp, full) for a body the game shows, or None when it does not say."""
    hp, full = (body or {}).get('hp'), (body or {}).get('maxhp')
    if not all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in (hp, full)) or full <= 0:
        return None
    return hp / full, int(hp), int(full)


def who(context):
    """Who is to be seen to now: dict(own=bool, id, name, hp, full), or None. Someone alive and at or below badly
    hurt; the worse off of the two first, and their partner first when it is even."""
    worst = None
    for key, own in BODIES:
        body = (context or {}).get(key) or {}
        seen = state_of(body)
        if not seen or seen[1] <= 0 or seen[0] > HURT_BADLY or body.get('id') is None:
            continue
        if worst is None or seen[0] < worst[0]:
            worst = (seen[0], dict(own=own, id=body['id'], name=body.get('name') or ('them' if not own else 'you'), hp=seen[1], full=seen[2]))
    return worst[1] if worst else None


def record(name, thing, whom):
    """What goes into their record once the game has taken it."""
    if whom['own']:
        return f"{name} used {thing} on themselves, at {whom['hp']} of {whom['full']} health."
    return f"{name} used {thing} on {whom['name']}, who was at {whom['hp']} of {whom['full']} health."


def cause(thing, whom):
    """Why their partner owes them a little for it."""
    return f"You used {thing} on them when they were at {whom['hp']} of {whom['full']} health."
