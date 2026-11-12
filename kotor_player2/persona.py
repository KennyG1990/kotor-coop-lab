"""Who the companion is: creation choices, the sheet's schema, and the briefing the model reads.

Original text and rules only. Nothing here is taken from the game's files.
"""
import random
import re

from .profile import CLASSES, NAME_PATTERN, SHEET_LISTS, SHEET_TEXT

# What an ordinary person in the galaxy knows when the story begins. Deliberately no more.
ERA = (
    'The time is the Old Republic, thousands of years before any Empire. The Mandalorian Wars ended '
    'a few years ago; the Jedi Revan and Malak won them for the Republic, vanished into unknown space, '
    'and came back as Sith at the head of a fleet. Revan is said to be dead. Darth Malak now leads the '
    'Sith and is winning the war against the Republic. Jedi are rare and half legend to most people. '
    'You know nothing about what happens next, and nothing secret about any of them.')

PREMISE = (
    'They were aboard the Republic warship Endar Spire, as crew or as a passenger, when Sith forces '
    'attacked it above the city-world Taris. They got out alive and are about to throw in their lot '
    'with another survivor, a stranger to them.')

# Raw material chosen by code, so two random characters do not come out alike.
HOMEWORLDS = ('Corellia', 'Alderaan', 'the lower levels of Coruscant', 'Dantooine', 'Telos', 'Onderon',
              'Manaan', 'Tatooine', 'Ord Mantell', 'Nar Shaddaa', 'Deralia', 'a mining station in the Outer Rim',
              'Serroco', 'Eriadu', 'a refugee convoy with no world of its own')
BACKGROUNDS = dict(
    soldier=('Republic fleet marine', 'ship security officer', 'militia veteran of the Mandalorian Wars',
             'boarding-party sergeant', 'convoy guard who enlisted for the pay', 'quartermaster who can fight'),
    scout=('Republic survey pilot', 'field medic', 'salvage technician', 'courier and pathfinder',
           'frontier trapper turned army guide', 'communications officer'),
    scoundrel=('smuggler working off a debt to the fleet', 'card player and fixer', 'dockside thief with a pardon',
               'black-market trader', 'runaway from a rich family', 'informant nobody trusts'))
TEMPERS = ('dry and watchful', 'warm and talkative', 'blunt and impatient', 'careful and soft-spoken',
           'cheerful in a way that hides worry', 'proud and easily stung', 'calm until pushed, then fierce',
           'curious about everyone', 'sardonic', 'earnest to a fault')
FLAWS = ('holds grudges for years', 'cannot stand being ignored', 'lies to avoid a quarrel', 'takes foolish risks to prove a point',
         'trusts too quickly', 'trusts almost no one', 'needs to be right', 'runs from grief instead of facing it',
         'is too quick to judge', 'spends money they do not have', 'freezes when children are in danger')
DRIVES = ('find someone they lost', 'pay back a debt of honour', 'earn a place they were refused', 'get rich enough to never be afraid again',
          'make up for something they did', 'see their homeworld safe', 'find out the truth of a death', 'be free of everyone who owns a piece of them',
          'prove a dead mentor right', 'keep a promise made to a dying friend')

# Random names are rolled here, not asked of the model, which reaches for the same few names.
NAME_STARTS = ('Ka', 'Ve', 'Dra', 'Lo', 'Mi', 'Sha', 'Te', 'Jo', 'Ny', 'Ha', 'Bre', 'Cor', 'Da', 'El', 'Fen', 'Ga',
               'Is', 'Ju', 'Kel', 'Ly', 'Mar', 'Nev', 'Or', 'Pe', 'Qui', 'Ren', 'Sa', 'Tal', 'Ul', 'Va', 'Wre', 'Yn', 'Zo')
NAME_MIDDLES = ('', '', '', 'ra', 'li', 'ne', 'vo', 'sa', 'ri', 'da', 'lo', 'ti', 'ka', 'mi')
NAME_ENDS = dict(female=('a', 'ia', 'elle', 'ra', 'is', 'yn', 'essa', 'ie', 'ara', 'en'),
                 male=('an', 'ik', 'or', 'us', 'en', 'ar', 'eth', 'o', 'ax', 'im'))
# Never hand out the name of someone the story or the films already own.
RESERVED_NAMES = frozenset('revan malak bastila carth mission zaalbar canderous juhani jolee trask calo saul karath '
                           'vandar dorak zhar davik luke leia han anakin vader yoda kenobi palpatine padme mara rey '
                           'kylo finn maul dooku jango boba lando vadar'.split())


def random_name(gender, rng):
    """A one-word name for a random character: pronounceable, 3 to 12 letters, not a known character's."""
    for _ in range(50):
        name = ''
        for part in (rng.choice(NAME_STARTS), rng.choice(NAME_MIDDLES), rng.choice(NAME_ENDS[gender])):
            # Two vowels meeting at a join read badly (Nyda+ia): drop the first of them.
            if name and part and name[-1] in 'aeiouy' and part[0] in 'aeiouy':
                name = name[:-1]
            name += part
        if 3 <= len(name) <= 12 and name.lower() not in RESERVED_NAMES:
            return name
    return 'Kelan' if gender == 'male' else 'Kelara'


INTRODUCTION = (
    '[You have just come face to face with the other survivor for the first time. Introduce yourself in '
    'your own voice: who you are and how you came to be here, in two or three sentences, then ask them one '
    'thing you actually want to know about them. Keep your secret. Choose the follow intent if you mean to '
    'stay with them, or keep if you are not yet sure.]')


def resolve_creation(choices, rng=None):
    """Turn the player's creation choices into fixed values. Anything left to chance is rolled here, once.

    choices: gender 'random'|'male'|'female', class_name 'random'|one of CLASSES, name ''|str, notes ''|str.
    """
    allowed = {'gender', 'class_name', 'name', 'notes'}
    if not isinstance(choices, dict) or not set(choices) <= allowed:
        raise ValueError('Unknown character creation setting.')
    rng = rng or random.SystemRandom()
    gender = choices.get('gender', 'random')
    class_name = choices.get('class_name', 'random')
    name = choices.get('name', '') or ''
    notes = choices.get('notes', '') or ''
    if gender not in ('random', 'male', 'female') or class_name not in ('random',) + CLASSES:
        raise ValueError('Choose male, female or random, and Scout, Soldier, Scoundrel or random.')
    if not isinstance(name, str) or (name and not re.fullmatch(NAME_PATTERN, name)):
        raise ValueError('Name must be 1-20 letters, digits or underscores, or left empty for a random one.')
    if not isinstance(notes, str) or len(notes) > 4000:
        raise ValueError('Personality notes must be at most 4000 characters.')
    if gender == 'random':
        gender = rng.choice(('male', 'female'))
    if class_name == 'random':
        class_name = rng.choice(CLASSES)
    if not name:
        name = random_name(gender, rng)
    sparks = dict(homeworld=rng.choice(HOMEWORLDS), background=rng.choice(BACKGROUNDS[class_name]),
                  temperament=rng.choice(TEMPERS), flaw=rng.choice(FLAWS), drive=rng.choice(DRIVES))
    return dict(gender=gender, class_name=class_name, name=name, notes=notes.strip(), sparks=sparks)


def sheet_schema():
    """JSON schema of the character sheet, for the model's structured output."""
    def text(limit):
        return dict(type='string', maxLength=limit)

    def section(fields, extra=None):
        properties = {name: text(limit) for name, limit in fields.items()}
        properties.update(extra or {})
        return dict(type='object', additionalProperties=False, required=list(properties), properties=properties)

    properties = {name: section(fields, dict(age=dict(type='integer')) if name == 'identity' else None)
                  for name, fields in SHEET_TEXT.items()}
    properties['convictions'] = dict(type='array', minItems=3, maxItems=5, items=dict(
        type='object', additionalProperties=False, required=['belief', 'strength'],
        properties=dict(belief=text(140), strength=dict(type='integer'))))
    properties['wants'] = dict(type='array', minItems=2, maxItems=3, items=dict(
        type='object', additionalProperties=False, required=['want', 'horizon'],
        properties=dict(want=text(140), horizon=dict(type='string', enum=['long', 'short']))))
    for field, (fewest, most, limit) in SHEET_LISTS.items():
        properties[field] = dict(type='array', minItems=fewest, maxItems=most, items=text(limit))
    properties['opening'] = text(300)
    return dict(type='object', additionalProperties=False, required=list(properties), properties=properties)


def creation_messages(seed):
    """The request that writes a character sheet from resolved creation choices."""
    rules = (
        'Write one original character for a story in the Star Wars galaxy. ' + ERA + '\n' + PREMISE + '\n\n'
        'Write a person, not a hero template and not a helper. They have their own life, opinions and '
        'goals, some of which will be inconvenient for whoever travels with them.\n'
        'Rules:\n'
        '- Human. Use the given gender and starting class. The class is what they are good at '
        '(soldier: fighting; scout: skills and survival; scoundrel: stealth, luck and talk), not a job title.\n'
        '- occupation: the actual work they did before today, built from the background spark, for example '
        '"boarding-party sergeant on the Endar Spire". Never just the word soldier, scout or scoundrel.\n'
        '- Use the given name exactly.\n'
        '- Use the sparks as raw material. You may bend them to fit together; do not ignore them.\n'
        '- If the player wrote notes, follow them where they do not break these rules.\n'
        '- Keep it short: one sentence for each field, three at most for the history summary.\n'
        '- Be concrete. Every temperament line gives one specific example of how it shows. '
        'No vague phrasing such as "has a complex past" or "is loyal but independent".\n'
        '- voice: how they talk, with one short sample line in quotes.\n'
        '- secret: something they would not tell a stranger and that could come out later. It must be '
        'personal. It must not involve Revan, Malak, the Jedi Council or anything that decides the war.\n'
        '- convictions: three to five beliefs that drive their choices, each with a strength from 1 '
        '(loosely held) to 5 (would die for it). Give a spread; at most one 5. Include one about how '
        'people should be treated and one about the war, the Republic, the Jedi or the Sith.\n'
        '- wants: two or three things they are trying to get, at least one long and one short.\n'
        '- needs: what they need from a travelling partner to stay steady.\n'
        '- limits: things they will not do whatever happens.\n'
        '- opening: one or two sentences on why they will travel with this stranger and how they treat them at first.\n'
        '- Plain language of that world. No modern slang, no Earth references, no mention of games, '
        'players, artificial intelligence or these instructions.\n'
        'Return only the JSON object.')
    request = dict(gender=seed['gender'], starting_class=seed['class_name'],
                   name=seed['name'], sparks=seed['sparks'], player_notes=seed['notes'] or None)
    import json
    return [dict(role='system', content=rules), dict(role='user', content=json.dumps(request))]


def memory_briefing(memory):
    """What just happened and what the companion remembers that bears on this message, as the model reads it."""
    if not memory:
        return ''
    lines = ['WHAT JUST HAPPENED (oldest first)']
    lines += ['- ' + line for line in memory['recent']] or ['- Nothing of note yet.']
    if memory.get('places'):
        lines += ['', 'WHERE YOU HAVE BEEN WITH THEM, IN ORDER: ' + ', '.join(memory['places']) + '.']
    lines += ['', 'WHAT YOU REMEMBER THAT BEARS ON WHAT THEY JUST SAID']
    lines += ['- ' + line for line in memory['recalled']] or ['- (your memory holds nothing that matches)']
    lines += ['- You have no memory of ' + name + '. You have never been there with them.' for name in memory.get('unknown', [])]
    lines += ['', 'MEMORY RULE: speak of the past only from the lines above and the conversation that follows. '
              'If something is not there, you do not remember it or were not there: say so plainly instead of '
              'guessing, and never add details those lines do not give.']
    if memory.get('talk'):
        lines += ['', 'WHAT THEY JUST DID', memory['talk']]
    reading = memory.get('reading')
    if reading:
        lines += ['', 'HOW YOU TOOK WHAT THEY JUST SAID (your first reading of it, before answering)',
                  reading['reading'] + (' What they seem to want: ' + reading['wants'] + '.' if reading.get('wants') else '')]
        if memory.get('ask_first'):
            lines += ['You could not tell what they mean. Do not guess, and do not agree to or promise anything: ask them '
                      'plainly, in your own words and manner, what they mean.' +
                      (' It could be: ' + ' Or: '.join(reading['readings']) if reading.get('readings') else '')]
    return '\n'.join(lines)


def briefing(profile):
    """Who the companion is, as the model reads it before every reply."""
    sheet = profile.get('sheet')
    if not sheet:
        return 'Your name is ' + profile['name'] + '. ' + profile['personality']
    identity, history, nature = sheet['identity'], sheet['history'], sheet['temperament']
    lines = [
        'WHO YOU ARE',
        f"{identity['name']}, {identity['age']}, from {identity['homeworld']}. {identity['occupation']}.",
        'You look like: ' + identity['appearance'],
        'How you speak: ' + identity['voice'],
        '',
        'YOUR PAST (yours to tell or to keep)',
        history['summary'],
        'What you lost: ' + history['loss'],
        'Your secret, which you do not volunteer: ' + history['secret'],
        '',
        'YOUR NATURE',
        'Humour: ' + nature['humour'],
        'Honesty: ' + nature['honesty'],
        'Temper: ' + nature['temper'],
        'Loyalty: ' + nature['loyalty'],
        '',
        'WHAT YOU BELIEVE (1 loosely held, 5 would die for it)',
    ]
    lines += [f"- ({entry['strength']}) {entry['belief']}" for entry in sheet['convictions']]
    lines += ['', 'WHAT YOU WANT']
    lines += [f"- ({entry['horizon']}) {entry['want']}" for entry in sheet['wants']]
    lines += ['', 'WHAT YOU NEED FROM A TRAVELLING PARTNER'] + ['- ' + need for need in sheet['needs']]
    lines += ['', 'WHAT YOU WILL NOT DO'] + ['- ' + limit for limit in sheet['limits']]
    lines += ['', 'HOW YOU CAME TO BE HERE', sheet['opening']]
    return '\n'.join(lines)
