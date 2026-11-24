"""Talking to the companion through the game's own conversation screen.

The companion's reply comes with a few things the player might say next. Each is a short label, as
the game's reply list shows them, and the full line the player's character then speaks. An option
that is an attempt carries the game's own tag and is decided by the game's own script:

  [Persuade]        k_con_perseasy / k_con_persmed / k_con_pershigh   the game rolls, with the player's real skill
  [Lie]             the same scripts: the game has no skill of its own for a lie, its [Lie] replies use Persuade
  [Force Persuade]  k_con_fperslow / k_con_fpershigh                  offered only when the player has the power

Nothing here decides an outcome or re-implements a rule. This module turns options into what the
engine's talkopen command takes, and reads back what the player did.
"""
import base64
import json

from .profile import TEMPERAMENT_OF

TRIES = ('none', 'persuade', 'force_persuade', 'lie')
HARDNESS = ('easy', 'medium', 'hard')
PERSUADE_CHECK = dict(easy='k_con_perseasy', medium='k_con_persmed', hard='k_con_pershigh')
# Affect Mind or Dominate Mind opens the lesser ones; only Dominate Mind opens the hardest, as in the game.
FORCE_GATE = dict(easy='k_con_fperslow', medium='k_con_fperslow', hard='k_con_fpershigh')
TAG = dict(persuade='[Persuade] ', force_persuade='[Force Persuade] ', lie='[Lie] ')
SAY_SOMETHING_ELSE = '[Say something else]'
LEAVE = "That's all for now."
# The owner's ruling (2026-11-14): what a player may change about how the two work together is changed in the
# conversation with them, on the game's own screen, so that nobody leaves the game for a web page. One row for each
# thing; a row reads how it stands now and, chosen, turns it to the other. No model is asked for any of it.
HOW_WE_WORK = '[How we work together]'
BACK = 'Back to talking.'
# A row that goes on to another exchange must have words for the player's character to say. Seen in a hidden game,
# 2026-11-14: with no words the game passes over the chosen row in an instant and reports only that it is waiting,
# so which row was chosen is lost. With words it holds the row for two seconds, and it is read then.
HOW_WE_WORK_SAID = 'Let us talk about how we work together.'
# A debt must show, or it is a number nobody feels: when they owe their partner enough to matter, the partner is
# offered a row to call it in. What is asked next is then asked on that debt.
CALL_IT_IN = '[Call in what they owe you]'
# Handing them something (the owner, 2026-11-14, from a played game: "I don't have a way to actually give her anything
# to equip"). It was only on a web page no player sees. A row opens what the player carries, as the game lists it;
# a thing chosen there is handed over by the game. No model is asked for any of it.
GIVE = '[Give them something]'
GIVE_SAID = 'I have something for you.'
# Seen in a frame of a hidden game, 2026-11-15: the screen shows seven rows; an eighth is there only after scrolling,
# and the row that leaves the conversation was the one out of sight.
ROWS = 7                # rows of the game's conversation screen that are in sight
GIVE_SHOWN = ROWS - 3   # things on one screen of it, beside more, back and leave
GIVE_MORE = 'Show me more of what I carry.'
CALL_IT_IN_SAID = 'You owe me. I am calling it in.'
# Their journal (approved idea 6, diary.py): a row once there is an entry, marked when one is new to the player. Each
# entry is one screen of it, newest first. No model is asked for any of it.
JOURNAL = '[Read their journal]'
JOURNAL_NEW = '[Read their journal (new)]'
JOURNAL_SAID = 'I would like to read your journal.'
JOURNAL_EARLIER = 'An earlier entry.'
JOURNAL_LATER = 'A later entry.'


def favour_note(causes):
    """What the reply is told when their partner calls in a debt."""
    return ('They are calling in what you owe them (' + ' '.join(causes)[:200] + '). It is a fair thing to do once. Answer as '
            'yourself: you may honour it, bargain over what it is worth, or resent being reminded. What they ask of you '
            'next is asked on that debt; do it, and the debt is paid.')
SETTINGS = (
    ('equipment', 'What they wear', (('companion', 'they choose for themselves'), ('player', 'you choose for them'))),
    ('level_ups', 'What they learn at a new level', (('companion', 'they choose for themselves'), ('player', 'you choose for them'))),
    ('fights', 'In a fight', ((True, 'they use all they have'), (False, 'plain attacks only'))),
    ('heals', 'Medpacs when one of you is badly hurt', ((True, 'they use them'), (False, 'they leave them be'))),
    ('speaks_first', 'Speaking without being spoken to', (('sometimes', 'sometimes'), ('never', 'never'))),
    ('thoughts', 'Their private thoughts put into words', ((True, 'on'), (False, 'off'))),
    ('notices', 'Notices when something changes between you', ((True, 'on'), (False, 'off'))),
    # Their own joule choices. The day every companion shares is on the game's Options page (settings_page.py).
    ('background', 'Their life between conversations', ((True, 'on'), (False, 'off'))),
    ('joules_cap', 'Their own joules a day', ((None, 'no limit of their own'), (25, '25'), (50, '50'), (100, '100'))),
    ('tts', 'Speaking aloud', ((True, 'on'), (False, 'off'))),
    ('stt', 'Speaking to them by microphone', ((False, 'off'), (True, 'on'))),
)
# What goes into their record when a choice that touches them is changed, so that they know of it (and may say what
# they think of it). {name} is the companion, {partner} the player's character.
SETTING_NOTED = {
    ('equipment', 'player'): '{partner} decided to choose what {name} wears from now on.',
    ('equipment', 'companion'): '{partner} left what {name} wears to {name} again.',
    ('level_ups', 'player'): '{partner} decided to choose what {name} learns at each new level from now on.',
    ('level_ups', 'companion'): '{partner} left what {name} learns at each new level to {name} again.',
    ('fights', False): '{partner} asked {name} to hold back in a fight: plain attacks only, no feats, powers or grenades.',
    ('fights', True): '{partner} told {name} to fight with all they have again.',
    ('heals', False): '{partner} asked {name} to leave the medpacs alone.',
    ('heals', True): '{partner} told {name} to use the medpacs again when one of them is badly hurt.',
    ('background', False): '{partner} asked {name} to keep their thinking to the times the two of them talk.',
    ('background', True): '{partner} left {name} free to think things over on their own time again.',
}
# What starts a conversation when the player turns to the companion. A stage direction, not the player's words.
TURN_TO_TALK = '[Your partner has turned to you to talk. Say what you would say to them now, as yourself: a word of greeting, or what is on your mind.]'

OPTIONS_SCHEMA = dict(type='array', minItems=3, maxItems=4, items=dict(
    type='object', additionalProperties=False, required=['label', 'line', 'attempt', 'hard'],
    properties=dict(label=dict(type='string', maxLength=70), line=dict(type='string', maxLength=300),
                    attempt=dict(type='string', enum=list(TRIES)), hard=dict(type='string', enum=list(HARDNESS)))))


def options_rules(name):
    """What the reply is asked for besides the reply itself: what the player might say next."""
    return (
        '- OPTIONS. Besides your reply, give three or four things your partner might say to you next, for them to '
        'choose from. They are your partner\'s words, not yours, in a plain voice of their own.\n'
        '  label: a short summary of what they would say, about five words, as a list of replies shows it '
        '(for example a label can read "Ask about her past").\n'
        '  line: the full words their character then speaks, one or two sentences. It says what the label '
        'promised; it does not repeat the label.\n'
        '  attempt: "none" for ordinary talk. "persuade" when they would be trying to talk you into something you '
        'do not want or do not believe. "lie" when they would tell you something untrue to get their way. '
        '"force_persuade" when they would bend your mind with the Force.\n'
        '  hard: how hard that would be with you as things stand between you: "easy", "medium" or "hard". For '
        'ordinary talk answer "easy".\n'
        '  Make them different in stance: one that draws you out or is kind, one practical about what lies ahead, '
        'one that pushes or challenges you. Take them from what was just said and what is happening, never from '
        'a stock list. At most one "persuade", one "lie" and one "force_persuade", and only where one would be natural.\n')


def how_to_talk(name):
    """The game's own notice of how to talk to them: shown once when they are first beside the player."""
    return f'Click {name} to talk with them. Press Enter to type to them.'


def notice(name, before, after):
    """What the game tells the player when something between the two has changed: short lines, shown one at a
    time (the game's notice bar holds one line), none when nothing has. before and after: dict(trust, regard, balance, scores), where balance above zero is what the
    companion owes the player and scores is how many they hold for having been made to do something."""
    parts = []
    if after['trust'] != before['trust']:
        parts.append(f"{name} trusts you {'more' if after['trust'] > before['trust'] else 'less'}.")
    if after['regard'] != before['regard']:
        parts.append(f"{name} thinks {'better' if after['regard'] > before['regard'] else 'less'} of you.")
    if after['balance'] > before['balance']:
        parts.append(f'{name} owes you for that.' if after['balance'] > 0 else f'You owe {name} less than you did.')
    elif after['balance'] < before['balance']:
        parts.append(f'You owe {name} for that.' if after['balance'] < 0 else f'{name} owes you less than they did.')
    if after['scores'] > before['scores']:
        parts.append(f'{name} will remember being made to do that.')
    elif after['scores'] < before['scores']:
        parts.append(f'{name} has settled a score with you.')
    return parts


JOB_SHOWN = 44     # characters of a job's goal that fit on the game's notice bar beside the rest


def job_notice(name, goal, why=None):
    """What the game tells the player when they take a job on (why is None) or it ends."""
    goal = ' '.join(str(goal).split())
    goal = goal if len(goal) <= JOB_SHOWN else goal[:JOB_SHOWN - 1].rstrip() + '\u2026'
    return f'{name} has taken on a job: "{goal}"' if why is None else f'{name}\'s job ("{goal}") is over: {why}.'


def lean(options, balance, tells=2, grudge=False, need=False, others=None):
    """The [Persuade] and [Lie] options, made easier or harder by what is owed between them: one who owes their
    partner is easier to talk round, one who is owed is harder; one still holding a score for having been made
    to do something is harder again; and one in real need (badly hurt) is easier. others: how many besides them
    travel with their partner, by the game (None: not known). The only one there is harder to talk round, since
    their partner has nobody else to turn to; one of several is easier. Never past the ends."""
    step = (-1 if balance >= tells else 1 if balance <= -tells else 0) + (1 if grudge else 0) - (1 if need else 0)
    if type(others) is int:
        step += 1 if others == 0 else -1 if others >= 2 else 0
    if not step:
        return options
    out = []
    for option in options:
        if option.get('attempt') in ('persuade', 'lie'):
            at = max(0, min(len(HARDNESS) - 1, HARDNESS.index(option['hard']) + step))
            option = dict(option, hard=HARDNESS[at])
        out.append(option)
    return out


def fit_options(value):
    """The options in the shape the rest relies on. Malformed ones are dropped; a model's own tag is removed."""
    out = []
    for item in value if isinstance(value, list) else []:
        if not isinstance(item, dict) or not isinstance(item.get('label'), str) or not isinstance(item.get('line'), str):
            continue
        label = ' '.join(item['label'].split())
        while label.startswith('[') and ']' in label:      # the tag is ours to put, from the attempt
            label = label[label.index(']') + 1:].strip()
        line = ' '.join(item['line'].split())[:300]
        attempt = item.get('attempt') if item.get('attempt') in TRIES else 'none'
        hard = item.get('hard') if item.get('hard') in HARDNESS else 'easy'
        if label and line and not any(o['label'].lower() == label.lower() for o in out):
            out.append(dict(label=label[:70], line=line, attempt=attempt, hard=hard))
    return out[:4]


# The owner, 2026-11-13, of his first session: their line did not stay long enough to read, and their lips moved too
# fast. The engine times a line with no voice at 16 characters a second, 14 seconds at most, and moves the mouth at
# the speed of its generic talking loop. Both are asked for here instead; an engine that does not know them ignores them.
READ_PACE = 11       # characters a second their line is given to be read
READ_LEAST, READ_MOST = 4, 45
MOUTH_SPEED = 0.35   # of the game's own talking loop (0.5 was still "a little too fast", the owner, 2026-11-14)


def reading_seconds(text):
    """How long their line holds the conversation screen before the replies are offered."""
    return max(READ_LEAST, min(READ_MOST, round(2 + len(text) / READ_PACE)))


def exchange(reply, options, player_tag='', hold=45, owed=(), give=False, journal=None, extra=(), *, stt=False, read_seconds=None):
    """(what talkopen takes, what each row of the reply list means) for one exchange.

    Every row the engine may show is in `rows`, in order: the generated options, then the two that are
    always there. A row is dict(kind='option', option=...) or dict(kind='type') or dict(kind='leave').
    journal: None when they have written nothing yet, else whether an entry is new to the player.
    extra: optional [(wire_dict, row_dict), ...] contextual rows (at most 2 kept so generated options fit).
    """
    from . import voice as voices
    rows, wire = [], []
    shown_extra = list(extra or ())[:2]
    # Every row stays in sight: the rows that are always there come first in the count, and of what they might
    # say next only as many as still fit are offered.
    fixed = 3 + bool(give) + bool(owed) + (journal is not None) + len(shown_extra)
    for option in list(options)[:max(0, ROWS - fixed)]:
        entry = dict(TAG.get(option['attempt'], '') and dict(label=TAG.get(option['attempt'], '') + option['label'], line=option['line'])
                     or dict(label=option['label'], line=option['line']))
        if option['attempt'] in ('persuade', 'lie'):
            entry['check'] = PERSUADE_CHECK[option['hard']]
        elif option['attempt'] == 'force_persuade':
            entry['showIf'] = FORCE_GATE[option['hard']]
        wire.append(entry)
        rows.append(dict(kind='option', option=option))
    if stt:
        wire.append(dict(label=voices.SPEAK_OR_TYPE, line=voices.SPEAK_OR_TYPE_SAID))
        rows.append(dict(kind='stt_listen'))
    else:
        wire.append(dict(label=SAY_SOMETHING_ELSE, line='', end=True))
        rows.append(dict(kind='type'))
    wire.append(dict(label=HOW_WE_WORK, line=HOW_WE_WORK_SAID))
    rows.append(dict(kind='settings'))
    if give:   # the game can list what the player carries and hand a thing over
        wire.append(dict(label=GIVE, line=GIVE_SAID))
        rows.append(dict(kind='give', page=0))
    if owed:   # what they owe their partner, by its causes: it may be called in
        wire.append(dict(label=CALL_IT_IN, line=CALL_IT_IN_SAID))
        rows.append(dict(kind='favour', causes=list(owed)))
    if journal is not None:
        wire.append(dict(label=JOURNAL_NEW if journal else JOURNAL, line=JOURNAL_SAID))
        rows.append(dict(kind='journal', page=0, opened=True))
    for w_row, r_row in shown_extra:
        wire.append(w_row)
        rows.append(r_row)
    wire.append(dict(label=LEAVE, line=LEAVE, end=True))
    rows.append(dict(kind='leave'))
    read_dur = reading_seconds(reply) if read_seconds is None else int(read_seconds)
    return dict(line=reply, playerTag=player_tag or '', hold=int(hold), read=read_dur, mouth=MOUTH_SPEED,
                options=wire), rows


def journal_exchange(name, entries, page=0, player_tag='', hold=120):
    """(what talkopen takes, what each row means) for one entry of their journal. entries: as kept, oldest first;
    page 0 is the newest. Rows: dict(kind='journal', page=...) for an earlier and a later entry where there is one,
    then dict(kind='back') and dict(kind='leave')."""
    entries = [e for e in entries or [] if isinstance(e, dict) and e.get('entry')]
    rows, wire = [], []
    if not entries:
        line = f'({name} has written nothing yet.)'
    else:
        page = page if type(page) is int and 0 <= page < len(entries) else 0
        entry = entries[-1 - page]
        heading = f"({name}'s journal, entry {entry.get('n') or len(entries) - page}" + (
            f", {entry['place']}" if entry.get('place') else '') + f": {entry.get('title') or 'untitled'}.) "
        line = screen_line(heading + entry['entry'])
        if page + 1 < len(entries):
            wire.append(dict(label=JOURNAL_EARLIER, line=JOURNAL_EARLIER))
            rows.append(dict(kind='journal', page=page + 1))
        if page > 0:
            wire.append(dict(label=JOURNAL_LATER, line=JOURNAL_LATER))
            rows.append(dict(kind='journal', page=page - 1))
    wire.append(dict(label=BACK, line=BACK))
    rows.append(dict(kind='back'))
    wire.append(dict(label=LEAVE, line=LEAVE, end=True))
    rows.append(dict(kind='leave'))
    # Read at the player's own pace: the rows are there at once (nobody is speaking it), and the page holds a while.
    return dict(line=line, playerTag=player_tag or '', hold=int(hold), read=2, mouth=0.1, options=wire), rows


# Making the companion, in the game (the owner's ruling, 2026-11-14: "a UI element where I get to pick how the
# player2 NPC is generated", inside the game). A few questions on the game's own conversation screen before they
# exist; any of them, and all that follow, may be left to chance. Their name and the rest of who they are is written
# for them, as it always was.
SURPRISE = 'Surprise me, on this and the rest.'
THEIRS = 'Let them say that themselves.'
WAIT_FOR_THEM = 'Wait for them.'
CREATION = (
    ('gender', 'Someone is about to join you. Who are they?', (('female', 'A woman.'), ('male', 'A man.'))),
    ('class_name', 'What have they lived by?', (('scout', 'Their hands and their wits: a scout.'),
                                               ('soldier', 'Their training: a soldier.'),
                                               ('scoundrel', 'Their luck and a quick tongue: a scoundrel.'))),
    ('arms', 'What do they fight with?', (('pistol', 'A blaster pistol.'), ('rifle', 'A blaster rifle.'), ('blade', 'A blade.'),
                                          ('two_blades', 'A blade in each hand.'), ('own', THEIRS))),
    ('moved', 'How easily do things get to them?', (('rarely', 'Hardly ever.'), ('sometimes', 'Now and then.'),
                                                    ('easily', 'At almost anything.'), ('own', THEIRS))),
    ('holds', 'And once something has got to them, how long do they hold on to it?',
     (('lets_go', 'It is gone within the hour.'), ('a_while', 'They carry it a while.'), ('for_long', 'For a long time.'))),
)
ON_THEIR_WAY = '(They are on their way. Writing who they are takes a moment.)'


def creation_exchange(step, player_tag='', hold=45):
    """(what talkopen takes, what each row means) for one question of making the companion. step: 0 to
    len(CREATION) - 1. Rows: dict(kind='choose', key=..., value=...), then dict(kind='surprise'), then
    dict(kind='leave') (not now: nobody is made)."""
    key, question, choices = CREATION[step]
    wire = [dict(label=label, line=label) for _, label in choices] + [dict(label=SURPRISE, line=SURPRISE),
                                                                       dict(label='Not now.', line='', end=True)]
    rows = [dict(kind='choose', key=key, value=value) for value, _ in choices] + [dict(kind='surprise'), dict(kind='leave')]
    return dict(line='(' + question + ')', playerTag=player_tag or '', hold=int(hold), read=2, mouth=0.1, options=wire), rows


TURNING = '({name} turns to you.)'
NEVER_MIND = 'Never mind.'


def turning_exchange(name, player_tag=''):
    """The screen from the moment the player clicks them until their answer comes. Seen in a hidden game,
    2026-11-14: the answer took 18 seconds on the free model, nothing showed that the click had been taken, and the
    game's own lesson took the conversation screen meanwhile, so the conversation never opened. The screen is
    theirs at once; one row leaves it."""
    return (dict(line=TURNING.format(name=name), playerTag=player_tag or '', hold=120, read=1, mouth=0.1,
                 options=[dict(label=NEVER_MIND, line=NEVER_MIND, end=True)]), [dict(kind='leave')])


def creation_wait(player_tag=''):
    """The screen while they are being written: one thing to choose, which holds the screen until they arrive."""
    return (dict(line=ON_THEIR_WAY, playerTag=player_tag or '', hold=120, read=2, mouth=0.1,
                 options=[dict(label=WAIT_FOR_THEM, line=WAIT_FOR_THEM)]), [dict(kind='wait')])


def creation_next(step, picked):
    """The question that follows, or None when there is nothing more to ask. One who is left to say for
    themselves how they take things is not asked how long they hold on to it."""
    following = step + 1
    if following < len(CREATION) and CREATION[following][0] == 'holds' and picked.get('moved') in (None, 'own'):
        following += 1
    return following if following < len(CREATION) else None


def creation_choices(picked):
    """What was picked on the screen, as persona.resolve_creation takes it. Anything not picked is left to chance,
    and a temperament not picked in full is left to them."""
    temperament = TEMPERAMENT_OF.get((picked.get('moved'), picked.get('holds')), 'own')
    chosen = dict(gender=picked.get('gender', 'random'), class_name=picked.get('class_name', 'random'), temperament=temperament)
    if picked.get('arms') not in (None, 'own'):
        chosen['arms'] = picked['arms']
    return chosen


SETTINGS_SHOWN = ROWS - 3    # choices on one screen of them, beside more, back and leave
SETTINGS_MORE = 'More choices.'


def settings_exchange(profile, player_tag='', hold=45, page=0, part_ways=False):
    """(what talkopen takes, what each row means) for the exchange that shows how the two work together. A row that
    changes something is dict(kind='set', key=..., value=the value it would be turned to, page=this screen); then
    dict(kind='settings', page=the next) when there are more than fit, dict(kind='back') and dict(kind='leave')."""
    rows, wire = [], []
    pages = max(1, -(-len(SETTINGS) // SETTINGS_SHOWN))
    page = page % pages if type(page) is int else 0
    for key, title, choices in SETTINGS[page * SETTINGS_SHOWN:(page + 1) * SETTINGS_SHOWN]:
        at = next((i for i, (value, _) in enumerate(choices) if value == profile.get(key)), 0)
        other = choices[(at + 1) % len(choices)]
        wire.append(dict(label=f'{title}: {choices[at][1]}. [Change to: {other[1]}]', line=f'{title}: {other[1]}.'))
        rows.append(dict(kind='set', key=key, value=other[0], page=page))
    if pages > 1:
        wire.append(dict(label=SETTINGS_MORE, line=SETTINGS_MORE))
        rows.append(dict(kind='settings', page=(page + 1) % pages))
    if part_ways and len(wire) < ROWS - 2:
        wire.append(dict(label='[Part ways here]', line='This is where our paths part. Let us say goodbye here.'))
        rows.append(dict(kind='retire_ask'))
    wire.append(dict(label=BACK, line=BACK))
    rows.append(dict(kind='back'))
    wire.append(dict(label=LEAVE, line=LEAVE, end=True))
    rows.append(dict(kind='leave'))
    line = (f"(How you and {profile['name']} work together: {profile['name']}'s own, not another companion's. Choose a "
            f"line to change it. What every companion shares is in Options, Companions.)")
    return dict(line=line, playerTag=player_tag or '', hold=int(hold), read=2, mouth=0.1, options=wire), rows


def carried(items):
    """What the player carries and could hand over, one row for each kind of thing, by name: [dict(tpl, name, count)]."""
    kinds = {}
    for item in items or []:
        if isinstance(item, dict) and isinstance(item.get('tpl'), str) and item['tpl']:
            kind = kinds.setdefault(item['tpl'].lower(), dict(tpl=item['tpl'], name=' '.join(str(item.get('name') or item['tpl']).split())[:48], count=0))
            kind['count'] += item['stack'] if type(item.get('stack')) is int and item['stack'] > 0 else 1
    return sorted(kinds.values(), key=lambda kind: (kind['name'].lower(), kind['tpl'].lower()))


def give_exchange(name, items, page=0, said='', player_tag='', hold=45):
    """(what talkopen takes, what each row means) for handing them something. items: what the game lists in the
    player's pack. Rows: dict(kind='hand', tpl=..., name=...) for each thing on this screen of it, then
    dict(kind='give', page=the next) when there is more, then dict(kind='back') and dict(kind='leave'). said: what
    came of the last thing chosen, shown in place of the question."""
    kinds = carried(items)
    pages = max(1, -(-len(kinds) // GIVE_SHOWN))
    page = page % pages if type(page) is int else 0
    rows, wire = [], []
    for kind in kinds[page * GIVE_SHOWN:(page + 1) * GIVE_SHOWN]:
        wire.append(dict(label=kind['name'] + (f" (x{kind['count']})" if kind['count'] > 1 else ''), line=f"Take this: {kind['name']}."))
        rows.append(dict(kind='hand', tpl=kind['tpl'], name=kind['name']))
    if pages > 1:
        wire.append(dict(label=GIVE_MORE, line=GIVE_MORE))
        rows.append(dict(kind='give', page=(page + 1) % pages))
    wire.append(dict(label=BACK, line=BACK))
    rows.append(dict(kind='back'))
    wire.append(dict(label=LEAVE, line=LEAVE, end=True))
    rows.append(dict(kind='leave'))
    line = said or (f'(What do you hand {name}?)' if kinds else '(You carry nothing you could hand over.)')
    return dict(line=line, playerTag=player_tag or '', hold=int(hold), read=2, mouth=0.1, options=wire), rows


def handed_line(name, thing, worn=''):
    """What the screen says once a thing has been handed over."""
    return f'(You handed {name} {thing}.' + (' ' + worn if worn else '') + ' Anything else?)'


def encode(spec):
    """One word for the console."""
    return base64.b64encode(json.dumps(spec, ensure_ascii=False).encode('utf-8')).decode('ascii')


def outcome(state, rows):
    """What the player did in the exchange on screen, from the engine's talkstate, or None while they are
    still reading or choosing. Returns dict(kind='option'|'type'|'leave', option=?, passed=True|False|None).

    passed is the game's own verdict for a [Persuade] or [Lie]; None for an option the game did not check.
    A [Force Persuade] that could be chosen at all has worked: the game only offers it to one who has the power.
    """
    if state.get('node') not in ('said', 'waiting') or not 0 <= state.get('option', -1) < len(rows):
        return None
    row = rows[state['option']]
    if row['kind'] != 'option':
        return dict(kind=row['kind'], option=None, passed=None, row=row)
    passed = bool(state.get('passed')) if state.get('checked') else None
    if row['option']['attempt'] == 'force_persuade':
        passed = True
    return dict(kind='option', option=row['option'], passed=passed)


def attempt_note(option, passed):
    """What the reply is told about an attempt and how the game ruled on it, or '' for ordinary talk."""
    if option['attempt'] == 'none':
        return ''
    if option['attempt'] == 'force_persuade':
        return ('They reached into your mind with the Force, and it took hold. You find yourself agreeing and doing as '
                'they said, without knowing why. Answer as someone who has been moved this way: you go along with it.')
    what = 'talk you into this' if option['attempt'] == 'persuade' else 'get their way with something that is not true'
    if passed:
        return (f'They tried to {what}, and by the way of this world it worked on you this time. You are moved: go along '
                'with it, in your own voice. You need not pretend to like it, and you are not a different person for it.')
    return (f'They tried to {what}, and it did not work on you. You are not moved: refuse, doubt or deflect, in your '
            'own voice, as firmly as your temper has it.')


def screen_line(reply, limit=600):
    """The reply as the conversation screen can hold it: whole sentences within the limit."""
    reply = ' '.join(reply.split())
    if len(reply.encode('utf-8')) <= limit:
        return reply
    cut = reply.encode('utf-8')[:limit].decode('utf-8', 'ignore')
    stop = max(cut.rfind('. '), cut.rfind('! '), cut.rfind('? '))
    return cut[:stop + 1] if stop > limit // 3 else cut.rstrip() + '...'
