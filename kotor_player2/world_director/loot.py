"""Unique items and stripping/seeding containers with loot."""
from __future__ import annotations

import time

from .catalog import (
    BANNED_STATIC_PREFIXES,
    CHEST_LOOT_TABLE,
    RAID_ONLY_UNIQUES,
)


def is_unique_item(tpl):
    low = str(tpl or '').strip().lower()
    return low in RAID_ONLY_UNIQUES or any(low.startswith(pref) for pref in BANNED_STATIC_PREFIXES)

def strip_and_seed_containers(host, leader_id, nearby, *, container_timers, rng, chest_respawn_sec, now, boot_origin=None,
                              loot_table=None):
    """Strip vanilla items from all world containers and seed/respawn randomized non-unique supplies."""
    stripped_now = 0
    seeded_now = 0
    moved_leader = False
    active_table = loot_table if loot_table is not None else CHEST_LOOT_TABLE
    for obj in nearby or ():
        if not isinstance(obj, dict) or obj.get('type') != 'placeable' or not obj.get('hasInventory'):
            continue
        cid = obj.get('id')
        tag = str(obj.get('tag') or '').strip()
        if not cid or not tag:
            continue
        rec = container_timers.get(cid)
        if rec is None:
            try:
                host.cmd(f'takefrom {int(cid)}')
                stripped_now += 1
            except RuntimeError:
                pos = obj.get('pos')
                if boot_origin is not None and isinstance(pos, (list, tuple)) and len(pos) >= 3 and not obj.get('locked'):
                    try:
                        host.cmd('selectleader')
                        host.cmd(f'setposition {float(pos[0]) + 0.6:.2f} {float(pos[1]):.2f} {float(pos[2]):.2f}')
                        moved_leader = True
                        host.cmd(f'click {int(cid)} now')
                        time.sleep(0.15)
                        try:
                            host.cmd('takeall')
                        except RuntimeError:
                            pass
                        try:
                            host.cmd('closescreen')
                        except RuntimeError:
                            pass
                        stripped_now += 1
                    except RuntimeError:
                        pass
            rec = dict(tag=tag, next_refill_at=0.0, stripped=True, has_loot=False, pos=list(obj.get('pos') or []))
            container_timers[cid] = rec
        count_now = int(obj.get('itemCount') or 0)
        if not rec.get('has_loot') and (rec['next_refill_at'] == 0.0 or now >= rec['next_refill_at'] or count_now == 0):
            if rec['next_refill_at'] == 0.0 or now >= rec['next_refill_at']:
                picks = rng.sample(active_table, k=rng.choice((1, 2)))
                placed = False
                for tpl, _label in picks:
                    if is_unique_item(tpl):
                        continue
                    try:
                        host.cmd(f'giveloot {int(leader_id)} {tpl}')
                        host.cmd(f'containergive {tpl} {tag}')
                        placed = True
                    except RuntimeError:
                        continue
                if placed:
                    seeded_now += 1
                    rec['has_loot'] = True
                rec['next_refill_at'] = now + float(chest_respawn_sec)
    if moved_leader and boot_origin is not None:
        try:
            host.cmd('selectleader')
            host.cmd(f'setposition {float(boot_origin[0]):.2f} {float(boot_origin[1]):.2f} {float(boot_origin[2]):.2f}')
        except RuntimeError:
            pass
    return stripped_now, seeded_now
