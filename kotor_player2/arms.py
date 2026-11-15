"""What they fight with, and whether a thing they might learn or hold fits it.

The owner, 2026-11-15: "I don't want to have my companion making dumb choices that don't make sense, speccing into
swords and guns and using neither." A run from level 1 to 20 had shown it: a weapon feat for a pistol and another
for a rifle, and the attacks they actually use never improved. They were choosing blind: nothing told them which
feat goes with which weapon, or what is in their hand.

Everything here is the game's own tables (the engine fork's coopfightfacts: which feats are ways of striking in
close or of shooting, what each feat follows, and for each kind of weapon its focus, specialisation and required
feats) put beside the game's own record of what they hold and carry. The model still chooses. Code only marks
each thing with what it is for, and keeps out a feat for a weapon they do not have: that one is not a choice, it
is a mistake nobody would make with the facts in front of them.
"""
from .build import worn

HANDS = (4, 5)


def tables(facts):
    """The game's tables, indexed: dict(feat={id: row}, kind={base item: row})."""
    facts = facts if isinstance(facts, dict) else {}
    return dict(feat={f['id']: f for f in facts.get('feats') or [] if isinstance(f, dict) and type(f.get('id')) is int},
                kind={k['base']: k for k in facts.get('kinds') or [] if isinstance(k, dict) and type(k.get('base')) is int})


def weapons(gear, t):
    """(what is in their hands, what else they carry that is a weapon), each a list of (item, its kind row)."""
    def kind(item):
        row = t['kind'].get(item.get('baseItem')) if isinstance(item, dict) else None
        return row if row and row.get('weapon') else None
    has = worn(gear or {})
    held = [(has[slot], kind(has[slot])) for slot in HANDS if slot in has and kind(has[slot])]
    carried = [(item, kind(item)) for item in (gear or {}).get('bag') or [] if kind(item)]
    return held, carried


def how(row):
    return 'shoots' if row.get('ranged') else 'for striking in close'


def owned(own):
    return {f.get('id'): f.get('name') for f in (own or {}).get('feats') or [] if isinstance(f, dict)}


def feat_notes(options, facts, own, gear):
    """({feat id: what it is for, in a few words}, the ids that are for a weapon they do not have) for the feats
    offered at a level. With no weapon at all, held or carried, nothing is kept out: there is nothing yet to fit."""
    t = tables(facts)
    held, carried = weapons(gear, t)
    have = owned(own)
    notes, wasted = {}, set()
    for candidate in ((options or {}).get('feats') or {}).get('candidates') or []:
        feat_id = candidate.get('id')
        row = t['feat'].get(feat_id) or {}
        parts = []
        before = [have[b] for b in row.get('after') or [] if have.get(b)]
        if before:
            parts.append('the next step of ' + ' and '.join(before) + ', which you have')
        focus = [k for k in t['kind'].values() if k.get('weapon') and feat_id in (k.get('focus'), k.get('spec'))]
        needs = [k for k in t['kind'].values() if k.get('weapon') and feat_id in (k.get('needs') or [])]
        kinds = focus or needs
        if kinds:
            bases = {k['base'] for k in kinds}
            in_hand = [item for item, kind in held if kind['base'] in bases]
            in_pack = [item for item, kind in carried if kind['base'] in bases]
            if in_hand:
                parts.append(f"for the {in_hand[0]['name']} in your hand")
            elif in_pack:
                parts.append(f"for the {in_pack[0]['name']} you carry but do not hold")
                if focus and held:
                    wasted.add(feat_id)     # sharpening a weapon they are not using, with another in their hand
            else:
                parts.append('for a kind of weapon you do not have')
                if held or carried:
                    wasted.add(feat_id)
        elif row.get('use') in ('melee', 'ranged'):
            ranged = row['use'] == 'ranged'
            said = 'a way of shooting' if ranged else 'a way of striking in close'
            if any(bool(kind.get('ranged')) == ranged for _, kind in held) or (not ranged and not held):
                said += ', which suits what is in your hand' if held else ', which suits bare hands'
            elif any(bool(kind.get('ranged')) == ranged for _, kind in carried):
                said += '; you carry a weapon for it but do not hold it'
            else:
                said += '; you have no weapon it works with'
                if held or carried:
                    wasted.add(feat_id)
            parts.append(said)
        if parts:
            notes[feat_id] = '; '.join(parts)
    return notes, wasted


def fight_now(facts, own, gear, used=()):
    """'HOW YOU FIGHT NOW': what is in their hands, what else they carry to fight with, which of their trained
    attacks go with it, and what they used in their last fights. '' when the game's tables are not to be had."""
    t = tables(facts)
    if not t['kind'] and not t['feat']:
        return ''
    held, carried = weapons(gear, t)
    lines = ['HOW YOU FIGHT NOW (the game\'s own record)']
    lines.append('  In your hands: ' + (', '.join(f"{item['name']} ({how(kind)})" for item, kind in held) if held else 'nothing'))
    if carried:
        lines.append('  You also carry: ' + ', '.join(f"{item['name']} ({how(kind)})" for item, kind in carried[:5]))
    attacks = []
    for feat_id, name in owned(own).items():
        use = (t['feat'].get(feat_id) or {}).get('use')
        if use in ('melee', 'ranged'):
            ranged = use == 'ranged'
            fits = any(bool(kind.get('ranged')) == ranged for _, kind in held) or (not ranged and not held)
            attacks.append(f"{name} ({'shooting' if ranged else 'in close'}; " + ('goes with what you hold' if fits else 'does not go with what you hold') + ')')
    if attacks:
        lines.append('  Your trained attacks: ' + ', '.join(attacks))
    if used:
        lines.append('  ' + ' '.join(used[-3:]))
    lines.append('  A feat marked as for a weapon you do not have, or for one you carry while another is in your hand, cannot be '
                 'taken now. Get better at what you fight with; if you mean to fight another way, change what you hold first.')
    return '\n'.join(lines)


def gear_notes(facts, own, gear):
    """{item template: what it is for and what training they have for it} for the weapons they hold or carry."""
    t = tables(facts)
    have = owned(own)
    held, carried = weapons(gear, t)
    notes = {}
    for item, kind in held + carried:
        parts = [how(kind)]
        trained = [have[f] for f in (kind.get('focus'), kind.get('spec')) if have.get(f)]
        if trained:
            parts.append('you have ' + ' and '.join(trained))
        attacks = [name for feat_id, name in have.items()
                   if (t['feat'].get(feat_id) or {}).get('use') == ('ranged' if kind.get('ranged') else 'melee')]
        parts.append('your trained attacks that go with it: ' + (', '.join(sorted(attacks)) if attacks else 'none'))
        notes[str(item.get('tpl')).lower()] = '; '.join(parts)
    return notes
