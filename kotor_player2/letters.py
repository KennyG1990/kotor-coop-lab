"""Physical companion-written Datapad letters & keepsakes in Party Inventory (Wave 5 F17 / P19).

At defining moments of the journey — crossing into deep trust (`trust >= 75`), awakening to the Force,
surviving major campaign milestones (`taris_escaped`, `leviathan_escaped`, `unknown_world`, `star_forge`),
or parting ways permanently (`farewell`) — the companion writes a personal first-person note in their
own voice and places a real custom-titled Plot Datapad (`g_i_datapad001` via `coopnote` /
`bridge.write_datapad`) directly into KotOR's vanilla `Party Inventory`.

Because `coopnote` stamps `SaveRecordOriginKind::PartyInventoryItem` provenance and `Plot = 1`:
- Every letter appears in vanilla `inventory.gui` under `All`, `Quest Items`, and `Datapads` with the
  companion's custom title in `LB_ITEMS` and full letter text in `LB_DESCRIPTION`.
- Every letter survives `.sav` save + reload round-trips intact and cannot be accidentally sold to a
  merchant.
"""
import re

TRUST_LETTER_FLOOR = 75
CHECK_EVERY_SECONDS = 4.0

LETTER_TRIGGERS = (
    'trust_bond',
    'jedi_awakened',
    'milestone_taris_escaped',
    'milestone_leviathan_escaped',
    'milestone_unknown_world',
    'milestone_star_forge',
    'farewell',
)

MILESTONE_OCCASIONS = dict(
    taris_escaped=(
        'You and {partner} barely escaped Taris alive as the Sith fleet reduced the surface to ash. '
        'Now that there is a quiet moment, write a personal datapad note to {partner} about what surviving that '
        'meant to you and why you are still standing beside them.'
    ),
    leviathan_escaped=(
        'You and {partner} just fought your way off Admiral Saul Karath\'s flagship, the Leviathan. '
        'Write a private datapad note for {partner} reflecting on what happened aboard that ship and where the two of you stand.'
    ),
    unknown_world=(
        'The Ebon Hawk has crash-landed on the uncharted world beneath the Star Forge. '
        'Before whatever comes next, leave a personal datapad note in {partner}\'s pack.'
    ),
    star_forge=(
        'You and {partner} have boarded the Star Forge itself for the final push. '
        'Write one honest datapad letter to leave in {partner}\'s pack in case neither of you gets another quiet hour.'
    ),
)

LETTER_SCHEMA = dict(
    type='object',
    additionalProperties=False,
    required=['title', 'body'],
    properties=dict(
        title=dict(type='string', maxLength=72),
        body=dict(type='string', maxLength=850),
    ),
)


def clean_sent(value):
    """Normalize `profile['letters_sent']` list of trigger keys."""
    if not isinstance(value, list):
        return []
    out = []
    for item in value:
        key = str(item or '').strip()
        if key in LETTER_TRIGGERS and key not in out:
            out.append(key)
    return out


def next_due_trigger(profile, context=None):
    """Return `(trigger_key, occasion_text)` when an automatic datapad letter is newly earned, else `None`."""
    if not isinstance(profile, dict) or not profile.get('introduced') or not profile.get('sheet'):
        return None
    ctx = context if isinstance(context, dict) else {}
    if ctx.get('fighting') or not ctx.get('connected', True):
        return None
    sent = set(clean_sent(profile.get('letters_sent')))
    partner = str(((ctx.get('leader') or {}).get('name')) or 'your partner').strip() or 'your partner'

    # 1. Campaign milestones already witnessed on this branch
    for mkey in ('taris_escaped', 'leviathan_escaped', 'unknown_world', 'star_forge'):
        tkey = f'milestone_{mkey}'
        if mkey in (profile.get('milestones_seen') or ()) and tkey not in sent:
            return tkey, MILESTONE_OCCASIONS[mkey].format(partner=partner)

    # 2. Force awakening reflection
    jedi_state = profile.get('jedi') if isinstance(profile.get('jedi'), dict) else {}
    if jedi_state.get('awakened') and 'jedi_awakened' not in sent:
        pname = str(jedi_state.get('awakened_power_name') or 'the Force').strip()
        return (
            'jedi_awakened',
            f'With {partner}\'s help, the Force just woke in you ({pname}) after a lifetime of mistaking those '
            f'instincts for luck. Write a personal datapad note to {partner} trying to put into your own plain words '
            'what that feels like and what you owe them for helping you find it.',
        )

    # 3. Deep trust loyalty keepsake (`trust >= 75`)
    trust = int(((profile.get('bond') or {}).get('trust')) if isinstance(profile.get('bond'), dict) else 25)
    if trust >= TRUST_LETTER_FLOOR and 'trust_bond' not in sent:
        return (
            'trust_bond',
            f'After everything you and {partner} have survived together, you trust {partner} completely. '
            f'Leave a short, unguarded personal datapad note in {partner}\'s pack saying in your own way why you '
            'have their back on this road.',
        )

    return None


def farewell_occasion(partner):
    partner = str(partner or 'your partner').strip() or 'your partner'
    return (
        f'You and {partner} are parting ways here for good on this journey. Before you walk away, leave a farewell '
        f'datapad letter in {partner}\'s pack — honest, personal, remembering the road you shared, and signed with your name.'
    )


def datapad_tag(name, trigger_key):
    slug = re.sub(r'[^a-z0-9]+', '', str(name or 'comp').lower())[:8] or 'comp'
    tslug = re.sub(r'[^a-z0-9]+', '', str(trigger_key or 'note').lower())[:14] or 'note'
    return f'p2_{slug}_{tslug}'[:30]


def format_title(raw_title, own_name):
    """Ensure every datapad title clearly names the companion in `inventory.gui` (`<= 72` chars)."""
    own = str(own_name or 'Companion').strip() or 'Companion'
    clean = ' '.join(str(raw_title or '').strip().strip('"').split())
    if not clean:
        return f"{own}'s Datapad"
    if own.lower() not in clean.lower():
        clean = f"{own}'s Datapad — {clean}"
    return clean[:72].rstrip(' -—,:;')


def format_body(raw_body, own_name):
    """Clean datapad body text and ensure it carries a natural sign-off (`<= 900` chars)."""
    own = str(own_name or 'Companion').strip() or 'Companion'
    lines = [' '.join(ln.split()) for ln in str(raw_body or '').replace('\r\n', '\n').split('\n')]
    text = '\n\n'.join(ln for ln in lines if ln).strip()
    if len(text) < 20:
        raise ValueError('datapad letter body too short')
    text = text[:860].rstrip()
    if own.lower() not in text[-60:].lower():
        text = f'{text}\n\n— {own}'
    return text


def check_letter(value, *, own_name='Companion'):
    """Validate `LETTER_SCHEMA` response."""
    if not isinstance(value, dict):
        raise ValueError('invalid datapad letter response')
    title = format_title(value.get('title'), own_name)
    body = format_body(value.get('body'), own_name)
    return dict(title=title, body=body)


def fallback_letter(profile, trigger_key, *, partner=''):
    """In-character deterministic fallback used only when running without a live model (offline/bot mode)."""
    own = str((profile or {}).get('name') or 'Companion').strip() or 'Companion'
    who = str(partner or 'friend').strip() or 'friend'
    home = str((((profile or {}).get('sheet') or {}).get('identity') or {}).get('homeworld') or 'home')
    if trigger_key == 'farewell':
        title = format_title('Parting Note', own)
        body = format_body(
            f'{who},\nI was never much for long goodbyes, so I am leaving this in your pack instead. '
            f'Walking beside you beat every quiet year since {home}. Keep your head down and watch your corners.',
            own,
        )
    elif trigger_key == 'jedi_awakened':
        title = format_title('What Woke Up', own)
        body = format_body(
            f'{who},\nStill trying to steady my hands after what happened. All my life I called those moments luck. '
            'Thank you for being patient enough to show me what was really there.',
            own,
        )
    else:
        title = format_title('For the Road Ahead', own)
        body = format_body(
            f'{who},\nWanted to put this down while things are quiet. Whatever waits at the next docking bay, '
            f'you do not have to carry it alone. Glad I took this berth.',
            own,
        )
    return dict(title=title, body=body)


def letter_messages(briefing_text, *, partner='', occasion='', recent=()):
    """Prompt asking the companion to write a physical first-person datapad letter for `partner`."""
    partner = partner or 'your partner'
    rec_block = ''
    if recent:
        rec_lines = '\n'.join(f'  - {r}' for r in list(recent)[-6:] if r)
        if rec_lines:
            rec_block = f'\nShared moments from your journey:\n{rec_lines}\n'
    system = (
        f'You are writing a personal datapad note to slip into {partner}\'s pack.\n'
        f'Occasion: {occasion}\n'
        '- Write in first person, in your own natural voice, vocabulary, and temperament — grounded in who you are '
        'and what the two of you have actually lived through.\n'
        '- "title": a short datapad subject line (3 to 7 words, no quotes).\n'
        '- "body": 2 to 5 sentences (60 to 140 words), addressed to ' + partner + ', signed with your name at the end.\n'
        'Never mention video-game stats, quests, schemas, alignment numbers, or mechanics.\n\n'
        + briefing_text
        + rec_block
    )
    return [dict(role='system', content=system), dict(role='user', content='Write the datapad note.')]


def deliver_letter(ctrl, trigger_key, letter, *, module=''):
    """Inscribe `letter` into Party Inventory via `bridge.write_datapad`, mark `letters_sent`, and record it."""
    prof = ctrl.profile.snapshot()
    own = prof['name']
    partner = ctrl._partner_name()
    tag = datapad_tag(own, trigger_key)
    res = ctrl.bridge.write_datapad(letter['title'], letter['body'], tag=tag)
    ctrl.profile.mark_letter_sent(trigger_key)
    notice = f'{own} left a datapad in your pack: "{letter["title"]}"'
    ctrl._tell(notice)
    try:
        ctrl._memory().append(
            'noted',
            f'{own} wrote a personal datapad note for {partner} titled "{letter["title"]}" and left it in their pack.',
            how='lived',
            people=[partner],
            module=module or (ctrl.state.get('context') or {}).get('module') or '',
            source=dict(letter=trigger_key, tag=tag, title=letter['title']),
        )
    except Exception:
        pass
    ctrl._set(last_action=notice)
    return res


def watch(ctrl, context, now):
    """Non-blocking background watcher on `Controller.tick()` for milestone / trust / awakening datapad letters."""
    pending = getattr(ctrl, 'letter_pending', None)
    if pending is not None:
        fut, epoch, trigger_key, mod = pending
        if not fut.done():
            return
        ctrl.letter_pending = None
        if epoch != ctrl.epoch or ctrl.state.get('mode') != 'player2' or not getattr(ctrl.bridge, 'host', None):
            return
        try:
            letter = fut.result()
            deliver_letter(ctrl, trigger_key, letter, module=mod)
        except Exception:
            pass
        return

    last_check = getattr(ctrl, 'letter_checked_at', float('-inf'))
    if now - last_check < CHECK_EVERY_SECONDS:
        return
    ctrl.letter_checked_at = now
    if ctrl.state.get('mode') != 'player2' or ctrl.pending is not None or not getattr(ctrl.bridge, 'host', None):
        return
    if not hasattr(ctrl.bridge, 'write_datapad'):
        return
    prof = ctrl.profile.snapshot()
    if not prof.get('background', True):
        return
    due = next_due_trigger(prof, context)
    if due is None:
        return
    trigger_key, occasion = due
    partner = ctrl._partner_name()
    mod = str((context or {}).get('module') or '')
    recent = []
    try:
        recent = [e['text'] for e in reversed(ctrl._memory().select(kinds=('arrival', 'fight', 'noted', 'conversation'), limit=6))]
    except Exception:
        recent = []
    client = ctrl.client_factory(prof['game_client_id']) if prof.get('game_client_id') else None

    def make_letter():
        if client is not None and hasattr(client, 'write_letter'):
            return client.write_letter(prof, partner=partner, occasion=occasion, recent=recent)
        return fallback_letter(prof, trigger_key, partner=partner)

    ctrl.letter_pending = (ctrl.life_executor.submit(make_letter), ctrl.epoch, trigger_key, mod)
