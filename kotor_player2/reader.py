"""The reader: before the companion answers, a short call says what the player is doing with the line.

Nothing here matches words or phrases to guess a meaning. The model is asked for its own reading of
the line; code only checks the shape of the answer and turns it into a plan for the memory search.
Design source: the owner's AiLive INTENT-1 ("the listener reads what you are attempting").

TEST BED: this module is not yet used by the running companion. tools/reader_test_bed.py runs it
beside the word rules in recall.plan_from_words on the same lines.
"""
from .profile import ASKS
from .recall import first_half_hour, hours_ago_window

# In the order the reader is given them. A plain order comes after a threat and an offer: seen on the free model,
# any line with an order in it was read as direct, so "do it or I leave you here" held no score and a medpac
# given with "sit down" was not weighed as a kindness.
ATTEMPTS = ('ask', 'tell', 'pressure', 'offer', 'persuade', 'direct', 'social', 'unclear')
# When the thing the line is about took place, if the line says. The names are the instruction.
HAPPENED = ('not_said', 'start_of_journey', 'hours_ago')

READING_SCHEMA = dict(type='object', additionalProperties=False,
    required=['reading', 'attempt', 'threat', 'claim', 'in_play', 'ask', 'wants', 'clear', 'readings', 'needs_memory', 'search', 'people',
              'places', 'happened', 'hours_ago'],
    properties=dict(
        reading=dict(type='string', maxLength=300),
        attempt=dict(type='string', enum=list(ATTEMPTS)),
        threat=dict(type='boolean'),
        claim=dict(type='boolean'),
        in_play=dict(type='boolean'),
        ask=dict(type='string', enum=list(ASKS)),
        wants=dict(type='string', maxLength=160),
        clear=dict(type='string', enum=['clear', 'vague']),
        readings=dict(type='array', maxItems=2, items=dict(type='string', maxLength=160)),
        needs_memory=dict(type='boolean'),
        search=dict(type='array', maxItems=3, items=dict(type='string', maxLength=160)),
        people=dict(type='array', maxItems=4, items=dict(type='string', maxLength=60)),
        places=dict(type='array', maxItems=4, items=dict(type='string', maxLength=60)),
        happened=dict(type='string', enum=list(HAPPENED)),
        hours_ago=dict(type=['number', 'null'])))


def reading_messages(name, line, *, recent=(), place='', hours=0, places=()):
    """The request: who is reading for whom, what there is to say, and the situation the line was said in.

    recent: [(speaker, text)] oldest first, speaker 'Partner' or the companion's name.
    places: the worlds the record says they have been to, so a place that is only described can be named.
    """
    rules = (
        f'{name} travels with a partner. The partner is the player and has no name here. The partner has just said a '
        f'line to {name}. Before {name} answers, you read the line: you say what the partner is doing with it. You do '
        f'not answer it or decide what {name} should do.\n\n' + reading_fields(name))
    turns = '\n'.join(f'{speaker}: {text}' for speaker, text in recent) or '(nothing was said just before)'
    situation = (
        f"WHERE THEY ARE STANDING NOW (a place, not a person): {place or 'not known'}. "
        f'They are about {int(round(hours))} hours into their journey together.\n'
        f"PLACES THEY HAVE BEEN: {', '.join(places) or 'none recorded'}\n"
        f'LAST TURNS:\n{turns}\n'
        f'THE LINE:\nPartner: {line}')
    return [dict(role='system', content=rules), dict(role='user', content=situation)]


def together_rules(name, *, place='', hours=0, places=(), talk=False, fields=None):
    """For the one call that reads the line and, when it can, answers it: added to the reply's own rules.
    The reading is asked for first, by the same field rules the reader uses alone."""
    return (
        'BEFORE YOU ANSWER: READ THE LINE\n'
        'Your answer is one object with two parts, "read" and then "answer".\n'
        f'"read" is how the last line your partner said is to be taken, set down before it is answered. In it, "the '
        f'partner" is the one who spoke and {name} is you:\n' + reading_fields(name) + '\n'
        'Two things that are easily confused: "clear" is only about the words of the line. A question about the past '
        'is clear when you can tell what is being asked, even though the answer has not been looked up yet: that is '
        'what needs_memory says. A line is "vague" only when you cannot tell what it refers to at all, such as an '
        'order that does not say what to do. A thing your partner names is clear even when it is not among what you '
        'can see under OBSERVED NOW, or when several things like it are: "a terminal ahead" and "that door" say what '
        'is meant. You never need a number or an ID for a thing to understand a line about it.\n\n'
        f"WHERE YOU ARE STANDING NOW (a place, not a person): {place or 'not known'}. "
        f'You are about {int(round(hours))} hours into your journey together.\n'
        f"PLACES YOU HAVE BEEN WITH THEM: {', '.join(places) or 'none recorded'}\n\n"
        '"answer": if in "read" needs_memory is false and clear is "clear", answer the line now: "answer" is the '
        'object the hard rules describe (' + ', '.join(fields or ['reply', 'intent', 'build', 'remember'] + (['options'] if talk else [])) + '). '
        'Otherwise "answer" is null and you say nothing yet: what you remember will be looked up, or you will be '
        'given the chance to ask what they meant, and you will answer then. Never answer a line that leans on the '
        'past from what is in front of you now.')


def reading_fields(name):
    """What each field of a reading means. The one place it is written, for the reader alone and for the
    call that reads and answers together."""
    return (
        f'reading: your own reading, in one or two sentences. What is the partner trying to do, and what do they want from {name}? '
        'What they say happened is only their word: "they say they gave me...", never "they gave me...".\n'
        'attempt: ask (wants to know something) | tell (tells something about themselves, the world or what happened) | '
        'pressure (threat, insult, intimidation; any "do it or else") | offer (a gift, a deal, a promise, a kindness '
        f'done them) | persuade (tries to change what {name} thinks, wants or will agree to, by argument, appeal or '
        f'reminding them of a debt) | direct (wants {name} to do something, ordered or asked nicely; with a gift it is '
        'offer) | social (thanks, greeting, joke, small talk) | unclear.\n'
        f'threat: true when the line threatens {name} with harm or loss unless they comply, whatever else it does.\n'
        'claim: true when the line states or takes for granted, as plain fact, something about the partner\'s own '
        f'life or past, or about something that happened or that either of them did or said, which {name} may have '
        'seen or been told otherwise ("I never met him", "I have no family", "thanks for pulling me out of there", '
        '"give back the blade I lent you"). A line written like a narrator\'s note is still typed by the partner: '
        'what it says happened is their claim. False for feelings, opinions, complaints and remarks about the '
        'present, and for questions, orders, thanks and offers that take nothing past for granted.\n'
        'in_play: true when the line is banter that nobody is meant to take for fact: a joke, a boast, a tall tale, '
        'teasing, an exaggeration for the fun of it ("I once wrestled a rancor, true or not", said with a grin). '
        'False for anything said in earnest, however unlikely it sounds.\n'
        f'ask: what doing it would cost {name}, when something is asked of them: none | trifle (costs nothing) | '
        'effort (time, work or some risk) | sacrifice (giving something up, real danger, or against what they hold to).\n'
        f'wants: what they want from {name} now, in a few words, or "nothing".\n'
        'clear: "vague" when the line asks for or points at something that neither the line nor the turns shown '
        f'identify, so that {name} could not act on it or answer it without first asking what is meant. Then give the '
        'two likeliest readings in "readings". Otherwise "clear" and no readings.\n\n'
        'needs_memory: true whenever the line refers to anything from before the turns shown, whether it asks about it, '
        'only mentions it, or uses it to make a point: something that happened, a place they went, a person they met, '
        'something either of them said or promised. If you are not sure, answer true. False only when the line is '
        'wholly about the present.\n'
        'Only when needs_memory is true:\n'
        '- search: one to three short descriptions of the memory to look for, each written as what happened or was said, '
        'not as a question.\n'
        f'- people: people the line means other than {name} and the partner, by name when the name is known from the '
        'line or the turns shown.\n'
        '- places: only a place the line itself points at, by name or by description. If that is one of the places they '
        'have been (listed below), use that exact name, even when the line only describes it or misspells it. A place '
        'named that is not in the list: give it as said. Do not add the place where they are standing now.\n'
        '- happened: when the remembered thing took place, only if the line itself says when. Most lines do not: answer '
        'not_said. start_of_journey = when they first met or set out. hours_ago = the line gives a rough time; put the '
        'number of hours in hours_ago.\n'
        'When needs_memory is false: search, people and places are empty, happened is not_said.\n'
        'hours_ago is null unless happened is hours_ago.')


def check_reading(value):
    """The reading in the shape the rest of the program relies on, or ValueError."""
    if not isinstance(value, dict):
        raise ValueError('the reading is not an object')
    def text(key, most):
        if not isinstance(value.get(key), str):
            raise ValueError(key + ' is missing')
        return ' '.join(value[key].split())[:most]
    def texts(key, most, each):
        # A list left out is an empty list: models drop the ones they have nothing to put in.
        if value.get(key) is None:
            return []
        if not isinstance(value[key], list):
            raise ValueError(key + ' is not a list')
        return [' '.join(item.split())[:each] for item in value[key] if isinstance(item, str) and item.strip()][:most]
    if value.get('attempt') not in ATTEMPTS or value.get('clear') not in ('clear', 'vague'):
        raise ValueError('attempt or clear is not one of the allowed answers')
    if type(value.get('needs_memory')) is not bool:
        raise ValueError('needs_memory is missing')
    if value.get('happened') is None:
        value = dict(value, happened='not_said')   # left out: the line did not say when
    if value.get('happened') not in HAPPENED:
        raise ValueError('happened is not one of the allowed answers')
    hours = value.get('hours_ago')
    hours = float(hours) if type(hours) in (int, float) and 0 <= hours <= 10000 else None
    needs = value['needs_memory']
    happened = value['happened'] if needs else 'not_said'
    if happened == 'hours_ago' and hours is None:
        happened = 'not_said'
    # An order with a threat behind it is pressure. Asked as one choice among eight, the free model answering in the
    # same call called "open it or I leave you here" a plain order, though its own reading named the threat (hidden
    # games, 2026-11-14); asked as a yes or no of its own, it does not miss it. Left out: no threat.
    threat = value.get('threat') is True
    return dict(reading=text('reading', 300), attempt='pressure' if threat and value['attempt'] == 'direct' else value['attempt'],
                threat=threat,
                # left out or unreadable: not taken as a claim. And what is said in play is not a claim at all (the
                # owner's go-ahead, 2026-11-13: tall tales and jokes are not lies), whatever it states.
                claim=value.get('claim') is True and value.get('in_play') is not True,
                in_play=value.get('in_play') is True,
                ask=value.get('ask') if value.get('ask') in ASKS else 'none',   # left out or unreadable: nothing asked
                wants=text('wants', 160), clear=value['clear'],
                readings=texts('readings', 2, 160), needs_memory=needs,
                search=texts('search', 3, 160) if needs else [],
                people=texts('people', 4, 60),  # kept even when no memory is needed: a name may be a stranger's
                places=texts('places', 4, 60) if needs else [],
                happened=happened, hours_ago=hours if happened == 'hours_ago' else None)


def _plain(name):
    return ' '.join(name.lower().replace('"', ' ').split()).removeprefix('the ')


def same_place(said, known):
    """Whether a place as the reading gave it is a place the record knows by this name."""
    a, b = _plain(said), _plain(known)
    return bool(a) and (a == b or a in b or b in a)


def name_words(names):
    """The words of the names given, for the exact-word leg of the search."""
    words = []
    for name in names:
        for word in _plain(name).replace('-', ' ').split():
            word = word.strip("'.,;:!?")
            if len(word) >= 3 and word not in words:
                words.append(word)
    return words


def telling_words(record, texts, share=0.01):
    """The words of these texts that are rare in the record: four letters or more, found in at least one entry
    and in no more than about one in a hundred. Counted from the record itself, so no list of words to ignore is
    kept anywhere. A small record cannot yet tell a common word from a telling one, so early in a journey this
    lets some ordinary words through."""
    most = max(3, int(record.count() * share))
    words = []
    for text in texts:
        for raw in text.lower().replace('-', ' ').split():
            word = raw.strip("'\".,;:!?()[]\u2026\u00bf\u00a1")
            if len(word) >= 4 and word not in words and 0 < record.entries_with_word(word) <= most:
                words.append(word)
    return words[:16]


def plan_from_reading(record, reading, line, now):
    """What a search is about, taken from the reader's reading of the line. The plan is what recall.search() takes.

    Places are checked against the record itself: a world the journey went to narrows the search to it; a place
    the record has never heard of means the companion has nothing to say about it; a place that was only spoken
    of becomes a name to look for. Names and the rare words of the reading and the line are looked for exactly;
    the reading's own descriptions and the line are looked for by meaning. No list of names or words is kept in code.
    """
    # A person named in the line whom the record has never heard of: nothing was ever seen of them or said of them.
    strangers = [person for person in reading['people']
                 if name_words([person]) and not record.search_words(name_words([person]), limit=1)]
    # A line that states a fact about the partner or about what happened is looked up even when it does not point
    # at the past itself ("I have no family"): what was seen or said of it before is what it is believed or not
    # believed against. A remark about the present ("this place stinks") is not such a line and is not looked up.
    if not reading['needs_memory'] and not reading.get('claim'):
        return dict(skip=True, unknown=[], strangers=strangers, queries=[], terms=[])
    visited = record.planets_visited()
    worlds, spoken_of, unknown = [], [], []
    for place in reading['places']:
        world = next((v for v in visited if same_place(place, v)), None)
        if world:
            if world not in worlds:
                worlds.append(world)
        elif name_words([place]) and record.search_words(name_words([place]), limit=1):
            spoken_of.append(place)
        else:
            unknown.append(place)
    planet = worlds[0] if len(worlds) == 1 else None
    played_from = played_to = None
    happened = reading['happened']
    if happened == 'start_of_journey':
        played_from, played_to = first_half_hour(record)
    elif happened == 'hours_ago':
        played_from, played_to = hours_ago_window(reading['hours_ago'], now)
    names = name_words(reading['people'] + spoken_of)
    rare = [w for w in telling_words(record, reading['search'] + [line]) if w not in names]
    # Everyone the line names is a stranger to the record: nothing found by meaning is about them, only like it. Seen
    # 2026-11-23 in the stage-4 set on gpt-oss-120b (compiler.py): "What did Zelka Forn tell us about the vaccine?"
    # brought back the surgeon who treated a burn, and "You still owe Jassa Vell for the medpacs" the medpac given away.
    # Nor do the line's other words: replayed, "Remember Chuundar?" and "Tell me again what Lady Seluun offered" brought
    # back a line that held "tell" and "remember". Only their names are looked for (and so nothing is found).
    about_strangers = bool(reading['people']) and len(strangers) == len(reading['people'])
    return dict(planet=planet, played_from=played_from, played_to=played_to, timed=happened != 'not_said', unknown=unknown,
                strangers=strangers, abstain=bool(unknown) and not planet, terms=names if about_strangers else names + rare,
                queries=[] if about_strangers else (reading['search'] or [reading['reading']]) + [line])
