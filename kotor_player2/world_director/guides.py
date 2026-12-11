"""Greeters at arrival and locals who know the hub (GUIDE-2).

One greeter stands at each safe hub's arrival point. It meets each new player once, in character, and names real
places from the area card. Any hub NPC a player has just spoken to keeps listening for a short while, so a plain
question such as "where can I fix this?" reaches them without a keyword gate: the model reads what was meant.
"""
from __future__ import annotations

import base64
import json
import math

from .. import area_card as area_mod
from .. import story_director as story_mod

GREET_RANGE_M = 30.0        # the greeter speaks once the newcomer is this close
GREET_DELAY_SEC = 3.0       # a moment for the area to finish loading around them
GREET_PATIENCE_SEC = 600.0  # give up if they never come near the arrival point
FOCUS_SEC = 75.0            # how long a hub NPC keeps listening after the last exchange
FOCUS_RANGE_M = 10.0        # and only while the player stays this close
AMBIENT_RANGE_M = 15.0
AMBIENT_GAP_SEC = (75.0, 140.0)


def _xy(pos):
    if isinstance(pos, (list, tuple)) and len(pos) >= 2:
        try:
            x, y = float(pos[0]), float(pos[1])
        except (TypeError, ValueError):
            return None
        if math.isfinite(x) and math.isfinite(y):
            return x, y
    return None


def _dist(a, b):
    pa, pb = _xy(a), _xy(b)
    return math.hypot(pa[0] - pb[0], pa[1] - pb[1]) if (pa and pb) else None


class HubGuidesMixin:
    """Greeters at arrival and locals who know the hub."""

    # --- the greeter in the world ---

    def _spawn_greeter_body(self, persona: dict, spot) -> int:
        """An unarmed civilian with the greeter's name, neutral so it can never turn hostile."""
        payload = dict(name=persona['name'], tag=area_mod.GREETER_TAG, class_slot=1, alignment=50,
                       armor_tpl='g_a_clothes01', weapon_tpl='')
        encoded = base64.b64encode(json.dumps(payload, ensure_ascii=False).encode('utf-8')).decode('ascii')
        try:
            res = self.host.state(f'cooplegend {encoded}')
            nid = int((res or {}).get('id') or 0)
        except (RuntimeError, TypeError, ValueError):
            return 0
        if nid <= 0:
            return 0
        for op in (
            ('move', str(nid), f'{float(spot[0]):.2f}', f'{float(spot[1]):.2f}', f'{float(spot[2]):.2f}'),
            ('set_faction', nid, 5),
            ('interact_register', nid, f'hqnpc_{area_mod.GREETER_TAG[:24]}'),
        ):
            try:
                self._sandbox_op(*op)
            except RuntimeError:
                pass
        return nid

    def _spawn_hub_greeter(self, base_pt, walkable_pts, occupied):
        if not area_mod.zone_has_greeter(self.zone):
            return None
        persona = area_mod.greeter_for_zone(self.zone.zone_id)
        spot = self._pick_clear_hub_spot(base_pt, walkable_pts, occupied, min_base=1.6, max_base=5.5, min_sep=2.0)
        nid = self._spawn_greeter_body(persona, spot)
        if nid <= 0:
            return None
        rec = dict(
            id=nid, tag=area_mod.GREETER_TAG, name=persona['name'], title=persona['title'], role='greeter',
            faction_id='', talkRequests=0, pos=list(spot),
        )
        self.hub_legends[area_mod.GREETER_TAG] = rec
        return rec

    def _hub_greeter(self):
        rec = (getattr(self, 'hub_legends', None) or {}).get(area_mod.GREETER_TAG)
        return rec if isinstance(rec, dict) else None

    # --- meeting a newcomer ---

    def _queue_arrival_greeting(self, pname: str, now: float) -> bool:
        if self._hub_greeter() is None:
            return False
        prec = self._ensure_player(pname)
        if self.zone.zone_id in (prec.get('greeted_hubs') or ()):
            return False
        self._pending_greetings[pname] = dict(due=now + GREET_DELAY_SEC, expires=now + GREET_PATIENCE_SEC)
        return True

    def _tick_hub_guides(self, now: float, clients) -> None:
        greeter = self._hub_greeter()
        for pname, info in list(self._pending_greetings.items()):
            if now < float(info['due']):
                continue
            guest = self._find_guest_by_name(clients, pname)
            if greeter is None or guest is None or now > float(info['expires']):
                self._pending_greetings.pop(pname, None)
                continue
            d = _dist((guest.get('guest') or {}).get('position'), greeter.get('pos'))
            if d is not None and d > GREET_RANGE_M:
                continue
            self._pending_greetings.pop(pname, None)
            self._deliver_greeting(pname, guest, greeter, now)
        self._tick_ambient_remarks(now, clients)

    def _deliver_greeting(self, pname: str, guest: dict, greeter: dict, now: float) -> str:
        prec = self._ensure_player(pname, mark_dirty=True)
        greeted = list(prec.get('greeted_hubs') or [])
        if self.zone.zone_id in greeted:
            return 'already'
        prec['greeted_hubs'] = (greeted + [self.zone.zone_id])[-64:]
        self._dirty_players.add(pname)
        self._save_players()
        # Directions from where the newcomer stands: the greeter may be several metres off, and on a small plaza
        # that turns 'north' into 'southwest'.
        card = area_mod.build_area_card(self, from_pos=(guest.get('guest') or {}).get('position') or greeter.get('pos'))
        fallback_line = area_mod.fallback_greeting(card, greeter, pname)
        fallback = dict(spoken=fallback_line, npc_bark='', source='fallback')
        self._set_conversation_partner(pname, greeter, now)
        router = getattr(self, 'ai_router', None)
        if (
            router is not None
            and getattr(router, 'has_live_backend', lambda: False)()
            and hasattr(router, 'voice_hub_greeting')
            and hasattr(router, 'submit_async')
        ):
            g = guest.get('guest') or {}
            packet = dict(
                speaker_name=greeter['name'], speaker_title=greeter.get('title') or 'local',
                zone_label=card['zone_label'], planet=card['planet'], area_text=area_mod.format_area_card(card),
                newcomer_text='; '.join(f"{p['name'].split(',')[0]} ({p['where'] or 'right here'})"
                                        for p in area_mod.newcomer_places(card, 3)),
                player=dict(name=pname, level=self._effective_level(guest), class_key=str(prec.get('class_key') or g.get('class_key') or 'spacer')),
            )
            queued, _status = router.submit_async(
                f'greeter:{pname}', 'npc:greeting',
                lambda p=packet, fb=fallback: router.voice_hub_greeting(p, fallback=fb),
                lambda res, pn=pname, ge=guest, gr=greeter, fl=fallback_line: self._emit_greeter_line(pn, ge, gr, res, fl),
                fallback=fallback,
                timeout_sec=28.0,
                bypass_cooldown=True,
            )
            if queued:
                return 'queued'
        self._emit_greeter_line(pname, guest, greeter, fallback, fallback_line)
        return 'fallback'

    def _emit_greeter_line(self, pname, guest, greeter, res, fallback_line):
        res = res if isinstance(res, dict) else {}
        spoken = story_mod._clean_spoken_dialogue(str(res.get('spoken') or ''), greeter['name'])
        source = str(res.get('source') or 'fallback') if spoken else 'fallback'
        prefix = f"[{greeter['name']}] "
        body = story_mod._clip_chat(
            spoken or fallback_line,
            story_mod.CHAT_WIRE_MAX_CHARS - len(prefix),
            story_mod.CHAT_WIRE_MAX_BYTES - len(prefix.encode('utf-8')),
        )
        self._say_private(pname, guest, prefix + body)
        bark = ' '.join(str(res.get('npc_bark') or '').split())[:72]
        if bark and int(greeter.get('id') or 0) > 0:
            try:
                self._sandbox_op('npc_bark', int(greeter['id']), -1, 0, '3.5', bark)
            except RuntimeError:
                pass
        self.guide_log.append(dict(kind='greeting', player=pname, zone=self.zone.zone_id, speaker=greeter['name'],
                                   source=source, model=str(res.get('model') or ''), line=prefix + body))
        del self.guide_log[:-40]

    # --- who a player is talking to ---

    def _set_conversation_partner(self, pname: str, npc_rec: dict, now: float) -> None:
        key = str((npc_rec or {}).get('tag') or '')
        if key and pname:
            self._npc_focus[str(pname).lower()] = (key, float(now) + FOCUS_SEC)

    def _conversation_partner(self, pname: str, guest: dict, now: float):
        ent = self._npc_focus.get(str(pname or '').lower())
        if not ent:
            return None
        key, until = ent
        if now > until:
            self._npc_focus.pop(str(pname).lower(), None)
            return None
        rec = (getattr(self, 'hub_legends', None) or {}).get(key)
        broker = getattr(self, 'quest_broker', None)
        if rec is None and isinstance(broker, dict) and broker.get('tag') == key:
            rec = broker
        if not isinstance(rec, dict):
            return None
        d = _dist((guest.get('guest') or {}).get('position'), rec.get('pos'))
        if d is not None and d > FOCUS_RANGE_M:
            return None
        return rec

    # --- overheard remarks ---

    def _tick_ambient_remarks(self, now: float, clients) -> None:
        if self._next_ambient_at <= 0.0:
            self._next_ambient_at = now + self.rng.uniform(*AMBIENT_GAP_SEC)
            return
        if now < self._next_ambient_at:
            return
        self._next_ambient_at = now + self.rng.uniform(*AMBIENT_GAP_SEC)
        speakers = [r for r in (self._hub_greeter(), getattr(self, 'quest_broker', None)) if isinstance(r, dict) and int(r.get('id') or 0) > 0]
        positions = [(c.get('guest') or {}).get('position') for c in (clients or ())]
        heard = [s for s in speakers if any((_dist(p, s.get('pos')) or 99.0) <= AMBIENT_RANGE_M for p in positions)]
        if not heard:
            return
        spk = heard[self.rng.randrange(len(heard))]
        card = area_mod.build_area_card(self, from_pos=spk.get('pos'))
        card['places'] = [p for p in card['places'] if p.get('kind') != 'npc']
        line = area_mod.ambient_line(card, self.rng, event=self._ambient_event_remark(spk))
        if not line:
            return
        try:
            self._sandbox_op('npc_bark', int(spk['id']), -1, 0, '3.5', line[:72])
        except RuntimeError:
            return
        self.guide_log.append(dict(kind='ambient', zone=self.zone.zone_id, speaker=spk.get('name'), line=line[:72]))
        del self.guide_log[:-40]

    def _ambient_event_remark(self, speaker: dict) -> str:
        news = self._news_remark(speaker) if hasattr(self, '_news_remark') else ''
        if news:
            return news
        rift = getattr(self, 'relic_rift', None)
        if isinstance(rift, dict) and rift.get('pos'):
            where = area_mod.direction_words(speaker.get('pos'), rift['pos'])
            return f"Holocron rift's flaring {where}." if where else ''
        return ''
