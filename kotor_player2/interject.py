"""Live whispered companion reactions during canon NPC quest dialogues (Wave 5 F16 / P18).

While the player speaks with a canon NPC (`host.screen == 'conversation'`, `dialog != 'p2talk'`),
the companion listens to the NPC's lines. On substantive lines (`len >= 40` chars, cooldown `>= 75s`,
deduplicated by `(dialog, entry)`), a compact background structured call decides in character whether
that line touches the companion's convictions, loyalties, history, or survival instincts enough to
lean in and whisper one terse reaction (`<= 140` chars) — or stay quiet (`""`).

Never interrupts or closes the NPC conversation camera, adds zero prompt tokens to normal `decide()`
turns, speaks softly via `voice.py` TTS + co-op chat (`coopsay`), and logs into `record.py` so the
companion remembers what they whispered when talked to afterward.
"""
from .playtest_guard import is_computer_or_tutorial_line, is_non_person_speaker, is_pure_bracket_popup
from .voice import DELIVERY_RULE
import inspect

_REMOTE_COMM_CUES = (
    'communicator', 'holocomm', 'intercom', 'transmission', 'over the comm', 'personal comm',
)


def is_remote_comm(speaker, words='', host=None):
    """True when `speaker` is addressing the player remotely (communicator/holocomm) rather than standing in the room."""
    low_words = str(words or '').lower()
    if any(cue in low_words for cue in _REMOTE_COMM_CUES):
        return True
    if not isinstance(host, dict):
        return False
    objs = [o for o in (host.get('party') or []) + (host.get('nearby') or []) if isinstance(o, dict)]
    if not objs:
        return False
    sp_low = ' '.join(str(speaker or '').split()).strip().lower()
    if not sp_low:
        return False
    for o in objs:
        nm = ' '.join(str(o.get('name') or '').split()).strip().lower()
        tg = str(o.get('tag') or '').strip().lower()
        if nm == sp_low or tg == sp_low:
            return False
    return True

WHISPER_COOLDOWN = 75.0
CHECK_COOLDOWN = 45.0
MIN_NPC_LINE_CHARS = 40
MAX_WHISPER_CHARS = 140
MAX_SEEN_ENTRIES = 160

INTERJECT_SCHEMA = dict(
    type='object',
    additionalProperties=False,
    required=['whisper', 'delivery', 'thought'],
    properties=dict(
        whisper=dict(type='string', maxLength=MAX_WHISPER_CHARS),
        delivery=dict(type='string', maxLength=80),
        thought=dict(type='string', maxLength=220),
    ),
)


def new_state():
    """Runtime-only state tracked on Controller for NPC dialogue whispers."""
    return dict(
        last_whisper_at=float('-inf'),
        last_check_at=float('-inf'),
        in_flight=None,
        seen_entries=[],
        recent_whispers=[],
        last_dialog='',
    )


def extract_npc_line(host, place=None, *, own_name=''):
    """Extract `(dialog, entry, speaker, words)` from `host` when a canon NPC is speaking on screen, else `None`."""
    if not isinstance(host, dict) or host.get('screen') != 'conversation':
        return None
    talk = host.get('conversation')
    if not isinstance(talk, dict):
        return None
    dialog = str(talk.get('dialog') or '').strip()
    if not dialog or dialog.lower() == 'p2talk':
        return None
    if str(talk.get('kind') or '').lower() == 'computer':
        return None
    entry = talk.get('entry')
    if type(entry) is not int or entry < 0:
        return None
    words = ' '.join(str(talk.get('text') or '').split())
    if len(words) < MIN_NPC_LINE_CHARS:
        return None
    if is_pure_bracket_popup(words) or is_computer_or_tutorial_line(words):
        return None
    by_id, by_tag = {}, {}
    for o in (host.get('party') or []) + (host.get('nearby') or []):
        if isinstance(o, dict):
            if o.get('id') is not None:
                by_id[o['id']] = o
            if o.get('tag'):
                by_tag[str(o['tag']).lower()] = o
    speaker_obj = (
        by_id.get(talk.get('speakerId'))
        or by_tag.get(str(talk.get('speaker') or '').lower())
        or by_id.get(talk.get('owner'))
    )
    speaker = (
        (speaker_obj or {}).get('name')
        or str(talk.get('speaker') or '').strip()
    )
    if (not speaker or '_' in speaker or speaker == speaker.lower()) and isinstance((place or {}).get('dialog'), dict):
        for dline in reversed((place['dialog'].get('lines') or [])[-4:]):
            if isinstance(dline, str) and ': ' in dline:
                head, _, body = dline.partition(': ')
                if words[:30] in ' '.join(body.split()):
                    speaker = head.strip()
                    break
    speaker = ' '.join(str(speaker).split())
    if '_' in speaker or (speaker and speaker == speaker.lower()):
        return None
    if is_non_person_speaker(speaker, obj=speaker_obj, nearby=host.get('nearby'), party=host.get('party')):
        return None
    player_name = str((place or {}).get('player') or '').strip()
    if not speaker or speaker == 'Someone':
        return None
    if player_name and speaker.lower() == player_name.lower():
        return None
    if own_name and speaker.lower() == own_name.lower():
        return None
    return (dialog.lower(), entry, speaker, words[:450])


def eligible_line(state, profile, host, place=None, *, now=0.0, in_own_talk=False):
    """Return `(dialog, entry, speaker, words)` when ready for one background interjection check, else `None`."""
    if in_own_talk or not isinstance(profile, dict):
        return None
    if not profile.get('introduced') or not profile.get('sheet'):
        return None
    if profile.get('speaks_first', 'sometimes') != 'sometimes':
        return None
    if not profile.get('background', True):
        return None
    if state.get('in_flight') is not None:
        return None
    if now - float(state.get('last_whisper_at', float('-inf'))) < WHISPER_COOLDOWN:
        return None
    if now - float(state.get('last_check_at', float('-inf'))) < CHECK_COOLDOWN:
        return None
    cand = extract_npc_line(host, place, own_name=str(profile.get('name') or ''))
    if cand is None:
        return None
    dialog, entry, speaker, words = cand
    key = f'{dialog}:{entry}'
    if key in (state.get('seen_entries') or ()):
        return None
    return cand


def mark_seen(state, dialog, entry):
    """Record `(dialog, entry)` so the same dialogue node is never evaluated twice."""
    seen = list(state.get('seen_entries') or ())
    key = f'{str(dialog).lower()}:{int(entry)}'
    if key not in seen:
        seen.append(key)
    if len(seen) > MAX_SEEN_ENTRIES:
        seen = seen[-MAX_SEEN_ENTRIES:]
    state['seen_entries'] = seen
    state['last_dialog'] = str(dialog).lower()


def interject_messages(briefing_text, *, partner='', area='', speaker='', npc_words='', recent=(), remote=False):
    """Compact structured prompt deciding whether to whisper one aside to `partner` during an NPC conversation."""
    partner = partner or 'your partner'
    where = f' in {area}' if area else ''
    rec_block = ''
    if recent:
        rec_lines = '\n'.join(f'  - {r}' for r in list(recent)[-4:] if r)
        if rec_lines:
            rec_block = f'\nRecent context:\n{rec_lines}\n'
    presence_line = (
        f'You are standing right beside {partner}{where} while {speaker} speaks to {partner} over a remote '
        f'communicator/holo link ({speaker} is NOT physically in the room — never mention {speaker}\'s eyes, '
        'posture, or physical presence in front of you).\n'
        if remote else
        f'You are standing right beside {partner}{where} while {speaker} speaks to {partner}.\n'
    )
    system = (
        presence_line
        + 'Decide as yourself whether what was just said hits a real nerve — a clear danger, a lie, a deal that goes '
        'against your convictions, or something tied to your past — enough to lean in and murmur ONE short aside '
        f'under your breath to {partner}.\n'
        '- Most ordinary exposition needs NO comment: return `whisper` as `""` unless you genuinely have a sharp, '
        'in-character reason to warn, back, or nudge them right now.\n'
        '- If you DO whisper: keep `whisper` to one concise spoken sentence (under 135 characters), addressed quietly '
        f'to {partner}, never to {speaker}. No stage directions, asterisks, or quotation marks inside `whisper`.\n'
        + DELIVERY_RULE
        + '- "thought": your private unspoken read on what this person is doing in one short sentence.\n'
        'Never mention video-game mechanics, dialogue trees, quests, or stats.\n\n'
        + briefing_text
        + rec_block
    )
    user = f'{speaker} says to {partner}: "{npc_words}"'
    return [dict(role='system', content=system), dict(role='user', content=user)]


def check_interject(value):
    """Validate `INTERJECT_SCHEMA` response."""
    if not isinstance(value, dict) or not isinstance(value.get('whisper'), str):
        raise ValueError('invalid interject response')
    raw = ' '.join(value['whisper'].strip().strip('"').split())
    raw = raw.replace('*', '').strip()
    if len(raw) > MAX_WHISPER_CHARS:
        raw = raw[:MAX_WHISPER_CHARS - 1].rsplit(' ', 1)[0].rstrip(',;:') + '.'
    delivery = ' '.join(str(value.get('delivery') or '').split())[:80]
    if raw and not delivery:
        delivery = 'low urgent whisper, close beside them'
    thought = ' '.join(str(value.get('thought') or '').split())[:220]
    return dict(whisper=raw, delivery=delivery, thought=thought)


def tick_interject(ctrl, context, now):
    """Non-blocking watcher invoked once per `Controller.tick()`: harvests completed whispers or starts one check."""
    state = getattr(ctrl, 'interject_state', None)
    if state is None:
        state = ctrl.interject_state = new_state()

    # Harvest finished background check first
    inflight = state.get('in_flight')
    if inflight is not None:
        fut, epoch, meta = inflight
        if not fut.done():
            return
        state['in_flight'] = None
        if epoch != ctrl.epoch or ctrl.state.get('mode') != 'player2' or ctrl.talk is not None:
            return
        try:
            ans = fut.result()
        except Exception:
            return
        whisper = (ans or {}).get('whisper') or ''
        if not whisper:
            return
        prof = ctrl.profile.snapshot()
        norm_w = ' '.join(whisper.lower().split())
        recent_w = list(state.get('recent_whispers') or ())
        if norm_w in recent_w:
            return
        recent_w.append(norm_w)
        state['recent_whispers'] = recent_w[-12:]
        own = prof['name']
        partner = ctrl._partner_name()
        delivery = ans.get('delivery') or 'low urgent whisper, close beside them'
        inner = dict(thought=ans['thought'], landed='unmoved', trust='same') if ans.get('thought') else None
        state['last_whisper_at'] = now
        ctrl.last_spoken = now
        line_out = f'(whispers) {whisper}'
        if getattr(ctrl.bridge, 'guest', None) is not None:
            ctrl._speak_aloud(whisper, delivery=delivery, inner=inner)
            from .engine import say
            company = getattr(ctrl, 'company', None)
            say(ctrl.bridge.guest, line_out,
                heard=(lambda lines: company.spoke(own, lines)) if company is not None else None)
        else:
            ctrl._speak_aloud(whisper, delivery=delivery, inner=inner)
        ctrl._tell(f'{own} whispers: "{whisper}"')
        try:
            ctrl._memory().append(
                'said_self',
                f'While {meta["speaker"]} spoke to {partner}, {own} whispered: "{whisper}"',
                how='said',
                people=[partner, meta['speaker']],
                module=meta.get('module') or '',
                area=meta.get('area') or '',
                source=dict(interject=True, dialog=meta['dialog'], entry=meta['entry']),
            )
        except Exception:
            pass
        ctrl._set(last_action=f'Whispered aside during {meta["speaker"]}\'s conversation: "{whisper}"')
        return

    if ctrl.state.get('mode') != 'player2' or ctrl.pending is not None:
        return
    host = getattr(ctrl.bridge, 'last_host_state', None)
    place = getattr(ctrl.bridge, 'last_place', None)
    prof = ctrl.profile.snapshot()
    cand = eligible_line(state, prof, host, place, now=now, in_own_talk=bool(ctrl.talk))
    if cand is None:
        return
    dialog, entry, speaker, words = cand
    mark_seen(state, dialog, entry)
    state['last_check_at'] = now
    if not prof.get('game_client_id'):
        return
    client = ctrl.client_factory(prof['game_client_id'])
    if not hasattr(client, 'interject_line'):
        return
    partner = ctrl._partner_name()
    area = str((place or {}).get('areaName') or (host or {}).get('area') or '')
    module = str((host or {}).get('module') or (context or {}).get('module') or '')
    recent = []
    try:
        recent = [e['text'] for e in reversed(ctrl._memory().select(kinds=('arrival', 'fight', 'conversation'), limit=4))]
    except Exception:
        recent = []
    meta = dict(dialog=dialog, entry=entry, speaker=speaker, words=words, area=area, module=module)
    remote = is_remote_comm(speaker, words, host)
    kw = dict(partner=partner, area=area, speaker=speaker, npc_words=words, recent=recent)
    try:
        params = inspect.signature(client.interject_line).parameters
        if 'remote' in params or any(p.kind == inspect.Parameter.VAR_KEYWORD for p in params.values()):
            kw['remote'] = remote
    except (TypeError, ValueError):
        pass
    fut = ctrl.life_executor.submit(client.interject_line, prof, **kw)
    state['in_flight'] = (fut, ctrl.epoch, meta)
