"""Player crafting actions (harvest, survey, craft, reverse engineer, repair)."""
from __future__ import annotations

import math
import time
from .. import conquest as conquest_mod
from .. import factions as factions_mod

from .catalog import (
    AUGMENT_ESSENCES,
    CHASSIS_FRAMES,
    CONSUMABLE_RECIPES,
    COSMETIC_VARIANTS,
    CRAFT_SPECIALIZATIONS,
    IMPRINTABLE_FEATS,
    MATERIAL_FAMILIES,
    MAX_HARVESTERS_PER_ACCOUNT,
    MAX_SPECIALIZATIONS,
    NODE_HARVEST_COOLDOWN_SEC,
    RAID_CATALYSTS,
    SPEC_RESPEC_COST,
)
from .menus import (
    open_synthesis_screen,
    open_workbench_menu,
)
from .rules_cosmetics import list_cosmetic_variants
from .rules_quality import (
    _player_crafting_skills,
    current_epoch_index,
    galaxy_survey_snapshot,
    roll_planet_survey,
)
from .world import _craft_mgr


def handle_harvester_command(daemon, speaker: str, guest_entry: dict, arg: str) -> None:
    mgr = _craft_mgr(daemon)
    parts = str(arg or '').strip().split()
    sub = parts[0].lower() if parts else 'status'
    if sub == 'buy':
        qty = int(parts[1]) if len(parts) >= 2 and parts[1].isdigit() else 1
        _, msg = mgr.buy_harvester_deed(daemon, guest_entry, speaker, qty)
        daemon._say(msg)
        return
    if sub == 'deploy':
        fam = parts[1].lower() if len(parts) >= 2 else ''
        _, msg, _ = mgr.deploy_harvester(daemon, guest_entry, speaker, fam)
        daemon._say(msg)
        return
    if sub == 'fuel':
        hid = parts[1] if len(parts) >= 2 and parts[1].lower() != 'tech' else ''
        use_t = any(p.lower() in ('tech', 'techparts', 'parts') for p in parts[1:])
        _, msg = mgr.fuel_harvester(daemon, guest_entry, speaker, hid, use_techparts=use_t)
        daemon._say(msg)
        return
    if sub == 'collect':
        hid = parts[1] if len(parts) >= 2 else ''
        _, msg = mgr.collect_harvester(daemon, speaker, hid)
        daemon._say(msg)
        return
    if sub == 'pack':
        hid = parts[1] if len(parts) >= 2 else ''
        _, msg = mgr.pack_harvester(daemon, speaker, hid)
        daemon._say(msg)
        return
    with mgr.lock:
        mgr._load_unlocked()
        rec = mgr._ensure_crafter_unlocked(speaker)
        deeds = int(rec.get('harvester_deeds') or 0)
        vault_u = sum(int(l.get('qty') or 0) for l in (mgr.data.get('harvester_vault', {}).get(speaker.lower()) or ()))
        owned = [h for h in mgr.data.get('harvesters') or () if str(h.get('owner') or '').lower() == speaker.lower()]
    desc = ', '.join(
        f"{h['harvester_id']}({h['planet']}/{h['family']}, F:{h['fuel_cycles_left']}, H:{sum(int(l.get('qty') or 0) for l in (h.get('hopper') or ()))})"
        for h in owned
    ) or 'none'
    daemon._say(
        f"[HARVESTER] {speaker} | Deeds: {deeds} | Vault: {vault_u}u | Rigs ({len(owned)}/{MAX_HARVESTERS_PER_ACCOUNT}): {desc}. "
        f"Use '!harvester buy|deploy|fuel|collect|pack'."
    )


def handle_node_harvest(daemon, cid: int, pname: str, guest_entry: dict, role: str, *, now_ts: float | None = None) -> bool:
    nodes = getattr(daemon, 'zone_craft_nodes', None) or {}
    rec = nodes.get(role)
    if not isinstance(rec, dict):
        return False
    ts = float(time.monotonic() if now_ts is None else now_ts)
    cool_until = float(rec.get('harvested_until') or 0.0)
    if ts < cool_until:
        wait_s = max(1, int(math.ceil(cool_until - ts)))
        daemon._say(f'[SURVEY] {pname}: Vein depleted — respawns in {wait_s}s.')
        return False
    mgr = _craft_mgr(daemon)
    planet = getattr(daemon.zone, 'planet', 'Dantooine') or 'Dantooine'
    epoch = current_epoch_index()
    stats = roll_planet_survey(mgr.server_seed, planet, epoch)
    qty = 2 if getattr(daemon.zone, 'kind', 'hub') in ('frontier', 'wilds', 'contested') else 1
    conquest_tag = ''
    cmgr = getattr(daemon, 'conquest_mgr', None)
    gmode = getattr(getattr(daemon, 'config', None), 'galaxy_mode', 'k1') or 'k1'
    if cmgr is not None and conquest_mod.is_contestable_zone(daemon.zone.zone_id, gmode)[0]:
        snap = cmgr.get_territory(daemon.zone.zone_id) or {}
        owner = str(snap.get('owner') or '').strip().lower()
        prec = daemon._ensure_player(pname, refresh_from_disk=True) if hasattr(daemon, '_ensure_player') else {}
        pfid = conquest_mod.player_primary_faction(prec)
        if owner and pfid == owner:
            cen = factions_mod.censure_record(prec, pfid)
            if cen.get('status') not in ('probation', 'excommunicated'):
                qty = max(qty + 1, int(math.ceil(qty * 1.15)))
                conquest_tag = f" [CONQUEST +15% YIELD: {conquest_mod.faction_short_name(owner)}]"
    ok, summary, _ = mgr.add_material_lot(pname, rec['family'], planet, stats, qty=qty)
    if not ok:
        daemon._say(f'[SURVEY] {summary}')
        return False
    rec['harvested_until'] = ts + NODE_HARVEST_COOLDOWN_SEC
    daemon._say(
        f"[HARVEST] {pname} mined {summary}{conquest_tag} | C:{stats['conductivity']} D:{stats['density']} "
        f"R:{stats['resonance']} S:{stats['stability']}"
    )
    return True


def handle_survey_command(daemon, speaker: str, guest_entry: dict, arg: str) -> None:
    mgr = _craft_mgr(daemon)
    snap = galaxy_survey_snapshot(mgr.server_seed)
    planet = getattr(daemon.zone, 'planet', 'Dantooine') or 'Dantooine'
    if arg.strip():
        q = arg.strip().lower()
        found = next((p for p in snap if q in p.lower()), None)
        if found:
            planet = found
    entry = snap.get(planet) or snap['Dantooine']
    st = entry['stats']
    best_p = max(snap.values(), key=lambda x: x['avg'])
    daemon._say(
        f"[SURVEY E{entry['epoch']}] {planet}: Cond={st['conductivity']} Dens={st['density']} "
        f"Res={st['resonance']} Stab={st['stability']} | Galaxy Peak: {best_p['planet']} ({best_p['peak_axis']})"
    )


def handle_craft_command(daemon, speaker: str, guest_entry: dict, arg: str, clients: list) -> None:
    mgr = _craft_mgr(daemon)
    parts = str(arg or '').strip().split()
    sub = parts[0].lower() if parts else ''
    cid = guest_entry.get('id') if isinstance(guest_entry, dict) else None

    if not sub or sub == 'menu':
        if cid is not None:
            if mgr.sessions.get(speaker.lower()):
                open_synthesis_screen(daemon, int(cid), speaker, guest_entry)
            else:
                open_workbench_menu(daemon, int(cid), speaker, guest_entry)
            return
        sub = 'bag'

    if sub in ('bag', 'status', 'mats'):
        with mgr.lock:
            mgr._load_unlocked()
            rec = mgr._ensure_crafter_unlocked(speaker)
            sp_txt = ', '.join(rec.get('specializations') or ()) or 'none'
            m_txt = ', '.join(f"{MATERIAL_FAMILIES[l['family']]['short']}x{l['qty']}" for l in rec['materials'][:5]) or 'none'
            s_txt = ', '.join(f"{s['sub_id']}(Q{s['quality']})" for s in rec['subcomponents'][:5]) or 'none'
            e_txt = ', '.join(f'{k}x{v}' for k, v in rec['essences'].items() if v > 0) or 'none'
            bp_txt = ', '.join(f'{k}x{v}' for k, v in rec['schematic_scrolls'].items() if v > 0) or 'none'
            key_txt = ', '.join(f'{k}x{v}' for k, v in rec['transponder_keys'].items() if v > 0) or 'none'
            daemon._say(
                f"[CRAFT BAG] {speaker} | Specs({len(rec.get('specializations') or ())}/2): {sp_txt} "
                f"| Mats: {m_txt} | Parts: {s_txt} | Ess: {e_txt} | Scrolls: {bp_txt} | Keys: {key_txt} | Kits: {rec['repair_kits']}"
            )
        return

    if sub in ('spec', 'prof', 'profession'):
        action = parts[1].lower() if len(parts) >= 2 else 'list'
        if action in ('learn', 'add') and len(parts) >= 3:
            _, msg = mgr.learn_specialization(daemon, guest_entry, speaker, parts[2])
            daemon._say(msg)
            return
        if action in ('drop', 'unlearn', 'remove') and len(parts) >= 3:
            _, msg = mgr.drop_specialization(daemon, guest_entry, speaker, parts[2])
            daemon._say(msg)
            return
        cur = mgr.get_specializations(speaker)
        cur_txt = ', '.join(cur) or 'none'
        avail = ', '.join(sorted(CRAFT_SPECIALIZATIONS))
        daemon._say(
            f"[SPEC] {speaker} ({len(cur)}/{MAX_SPECIALIZATIONS}): {cur_txt} | All: {avail}. "
            f"Use '!craft spec learn <id>' or '!craft spec drop <id>' ({SPEC_RESPEC_COST} cr)."
        )
        return

    if sub in ('order', 'orders', 'wo'):
        action = parts[1].lower() if len(parts) >= 2 else 'list'
        if action == 'list':
            orders = mgr.list_work_orders()
            if not orders:
                daemon._say('[WORK ORDER] No open BoP Work Orders. Post one via "!craft order post <frame> <catalyst> <fee>".')
                return
            summary = ' | '.join(
                f"{o['order_id']}:{o['customer']}->{o['frame_key']}+{o['catalyst_id']}({o['fee']}cr)"
                for o in orders[:5]
            )
            daemon._say(f'[WORK ORDERS] {summary}')
            return
        if action == 'post' and len(parts) >= 5:
            ess = None
            feat = None
            for tok in parts[5:]:
                tl = tok.lower()
                if tl in AUGMENT_ESSENCES:
                    ess = tl
                elif tl in IMPRINTABLE_FEATS:
                    feat = tl
            _, msg, _ = mgr.post_work_order(
                daemon, guest_entry, speaker, parts[2], parts[3], parts[4], essence_id=ess, feat_key=feat,
            )
            daemon._say(msg)
            return
        if action == 'claim' and len(parts) >= 3:
            ok, msg, _ = mgr.claim_work_order(speaker, parts[2], skills=_player_crafting_skills(daemon, speaker))
            daemon._say(msg)
            if ok and cid is not None:
                open_synthesis_screen(daemon, int(cid), speaker, guest_entry)
            return
        if action == 'cancel' and len(parts) >= 3:
            _, msg = mgr.cancel_work_order(daemon, guest_entry, speaker, parts[2])
            daemon._say(msg)
            return
        if action == 'collect':
            _, msg = mgr.collect_work_order_rewards(daemon, guest_entry, speaker)
            daemon._say(msg)
            return
        daemon._say(
            f"{speaker}: '!craft order [list | post <frame> <catalyst> <fee> | claim <id> | cancel <id> | collect]'"
        )
        return

    if sub in ('chem', 'biochem', 'consumable'):
        target = parts[1].lower() if len(parts) >= 2 else 'list'
        if target == 'list':
            items = ', '.join(f"{k}(T{v['tier']}:{v['craft_cost']}cr)" for k, v in CONSUMABLE_RECIPES.items())
            daemon._say(f"[BIOCHEM] {items}")
            return
        _, msg, _ = mgr.craft_consumable(daemon, guest_entry, speaker, target)
        daemon._say(msg)
        return

    if sub == 'learn' and len(parts) >= 2:
        _, msg = mgr.learn_schematic_scroll(speaker, parts[1])
        daemon._say(msg)
        return

    if sub == 'salvage' and len(parts) >= 2:
        _, msg = mgr.salvage_schematic_scroll(daemon, guest_entry, speaker, parts[1])
        daemon._say(msg)
        return

    if sub == 'key' and len(parts) >= 2:
        _, msg = mgr.craft_transponder_key(speaker, parts[1])
        daemon._say(msg)
        return

    if sub == 'part' and len(parts) >= 2:
        salv = parts[2] if len(parts) >= 3 else None
        _, msg, _ = mgr.craft_subcomponent(daemon, guest_entry, speaker, parts[1], salvage_tier=salv)
        daemon._say(msg)
        return

    if sub == 'cosmetics':
        fkey = parts[1].lower() if len(parts) >= 2 else 'lightsaber'
        variants = list_cosmetic_variants(fkey)
        if not variants:
            daemon._say(f"{speaker}: unknown frame '{fkey}' (options: {', '.join(sorted(CHASSIS_FRAMES))}).")
            return
        opts = ', '.join(f"{v['cosmetic_id']} ({v['label']})" for v in variants)
        daemon._say(f"[COSMETICS] {fkey}: {opts}")
        return

    if sub == 'reforge':
        if len(parts) < 3:
            daemon._say(f"{speaker}: Usage '!craft reforge <craft_id> <essence_id|purify> [salvage_core_t1..t3]'")
            return
        target_cid = parts[1]
        action_tok = parts[2].lower()
        salv = parts[3].lower() if len(parts) >= 4 else None
        if action_tok in ('purify', 'cleanse'):
            _, msg, _ = mgr.reforge_crafted_item(
                daemon, guest_entry, speaker, target_cid, mode='purify', salvage_tier=salv,
            )
        else:
            _, msg, _ = mgr.reforge_crafted_item(
                daemon, guest_entry, speaker, target_cid, mode='essence', new_essence_id=action_tok, salvage_tier=salv,
            )
        daemon._say(msg)
        return

    if sub in ('set', 'sets'):
        s_res = mgr.evaluate_player_set_bonuses(daemon, guest_entry, speaker)
        active = s_res.get('active_sets') or []
        if not active:
            counts = ', '.join(f'{k}:{v}' for k, v in (s_res.get('piece_counts') or {}).items()) or 'none'
            daemon._say(f"[CRAFT SETS] {speaker}: no 2pc/4pc planetary synergies active (equipped pieces: {counts}).")
            return
        desc = ' | '.join(f"{s['planet']} ({s['count']}pc -> {'/'.join(str(t) + 'pc' for t in s['tiers'])})" for s in active)
        daemon._say(f"[CRAFT SETS] {speaker}: {desc}")
        return

    if sub == 'start' and len(parts) >= 2:
        fkey = parts[1].lower()
        cat = None
        ess = None
        feat = None
        cos_id = None
        valid_cos = COSMETIC_VARIANTS.get(fkey) or {}
        for tok in parts[2:]:
            tl = tok.lower()
            if tl in RAID_CATALYSTS:
                cat = tl
            elif tl in AUGMENT_ESSENCES:
                ess = tl
            elif tl in IMPRINTABLE_FEATS:
                feat = tl
            elif tl in valid_cos:
                cos_id = tl
        ok, msg, _ = mgr.start_synthesis_session(
            speaker, fkey, catalyst_id=cat, essence_id=ess, feat_key=feat, cosmetic_id=cos_id,
            skills=_player_crafting_skills(daemon, speaker),
        )
        daemon._say(msg)
        if ok and cid is not None:
            open_synthesis_screen(daemon, int(cid), speaker, guest_entry)
        return

    if sub in ('step', 'act') and len(parts) >= 2:
        ok, msg, _ = mgr.advance_synthesis_session(daemon, guest_entry, speaker, parts[1])
        daemon._say(msg)
        return

    if sub in ('abort', 'cancel', 'quit'):
        _, msg = mgr.abort_synthesis_session(speaker)
        daemon._say(msg)
        return

    if sub in ('harvester', 'harvesters', 'harv'):
        handle_harvester_command(daemon, speaker, guest_entry, ' '.join(parts[1:]))
        return

    if sub == 'buykit':
        qty = int(parts[1]) if len(parts) >= 2 and parts[1].isdigit() else 1
        _, msg = mgr.buy_repair_kit(daemon, guest_entry, speaker, qty)
        daemon._say(msg)
        return

    daemon._say(
        f"{speaker}: '!craft [menu | bag | spec | order | chem | part <kind> | start <frame> [feat] | step <act> | buykit]'"
    )


def handle_re_command(daemon, speaker: str, guest_entry: dict, arg: str) -> None:
    mgr = _craft_mgr(daemon)
    _, msg = mgr.reverse_engineer_item(daemon, guest_entry, speaker, arg)
    daemon._say(msg)


def handle_repair_command(daemon, speaker: str, guest_entry: dict, arg: str) -> None:
    mgr = _craft_mgr(daemon)
    _, msg = mgr.repair_crafted_item(daemon, guest_entry, speaker, arg.strip() or None)
    daemon._say(msg)
