"""Promise discipline (night-run queue item 9): what the companion says it will do is either done or taken back
honestly.

Seen 2026-11-19 on gpt-oss-120b (explorer, Manaan): asked to open a locked door, the reply was "Sure, I'll try to
blast that door open." with no action set, and nothing came of it, nor was it ever spoken of again.

The model says, in each reply, what that reply promises and whether the same answer's own action carries it out
("now") or it waits for another moment ("later"). Code checks only what code can check: whether that answer set an
action or a job at all. A promise nothing carries out is kept (one at a time), put in front of every reply until the
model settles it, doing it now or taking it back, and how it ended goes into their record. One left unsettled for
LAPSE_SECONDS of play is recorded as not kept, and let go. Nothing here reads the words of a reply.
"""

WHAT_LENGTH = 120
LAPSE_SECONDS = 1800        # of play: a promise neither kept nor taken back by then was not kept
SETTLED = ('still_meant', 'doing_it', 'taking_it_back')

SCHEMA = dict(anyOf=[dict(type='null'), dict(type='object', additionalProperties=False, required=['what', 'when'],
                                              properties=dict(what=dict(type='string', maxLength=WHAT_LENGTH),
                                                              when=dict(type='string', enum=['now', 'later'])))])
SETTLED_SCHEMA = dict(type='string', enum=list(SETTLED))

RULE = ('- "promised": when your reply says you will do something, what it is in a few words of your own, with "when": '
        '"now" when the intent you set in this same answer does it, "later" when it waits for another moment. null '
        'when your reply promises nothing. Never say you will do a thing now and set keep: set the intent that does '
        'it, or say plainly that you cannot or will not.\n')


def clean(value):
    """A promise as code keeps it, or None."""
    if not isinstance(value, dict) or not isinstance(value.get('what'), str) or not value['what'].strip():
        return None
    try:
        said = float(value.get('said') or 0)
    except (TypeError, ValueError):
        said = 0.0
    return dict(what=' '.join(value['what'].split())[:WHAT_LENGTH], when='later' if value.get('when') == 'later' else 'now',
                said=said, module=str(value.get('module') or ''))


def take(value):
    """(promised, settled), lifted out of an answer before the rest is checked. promised: dict(what, when) or None;
    settled: one of SETTLED or None. A missing or malformed one is simply absent: it never costs the reply."""
    if not isinstance(value, dict):
        return None, None
    promised, settled = value.pop('promised', None), value.pop('promise_settled', None)
    promised = clean(promised)
    if promised and promised['what'].lower().strip('."\'') in ('null', 'none', 'nothing', 'n/a'):
        promised = None
    return (dict(what=promised['what'], when=promised['when']) if promised else None,
            settled if settled in SETTLED else None)


def carried(promised, acting, task):
    """Whether the answer that made the promise carries it itself: "now" by an action set in it, "later" by a job
    taken on in it. acting: the answer set an intent other than keep."""
    return bool(promised) and ((promised['when'] == 'now' and acting) or (promised['when'] == 'later' and bool(task)))


def lines(held, played):
    """The promise they have not kept, in front of them while it is open. '' when there is none."""
    held = clean(held)
    if not held:
        return ''
    ago = max(0, int((float(played or 0) - held['said']) // 60))
    return ('WHAT YOU SAID YOU WOULD DO, AND HAVE NOT\n"' + held['what'] + '" (said ' +
            ('just now' if ago < 1 else f'{ago} minute{"s" if ago != 1 else ""} ago') + '). Settle it in "promise_settled": '
            'doing_it when the intent you set in this answer does it now; taking_it_back when you cannot or will not, and '
            'then say so plainly in your reply, as someone keeping their word would; still_meant only while it waits for '
            'a moment that has not come yet.')


def kept_words(name, what):
    return f'{name} did what they had said they would: "{what}".'


def taken_back_words(name, what):
    return f'{name} took back what they had said they would do: "{what}", and said so.'


def not_kept_words(name, what):
    return f'{name} said they would "{what}" and never did.'
