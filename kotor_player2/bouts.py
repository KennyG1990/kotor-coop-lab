"""Cantina & ship sparring bouts with credit wagers and mid-bout corner callouts (Wave 5 F18 / P20).

Builds on `duel.py` (`coopduel`), `retire.is_safe_hub`, and Wave 5's non-cheat `coopwager`
(`bridge.settle_wager`):
  - In safe hubs (aboard the Ebon Hawk or in cantinas, out of combat), offers `[Challenge them to a sparring bout]`
    with bounded stakes (`0` friendly bout, `25` credits, `50` credits, capped by `min(partyGold, guestCredits)`).
  - Once per bout when either fighter's health crosses `<= 70%`, fires one non-blocking mid-bout corner coaching /
    sparring callout (`COACH_SCHEMA`) via `voice.py` TTS + co-op chat without touching or steering combat rounds.
  - When one yields, settles the stake atomically via `bridge.settle_wager`, logs the credit settlement in `record.py`,
    and feeds into `duel.py`'s post-bout banter and permanent combat `lessons`.
"""
import time

from . import retire
from .talk import BACK, LEAVE
from .voice import DELIVERY_RULE

SPAR_MENU_LABEL = '[Challenge them to a sparring bout]'
SPAR_MENU_SAID = 'Care for a friendly sparring bout to stay sharp?'

WAGER_TIERS = (25, 50)
MID_BOUT_HP_FRAC = 0.70
MAX_CALLOUT_CHARS = 120

COACH_SCHEMA = dict(
    type='object',
    additionalProperties=False,
    required=['callout', 'delivery', 'thought'],
    properties=dict(
        callout=dict(type='string', maxLength=MAX_CALLOUT_CHARS),
        delivery=dict(type='string', maxLength=80),
        thought=dict(type='string', maxLength=200),
    ),
)


def max_affordable_wager(party_gold, guest_credits):
    """Maximum stake both sides can cover honestly right now (`>= 0`)."""
    pg = max(0, int(party_gold or 0))
    gc = max(0, int(guest_credits or 0))
    return min(pg, gc)


def available_stakes(party_gold, guest_credits):
    """Return `[0, ...]` stakes affordable by both sides (`<= 3` options so screen stays `<= 5` rows)."""
    cap = max_affordable_wager(party_gold, guest_credits)
    return [0] + [w for w in WAGER_TIERS if w <= cap]


def can_offer_bout(profile, context, place=None, *, active_duel=None, duel_ended=float('-inf'), now=None):
    """True when standing in a safe hub out of combat with no active duel or rest cooldown."""
    if active_duel is not None:
        return False
    if not isinstance(profile, dict) or not profile.get('introduced') or not profile.get('sheet'):
        return False
    now = time.monotonic() if now is None else now
    if now - float(duel_ended) < 8.0:
        return False
    ctx = context if isinstance(context, dict) else {}
    spot = place if isinstance(place, dict) else {}
    module = ctx.get('module') or spot.get('module') or ''
    area_name = spot.get('areaName') or ctx.get('area_name') or ''
    return retire.is_safe_hub(
        module,
        area_name,
        fighting=bool(ctx.get('fighting')),
        connected=bool(ctx.get('connected', True)),
    )


def wager_exchange(name, party_gold=0, guest_credits=0, player_tag='', hold=60):
    """Build `talkopen` spec & rows (`<= 5` rows) for choosing friendly vs wagered sparring stakes."""
    who = str(name or 'your companion').strip() or 'your companion'
    cap = max_affordable_wager(party_gold, guest_credits)
    stakes = available_stakes(party_gold, guest_credits)
    note = (
        f'(Square up with {who} to the first to yield — bruises only, nobody dies. '
        + (f'Both of you can cover up to {cap} credits.)' if cap >= WAGER_TIERS[0]
           else 'Friendly bout — no side-bet right now.)')
    )
    wire, rows = [], []
    for stake in stakes:
        if stake == 0:
            lbl = '[Friendly bout — no credits on the line]'
            said = 'Just a friendly bout to keep our edge — no credits.'
        else:
            lbl = f'[Put {stake} credits on the bout]'
            said = f'Let us make it interesting — {stake} credits to whoever stands last.'
        wire.append(dict(label=lbl, line=said, end=True))
        rows.append(dict(kind='bout_start', wager=stake))
    wire.append(dict(label=BACK, line=BACK))
    rows.append(dict(kind='back'))
    wire.append(dict(label=LEAVE, line=LEAVE, end=True))
    rows.append(dict(kind='leave'))
    return dict(line=note, playerTag=player_tag or '', hold=int(hold), read=2, mouth=0.1, options=wire), rows


def coach_messages(briefing_text, *, partner='', wager=0, own_hp_pct=65, partner_hp_pct=75, tally_line=''):
    """Prompt for one mid-bout sparring / corner coaching callout."""
    partner = partner or 'your partner'
    stake_note = f' There are {int(wager)} credits riding on this bout.' if int(wager or 0) > 0 else ' Friendly sparring bout.'
    ahead = (
        f'You have {partner} pressed ({partner_hp_pct}% health to your {own_hp_pct}%).'
        if partner_hp_pct < own_hp_pct else
        f'{partner} just tagged you ({own_hp_pct}% health to their {partner_hp_pct}%).'
    )
    system = (
        f'You are mid-sparring bout with {partner}.{stake_note} {ahead}'
        + (f' {tally_line}' if tally_line else '') + '\n'
        f'Call out ONE short, vivid mid-bout line to {partner} — corner coaching on their footwork/guard, dry banter, '
        'or gritty respect, according to who you are.\n'
        '- "callout": one spoken sentence under 115 characters. No asterisks or stage directions.\n'
        + DELIVERY_RULE
        + '- "thought": what you notice about how they fight in one short sentence.\n'
        'Never mention hit points, percentages, game mechanics, or numbers from the prompt.\n\n'
        + briefing_text
    )
    return [dict(role='system', content=system), dict(role='user', content='Call out mid-bout.')]


def check_coach(value):
    """Validate `COACH_SCHEMA` response."""
    if not isinstance(value, dict) or not isinstance(value.get('callout'), str):
        raise ValueError('invalid mid-bout callout')
    callout = ' '.join(value['callout'].replace('*', '').strip().strip('"').split())
    if not callout:
        raise ValueError('empty mid-bout callout')
    if len(callout) > MAX_CALLOUT_CHARS:
        callout = callout[:MAX_CALLOUT_CHARS - 1].rsplit(' ', 1)[0].rstrip(',;:') + '!'
    delivery = ' '.join(str(value.get('delivery') or '').split())[:80] or 'breathless mid-spar callout, sharp'
    thought = ' '.join(str(value.get('thought') or '').split())[:200]
    return dict(callout=callout, delivery=delivery, thought=thought)


def purses_snapshot(bridge, own_name):
    """Read `(party_gold, guest_credits)` from the host (`player_stats` + `netstatus`), defaulting safely to `(0, 0)`."""
    party_gold, guest_credits = 0, 0
    try:
        pstats = bridge.player_stats() or {}
        if type(pstats.get('gold')) is int:
            party_gold = pstats['gold']
        elif getattr(bridge, 'host', None):
            sd = bridge.host.state('dumpstate') or {}
            if type(sd.get('gold')) is int:
                party_gold = sd['gold']
    except Exception:
        pass
    try:
        if getattr(bridge, 'host', None):
            ns = bridge.host.state('netstatus') or {}
            if party_gold == 0 and type(ns.get('partyGold')) is int:
                party_gold = ns['partyGold']
            for c in ns.get('clients') or ():
                if str(c.get('name') or '').lower() == str(own_name or '').lower():
                    gc = (c.get('guest') or {}).get('credits')
                    if type(gc) is int:
                        guest_credits = gc
                    break
    except Exception:
        pass
    return party_gold, guest_credits


def extra_talk_rows(ctrl):
    """Return `[(wire_dict, row_dict)]` offering `[Challenge them to a sparring bout]` in safe hubs."""
    prof = ctrl.profile.snapshot()
    ctx = ctrl.state.get('context') or {}
    place = getattr(ctrl.bridge, 'last_place', None) or {}
    if not can_offer_bout(
        prof, ctx, place,
        active_duel=getattr(ctrl, 'duel', None),
        duel_ended=getattr(ctrl.bridge, 'duel_ended', float('-inf')),
    ):
        return []
    return [(dict(label=SPAR_MENU_LABEL, line=SPAR_MENU_SAID), dict(kind='bout_menu'))]


def handle_talk_choice(ctrl, done, context):
    """Handle `'bout_menu'` and `'bout_start'` choices from the conversation screen."""
    kind = (done or {}).get('kind')
    if kind not in ('bout_menu', 'bout_start'):
        return False
    prof = ctrl.profile.snapshot()
    if kind == 'bout_menu':
        stats = ctrl.bridge.player_stats() or {}
        pg, gc = purses_snapshot(ctrl.bridge, prof['name'])
        spec, rows = wager_exchange(prof['name'], pg, gc, stats.get('tag', ''))
        ctrl._show_talk_spec(spec, rows, phase='choosing')
        return True

    wager = max(0, int(done.get('wager') or 0))
    pg, gc = purses_snapshot(ctrl.bridge, prof['name'])
    wager = min(wager, max_affordable_wager(pg, gc))
    ctrl.talk = None
    try:
        ctrl.bridge.duel_ended = float('-inf')
        msg = ctrl.bridge.start_sparring_bout(context, wager=wager, awaken_trial=False)
        stake_txt = f' ({wager}-credit stake)' if wager > 0 else ' (friendly)'
        ctrl._set(last_action=f'Sparring bout begun with {prof["name"]}{stake_txt}. {msg}', error='')
        ctrl._tell(f'Sparring bout with {prof["name"]}{stake_txt}!')
    except (ValueError, RuntimeError, OSError) as error:
        ctrl._set(last_action='Could not start sparring bout: ' + str(error)[:120])
    return True


def watch_mid_bout(ctrl, duel, own_side, their_side):
    """Queue and harvest at most one non-blocking mid-bout coaching callout when either side drops `<= 70%` HP."""
    if not isinstance(duel, dict) or duel.get('awaken_trial'):
        return
    fut_entry = duel.get('coach_future')
    if fut_entry is not None:
        fut, epoch = fut_entry
        if not fut.done():
            return
        duel['coach_future'] = None
        if epoch != ctrl.epoch or ctrl.state.get('mode') != 'player2':
            return
        try:
            ans = fut.result()
        except Exception:
            return
        callout = (ans or {}).get('callout') or ''
        if callout and getattr(ctrl.bridge, 'guest', None):
            inner = dict(thought=ans['thought'], landed='unmoved', trust='same') if ans.get('thought') else None
            ctrl._say(callout, delivery=ans.get('delivery') or 'breathless mid-spar callout', inner=inner)
        return

    if duel.get('callout_done'):
        return
    o_hp, o_max = own_side.get('hp'), own_side.get('max')
    t_hp, t_max = their_side.get('hp'), their_side.get('max')
    if not (type(o_hp) is int and type(o_max) is int and o_max > 0 and type(t_hp) is int and type(t_max) is int and t_max > 0):
        return
    o_pct = int(round(100 * o_hp / o_max))
    t_pct = int(round(100 * t_hp / t_max))
    if min(o_pct, t_pct) > int(MID_BOUT_HP_FRAC * 100):
        return
    duel['callout_done'] = True
    prof = ctrl.profile.snapshot()
    partner = duel.get('against') or ctrl._partner_name()
    wager = int(duel.get('wager') or 0)
    client = ctrl.client_factory(prof['game_client_id']) if prof.get('game_client_id') else None

    def ask_coach():
        if client is not None and hasattr(client, 'bout_callout'):
            return client.bout_callout(prof, partner=partner, wager=wager, own_hp_pct=o_pct, partner_hp_pct=t_pct)
        return dict(
            callout=f'Keep your elbow tucked, {partner} — you leave your ribs open when you lunge!',
            delivery='breathless mid-spar callout, sharp',
            thought=f'{partner} commits hard on the first swing.',
        )

    duel['coach_future'] = (ctrl.life_executor.submit(ask_coach), ctrl.epoch)


def settle_bout(ctrl, duel, *, own_name='', other_name='', yielded='', drawn=False):
    """Settle any `wager > 0` on `duel` via `bridge.settle_wager`, record it, and return a stage note suffix."""
    if not isinstance(duel, dict):
        return ''
    # Harvest any finished mid-bout coaching callout before closing out the duel
    fut_entry = duel.get('coach_future')
    if fut_entry is not None and fut_entry[0].done():
        try:
            ans = fut_entry[0].result()
            if (ans or {}).get('callout') and getattr(ctrl.bridge, 'guest', None):
                inner = dict(thought=ans['thought'], landed='unmoved', trust='same') if ans.get('thought') else None
                ctrl._say(ans['callout'], delivery=ans.get('delivery') or 'breathless mid-spar callout', inner=inner)
        except Exception:
            pass
        duel['coach_future'] = None

    wager = max(0, int(duel.get('wager') or 0))
    if wager <= 0 or not getattr(ctrl.bridge, 'host', None) or not hasattr(ctrl.bridge, 'settle_wager'):
        return ''
    if drawn or not yielded:
        ctrl._tell(f'Bout called off — {wager}-credit stake returned.')
        return f' Your {wager}-credit side-bet was called off with no winner.'

    companion_won = yielded != own_name
    delta = wager if companion_won else -wager
    try:
        res = ctrl.bridge.settle_wager(delta)
        moved = abs(int(res.get('moved') or 0))
    except Exception:
        moved = 0
    if moved <= 0:
        return ''
    if companion_won:
        rec_line = f'{own_name} won {moved} credits from {other_name} in a sparring bout.'
        bar_line = f'{own_name} won the {moved}-credit sparring wager!'
        stage_suffix = f' You just won the {moved}-credit side-bet fair and square.'
    else:
        rec_line = f'{own_name} paid {other_name} {moved} credits after yielding in a sparring bout.'
        bar_line = f'You won {moved} credits from {own_name} in the sparring bout!'
        stage_suffix = f' You paid {other_name} the {moved} credits you staked on the bout.'
    try:
        ctrl._memory().append('noted', rec_line, how='lived', people=[other_name],
                              module=(ctrl.state.get('context') or {}).get('module') or '',
                              source=dict(bout_wager=moved, won=companion_won))
    except Exception:
        pass
    ctrl._tell(bar_line)
    return stage_suffix
