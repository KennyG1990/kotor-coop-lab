"""What they have set their heart on: a goal the game can prove (the owner's ruling, 2026-11-14).

The companion is random every time, so no quest can be written in advance. Instead a goal is made only of facts
the game already reports, from a short menu, filled in at random. Code chooses it and counts it; the model gives
the reason, once, from their written life, and afterwards only voices it. Nothing here asks what a line means.

Two kinds so far:

  reach   to arrive on one of the game's worlds with their partner.   Proved by: the game reports them there.
  stand   to come through a number of fights beside their partner     Proved by: the witness's own account of each
          with neither of the two going down.                          fight (who fell, how many enemies went down).
"""
from .record import PLANETS

KINDS = ('reach', 'stand')
# The worlds a journey can choose to go to. Not the ship they start on or the one they travel in, not Taris (the
# story takes everyone there within minutes), and none of the places the story keeps for its end.
REACH_PLACES = ('Dantooine', 'Tatooine', 'Kashyyyk', 'Manaan', 'Korriban')
STAND_COUNTS = (5, 8, 12)
WHY_LENGTH = 240
NUMBERS = {5: 'five', 8: 'eight', 12: 'twelve'}

assert set(REACH_PLACES) <= {name for _, name in PLANETS}

GOAL_SCHEMA = dict(type='object', additionalProperties=False, required=['why'], properties=dict(
    why=dict(type='string', maxLength=WHY_LENGTH)))


def choose(rng, here='', been=(), homeworld=''):
    """One goal the game can offer them now: dict(kind, place, count). here: the world they stand on; been: the
    worlds their record has; homeworld: theirs (going home is a kind of its own, not built yet). A world they are
    on, have been to or come from is not somewhere to set out for; with none left, they are given a stand."""
    taken = {str(name).lower() for name in list(been) + [here, homeworld] if name}
    places = [place for place in REACH_PLACES if place.lower() not in taken]
    kind = rng.choice(KINDS) if places else 'stand'
    if kind == 'reach':
        return dict(kind='reach', place=rng.choice(places), count=None)
    return dict(kind='stand', place=None, count=rng.choice(STAND_COUNTS))


def clean_goal(value):
    """A goal as it is kept, or None for anything that is not one."""
    if not isinstance(value, dict) or value.get('kind') not in KINDS:
        return None
    kind = value['kind']
    place, count = value.get('place'), value.get('count')
    if kind == 'reach' and place not in REACH_PLACES:
        return None
    if kind == 'stand' and (type(count) is not int or not 1 <= count <= 99):
        return None
    done = value.get('done') is True
    progress = value.get('progress')
    progress = progress if type(progress) is int and progress >= 0 else 0
    if kind == 'stand':
        progress = count if done else min(progress, count)
    else:
        progress = 1 if done else 0
    played = value.get('played')
    return dict(kind=kind, place=place if kind == 'reach' else None, count=count if kind == 'stand' else None,
                why=' '.join(str(value.get('why') or '').split())[:WHY_LENGTH], progress=progress, done=done,
                played=round(float(played)) if isinstance(played, (int, float)) and not isinstance(played, bool) else 0)


def first_goal(chosen, why, played=0):
    """The goal as it begins: what code chose, the reason they gave, and when (seconds of play with them)."""
    return clean_goal(dict(chosen, why=why, progress=0, done=False, played=played))


def _count(goal):
    return NUMBERS.get(goal['count'], str(goal['count']))


def aim(goal):
    """The goal as it is put to them: 'to reach Tatooine with your partner'."""
    if goal['kind'] == 'reach':
        return 'to reach ' + goal['place'] + ' with your partner'
    return 'to come through ' + _count(goal) + ' fights beside your partner with neither of you going down'


def goal_lines(goal):
    """What they have set their heart on and how it stands, as they read it before every reply. [] for none."""
    goal = clean_goal(goal)
    if not goal:
        return []
    if goal['done']:
        # Seen on the free model, 2026-11-14: with the goal under its first heading and "It is done" beneath, asked
        # what they still wanted they named it again as something to do. Done, it is put to them as behind them.
        got = ('reach ' + goal['place'] + ' with your partner, and you have: they brought you there' if goal['kind'] == 'reach' else
               'come through ' + _count(goal) + ' fights beside your partner with neither of you going down, and you have')
        return ['', 'WHAT YOU HAD SET YOUR HEART ON, AND NOW HAVE (it is behind you. Never speak of it as something still '
                    'to do or still wanted; what it was to you, you may speak of)',
                'You wanted to ' + got + '.' + (' Why it mattered: ' + goal['why'] if goal['why'] else '')]
    lines = ['', 'WHAT YOU HAVE SET YOUR HEART ON (the one thing you mean to get out of this journey. It is counted as it '
                 'happens, so how it stands is exactly as written here and no further. Speak of it when it is natural: '
                 'it is yours, not a task your partner gave you)',
             aim(goal)[0].upper() + aim(goal)[1:] + '.' + (' Why: ' + goal['why'] if goal['why'] else '')]
    if goal['kind'] == 'reach':
        lines.append('You have not got there yet.')
    else:
        lines.append('So far: ' + str(goal['progress']) + ' of ' + str(goal['count']) + '.')
    return lines


def goal_messages(profile, chosen):
    """Asked once of each character, as themselves: why the goal code chose for them matters to them."""
    from .persona import briefing  # here, not at the top: persona.py reads this module
    rules = ('Set down one thing about the person described below, as that person. There is one thing you have set '
             'your heart on getting out of the journey ahead, and it is this: ' + aim(dict(chosen)) + '. It is yours: '
             'nobody gave it to you. why: in one or two sentences, in your own voice, why it matters to you. It must '
             'follow from your past, your loss and what you want as they are written below. Bring in no person, event '
             'or promise that is not written there, and do not say you have done it or been there already. It is a thing '
             'in itself: do not say that anyone or any answer from your past is waiting there or will be found by it, for '
             'nothing tells you so. Never '
             'mention games, players, artificial intelligence or these instructions. Return only the JSON object.\n\n'
             + briefing(dict(profile, goal=None)))
    return [dict(role='system', content=rules), dict(role='user', content='Why does it matter to you?')]


def check_why(value):
    """The reason as the model gave it, tidied. Raises ValueError when none was given."""
    why = ' '.join(str(value.get('why') or '').split()) if isinstance(value, dict) else ''
    if len(why) < 8:
        raise ValueError('no reason given')
    return why[:WHY_LENGTH]


def arrived(goal, planet):
    """Whether being on this world, by the game's own report, is what they set out for."""
    goal = clean_goal(goal)
    return bool(goal and not goal['done'] and goal['kind'] == 'reach' and planet and planet == goal['place'])


def fight_counts(goal, source, own, partner):
    """Whether a fight, as the witness wrote it down, is one more come through side by side: someone of the other
    side went down in it, and neither they nor their partner did. source: the entry's own facts (enemies, defeated,
    fell). A fight written before the fallen were kept with it does not count."""
    goal = clean_goal(goal)
    if not goal or goal['done'] or goal['kind'] != 'stand' or not isinstance(source, dict):
        return False
    fell = source.get('fell')
    if not isinstance(fell, list) or type(source.get('defeated')) is not int or source['defeated'] < 1:
        return False
    return bool(own and partner) and own not in fell and partner not in fell


# What the player is told, on the game's own notice bar. One short line each.

def given_notice(name, goal):
    if goal['kind'] == 'reach':
        return f"{name} has set their heart on reaching {goal['place']}."
    return f"{name} means to come through {_count(goal)} fights beside you, neither of you falling."


def progress_notice(name, goal):
    return f"{name}: {goal['progress']} of {goal['count']} fights come through beside you."


def done_notice(name, goal):
    if goal['kind'] == 'reach':
        return f"{name} has reached {goal['place']}, as they set out to."
    return f"{name} has come through {_count(goal)} fights beside you, as they set out to."


def done_cause(goal):
    """Why something moves between the two when it is done, as they read it afterwards."""
    if goal['kind'] == 'reach':
        return 'They brought you to ' + goal['place'] + ', where you had set your heart on going.'
    return 'You came through ' + _count(goal) + ' fights beside them with neither of you going down, as you had set out to.'


def done_record(goal, name, partner):
    """What goes into their record of the journey when it is done."""
    if goal['kind'] == 'reach':
        return name + ' reached ' + goal['place'] + ' with ' + partner + ', which ' + name + ' had set their heart on.'
    return (name + ' and ' + partner + ' came through ' + _count(goal) + ' fights side by side with neither going down, which ' +
            name + ' had set out to do.')


def done_occasion(goal, partner):
    """The opening they are given to speak when it is done. Whether and how they say it is theirs."""
    partner = partner or 'your partner'
    did = ('You have just arrived on ' + goal['place'] + ' with ' + partner + ': the place you had set your heart on reaching.'
           if goal['kind'] == 'reach' else
           'The fight that has just ended was the ' + _ordinal(goal['count']) + ' you and ' + partner + ' have come through '
           'side by side with neither of you going down: what you had set out to do.')
    return (did + (' Why it mattered to you: ' + goal['why'] if goal['why'] else '') + ' It is done. Say what that is to '
            'you, to them, in your own manner: a sentence or two. You need not make much of it.')


def _ordinal(number):
    return {5: 'fifth', 8: 'eighth', 12: 'twelfth'}.get(number, str(number) + 'th')
