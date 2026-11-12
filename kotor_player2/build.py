"""The companion's build: turning what it wants at a new level into a choice the game accepts.

The model says what it would like; this code makes it legal. It works from the options the
engine reports (points, costs, caps, how many feats, which are candidates) and never offers
the host anything outside them. The host still checks the result against the game's own rules.
"""
import re

ABILITIES = ('Strength', 'Dexterity', 'Constitution', 'Intelligence', 'Wisdom', 'Charisma')
SKILL_NAMES = dict(computeruse='Computer Use', demolitions='Demolitions', stealth='Stealth', awareness='Awareness',
                   persuade='Persuade', repair='Repair', security='Security', treatinjury='Treat Injury')


def parse_choice(text):
    """'c1|a-1|s0:1,5:2|f12|p' as dict(clazz, ability, skills {id: ranks}, feats [ids], powers [ids])."""
    match = re.fullmatch(r'c(-?\d+)\|a(-?\d+)\|s([\d:,]*)\|f([\d,]*)\|p([\d,]*)', text or '')
    if not match:
        raise ValueError('Not a level-up choice: ' + str(text)[:60])
    skills = {}
    for part in filter(None, match.group(3).split(',')):
        skill, _, ranks = part.partition(':')
        skills[int(skill)] = int(ranks)
    return dict(clazz=int(match.group(1)), ability=int(match.group(2)), skills=skills,
                feats=[int(x) for x in match.group(4).split(',') if x],
                powers=[int(x) for x in match.group(5).split(',') if x])


def format_choice(clazz, ability, skills, feats, powers):
    return ('c%d|a%d|s%s|f%s|p%s' % (clazz, ability, ','.join(f'{k}:{v}' for k, v in sorted(skills.items()) if v > 0),
                                      ','.join(str(f) for f in feats), ','.join(str(p) for p in powers)))


def legal_level_choice(options, picked=None):
    """(choice text for the host, summary for people) from the engine's options and the companion's picks.

    picked: dict(ability, skills [{id, ranks}], feats [ids], powers [ids]) as the model returned it, or
    None to take the game's Recommended picks. Anything not allowed is dropped; anything left
    unspent is spent the way the game recommends, so no point or pick is wasted.
    """
    recommended = parse_choice(options['recommended'])
    wanted = picked if isinstance(picked, dict) else {}
    used_theirs = False

    ability = -1
    if options['ability']['due']:
        ask = wanted.get('ability')
        if type(ask) is int and 0 <= ask <= 5:
            ability, used_theirs = ask, True
        else:
            ability = recommended['ability'] if 0 <= recommended['ability'] <= 5 else 0

    by_id = {s['id']: s for s in options['skills']['list']}
    points = int(options['skills']['points'])
    ranks = {}

    def raise_skill(skill_id):
        nonlocal points
        skill = by_id.get(skill_id)
        if not skill:
            return False
        if skill['cost'] > points or skill['rank'] + ranks.get(skill_id, 0) + 1 > skill['cap']:
            return False
        points -= skill['cost']
        ranks[skill_id] = ranks.get(skill_id, 0) + 1
        return True

    for entry in wanted.get('skills') or []:
        if isinstance(entry, dict) and type(entry.get('id')) is int and type(entry.get('ranks')) is int:
            for _ in range(max(0, min(entry['ranks'], 10))):
                if raise_skill(entry['id']):
                    used_theirs = True
    for skill_id, count in recommended['skills'].items():
        for _ in range(count):
            raise_skill(skill_id)
    for skill in sorted(by_id.values(), key=lambda s: (s['cost'], s['id'])):
        while raise_skill(skill['id']):
            pass

    def take(kind):
        nonlocal used_theirs
        allowed = [c['id'] for c in options[kind]['candidates']]
        count = int(options[kind]['choices'])
        chosen = []
        for pick in wanted.get(kind) or []:
            if type(pick) is int and pick in allowed and pick not in chosen and len(chosen) < count:
                chosen.append(pick)
                used_theirs = True
        for pick in recommended[kind] + allowed:
            if len(chosen) >= count:
                break
            if pick in allowed and pick not in chosen:
                chosen.append(pick)
        return chosen

    feats, powers = take('feats'), take('powers')
    names = {kind: {c['id']: c.get('name') or f'#{c["id"]}' for c in options[kind]['candidates']} for kind in ('feats', 'powers')}
    summary = dict(
        level=options['level'], theirs=used_theirs,
        ability=ABILITIES[ability] if ability >= 0 else None,
        skills={SKILL_NAMES.get(by_id[k]['name'], by_id[k]['name']): v for k, v in sorted(ranks.items())},
        feats=[names['feats'][f] for f in feats], powers=[names['powers'][p] for p in powers])
    return format_choice(options['class'], ability, ranks, feats, powers), summary


def level_line(summary):
    """'Level 3: Power Attack; Repair +1, Awareness +1.' for the panel and the record."""
    parts = []
    if summary['ability']:
        parts.append(summary['ability'] + ' +1')
    parts += summary['feats'] + summary['powers']
    if summary['skills']:
        parts.append(', '.join(f'{name} +{count}' for name, count in summary['skills'].items()))
    return f"Level {summary['level']}: " + ('; '.join(parts) if parts else 'nothing to choose') + '.'


def level_request(options, short=160):
    """The options as the model reads them: what there is to choose from, and the limits."""
    skills = options['skills']
    lines = [f"You are becoming level {options['level']} ({options['className']})."]
    if options['ability']['due']:
        lines.append('ABILITY: raise one by 1. ' + ', '.join(f"{a['id']}={a['name']} ({a['score']})" for a in options['ability']['scores']))
    else:
        lines.append('ABILITY: none this level; answer null.')
    lines.append(f"SKILLS: {skills['points']} point(s). Each rank costs the points shown and cannot pass its cap.")
    lines += [f"  id {s['id']} {SKILL_NAMES.get(s['name'], s['name'])}: rank {s['rank']}, cost {s['cost']}, cap {s['cap']}"
              for s in skills['list']]
    for kind, label in (('feats', 'FEATS'), ('powers', 'FORCE POWERS')):
        count = options[kind]['choices']
        if not count:
            lines.append(f'{label}: none this level; answer an empty list.')
            continue
        lines.append(f'{label}: choose {count} by id.')
        lines += [f"  id {c['id']} {c.get('name') or 'unnamed'}: {' '.join((c.get('description') or '').split())[:short]}"
                  for c in options[kind]['candidates']]
    return '\n'.join(lines)


# ---- Equipment: what they carry, what they wear, and changes the game allows

SLOT_NAMES = {0: 'head', 1: 'body', 3: 'hands', 4: 'main hand', 5: 'off hand', 7: 'left arm', 8: 'right arm',
              9: 'implant', 10: 'belt'}
# Body and main hand first: what may go in the off hand depends on the main hand.
SLOT_ORDER = (1, 4, 5, 0, 3, 7, 8, 9, 10)


def worn(gear):
    """{slot: item} for what they have on."""
    return {s['slot']: s['item'] for s in gear.get('slots', []) if s.get('item')}


def wearable(gear):
    """The carried items that can go somewhere, one per kind, in the order the model is shown them (from 1)."""
    seen, out = set(), []
    for item in gear.get('bag', []):
        if item.get('slots') and item['tpl'] not in seen:
            seen.add(item['tpl'])
            out.append(item)
    return out


def gear_stamp(gear):
    """Changes when what they could wear or do wear changes; using up a medpac does not change it."""
    return (tuple(sorted(i['tpl'] for i in wearable(gear))),
            tuple(sorted((slot, item['tpl']) for slot, item in worn(gear).items())))


def gear_request(gear, short=200):
    """Their equipment as the model reads it."""
    has = worn(gear)
    lines = ['WHAT YOU HAVE ON']
    for slot in SLOT_ORDER:
        item = has.get(slot)
        lines.append(f"  slot {slot} {SLOT_NAMES[slot]}: " + (
            f"{item['name']} - {' '.join((item.get('description') or '').split())[:short]}" if item else 'nothing'))
    lines.append('WHAT YOU CARRY AND COULD PUT ON')
    for number, item in enumerate(wearable(gear), 1):
        fits = ', '.join(f'{s} {SLOT_NAMES[s]}' for s in item['slots'] if s in SLOT_NAMES)
        lines.append(f"  item {number} {item['name']} (fits slot {fits}): "
                     f"{' '.join((item.get('description') or '').split())[:short]}")
    cannot = [i for i in gear.get('bag', []) if not i.get('slots') and i.get('cannot')]
    if cannot:
        lines.append('WHAT YOU CARRY BUT CANNOT USE')
        lines += [f"  {i['name']}: {i['cannot']}" for i in cannot]
    return '\n'.join(lines)


def legal_gear_changes(gear, picked):
    """[dict(slot, tpl, name)] from the model's picks: only carried items, only where the game lets them go.
    picked: dict(changes=[{slot, item}]) where item is the number shown to the model, or 0 to take off
    what is there. tpl None means take off. The host still judges each change."""
    items, has = wearable(gear), worn(gear)
    out, used = [], set()
    for change in (picked or {}).get('changes') or []:
        if not isinstance(change, dict) or type(change.get('slot')) is not int or type(change.get('item')) is not int:
            continue
        slot, number = change['slot'], change['item']
        if slot not in SLOT_NAMES or slot in used:
            continue
        if number == 0:
            # Nobody is left without clothes, and there is nothing to take off an empty slot.
            if slot != 1 and slot in has:
                used.add(slot)
                out.append(dict(slot=slot, tpl=None, name=has[slot]['name']))
            continue
        if not 1 <= number <= len(items):
            continue
        item = items[number - 1]
        if slot not in item['slots'] or (slot in has and has[slot]['tpl'] == item['tpl']):
            continue
        if any(c['tpl'] == item['tpl'] for c in out) and item.get('stack', 1) < 2 and \
                sum(1 for i in gear.get('bag', []) if i['tpl'] == item['tpl']) < 2:
            continue  # one item cannot be in two places
        used.add(slot)
        out.append(dict(slot=slot, tpl=item['tpl'], name=item['name']))
    return sorted(out, key=lambda c: SLOT_ORDER.index(c['slot']))[:5]


def plain_gear_changes(gear):
    """Without a mind to ask: put something on where there is nothing (clothes, a weapon). Never swaps."""
    has, out = worn(gear), []
    for slot in (1, 4):
        if slot not in has:
            item = next((i for i in wearable(gear) if slot in i['slots']), None)
            if item:
                out.append(dict(slot=slot, tpl=item['tpl'], name=item['name']))
    return out


def gear_line(done):
    """'Blaster Pistol in main hand; took off Combat Suit.' for the panel and the record."""
    return '; '.join((f"{c['name']} in {SLOT_NAMES[c['slot']]}" if c['tpl'] else f"took off {c['name']}") for c in done) + '.'
