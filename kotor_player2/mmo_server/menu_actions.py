"""The list of menu actions bound to a menu sent to a player."""
from __future__ import annotations

import secrets


class _BoundMenuActions(list):
    """Callable action list bound to a single player's cid, name, nonce, TTL, and spatial origin."""

    def __init__(
        self,
        actions=(),
        *,
        cid=None,
        player_name: str = '',
        nonce: str = '',
        created_at: float = 0.0,
        ttl: float = 120.0,
        origin_pos=None,
        max_dist: float | None = 20.0,
        menu_kind: str = '',
        on_dismiss=None,
        zone_id: str = '',
    ):
        super().__init__(actions or ())
        self.cid = cid
        self.player_name = str(player_name or '').strip()
        self.nonce = str(nonce or secrets.token_hex(6))
        self.created_at = float(created_at)
        self.ttl = float(ttl)
        self.origin_pos = tuple(origin_pos) if origin_pos is not None else None
        self.max_dist = float(max_dist) if max_dist is not None else None
        self.menu_kind = str(menu_kind or '').strip()
        self.on_dismiss = on_dismiss
        self.zone_id = str(zone_id or '').strip().lower()
