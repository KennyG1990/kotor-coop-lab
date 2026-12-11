"""Checking a path segment stays clear of area triggers."""
from __future__ import annotations

import math


def _segment_clear_of_triggers(p0, p1, trigger_pts, min_dist=13.5):
    """Return True when the 2D path p0->p1 stays at least `min_dist` away from every module trigger."""
    if not trigger_pts:
        return True
    x0, y0 = float(p0[0]), float(p0[1])
    x1, y1 = float(p1[0]), float(p1[1])
    dx, dy = x1 - x0, y1 - y0
    seg_len2 = dx * dx + dy * dy
    for tx, ty in trigger_pts:
        tx_f, ty_f = float(tx), float(ty)
        if seg_len2 <= 1e-6:
            d = math.hypot(tx_f - x0, ty_f - y0)
        else:
            t = max(0.0, min(1.0, ((tx_f - x0) * dx + (ty_f - y0) * dy) / seg_len2))
            px, py = x0 + t * dx, y0 + t * dy
            d = math.hypot(tx_f - px, ty_f - py)
        if d < min_dist:
            return False
    return True
