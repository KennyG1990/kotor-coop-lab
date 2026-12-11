"""Messages to chat: world, combat, ship, one player, private."""
from __future__ import annotations

from .. import sandbox as sandbox_mod


class MessagingMixin:
    """Messages to chat: world, combat, ship, one player, private."""

    def _say(self, text):
        clean = ' '.join(str(text or '').split())[:180]
        if not clean:
            return
        self.events.append(clean)
        self.events = self.events[-20:]
        try:
            self.host.cmd(f'coopsay {clean}')
        except RuntimeError:
            pass

    def _say_combat(self, text):
        clean = ' '.join(str(text or '').split())[:174]
        if not clean:
            return
        self.events.append(clean)
        self.events = self.events[-20:]
        try:
            self.host.cmd(f'coopsay [#C] {clean}')
        except RuntimeError:
            pass

    def _say_to_ship(self, speaker: str, text: str):
        clean = ' '.join(str(text or '').split())[:180]
        if not clean:
            return
        if not sandbox_mod.is_ship_zone(self.zone.zone_id):
            self._say(clean)
            return
        self.events.append(clean)
        self.events = self.events[-20:]
        sinfo = self._ship_instance_for(speaker)
        try:
            self._sandbox_op('say_phase', int(sinfo['phase_id']), clean)
        except RuntimeError:
            pass

    def _say_to_player(self, speaker: str, guest_entry, text: str):
        clean = ' '.join(str(text or '').split())[:180]
        if not clean:
            return
        if not sandbox_mod.is_ship_zone(self.zone.zone_id):
            self._say(clean)
            return
        self.events.append(clean)
        self.events = self.events[-20:]
        cid = guest_entry.get('id') if isinstance(guest_entry, dict) else None
        tref = str(int(cid)) if cid is not None else speaker
        try:
            self._sandbox_op('say_to', tref, clean)
        except RuntimeError:
            sinfo = self._ship_instance_for(speaker)
            try:
                self._sandbox_op('say_phase', int(sinfo['phase_id']), clean)
            except RuntimeError:
                pass

    def _say_private(self, speaker: str, guest_entry, text: str):
        clean = ' '.join(str(text or '').split())[:180]
        if not clean:
            return
        cid = guest_entry.get('id') if isinstance(guest_entry, dict) else None
        tref = str(int(cid)) if cid is not None else speaker
        try:
            self._sandbox_op('say_to', tref, clean)
        except RuntimeError:
            self._say_to_player(speaker, guest_entry, clean)
