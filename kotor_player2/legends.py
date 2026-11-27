"""Cross-Playthrough 'Shared Galaxy' Cantina Legends (`F20`, `kotor_player2/legends.py`).

When a player starts a new playthrough (or travels with a different companion) after retiring or finishing a previous
journey in `past-gallery.json`, one of their past companions can physically appear inside safe cantina hubs
(`tar_m02ab`, `tar_m03ab`, `tat_m17ae`, `manm26ab`, `korr_m33ab`) as a clickable non-party Legend (`cooplegend`).

Clicking them opens KotOR's native cinematic conversation screen (`talkopen` on the Legend's creature ID) with:
- Personality-faithful cameo dialogue spoken in their saved TTS voice (never breaking the new run's timeline).
- An option to hear a rumor/memory from their old road or accept a signed **Legacy Datapad** (`coopnote`) keepsake.
"""
import hashlib
import re

from . import compiler
from . import retire
from . import talk as talking
from .talk import LEAVE

CANTINA_MODULES = frozenset({
    'tar_m02ab',   # Taris Upper City South / Cantina District
    'tar_m02ac',   # Taris Upper City Cantina
    'tar_m03ab',   # Taris Lower City Apartments / Cantina District
    'tar_m03ae',   # Taris Lower City (Javyar's) Cantina
    'tat_m17ab',   # Tatooine Anchorhead Hunting Lodge
    'tat_m17ad',   # Tatooine Anchorhead Hunting Lodge / Cantina
    'tat_m17ae',   # Tatooine Anchorhead Hub
    'manm26ab',    # Manaan Ahto West Cantina
    'korr_m33aa',  # Korriban Dreshdae Settlement / Cantina
    'korr_m33ab',  # Korriban Sith Academy / Dreshdae Hub
})

CLASS_SLOTS = {
    ('scoundrel', 'male'): 0,
    ('scout', 'male'): 1,
    ('soldier', 'male'): 2,
    ('soldier', 'female'): 3,
    ('scout', 'female'): 4,
    ('scoundrel', 'female'): 5,
}

LEGEND_GREET_SCHEMA = dict(
    type='object',
    additionalProperties=False,
    required=['greeting', 'story_reply', 'datapad_title', 'datapad_body'],
    properties=dict(
        greeting=dict(type='string', maxLength=260),
        story_reply=dict(type='string', maxLength=320),
        datapad_title=dict(type='string', maxLength=72),
        datapad_body=dict(type='string', maxLength=900),
    ),
)

ASK_ROAD_LABEL = 'You look like you have seen half the Rim. What is your story?'
TAKE_DATAPAD_LABEL = '[Accept their weathered datapad]'
LEAVE_LEGEND_LABEL = LEAVE


def clean_cantina_name(area_name):
    """Strip module-style `'Planet - '` prefixes (`"Taris - Javyar's Cantina"` -> `"Javyar's Cantina"`)."""
    raw = ' '.join(str(area_name or '').split()).strip()
    if not raw or raw.lower().startswith(('tar_', 'tat_', 'manm', 'korr_', 'danm', 'kas_', 'unk_', 'ebo_')):
        return 'this cantina'
    if ' - ' in raw:
        tail = raw.split(' - ', 1)[1].strip()
        if tail:
            raw = tail
    if raw.lower() == 'hunting lodge':
        return 'the Hunting Lodge'
    return raw


def is_cantina_hub(module, area_name=''):
    mod = str(module or '').strip().lower()
    if mod in CANTINA_MODULES:
        return True
    area = str(area_name or '').strip().lower()
    return bool(area) and ('cantina' in area or 'hunting lodge' in area)


def pick_legend_for_cantina(gallery_entries, *, current_companion_name='', module='', area_name=''):
    """Deterministically pick one eligible past companion for `module`, excluding `current_companion_name`."""
    mod = str(module or '').strip().lower()
    if not is_cantina_hub(mod, area_name) or not isinstance(gallery_entries, list):
        return None
    active_low = str(current_companion_name or '').strip().lower()
    eligible = []
    seen = set()
    for entry in gallery_entries:
        if not isinstance(entry, dict):
            continue
        name = ' '.join(str(entry.get('name') or '').split()).strip()
        if not name or name.lower() == active_low or name.lower() in seen:
            continue
        seen.add(name.lower())
        eligible.append(entry)
    if not eligible:
        return None
    idx = int.from_bytes(hashlib.sha256(mod.encode('utf-8')).digest()[:4], 'big') % len(eligible)
    return dict(eligible[idx])


def spawn_spec_for(legend_entry):
    """Build the `cooplegend` JSON payload matching the archived companion's class, gender, alignment, and gear."""
    name = ' '.join(str((legend_entry or {}).get('name') or 'Traveller').split())[:24] or 'Traveller'
    slug = re.sub(r'[^a-z0-9]+', '_', name.lower()).strip('_')[:16] or 'vet'
    gender = str((legend_entry or {}).get('gender') or 'female').strip().lower()
    if gender not in ('male', 'female'):
        gender = 'female'

    classes_txt = str((legend_entry or {}).get('classes') or 'Scout 1').lower()
    base_cls = 'scout'
    for cand in ('scoundrel', 'soldier', 'scout'):
        if cand in classes_txt:
            base_cls = cand
            break
    slot = CLASS_SLOTS.get((base_cls, gender), 4 if gender == 'female' else 1)

    align_dict = (legend_entry or {}).get('alignment') or {}
    align_val = align_dict.get('value') if isinstance(align_dict, dict) and type(align_dict.get('value')) is int else 50

    became_jedi = bool((legend_entry or {}).get('jedi') or (legend_entry or {}).get('became_jedi')) or ('jedi' in classes_txt)
    # Note: `cooplegend` spawns from `quickCharacterForAutomation(slot)` (a base Scout/Scoundrel/Soldier without Jedi
    # feat prerequisites), so `g_a_jedirobe01` / `g_w_lghtsbr01` are rejected by `Creature::equip` and would leave the
    # Legend standing in underwear! Every template below is 100% equippable by its `class_slot`.
    if became_jedi:
        armor_tpl = 'g_a_clothes01' if align_val >= 40 else 'g_a_class4002'
        weapon_tpl = 'g_w_vbroswrd01'
    elif base_cls == 'soldier':
        armor_tpl = 'g_a_class6001'
        weapon_tpl = 'g_w_blstrrfl001'
    elif base_cls == 'scoundrel':
        armor_tpl = 'g_a_clothes02'
        weapon_tpl = 'g_w_blstrpstl001'
    else:
        armor_tpl = 'g_a_class4001'
        weapon_tpl = 'g_w_vbroswrd01'

    return dict(
        name=name,
        tag=f'p2legend_{slug}',
        class_slot=slot,
        alignment=max(0, min(100, int(align_val))),
        armor_tpl=armor_tpl,
        weapon_tpl=weapon_tpl,
    )


def legend_messages(legend_entry, *, cantina_name='this cantina', player_name=''):
    """Prompt packet (`SPEC-912` bounded) generating a returning Legend's cantina cameo & legacy datapad."""
    name = str(legend_entry.get('name') or 'Traveller')
    home = str(legend_entry.get('homeworld') or 'the Rim')
    occ = str(legend_entry.get('occupation') or 'spacer')
    voice = str(legend_entry.get('voice') or 'measured, lived-in')
    classes = str(legend_entry.get('classes') or 'Scout')
    summary = str(legend_entry.get('summary') or '')
    epilogue = str(legend_entry.get('epilogue_summary') or legend_entry.get('farewell') or '')
    align_side = str(((legend_entry.get('alignment') or {}).get('side')) or 'neutral')

    packet = compiler.Packet('companion_legend_cameo', budget=3200)
    packet.add(
        'rules',
        'RETURNING CANTINA VETERAN CAMEO\n'
        f'- You are {name} ({occ} from {home}, {classes}, {align_side} leaning), sitting at a corner booth in {cantina_name}.\n'
        f'- HOW YOU SPEAK: {voice}\n'
        f'- A stranger ({player_name or "another traveller"}) walks up to your table. You do NOT know this stranger, '
        'and you must NEVER break timeline continuity or spoil future Star Wars plot twists — speak of your past '
        'travels as hard-earned spacer road wisdom from seasons past.\n'
        '- Write four fields in your unmistakable voice (no game stats, numbers, or meta words):\n'
        '  1. "greeting": 1–2 sentences spoken aloud as you look up from your drink at this stranger.\n'
        '  2. "story_reply": 2–3 sentences spoken when they ask what road put those scars/gear on you.\n'
        f'  3. "datapad_title": short title starting with "{name}\'s Road Note — ".\n'
        f'  4. "datapad_body": a 2–4 sentence signed field note you hand them for the road ahead, ending with "— {name}".\n\n',
    )
    packet.add('who', f'WHO YOU WERE:\n{summary}\n{epilogue}\n')
    return [
        dict(role='system', content=packet.render()),
        dict(role='user', content=f'A traveller approaches your booth in {cantina_name}.'),
    ]


def fallback_legend_script(legend_entry, *, cantina_name='this cantina'):
    """Instant, personality-aware cameo exchange used immediately or when offline."""
    name = ' '.join(str((legend_entry or {}).get('name') or 'Traveller').split()) or 'Traveller'
    home = ' '.join(str((legend_entry or {}).get('homeworld') or 'the Outer Rim').split()) or 'the Outer Rim'
    occ = ' '.join(str((legend_entry or {}).get('occupation') or 'drifter').split()) or 'drifter'
    became_jedi = bool((legend_entry or {}).get('jedi') or (legend_entry or {}).get('became_jedi'))
    road_hint = (
        'Learned late in life that the galaxy listens back when you quiet your breathing long enough.'
        if became_jedi else
        'Learned the hard way to check every corner for mines and keep someone honest watching your flank.'
    )
    return dict(
        greeting=f'Seat across from me is open if you are not buying trouble. Quiet night in {cantina_name}.',
        story_reply=(
            f'Started out as a {occ} off {home}, then spent a long season crossing half the Rim on a fast freighter. '
            f'{road_hint}'
        ),
        datapad_title=f"{name}'s Road Note — Old Spacer's Advice",
        datapad_body=(
            f'For whoever is taking the long hyperlanes this season:\n\n'
            f'Keep your blaster clean, listen when your partner goes quiet, and never bet credits you cannot '
            f'afford to lose at Pazaak. {road_hint}\n\n— {name}'
        ),
    )


def check_legend_script(value, *, name='Traveller'):
    if not isinstance(value, dict):
        raise ValueError('Not a JSON object.')
    greeting = ' '.join(str(value.get('greeting') or '').split())[:260].strip()
    story = ' '.join(str(value.get('story_reply') or '').split())[:320].strip()
    title = ' '.join(str(value.get('datapad_title') or '').split())[:72].strip().strip('"')
    body = str(value.get('datapad_body') or '').strip()[:900]
    if len(greeting) < 12 or len(story) < 16 or len(body) < 24:
        raise ValueError('Legend cameo script fields too short.')
    if not title:
        title = f"{name}'s Road Note"
    elif name.lower() not in title.lower():
        title = f"{name}'s Road Note — {title}"[:72]
    if name.lower() not in body.lower()[-40:]:
        body = body.rstrip() + f'\n\n— {name}'
    return dict(greeting=greeting, story_reply=story, datapad_title=title, datapad_body=body)


def build_greeting_exchange(script, *, player_tag='', already_gifted=False):
    wire = [dict(label=ASK_ROAD_LABEL, line=ASK_ROAD_LABEL)]
    rows = [dict(kind='legend_story')]
    if not already_gifted:
        wire.append(dict(label=TAKE_DATAPAD_LABEL, line='I will take that datapad, thanks.', end=True))
        rows.append(dict(kind='legend_datapad'))
    wire.append(dict(label=LEAVE_LEGEND_LABEL, line=LEAVE_LEGEND_LABEL, end=True))
    rows.append(dict(kind='leave'))
    return dict(
        line=script['greeting'],
        playerTag=player_tag or '',
        hold=45,
        read=4,
        mouth=1.0,
        options=wire,
    ), rows


def build_story_exchange(script, *, player_tag='', already_gifted=False):
    wire, rows = [], []
    if not already_gifted:
        wire.append(dict(label=TAKE_DATAPAD_LABEL, line='I will keep those notes with me.', end=True))
        rows.append(dict(kind='legend_datapad'))
    wire.append(dict(label=LEAVE_LEGEND_LABEL, line=LEAVE_LEGEND_LABEL, end=True))
    rows.append(dict(kind='leave'))
    return dict(
        line=script['story_reply'],
        playerTag=player_tag or '',
        hold=50,
        read=5,
        mouth=1.0,
        options=wire,
    ), rows


def load_gallery(root):
    return retire.load_gallery(root)


def new_state():
    return dict(
        spawned_modules={},
        entries_by_tag={},
        script_cache={},
        pending_script=None,
        seen_clicks={},
        gifted_tags=set(),
    )


def watch(ctrl, context, now=0.0):
    """Spawn one returning past-campaign Legend per cantina hub and open cameo dialogue when clicked."""
    if not getattr(ctrl, 'cooplegend_supported', True):
        return
    bridge = getattr(ctrl, 'bridge', None)
    if bridge is None or not getattr(bridge, 'host', None) or not hasattr(bridge, 'spawn_legend'):
        return
    state = getattr(ctrl, 'legend_state', None)
    if state is None:
        state = ctrl.legend_state = new_state()

    pending = state.get('pending_script')
    if pending is not None and pending[0].done():
        fut, tag = pending
        state['pending_script'] = None
        try:
            script = fut.result()
            if isinstance(script, dict) and script.get('greeting'):
                state['script_cache'][tag] = script
        except Exception:
            pass

    ctx = context if isinstance(context, dict) else {}
    mod = str(ctx.get('module') or '').strip().lower()
    place = getattr(bridge, 'last_place', None) or {}
    raw_area = ' '.join(str(place.get('areaName') or '').split())
    if not mod or not is_cantina_hub(mod, raw_area) or ctx.get('fighting'):
        return
    area_name = clean_cantina_name(raw_area)

    prof = ctrl.profile.snapshot()

    if mod not in state['spawned_modules'] and ctx.get('actions_allowed'):
        gallery = load_gallery(ctrl.profile.path.parent)
        entry = pick_legend_for_cantina(gallery, current_companion_name=prof.get('name') or '', module=mod, area_name=raw_area)
        state['spawned_modules'][mod] = entry['name'] if entry else ''
        if entry:
            spec = spawn_spec_for(entry)
            try:
                res = bridge.spawn_legend(spec)
            except (RuntimeError, OSError, ValueError) as error:
                if 'Unknown command' in str(error) or 'refused' in str(error).lower():
                    ctrl.cooplegend_supported = False
                return
            tag = str((res or {}).get('tag') or spec['tag'])
            state['entries_by_tag'][tag] = entry
            state['script_cache'].setdefault(tag, fallback_legend_script(entry, cantina_name=area_name))
            if (ctrl.state.get('mode') == 'player2' and prof.get('background', True)
                    and prof.get('game_client_id') and state.get('pending_script') is None):
                client = ctrl.client_factory(prof['game_client_id'])
                if hasattr(client, 'legend_cameo'):
                    partner = ctrl._partner_name()
                    fut = ctrl.life_executor.submit(
                        client.legend_cameo, entry, cantina_name=area_name, player_name=partner,
                    )
                    state['pending_script'] = (fut, tag)

    if (ctrl.talk or {}).get('legend_id'):
        tstate = bridge.talk_state()
        if tstate.get('opened') != ctrl.talk.get('opened'):
            ctrl.talk = None
            return
        done = talking.outcome(tstate, ctrl.talk['rows'])
        if not done:
            if not tstate.get('running'):
                ctrl.talk = None
            return
        if done.get('kind') == 'leave':
            ctrl.talk = None
            return
        handle_talk_choice(ctrl, done, ctx)
        return

    if ctrl.talk is not None or not ctx.get('actions_allowed'):
        return

    for item in ctx.get('legends') or ():
        if not isinstance(item, dict):
            continue
        tag = str(item.get('tag') or '').strip()
        lid = item.get('id')
        reqs = int(item.get('talkRequests') or 0)
        prev = int(state['seen_clicks'].get(tag, 0))
        if not tag or type(lid) is not int or lid <= 0 or reqs <= prev:
            continue
        state['seen_clicks'][tag] = reqs
        entry = state['entries_by_tag'].get(tag) or dict(name=item.get('name') or 'Traveller')
        script = state['script_cache'].get(tag) or fallback_legend_script(entry, cantina_name=area_name)
        stats = (bridge.player_stats() if hasattr(bridge, 'player_stats') else None) or {}
        spec, rows = build_greeting_exchange(
            script, player_tag=stats.get('tag', ''), already_gifted=(tag in state['gifted_tags']),
        )
        try:
            opened = bridge.talk_open_with(lid, talking.encode(spec))
        except (ValueError, RuntimeError, AttributeError):
            return
        ctrl.talk = dict(
            phase='choosing',
            rows=rows,
            opened=opened.get('opened'),
            legend_id=lid,
            legend_tag=tag,
            legend_script=script,
        )
        ctrl._set(last_action=f'Speaking with returning legend {entry.get("name", "Traveller")} in {area_name}.')
        break


def handle_talk_choice(ctrl, done, context):
    """Handle `legend_story` and `legend_datapad` picks inside `Controller._talk_turn`."""
    kind = (done or {}).get('kind')
    if kind not in ('legend_story', 'legend_datapad'):
        return False
    talk = getattr(ctrl, 'talk', None) or {}
    lid = talk.get('legend_id')
    tag = str(talk.get('legend_tag') or 'p2legend')
    script = talk.get('legend_script') or fallback_legend_script({})
    state = getattr(ctrl, 'legend_state', None)
    if state is None:
        state = ctrl.legend_state = new_state()
    bridge = ctrl.bridge

    if kind == 'legend_story' and type(lid) is int and lid > 0:
        stats = (bridge.player_stats() if hasattr(bridge, 'player_stats') else None) or {}
        spec, rows = build_story_exchange(
            script, player_tag=stats.get('tag', ''), already_gifted=(tag in state['gifted_tags']),
        )
        try:
            opened = bridge.talk_open_with(lid, talking.encode(spec))
            ctrl.talk = dict(talk, phase='choosing', rows=rows, opened=opened.get('opened'))
        except (ValueError, RuntimeError, AttributeError):
            ctrl.talk = None
        return True

    if kind == 'legend_datapad':
        state['gifted_tags'].add(tag)
        ctrl.talk = None
        if hasattr(bridge, 'write_datapad'):
            try:
                bridge.write_datapad(script['datapad_title'], script['datapad_body'], tag=f'{tag}_pad'[:30])
                ctrl._tell(f'Received {script["datapad_title"]}.')
                ctrl._set(last_action=f'Accepted {script["datapad_title"]}.')
            except Exception:
                pass
        return True
    return False
