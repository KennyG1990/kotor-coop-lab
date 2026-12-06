"""Unified In-Game Galactic Comlink (`ModMenuScreen`) navigator for KotOR: Unscripted MMO systems."""
from __future__ import annotations

import math
import time

from . import mmo_economy as econ, settings_page


def _tier_range_label(tier: int, game_id: str) -> str:
    items = econ.tier_items(tier, game_id=game_id)
    min_lv = min((it.min_level for it in items), default=1)
    return f'{tier}. {econ.TIER_NAMES.get(tier, f"Tier {tier}")} (Lv{min_lv}+)'[:64]


def open_main_comlink(daemon, cid: int, pname: str, guest_entry: dict) -> bool:
    prec = daemon._ensure_player(pname)
    lvl = daemon._effective_level(guest_entry)
    party = daemon._party_of(pname)
    p_txt = f"Party #{party['id']} ({len(party['members'])}p)" if party else 'Solo'
    bank_cr = int(prec.get('bank_credits') or 0)
    spec = {
        'button': 'Galactic Comlink',
        'title': settings_page._clip_utf8(f"COMLINK // {str(daemon.zone.label).replace('—', '-')}", 40),
        'text': (
            f'{pname} Lv{lvl} | {p_txt} | Bank: {bank_cr} cr\n'
            f'Select a system module below:'
        ),
        'rows': [
            '1. Vendor & Armory (>Buy/Sell)',
            '2. Galactic Vault Bank (>Vault)',
            '3. Character Services (>Respec/Class)',
            '4. World, Travel & Combat (>Nav/Taunt)',
            '5. Party, Jobs & Factions (>Group)',
        ],
        'back': 'Close',
    }
    return daemon.send_remote_menu(
        int(cid),
        spec,
        [
            lambda c=int(cid), p=pname, g=guest_entry: open_shop_menu(daemon, c, p, g),
            lambda c=int(cid), p=pname, g=guest_entry: open_bank_menu(daemon, c, p, g),
            lambda c=int(cid), p=pname, g=guest_entry: open_character_menu(daemon, c, p, g),
            lambda c=int(cid), p=pname, g=guest_entry: open_world_combat_menu(daemon, c, p, g),
            lambda c=int(cid), p=pname, g=guest_entry: open_social_menu(daemon, c, p, g),
        ],
    )


def open_shop_menu(daemon, cid: int, pname: str, guest_entry: dict) -> bool:
    gid = getattr(daemon.zone, 'game_id', 'k1') or 'k1'
    try:
        credits, _ = econ.inspect_inventory(daemon, guest_entry, pname)
    except RuntimeError:
        credits = int((guest_entry.get('guest') or {}).get('credits') or 0)
    spec = {
        'button': 'Galactic Comlink',
        'title': f'VENDOR TIERS ({gid.upper()})'[:40],
        'text': f'Wallet: {credits} cr\nChoose an equipment tier or sell backpack items.',
        'rows': [
            '1. Tier 1-2 Supply & Field Armory',
            '2. Tier 3 Heavy Arsenal (Lv8+)',
            '3. Tier 4 Jedi Enclave (Lv10+)',
            '4. Tier 5 Master Quartermaster (Lv15+)',
            '5. Sell Backpack Item >',
        ],
        'back': 'Back',
    }
    return daemon.send_remote_menu(
        int(cid),
        spec,
        [
            lambda c=int(cid), p=pname, g=guest_entry: open_shop_tier_menu(daemon, c, p, g, 1),
            lambda c=int(cid), p=pname, g=guest_entry: open_shop_tier_menu(daemon, c, p, g, 3),
            lambda c=int(cid), p=pname, g=guest_entry: open_shop_tier_menu(daemon, c, p, g, 4),
            lambda c=int(cid), p=pname, g=guest_entry: open_shop_tier_menu(daemon, c, p, g, 5),
            lambda c=int(cid), p=pname, g=guest_entry: open_sell_menu(daemon, c, p, g, page=0),
        ],
    )


def open_shop_tier_menu(daemon, cid: int, pname: str, guest_entry: dict, tier: int, page: int = 0) -> bool:
    gid = getattr(daemon.zone, 'game_id', 'k1') or 'k1'
    all_items = econ.tier_items(tier, game_id=gid)
    if not all_items:
        return open_shop_menu(daemon, cid, pname, guest_entry)
    max_page = max(0, (len(all_items) - 1) // 4)
    pg = min(max(0, int(page)), max_page)
    items = all_items[pg * 4:pg * 4 + 4]
    try:
        credits, _ = econ.inspect_inventory(daemon, guest_entry, pname)
    except RuntimeError:
        credits = int((guest_entry.get('guest') or {}).get('credits') or 0)

    rows = [f'{i + 1}. {it.name} ({it.price}cr Lv{it.min_level})'[:64] for i, it in enumerate(items)]
    actions = [
        (lambda code=it.code, t=tier, pno=pg, c=int(cid), p=pname, g=guest_entry: (
            daemon._say_to_player(p, g, econ.buy_item(daemon, g, p, code, 1)[1]),
            open_shop_tier_menu(daemon, c, p, g, t, page=pno),
        ))
        for it in items
    ]
    if (pg + 1) * 4 < len(all_items):
        rows.append(f'5. More Items ({pg + 2}/{max_page + 1}) >'[:64])
        actions.append(lambda pno=pg + 1, t=tier, c=int(cid), p=pname, g=guest_entry: open_shop_tier_menu(daemon, c, p, g, t, page=pno))
    elif tier == 1:
        rows.append('5. Open Tier 2 Field Armory >')
        actions.append(lambda c=int(cid), p=pname, g=guest_entry: open_shop_tier_menu(daemon, c, p, g, 2, page=0))
    else:
        rows.append('5. < Back to Comlink Hub')
        actions.append(lambda c=int(cid), p=pname, g=guest_entry: open_main_comlink(daemon, c, p, g))
    page_tag = f' ({pg + 1}/{max_page + 1})' if max_page > 0 else ''
    spec = {
        'button': 'Galactic Comlink',
        'title': f'T{tier}: {econ.TIER_NAMES.get(tier, "Vendor")}{page_tag}'[:40],
        'text': f'Wallet: {credits} cr\nClick an item to buy 1 unit immediately.',
        'rows': rows,
        'back': 'Close',
    }
    return daemon.send_remote_menu(int(cid), spec, actions)


def open_sell_menu(daemon, cid: int, pname: str, guest_entry: dict, page: int = 0) -> bool:
    try:
        credits, items = econ.inspect_inventory(daemon, guest_entry, pname)
    except RuntimeError as err:
        daemon._say_to_player(pname, guest_entry, f'{pname}: unable to read backpack ({err}).')
        return open_main_comlink(daemon, cid, pname, guest_entry)
    backpack = [it for it in items if not it.get('equipped')]
    gid = getattr(daemon.zone, 'game_id', 'k1') or 'k1'
    max_page = max(0, (len(backpack) - 1) // 4) if backpack else 0
    page = min(max(0, int(page)), max_page)
    chunk = backpack[page * 4:page * 4 + 4]
    if not chunk:
        spec = {
            'button': 'Galactic Comlink',
            'title': 'SELL BACKPACK ITEMS',
            'text': f'Wallet: {credits} cr\nNo unequipped items in backpack to sell.',
            'rows': ['1. < Back to Vendor Menu'],
            'back': 'Close',
        }
        return daemon.send_remote_menu(
            int(cid),
            spec,
            [lambda c=int(cid), p=pname, g=guest_entry: open_shop_menu(daemon, c, p, g)],
        )
    rows = []
    actions = []
    for idx, it in enumerate(chunk):
        rr = str(it.get('resref') or '').lower()
        val = econ.sell_value_for(rr, game_id=gid)
        label = econ.display_name_for(it)
        rows.append(f'{idx + 1}. Sell {label} (+{val}cr)'[:64])
        actions.append(
            lambda r=rr, pg=page, c=int(cid), p=pname, g=guest_entry: (
                daemon._say_to_player(p, g, econ.sell_item(daemon, g, p, r, 1)[1]),
                open_sell_menu(daemon, c, p, g, page=pg),
            )
        )
    if (page + 1) * 4 < len(backpack):
        rows.append('5. Next Page >')
        actions.append(lambda pg=page + 1, c=int(cid), p=pname, g=guest_entry: open_sell_menu(daemon, c, p, g, page=pg))
    else:
        rows.append('5. < Back to Vendor Menu')
        actions.append(lambda c=int(cid), p=pname, g=guest_entry: open_shop_menu(daemon, c, p, g))
    spec = {
        'button': 'Galactic Comlink',
        'title': 'SELL BACKPACK ITEMS',
        'text': f'Wallet: {credits} cr | {len(backpack)} unequipped stacks\nEquipped gear is hidden & protected.',
        'rows': rows,
        'back': 'Close',
    }
    return daemon.send_remote_menu(int(cid), spec, actions)


def open_bank_menu(daemon, cid: int, pname: str, guest_entry: dict) -> bool:
    prec = daemon._ensure_player(pname, refresh_from_disk=True)
    bank_cr = int(prec.get('bank_credits') or 0)
    bitems = list(prec.get('bank_items') or ())
    try:
        wallet_cr, items = econ.inspect_inventory(daemon, guest_entry, pname)
    except RuntimeError:
        wallet_cr, items = 0, []
    first_bag = next((it for it in items if not it.get('equipped')), None)
    bag_lbl = f"Vault {econ.display_name_for(first_bag)}"[:38] if first_bag else 'Vault First Bag Item'
    first_bank = bitems[0] if bitems else None
    w_lbl = f"Withdraw {first_bank.get('name') or first_bank.get('resref')}"[:40] if first_bank else 'Withdraw Vault Item #1'
    spec = {
        'button': 'Galactic Comlink',
        'title': 'GALACTIC VAULT BANK',
        'text': (
            f'Wallet: {wallet_cr} cr | Vault: {bank_cr} cr\n'
            f'Vaulted Stacks: {len(bitems)}/{econ.MAX_BANK_SLOTS}\n'
            f'Shares safely across K1 & K2 epochs.'
        ),
        'rows': [
            '1. Deposit 500 Credits',
            '2. Withdraw 500 Credits',
            f'3. {bag_lbl}'[:64],
            f'4. {w_lbl}'[:64],
            '5. < Back to Comlink Hub',
        ],
        'back': 'Close',
    }
    return daemon.send_remote_menu(
        int(cid),
        spec,
        [
            lambda c=int(cid), p=pname, g=guest_entry: (
                daemon._say_to_player(p, g, econ.bank_deposit(daemon, g, p, '500')[1]),
                open_bank_menu(daemon, c, p, g),
            ),
            lambda c=int(cid), p=pname, g=guest_entry: (
                daemon._say_to_player(p, g, econ.bank_withdraw(daemon, g, p, '500')[1]),
                open_bank_menu(daemon, c, p, g),
            ),
            lambda rr=(first_bag.get('resref') if first_bag else ''), c=int(cid), p=pname, g=guest_entry: (
                daemon._say_to_player(p, g, econ.bank_deposit(daemon, g, p, rr or '#1', 1)[1]),
                open_bank_menu(daemon, c, p, g),
            ),
            lambda c=int(cid), p=pname, g=guest_entry: (
                daemon._say_to_player(p, g, econ.bank_withdraw(daemon, g, p, '#1', 1)[1]),
                open_bank_menu(daemon, c, p, g),
            ),
            lambda c=int(cid), p=pname, g=guest_entry: open_main_comlink(daemon, c, p, g),
        ],
    )


def open_character_menu(daemon, cid: int, pname: str, guest_entry: dict) -> bool:
    lvl = daemon._effective_level(guest_entry)
    cost = econ.respec_cost_for_level(lvl)
    spec = {
        'button': 'Galactic Comlink',
        'title': 'CHARACTER SERVICES',
        'text': f'{pname} (Level {lvl})\nPromote class, respec build, heal, or attune Alignment.',
        'rows': [
            f'1. Respec Character ({cost} cr)'[:64],
            '2. Level 8+ Class / Prestige Promotion',
            '3. Kolto Supply Crate (200 cr)',
            '4. Attune Light (+25 Alignment)',
            '5. < Back to Comlink Hub',
        ],
        'back': 'Close',
    }
    return daemon.send_remote_menu(
        int(cid),
        spec,
        [
            lambda c=int(cid), p=pname, g=guest_entry: (
                daemon._say_to_player(p, g, econ.respec_player(daemon, g, p, confirm=True)[1]),
                open_character_menu(daemon, c, p, g),
            ),
            lambda c=int(cid), p=pname, g=guest_entry: daemon._open_class_promotion_menu(c, p, g, page=1),
            lambda p=pname, g=guest_entry: daemon._buy_kolto_crystal(p, g),
            lambda p=pname, g=guest_entry: daemon._handle_align_command(p, g, 'light'),
            lambda c=int(cid), p=pname, g=guest_entry: open_main_comlink(daemon, c, p, g),
        ],
    )


def open_world_combat_menu(daemon, cid: int, pname: str, guest_entry: dict) -> bool:
    boss_lbl = daemon.boss['name'] if (daemon.boss and daemon.boss.get('id')) else 'Sanctuary / Clear'
    spec = {
        'button': 'Galactic Comlink',
        'title': 'WORLD, TRAVEL & COMBAT',
        'text': f'Sector: {daemon.zone.label}\nWorld Boss: {boss_lbl}',
        'rows': [
            '1. Board Ebon Hawk (Galaxy Map)',
            '2. Taunt Nearest Enemy / Boss',
            '3. Track World Boss & Holocron Rift',
            '4. Safe Unstuck to Hub Plaza',
            '5. Save Authoritative Vault',
        ],
        'back': 'Close',
    }
    return daemon.send_remote_menu(
        int(cid),
        spec,
        [
            lambda p=pname, g=guest_entry: daemon._travel_to_zone(p, daemon._ebon_hawk_zone_id(), guest_entry=g),
            lambda p=pname, g=guest_entry: taunt_nearest_hostile(daemon, g, p),
            lambda p=pname, g=guest_entry: (
                daemon._handle_rift_command(p, g, '', time.monotonic()),
            ),
            lambda p=pname, g=guest_entry: daemon._unstuck_to_hub(p, g),
            lambda p=pname, g=guest_entry: (
                daemon.sync_vault_snapshots(),
                daemon._say_to_player(p, g, f'[VAULT] Saved {p} character snapshot.'),
            ),
        ],
    )


def open_social_menu(daemon, cid: int, pname: str, guest_entry: dict) -> bool:
    party = daemon._party_of(pname)
    p_txt = f"Party #{party['id']}: {', '.join(party['members'])}" if party else 'Solo'
    g = daemon.guild_mgr.guild_of(pname) if hasattr(daemon, 'guild_mgr') else None
    g_txt = f"Guild: <{g['tag']}> {g['name']}" if g else 'Guild: None (!guild create)'
    spec = {
        'button': 'Galactic Comlink',
        'title': 'PARTY, GUILD & FACTIONS',
        'text': f'{p_txt}\n{g_txt}\nUse /w <p> <msg> or !g <msg> for private chat.',
        'rows': [
            '1. Form / View Strike Party',
            '2. Open Bounty & Job Board',
            '3. Rally Party Members Here',
            '4. Join / Check Faction Rank',
            '5. < Back to Comlink Hub',
        ],
        'back': 'Close',
    }
    return daemon.send_remote_menu(
        int(cid),
        spec,
        [
            lambda c=int(cid), p=pname, g=guest_entry: (
                daemon._handle_party_command(p, g, 'create' if daemon._party_of(p) is None else 'status', daemon._latest_clients()),
            ),
            lambda c=int(cid), p=pname, g=guest_entry: daemon._open_job_board_menu(c, p, g),
            lambda p=pname, g=guest_entry: daemon._handle_rally_command(p, g, '', daemon._latest_clients(), {}, time.monotonic()),
            lambda p=pname, g=guest_entry: daemon._say_to_player(p, g, '[FACTIONS] Use !factions / !join <faction> / !rep in chat.'),
            lambda c=int(cid), p=pname, g=guest_entry: open_main_comlink(daemon, c, p, g),
        ],
    )


def taunt_nearest_hostile(daemon, guest_entry: dict, speaker: str) -> tuple[bool, str]:
    """Pull nearest live boss or camp/patrol enemy onto `speaker` via `coopsandbox taunt`."""
    gpos = (guest_entry.get('guest') or {}).get('position') or daemon.districts.get('hub_plaza') or (0.0, 0.0, 0.0)
    candidates: list[tuple[float, int, str]] = []
    if daemon.boss and daemon.boss.get('id'):
        bpos = daemon.boss.get('anchor') or gpos
        candidates.append((math.dist(gpos[:2], bpos[:2]), int(daemon.boss['id']), str(daemon.boss.get('name') or 'World Boss')))
    for camp in getattr(daemon, 'camps', ()) or ():
        cpos = camp.get('anchor') or gpos
        for mid in (camp.get('mobs') or ()):
            candidates.append((math.dist(gpos[:2], cpos[:2]), int(mid), str(camp.get('name') or 'Hostile')))
    for pat in getattr(daemon, 'patrols', ()) or ():
        if pat.get('mob_id'):
            wps = pat.get('waypoints') or (gpos,)
            ppos = wps[int(pat.get('wp_idx') or 0) % len(wps)]
            candidates.append((math.dist(gpos[:2], ppos[:2]), int(pat['mob_id']), 'Patrol'))
    if not candidates:
        msg = f"{speaker}: no active boss or hostile targets nearby to taunt."
        daemon._say_to_player(speaker, guest_entry, msg)
        return False, msg
    _, npc_cid, label = min(candidates, key=lambda x: x[0])
    tref = str(int(guest_entry['id'])) if guest_entry.get('id') is not None else speaker
    try:
        res = daemon._sandbox_op('taunt', tref, npc_cid)
        if not (res or {}).get('ok'):
            raise RuntimeError('taunt failed')
    except RuntimeError as err:
        msg = f"{speaker}: taunt failed ({err})."
        daemon._say_to_player(speaker, guest_entry, msg)
        return False, msg
    msg = f"[TAUNT] {speaker} pulled threat from {label} (#{npc_cid})!"
    daemon._say_to_player(speaker, guest_entry, msg)
    return True, msg
