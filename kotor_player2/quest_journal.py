"""Native KotOR Quest Log (`journal.gui`) synchronization for personal companion quests (`F19`).

Bridges `kotor_player2/quest.py` (personal multi-lead companion quests) into the forked engine's `coopjournal`
command (`Journal::upsertCustomQuest`), so when a companion adopts a personal quest, advances a lead, lets it lapse,
or follows it to the end:
1. KotOR's authentic `"Journal Entry Added"` HUD popup and chime fire automatically (with zero cheat XP).
2. Pressing `J` (`journal.gui`) lists `<Companion>: <Quest Title>` under Active or Completed Quests with live lead
   checkmarks and the companion's own words.
3. Custom quest entries persist inside `SAVEGAME.sav` (`JNL_Entries` `P2_*` fields) across reloads.
"""
import re

from . import quest as quests

PLANET_IDS = {
    'endor': -1,
    'taris': 8,
    'dantooine': 1,
    'tatooine': 6,
    'kashyyyk': 2,
    'manaan': 4,
    'korriban': 3,
    'leviathan': 5,
    'unknown world': 7,
    'star forge': 9,
}


def plot_id_for(companion_name, quest_title=''):
    """Deterministic <= 32-char `p2q_*` plot ID for a companion's personal quest."""
    who = re.sub(r'[^a-z0-9]+', '_', str(companion_name or 'comp').lower()).strip('_')[:10] or 'comp'
    slug = re.sub(r'[^a-z0-9]+', '_', str(quest_title or 'quest').lower()).strip('_')[:16] or 'quest'
    return f'p2q_{who}_{slug}'[:32]


def planet_id_for_quest(quest):
    """Best-effort KotOR planet sort ID from the first open world/place lead, else `-1`."""
    q = quests.clean_quest(quest)
    if not q:
        return -1
    for lead in q['leads']:
        if not lead.get('done') and lead.get('planet'):
            return PLANET_IDS.get(str(lead['planet']).strip().lower(), -1)
    for lead in q['leads']:
        if lead.get('planet'):
            return PLANET_IDS.get(str(lead['planet']).strip().lower(), -1)
    return -1


def format_journal_payload(companion_name, quest, *, notify=True):
    """Build the `coopjournal` JSON dict for `quest` (or `None` when no valid quest exists)."""
    q = quests.clean_quest(quest)
    if not q:
        return None
    who = ' '.join(str(companion_name or 'Companion').split())[:24] or 'Companion'
    full_title = f'{who}: {q["title"]}'[:100]
    plot_id = plot_id_for(who, q['title'])

    done_count = sum(1 for lead in q['leads'] if lead.get('done'))
    if q['done']:
        state = 100
        completed = True
        lines = [
            f'{who} followed "{q["title"]}" to the end and uncovered the truth about {q["about"] or "their past"}.',
        ]
        if q.get('changed'):
            lines.append('')
            lines.append(f'In {who}\'s words: "{q["changed"]}"')
    elif q['lapsed']:
        state = 90
        completed = True
        lines = [
            f'{who} set out to learn more about {q["about"] or "their past"}, '
            'but the trail went cold before the remaining leads were followed.',
        ]
    else:
        # Advance journal state deterministically by 10 per completed lead (10, 20, 30, 40)
        state = 10 + (done_count * 10)
        completed = False
        about = q['about'] or 'unfinished business from their past'
        lines = [f'{who} is following leads into {about}:', '']
        for lead in q['leads']:
            step = quests.lead_words(lead)
            step = step[0].upper() + step[1:]
            if lead.get('done'):
                mark = '[Done]'
            elif lead.get('kind') == 'foe' and lead.get('progress'):
                mark = f'[{lead["progress"]}/{lead["count"]}]'
            else:
                mark = '[Open]'
            why = f' — "{lead["why"]}"' if lead.get('why') else ''
            lines.append(f'• {mark} {step}{why}')

    body = '\n'.join(lines).strip()[:3500]
    return dict(
        plot_id=plot_id,
        title=full_title,
        state=int(state),
        text=body,
        completed=bool(completed),
        planet_id=planet_id_for_quest(q),
        notify=bool(notify),
    )


def stamp_for(payload):
    """Hashable stamp so `Controller` only calls `coopjournal` when the quest state or text actually changed."""
    if not isinstance(payload, dict):
        return None
    return (
        payload.get('plot_id'),
        payload.get('title'),
        payload.get('state'),
        payload.get('completed'),
        payload.get('text'),
    )


def watch(ctrl, context, now=0.0):
    """Sync `profile['quest']` into KotOR's native `journal.gui` (`coopjournal`) whenever its state or text changes."""
    if not getattr(ctrl, 'coopjournal_supported', True):
        return
    bridge = getattr(ctrl, 'bridge', None)
    if bridge is None or not getattr(bridge, 'host', None) or not hasattr(bridge, 'upsert_journal_quest'):
        return
    prof = ctrl.profile.snapshot()
    quest = prof.get('quest')
    booted = getattr(ctrl, '_quest_journal_booted', False)
    if not quest:
        ctrl._quest_journal_booted = True
        ctrl._quest_journal_stamp = None
        return
    notify = bool(booted)
    payload = format_journal_payload(prof.get('name'), quest, notify=notify)
    ctrl._quest_journal_booted = True
    if not payload:
        return
    cur_stamp = stamp_for(payload)
    if cur_stamp == getattr(ctrl, '_quest_journal_stamp', None):
        return
    try:
        bridge.upsert_journal_quest(payload)
        ctrl._quest_journal_stamp = cur_stamp
    except (RuntimeError, OSError, ValueError) as error:
        if 'Unknown command' in str(error) or 'refused' in str(error).lower():
            ctrl.coopjournal_supported = False
