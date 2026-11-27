"""Native companion Inventory & Equipment UI synchronization and autonomy meddling reactions (F13).

The fork's host engine (`cooppackui` / `cooppackevents`) lets the player inspect an opted-in AI
companion's pack and equipment on vanilla `inventory.gui` and `equip.gui` without adding the guest
creature to `Party::_members` (and never touches human friend co-op seats, where `cooppackui` stays off).

This module:
1. Marks the AI companion seat pack-manageable when Player2 is active and clears it when turned off.
2. Drains `cooppackevents` (`gave`, `took`, `equipped`, `unequipped`), records truthful ledger
   entries in `profile.passed_over(...)` / `profile.owe(...)` and `record.py`, and locks
   `gear_considered` + `armed_after` on manual outfit/removal edits so `_maybe_gear` /
   `_never_empty_handed` do not immediately overwrite what the player just did in the menu.
3. Batches edits made during one menu visit and, once the player closes the menu back to live
   gameplay (`actions_allowed == True`), queues a single stage direction when `What they wear` is
   set to `'companion'` ("they choose for themselves") and the player dressed, undressed, or took
   items from their pack anyway — letting the companion call it out in their own voice and
   personality with zero UI/menu jargon.
"""

POLL_SECONDS = 0.75
SETTLE_SECONDS = 1.2
HOLD_ARMED_SECONDS = 45.0

BODY_SLOT = 1
MAIN_HAND_SLOT = 4
VALID_KINDS = ('gave', 'took', 'equipped', 'unequipped')


def item_label(event):
    """Human-readable item name for ledger/memory/prompt text (never raw template jargon when named)."""
    if not isinstance(event, dict):
        return 'something'
    name = ' '.join(str(event.get('name') or '').split()).strip()
    if name:
        return name[:80]
    tpl = ' '.join(str(event.get('tpl') or '').split()).strip()
    return tpl[:40] if tpl else 'something'


def _item_key(event):
    label = item_label(event)
    tpl = str((event or {}).get('tpl') or '').strip().lower()
    return (tpl or label.lower(), label)


def coalesce_meddling(events):
    """Summarize net outfit/pack meddling across one menu visit into plain in-world clauses.

    Accidental undo within the same menu visit (taking X off a slot and putting the exact same X
    right back onto that slot, or putting X in their pack and taking that same X back out before
    closing) cancels out cleanly to `[]`.
    """
    slot_states = {}
    slot_order = []
    pack_balance = {}
    pack_labels = {}
    pack_order = []

    for ev in events or ():
        if not isinstance(ev, dict):
            continue
        kind = ev.get('kind')
        if kind not in VALID_KINDS:
            continue
        key, label = _item_key(ev)
        if kind in ('equipped', 'unequipped'):
            slot = ev.get('slot')
            if type(slot) is not int or slot < 0:
                slot = -1
            st = slot_states.get(slot)
            if st is None:
                st = dict(
                    first_kind=kind,
                    first_removed=(key, label) if kind == 'unequipped' else None,
                    last_kind=kind,
                    last_item=(key, label),
                )
                slot_states[slot] = st
                slot_order.append(slot)
            else:
                if kind == 'unequipped' and st['first_removed'] is None and st['first_kind'] == 'unequipped':
                    st['first_removed'] = (key, label)
                st['last_kind'] = kind
                st['last_item'] = (key, label)
        elif kind == 'gave':
            pack_balance[key] = pack_balance.get(key, 0) - 1
            pack_labels.setdefault(key, label)
        elif kind == 'took':
            if key not in pack_order:
                pack_order.append(key)
            pack_balance[key] = pack_balance.get(key, 0) + 1
            pack_labels[key] = label

    clauses = []
    for slot in slot_order:
        st = slot_states[slot]
        first_removed = st['first_removed']
        last_kind = st['last_kind']
        last_key, last_label = st['last_item']
        if first_removed is not None and last_kind == 'equipped' and last_key == first_removed[0]:
            continue  # took X off and put the exact same X right back on before closing
        if st['first_kind'] == 'equipped' and last_kind == 'unequipped' and first_removed is None:
            continue  # put X onto an empty slot and took it back off before closing
        if last_kind == 'unequipped':
            removed_label = first_removed[1] if first_removed else last_label
            if slot == BODY_SLOT:
                clauses.append(f'took {removed_label} off you and left you without armor or outer clothes')
            elif slot == MAIN_HAND_SLOT:
                clauses.append(f'took {removed_label} out of your hand and left you unarmed')
            else:
                clauses.append(f'took {removed_label} off you')
        elif last_kind == 'equipped':
            if first_removed is not None and first_removed[0] != last_key:
                clauses.append(f'took off your {first_removed[1]} and put {last_label} on you')
            else:
                clauses.append(f'put {last_label} on you')

    for key in pack_order:
        taken_count = pack_balance.get(key, 0)
        if taken_count > 0:
            label = pack_labels.get(key, 'something')
            if taken_count > 1:
                clauses.append(f'took {taken_count} {label} out of your pack')
            else:
                clauses.append(f'took {label} out of your pack')

    return clauses


def join_clauses(clauses):
    items = [c for c in (clauses or ()) if c]
    if not items:
        return ''
    if len(items) == 1:
        return items[0]
    if len(items) == 2:
        return f'{items[0]} and {items[1]}'
    return ', '.join(items[:-1]) + f', and {items[-1]}'


def build_meddling_prompt(partner, comp_name, clauses):
    """Stage direction queued when `equipment == 'companion'` and the player meddled anyway."""
    summary = join_clauses(clauses)
    if not summary:
        return ''
    who = ' '.join(str(partner or '').split()).strip() or 'your partner'
    return (
        f'[You and {who} agreed that you choose your own gear and what you wear, yet {who} just '
        f'went into your things and {summary}. Say what you make of that to {who} now, in your '
        f'own voice and personality — according to who you are, your temperament, and how much '
        f'you trust them. Keep intent "keep" unless you have a real reason to act, and never '
        f'mention menus, screens, slots, or game controls.]'
    )


def ensure_state(controller):
    st = getattr(controller, 'pack_ui_state', None)
    if not isinstance(st, dict):
        st = dict(
            marked=False,
            client_id=None,
            last_poll=float('-inf'),
            last_event_at=float('-inf'),
            visit_events=[],
            equipment_policy='companion',
            touched_outfit_or_took=False,
        )
        controller.pack_ui_state = st
    return st


def reset(controller, unmark_host=False):
    """Clear pack UI tracking when leaving the journey or turning Player2 off."""
    st = ensure_state(controller)
    if unmark_host and st.get('marked') and getattr(controller.bridge, 'host', None) and hasattr(controller.bridge, 'pack_mark'):
        try:
            controller.bridge.pack_mark(False)
        except Exception:
            pass
    st['marked'] = False
    st['client_id'] = None
    st['last_poll'] = float('-inf')
    st['last_event_at'] = float('-inf')
    st['visit_events'] = []
    st['touched_outfit_or_took'] = False


def apply_events(controller, events, context, now):
    """Record ledger & memory entries for drained host UI events and sync controller gear state."""
    if not events:
        return
    st = ensure_state(controller)
    snap = controller.profile.snapshot()
    comp_name = snap.get('name') or 'Companion'
    policy = snap.get('equipment', 'companion')
    mod = (context or {}).get('module') or ''
    last_line = ''
    touched_outfit_or_took = False

    for ev in events:
        if not isinstance(ev, dict):
            continue
        kind = ev.get('kind')
        if kind not in VALID_KINDS:
            continue
        label = item_label(ev)
        if kind == 'gave':
            last_line = f'You put {label} in {comp_name}\'s pack.'
            try:
                controller.profile.owe('to_partner', 1, f'They gave you {label}.')
                controller.profile.passed_over('to_them', what=label, how='handed')
            except Exception:
                pass
            note = f'The player put {label} in {comp_name}\'s pack.'
        elif kind == 'took':
            touched_outfit_or_took = True
            last_line = f'You took {label} from {comp_name}\'s pack.'
            try:
                controller.profile.passed_over('to_partner', what=label, how='handed')
            except Exception:
                pass
            note = f'The player took {label} from {comp_name}\'s pack.'
        elif kind == 'equipped':
            touched_outfit_or_took = True
            last_line = f'You put {label} on {comp_name}.'
            note = f'The player put {label} on {comp_name}.'
        else:  # unequipped
            touched_outfit_or_took = True
            last_line = f'You took {label} off {comp_name}.'
            note = f'The player took {label} off {comp_name}.'
        try:
            controller._memory().append('noted', note, how='saw', module=mod)
        except Exception as error:
            controller._set(memory='Memory could not be written: ' + str(error)[:160])
        st['visit_events'].append(dict(ev))

    st['last_event_at'] = now
    st['equipment_policy'] = policy
    st['touched_outfit_or_took'] = bool(st.get('touched_outfit_or_took') or touched_outfit_or_took)

    after = None
    if hasattr(controller.bridge, 'gear') and getattr(controller.bridge, 'guest', None):
        try:
            seen = controller.bridge.gear()
            if isinstance(seen, dict):
                after = seen
        except Exception:
            after = None
    updates = {}
    if after is not None:
        updates['gear'] = after
        controller.gear_tick_seen = getattr(controller.bridge, 'gear_tick', None)
        if touched_outfit_or_took or policy != 'companion':
            # Keep the player's outfit/removal edit intact so _maybe_gear and _never_empty_handed
            # do not immediately re-dress or re-arm them on the next tick.
            controller.gear_considered = controller._gear_stamp(after)
            controller.armed_after = max(getattr(controller, 'armed_after', 0.0), now + HOLD_ARMED_SECONDS)
    if hasattr(controller.bridge, 'host_items') and getattr(controller.bridge, 'host', None):
        try:
            updates['host_items'] = controller.bridge.host_items()
        except Exception:
            pass
    if last_line:
        updates['last_action'] = last_line
    if updates:
        controller._set(**updates)


def watch(controller, context, now):
    """Mark the AI companion seat for native pack UI, drain UI edits, and fire meddling callouts."""
    st = ensure_state(controller)
    bridge = controller.bridge
    if controller.state.get('mode') == 'off' or not getattr(bridge, 'guest', None):
        st['marked'] = False
        st['client_id'] = None
        return

    seat_cid = None
    if getattr(bridge, 'host', None) and hasattr(bridge, '_host_seat'):
        try:
            seat_cid = (bridge._host_seat() or {}).get('id')
        except Exception:
            seat_cid = None
    if st['marked'] and seat_cid is not None and st.get('client_id') not in (None, seat_cid):
        st['marked'] = False
    if not st['marked'] and getattr(bridge, 'host', None) and hasattr(bridge, 'pack_mark'):
        if bridge.pack_mark(True):
            st['marked'] = True
            st['client_id'] = seat_cid

    if getattr(bridge, 'host', None) and hasattr(bridge, 'pack_events') and now - st['last_poll'] >= POLL_SECONDS:
        st['last_poll'] = now
        events = bridge.pack_events()
        if events:
            apply_events(controller, events, context, now)

    if st['visit_events'] and (context or {}).get('actions_allowed'):
        # Once InGameMenu closes, host world ticks replicate the updated OwnSheet & SharedInventory
        # to the guest client; keep gear_considered synced to that settled state across the window.
        if (st.get('touched_outfit_or_took') or st.get('equipment_policy', 'companion') != 'companion') and hasattr(bridge, 'gear'):
            try:
                settled = bridge.gear()
                if isinstance(settled, dict):
                    controller._set(gear=settled)
                    controller.gear_tick_seen = getattr(bridge, 'gear_tick', None)
                    controller.gear_considered = controller._gear_stamp(settled)
            except Exception:
                pass
        if now - st['last_event_at'] >= SETTLE_SECONDS:
            visit = st['visit_events'][:]
            st['visit_events'] = []
            st['touched_outfit_or_took'] = False
            if st.get('equipment_policy', 'companion') == 'companion' and controller.state.get('mode') == 'player2':
                clauses = coalesce_meddling(visit)
                if clauses:
                    partner = ((context or {}).get('leader') or {}).get('name') or controller._partner_name()
                    comp_name = controller.profile.snapshot().get('name') or 'Companion'
                    prompt = build_meddling_prompt(partner, comp_name, clauses)
                    if prompt and prompt not in controller.peer_waiting:
                        controller.peer_waiting.insert(0, prompt)
