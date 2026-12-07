"""MMO End-Game Raids, Multi-Path Account Attunement (RAID-1), Non-BiS Rewards (RAID-2), and Ops Groups (GROUP-1)."""
from __future__ import annotations

import json
import os
from pathlib import Path
import random
import threading

from . import cluster_store as store_mod, factions as factions_mod, mmo_crafting as craft_mod, mmo_economy as econ


RAID_ZONE_TO_KEY: dict[str, str] = {
    'raid_leviathan': 'leviathan',
    'raid_star_forge': 'star_forge',
    'raid_ravager': 'ravager',
    'raid_trayus': 'trayus',
    'raid_revan': 'revan',
}

RAID_KEY_TO_ZONE: dict[str, str] = {v: k for k, v in RAID_ZONE_TO_KEY.items()}

RAID_ATTUNEMENT_SPECS: dict[str, dict] = {
    'leviathan': {
        'key': 'leviathan',
        'zone_id': 'raid_leviathan',
        'title': 'Interdictor Leviathan',
        'key_id': 'transponder_leviathan',
        'key_name': 'Hyperspace Transponder: Leviathan',
        'core_tier': 'salvage_core_t2',
        'prereq_echo': None,
    },
    'star_forge': {
        'key': 'star_forge',
        'zone_id': 'raid_star_forge',
        'title': 'The Star Forge',
        'key_id': 'transponder_star_forge',
        'key_name': 'Hyperspace Transponder: Star Forge',
        'core_tier': 'salvage_core_t2',
        'prereq_echo': None,
    },
    'ravager': {
        'key': 'ravager',
        'zone_id': 'raid_ravager',
        'title': 'The Ravager',
        'key_id': 'transponder_ravager',
        'key_name': 'Hyperspace Transponder: Ravager',
        'core_tier': 'salvage_core_t2',
        'prereq_echo': 'star_forge',
    },
    'trayus': {
        'key': 'trayus',
        'zone_id': 'raid_trayus',
        'title': 'Malachor V - Trayus Core',
        'key_id': 'transponder_trayus',
        'key_name': 'Hyperspace Transponder: Trayus Core',
        'core_tier': 'salvage_core_t2',
        'prereq_echo': 'ravager',
    },
    'revan': {
        'key': 'revan',
        'zone_id': 'raid_revan',
        'title': 'Korriban Secret Tomb (Revan)',
        'key_id': 'transponder_revan',
        'key_name': 'Apex Hyperspace Transponder: Revan',
        'core_tier': 'salvage_core_t3',
        'prereq_echo': 'all_echoes',
    },
}

RAID_KEY_ALIASES: dict[str, str] = {
    'lev': 'leviathan',
    'leviathan': 'leviathan',
    'raid_leviathan': 'leviathan',
    'sf': 'star_forge',
    'starforge': 'star_forge',
    'star_forge': 'star_forge',
    'raid_star_forge': 'star_forge',
    'rav': 'ravager',
    'ravager': 'ravager',
    'raid_ravager': 'ravager',
    'trayus': 'trayus',
    'malachor': 'trayus',
    'raid_trayus': 'trayus',
    'revan': 'revan',
    'apex': 'revan',
    'raid_revan': 'revan',
}

ALL_ECHO_KEYS: tuple[str, ...] = ('star_forge', 'ravager', 'malachor', 'rift')


def raid_key_for_zone(zone_id: str) -> str | None:
    return RAID_ZONE_TO_KEY.get(str(zone_id or '').strip().lower())


def resolve_raid_key(query: str) -> str | None:
    clean = str(query or '').strip().lower().replace('-', '_').replace(' ', '_')
    if not clean:
        return None
    if clean in RAID_ATTUNEMENT_SPECS:
        return clean
    return RAID_KEY_ALIASES.get(clean)


def evaluate_attunement(prec: dict | None, raid_key: str) -> dict:
    """Evaluate account-wide attunement status and next unlock paths for `raid_key`."""
    spec = RAID_ATTUNEMENT_SPECS.get(str(raid_key or '').strip().lower())
    if spec is None:
        return {
            'unlocked': True,
            'source': 'non_raid',
            'faction_ok': True,
            'fp_ok': True,
            'prereq_ok': True,
            'missing_summary': '',
            'paths': [],
        }

    p = prec if isinstance(prec, dict) else {}
    persisted = {str(x).strip().lower() for x in (p.get('raid_attunements') or ()) if x}
    echoes = {str(x).strip().lower() for x in (p.get('revan_echoes') or ()) if x}
    rkey = spec['key']

    if rkey in persisted:
        return {
            'unlocked': True,
            'source': 'persisted',
            'faction_ok': True,
            'fp_ok': True,
            'prereq_ok': True,
            'missing_summary': '',
            'paths': ['Unlocked (Account-Wide)'],
        }

    prereq_echo = spec['prereq_echo']
    if rkey == 'revan':
        all_4 = set(ALL_ECHO_KEYS).issubset(echoes)
        missing_echoes = [k for k in ALL_ECHO_KEYS if k not in echoes]
        return {
            'unlocked': all_4,
            'source': 'revan_echoes' if all_4 else '',
            'faction_ok': False,
            'fp_ok': all_4,
            'prereq_ok': all_4,
            'missing_summary': (
                f"Need Revan Echoes ({', '.join(missing_echoes)}) OR Apex Transponder Key ('!craft key revan')"
                if not all_4
                else ''
            ),
            'paths': [
                f"Revan Echoes ({4 - len(missing_echoes)}/4)",
                "Craft Apex Transponder Key ('!craft key revan')",
            ],
        }

    if prereq_echo == 'star_forge':
        prereq_ok = ('star_forge' in echoes) or int(p.get('raid_clears') or 0) >= 1
    elif prereq_echo == 'ravager':
        prereq_ok = ('ravager' in echoes) or ('star_forge' in echoes)
    else:
        prereq_ok = True

    hidden_done = [str(f).strip().lower() for f in (p.get('hidden_completed') or ()) if f]
    faction_ok = False
    for fid in hidden_done:
        if factions_mod.can_access_faction_feature(p, fid, min_rep=250)[0]:
            faction_ok = True
            break

    fp_ok = bool(p.get('fp_enclave_mastery')) or int(p.get('flashpoint_clears') or 0) >= 1
    unlocked = bool(prereq_ok and (faction_ok or fp_ok))

    missing_parts = []
    if not prereq_ok:
        missing_parts.append(f"clear {prereq_echo} echo")
    if not (faction_ok or fp_ok):
        missing_parts.append("fp_enclave mastery OR Faction Rank 2+Hidden")
    missing_summary = ' & '.join(missing_parts) + f" (or '!craft key {rkey}')" if missing_parts else ''

    src = ''
    if unlocked:
        src = 'faction_arc' if faction_ok else 'flashpoint_mastery'
    return {
        'unlocked': unlocked,
        'source': src,
        'faction_ok': bool(prereq_ok and faction_ok),
        'fp_ok': bool(prereq_ok and fp_ok),
        'prereq_ok': prereq_ok,
        'missing_summary': missing_summary,
        'paths': [
            'Faction Rank 2 (250+ rep) + Hidden Quest',
            'Flashpoint Enclave Stage 4 Mastery',
            f"Craft & bind Transponder Key ('!craft key {rkey}')",
        ],
    }


def grant_attunement(daemon, pname: str, raid_key: str, *, source: str = 'key') -> bool:
    """Persist account-wide attunement for `raid_key` onto `players.json` atomically."""
    spec = RAID_ATTUNEMENT_SPECS.get(str(raid_key or '').strip().lower())
    if spec is None or not pname:
        return False
    prec = daemon._ensure_player(pname, refresh_from_disk=True, mark_dirty=True)
    att = list(prec.get('raid_attunements') or ())
    rkey = spec['key']
    added = rkey not in att
    if added:
        att.append(rkey)
        prec['raid_attunements'] = sorted(set(att))
        daemon._dirty_players.add(pname)
        daemon._save_players()
    return added


def ensure_attunement_persisted(daemon, pname: str, raid_key: str) -> dict:
    """Evaluate attunement and persist earned Faction/FP/Echo unlocks into `raid_attunements`."""
    prec = daemon._ensure_player(pname, refresh_from_disk=True)
    ev = evaluate_attunement(prec, raid_key)
    if ev['unlocked'] and ev['source'] != 'persisted':
        grant_attunement(daemon, pname, raid_key, source=ev['source'])
    return ev


def use_transponder_key(daemon, pname: str, query: str) -> tuple[bool, str]:
    """Atomically consume one crafted Hyperspace Transponder Key and unlock its raid tier."""
    rkey = resolve_raid_key(query)
    if rkey is None:
        opts = ', '.join(RAID_ATTUNEMENT_SPECS.keys())
        return False, f"{pname}: unknown raid '{query}'. Options: {opts}."
    spec = RAID_ATTUNEMENT_SPECS[rkey]
    prec = daemon._ensure_player(pname, refresh_from_disk=True)
    if rkey in {str(x).lower() for x in (prec.get('raid_attunements') or ())}:
        return False, f"{pname}: already attuned to {spec['title']} (key saved)."

    cmgr = getattr(daemon, 'craft_mgr', None)
    if cmgr is None:
        return False, f"{pname}: crafting manager unavailable."

    with cmgr.lock:
        cmgr._load_unlocked()
        rec = cmgr._ensure_crafter_unlocked(pname)
        keys = rec['transponder_keys']
        have = int(keys.get(rkey) or 0)
        if have < 1:
            return False, f"{pname}: no {spec['key_name']} held. Craft one with '!craft key {rkey}'."
        if have == 1:
            keys.pop(rkey, None)
        else:
            keys[rkey] = have - 1
        cmgr._save_unlocked()
        try:
            grant_attunement(daemon, pname, rkey, source='transponder_key')
        except Exception:
            keys[rkey] = have
            cmgr._save_unlocked()
            raise

    return True, f"[RAID ATTUNED] {pname} bound {spec['key_name']} — {spec['title']} permanently unlocked!"


def check_raid_attunement_gate(daemon, dest_zone_id: str, speaker: str, actor_c, names=None) -> tuple[bool, str]:
    """Return `(blocked, msg)` when `enforce_raid_attunement` is enabled and any hero lacks attunement."""
    cfg = getattr(daemon, 'config', None)
    if not getattr(cfg, 'enforce_raid_attunement', False):
        return False, ''
    rkey = raid_key_for_zone(dest_zone_id)
    if rkey is None:
        return False, ''
    spec = RAID_ATTUNEMENT_SPECS[rkey]
    check_names = list(names or ()) or [speaker]
    missing: list[str] = []
    for pname in check_names:
        if not pname:
            continue
        ev = ensure_attunement_persisted(daemon, pname, rkey)
        if not ev['unlocked']:
            missing.append(f"{pname}: {ev['missing_summary']}")
    if not missing:
        return False, ''
    msg = f"[RAID ATTUNE] {spec['title']} locked for {'; '.join(missing)}. Use '!attune {rkey}'."
    return True, msg


def format_attunement_status(daemon, pname: str, query: str = '') -> str:
    prec = daemon._ensure_player(pname, refresh_from_disk=True)
    rkey = resolve_raid_key(query) if query.strip() else None
    if query.strip() and rkey is None:
        return f"{pname}: unknown raid '{query}'. Options: {', '.join(RAID_ATTUNEMENT_SPECS)}."
    if rkey is not None:
        spec = RAID_ATTUNEMENT_SPECS[rkey]
        ev = ensure_attunement_persisted(daemon, pname, rkey)
        cmgr = getattr(daemon, 'craft_mgr', None)
        keys = 0
        if cmgr is not None:
            with cmgr.lock:
                cmgr._load_unlocked()
                keys = int(cmgr._ensure_crafter_unlocked(pname)['transponder_keys'].get(rkey) or 0)
        state = f"UNLOCKED ({ev['source']})" if ev['unlocked'] else f"LOCKED ({ev['missing_summary']})"
        return f"[ATTUNE {rkey.upper()}] {spec['title']}: {state} | Keys held: {keys}"

    bits = []
    for rk, spec in RAID_ATTUNEMENT_SPECS.items():
        ev = ensure_attunement_persisted(daemon, pname, rk)
        bits.append(f"{rk}:{'OK' if ev['unlocked'] else 'LOCK'}")
    return f"[ATTUNE] {pname}: {' | '.join(bits)} | Use '!attune <raid>' or '!attune use <raid>'."


# ---------------------------------------------------------------------------
# RAID-2: Non-BiS Raid Drops (BoP Catalysts, Tradeable Schematics, Trophies)
# ---------------------------------------------------------------------------

RAID_SCHEMATIC_IDS: dict[str, str] = {
    f'blueprint_{slug}': slug for slug in craft_mod.VARIANT_SCHEMATICS
}

ALL_RAID_SCHEMATIC_IDS: tuple[str, ...] = tuple(RAID_SCHEMATIC_IDS.keys())

RAID_REWARD_TABLES: dict[str, dict] = {
    'fp_enclave': {
        'physical_k1': ('g_w_lghtsbr01', 'g_w_sbrcrstl02'),
        'physical_k2': ('g_w_lghtsbr01', 'u_l_crys_02'),
        'catalysts': (),
        'salvage_core': 'salvage_core_t2',
        'schematics_pool': ('blueprint_sun_crusher_saber', 'blueprint_czerka_ion_carbine'),
        'trophy': 'Archon Vaelor Holocron',
        'title': 'Enclave Breacher',
        'grants_fp_mastery': True,
    },
    'raid_leviathan': {
        'physical_k1': ('g_w_vbroswrd03', 'g_w_dsrptpstl001'),
        'physical_k2': ('w_melee_10', 'w_blaste_10'),
        'catalysts': (('star_forge_alloy', 1),),
        'salvage_core': 'salvage_core_t2',
        'schematics_pool': ('blueprint_mandalorian_beskargam', 'blueprint_czerka_ion_carbine'),
        'trophy': 'Leviathan Bridge Emblem',
        'title': 'Leviathan Raider',
    },
    'raid_star_forge': {
        'physical_k1': ('g_a_kghtrobe01', 'g_w_rptnblstr01'),
        'physical_k2': ('a_robe_05', 'w_blaste_05'),
        'catalysts': (('star_forge_alloy', 1),),
        'salvage_core': 'salvage_core_t3',
        'schematics_pool': ('blueprint_sun_crusher_saber', 'blueprint_mandalorian_beskargam'),
        'trophy': 'Malak Mask Pedestal',
        'title': 'Forgebreaker',
    },
    'raid_star_forge_hm': {
        'physical_k1': ('g_a_kghtrobe01', 'g_w_sbrcrstl16'),
        'physical_k2': ('a_robe_05', 'u_l_crys_10'),
        'catalysts': (('star_forge_alloy', 1), ('nihilus_void_essence', 1)),
        'salvage_core': 'salvage_core_t3',
        'schematics_pool': ('blueprint_sun_crusher_saber', 'blueprint_arc_caster_robe'),
        'trophy': 'Star Forge Crucible Crest',
        'title': 'Crucible Conqueror',
    },
    'raid_ravager': {
        'physical_k1': ('g_a_class7001', 'g_w_sbrcrstl16'),
        'physical_k2': ('a_heavy_06', 'u_l_crys_10'),
        'catalysts': (('nihilus_void_essence', 1),),
        'salvage_core': 'salvage_core_t3',
        'schematics_pool': ('blueprint_arc_caster_robe', 'blueprint_mandalorian_beskargam'),
        'trophy': 'Ravager Holocron',
        'title': 'Void-Slayer',
    },
    'raid_trayus': {
        'physical_k1': ('g_w_lghtsbr04', 'g_w_sbrcrstl02'),
        'physical_k2': ('g_w_lghtsbr04', 'u_l_crys_02'),
        'catalysts': (('malachor_conduit', 1),),
        'salvage_core': 'salvage_core_t3',
        'schematics_pool': ('blueprint_arc_caster_robe', 'blueprint_czerka_ion_carbine'),
        'trophy': 'Trayus Storm Core',
        'title': 'Echo of Malachor',
    },
    'raid_revan': {
        'physical_k1': ('g_a_kghtrobe01', 'g_w_lghtsbr04', 'g_w_sbrcrstl16'),
        'physical_k2': ('a_robe_05', 'g_w_lghtsbr04', 'u_l_crys_10'),
        'catalysts': (('star_forge_alloy', 1), ('nihilus_void_essence', 1), ('malachor_conduit', 1)),
        'salvage_core': 'salvage_core_t3',
        'schematics_pool': ALL_RAID_SCHEMATIC_IDS,
        'trophy': 'Revan Reborn Mask Shrine',
        'title': 'Bane of the Revanchist',
    },
}

WORLD_BOSS_NON_BIS_LOOT_K1: tuple[tuple[str, str], ...] = (
    ('g_w_lghtsbr01', 'Enclave Lightsaber Chassis'),
    ('g_w_sbrcrstl02', 'Damind Saber Crystal'),
    ('g_w_sbrcrstl16', 'Velmorite Saber Crystal'),
    ('g_a_kghtrobe01', 'Jedi Knight Robe Chassis'),
    ('g_a_class8001', 'Battle Armor Plate Chassis'),
    ('g_w_dsrptpstl001', 'Disruptor Pistol Chassis'),
)

WORLD_BOSS_NON_BIS_LOOT_K2: tuple[tuple[str, str], ...] = (
    ('g_w_lghtsbr01', 'Enclave Lightsaber Chassis'),
    ('u_l_crys_02', 'Damind Focusing Crystal'),
    ('u_l_crys_10', 'Upari Saber Crystal'),
    ('a_robe_05', 'Jedi Master Tunic Chassis'),
    ('a_heavy_10', 'Matrix Battle Armor Chassis'),
    ('w_blaste_10', 'Mandalorian Disintegrator Chassis'),
)


def resolve_schematic_id(query: str) -> str | None:
    low = str(query or '').strip().lower()
    if low in RAID_SCHEMATIC_IDS:
        return low
    if not low.startswith('blueprint_') and f'blueprint_{low}' in RAID_SCHEMATIC_IDS:
        return f'blueprint_{low}'
    for bp_id, slug in RAID_SCHEMATIC_IDS.items():
        spec = craft_mod.VARIANT_SCHEMATICS.get(slug) or {}
        if low and (low in bp_id or low in str(spec.get('name') or '').lower()):
            return bp_id
    return None


def _record_trophy_and_title(prec: dict, trophy: str, title: str, *, grants_fp_mastery: bool = False) -> None:
    if trophy:
        trophies = list(prec.get('raid_trophies') or ())
        if trophy not in trophies:
            trophies.append(trophy)
            prec['raid_trophies'] = trophies
    if title:
        titles = list(prec.get('raid_titles') or ())
        if title not in titles:
            titles.append(title)
            prec['raid_titles'] = titles
    if grants_fp_mastery:
        prec['fp_enclave_mastery'] = True
        att = list(prec.get('raid_attunements') or ())
        for base_rkey in ('leviathan', 'star_forge'):
            if base_rkey not in att:
                att.append(base_rkey)
        prec['raid_attunements'] = sorted(set(att))


def award_raid_rewards(daemon, guest_entry: dict, gname: str, encounter_key: str, *, rng=None) -> dict:
    """Grant non-BiS chassis, BoP Catalysts, tradeable Schematic scroll, Trophy, and Title."""
    tbl = RAID_REWARD_TABLES.get(str(encounter_key or '').strip().lower()) or RAID_REWARD_TABLES['fp_enclave']
    gid = str(getattr(getattr(daemon, 'zone', None), 'game_id', 'k1') or 'k1').lower()
    phys_items = tuple(tbl['physical_k2'] if gid == 'k2' else tbl['physical_k1'])
    cid = (guest_entry or {}).get('id')
    tref = str(int(cid)) if cid is not None else gname

    for tpl in phys_items:
        if not econ.is_raid_restricted(tpl):
            daemon._give_item_to_guest(tref, tpl)

    r_rng = rng or getattr(daemon, 'rng', None) or random.Random(7)
    pool = tuple(tbl.get('schematics_pool') or ALL_RAID_SCHEMATIC_IDS)
    bp_id = r_rng.choice(pool) if pool else None

    cmgr = getattr(daemon, 'craft_mgr', None)
    cats_granted = []
    if cmgr is not None:
        core_tier = str(tbl.get('salvage_core') or 'salvage_core_t2')
        cmgr.grant_salvage_core(gname, core_tier, 1)
        for cat_id, qty in (tbl.get('catalysts') or ()):
            cmgr.grant_catalyst(gname, cat_id, qty)
            cats_granted.append(cat_id)
        if bp_id and hasattr(cmgr, 'grant_schematic_scroll'):
            cmgr.grant_schematic_scroll(gname, bp_id, 1)

    prec = daemon._ensure_player(gname, mark_dirty=True)
    _record_trophy_and_title(
        prec,
        str(tbl.get('trophy') or ''),
        str(tbl.get('title') or ''),
        grants_fp_mastery=bool(tbl.get('grants_fp_mastery')),
    )
    uniques = list(prec.get('uniques_earned') or [])
    for tpl in phys_items:
        if tpl not in uniques:
            uniques.append(tpl)
    prec['uniques_earned'] = uniques
    daemon._dirty_players.add(gname)

    return {
        'items': phys_items,
        'catalysts': tuple(cats_granted),
        'schematic': bp_id,
        'trophy': str(tbl.get('trophy') or ''),
        'title': str(tbl.get('title') or ''),
    }


def award_world_boss_rewards(daemon, guest_entry: dict, gname: str, *, rng=None) -> dict:
    """Grant World Boss non-BiS chassis/crystal, tradeable Schematic scroll, Trophy, and materials."""
    r_rng = rng or getattr(daemon, 'rng', None) or random.Random(11)
    gid = str(getattr(getattr(daemon, 'zone', None), 'game_id', 'k1') or 'k1').lower()
    table = WORLD_BOSS_NON_BIS_LOOT_K2 if gid == 'k2' else WORLD_BOSS_NON_BIS_LOOT_K1
    loot_tpl, loot_label = r_rng.choice(table)
    cid = (guest_entry or {}).get('id')
    tref = str(int(cid)) if cid is not None else gname
    if not econ.is_raid_restricted(loot_tpl):
        daemon._give_item_to_guest(tref, loot_tpl)

    bp_id = r_rng.choice(ALL_RAID_SCHEMATIC_IDS)
    cmgr = getattr(daemon, 'craft_mgr', None)
    planet = getattr(getattr(daemon, 'zone', None), 'planet', 'Dantooine') or 'Dantooine'
    if cmgr is not None:
        cmgr.grant_salvage_core(gname, 'salvage_core_t2', 1)
        sv = craft_mod.roll_planet_survey(cmgr.server_seed, planet, craft_mod.current_epoch_index())
        cmgr.add_material_lot(gname, 'crystal', planet, sv, 2)
        if hasattr(cmgr, 'grant_schematic_scroll'):
            cmgr.grant_schematic_scroll(gname, bp_id, 1)

    boss_name = str((getattr(daemon, 'boss', None) or {}).get('name') or f'{planet} Apex')
    trophy = 'Krayt Skull' if planet.lower() == 'tatooine' else f'{boss_name} Trophy'
    prec = daemon._ensure_player(gname, mark_dirty=True)
    _record_trophy_and_title(prec, trophy, '')
    daemon._dirty_players.add(gname)

    return {
        'item': loot_tpl,
        'label': loot_label,
        'schematic': bp_id,
        'trophy': trophy,
    }


# ---------------------------------------------------------------------------
# GROUP-1: 8-12 Player Multi-Squad Ops Raid Groups
# ---------------------------------------------------------------------------

MAX_OPS_SQUADS = 3
MAX_OPS_MEMBERS = 12
OPS_CPP_PARTY_OFFSET = 10000


class OpsGroupManager:
    """Manages 2-3 linked !party squads (up to 12 players) inside open raid arenas."""

    def __init__(self, server_dir: Path, lock: threading.RLock | None = None, *, cluster_store=None):
        self.server_dir = Path(server_dir)
        self.lock = lock if lock is not None else threading.RLock()
        self.cluster_store = (
            cluster_store
            if cluster_store is not None
            else store_mod.ClusterStore(self.server_dir, lock=self.lock, keep_open=False)
        )
        self.groups: dict[int, dict] = {}
        self.invites: dict[str, int] = {}
        self._next_ops_id = 1
        self._load()

    def _path(self) -> Path:
        return self.server_dir / 'ops_groups.json'

    def _load_unlocked(self) -> None:
        if self.cluster_store.lock is self.lock:
            groups, invites, next_id = self.cluster_store.load_ops_groups_unlocked()
        else:
            groups, invites, next_id = self.cluster_store.load_ops_groups()
        self.groups = groups
        self.invites = invites
        self._next_ops_id = max(1, int(next_id or 1))

    def _load(self) -> None:
        with self.lock:
            self._load_unlocked()

    def _save_unlocked(self) -> None:
        if self.cluster_store.lock is self.lock:
            self.cluster_store.save_ops_groups_unlocked(self.groups, self.invites, self._next_ops_id)
        else:
            self.cluster_store.save_ops_groups(self.groups, self.invites, self._next_ops_id)

    def _save(self) -> None:
        with self.lock:
            self._save_unlocked()

    @staticmethod
    def is_raid_zone(daemon) -> bool:
        return str(getattr(getattr(daemon, 'zone', None), 'kind', '') or '').strip().lower() == 'raid'

    @staticmethod
    def members_of(ops: dict | None) -> list[str]:
        if not isinstance(ops, dict):
            return []
        out: list[str] = []
        for sq in ops.get('squads') or ():
            for m in sq or ():
                if m not in out:
                    out.append(m)
        return out

    def _ops_of_unlocked(self, pname: str) -> dict | None:
        low = str(pname or '').strip().lower()
        if not low:
            return None
        for ops in self.groups.values():
            for m in self.members_of(ops):
                if m.lower() == low:
                    return ops
        return None

    def ops_of(self, pname: str) -> dict | None:
        with self.lock:
            self._load_unlocked()
            return self._ops_of_unlocked(pname)

    def same_ops(self, p1: str, p2: str) -> bool:
        with self.lock:
            self._load_unlocked()
            o1 = self._ops_of_unlocked(p1)
            o2 = self._ops_of_unlocked(p2)
            return bool(o1 and o2 and o1['id'] == o2['id'])

    def effective_cpp_party_id(self, daemon, pname: str, base_party_id: int) -> int:
        if not self.is_raid_zone(daemon):
            return int(base_party_id or 0)
        ops = self.ops_of(pname)
        if ops is not None:
            return OPS_CPP_PARTY_OFFSET + int(ops['id'])
        return int(base_party_id or 0)

    def blocks_ai_mercenaries(self, pname: str) -> bool:
        ops = self.ops_of(pname)
        return bool(ops is not None and len(self.members_of(ops)) > 4)

    def _prune_deleted_invites(self) -> None:
        self.invites = {k: oid for k, oid in self.invites.items() if oid in self.groups}

    def _create_unlocked(self, daemon, speaker: str) -> tuple[bool, str]:
        existing = self._ops_of_unlocked(speaker)
        if existing is not None:
            mems = self.members_of(existing)
            return False, f"{speaker}: already in Ops #{existing['id']} ({len(mems)}/{MAX_OPS_MEMBERS})."
        party = daemon._party_of(speaker)
        squad1 = list(party.get('members') or ())[:4] if party else [speaker]
        if speaker not in squad1:
            squad1.insert(0, speaker)
        oid = self._next_ops_id
        self._next_ops_id += 1
        ops = {
            'id': oid,
            'leader': speaker,
            'zone_id': str(getattr(daemon.zone, 'zone_id', '') or ''),
            'squads': [squad1[:4]],
        }
        self.groups[oid] = ops
        inv_drop = [k for k in self.invites if k.lower() == speaker.lower()]
        for k in inv_drop:
            self.invites.pop(k, None)
        self._save_unlocked()
        return True, f"[OPS #{oid}] {speaker} formed Ops Raid Group ({len(squad1)}/{MAX_OPS_MEMBERS}, 1/{MAX_OPS_SQUADS} squads)."

    def create(self, daemon, speaker: str) -> tuple[bool, str]:
        if not self.is_raid_zone(daemon):
            return (
                False,
                f"{speaker}: Ops Raid Groups (!ops) can only be formed inside open raid arenas (!party stays 4/4 here).",
            )
        with self.lock:
            self._load_unlocked()
            return self._create_unlocked(daemon, speaker)

    def invite(self, daemon, speaker: str, target_query: str, clients) -> tuple[bool, str]:
        if not self.is_raid_zone(daemon):
            return (
                False,
                f"{speaker}: Ops Raid Groups (!ops) can only be formed inside open raid arenas (!party stays 4/4 here).",
            )
        q = str(target_query or '').strip()
        if not q:
            return False, f"{speaker}: usage '!ops invite <player>'."
        target_c = daemon._find_guest_by_name(clients, q) if hasattr(daemon, '_find_guest_by_name') else None
        if not target_c:
            return False, f"{speaker}: no connected player matching '{q}'."
        tname = ((target_c.get('guest') or {}).get('name') or target_c.get('name') or '').strip()
        if not tname or tname.lower() == speaker.lower():
            return False, f"{speaker}: cannot Ops-invite yourself."

        with self.lock:
            self._load_unlocked()
            if self._ops_of_unlocked(tname) is not None:
                return False, f"{speaker}: {tname} is already in an Ops Raid Group."
            ops = self._ops_of_unlocked(speaker)
            if ops is None:
                ok_c, msg_c = self._create_unlocked(daemon, speaker)
                if not ok_c:
                    return False, msg_c
                ops = self._ops_of_unlocked(speaker)
            if ops['leader'].lower() != speaker.lower():
                return False, f"{speaker}: only Ops Leader {ops['leader']} can invite."

            cur_mems = self.members_of(ops)
            t_party = daemon._party_of(tname)
            if t_party and t_party.get('leader', '').lower() == tname.lower():
                incoming = [m for m in t_party.get('members', ()) if m not in cur_mems]
                need_new_squad = len(incoming) > 1
            else:
                incoming = [tname]
                need_new_squad = all(len(sq) >= 4 for sq in ops['squads'])

            if len(cur_mems) + len(incoming) > MAX_OPS_MEMBERS:
                return False, f"{speaker}: Ops #{ops['id']} would exceed {MAX_OPS_MEMBERS} players ({len(cur_mems)}/{MAX_OPS_MEMBERS})."
            if need_new_squad and len(ops['squads']) >= MAX_OPS_SQUADS:
                return False, f"{speaker}: Ops #{ops['id']} already has all {MAX_OPS_SQUADS} squads full."

            self.invites[tname.lower()] = ops['id']
            self._save_unlocked()
            return True, f"[OPS #{ops['id']}] {speaker} invited {tname} to the Ops Raid Group ('!ops accept')."

    def accept(self, daemon, speaker: str) -> tuple[bool, str]:
        if not self.is_raid_zone(daemon):
            return False, f"{speaker}: step into an open raid arena before accepting an Ops Raid invite."
        with self.lock:
            self._load_unlocked()
            if self._ops_of_unlocked(speaker) is not None:
                return False, f"{speaker}: leave your current Ops Group first ('!ops leave')."
            inv_key = next((k for k in self.invites if k.lower() == speaker.lower()), None)
            oid = self.invites.get(inv_key) if inv_key else None
            if oid is None or oid not in self.groups:
                return False, f"{speaker}: no pending Ops Raid invite."
            ops = self.groups[oid]
            cur_mems = self.members_of(ops)
            t_party = daemon._party_of(speaker)
            if t_party and t_party.get('leader', '').lower() == speaker.lower() and len(t_party.get('members') or ()) > 1:
                incoming = [m for m in t_party.get('members', ()) if m not in cur_mems and self._ops_of_unlocked(m) is None]
                if not incoming:
                    incoming = [speaker]
                if len(cur_mems) + len(incoming) > MAX_OPS_MEMBERS or len(ops['squads']) >= MAX_OPS_SQUADS:
                    return False, f"{speaker}: Ops #{oid} no longer has room for a full squad ({len(cur_mems)}/{MAX_OPS_MEMBERS})."
                ops['squads'].append(incoming[:4])
            else:
                if len(cur_mems) >= MAX_OPS_MEMBERS:
                    return False, f"{speaker}: Ops #{oid} is full ({MAX_OPS_MEMBERS}/{MAX_OPS_MEMBERS})."
                slot_sq = next((sq for sq in ops['squads'] if len(sq) < 4), None)
                if slot_sq is not None and len(ops['squads']) >= MAX_OPS_SQUADS:
                    slot_sq.append(speaker)
                elif len(ops['squads']) < MAX_OPS_SQUADS:
                    if slot_sq is not None and len(ops['squads'][0]) < 4 and len(cur_mems) < 4:
                        slot_sq.append(speaker)
                    else:
                        ops['squads'].append([speaker])
                elif slot_sq is not None:
                    slot_sq.append(speaker)
                else:
                    return False, f"{speaker}: Ops #{oid} squads are full."
            if inv_key:
                self.invites.pop(inv_key, None)
            self._save_unlocked()
            all_mems = self.members_of(ops)
            return True, f"[OPS #{oid}] {speaker} joined Ops Raid Group ({len(all_mems)}/{MAX_OPS_MEMBERS}, {len(ops['squads'])} squads)!"

    def _leave_unlocked(self, pname: str) -> tuple[bool, str, dict | None]:
        low = str(pname or '').strip().lower()
        ops = self._ops_of_unlocked(pname)
        if ops is None:
            return False, f"{pname}: you are not in an Ops Raid Group.", None
        oid = ops['id']
        new_squads = []
        for sq in ops.get('squads') or ():
            kept = [m for m in sq if m.lower() != low]
            if kept:
                new_squads.append(kept)
        ops['squads'] = new_squads
        rem = self.members_of(ops)
        if not rem:
            self.groups.pop(oid, None)
            self._prune_deleted_invites()
            self._save_unlocked()
            return True, f"[OPS #{oid}] Ops Raid Group disbanded.", None
        if ops['leader'].lower() == low:
            ops['leader'] = rem[0]
        self._save_unlocked()
        return True, f"[OPS #{oid}] {pname} left Ops Raid Group (Leader: {ops['leader']}, {len(rem)}/{MAX_OPS_MEMBERS}).", ops

    def leave(self, pname: str, *, silent: bool = False) -> tuple[bool, str, dict | None]:
        with self.lock:
            self._load_unlocked()
            return self._leave_unlocked(pname)

    def kick(self, speaker: str, target_query: str) -> tuple[bool, str]:
        with self.lock:
            self._load_unlocked()
            ops = self._ops_of_unlocked(speaker)
            if ops is None:
                return False, f"{speaker}: you are not in an Ops Raid Group."
            if ops['leader'].lower() != speaker.lower():
                return False, f"{speaker}: only Ops Leader {ops['leader']} can kick members."
            target = next((m for m in self.members_of(ops) if m.lower() == target_query.strip().lower()), None)
            if not target or target.lower() == speaker.lower():
                return False, f"{speaker}: cannot kick '{target_query}' from Ops #{ops['id']}."
            self._leave_unlocked(target)
            return True, f"[OPS #{ops['id']}] {speaker} removed {target} from the Ops Raid Group."

    def prune_player(self, pname: str) -> None:
        low = str(pname or '').strip().lower()
        if not low:
            return
        with self.lock:
            self._load_unlocked()
            had_inv = any(k.lower() == low for k in self.invites)
            if had_inv:
                self.invites = {k: v for k, v in self.invites.items() if k.lower() != low}
            if self._ops_of_unlocked(pname) is not None:
                self._leave_unlocked(pname)
            elif had_inv:
                self._save_unlocked()

    def status(self, pname: str) -> str:
        ops = self.ops_of(pname)
        if ops is None:
            return f"{pname}: Solo/Party — inside raid arenas use '!ops create' & '!ops invite <player>' for 8-12p Ops."
        sq_txt = ' | '.join(f"Sq{i + 1}[{','.join(sq)}]" for i, sq in enumerate(ops['squads']))
        mems = self.members_of(ops)
        return f"[OPS #{ops['id']}] Leader: {ops['leader']} ({len(mems)}/{MAX_OPS_MEMBERS}) | {sq_txt}"

    def ops_chat(self, daemon, speaker: str, guest_entry: dict, body: str, clients) -> tuple[bool, str]:
        clean = ' '.join(str(body or '').split())[:150]
        if not clean:
            return False, f"{speaker}: usage '!o <message>'."
        ops = self.ops_of(speaker)
        if ops is None:
            return False, f"{speaker}: join or create an Ops Raid Group ('!ops create') first."
        mems_low = {m.lower() for m in self.members_of(ops)}
        line = f"[OPS #{ops['id']}] {speaker}: {clean}"
        for c in clients or ():
            cname = str((c.get('guest') or {}).get('name') or c.get('name') or '').strip()
            if cname.lower() in mems_low and hasattr(daemon, '_say_private'):
                daemon._say_private(cname, c, line)
        if hasattr(daemon, 'events'):
            daemon.events.append(line)
            daemon.events = daemon.events[-20:]
        return True, line
