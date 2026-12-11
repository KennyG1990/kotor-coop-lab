"""The world clock, its phases, and world-wide announcements."""
from __future__ import annotations

import math
import time


class WorldClockMixin:
    """The world clock, its phases, and world-wide announcements."""

    def current_world_hour(self, now=None):
        ts = time.monotonic() if now is None else float(now)
        dt = max(0.0, ts - float(self._world_clock_synced_at))
        cycle = max(10.0, float(self.config.day_night_cycle_sec))
        return (self.world_hour + (dt / cycle) * 24.0) % 24.0

    @staticmethod
    def world_phase_name(hour):
        h = float(hour) % 24.0
        if 5.0 <= h < 7.5:
            return 'Dawn'
        if 7.5 <= h < 17.5:
            return 'Day'
        if 17.5 <= h < 19.8:
            return 'Dusk'
        return 'Night'

    def broadcast_world_clock(self, hour=None, enabled=True):
        now = time.monotonic()
        if hour is None:
            self.world_hour = self.current_world_hour(now)
        else:
            self.world_hour = float(hour) % 24.0
        self._world_clock_synced_at = now
        try:
            self._sandbox_op(
                'set_time',
                f'{self.world_hour:.3f}',
                f'{float(self.config.day_night_cycle_sec):.1f}',
                1 if enabled else 0,
            )
        except RuntimeError:
            pass
        return self.world_hour

    @staticmethod
    def _compass_bearing(from_pos, to_pos):
        dx = float(to_pos[0]) - float(from_pos[0])
        dy = float(to_pos[1]) - float(from_pos[1])
        dist = math.hypot(dx, dy)
        ang = math.degrees(math.atan2(dy, dx)) % 360.0
        dirs = ('E', 'NE', 'N', 'NW', 'W', 'SW', 'S', 'SE')
        cardinal = dirs[int((ang + 22.5) // 45.0) % 8]
        return dist, cardinal

    def broadcast_world_event(self, text: str, *, kind: str = 'galaxy_event', phase: str = 'active', what: str = '',
                              zone_id: str = '', key: str = '', name: str = '', galaxy_wide: bool = True):
        """News of the galaxy (GUIDE-4). Players learn of it through the world: locals talk, the ground shakes where
        it happens. The raw text goes to the admin log; no banner reaches players, on this shard or any other."""
        clean = str(text or '').strip()
        if not clean:
            return None
        if not hasattr(self, 'world_event'):
            self._log_admin(clean) if hasattr(self, '_log_admin') else None
            return None
        return self.world_event(kind, phase=phase, what=what or clean, zone_id=zone_id, key=key, name=name,
                                galaxy_wide=galaxy_wide, admin_line=f'[WORLD EVENT] {clean}')
