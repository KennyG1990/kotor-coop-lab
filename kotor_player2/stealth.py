"""Stealth infiltration and multi-step stealth chains (F6, 2026-11-24).

Uses Wave 2's opt-in `coopstealth [1|0]` command and `coopsheet.stealthed` flag. Host `CommandType::Stealth`
(`coopcommand.cpp:216`) enforces KotOR's real stealth rules (Stealth skill >= 1, Stealth Field Generator belt worn,
and not in combat) while exempting Free Mode guests from solo-mode restrictions.
"""
import time

STEP_SECONDS = 0.6
SETTLE_TIMEOUT = 3.5

RULE = (
    '- stealth: cloak or uncloak yourself using a worn stealth belt and your Stealth training ("target_id" is null, '
    '"skill" is "on" to cloak or "off" to uncloak). You can combine stealth with "then" — for instance cloak '
    '("stealth", "skill": "on"), then slice a terminal, pick a lock, or disarm a mine ("use_skill"), then come back '
    '("follow"). Without Stealth training or a stealth belt on, the game will refuse cloaking; say so plainly if you '
    'lack either.\n'
)

_BELT_TEMPLATES = frozenset({'g_i_belt009', 'g_i_belt010', 'g_i_belt011', 'g_i_belt014'})
_ON_WORDS = frozenset({'', 'on', '1', 'true', 'yes', 'cloak', 'enter', 'stealth', 'hide'})
_OFF_WORDS = frozenset({'off', '0', 'false', 'no', 'uncloak', 'leave', 'exit', 'drop', 'visible'})


def normalize_mode(skill):
    """Map intent['skill'] to 'on' or 'off', or None when unrecognised."""
    if skill is None:
        return 'on'
    word = ' '.join(str(skill).strip().lower().split())
    if word in _ON_WORDS:
        return 'on'
    if word in _OFF_WORDS:
        return 'off'
    return None


def stealth_rank(own_sheet):
    for sk in (own_sheet or {}).get('skills') or ():
        if isinstance(sk, dict) and str(sk.get('name') or '').lower() == 'stealth':
            return int(sk.get('rank') or 0)
    return 0


def has_stealth_belt(gear):
    for slot in (gear or {}).get('slots') or ():
        if not isinstance(slot, dict) or slot.get('slot') != 10:
            continue
        item = slot.get('item')
        if not isinstance(item, dict):
            return False
        tpl = str(item.get('tpl') or '').strip().lower()
        blob = (str(item.get('name') or '') + ' ' + str(item.get('description') or '')).lower()
        return tpl in _BELT_TEMPLATES or 'stealth' in blob
    return False


def execute(bridge, skill, context=None, gear=None):
    """Submit coopstealth 1|0 and validate via host coopresult. Raises ValueError in plain in-world words on refusal."""
    mode = normalize_mode(skill)
    if mode is None:
        raise ValueError('stealth needs "on" or "off"')
    context = context or bridge.observe()
    want_on = mode == 'on'
    if want_on and context.get('fighting'):
        raise ValueError('you cannot enter stealth in the middle of a fight')
    if not bridge.guest:
        raise ValueError('you are not in the world right now')
    reply = bridge.guest.cmd('coopstealth ' + ('1' if want_on else '0'))
    accepted, reason = bridge._verdict(reply)
    if accepted is False:
        own = context.get('own_sheet') or {}
        if 'combat' in reason:
            raise ValueError('you cannot enter stealth in the middle of a fight')
        if want_on and gear is not None and not has_stealth_belt(gear):
            raise ValueError('you have no stealth field generator on your belt')
        if want_on and own and stealth_rank(own) <= 0:
            raise ValueError('you have no training in Stealth')
        raise ValueError(reason or 'you cannot enter stealth right now')
    bridge.last_stealth = dict(on=want_on, at=time.monotonic())
    return 'Entered stealth mode.' if want_on else 'Left stealth mode.'


def watch(controller, context):
    """Record completed cloak/uncloak events in companion memory and refresh coopsheet."""
    event = getattr(controller.bridge, 'last_stealth', None)
    if not event:
        return
    controller.bridge.last_stealth = None
    actor = controller.profile.snapshot().get('name') or 'The companion'
    line = f"{actor} {'slipped into stealth' if event['on'] else 'stepped out of stealth'}."
    try:
        controller._memory().append('noted', line, how='saw', module=context.get('module') or '')
    except Exception as error:
        controller._set(memory='Memory could not be written: ' + str(error)[:160])
    try:
        fresh = controller.bridge.sheet()
        if isinstance(fresh, dict):
            controller.bridge.own_sheet = fresh
            context['own_sheet'] = fresh
    except Exception:
        pass
