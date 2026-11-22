"""How they fight: what they will and will not use, said by them, and what they did use, kept for them.

In a fight the game's own companion brain fights for them (controller._fight_mode). Left to itself it uses whatever
they have. Two things were missing (the limits written down on 2026-11-14): it was nobody's choice, and they did not
know afterwards what they had done.

Their way of fighting is theirs to state, once, and again when what they can do has changed: whether they use their
trained attacks, the Force, and grenades, with a reason in their own voice. The model decides; the game is told what
to hold back (the engine fork's brainholds) and does the rest by its own rules. Their partner's two choices still
stand above it: "plain attacks only" takes the brain off altogether, and "leave the medpacs be" holds healing items.

What the game queued for them during a fight is read from the game and written into their record when it is over.
"""
HOLD = dict(feats=1, powers=2, grenades=4, healing=8)     # the engine's brainholds bits
WAYS = ('feats', 'powers', 'grenades')
WHY_LENGTH = 240
STYLE_SCHEMA = dict(type='object', additionalProperties=False, required=['feats', 'powers', 'grenades', 'why'], properties=dict(
    feats=dict(type='boolean'), powers=dict(type='boolean'), grenades=dict(type='boolean'), why=dict(type='string')))


def clean_style(value):
    """Their stated way of fighting, or None when it is not one. Anything not said plainly is used."""
    if not isinstance(value, dict) or not any(type(value.get(way)) is bool for way in WAYS):
        return None
    style = {way: value.get(way) is not False for way in WAYS}
    style['why'] = ' '.join(str(value.get('why') or '').split())[:WHY_LENGTH]
    return style


def check_style(value):
    style = clean_style(value)
    if style is None:
        raise ValueError('no answer about how they fight')
    return style


def holds(style, heals=True):
    """What the game's brain is told to hold back: what they said they will not use, and healing items when their
    partner has asked them to leave those be."""
    style = style or {}
    return sum(bit for way, bit in HOLD.items() if way in WAYS and style.get(way) is False) + (0 if heals else HOLD['healing'])


def stamp(own, gear):
    """Changes when what they could fight with changes: a new attack or power learned, grenades come by or gone."""
    own = own or {}
    return (tuple(sorted(f.get('id') for f in own.get('feats') or [] if isinstance(f, dict) and type(f.get('id')) is int)),
            tuple(sorted(p.get('id') for p in own.get('powers') or [] if isinstance(p, dict) and type(p.get('id')) is int)),
            any(isinstance(i, dict) and i.get('use') == 'attack' for i in (gear or {}).get('bag') or []))


def style_messages(briefing, can_do, grenades):
    """What they are asked, once, about how they fight. briefing: who they are; can_do: the game's record of them;
    grenades: the names of what they carry that is thrown."""
    system = ('In a fight you do not stop to think: your hands do what you have made a habit of. Say now, as the person '
              'described below, what that habit is. Three things are yours to use or to leave alone:\n'
              '- feats: the trained attacks listed under "WHAT YOU ARE AND CAN DO" (the heavier, faster or more careful '
              'ways of striking or shooting you have learned).\n'
              '- powers: the Force, if the record shows you have any powers. If it shows none, answer true; it changes nothing.\n'
              '- grenades: what you carry that is thrown. They are spent when used and hit everything near where they land.\n'
              'true means you use it whenever it serves; false means you never do, and fight without it. Decide from '
              'what you believe, what you are practised in and what you have lived through, not from what would win '
              'fastest. Most people use what they have trained; leaving something alone should have a reason of yours. '
              'What your fights with those you travel with have taught you, if anything, may change your habit: let it.\n'
              '"why" is one or two sentences in your own voice, as you would say it to the one you travel with. No '
              'numbers and no game terms.\n\n' + briefing + ('\n\n' + can_do if can_do else ''))
    user = ('What you carry that is thrown: ' + (', '.join(grenades) if grenades else 'nothing just now') +
            '.\nHow do you fight?')
    return [dict(role='system', content=system), dict(role='user', content=user)]


def style_line(name, style, powers=True):
    """Their way of fighting as their record keeps it. powers: whether they have any; one with none is not said
    to use the Force (seen in a hidden game, 2026-11-15: the record said they did, and their own reason that
    they did not)."""
    ways = [way for way in WAYS if powers or way != 'powers']
    uses = [dict(feats='their trained attacks', powers='the Force', grenades='grenades')[way] for way in ways if style.get(way)]
    leaves = [dict(feats='their trained attacks', powers='the Force', grenades='grenades')[way] for way in ways if not style.get(way)]
    said = (name + ' settled how they fight: ' + ('they use ' + _and(uses) if uses else 'plain attacks only') +
            ('; they leave ' + _and(leaves) + ' alone' if leaves and uses else '') + '.')
    return said + (' Their reason: "' + style['why'] + '"' if style.get('why') else '')


def _and(parts):
    return parts[0] if len(parts) == 1 else ', '.join(parts[:-1]) + ' and ' + parts[-1]


def named(actions, own, gear, known=None):
    """What the game queued for them, by name: {'feats': set, 'powers': set, 'items': set}. actions: (type, feat id,
    item template, spell id) as the game lists them; own and gear give the names. known: names kept from before,
    for a thing used up since ({template: name})."""
    feats = {f.get('id'): f.get('name') for f in (own or {}).get('feats') or [] if isinstance(f, dict)}
    powers = {p.get('id'): p.get('name') for p in (own or {}).get('powers') or [] if isinstance(p, dict)}
    items = dict(known or {})
    items.update({str(i.get('tpl')).lower(): i.get('name') for i in (gear or {}).get('bag') or [] if isinstance(i, dict) and i.get('tpl') and i.get('name')})
    out = dict(feats=set(), powers=set(), items=set())
    for kind, feat, item, spell in actions or []:
        if feat is not None and feats.get(feat):
            out['feats'].add(feats[feat])
        elif item:
            out['items'].add(items.get(str(item).lower()) or 'something they carried')
        elif spell is not None and powers.get(spell):
            out['powers'].add(powers[spell])
    return out


# What each of the game's trained attacks looks like to someone watching, by the game's own name for it (its improved
# and master forms end the same way). Game data, as the feat names themselves are.
MOVES = (('Critical Strike', 'blows aimed at a weak spot'), ('Power Attack', 'heavy, all-out blows'),
         ('Flurry', 'a flurry of quick blows'), ('Sniper Shot', 'careful shots at a weak spot'),
         ('Power Blast', 'heavy, all-out shots'), ('Rapid Shot', 'quick volleys of shots'))


def move_words(feat):
    """'quick volleys of shots' for Rapid Shot: a trained attack as it looks to someone watching; any other name as
    it is."""
    return next((words for base, words in MOVES if str(feat).endswith(base)), str(feat))


def used_line(name, used, told=False):
    """'In that fight Dessa used Rapid Shot and Frag Grenade.', or '' when nothing but plain attacks was seen. told:
    as it goes into their record, which they read: each trained attack as it looks ('In that fight Dessa used quick
    volleys of shots and Frag Grenade.'). Seen 2026-11-22 on gpt-oss-120b: given the name, they said it."""
    feats = sorted(used.get('feats') or ())
    things = ([move_words(f) for f in feats] if told else feats) + sorted(used.get('powers') or ()) + sorted(used.get('items') or ())
    return f'In that fight {name} used {_and(things)}.' if things else ''
