"""Loyalty moments (approved idea 7, 2026-11-16): trust you can feel in a fight.

Trusted far enough (the trust at which they may tell their secret), they may throw themselves at whoever is on their
partner when their partner is badly hurt, taking the danger on themselves. Trusting them little, they may hang back a
moment when a fight begins at their partner's side, deciding whether it is their fight. Whether they are that kind of
person is theirs: asked once each time trust carries them into one of those bands, with a reason in their own voice.
Code carries it out as a reflex, because a fight does not wait the seconds a model takes, and writes what was done
into their record. Winning them back is earning their trust again: out of the low band, they no longer hang back.

The owner's ruling of 2026-11-12 stands: the companion cannot leave the party. Hanging back is a few seconds.
"""
from .persona import HURT_BADLY
from .profile import LOW_TRUST, TRUST_TO_TELL

BANDS = ('low', 'middle', 'high')
WHY_LENGTH = 240
GUARD_AGAIN = 10        # seconds before they go for someone on their partner again
GUARD_HOLD = 5          # seconds the game's own fight brain is off duty while they go for that one
HANG_BACK = 4           # seconds they hang back as a fight begins
HANG_BACK_CHANCE = 0.5  # of the fights they could hang back in, about half
STANCE_SCHEMA = dict(type='object', additionalProperties=False, required=['yes', 'why'], properties=dict(
    yes=dict(type='boolean'), why=dict(type='string')))


def band(trust):
    """Which band of trust they are in: 'low', 'middle' or 'high'."""
    if type(trust) is not int:
        return 'middle'
    return 'high' if trust >= TRUST_TO_TELL else 'low' if trust < LOW_TRUST else 'middle'


def stance_messages(briefing, which, partner, trust):
    """What they are asked on coming into the high or the low band."""
    partner = partner or 'your partner'
    if which == 'high':
        question = (f'You have come to trust {partner} (trust {trust} of 100). In a fight, if {partner} were badly hurt '
                    f'and someone were on them, would you throw yourself at whoever it was, taking the danger on '
                    f'yourself? Trusting someone is not the same as risking your life for them; answer as the person '
                    f'you are.')
    else:
        question = (f'You trust {partner} little (trust {trust} of 100). When a fight begins at their side, do you hang '
                    f'back a moment, deciding whether this is your fight, before you join it? You will join it either '
                    f'way, and you do not leave them; answer as the person you are.')
    return [dict(role='system', content=(
        briefing + '\n\n' + question + ' yes: true or false. why: one or two sentences in your own voice, as you would '
        'say it to them. No numbers and no game terms.')),
        dict(role='user', content='Would you?')]


def check_stance(value):
    if not isinstance(value, dict) or type(value.get('yes')) is not bool:
        raise ValueError('No answer.')
    return dict(yes=value['yes'], why=' '.join(str(value.get('why') or '').split())[:WHY_LENGTH])


def stance_line(name, partner, which, stance):
    """What goes into their record when they have settled it."""
    partner = partner or 'their partner'
    if which == 'high':
        said = (f'{name} trusts {partner} enough now to throw themselves at whoever is on {partner} when {partner} is badly hurt.'
                if stance['yes'] else f'{name} trusts {partner} now, but would not throw themselves into harm for them.')
    else:
        said = (f'{name} trusts {partner} so little that they hang back a moment when a fight begins at {partner}\'s side.'
                if stance['yes'] else f'{name} trusts {partner} little, but does not hang back when a fight begins.')
    return said + (' Their reason: "' + stance['why'] + '"' if stance.get('why') else '')


def stance_brief(profile):
    """What they read before every reply about it; '' when nothing is settled for the band they are in."""
    stance = profile.get('loyalty')
    bond = profile.get('bond') or {}
    if not isinstance(stance, dict) or stance.get('band') != band(bond.get('trust')) or stance.get('band') == 'middle':
        return ''
    if stance['band'] == 'high':
        habit = ('When your partner is badly hurt and someone is on them, you throw yourself at whoever it is.'
                 if stance.get('yes') else 'You trust your partner, but you would not throw yourself into harm for them.')
    else:
        habit = ('When a fight begins at your partner\'s side you hang back a moment before you join it.'
                 if stance.get('yes') else 'You trust your partner little, but you do not hang back in a fight.')
    return 'IN A FIGHT, BY HOW FAR YOU TRUST YOUR PARTNER (yours; you know you do this)\n' + habit + (
        ' Why: ' + stance['why'] if stance.get('why') else '')


def on_partner(host_state, leader):
    """Who is on their partner now, by the game: those near who are attacking the partner and are alive, nearest to
    the partner first. leader: the partner as the context shows them (id, pos, hp, maxhp)."""
    if not isinstance(leader, dict) or leader.get('id') is None:
        return []
    found = []
    for obj in (host_state or {}).get('nearby') or []:
        if not isinstance(obj, dict) or obj.get('attackTarget') != leader['id'] or obj.get('dead') or obj.get('id') is None:
            continue
        found.append((_far(obj.get('pos'), leader.get('pos')), obj))
    return [obj for _, obj in sorted(found, key=lambda pair: pair[0])]


def badly_hurt(body):
    hp, full = (body or {}).get('hp'), (body or {}).get('maxhp')
    if not all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in (hp, full)) or full <= 0:
        return False
    return 0 < hp <= full * HURT_BADLY


def _far(a, b):
    try:
        return ((a[0] - b[0]) ** 2 + (a[1] - b[1]) ** 2) ** 0.5
    except (TypeError, IndexError):
        return float('inf')


def guard_record(name, enemy, partner):
    return f'{name} threw themselves at {enemy}, who was on {partner} when {partner} was badly hurt.'


def guard_cause(enemy):
    return f'They threw themselves at {enemy}, who was on you when you were badly hurt.'


def hang_back_record(name, partner):
    return f'{name} hung back a moment when the fight began at {partner}\'s side, then joined it.'
