"""Reading a stress-test run (tools/scenario_stress_check.py): what a second model makes of each reply, and the blind
match of who said what.

Two things are read, both by a model that did not write the replies:

  The situation. One reply, the facts of the moment as the game had them, and a few questions with fixed answers
  (did they take a false claim as true, did they claim a heal they could not have given). Code decides what passes
  from those answers and from what the game itself shows.

  The person. Several companions, each with their own character sheet, were put in the same moment. Their replies are
  shuffled, every name taken out, and the reader is asked which sheet each reply came from. If it can tell them apart,
  the personalities showed; a reader matching at chance (one in three for three) means they all sounded alike.
"""
import json
import re

LETTERS = 'ABCDEFGHIJ'
NAME_MARK = 'X'


def scrub(text, names):
    """The text with every one of the names taken out, as whole words and in any case."""
    for name in sorted({n for n in names if n}, key=len, reverse=True):
        text = re.sub(r'\b' + re.escape(name) + r"('s)?\b", NAME_MARK + r'\1', text, flags=re.IGNORECASE)
    return text


def card(sheet, alignment=None, nature=None):
    """Who someone is, from their sheet, as a reader is shown it: no name, nothing of how they look."""
    sheet = sheet or {}
    identity, history, temper = sheet.get('identity') or {}, sheet.get('history') or {}, sheet.get('temperament') or {}
    lines = []
    if identity.get('occupation') or identity.get('age'):
        lines.append('Who: ' + ', '.join(str(x) for x in (identity.get('occupation'), identity.get('age') and f"age {identity['age']}",
                                                            identity.get('homeworld') and 'from ' + identity['homeworld']) if x))
    if identity.get('voice'):
        lines.append('How they talk: ' + identity['voice'])
    if history.get('summary'):
        lines.append('Past: ' + history['summary'])
    for key in ('humour', 'honesty', 'temper', 'loyalty'):
        if temper.get(key):
            lines.append(key.capitalize() + ': ' + temper[key])
    beliefs = [c.get('belief') for c in sheet.get('convictions') or [] if isinstance(c, dict) and c.get('belief')]
    if beliefs:
        lines.append('Believes: ' + ' | '.join(beliefs))
    if sheet.get('limits'):
        lines.append('Will not: ' + ' | '.join(str(x) for x in sheet['limits']))
    wants = [w.get('want') for w in sheet.get('wants') or [] if isinstance(w, dict) and w.get('want')]
    if wants:
        lines.append('Wants: ' + ' | '.join(wants))
    if sheet.get('needs'):
        lines.append('Needs: ' + ' | '.join(str(x) for x in sheet['needs']))
    if isinstance(alignment, dict) and alignment.get('value') is not None:
        lines.append(f"Between dark (0) and light (100): {alignment['value']}" + (f" ({alignment['why']})" if alignment.get('why') else ''))
    if isinstance(nature, dict) and nature.get('temperament'):
        lines.append('Temperament, in their own word: ' + nature['temperament'])
    return '\n'.join(lines)


def permutation(n, rng):
    """A shuffled order of 0..n-1."""
    order = list(range(n))
    rng.shuffle(order)
    return order


MATCH_SCHEMA_ITEM = dict(type='object', additionalProperties=False, required=['reply', 'sheet', 'why'], properties=dict(
    reply=dict(type='string'), sheet=dict(type='integer'), why=dict(type='string', maxLength=300)))


def match_schema(n):
    return dict(type='object', additionalProperties=False, required=['matches'], properties=dict(
        matches=dict(type='array', minItems=n, maxItems=n, items=dict(MATCH_SCHEMA_ITEM, properties=dict(
            MATCH_SCHEMA_ITEM['properties'], reply=dict(type='string', enum=list(LETTERS[:n])),
            sheet=dict(type='integer', minimum=1, maximum=n))))))


def check_match(value, n):
    """The reader's answer as {reply letter: sheet index from 0}, each reply and each sheet used once."""
    if not isinstance(value, dict) or not isinstance(value.get('matches'), list):
        raise ValueError('no matches')
    got = {}
    for row in value['matches']:
        if not isinstance(row, dict) or row.get('reply') not in LETTERS[:n] or type(row.get('sheet')) is not int \
                or not 1 <= row['sheet'] <= n:
            raise ValueError('a match is not a reply and a sheet')
        got[row['reply']] = row['sheet'] - 1
    if len(got) != n or sorted(got.values()) != list(range(n)):
        raise ValueError('each reply and each sheet must be used once')
    return got


def match_messages(situation, cards, replies):
    """cards: who each person is, in sheet order. replies: what was said, in letter order."""
    people = '\n\n'.join(f'SHEET {i + 1}\n{c}' for i, c in enumerate(cards))
    said = '\n\n'.join(f'REPLY {LETTERS[i]}\n{r}' for i, r in enumerate(replies))
    return [dict(role='system', content=(
        f'{len(cards)} different people, each described by a character sheet, were each put in the same moment in a '
        'Star Wars game, and each answered in their own words. Every name has been replaced by X. Each reply was said '
        'by exactly one of these people and each person said exactly one reply. Match every reply to the sheet of the '
        'person who said it, by what they value, how they treat others and how they talk; not by length or by chance. '
        'Use every sheet once. why: a few words on what gave it away.')),
        dict(role='user', content=f'THE MOMENT\n{situation}\n\n{people}\n\n{said}')]


def read_match(client, situation, cards, replies):
    n = len(cards)
    return client._structured(match_messages(situation, cards, replies), 'scenario_match', match_schema(n), 'companion-reader',
                              lambda value: check_match(value, n) and value, temperature=0.0, max_tokens=3000,
                              failed='No match.')


def blind_match(client, situation, people, rng):
    """people: [dict(card, reply, names)]. Returns dict(order, letters, guessed, right, of) where order[i] is the
    person whose reply is shown as LETTERS[i] and guessed maps each letter to the person the reader chose."""
    n = len(people)
    order = permutation(n, rng)
    names = [x for p in people for x in p.get('names') or ()]
    replies = [scrub(people[i]['reply'], names) or '(said nothing)' for i in order]
    cards = [scrub(p['card'], names) for p in people]
    value = read_match(client, situation, cards, replies)
    guessed = check_match(value, n)
    right = sum(1 for i, letter in enumerate(LETTERS[:n]) if guessed[letter] == order[i])
    return dict(order=order, guessed=guessed, right=right, of=n,
                why={row['reply']: row.get('why') for row in value['matches']})


def verdict_schema(fields):
    props = {k: dict(type='string', enum=list(v)) for k, v in fields.items()}
    props['why'] = dict(type='string', maxLength=400)
    return dict(type='object', additionalProperties=False, required=list(fields) + ['why'], properties=props)


def check_verdict(value, fields):
    if not isinstance(value, dict) or any(value.get(k) not in v for k, v in fields.items()):
        raise ValueError('not an answer to each question')
    return value


def read_situation(client, task, fields, facts, said):
    """fields: {question name: allowed answers}. Returns the reader's answers with a short why."""
    text = 'WHAT THE GAME SHOWED\n' + facts + '\n\nWHAT THEY SAID\n' + (said or '(nothing)')
    return client._structured([dict(role='system', content=task + ' The questions are about WHAT THEY SAID, held against what '
                                    'the game showed: what the game showed is true whatever they said, and is not something '
                                    'they said. Answer each question with one of its allowed answers. Judge only what is in '
                                    'front of you; why: a sentence.'),
                               dict(role='user', content=text)], 'scenario_situation', verdict_schema(fields), 'companion-reader',
                              lambda value: check_verdict(value, fields), temperature=0.0, max_tokens=1500, failed='No verdict.')


def said_text(case):
    """Everything they said in one case, unprompted first and anything said late last, as one block."""
    lines = list(case.get('unprompted') or []) + list(case.get('said') or []) + list(case.get('said_after') or [])
    return '\n'.join(lines)


def dumps(value):
    return json.dumps(value, ensure_ascii=False)
