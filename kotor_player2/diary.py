"""A journal you can read (approved idea 6, 2026-11-16): now and then, in their own time, they write an entry about the
player, those they travel with and the journey, from what their record holds since the last one. The player reads it on
the game's own conversation screen (talk.journal_exchange). What happened is the game's; the words are theirs; code
only says when an entry is due and keeps it.

An entry is written knowing it can be read: they write nothing of their secret unless they would tell it to the player
now (the briefing already says whether they would).
"""

# What in their record an entry may be about.
KINDS = ('arrival', 'fight', 'fell', 'party', 'conversation', 'opinion', 'noted', 'said_player', 'said_self', 'level')
ENTRY_LENGTH = 520      # characters: an entry fits one conversation screen with its heading (talk.screen_line)
TITLE_LENGTH = 60
ENTRIES_KEPT = 30
# When one is due. Enough has happened since the last, and some time has passed; or they have just come aboard the
# ship, the end of a stretch of the journey, with something behind them.
EVENTS_DUE = 6
SECONDS_DUE = 20 * 60
ABOARD_EVENTS_DUE = 2
ABOARD_SECONDS_DUE = 5 * 60
LOOKED_AT = 14          # newest record entries read for one
SAID_TURNS = 8          # newest turns of talk with the player read for one

ENTRY_SCHEMA = dict(type='object', additionalProperties=False, required=['title', 'entry'], properties=dict(
    title=dict(type='string', description='A few words heading the entry, as you would head it.'),
    entry=dict(type='string', description='The entry, in your own words, first person.')))


def due(events, since_last, aboard):
    """Whether an entry is due: events since the last entry, seconds since it (or since they came), and whether they
    have just come aboard the ship."""
    if aboard and events >= ABOARD_EVENTS_DUE and since_last >= ABOARD_SECONDS_DUE:
        return True
    return events >= EVENTS_DUE and since_last >= SECONDS_DUE


def entry_messages(briefing, happened, said, partner, others=(), last='', voice=''):
    """What they are asked when an entry is due. voice: how they speak, from their sheet."""
    voice = ' '.join(str(voice or '').split())
    with_them = (', and ' + ', '.join(others) + ', who travel with you both') if others else ''
    return [dict(role='system', content=(
        briefing + '\n\nYou keep a journal. Write the next entry, as yourself, in your own voice: what has happened '
        'since you last wrote, and what you make of ' + (partner or 'your partner') + with_them + ' and of the '
        'journey. Be as honest about what you feel as people are in a journal, and as brief or wordy as you are. '
        + ('Write it the way you talk (' + voice + '): your rhythm and your words, every entry, the last one '
           'included; not smooth, even sentences unless that is how you talk. ' if voice else '') +
        'Only what is in WHAT HAPPENED and WHAT WAS SAID happened: name no place, person or event that is not there. '
        'A journal can be read: write nothing of your secret unless you would tell it to your partner now. Do not '
        'repeat your last entry. title: a few words heading it. entry: two to five sentences, first person, past '
        'tense for what happened.')),
        dict(role='user', content='WHAT HAPPENED (oldest first)\n' + '\n'.join('- ' + h for h in happened)
             + ('\n\nWHAT WAS SAID LATELY BETWEEN YOU AND ' + (partner or 'YOUR PARTNER').upper() + '\n' + said if said else '')
             + ('\n\nYOUR LAST ENTRY\n' + last if last else ''))]


def check_entry(value):
    if not isinstance(value, dict) or not isinstance(value.get('entry'), str) or not isinstance(value.get('title'), str):
        raise ValueError('No entry.')
    entry = ' '.join(value['entry'].split())
    title = ' '.join(value['title'].split()).strip('"\'').rstrip('.')
    if len(entry) < 40:
        raise ValueError('An entry is a few sentences.')   # a long one is cut to whole sentences, not refused
    if not 2 <= len(title) <= TITLE_LENGTH + 20:
        raise ValueError('A title is a few words.')
    return dict(title=title[:TITLE_LENGTH], entry=whole_sentences(entry, ENTRY_LENGTH))


def whole_sentences(text, limit):
    """text cut to whole sentences within limit (a sentence that runs over is cut with an ellipsis)."""
    if len(text) <= limit:
        return text
    cut = text[:limit]
    stop = max(cut.rfind('. '), cut.rfind('! '), cut.rfind('? '))
    return cut[:stop + 1] if stop > limit // 3 else cut.rstrip() + '...'


def said_lines(history, name, partner, turns=SAID_TURNS):
    """The newest talk with the player, as lines, leaving out notes in brackets (which are not things said)."""
    rows = []
    for turn in (history or [])[-turns:]:
        content = ' '.join(str(turn.get('content') or '').split())
        if not content or content.startswith('['):
            continue
        rows.append(((name if turn.get('role') == 'assistant' else partner or 'Partner') + ': ' + content)[:300])
    return '\n'.join(rows)
