"""Workbench weapon and armour upgrading (F2, 2026-11-24).

Uses the engine's headless Free Mode workbench view (coopuse <bench_id> -> coopbench state ->
coopbench send upgrade <item_id> <part_id> -> coopbench close) so the companion fits real carried
upgrade parts onto upgradeable weapons and armour — their own, or a weapon handed over by the player
to upgrade and return via hand_back (cooptakeback preserves installed upgrades).
"""
import re
import time

OPEN_TIMEOUT = 14.0     # seconds (+ walk distance) to reach the workbench and receive BenchView
STEP_TIMEOUT = 35.0     # seconds (+ walk distance) allowed for a 'then' chain step including the model pick

RULE = (
    '- upgrade: walk to a nearby Workbench ("target_id" is its id under "nearby", "skill" is null) and fit carried '
    'upgrade parts onto upgradeable weapons or armour you hold. The workbench itself shows which items have open '
    'slots and which parts fit; until you reach it, say only that you are going to check it at the bench. If your '
    'partner handed you a weapon and parts to upgrade for them and return, you may follow upgrade with hand_back '
    '(giving the weapon\'s id in "skill") inside "then".\n'
)

BENCH_TALK_LABEL = '[Upgrade gear at the workbench]'
BENCH_TALK_SAID = 'Take a look at what you can upgrade at the workbench.'

BENCH_SCHEMA = dict(
    type='object',
    additionalProperties=False,
    required=['installs', 'why'],
    properties=dict(
        installs=dict(
            type='array',
            maxItems=6,
            items=dict(
                type='object',
                additionalProperties=False,
                required=['item_id', 'part_id'],
                properties=dict(
                    item_id=dict(type='integer', description='Item number from UPGRADEABLE ITEMS.'),
                    part_id=dict(type='integer', description='Part number from UPGRADE PARTS.'),
                ),
            ),
        ),
        why=dict(
            type='string',
            maxLength=240,
            description='One or two short sentences in your own voice aloud to your partner about what you fitted '
                        'and why (or why you left things as they were), with no numbers, ids, or game terms.',
        ),
    ),
)

_RAW_RESREF = re.compile(r'^[a-z0-9]+_[a-z0-9_]+$')


def is_workbench_obj(obj):
    """True when an observed nearby object is a usable KotOR Workbench placeable."""
    if not isinstance(obj, dict) or obj.get('type') != 'placeable' or obj.get('locked'):
        return False
    name = ' '.join(str(obj.get('name') or '').split()).lower()
    tag = str(obj.get('tag') or '').strip().lower()
    if name == 'workbench':
        return True
    return 'wrkbnch' in tag or 'workbench' in tag


def nearby_workbench(context):
    """Nearest usable Workbench in context['nearby'], or None."""
    if not isinstance(context, dict) or context.get('fighting'):
        return None
    for obj in context.get('nearby') or ():
        if is_workbench_obj(obj) and type(obj.get('id')) is int and obj['id'] > 0:
            return obj
    return None


def _human_label(name):
    text = ' '.join(str(name or '').split())
    if not text or _RAW_RESREF.fullmatch(text.lower()):
        return ''
    return text


def gear_lookup(gear):
    """Map lowercase resref -> dict(name, desc, equipped, tpl) from coopgear (slots + bag)."""
    out = {}
    if not isinstance(gear, dict):
        return out
    for slot in gear.get('slots') or ():
        item = slot.get('item') if isinstance(slot, dict) else None
        if isinstance(item, dict) and item.get('tpl'):
            key = str(item['tpl']).strip().lower()
            label = _human_label(item.get('name'))
            if label:
                out[key] = dict(tpl=item['tpl'], name=label, desc=' '.join(str(item.get('desc') or '').split())[:160],
                                equipped=True)
    for item in gear.get('bag') or ():
        if isinstance(item, dict) and item.get('tpl'):
            key = str(item['tpl']).strip().lower()
            label = _human_label(item.get('name'))
            if label and key not in out:
                out[key] = dict(tpl=item['tpl'], name=label, desc=' '.join(str(item.get('desc') or '').split())[:160],
                                equipped=False)
    return out


def parse_parts(bench_state):
    """Parse ['resref@id', ...] from coopbench state into [dict(id, resref)]."""
    parts = []
    for raw in (bench_state or {}).get('parts') or ():
        if not isinstance(raw, str) or '@' not in raw:
            continue
        resref, _, id_text = raw.rpartition('@')
        if resref and id_text.isdigit() and int(id_text) > 0:
            parts.append(dict(id=int(id_text), resref=resref.strip().lower()))
    return parts


def bench_catalogue(bench_state, gear):
    """Build human-named items (with open slot counts) and candidate upgrade parts for the prompt.
    Raw resrefs without a localized name in coopgear are excluded so engine labels never leak."""
    lookup = gear_lookup(gear)
    items = []
    for entry in (bench_state or {}).get('items') or ():
        if not isinstance(entry, dict) or type(entry.get('id')) is not int or entry['id'] <= 0:
            continue
        slots = entry.get('slots') if isinstance(entry.get('slots'), list) else []
        open_slots = sum(1 for s in slots if type(s) is int and s < 0)
        fitted = sum(1 for s in slots if type(s) is int and s >= 0)
        if open_slots <= 0:
            continue
        key = str(entry.get('resref') or '').strip().lower()
        meta = lookup.get(key)
        if not meta:
            continue
        items.append(dict(
            id=entry['id'], resref=key, name=meta['name'], desc=meta['desc'],
            equipped=meta['equipped'], open_slots=open_slots, fitted=fitted,
        ))
    parts = []
    seen_part_ids = set()
    for part in parse_parts(bench_state):
        if part['id'] in seen_part_ids:
            continue
        meta = lookup.get(part['resref'])
        if not meta:
            continue
        seen_part_ids.add(part['id'])
        parts.append(dict(id=part['id'], resref=part['resref'], name=meta['name'], desc=meta['desc']))
    return dict(items=items, parts=parts)


def has_work(bench_state, gear=None):
    """True when coopbench state is an open workbench with at least one open-slotted item and one candidate part."""
    if not isinstance(bench_state, dict) or not bench_state.get('open') or bench_state.get('kind') != 'workbench':
        return False
    if gear is not None:
        cat = bench_catalogue(bench_state, gear)
        return bool(cat['items'] and cat['parts'])
    items = [e for e in (bench_state.get('items') or ()) if isinstance(e, dict)
             and any(type(s) is int and s < 0 for s in (e.get('slots') or ()))]
    return bool(items and parse_parts(bench_state))


def bench_messages(briefing_text, can_do_text, catalogue, *, recent=(), asked=()):
    """System and user messages asking the companion which upgrades to install at the workbench."""
    system = (
        'You are standing at a workbench looking over the upgradeable weapons and armour you hold and the compatible '
        'upgrade parts in your pack. Choose as yourself — from what you actually fight with, what you wear, and '
        'anything your partner asked you to modify for them or for yourself. Leaving things untouched (an empty '
        'installs list) is a real choice if nothing suits you.\n'
        + (can_do_text + '\n\n' if can_do_text else '')
        + 'Give item_id from UPGRADEABLE ITEMS and part_id from UPGRADE PARTS; each part can be used at most once, '
        'and the workbench itself will accept only parts that fit an open slot on that item. "why" is one or two '
        'short sentences in your own voice, said aloud to your partner, without numbers, ids, or game terms like '
        'slot, stat, or bonus.\n\n'
        + briefing_text
        + '\n\nWHAT HAS HAPPENED LATELY\n' + ('\n'.join('- ' + x for x in recent) or '- Nothing of note.')
        + '\n\nWHAT YOUR PARTNER ASKED OR YOU NOTED\n' + ('\n'.join('- ' + x for x in asked) or '- Nothing.')
    )
    item_lines = []
    for it in catalogue.get('items') or ():
        where = 'worn/in hand' if it.get('equipped') else 'in your pack'
        slots_note = f"{it['open_slots']} open upgrade space(s)" + (f", {it['fitted']} already fitted" if it.get('fitted') else '')
        desc = f" — {it['desc']}" if it.get('desc') else ''
        item_lines.append(f"- item {it['id']}: {it['name']} ({where}; {slots_note}){desc}")
    part_lines = []
    for pt in catalogue.get('parts') or ():
        desc = f" — {pt['desc']}" if pt.get('desc') else ''
        part_lines.append(f"- part {pt['id']}: {pt['name']}{desc}")
    user = (
        'UPGRADEABLE ITEMS\n' + ('\n'.join(item_lines) or '- None.')
        + '\n\nUPGRADE PARTS\n' + ('\n'.join(part_lines) or '- None.')
    )
    return [dict(role='system', content=system), dict(role='user', content=user)]


def check_bench(value):
    if not isinstance(value, dict) or not isinstance(value.get('installs'), list) or not isinstance(value.get('why'), str):
        raise ValueError('No workbench answer.')
    cleaned = []
    for row in value['installs'][:6]:
        if isinstance(row, dict) and type(row.get('item_id')) is int and type(row.get('part_id')) is int:
            cleaned.append(dict(item_id=row['item_id'], part_id=row['part_id']))
    return dict(installs=cleaned, why=' '.join(value['why'].split())[:240])


def legal_installs(bench_state, gear, picked):
    """Filter model picks against live coopbench state: valid item_id with open slots, valid unused part_id.
    Returns [(item_id, part_id, item_name, part_name)]."""
    lookup = gear_lookup(gear)
    open_by_item = {}
    name_by_item = {}
    for entry in (bench_state or {}).get('items') or ():
        if not isinstance(entry, dict) or type(entry.get('id')) is not int:
            continue
        slots = entry.get('slots') if isinstance(entry.get('slots'), list) else []
        rem = sum(1 for s in slots if type(s) is int and s < 0)
        if rem > 0:
            resref = str(entry.get('resref') or '').strip().lower()
            open_by_item[entry['id']] = rem
            name_by_item[entry['id']] = (lookup.get(resref) or {}).get('name') or entry.get('resref') or 'gear'
    part_names = {}
    for pt in parse_parts(bench_state):
        part_names[pt['id']] = (lookup.get(pt['resref']) or {}).get('name') or pt['resref']

    used_parts = set()
    legal = []
    rows = (picked or {}).get('installs') if isinstance(picked, dict) else None
    for row in rows or ():
        if not isinstance(row, dict):
            continue
        iid, pid = row.get('item_id'), row.get('part_id')
        if type(iid) is not int or type(pid) is not int:
            continue
        if open_by_item.get(iid, 0) <= 0 or pid not in part_names or pid in used_parts:
            continue
        open_by_item[iid] -= 1
        used_parts.add(pid)
        legal.append((iid, pid, name_by_item[iid], part_names[pid]))
    return legal


def outcome_record(actor_name, installed):
    """Record text for installed [(item_name, part_name), ...]."""
    parts = [f'{item} with {part}' for item, part in installed]
    joined = parts[0] if len(parts) == 1 else ', '.join(parts[:-1]) + ' and ' + parts[-1]
    return f'{actor_name} upgraded {joined} at the workbench.'


def watch(controller, context, now):
    """Advance an active workbench session on Controller without growing controller.py."""
    session = getattr(controller, 'bench_session', None)
    opening = getattr(controller.bridge, 'bench_opening', None)
    if opening and session is None:
        controller.bridge.bench_opening = None
        session = controller.bench_session = dict(
            phase='opening', target_id=opening['target_id'], name=opening['name'],
            since=opening['since'], far=opening.get('far') or 0, last_poll=0.0,
            asked=opening.get('asked') or '', epoch=controller.epoch,
        )
    if not session:
        return
    if context.get('fighting') or controller.state.get('mode') == 'off':
        try:
            controller.bridge.bench_close()
        except Exception:
            pass
        controller.bench_session = None
        return

    def finish_step(worked, words, tell_chat=False):
        step = controller.step
        if (step and step.get('outcome') is None and step['intent'].get('kind') == 'upgrade'
                and step['intent'].get('target_id') == session['target_id']):
            step['outcome'] = (worked, words)
        elif tell_chat:
            controller.attempt_line = 'You ' + words + '.'

    if session['phase'] == 'opening':
        if now - session['last_poll'] < 0.35:
            return
        session['last_poll'] = now
        try:
            st = controller.bridge.bench_state()
        except Exception:
            st = {}
        if not st.get('open'):
            if now - session['since'] > OPEN_TIMEOUT + session['far']:
                controller.bench_session = None
                words = 'went to the workbench, but could not open it'
                controller._set(last_action='They ' + words + '.')
                finish_step(False, words, tell_chat=True)
            return
        gear = controller.bridge.gear() or controller.state.get('gear') or {}
        if not has_work(st, gear):
            controller.bridge.bench_close()
            controller.bench_session = None
            words = 'checked the workbench, and nothing they held had both an open upgrade space and a fitting part'
            try:
                controller._memory().append('noted', controller.profile.snapshot()['name'] + ' ' + words + '.',
                                            how='saw', module=context.get('module') or '')
            except Exception:
                pass
            controller._set(last_action='They ' + words + '.')
            finish_step(False, words, tell_chat=True)
            return

        profile = controller.profile.snapshot()
        if controller.state.get('mode') != 'player2' or not profile.get('game_client_id'):
            controller.bridge.bench_close()
            controller.bench_session = None
            finish_step(False, 'left the workbench untouched')
            return
        client = controller.client_factory(profile['game_client_id'])
        if not hasattr(client, 'choose_bench'):
            controller.bridge.bench_close()
            controller.bench_session = None
            finish_step(False, 'left the workbench untouched')
            return
        recent = []
        try:
            recent = [e['text'] for e in reversed(controller._memory().select(
                kinds=('fight', 'conversation', 'noted', 'opinion'), limit=6))]
        except Exception:
            pass
        asked = []
        if session.get('asked'):
            asked.append('Your partner asked: "' + session['asked'][:180] + '"')
        future = controller.life_executor.submit(
            client.choose_bench, profile, st, gear, recent=recent, asked=asked, own=context.get('own_sheet'))
        session.update(phase='choosing', future=future, state=st, gear=gear, whose=profile['name'])
        controller._set(last_action='At the workbench, looking over what fits.')
        return

    if session['phase'] == 'choosing':
        future = session['future']
        if not future.done():
            return
        controller.bench_session = None
        try:
            picked = future.result()
            if session['epoch'] != controller.epoch or controller.profile.snapshot()['name'] != session['whose']:
                raise ValueError('the game stands elsewhere now')
        except Exception as error:
            controller.bridge.bench_close()
            words = 'left the workbench without changing anything'
            controller._set(last_action='Workbench skipped: ' + str(error)[:120])
            finish_step(False, words)
            return

        live_st = controller.bridge.bench_state()
        st = live_st if live_st.get('open') else session['state']
        legal = legal_installs(st, session['gear'], picked)
        installed, rejected = [], []
        for item_id, part_id, item_name, part_name in legal:
            ok, reason = controller.bridge.bench_install(item_id, part_id)
            if ok:
                installed.append((item_name, part_name))
            else:
                rejected.append((item_name, part_name, reason or 'did not fit'))
        controller.bridge.bench_close()
        controller.gear_tick_seen = None

        actor = session['whose']
        why = (picked.get('why') or '').strip() if isinstance(picked, dict) else ''
        if installed:
            rec_line = outcome_record(actor, installed)
            try:
                controller._memory().append('noted', rec_line, how='saw', module=context.get('module') or '')
            except Exception as error:
                controller._set(memory='Memory could not be written: ' + str(error)[:160])
            controller._goal_event('skill', context, now, skill='repair')
            short = rec_line[len(actor) + 1:].rstrip('.')
            controller._set(error='', last_action=rec_line)
            finish_step(True, short)
            if why and hasattr(controller.bridge.guest, 'cmd') and not controller.step:
                controller._say(why)
        elif rejected:
            pair = f"{rejected[0][1]} would not fit {rejected[0][0]}"
            words = f'tried the workbench, and {pair}'
            try:
                controller._memory().append('noted', actor + ' ' + words + '.', how='saw',
                                            module=context.get('module') or '')
            except Exception:
                pass
            controller._set(last_action='They ' + words + '.')
            finish_step(False, words, tell_chat=True)
        else:
            words = 'looked over their gear at the workbench and left it as it was'
            controller._set(last_action='They ' + words + '.')
            finish_step(True, words)
            if why and hasattr(controller.bridge.guest, 'cmd') and not controller.step:
                controller._say(why)
