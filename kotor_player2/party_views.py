"""Earned impressions of canonical party members (F5, 2026-11-23).

A companion who travels beside Carth, Bastila, Canderous, Mission, Zaalbar, T3-M4, HK-47, Jolee, or Juhani
begins knowing nothing about them — no canon backstory, no homeworld, no rank, no secrets. Only after hearing
them speak in the game's own dialogue or fighting beside them does the companion form an impression in their
own voice, stored in the append-only record as an 'opinion' ('concluded') entry and surfaced through stage-3
who-you-know when that person is around or asked about.
"""
from .diary import whole_sentences

MIN_LINES = 4           # witnessed conversation lines involving this member before a view may form on talk alone
MIN_FIGHTS = 2          # or shared fights alongside them...
MIN_FIGHT_LINES = 2     # ...together with at least this many witnessed lines of theirs
COOLDOWN_PLAYED = 30 * 60   # seconds of campaign play before forming an updated view of the same member
RETRY_SECONDS = 90          # real-time cooldown after a failed or deferred background call
MAX_EVIDENCE = 10           # witnessed lines and fights shown to the call, oldest first
VIEW_LENGTH = 240           # characters kept for one impression

SUBSTANTIVE_KINDS = ('opinion', 'conversation', 'fell', 'fight', 'noted', 'said_self', 'said_player')

# "rhythm" precedes "view" for the same reason as diary.ENTRY_SCHEMA: settling spoken cadence first keeps
# contrasting companions from collapsing into generic summary prose on gpt-oss-120b.
PARTY_VIEW_SCHEMA = dict(
    type='object',
    additionalProperties=False,
    required=['rhythm', 'view'],
    properties=dict(
        rhythm=dict(
            type='string',
            description='How your talk runs, in a few words: sentence length and kind of words you use.',
        ),
        view=dict(
            type='string',
            description='One or two short sentences in first person ("I" / "me") saying how this travelling companion '
                        'sits with YOU personally — whether you respect, distrust, or bristle at them — strictly from '
                        'what you heard and saw, never a neutral third-person summary.',
        ),
    ),
)


def _fight_has_member(entry, member):
    if entry.get('kind') == 'fell':
        return member in (entry.get('people') or [])
    if entry.get('kind') != 'fight':
        return False
    source = entry.get('source') or {}
    return (member in (source.get('party') or [])
            or member in (source.get('fell') or [])
            or member in (entry.get('people') or []))


def due_member(record, party_with_you, *, exclude=(), now_played=0):
    """Return dict(member, evidence, previous, upto) for the first travelling party member whose witnessed
    lines/fights since their last 'party_view' opinion cross the threshold, or None."""
    skip = {str(x).strip() for x in (exclude or ()) if x}
    seen_names = set()
    candidates = []
    for raw in party_with_you or ():
        name = ' '.join(str(raw or '').split())
        if len(name) >= 2 and name not in skip and name not in seen_names:
            seen_names.add(name)
            candidates.append(name)
    if not candidates:
        return None

    fights_recent = None
    played_now = int(now_played or 0)
    for member in candidates:
        about = record.about(member, limit=30)
        opinions = [e for e in about if e.get('kind') == 'opinion'
                    and (e.get('source') or {}).get('party_view') == member]
        latest = opinions[0] if opinions else None
        if latest is not None:
            if played_now - int(latest.get('played') or 0) < COOLDOWN_PLAYED:
                continue
            after_id = int(latest['id'])
        else:
            after_id = 0

        conv = [e for e in about if int(e['id']) > after_id and e.get('kind') == 'conversation']
        if fights_recent is None:
            fights_recent = record.select(kinds=('fight', 'fell'), limit=40)
        shared_fights = [e for e in fights_recent if int(e['id']) > after_id and e.get('kind') == 'fight'
                         and _fight_has_member(e, member)]
        fell_entries = [e for e in fights_recent if int(e['id']) > after_id and e.get('kind') == 'fell'
                        and _fight_has_member(e, member)]

        if len(conv) < MIN_LINES and not (len(shared_fights) >= MIN_FIGHTS and len(conv) >= MIN_FIGHT_LINES):
            continue

        by_id = {e['id']: e for e in conv + shared_fights + fell_entries}
        ordered = sorted(by_id.values(), key=lambda e: (int(e.get('played') or 0), int(e['id'])))[-MAX_EVIDENCE:]
        if not ordered:
            continue
        return dict(
            member=member,
            evidence=[e['text'] for e in ordered],
            previous=latest['text'] if latest else '',
            upto=max(int(e['id']) for e in ordered),
        )
    return None


def about_member(record, name, *, limit=2):
    """Substantive visible entries for a travelling party member, newest opinion first, skipping bare
    module-arrival and party-join roster rows so stage-3 who-you-know carries real evidence."""
    if limit <= 0:
        return []
    entries = [e for e in record.about(name, limit=24) if e.get('kind') in SUBSTANTIVE_KINDS]
    if not entries:
        return []
    opinions = [e for e in entries if e.get('kind') == 'opinion'
                and (e.get('source') or {}).get('party_view') == name]
    if not opinions:
        opinions = [e for e in entries if e.get('kind') == 'opinion']
    if not opinions:
        return entries[:limit]
    first = opinions[0]
    rest = [e for e in entries if e['id'] != first['id']]
    return ([first] + rest)[:limit]


def view_messages(briefing_text, actor_name, member_name, evidence, *, previous='', voice=''):
    """Messages asking the companion what they make of member_name from witnessed lines and fights alone."""
    voice = ' '.join(str(voice or '').split())
    system = (
        briefing_text + '\n\n'
        + member_name + ' travels alongside you and your partner. State in one or two short sentences, in your own '
        'first-person voice ("I" / "me"), how ' + member_name + ' sits with YOU personally so far.\n'
        + ('HOW YOU TALK: ' + voice + ' Write the way you talk: your sentence length, your rhythm, and your kind of '
           'words. Someone blunt and clipped stays clipped; someone gentle or measured stays so.\n'
           if voice else 'Write in your own spoken cadence.\n')
        + 'DO NOT WRITE A NEUTRAL SUMMARY: Never write a detached third-person summary of their traits (such as "'
        + member_name + ' is cautious and focused on survival"). React from your own gut, convictions, and history — '
        'say whether their manner rubs you the wrong way, earns your respect, or puts you on guard, in everyday '
        'spoken words (never quote your own character-sheet labels like "fits my streetwise approach" or "matches my caution").\n'
        + 'STRICT GROUNDING RULE (NO OUTSIDE LORE): You are a person living through this road, NOT a reader of galactic '
        'history. You know ONLY what appears in WHAT YOU HEARD AND SAW OF THEM below. You know NOTHING of '
        + member_name + "'s past, homeworld, family, military record, former commanders, Jedi powers, crimes, clans, "
        'or secrets unless someone said those exact things in the lines below. Never guess, hint at, or supply '
        'outside backstory. Judge them strictly from how they spoke and acted in front of you, through your own '
        'temperament, values, and biases. Keep it under 35 words, with no game numbers, levels, or stats.'
    )
    user = 'WHAT YOU HEARD AND SAW OF ' + member_name.upper() + ' (oldest first)\n' + '\n'.join('- ' + x for x in evidence)
    if previous:
        user += ('\n\nWHAT YOU MADE OF THEM BEFORE\n' + previous
                 + '\n(Say what you make of them now after what happened since; do not repeat the same words.)')
    return [dict(role='system', content=system), dict(role='user', content=user)]


def check_view(value):
    if not isinstance(value, dict) or not isinstance(value.get('view'), str):
        raise ValueError('No view given.')
    view = ' '.join(value['view'].split()).strip('"\'')
    if len(view) < 12:
        raise ValueError('A view needs a whole thought.')
    return whole_sentences(view, VIEW_LENGTH)


def record_entry(actor_name, member_name, view_text):
    """The append-only 'opinion' line kept in the record."""
    actor = ' '.join(str(actor_name or '').split()) or 'Your companion'
    member = ' '.join(str(member_name or '').split())
    clean = ' '.join(str(view_text or '').split()).strip('"\'')
    return f'{actor} thinks of {member}: "{clean}"'
