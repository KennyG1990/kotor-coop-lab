"""What a reply is told: only what bears on the line, found by meaning.

The owner, 2026-11-15: retrieval was meant "so that when we were prompting the model, we weren't giving it everything
all at the same time ... only relevant information". Measured on his own companion that day: of about 13,200
characters a reply was sent, the memories found by meaning were 407; the rules (7,714) and the rest went in whole,
every time, whatever had been said.

Now a few rules that make them who they are go every time. Each of the rest is for a kind of moment, described in a
sentence; the player's line is set beside those sentences by meaning (the same embeddings as memory recall), and the
closest are sent. The game's own facts add what they must: in a fight, the rules for fighting; on a job, the rules for
jobs; asked to do something, the rules for doing. No word lists. If the meaning cannot be found (no embeddings, a
fault), everything is sent, as before.
"""
import math

# What each situational rule is for, as the line it would serve. Compared by meaning, never by words.
FOR = dict(
    party='Talking about the other people travelling with us, the companions in the party, who they are and what you think of them.',
    self='Asking what you can do or how good you are: your skills, training, feats, Force powers, whether you could pick a lock, '
         'slice a computer, heal someone or fight.',
    loot='A chest, footlocker, locker or crate: what is inside, searching it, opening it, taking what is in it.',
    gear='Weapons, armour or equipment: what you have on or carry, putting something on, taking it off, an item handed to you.',
    discipline='How you fight: your weapon of choice, your fighting style, the Force in a fight, light side and dark side powers.',
    nearby='Things or people around us, going over to something, a door, where something is, what you can see in the room.',
    then='Doing several things in a row: go over there and then do this, a plan of steps.',
    task='Taking on a job that goes on: search the whole area, try every door, keep at something until it is done.',
    fighting='A fight going on, enemies, attacking someone, staying alive in combat.',
    hand_back='Asking you for an item back, or you giving something to your partner.',
    use_skill='Picking a lock, slicing a terminal, repairing a droid or machine, disarming a mine.',
    build='Your class, how you grow, what you learn at a new level, changing your skills or build.',
)
MOST = 4            # situational rules chosen by meaning, at most
FLOOR = 0.20        # and only those at least this close to the line
CARRY = ('self', 'gear', 'hand_back', 'discipline', 'use_skill', 'loot', 'build')   # rules that need their sheet and pack in front of them
_vectors = {}


def _unit(values):
    norm = math.sqrt(sum(v * v for v in values)) or 1.0
    return [v / norm for v in values]


def by_meaning(line, embed):
    """The situational rules closest in meaning to the line: a set of keys, or None when meaning cannot be had."""
    if embed is None or not isinstance(line, str) or not line.strip():
        return None
    try:
        missing = [key for key in FOR if key not in _vectors]
        if missing:
            for key, vector in zip(missing, embed([FOR[key] for key in missing])):
                _vectors[key] = _unit(vector)
        query = _unit(embed([line[:600]])[0])
    except Exception:
        return None
    scored = sorted(((sum(a * b for a, b in zip(query, _vectors[key])), key) for key in FOR), reverse=True)
    return {key for score, key in scored[:MOST] if score >= FLOOR}


def by_facts(context, reading, task_on):
    """What the game's own facts call for, whatever was said."""
    context, reading = context or {}, reading or {}
    keys = set()
    if context.get('fighting'):
        keys |= {'fighting', 'discipline'}
    if task_on:
        keys |= {'task', 'then', 'nearby'}
    if reading.get('ask') not in (None, 'none') or reading.get('attempt') in ('direct', 'pressure'):
        keys |= {'nearby', 'then', 'self'}           # asked to do something: what is around, how to go about it, whether they can
    return keys


def chosen(meaning, context, reading, task_on):
    """The keys to send, or None for all of them."""
    if meaning is None:
        return None
    keys = set(meaning) | by_facts(context, reading, task_on)
    if keys & set(CARRY):
        keys.add('sheet')
    return keys
