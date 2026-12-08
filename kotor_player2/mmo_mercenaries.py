"""Hireable Cantina & Faction AI Mercenaries with Guild Wars 4-Slot Human-Priority Cap (`MERC-1`).

Zero-Joule deterministic companion system:
- Generic cantina mercenaries (no faction standing required) + Faction Specialists (`FACTION-1` >= 100 standing).
- Strict Guild Wars 1-style 4-slot cap: `Humans + Hired Mercenaries <= 4`.
  When a real human joins `!party accept` or Ops group size > 4, newest hired mercs step down automatically.
- Runs 100% on deterministic C++ combat/move/heal commands (`0 ms` LLM latency, `0` AI token cost).
"""
from __future__ import annotations

from dataclasses import dataclass
import math
import time

from . import factions as factions_mod, mmo_economy as econ


MAX_GROUP_SLOTS = 4
DEFAULT_UPKEEP_INTERVAL_SEC = 3600.0
MERC_HOSTILE_DISTANCE_M = 16.0
MERC_FOLLOW_TELEPORT_M = 28.0
MERC_FOLLOW_WALK_M = 6.5
MERC_HEAL_COOLDOWN_SEC = 8.0


@dataclass(frozen=True)
class MercenarySpec:
    key: str
    name: str
    role: str              # 'tank' | 'healer' | 'ranged' | 'melee'
    hire_cost: int
    upkeep_per_hr: int
    k1_tpl: str
    k2_tpl: str
    faction_id: str = ''
    min_rep: int = 0
    ai_profile: str = 'skirmisher'
    feats: tuple[int, ...] = (84,)
    spells: tuple[int, ...] = ()
    hp_mult: float = 1.0
    fp_pool: int = 0
    description: str = ''


MERC_ARCHETYPES: tuple[MercenarySpec, ...] = (
    # Generic Cantina Mercenaries (4 balanced roles, no standing gate)
    MercenarySpec(
        key='tank',
        name='Republic Heavy Trooper',
        role='tank',
        hire_cost=300,
        upkeep_per_hr=60,
        k1_tpl='g_sithtroop01',
        k2_tpl='g_sithtroop01',
        ai_profile='skirmisher',
        feats=(84, 28),
        hp_mult=1.35,
        description='Frontline armor & threat puller',
    ),
    MercenarySpec(
        key='healer',
        name='Ithorian Field Medic',
        role='healer',
        hire_cost=350,
        upkeep_per_hr=70,
        k1_tpl='g_sithcomm01',
        k2_tpl='g_sithcomm01',
        ai_profile='force_adept',
        feats=(84,),
        spells=(28,),
        hp_mult=0.95,
        fp_pool=160,
        description='Periodic med-surge & party triage',
    ),
    MercenarySpec(
        key='ranged',
        name='Outer Rim Sharpshooter',
        role='ranged',
        hire_cost=300,
        upkeep_per_hr=60,
        k1_tpl='g_assaultdroid01',
        k2_tpl='g_assaultdroid01',
        ai_profile='skirmisher',
        feats=(30, 31),
        hp_mult=1.0,
        description='Sustained blaster suppression',
    ),
    MercenarySpec(
        key='melee',
        name='Echani Duelist',
        role='melee',
        hire_cost=300,
        upkeep_per_hr=60,
        k1_tpl='g_darkjedi01',
        k2_tpl='g_darkjedi01',
        ai_profile='skirmisher',
        feats=(11, 84),
        hp_mult=1.10,
        description='Fast vibroblade/saber flanker',
    ),
    # Faction Specialist Mercenaries (`FACTION-1` standing >= 100 + rival conflict check)
    MercenarySpec(
        key='sith_acolyte',
        name='Sith Acolyte',
        role='melee',
        hire_cost=500,
        upkeep_per_hr=100,
        k1_tpl='g_darkjedi01',
        k2_tpl='g_darkjedi01',
        faction_id='sith_academy',
        min_rep=100,
        ai_profile='force_adept',
        feats=(28, 84),
        spells=(43,),
        hp_mult=1.20,
        fp_pool=200,
        description='Dark-side blade & Force shock specialist',
    ),
    MercenarySpec(
        key='jedi_sentinel',
        name='Jedi Sentinel',
        role='healer',
        hire_cost=500,
        upkeep_per_hr=100,
        k1_tpl='g_darkjedi01',
        k2_tpl='g_darkjedi01',
        faction_id='jedi_order',
        min_rep=100,
        ai_profile='force_adept',
        feats=(1, 84),
        spells=(28, 23),
        hp_mult=1.15,
        fp_pool=220,
        description='Enclave guardian with Force Heal & Push',
    ),
    MercenarySpec(
        key='mandalorian_vindicator',
        name='Mandalorian Vindicator',
        role='tank',
        hire_cost=550,
        upkeep_per_hr=110,
        k1_tpl='g_mandalor01',
        k2_tpl='g_sithtroop01',
        faction_id='mandalorians',
        min_rep=100,
        ai_profile='skirmisher',
        feats=(28, 84),
        hp_mult=1.45,
        description='Heavy beskar bruiser & boss taunt',
    ),
    MercenarySpec(
        key='czerka_heavy',
        name='Czerka Heavy Enforcer',
        role='ranged',
        hire_cost=450,
        upkeep_per_hr=90,
        k1_tpl='g_assaultdroid01',
        k2_tpl='g_assaultdroid01',
        faction_id='czerka_corp',
        min_rep=100,
        ai_profile='skirmisher',
        feats=(29, 30),
        hp_mult=1.15,
        description='Corporate heavy ordnance trooper',
    ),
)

MERC_BY_KEY: dict[str, MercenarySpec] = {m.key: m for m in MERC_ARCHETYPES}

MERC_ALIASES: dict[str, str] = {
    'heavy': 'tank',
    'trooper': 'tank',
    'medic': 'healer',
    'ithorian': 'healer',
    'dps': 'ranged',
    'sharpshooter': 'ranged',
    'sniper': 'ranged',
    'duelist': 'melee',
    'echani': 'melee',
    'sith': 'sith_acolyte',
    'acolyte': 'sith_acolyte',
    'jedi': 'jedi_sentinel',
    'sentinel': 'jedi_sentinel',
    'mando': 'mandalorian_vindicator',
    'mandalorian': 'mandalorian_vindicator',
    'vindicator': 'mandalorian_vindicator',
    'czerka': 'czerka_heavy',
}


def resolve_merc_spec(query: str) -> MercenarySpec | None:
    clean = str(query or '').strip().lower().replace('-', '_').replace(' ', '_')
    if not clean:
        return None
    if clean in MERC_BY_KEY:
        return MERC_BY_KEY[clean]
    if clean in MERC_ALIASES:
        return MERC_BY_KEY.get(MERC_ALIASES[clean])
    for spec in MERC_ARCHETYPES:
        if len(clean) >= 3 and (clean in spec.key or clean in spec.name.lower().replace(' ', '_')):
            return spec
    return None


def max_mercs_for_group(human_count: int) -> int:
    """Guild Wars 1-style human-priority cap: `Humans + AI <= 4`, `0` in Ops (> 4 humans)."""
    n = max(1, int(human_count or 1))
    return max(0, MAX_GROUP_SLOTS - n)


class MercenaryManager:
    """Manages per-player/per-party hired AI mercenaries and deterministic follow/combat/heal AI."""

    def __init__(self, *, upkeep_interval_sec: float = DEFAULT_UPKEEP_INTERVAL_SEC):
        self.upkeep_interval_sec = max(10.0, float(upkeep_interval_sec))
        self.active_mercs: dict[int, dict] = {}
        self._last_ai_step_at = 0.0

    def group_members_for(self, daemon, owner: str) -> tuple[list[str], bool]:
        """Return `(human_member_names, is_ops)` for `owner`'s party or Ops group."""
        ops_mgr = getattr(daemon, 'ops_mgr', None)
        if ops_mgr is not None:
            ops = ops_mgr.ops_of(owner)
            if ops is not None:
                members = list(ops_mgr.members_of(ops))
                if owner not in members:
                    members.insert(0, owner)
                return members, True
        party = daemon._party_of(owner) if hasattr(daemon, '_party_of') else None
        if party and party.get('members'):
            members = list(party['members'])
            if owner not in members:
                members.insert(0, owner)
            return members, False
        return [owner], False

    def mercs_for_owner(self, owner: str) -> list[dict]:
        olow = str(owner or '').strip().lower()
        return sorted(
            [m for m in self.active_mercs.values() if str(m.get('owner') or '').lower() == olow],
            key=lambda r: float(r.get('hired_at') or 0.0),
        )

    def mercs_for_group(self, daemon, members: list[str]) -> list[dict]:
        mlow = {str(n or '').strip().lower() for n in (members or ()) if n}
        return sorted(
            [m for m in self.active_mercs.values() if str(m.get('owner') or '').lower() in mlow],
            key=lambda r: float(r.get('hired_at') or 0.0),
        )

    def _template_for_epoch(self, daemon, spec: MercenarySpec) -> str:
        epoch = 'k2' if (getattr(getattr(daemon, 'zone', None), 'game_id', '') == 'k2' or getattr(getattr(daemon, 'config', None), 'galaxy_mode', '') == 'k2') else 'k1'
        return spec.k2_tpl if epoch == 'k2' else spec.k1_tpl

    @staticmethod
    def _credits_for(daemon, guest_entry: dict, pname: str) -> int:
        try:
            credits, _ = econ.inspect_inventory(daemon, guest_entry, pname)
            return int(credits)
        except RuntimeError:
            return int(((guest_entry or {}).get('guest') or {}).get('credits') or 0)

    def check_eligibility(self, daemon, guest_entry: dict, owner: str, spec: MercenarySpec) -> tuple[bool, str]:
        prec = daemon._ensure_player(owner, refresh_from_disk=True)
        members, is_ops = self.group_members_for(daemon, owner)
        if is_ops and len(members) >= MAX_GROUP_SLOTS:
            return False, f"{owner}: Mercenaries cannot join Raid Ops groups (> 4 slots already)."
        human_count = len(members)
        group_mercs = self.mercs_for_group(daemon, members)
        allowed = max_mercs_for_group(human_count)
        if len(group_mercs) >= allowed:
            return (
                False,
                f"[MERC] Party 4-slot cap reached ({human_count} humans + {len(group_mercs)} mercs = {human_count + len(group_mercs)}/4). "
                f"Use '!dismiss' first or form a smaller group.",
            )
        if spec.faction_id:
            rep_map = prec.get('reputation') or {}
            rep_val = int(rep_map.get(spec.faction_id, 0))
            fspec = factions_mod.FACTION_BY_ID.get(spec.faction_id)
            fname = fspec.name if fspec else spec.faction_id
            for aff_fid in (prec.get('affiliations') or ()):
                if factions_mod.are_factions_rival(aff_fid, spec.faction_id):
                    aff_name = (factions_mod.FACTION_BY_ID.get(aff_fid) or fspec)
                    return False, f"[MERC] {spec.name} refuses service to rival {aff_name.name if aff_name else aff_fid} members."
            if rep_val < spec.min_rep:
                return False, f"[MERC] {spec.name} requires {spec.min_rep}+ standing with {fname} (currently {rep_val})."
        wallet = self._credits_for(daemon, guest_entry, owner)
        if wallet < spec.hire_cost:
            return False, f"[MERC] {owner}: need {spec.hire_cost} cr to contract {spec.name} (have {wallet} cr)."
        return True, ''

    def hire_merc(self, daemon, guest_entry: dict, owner: str, query: str, *, now: float | None = None) -> tuple[bool, str, dict | None]:
        ts = float(time.monotonic() if now is None else now)
        spec = resolve_merc_spec(query)
        if spec is None:
            valid = ', '.join(m.key for m in MERC_ARCHETYPES)
            return False, f"[MERC] Unknown archetype '{query}'. Choose: {valid}.", None

        ok_elig, reason = self.check_eligibility(daemon, guest_entry, owner, spec)
        if not ok_elig:
            return False, reason, None

        cid = (guest_entry or {}).get('id')
        tref = str(int(cid)) if cid is not None else owner
        owner_pos = ((guest_entry or {}).get('guest') or {}).get('position') or (getattr(daemon, 'districts', None) or {}).get('hub_plaza') or (0.0, 0.0, 0.0)
        offset_idx = len(self.mercs_for_owner(owner))
        ang = offset_idx * 1.4
        tx = float(owner_pos[0]) + math.cos(ang) * 2.4
        ty = float(owner_pos[1]) + math.sin(ang) * 2.4
        tz = float(owner_pos[2]) if len(owner_pos) >= 3 else 0.0

        tpl = self._template_for_epoch(daemon, spec)
        lvl = daemon._effective_level(guest_entry) if hasattr(daemon, '_effective_level') else 4
        hp_val = max(90, int(round((75 + lvl * 28) * spec.hp_mult)))

        try:
            daemon._sandbox_op('grant', tref, 0, -int(spec.hire_cost), '-')
        except RuntimeError as err:
            return False, f"[MERC] Credit charge failed for {spec.name}: {err}", None

        try:
            sp_res = daemon._sandbox_op('spawn', tpl, f'{tx:.2f}', f'{ty:.2f}', f'{tz:.2f}', 2, hp_val)
            mid = int((sp_res or {}).get('id') or 0)
            if mid <= 0:
                raise RuntimeError('invalid spawned creature id')
            daemon._sandbox_op('set_faction', mid, 2)
            spells_arg = ','.join(str(s) for s in spec.spells) if spec.spells else '-'
            feats_arg = ','.join(str(f) for f in spec.feats) if spec.feats else '-'
            daemon._sandbox_op('tune_npc', mid, hp_val, spec.fp_pool, spec.ai_profile, spells_arg, feats_arg, lvl, '-')
            try:
                daemon._sandbox_op('interact_register', mid, f'merc_{owner}_{mid}')
            except RuntimeError:
                pass
        except RuntimeError as err:
            # Refund hire cost cleanly on spawn failure
            try:
                daemon._sandbox_op('grant', tref, 0, int(spec.hire_cost), '-')
            except RuntimeError:
                pass
            return False, f"[MERC] Unable to deploy {spec.name}: {err}", None

        rec = dict(
            id=mid,
            owner=owner,
            key=spec.key,
            name=spec.name,
            role=spec.role,
            tpl=tpl,
            hp=hp_val,
            maxhp=hp_val,
            upkeep=spec.upkeep_per_hr,
            hired_at=ts,
            next_upkeep_at=ts + self.upkeep_interval_sec,
            next_heal_at=0.0,
            pos=[float(sp_res.get('x', tx)), float(sp_res.get('y', ty)), float(sp_res.get('z', tz))],
        )
        self.active_mercs[mid] = rec

        prec = daemon._ensure_player(owner, mark_dirty=True)
        prec['mercs_hired_total'] = int(prec.get('mercs_hired_total') or 0) + 1
        if hasattr(daemon, 'bounty_mgr') and daemon.bounty_mgr is not None:
            daemon.bounty_mgr.evaluate_title_unlocks(prec)
        daemon._save_players(names=[owner])

        members, _ = self.group_members_for(daemon, owner)
        used = len(members) + len(self.mercs_for_group(daemon, members))
        msg = (
            f"[MERC HIRED] {spec.name} ({spec.role.title()}, {hp_val} HP) joined {owner} "
            f"[-{spec.hire_cost} cr, {spec.upkeep_per_hr} cr/hr] ({used}/{MAX_GROUP_SLOTS} party slots)."
        )
        return True, msg, rec

    def _remove_merc_object(self, daemon, mid: int) -> None:
        self.active_mercs.pop(int(mid), None)
        try:
            daemon._sandbox_op('remove_object', int(mid))
        except RuntimeError:
            pass

    def dismiss_for_owner(self, daemon, owner: str, target: str = 'all') -> tuple[int, str]:
        owned = self.mercs_for_owner(owner)
        if not owned:
            return 0, f"[MERC] {owner}: you have no active hired mercenaries."
        tq = str(target or 'all').strip().lower()
        selected: list[dict] = []
        if not tq or tq in ('all', '*'):
            selected = owned
        elif tq.isdigit():
            idx = int(tq) - 1
            if 0 <= idx < len(owned):
                selected = [owned[idx]]
            else:
                selected = [m for m in owned if int(m['id']) == int(tq)]
        else:
            selected = [
                m for m in owned
                if tq in str(m.get('key') or '').lower() or tq in str(m.get('name') or '').lower()
            ]
        if not selected:
            return 0, f"[MERC] {owner}: no hired mercenary matching '{target}'."
        names = [m['name'] for m in selected]
        for m in selected:
            self._remove_merc_object(daemon, int(m['id']))
        return len(selected), f"[MERC DISMISSED] {owner} dismissed {', '.join(names)}."

    def despawn_all(self, daemon) -> int:
        ids = list(self.active_mercs.keys())
        for mid in ids:
            self._remove_merc_object(daemon, mid)
        return len(ids)

    def enforce_party_cap(self, daemon, members: list[str], *, reason: str = 'player joined') -> list[dict]:
        """Enforce Guild Wars 4-slot Human-Priority cap by evicting newest mercs first."""
        human_count = len(members or ())
        allowed = 0 if human_count > MAX_GROUP_SLOTS else max_mercs_for_group(human_count)
        group_mercs = self.mercs_for_group(daemon, members)
        evicted: list[dict] = []
        while len(group_mercs) > allowed:
            newest = group_mercs.pop()
            self._remove_merc_object(daemon, int(newest['id']))
            evicted.append(newest)
            if hasattr(daemon, '_say'):
                daemon._say(
                    f"[MERC] {newest['name']} (hired by {newest['owner']}) stepped down ({reason}; 4-slot cap)."
                )
        return evicted

    def _find_nearest_hostile(self, by_id: dict, mpos: list[float], party_gids: set[int]) -> tuple[int | None, dict | None]:
        best_score = (99, MERC_HOSTILE_DISTANCE_M + 0.01)
        best_pair: tuple[int | None, dict | None] = (None, None)
        for oid, obj in (by_id or {}).items():
            if not isinstance(obj, dict) or obj.get('type') != 'creature' or obj.get('dead'):
                continue
            oid_int = int(oid)
            if oid_int in party_gids or oid_int in self.active_mercs:
                continue
            if not (obj.get('hostile') or obj.get('faction') == 1):
                continue
            opos = obj.get('pos')
            if not (isinstance(opos, (list, tuple)) and len(opos) >= 2):
                continue
            d = math.dist(mpos[:2], opos[:2])
            if d > MERC_HOSTILE_DISTANCE_M:
                continue
            targeting_ally = int(obj.get('attackTarget') or obj.get('target') or 0) in (party_gids | set(self.active_mercs.keys()))
            score = (0 if targeting_ally else 1, d)
            if score < best_score:
                best_score = score
                best_pair = (oid_int, obj)
        return best_pair

    def step(self, daemon, clients: list[dict], by_id: dict, now: float) -> None:
        if not self.active_mercs:
            return
        if (now - self._last_ai_step_at) < 1.5:
            return
        self._last_ai_step_at = now

        client_by_low: dict[str, dict] = {}
        for c in (clients or ()):
            g = c.get('guest') or {}
            cname = str(g.get('name') or c.get('name') or '').strip()
            if cname:
                client_by_low[cname.lower()] = c

        # 1. Enforce Ops / Party 4-slot cap across active groups
        seen_owners: set[str] = set()
        for m in list(self.active_mercs.values()):
            owner = str(m.get('owner') or '')
            if owner.lower() in seen_owners:
                continue
            seen_owners.add(owner.lower())
            members, is_ops = self.group_members_for(daemon, owner)
            if is_ops and len(members) > MAX_GROUP_SLOTS:
                self.enforce_party_cap(daemon, members, reason='Ops group > 4')
            else:
                self.enforce_party_cap(daemon, members, reason='party cap')

        if not self.active_mercs:
            return

        # 2. Deterministic AI follow, combat assist, healer triage, and hourly upkeep
        for mid in list(self.active_mercs.keys()):
            m = self.active_mercs.get(mid)
            if m is None:
                continue
            owner = str(m.get('owner') or '')
            oc = client_by_low.get(owner.lower())
            if oc is None:
                self._remove_merc_object(daemon, mid)
                continue

            mobj = (by_id or {}).get(mid)
            if mobj is not None and mobj.get('dead'):
                self._remove_merc_object(daemon, mid)
                daemon._say_to_player(owner, oc, f"[MERC FALLEN] {m['name']} fell in combat and has been dismissed.")
                continue
            if isinstance(mobj, dict) and mobj.get('pos'):
                m['pos'] = list(mobj['pos'])
            if isinstance(mobj, dict) and mobj.get('hp') is not None:
                m['hp'] = int(mobj['hp'])
            if isinstance(mobj, dict) and mobj.get('maxhp'):
                m['maxhp'] = int(mobj['maxhp'])

            # Upkeep check
            if now >= float(m.get('next_upkeep_at') or 0.0):
                cost = max(0, int(m.get('upkeep') or 0))
                wallet = self._credits_for(daemon, oc, owner)
                if cost > 0 and wallet < cost:
                    self._remove_merc_object(daemon, mid)
                    daemon._say_to_player(owner, oc, f"[MERC CONTRACT EXPIRED] {m['name']} departed (needed {cost} cr upkeep).")
                    continue
                if cost > 0:
                    tref = str(int(oc['id'])) if oc.get('id') is not None else owner
                    try:
                        daemon._sandbox_op('grant', tref, 0, -cost, '-')
                    except RuntimeError:
                        pass
                m['next_upkeep_at'] = now + self.upkeep_interval_sec

            og = oc.get('guest') or {}
            opos = og.get('position') or (daemon.districts.get('hub_plaza') if hasattr(daemon, 'districts') else None) or [0.0, 0.0, 0.0]
            mpos = m.get('pos') or list(opos)
            members, _ = self.group_members_for(daemon, owner)
            party_clients = [client_by_low[mn.lower()] for mn in members if mn.lower() in client_by_low]
            party_gids = {
                int((pc.get('guest') or {}).get('id') or 0)
                for pc in party_clients
                if (pc.get('guest') or {}).get('id')
            }

            # Healer triage pulse (0-Joule deterministic cooldown)
            if m.get('role') == 'healer' and now >= float(m.get('next_heal_at') or 0.0):
                wounded_target = None
                wounded_ratio = 0.76
                for pc in party_clients:
                    pg = pc.get('guest') or {}
                    pgid = int(pg.get('id') or 0)
                    pobj = (by_id or {}).get(pgid) or {}
                    cur_hp = int(pobj.get('hp') if pobj.get('hp') is not None else (pg.get('hp') or 0))
                    max_hp = max(1, int(pobj.get('maxhp') if pobj.get('maxhp') else (pg.get('maxHp') or pg.get('maxhp') or cur_hp)))
                    if cur_hp <= 0:
                        continue
                    ppos = pg.get('position') or opos
                    if math.dist(mpos[:2], ppos[:2]) > 18.0:
                        continue
                    ratio = cur_hp / float(max_hp)
                    if ratio < wounded_ratio:
                        wounded_ratio = ratio
                        wounded_target = (pc, pgid, cur_hp, max_hp, ppos)
                if wounded_target is not None:
                    w_c, w_gid, w_hp, w_max, w_pos = wounded_target
                    heal_amt = max(20, int(round(w_max * 0.20)))
                    new_hp = min(w_max, w_hp + heal_amt)
                    try:
                        daemon._sandbox_op('sethp', int(w_gid), int(new_hp))
                        try:
                            daemon.host.cmd(f'vfx 1011 {int(w_gid)} - 1.5')
                        except RuntimeError:
                            pass
                        m['next_heal_at'] = now + MERC_HEAL_COOLDOWN_SEC
                        w_name = (w_c.get('guest') or {}).get('name') or w_c.get('name') or owner
                        daemon._say_to_player(w_name, w_c, f"[MERC HEAL] {m['name']} healed {w_name} (+{new_hp - w_hp} HP).")
                    except RuntimeError:
                        pass

            # Combat assist vs follow owner
            enemy_id, enemy_obj = self._find_nearest_hostile(by_id, mpos, party_gids)
            if enemy_id is not None and isinstance(enemy_obj, dict):
                try:
                    daemon.host.cmd(f'attack {int(enemy_id)} @{int(mid)}')
                except RuntimeError:
                    pass
                continue

            dist_owner = math.dist(mpos[:2], opos[:2])
            if dist_owner > MERC_FOLLOW_TELEPORT_M:
                try:
                    daemon._sandbox_op('move', int(mid), f'{float(opos[0]) + 1.8:.2f}', f'{float(opos[1]) + 1.2:.2f}', f'{float(opos[2]):.2f}')
                except RuntimeError:
                    pass
            elif dist_owner > MERC_FOLLOW_WALK_M:
                try:
                    daemon.host.cmd(f"moveto {float(opos[0]) + 1.5:.2f} {float(opos[1]) + 1.0:.2f} run=1 @{int(mid)}")
                except RuntimeError:
                    pass

    def handle_interact(self, daemon, cid: int, pname: str, role: str, target_id: int) -> bool:
        if not role.startswith('merc_'):
            return False
        m = self.active_mercs.get(int(target_id))
        guest = daemon._find_guest_by_name(daemon._latest_clients(), pname) if hasattr(daemon, '_latest_clients') else None
        if m is None:
            if guest is not None:
                daemon._say_to_player(pname, guest, f"[MERC] {pname}: mercenary is no longer contracted.")
            return True
        if str(m.get('owner') or '').lower() != str(pname or '').lower():
            if guest is not None:
                daemon._say_to_player(pname, guest, f"[MERC] {m['name']} serves {m['owner']}.")
            return True
        spec = {
            'button': 'Mercenary',
            'title': f"MERC: {m['name'][:28]}",
            'text': (
                f"Role: {m['role'].title()} | HP: {m.get('hp', 0)}/{m.get('maxhp', 0)}\n"
                f"Upkeep: {m['upkeep']} cr/hr (0-Joule tactical AI)"
            ),
            'rows': [
                f"1. Dismiss {m['name'][:36]}",
                '2. Dismiss All My Mercenaries',
            ],
            'back': 'Close',
        }
        daemon.send_remote_menu(
            int(cid),
            spec,
            [
                lambda p=pname, g=guest, tid=int(target_id): daemon._say_to_player(
                    p, g, self.dismiss_for_owner(daemon, p, str(tid))[1]
                ),
                lambda p=pname, g=guest: daemon._say_to_player(
                    p, g, self.dismiss_for_owner(daemon, p, 'all')[1]
                ),
            ],
            player_name=pname,
        )
        return True

    def format_roster(self, daemon, owner: str) -> str:
        members, is_ops = self.group_members_for(daemon, owner)
        group_mercs = self.mercs_for_group(daemon, members)
        cap = 0 if (is_ops and len(members) > MAX_GROUP_SLOTS) else max_mercs_for_group(len(members))
        owned = self.mercs_for_owner(owner)
        if not owned:
            return (
                f"[MERC] {owner}: 0/{cap} personal merc slots used ({len(members)}/{MAX_GROUP_SLOTS} group humans, "
                f"{len(group_mercs)} group mercs). Hire via '!hire <tank|healer|ranged|melee|sith_acolyte|jedi_sentinel|mandalorian_vindicator|czerka_heavy>'."
            )
        desc = ', '.join(f"#{i + 1} {m['name']} ({m['role']}, {m['hp']}/{m['maxhp']}HP)" for i, m in enumerate(owned))
        return f"[MERC ROSTER] {owner} ({len(members) + len(group_mercs)}/{MAX_GROUP_SLOTS} group slots): {desc}"
