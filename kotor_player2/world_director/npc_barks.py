"""NPC combat barks and the human phase of bosses."""
from __future__ import annotations

import math

from .barks import select_combat_bark_for_template


class NpcBarksMixin:
    """NPC combat barks and the human phase of bosses."""

    def _send_npc_bark(self, mob_id, tpl, *, hp_ratio=1.0, tier='mob', custom_text=None, sound_entry=None, style=None, duration=4.0):
        if not self.config.npc_barks_enabled or not mob_id:
            return False
        picked = select_combat_bark_for_template(tpl, hp_ratio=hp_ratio, tier=tier, rng=self.rng)
        text = picked['text'] if custom_text is None else str(custom_text)
        entry = picked['sound_entry'] if sound_entry is None else int(sound_entry)
        stl = picked['style'] if style is None else int(style)
        if not text and entry < 0:
            return False
        try:
            res = self._sandbox_op('npc_bark', int(mob_id), int(entry), int(stl), f'{float(duration):.1f}', text)
            if isinstance(res, dict) and res.get('ok'):
                self._npc_barks_sent += 1
                return True
        except RuntimeError:
            pass
        return False

    def _poll_hostile_combat_barks(self, by_id, clients, now):
        if not self.config.npc_barks_enabled or not clients:
            return
        if (now - self._last_shard_bark_at) < 3.0:
            return
        engaged_positions = []
        for c in clients:
            g = c.get('guest') or {}
            pos = g.get('position')
            if g.get('hp', 0) > 0 and isinstance(pos, (list, tuple)) and len(pos) >= 2:
                engaged_positions.append(pos)
        if not engaged_positions:
            return

        candidates = []
        if self.boss and self.boss.get('id'):
            candidates.append((int(self.boss['id']), self.boss.get('tpl'), 'raid_boss'))
        for camp in self.camps:
            for mid, info in (camp.get('mobs') or {}).items():
                candidates.append((int(mid), info.get('tpl'), 'mob'))
        for pat in self.patrols:
            if pat.get('mob_id'):
                candidates.append((int(pat['mob_id']), pat.get('tpl'), 'mob'))

        for mid, tpl, tier in candidates:
            obj = by_id.get(mid)
            if not isinstance(obj, dict) or obj.get('dead'):
                continue
            if float(self._npc_bark_cd.get(mid, 0.0)) > now:
                continue
            pos = obj.get('pos')
            in_combat = bool(obj.get('inCombat') or obj.get('target'))
            near_player = bool(
                isinstance(pos, (list, tuple)) and len(pos) >= 2
                and any(math.dist(pos[:2], pp[:2]) <= 15.0 for pp in engaged_positions)
            )
            if not (in_combat or near_player):
                continue
            hp = float(obj.get('hp') or 0)
            mhp = max(1.0, float(obj.get('maxhp') or 1))
            if self._send_npc_bark(mid, tpl, hp_ratio=(hp / mhp), tier=tier, duration=4.2):
                self._npc_bark_cd[mid] = now + 9.0
                self._last_shard_bark_at = now
                if len(self._npc_bark_cd) > 256:
                    self._npc_bark_cd.clear()
                break

    def _boss_human_phase(self):
        if not self.boss:
            return 0, 0
        total = int(self.boss.get('total_phases') or 4)
        rem = int(self.boss.get('phase') or total)
        cur = max(1, min(total, total - rem + 1))
        return cur, total
