"""Reactive Canon Party Banter, Homeworld Homecoming & Security-Camera Co-Op (`F22`, `banter.py`).

Three lightweight, zero-prompt-bloat immersion hooks:
1. **Canon Party Banter:** When a BioWare canon party member (`Bastila`, `Carth`, `Canderous`, `HK-47`, `Mission`,
   `Zaalbar`, `Jolee`, `Juhani`) is in `party_with_you` and delivers a real voiced line out in the world, the
   unscripted companion can fire back a 1-sentence spoken retort (`coopsay` + `voice.py` TTS) directly addressing
   them — never synthesizing fake dialogue for BioWare's characters.
2. **Homeworld Homecoming:** Once per campaign when setting foot on a planet (`Taris`, `Dantooine`, `Tatooine`,
   `Kashyyyk`, `Manaan`, `Korriban`) that matches the companion's rolled `sheet.identity.homeworld` (or background),
   they step forward with a personal homecoming remark.
3. **Security-Camera Co-Op Breaching ("Man in the Chair"):** Situational prompt note injected ONLY while
   `context.get('security_camera')` is `True` (`ComputerGUI::isCameraView()`), letting the companion know their
   partner is watching via a remote security camera terminal while issuing live movement/breach orders!
"""
from . import compiler
from .record import planet_of

CANON_PARTY_NAMES = frozenset({
    'bastila', 'carth', 'canderous', 'hk-47', 'mission', 'zaalbar', 'jolee', 'juhani', 't3-m4',
})

BANTER_COOLDOWN_SEC = 420.0   # at most once every 7 real minutes so exploration never feels noisy

BANTER_SCHEMA = dict(
    type='object',
    additionalProperties=False,
    required=['quip'],
    properties=dict(
        quip=dict(type='string', maxLength=190),
    ),
)

HOMECOMING_SCHEMA = dict(
    type='object',
    additionalProperties=False,
    required=['line'],
    properties=dict(
        line=dict(type='string', maxLength=240),
    ),
)

SECURITY_CAMERA_NOTE = (
    '- SECURITY CAMERA BREACH MODE: Your partner is plugged into a computer terminal watching your room through a '
    'live security camera feed while talking to you over comms! Carry out their movement, door, mine, or attack '
    'orders immediately in the room, and keep your comm reply crisp (1 short sentence).\n'
)


def match_canon_party_speaker(speaker, party_with_you):
    """Return the matched canonical party member name if `speaker` is currently in `party_with_you`, else None."""
    spk = ' '.join(str(speaker or '').split()).strip()
    if not spk:
        return None
    spk_low = spk.lower()
    present = {' '.join(str(p or '').split()).strip() for p in (party_with_you or ()) if str(p or '').strip()}
    for member in present:
        m_low = member.lower()
        if m_low in CANON_PARTY_NAMES and (spk_low == m_low or spk_low.startswith(m_low + ' ')):
            return member
    return None


def can_fire_banter(state, *, now=0.0, speaker='', line_text='', party_with_you=(), fighting=False):
    """True when `speaker` is a travelling canon party member saying a new substantive line outside combat."""
    if fighting:
        return False
    member = match_canon_party_speaker(speaker, party_with_you)
    if not member:
        return False
    words = ' '.join(str(line_text or '').split()).strip()
    if len(words) < 18 or '_' in words:
        return False
    st = state if isinstance(state, dict) else {}
    last_ts = float(st.get('last_banter_ts') or 0.0)
    if last_ts > 0.0 and (float(now) - last_ts) < BANTER_COOLDOWN_SEC:
        return False
    seen = set(st.get('seen_lines') or ())
    sig = f'{member.lower()}:{words[:80].lower()}'
    return sig not in seen


def record_banter_fired(state, *, now=0.0, speaker='', line_text=''):
    st = dict(state or {})
    seen = list(st.get('seen_lines') or ())
    sig = f'{str(speaker).strip().lower()}:{" ".join(str(line_text or "").split())[:80].lower()}'
    if sig not in seen:
        seen.append(sig)
    st['seen_lines'] = seen[-32:]
    st['last_banter_ts'] = float(now)
    return st


def banter_messages(briefing_text, *, member_name, member_line, impression='', partner=''):
    """Bounded prompt asking for a 1-sentence direct banter reply to `member_name`."""
    packet = compiler.Packet('companion_party_banter', budget=2800)
    packet.add(
        'rules',
        'PARTY BANTER REPLY\n'
        f'- You are walking alongside {partner or "your partner"} and {member_name}.\n'
        f'- {member_name} just said aloud: "{member_line}"\n'
        f'- Fire back ONE short, natural spoken sentence (under 24 words) addressed directly to {member_name} '
        'in your own temper and voice — dry wit, pushback, or grudging agreement.\n'
        f'- STRICT LORE RULE: Never invent {member_name}\'s secret past; react ONLY to the words they just said '
        'and what you have personally concluded about them.\n'
        '- Return JSON: {"quip": "<your one spoken sentence to them, or empty string to stay quiet>"}.\n\n',
    )
    packet.add('briefing', str(briefing_text or '').rstrip() + '\n\n')
    if impression:
        packet.add('view', f'YOUR EARNED IMPRESSION OF {member_name.upper()}:\n{impression}\n')
    return [
        dict(role='system', content=packet.render()),
        dict(role='user', content=f'{member_name}: "{member_line}"'),
    ]


def check_banter(value):
    if not isinstance(value, dict) or not isinstance(value.get('quip'), str):
        raise ValueError('Invalid banter payload.')
    return ' '.join(value['quip'].split())[:190].strip().strip('"')


def check_homecoming_due(profile, planet, *, greeted_planets=()):
    """Return matched homeworld string when `planet` matches the companion's `homeworld` for the first time."""
    p_clean = ' '.join(str(planet or '').split()).strip()
    if not p_clean or p_clean.lower() in ('', 'endor', 'ebon hawk', 'unknown world', 'star forge', 'leviathan'):
        return None
    already = {str(x).strip().lower() for x in (greeted_planets or ())}
    if p_clean.lower() in already:
        return None
    sheet = (profile or {}).get('sheet') if isinstance((profile or {}).get('sheet'), dict) else {}
    ident = sheet.get('identity') if isinstance(sheet.get('identity'), dict) else {}
    home = ' '.join(str(ident.get('homeworld') or '').split()).strip()
    if not home:
        return None
    if p_clean.lower() in home.lower() or home.lower() in p_clean.lower():
        return home
    return None


def homecoming_messages(briefing_text, *, planet, partner=''):
    packet = compiler.Packet('companion_homecoming', budget=2800)
    packet.add(
        'rules',
        'HOMEWORLD HOMECOMING\n'
        f'- You have just stepped off the ship onto {planet} — your own homeworld — beside {partner or "your partner"}.\n'
        '- Say 1–2 spoken sentences in your own voice about what it feels like setting boots back on this world '
        '(the air, the memories, or why you left).\n'
        '- Return JSON: {"line": "<1-2 spoken sentences>"}.\n\n',
    )
    packet.add('briefing', str(briefing_text or '').rstrip() + '\n')
    return [
        dict(role='system', content=packet.render()),
        dict(role='user', content=f'We just touched down on {planet}.'),
    ]


def check_homecoming(value):
    if not isinstance(value, dict) or not isinstance(value.get('line'), str):
        raise ValueError('Invalid homecoming payload.')
    line = ' '.join(value['line'].split())[:240].strip().strip('"')
    if len(line) < 10:
        raise ValueError('Homecoming line too short.')
    return line


def fallback_homecoming(profile, homeworld):
    who = str((profile or {}).get('name') or 'Companion').strip() or 'Companion'
    home = str(homeworld or 'this world').strip() or 'this world'
    return f'Never thought I would smell {home} air off a landing ramp again. Keep your eyes open — this place remembers.'


def new_state():
    return dict(
        last_banter_ts=0.0,
        seen_lines=[],
        homecoming_planets=set(),
        pending=None,
    )


def watch(ctrl, context, now=0.0):
    """Watch for homeworld touch-down and reactive canon party banter out of combat."""
    state = getattr(ctrl, 'banter_state', None)
    if state is None:
        state = ctrl.banter_state = new_state()

    ctx = context if isinstance(context, dict) else {}
    pending = state.get('pending')
    if pending is not None and pending[0].done():
        fut, kind, meta, whose, epoch = pending
        state['pending'] = None
        try:
            spoken = fut.result()
        except Exception:
            spoken = fallback_homecoming(ctrl.profile.snapshot(), meta) if kind == 'homecoming' else ''
        prof_now = ctrl.profile.snapshot()
        if (spoken and epoch == ctrl.epoch and prof_now.get('name') == whose
                and not ctx.get('fighting') and not ctrl.talk and getattr(ctrl.bridge, 'guest', None)):
            try:
                ctrl._say(spoken)
                note = (
                    f'{whose} stepped back onto their homeworld ({meta}): "{spoken}"'
                    if kind == 'homecoming' else
                    f'{whose} answered {meta} aloud: "{spoken}"'
                )
                ctrl._memory().append('noted', note, how='said', module=ctx.get('module') or '')
                ctrl._set(last_action=note[:160])
            except Exception:
                pass
        return

    if (state.get('pending') is not None or not ctx.get('connected') or not ctx.get('actions_allowed')
            or ctx.get('fighting') or ctrl.talk or ctrl.pending or not getattr(ctrl.bridge, 'guest', None)):
        return

    prof = ctrl.profile.snapshot()
    if not prof.get('sheet') or not prof.get('introduced') or prof.get('speaks_first', 'sometimes') != 'sometimes':
        return
    if ctrl.state.get('mode') not in ('player2', 'scripted') or not prof.get('background', True):
        return

    mod = str(ctx.get('module') or '').strip()
    planet = planet_of(mod)
    matched_home = check_homecoming_due(prof, planet, greeted_planets=state['homecoming_planets'])
    if matched_home:
        state['homecoming_planets'].add(planet.lower())
        partner = ctrl._partner_name()
        if ctrl.state.get('mode') == 'player2' and prof.get('game_client_id'):
            client = ctrl.client_factory(prof['game_client_id'])
            if hasattr(client, 'homecoming_line'):
                fut = ctrl.life_executor.submit(client.homecoming_line, prof, planet=matched_home, partner=partner)
                state['pending'] = (fut, 'homecoming', matched_home, prof['name'], ctrl.epoch)
                return
        line = fallback_homecoming(prof, matched_home)
        try:
            ctrl._say(line)
            ctrl._memory().append('noted', f'{prof["name"]} returned to {matched_home}: "{line}"', how='said', module=mod)
        except Exception:
            pass
        return

    if ctrl.state.get('mode') != 'player2' or not prof.get('game_client_id'):
        return
    place = getattr(ctrl.bridge, 'last_place', None) or {}
    dlines = (place.get('dialog') or {}).get('lines') if isinstance(place.get('dialog'), dict) else None
    if not dlines:
        return
    party_here = ctx.get('party_with_you') or ()
    for raw_line in reversed(dlines[-3:]):
        if not isinstance(raw_line, str) or ': ' not in raw_line:
            continue
        spk, _, words = raw_line.partition(': ')
        member = match_canon_party_speaker(spk, party_here)
        if member and can_fire_banter(state, now=now, speaker=member, line_text=words, party_with_you=party_here, fighting=False):
            updated = record_banter_fired(state, now=now, speaker=member, line_text=words)
            state.update(updated)
            client = ctrl.client_factory(prof['game_client_id'])
            if hasattr(client, 'party_banter'):
                pviews = prof.get('party_views') if isinstance(prof.get('party_views'), dict) else {}
                imp = str(((pviews.get(member) or {}).get('view')) or '') if isinstance(pviews.get(member), dict) else ''
                fut = ctrl.life_executor.submit(
                    client.party_banter, prof,
                    member_name=member, member_line=' '.join(words.split())[:220],
                    impression=imp, partner=ctrl._partner_name(),
                )
                state['pending'] = (fut, 'banter', member, prof['name'], ctrl.epoch)
            break
