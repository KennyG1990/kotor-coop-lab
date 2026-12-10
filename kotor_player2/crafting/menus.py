"""The Comlink (ModMenuScreen) crafting screens."""
from __future__ import annotations

from .. import mmo_economy as econ
from .. import settings_page

from .catalog import (
    AUGMENT_ESSENCES,
    CHASSIS_FRAMES,
    CONSUMABLE_RECIPES,
    CRAFT_FLAG_ATTUNED,
    CRAFT_FLAG_CORRUPTED,
    CRAFT_SPECIALIZATIONS,
    HARVESTER_FUEL_CYCLES,
    HARVESTER_HOPPER_CAP,
    MATERIAL_FAMILIES,
    MAX_SPECIALIZATIONS,
    RAID_CATALYSTS,
    SPEC_RESPEC_COST,
)
from .rules_attunement import gear_attune_enabled
from .rules_cosmetics import (
    _infer_frame_key_from_ledger,
    list_cosmetic_variants,
    reforge_cost_for,
)
from .rules_gadgets import (
    gadget_point_cost,
    list_phase1_gadgets,
)
from .rules_implants import list_available_augment_modules
from .rules_quality import (
    _player_crafting_skills,
    derive_quality_tier,
    harvester_fuel_cost_for,
    repair_cost_for,
)
from .world import _craft_mgr


def open_harvester_menu(daemon, cid: int, pname: str, guest_entry: dict, harvester_id: str) -> bool:
    """Open `ModMenuScreen` status & management controls for a deployed `CRAFT-7` Harvester."""
    mgr = _craft_mgr(daemon)
    hq = str(harvester_id or '').strip().lower()
    with mgr.lock:
        mgr._load_unlocked()
        h = next((row for row in mgr.data.get('harvesters') or () if str(row.get('harvester_id') or '').lower() == hq), None)
    if h is None:
        daemon._say_to_player(pname, guest_entry, f"[HARVESTER] {pname}: rig '{harvester_id}' is no longer deployed.")
        return False
    is_owner = str(h.get('owner') or '').lower() == str(pname or '').lower()
    hopper_u = sum(int(l.get('qty') or 0) for l in (h.get('hopper') or ()))
    v_mult = econ._daemon_price_multiplier(daemon)
    fuel_cr = harvester_fuel_cost_for(v_mult, use_techparts=False)
    tech_cr = harvester_fuel_cost_for(v_mult, use_techparts=True)
    lines = [
        f"Rig: {h['harvester_id']} ({MATERIAL_FAMILIES.get(h['family'], {}).get('short', h['family'])})",
        f"Owner: {h['owner']} | Planet: {h['planet']}",
        f"Fuel Left: {int(h.get('fuel_cycles_left') or 0)} cycles | Hopper: {hopper_u}/{HARVESTER_HOPPER_CAP}",
    ]
    if not is_owner:
        lines.append('Read-only telemetry (owned by another crafter).')
        spec = settings_page._validate_spec({
            'button': 'Harvester',
            'title': settings_page._clip_utf8(f"HARVESTER {h['harvester_id']} ({h['owner'][:14]})", 40),
            'text': settings_page._wrap_desc(lines, width=44).replace('—', '-')[:1990],
            'rows': ['1. Refresh Harvester Telemetry'],
            'back': 'Close',
        })
        return daemon.send_remote_menu(
            int(cid),
            spec,
            [lambda c=int(cid), p=pname, g=guest_entry, hid=h['harvester_id']: open_harvester_menu(daemon, c, p, g, hid)],
        )

    rows = [
        settings_page._clip_utf8(f"1. Collect Hopper ({hopper_u} units)", 62),
        settings_page._clip_utf8(f"2. Refuel +{HARVESTER_FUEL_CYCLES} Cycles ({fuel_cr}cr)", 62),
        settings_page._clip_utf8(f"3. Tech-Parts Refuel ({tech_cr}cr + 1 Tech)", 62),
        '4. Pack Up Harvester (Reclaim Deed)',
        '5. Refresh Rig Telemetry',
    ]
    hid = str(h['harvester_id'])
    spec = settings_page._validate_spec({
        'button': 'Harvester',
        'title': settings_page._clip_utf8(f"EXTRACTOR {hid} // {str(h['planet']).upper()}", 40),
        'text': settings_page._wrap_desc(lines, width=44).replace('—', '-')[:1990],
        'rows': rows,
        'back': 'Close',
    })
    return daemon.send_remote_menu(
        int(cid),
        spec,
        [
            lambda c=int(cid), p=pname, g=guest_entry, i=hid: (
                daemon._say_to_player(p, g, mgr.collect_harvester(daemon, p, i)[1]),
                open_harvester_menu(daemon, c, p, g, i),
            ),
            lambda c=int(cid), p=pname, g=guest_entry, i=hid: (
                daemon._say_to_player(p, g, mgr.fuel_harvester(daemon, g, p, i, use_techparts=False)[1]),
                open_harvester_menu(daemon, c, p, g, i),
            ),
            lambda c=int(cid), p=pname, g=guest_entry, i=hid: (
                daemon._say_to_player(p, g, mgr.fuel_harvester(daemon, g, p, i, use_techparts=True)[1]),
                open_harvester_menu(daemon, c, p, g, i),
            ),
            lambda p=pname, g=guest_entry, i=hid: daemon._say_to_player(p, g, mgr.pack_harvester(daemon, p, i)[1]),
            lambda c=int(cid), p=pname, g=guest_entry, i=hid: open_harvester_menu(daemon, c, p, g, i),
        ],
    )


def open_synthesis_screen(daemon, cid: int, pname: str, guest_entry: dict) -> bool:
    mgr = _craft_mgr(daemon)
    sess = mgr.sessions.get(pname.lower())
    if not isinstance(sess, dict):
        return open_workbench_menu(daemon, cid, pname, guest_entry)
    turn = int(sess.get('turn', 1))
    max_t = int(sess.get('max_turns', 8))
    prog = int(sess.get('progress', 0))
    qual = int(sess.get('quality', 400))
    stab = int(sess.get('stability', 60))
    cond = str(sess.get('condition') or 'STABLE')
    tier_now = derive_quality_tier(qual, stab)
    risk_tag = 'CORRUPT RISK!' if stab < 15 else ('Worn Stab' if stab < 35 else 'Healthy')

    def _act(name: str):
        ok, msg, _ = mgr.advance_synthesis_session(daemon, guest_entry, pname, name)
        daemon._say(msg)
        if pname.lower() in mgr.sessions and not mgr.sessions[pname.lower()].get('finished'):
            open_synthesis_screen(daemon, cid, pname, guest_entry)

    last_line = str(sess.get('last_log') or '')[:96]
    spec = settings_page._validate_spec({
        'button': 'Workbench',
        'title': settings_page._clip_utf8(f'SYNTH T{turn}/{max_t} // {cond}', 40),
        'text': settings_page._clip_utf8(
            f"{sess['frame_name']} [{tier_now}]\n"
            f"Progress: {prog}% | Quality: {qual}/1000\n"
            f"Stability: {stab}/100 ({risk_tag})\n"
            f"Flux Charges: {sess.get('stabilize_left', 0)}/2\n"
            f"{last_line}",
            2000,
        ),
        'rows': [
            '1. Steady Weld (Repair) +Prog/+Q'[:64],
            '2. Resonance Tune (Comp) ++Quality'[:64],
            f"3. Flux Stabilize (Med) +Stab ({sess.get('stabilize_left', 0)})"[:64],
            '4. Overcharge Surge (Demo) +Risk/++Q'[:64],
            ('5. FINALIZE FORGE NOW!' if prog >= 100 else '5. Precision Finish (Aware) +Prog/+Q')[:64],
        ],
        'back': 'Abort',
    })
    actions = [
        lambda: _act('weld'),
        lambda: _act('tune'),
        lambda: _act('stabilize'),
        lambda: _act('overcharge'),
        lambda: _act('finalize' if prog >= 100 else 'finish'),
    ]
    if hasattr(daemon, '_clear_pending_menus_for'):
        return daemon.send_remote_menu(
            int(cid),
            spec,
            actions,
            player_name=pname,
            menu_kind='craft_synth',
            on_dismiss=lambda p=pname: mgr.abort_synthesis_session(p),
        )
    return daemon.send_remote_menu(int(cid), spec, actions)


def open_specializations_menu(daemon, cid: int, pname: str, guest_entry: dict) -> bool:
    mgr = _craft_mgr(daemon)
    with mgr.lock:
        mgr._load_unlocked()
        rec = mgr._ensure_crafter_unlocked(pname)
        specs = set(rec.get('specializations') or ())

    def _toggle(sk: str):
        if sk in specs:
            _, msg = mgr.drop_specialization(daemon, guest_entry, pname, sk)
        else:
            _, msg = mgr.learn_specialization(daemon, guest_entry, pname, sk)
        daemon._say(msg)
        open_specializations_menu(daemon, cid, pname, guest_entry)

    rows = []
    callbacks = []
    keys = ('artifice', 'armormech', 'armstech', 'biochem')
    for idx, sk in enumerate(keys, 1):
        info = CRAFT_SPECIALIZATIONS[sk]
        tag = f'[DROP {SPEC_RESPEC_COST}cr]' if sk in specs else '[LEARN FREE]'
        rows.append(settings_page._clip_utf8(f"{idx}. {info['name']} {tag}", 64))
        callbacks.append(lambda s=sk: _toggle(s))
    rows.append('5. Back to Master Workbench')
    callbacks.append(lambda: open_workbench_menu(daemon, cid, pname, guest_entry))

    cur_txt = ', '.join(CRAFT_SPECIALIZATIONS[s]['name'] for s in specs if s in CRAFT_SPECIALIZATIONS) or 'None'
    spec = settings_page._validate_spec({
        'button': 'Professions',
        'title': settings_page._clip_utf8('CRAFT PROFESSIONS (CHOOSE 2 OF 4)', 40),
        'text': settings_page._clip_utf8(
            f"{pname} | Active ({len(specs)}/{MAX_SPECIALIZATIONS}): {cur_txt}\n"
            f"Specialists gain -15% part cost, +60 Part Q, +80/+10 synth start, "
            f"BoP Catalyst mastery & Tier-2 Biochem batches.",
            2000,
        ),
        'rows': rows,
        'back': 'Back',
    })
    return daemon.send_remote_menu(int(cid), spec, callbacks)


def open_work_orders_menu(daemon, cid: int, pname: str, guest_entry: dict) -> bool:
    mgr = _craft_mgr(daemon)
    orders = mgr.list_work_orders(include_claimed=False)
    with mgr.lock:
        mgr._load_unlocked()
        pkey = pname.lower()
        p_items = len(mgr.data.get('pending_deliveries', {}).get(pkey) or ())
        p_pay = int(mgr.data.get('pending_payouts', {}).get(pkey) or 0)

    def _claim(oid: str):
        ok, msg, _ = mgr.claim_work_order(pname, oid, skills=_player_crafting_skills(daemon, pname))
        daemon._say(msg)
        if ok:
            open_synthesis_screen(daemon, cid, pname, guest_entry)
        else:
            open_work_orders_menu(daemon, cid, pname, guest_entry)

    def _collect():
        _, msg = mgr.collect_work_order_rewards(daemon, guest_entry, pname)
        daemon._say(msg)
        open_work_orders_menu(daemon, cid, pname, guest_entry)

    rows = []
    callbacks = []
    for idx, o in enumerate(orders[:3], 1):
        cat_short = RAID_CATALYSTS.get(o['catalyst_id'], {}).get('name', o['catalyst_id'])
        rows.append(settings_page._clip_utf8(
            f"{idx}. Claim {o['order_id']} {o['frame_name']} ({o['fee']}cr {cat_short})",
            64,
        ))
        callbacks.append(lambda oid=o['order_id']: _claim(oid))
    if not rows:
        rows.append('1. No Open Work Orders (!craft order post ...)')
        callbacks.append(lambda: daemon._say(f"{pname}: Post a commission via '!craft order post <frame> <catalyst> <fee>'"))

    rows.append(settings_page._clip_utf8(f"{len(rows)+1}. Collect Rewards (Items:{p_items} Pay:{p_pay}cr)", 64))
    callbacks.append(_collect)
    rows.append(settings_page._clip_utf8(f"{len(rows)+1}. Back to Master Workbench", 64))
    callbacks.append(lambda: open_workbench_menu(daemon, cid, pname, guest_entry))

    spec = settings_page._validate_spec({
        'button': 'Work Orders',
        'title': 'BOP WORK ORDER ESCROW',
        'text': settings_page._clip_utf8(
            f"{pname} | Open Orders: {len(orders)} | Pending Items: {p_items} | Payout: {p_pay} cr\n"
            f"Use '!craft order post <frame> <catalyst> <fee>' to commission a Specialist.",
            2000,
        ),
        'rows': rows,
        'back': 'Back',
    })
    return daemon.send_remote_menu(int(cid), spec, callbacks)


def open_biochem_menu(daemon, cid: int, pname: str, guest_entry: dict) -> bool:
    mgr = _craft_mgr(daemon)

    def _make(rkey: str):
        _, msg, _ = mgr.craft_consumable(daemon, guest_entry, pname, rkey)
        daemon._say(msg)
        open_biochem_menu(daemon, cid, pname, guest_entry)

    featured = ('medpac', 'alacrity_stim', 'life_support_pack', 'verpine_shield')
    rows = []
    callbacks = []
    for idx, rk in enumerate(featured, 1):
        rcp = CONSUMABLE_RECIPES[rk]
        t_lbl = 'T2' if rcp['biochem_only'] else 'T1'
        rows.append(settings_page._clip_utf8(f"{idx}. [{t_lbl}] {rcp['name']} ({rcp['craft_cost']}cr)", 64))
        callbacks.append(lambda k=rk: _make(k))
    rows.append('5. Back to Master Workbench')
    callbacks.append(lambda: open_workbench_menu(daemon, cid, pname, guest_entry))

    spec = settings_page._validate_spec({
        'button': 'Biochem',
        'title': 'BIO-CHEM & ORDNANCE LAB',
        'text': settings_page._clip_utf8(
            f"{pname} | T1 open to all, T2 requires Biochem spec. Or use '!craft chem <recipe>' "
            f"(also hyper_alacrity, hyper_strength, hyper_stamina, frag_grenade, thermal_detonator).",
            2000,
        ),
        'rows': rows,
        'back': 'Back',
    })
    return daemon.send_remote_menu(int(cid), spec, callbacks)


def open_cosmetic_select_menu(
    daemon,
    cid: int,
    pname: str,
    guest_entry: dict,
    frame_key: str,
    page: int = 0,
) -> bool:
    """Workbench ModMenu page allowing crafters to choose a verified visual style before Synthesis (`CRAFT-6`)."""
    mgr = _craft_mgr(daemon)
    fkey = str(frame_key or 'lightsaber').strip().lower()
    frame = CHASSIS_FRAMES.get(fkey) or CHASSIS_FRAMES['lightsaber']
    variants = list_cosmetic_variants(fkey)
    options = [{'cosmetic_id': '', 'label': f"Default {frame['name']}"}] + variants

    chunk_size = 3
    total_pages = max(1, (len(options) + chunk_size - 1) // chunk_size)
    pg = int(page) % total_pages
    chunk = options[pg * chunk_size:(pg + 1) * chunk_size]

    def _begin_with_cosmetic(ckey: str):
        gmode = str(getattr(getattr(daemon, 'config', None), 'galaxy_mode', 'combined') or 'combined').strip().lower()
        ok, msg, _ = mgr.start_synthesis_session(
            pname,
            fkey,
            cosmetic_id=ckey or None,
            skills=_player_crafting_skills(daemon, pname),
            k2_available=(gmode != 'k1'),
        )
        if not ok:
            daemon._say(msg)
            open_cosmetic_select_menu(daemon, cid, pname, guest_entry, fkey, page=pg)
            return
        open_synthesis_screen(daemon, cid, pname, guest_entry)

    rows: list[str] = []
    actions = []
    lines = [
        f"Chassis: {frame['name']}",
        'Choose visual look (zero stat variance):',
    ]
    for idx, opt in enumerate(chunk, 1):
        ckey = str(opt.get('cosmetic_id') or '')
        lbl = str(opt.get('label') or ckey or 'Default')
        rows.append(settings_page._clip_utf8(f'{idx}. {lbl}', 64))
        actions.append(lambda ck=ckey: _begin_with_cosmetic(ck))
        lines.append(f'{idx}. {lbl}')

    if total_pages > 1:
        nxt = (pg + 1) % total_pages
        rows.append(f'{len(rows) + 1}. Next Style Page ({nxt + 1}/{total_pages}) >'[:64])
        actions.append(lambda c=int(cid), p=pname, g=guest_entry, fk=fkey, np=nxt: open_cosmetic_select_menu(daemon, c, p, g, fk, page=np))
    rows.append(f'{len(rows) + 1}. < Back to Forge Menu'[:64])
    actions.append(lambda c=int(cid), p=pname, g=guest_entry: open_forge_submenu(daemon, c, p, g))

    spec = settings_page._validate_spec({
        'button': 'Cosmetic',
        'title': settings_page._clip_utf8(f'STYLE // {fkey.upper()}', 40),
        'text': settings_page._wrap_desc(lines, width=44).replace('\u2014', '-')[:1990],
        'rows': rows,
        'back': 'Back',
    })
    return daemon.send_remote_menu(int(cid), spec, actions)


def open_implant_workbench_menu(daemon, cid: int, pname: str, guest_entry: dict, page: int = 0) -> bool:
    """Workbench ModMenu screen for Cybernetic Implant installation & forging (`GEAR-2`, DIEGETIC-1)."""
    mgr = _craft_mgr(daemon)
    pkey = str(pname or '').strip().lower()
    gmode = str(getattr(getattr(daemon, 'config', None), 'galaxy_mode', 'combined') or 'combined').strip().lower()
    k2_avail = (gmode != 'k1')
    avail_mods = list_available_augment_modules(k2_available=k2_avail)

    with mgr.lock:
        mgr._load_unlocked()
        uninstalled = [
            dict(v) for v in (mgr.data.get('crafted_ledger') or {}).values()
            if isinstance(v, dict)
            and str(v.get('owner') or '').strip().lower() == pkey
            and _infer_frame_key_from_ledger(v) == 'implant'
            and not v.get('installed')
        ]
    uninstalled.sort(key=lambda r: str(r.get('craft_id') or ''))

    chunk_size = 2
    total_pages = max(1, (len(uninstalled) + chunk_size - 1) // chunk_size)
    pg = int(page) % total_pages
    chunk = uninstalled[pg * chunk_size:(pg + 1) * chunk_size]

    lines = [
        f'{pname} | Available Modules: {len(avail_mods)} (K2={"On" if k2_avail else "Off"})',
        'Select implant to run Treat Injury install or forge new chassis:',
    ]
    rows: list[str] = ['1. Forge New Cybernetic Implant']
    actions = [lambda c=int(cid), p=pname, g=guest_entry: open_cosmetic_select_menu(daemon, c, p, g, 'implant', page=0)]

    for led in chunk:
        rcid = str(led['craft_id'])
        dc = int(led.get('install_dc') or 10)
        idx_num = len(rows) + 1
        rows.append(settings_page._clip_utf8(f"{idx_num}. Install {rcid} (DC {dc})", 64))
        actions.append(
            lambda kcid=rcid, c=int(cid), p=pname, g=guest_entry, cur_pg=pg: (
                daemon._say(mgr.attempt_implant_install(daemon, g, p, kcid)[1]),
                open_implant_workbench_menu(daemon, c, p, g, page=cur_pg),
            )
        )
        lines.append(f"{rcid}: {led.get('name', rcid)} (DC {dc})")

    if total_pages > 1:
        nxt = (pg + 1) % total_pages
        rows.append(f'{len(rows) + 1}. Next Page ({nxt + 1}/{total_pages}) >'[:64])
        actions.append(lambda c=int(cid), p=pname, g=guest_entry, np=nxt: open_implant_workbench_menu(daemon, c, p, g, page=np))
    rows.append(f'{len(rows) + 1}. < Back to Forge Menu'[:64])
    actions.append(lambda c=int(cid), p=pname, g=guest_entry: open_forge_submenu(daemon, c, p, g))

    spec = settings_page._validate_spec({
        'button': 'Implants',
        'title': settings_page._clip_utf8('CYBERNETIC IMPLANT LAB', 40),
        'text': settings_page._wrap_desc(lines, width=44).replace('\u2014', '-')[:1990],
        'rows': rows,
        'back': 'Back',
    })
    return daemon.send_remote_menu(int(cid), spec, actions)


def open_gadget_select_menu(daemon, cid: int, pname: str, guest_entry: dict, page: int = 0) -> bool:
    """Workbench ModMenu selector for Phase 1 Tech Wrist Gadgets (`GEAR-1`, DIEGETIC-1)."""
    mgr = _craft_mgr(daemon)
    gadgets = list_phase1_gadgets()
    chunk_size = 3
    total_pages = max(1, (len(gadgets) + chunk_size - 1) // chunk_size)
    pg = int(page) % total_pages
    chunk = gadgets[pg * chunk_size:(pg + 1) * chunk_size]

    def _begin_gadget(gid: str):
        ok, msg, _ = mgr.start_synthesis_session(
            pname,
            'gadget',
            gadget_id=gid,
            skills=_player_crafting_skills(daemon, pname),
        )
        if not ok:
            daemon._say(msg)
            open_gadget_select_menu(daemon, cid, pname, guest_entry, page=pg)
            return
        open_synthesis_screen(daemon, cid, pname, guest_entry)

    rows: list[str] = []
    actions = []
    lines = [
        f'{pname}: Select Tech Wrist Gadget ({pg + 1}/{total_pages}):',
        'Overcharges scale power = base + tier - 1 (max 9).',
    ]
    for idx, g in enumerate(chunk, 1):
        gid = str(g['gadget_id'])
        cost = gadget_point_cost(int(g['base_level']))
        rows.append(settings_page._clip_utf8(f"{idx}. {g['name']} (Lv{g['base_level']}, {cost} TP)", 64))
        actions.append(lambda k=gid: _begin_gadget(k))
        lines.append(f"{idx}. {g['name']} [Row {g['row']}]")

    if total_pages > 1:
        nxt = (pg + 1) % total_pages
        rows.append(f'{len(rows) + 1}. More Gadgets ({nxt + 1}/{total_pages}) >'[:64])
        actions.append(lambda c=int(cid), p=pname, g=guest_entry, np=nxt: open_gadget_select_menu(daemon, c, p, g, page=np))
    rows.append(f'{len(rows) + 1}. < Back to Forge Menu'[:64])
    actions.append(lambda c=int(cid), p=pname, g=guest_entry: open_forge_submenu(daemon, c, p, g))

    spec = settings_page._validate_spec({
        'button': 'Gadgets',
        'title': settings_page._clip_utf8('FORGE TECH WRIST GADGET', 40),
        'text': settings_page._wrap_desc(lines, width=44).replace('\u2014', '-')[:1990],
        'rows': rows,
        'back': 'Back',
    })
    return daemon.send_remote_menu(int(cid), spec, actions)


def open_frame_picker_menu(daemon, cid: int, pname: str, guest_entry: dict, page: int = 0) -> bool:
    """Workbench ModMenu chassis selector covering all 9 CHASSIS_FRAMES with cosmetic/implant/gadget submenus."""
    all_frames = ('armor', 'robe', 'blaster', 'pistol', 'vibroblade', 'shortsaber', 'lightsaber', 'implant', 'gadget')
    chunk_size = 3
    total_pages = max(1, (len(all_frames) + chunk_size - 1) // chunk_size)
    pg = int(page) % total_pages
    chunk = all_frames[pg * chunk_size:(pg + 1) * chunk_size]

    rows: list[str] = []
    actions = []
    lines = [f'{pname}: Select chassis family ({pg + 1}/{total_pages}):']
    for idx, fkey in enumerate(chunk, 1):
        fname = CHASSIS_FRAMES[fkey]['name']
        rows.append(settings_page._clip_utf8(f'{idx}. Forge {fname}', 64))
        if fkey == 'implant':
            actions.append(lambda c=int(cid), p=pname, g=guest_entry: open_implant_workbench_menu(daemon, c, p, g, page=0))
        elif fkey == 'gadget':
            actions.append(lambda c=int(cid), p=pname, g=guest_entry: open_gadget_select_menu(daemon, c, p, g, page=0))
        else:
            actions.append(lambda fk=fkey: open_cosmetic_select_menu(daemon, cid, pname, guest_entry, fk, page=0))
        lines.append(f'{idx}. {fname}')

    nxt = (pg + 1) % total_pages
    rows.append(f'{len(rows) + 1}. More Chassis ({nxt + 1}/{total_pages}) >'[:64])
    actions.append(lambda c=int(cid), p=pname, g=guest_entry, np=nxt: open_frame_picker_menu(daemon, c, p, g, page=np))
    rows.append(f'{len(rows) + 1}. < Back to Forge Menu'[:64])
    actions.append(lambda c=int(cid), p=pname, g=guest_entry: open_forge_submenu(daemon, c, p, g))

    spec = settings_page._validate_spec({
        'button': 'Chassis',
        'title': settings_page._clip_utf8('SELECT CHASSIS FAMILY', 40),
        'text': settings_page._wrap_desc(lines, width=44).replace('\u2014', '-')[:1990],
        'rows': rows,
        'back': 'Back',
    })
    return daemon.send_remote_menu(int(cid), spec, actions)


def open_reforge_menu(daemon, cid: int, pname: str, guest_entry: dict, page: int = 0) -> bool:
    """Workbench ModMenu page for Corruption Purifier & Socket Reforging (`CRAFT-6`)."""
    mgr = _craft_mgr(daemon)
    pkey = str(pname or '').strip().lower()
    v_mult = econ._daemon_price_multiplier(daemon)
    purify_cr = reforge_cost_for(v_mult, mode='purify')
    reforge_cr = reforge_cost_for(v_mult, mode='essence')

    with mgr.lock:
        mgr._load_unlocked()
        rec = mgr._ensure_crafter_unlocked(pname)
        cores = sum(int(v or 0) for v in (rec.get('salvage_cores') or {}).values())
        owned_ess = [k for k, v in (rec.get('essences') or {}).items() if int(v or 0) > 0 and k in AUGMENT_ESSENCES]
        forged = [
            dict(v) for v in (mgr.data.get('crafted_ledger') or {}).values()
            if isinstance(v, dict) and str(v.get('owner') or '').strip().lower() == pkey
        ]
    forged.sort(key=lambda r: str(r.get('craft_id') or ''))

    chunk_size = 3
    total_pages = max(1, (len(forged) + chunk_size - 1) // chunk_size)
    pg = int(page) % total_pages
    chunk = forged[pg * chunk_size:(pg + 1) * chunk_size]

    lines = [
        f'{pname} | Cores: {cores} | Essences: {len(owned_ess)}',
        f'Purify: {purify_cr}cr | Swap Essence: {reforge_cr}cr',
    ]
    rows: list[str] = []
    actions = []
    if not chunk:
        lines.append('No forged gear recorded yet.')
        rows.append('1. View Forge Chassis')
        actions.append(lambda: open_frame_picker_menu(daemon, cid, pname, guest_entry))
    else:
        for idx, led in enumerate(chunk, 1):
            rcid = str(led['craft_id'])
            fkey = _infer_frame_key_from_ledger(led)
            is_corr = bool((int(led.get('flags') or 0) & CRAFT_FLAG_CORRUPTED) or led.get('tier') == 'Corrupted')
            if is_corr:
                rows.append(settings_page._clip_utf8(f"{idx}. Purify {led.get('name', rcid)}", 64))
                actions.append(
                    lambda kcid=rcid, c=int(cid), p=pname, g=guest_entry, cur_pg=pg: (
                        daemon._say(mgr.reforge_crafted_item(daemon, g, p, kcid, mode='purify')[1]),
                        open_reforge_menu(daemon, c, p, g, page=cur_pg),
                    )
                )
            else:
                old_ess = str(led.get('essence_id') or '').strip().lower()
                cand_ess = next(
                    (ek for ek in owned_ess if ek != old_ess and fkey in AUGMENT_ESSENCES[ek]['families']),
                    '',
                )
                if cand_ess:
                    ename = AUGMENT_ESSENCES[cand_ess]['name'].replace(' Essence', '')
                    rows.append(settings_page._clip_utf8(f"{idx}. Reforge {rcid} -> {ename}", 64))
                    actions.append(
                        lambda kcid=rcid, ek=cand_ess, c=int(cid), p=pname, g=guest_entry, cur_pg=pg: (
                            daemon._say(mgr.reforge_crafted_item(daemon, g, p, kcid, mode='essence', new_essence_id=ek)[1]),
                            open_reforge_menu(daemon, c, p, g, page=cur_pg),
                        )
                    )
                else:
                    rows.append(settings_page._clip_utf8(f"{idx}. {rcid} (Need Essence)", 64))
                    actions.append(
                        lambda kcid=rcid, p=pname: daemon._say(
                            f"{p}: extract a compatible Essence via '!re <item>' to reforge {kcid}."
                        )
                    )
            lines.append(f"{idx}. {led.get('name', rcid)} [{rcid}]")

    if total_pages > 1:
        nxt = (pg + 1) % total_pages
        rows.append(f'{len(rows) + 1}. Next Page ({nxt + 1}/{total_pages}) >'[:64])
        actions.append(lambda c=int(cid), p=pname, g=guest_entry, np=nxt: open_reforge_menu(daemon, c, p, g, page=np))
    rows.append(f'{len(rows) + 1}. < Back to Forge Menu'[:64])
    actions.append(lambda c=int(cid), p=pname, g=guest_entry: open_forge_submenu(daemon, c, p, g))

    spec = settings_page._validate_spec({
        'button': 'Reforge',
        'title': settings_page._clip_utf8('REFORGE & PURIFY SOCKET', 40),
        'text': settings_page._wrap_desc(lines, width=44).replace('\u2014', '-')[:1990],
        'rows': rows,
        'back': 'Back',
    })
    return daemon.send_remote_menu(int(cid), spec, actions)


def open_forge_submenu(daemon, cid: int, pname: str, guest_entry: dict) -> bool:
    mgr = _craft_mgr(daemon)

    def _quick_craft_parts(fkey: str):
        for kind in CHASSIS_FRAMES[fkey]['parts']:
            _, msg, _ = mgr.craft_subcomponent(daemon, guest_entry, pname, kind)
            daemon._say(msg)
        open_forge_submenu(daemon, cid, pname, guest_entry)

    set_info = mgr.evaluate_player_set_bonuses(daemon, guest_entry, pname)
    active_txt = ', '.join(
        f"{s['planet']} {max(s['tiers'])}pc" for s in (set_info.get('active_sets') or ())
    ) or 'None'
    lines = [
        f'{pname}: craft modules, pick visual style, or reforge sockets.',
        f'Active Crafted Sets: {active_txt}',
    ]
    spec = settings_page._validate_spec({
        'button': 'Forge Menu',
        'title': 'FORGE // MODULAR SYNTHESIS',
        'text': settings_page._wrap_desc(lines, width=44).replace('\u2014', '-')[:1990],
        'rows': [
            '1. Assemble Lightsaber Parts (3-Part)',
            '2. Forge Lightsaber (Pick Style)',
            '3. Forge Armor / Robe / Blaster / Pistol',
            '4. Reforge Socket / Purify Corruption',
            '5. Back to Master Workbench',
        ],
        'back': 'Back',
    })
    return daemon.send_remote_menu(
        int(cid),
        spec,
        [
            lambda: _quick_craft_parts('lightsaber'),
            lambda: open_cosmetic_select_menu(daemon, cid, pname, guest_entry, 'lightsaber', page=0),
            lambda: open_frame_picker_menu(daemon, cid, pname, guest_entry, page=0),
            lambda: open_reforge_menu(daemon, cid, pname, guest_entry, page=0),
            lambda: open_workbench_menu(daemon, cid, pname, guest_entry),
        ],
    )


def open_gear_attune_menu(daemon, cid: int, pname: str, guest_entry: dict, page: int = 0) -> bool:
    """Workbench ModMenu page for Keyed Gear (`GEAR-3`, DIEGETIC-1 — no chat commands)."""
    mgr = _craft_mgr(daemon)
    summary = mgr.player_gear_attune_summary(daemon, guest_entry, pname)
    items = list(summary.get('items') or ())
    used = int(summary.get('used') or 0)
    cap = int(summary.get('cap') or 2)
    pkey = str(pname or '').strip().lower()

    chunk_size = 3
    total_pages = max(1, (len(items) + chunk_size - 1) // chunk_size)
    pg = int(page) % total_pages
    chunk = items[pg * chunk_size:(pg + 1) * chunk_size]

    lines = [
        f"Hero: {pname} (Lv {summary['level']})",
        f"Keyed Slots: {used}/{cap} keyed",
        f"Keying applies on short rest (120s OOC). Unkeying is instant.",
    ]
    rows: list[str] = []
    actions = []
    if not chunk:
        lines.append('No Masterwork or high-grade forged gear requires keying.')
        rows.append('1. View Gear Synthesis & Parts')
        actions.append(lambda: open_forge_submenu(daemon, cid, pname, guest_entry))
    else:
        for idx, led in enumerate(chunk, 1):
            cost = mgr._ledger_attune_cost(led)
            flags = int(led.get('flags') or 0)
            is_att = bool(led.get('attuned') or (flags & CRAFT_FLAG_ATTUNED))
            is_pend = str(led.get('pending_attune_by') or '').strip().lower() == pkey
            if is_att:
                tag = 'KEYED'
                rows.append(f"{idx}. Unkey {str(led.get('name') or led['craft_id'])[:30]} ({cost})"[:64])
                actions.append(
                    lambda kcid=str(led['craft_id']), c=int(cid), p=pname, g=guest_entry, cur_pg=pg: (
                        daemon._say_to_player(p, g, mgr.unattune_gear(daemon, g, p, kcid)[1]),
                        open_gear_attune_menu(daemon, c, p, g, page=cur_pg),
                    )
                )
            elif is_pend:
                tag = 'QUEUED'
                rows.append(f"{idx}. Cancel Queue: {str(led.get('name') or led['craft_id'])[:26]}"[:64])
                actions.append(
                    lambda kcid=str(led['craft_id']), c=int(cid), p=pname, g=guest_entry, cur_pg=pg: (
                        daemon._say_to_player(p, g, mgr.unattune_gear(daemon, g, p, kcid)[1]),
                        open_gear_attune_menu(daemon, c, p, g, page=cur_pg),
                    )
                )
            else:
                tag = 'UNKEYED'
                rows.append(f"{idx}. Key {str(led.get('name') or led['craft_id'])[:32]} ({cost} sl)"[:64])
                actions.append(
                    lambda kcid=str(led['craft_id']), c=int(cid), p=pname, g=guest_entry, cur_pg=pg: (
                        daemon._say_to_player(p, g, mgr.queue_gear_attune(daemon, g, p, kcid)[1]),
                        open_gear_attune_menu(daemon, c, p, g, page=cur_pg),
                    )
                )
            lines.append(f"{idx}. {led.get('name', led['craft_id'])} [{tag}, {cost} sl]")

    kit_cost = repair_cost_for(econ._daemon_price_multiplier(daemon))
    rows.append(settings_page._clip_utf8(f"{len(rows) + 1}. Buy Master Repair Kit ({kit_cost} cr)", 64))
    actions.append(lambda: daemon._say(mgr.buy_repair_kit(daemon, guest_entry, pname, 1)[1]))
    if total_pages > 1:
        nxt = (pg + 1) % total_pages
        rows.append(f"{len(rows) + 1}. Next Page ({nxt + 1}/{total_pages}) >"[:64])
        actions.append(lambda c=int(cid), p=pname, g=guest_entry, np=nxt: open_gear_attune_menu(daemon, c, p, g, page=np))
    else:
        rows.append(f"{len(rows) + 1}. < Back to Master Workbench"[:64])
        actions.append(lambda c=int(cid), p=pname, g=guest_entry: open_workbench_menu(daemon, c, p, g))

    spec = settings_page._validate_spec({
        'button': 'Keyed Gear',
        'title': f'KEYED GEAR ({used}/{cap} KEYED)'[:40],
        'text': settings_page._wrap_desc(lines, width=44).replace('—', '-')[:1990],
        'rows': rows,
        'back': 'Back',
    })
    return daemon.send_remote_menu(int(cid), spec, actions)


def open_workbench_menu(daemon, cid: int, pname: str, guest_entry: dict) -> bool:
    mgr = _craft_mgr(daemon)
    if pname.lower() in mgr.sessions:
        return open_synthesis_screen(daemon, cid, pname, guest_entry)
    open_orders = mgr.list_work_orders()
    with mgr.lock:
        mgr._load_unlocked()
        rec = mgr._ensure_crafter_unlocked(pname)
        mat_cnt = sum(int(l.get('qty') or 0) for l in rec['materials'])
        sub_cnt = len(rec['subcomponents'])
        kits = int(rec.get('repair_kits') or 0)
        specs = list(rec.get('specializations') or ())
        pkey = pname.lower()
        pend = len(mgr.data.get('pending_deliveries', {}).get(pkey) or ()) + int(
            (mgr.data.get('pending_payouts', {}).get(pkey) or 0) > 0
        )

    if gear_attune_enabled(daemon):
        ksum = mgr.player_gear_attune_summary(daemon, guest_entry, pname)
        row5_lbl = settings_page._clip_utf8(f"5. Keyed Gear ({ksum['used']}/{ksum['cap']} keyed) & Kits", 64)
        row5_cb = lambda c=int(cid), p=pname, g=guest_entry: open_gear_attune_menu(daemon, c, p, g, page=0)
    else:
        row5_lbl = settings_page._clip_utf8(
            f'5. Buy Master Repair Kit ({repair_cost_for(econ._daemon_price_multiplier(daemon))} cr)',
            64,
        )
        row5_cb = lambda: daemon._say(mgr.buy_repair_kit(daemon, guest_entry, pname, 1)[1])

    spec = settings_page._validate_spec({
        'button': 'Workbench',
        'title': 'MASTER WORKBENCH // SYNTHESIS',
        'text': settings_page._clip_utf8(
            f'{pname} | Specs:{len(specs)}/{MAX_SPECIALIZATIONS} Mats:{mat_cnt} Parts:{sub_cnt} Kits:{kits}\n'
            f'Choose station module or !craft help in chat:',
            2000,
        ),
        'rows': [
            '1. Gear Synthesis & Parts (Saber/Armor/Blaster)',
            settings_page._clip_utf8(f'2. Professions ({len(specs)}/{MAX_SPECIALIZATIONS} Specs)', 64),
            settings_page._clip_utf8(f'3. BoP Work Orders ({len(open_orders)} Open, Pend:{pend})', 64),
            '4. Bio-Chem & Ordnance Consumables',
            row5_lbl,
        ],
        'back': 'Close',
    })
    return daemon.send_remote_menu(
        int(cid),
        spec,
        [
            lambda: open_forge_submenu(daemon, cid, pname, guest_entry),
            lambda: open_specializations_menu(daemon, cid, pname, guest_entry),
            lambda: open_work_orders_menu(daemon, cid, pname, guest_entry),
            lambda: open_biochem_menu(daemon, cid, pname, guest_entry),
            row5_cb,
        ],
    )
