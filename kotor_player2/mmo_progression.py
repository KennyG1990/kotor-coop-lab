"""MMO XP Progression, Classes, Factions, Quests, Bounties, and Origins (`V080-3`)."""
import base64
import json
import math
import time
import uuid

from . import (
    dynamic_quests as dq_mod,
    factions as factions_mod,
    mmo_crafting as craft_mod,
    sandbox as sandbox_mod,
)
from .mmo_director import is_unique_item


D20_LEVEL_THRESHOLDS = tuple(lvl * (lvl - 1) * 500 for lvl in range(1, 21))

D20_K2_LEVEL_THRESHOLDS = tuple(lvl * (lvl - 1) * 500 for lvl in range(1, 51))

def d20_level_from_xp(xp, *, max_level: int = 20):
    xp_val = max(0, int(xp or 0))
    cap = max(1, min(50, int(max_level or 20)))
    level = 1
    for idx, req in enumerate(D20_K2_LEVEL_THRESHOLDS[:cap], 1):
        if xp_val >= req:
            level = idx
    return level


class ProgressionAndQuestsMixin:
    """XP/credit rewards, class/prestige promotion, Force trials, factions, quests, and bounties."""

    def _promote_player_class(self, speaker, guest_entry, target_cls_key: str) -> dict:
        raw = str(target_cls_key or '').strip().lower()
        raw = sandbox_mod.LEGACY_CLASS_ALIASES.get(raw, raw)
        spec = sandbox_mod.ADVANCED_CLASS_SPECS.get(raw)
        if spec is None:
            self._say(f"{speaker}: unknown advanced class '{target_cls_key}'.")
            return dict(promoted=False, reason='unknown_class')

        g = (guest_entry or {}).get('guest') or {}
        gname = g.get('name') or (guest_entry or {}).get('name') or speaker
        prec = self._ensure_player(gname, mark_dirty=True)
        affs = list(prec.get('affiliations') or ())
        lvl = self._effective_level(guest_entry)
        req_lvl = int(self.config.jedi_unlock_level)

        if prec.get('advanced_class') == spec['key']:
            self._say(f"{gname}: already promoted to {prec.get('composed_title') or spec['label']}.")
            return dict(promoted=False, reason='already_promoted')

        if not spec['force']:
            if (
                prec.get('awakened')
                or prec.get('class_key') in ('guardian', 'consular', 'sentinel')
                or 'jedi_order' in affs
                or 'sith_academy' in affs
            ):
                self._say(f"{gname}: Force-sensitive characters cannot claim {spec['label']} (non-Force specialization).")
                return dict(promoted=False, reason='force_locked')
            if prec.get('advanced_class'):
                self._say(f"{gname}: already specialized as {prec['advanced_class']}.")
                return dict(promoted=False, reason='already_promoted')
        else:
            if prec.get('nonforce_locked') or prec.get('advanced_class') in ('commando', 'bounty_hunter', 'tech_specialist'):
                self._say(f"{gname}: committed non-Force {prec.get('rank') or prec.get('class_key')} builds cannot awaken to the Force.")
                return dict(promoted=False, reason='nonforce_locked')

        if lvl < req_lvl:
            self._say(f"{gname}: reach Level {req_lvl} first to claim {spec['label']} (currently Level {lvl}).")
            return dict(promoted=False, reason='level_too_low', level=lvl, required=req_lvl)

        cid = (guest_entry or {}).get('id')
        tref = str(int(cid)) if cid is not None else gname
        try:
            self._sandbox_op('promote_class', tref, int(spec['class_id']))
        except RuntimeError as exc:
            self._say(f"{gname}: class promotion rejected ({exc}).")
            return dict(promoted=False, reason='engine_rejected', error=str(exc))

        granted = list(prec.get('granted_items') or [])
        new_items = [tpl for tpl in spec['items'] if tpl not in granted]
        if new_items:
            try:
                self._sandbox_op('grant', tref, 0, 0, ','.join(new_items))
                granted.extend(new_items)
            except RuntimeError:
                pass
        prec['granted_items'] = granted
        prec['advanced_class'] = spec['key']
        prec['class_label'] = spec['label']
        if not spec['force']:
            prec['nonforce_locked'] = True
        else:
            prec['class_key'] = spec['key']
            prec['awakened'] = True
        composed = sandbox_mod.compose_player_title(affs, spec['label'])
        prec['composed_title'] = composed
        prec['rank'] = composed
        prec['starter_feats_granted'] = True
        self._dirty_players.add(gname)
        self._save_players()
        self.sync_vault_snapshots()
        self._say(f"[CLASS PROMOTION] {gname} advanced to {composed}! {spec['blurb']}")
        return dict(promoted=True, advanced_class=spec['key'], class_id=spec['class_id'], title=composed)

    def _promote_prestige_class(self, speaker: str, guest_entry, prestige_key: str) -> dict:
        if self.config.galaxy_mode == 'k1':
            self._say(f"{speaker}: Prestige classes require Combined or KotOR II server ruleset.")
            return dict(promoted=False, reason='k1_mode_disallowed')
        raw = str(prestige_key or '').strip().lower().replace('-', '_')
        spec = sandbox_mod.PRESTIGE_CLASS_SPECS.get(raw)
        if spec is None:
            opts = ', '.join(sandbox_mod.PRESTIGE_CLASS_SPECS.keys())
            self._say(f"{speaker}: unknown Prestige class '{prestige_key}'. Choose: {opts}.")
            return dict(promoted=False, reason='unknown_prestige_class')
        g = (guest_entry or {}).get('guest') or {}
        gname = g.get('name') or (guest_entry or {}).get('name') or speaker
        prec = self._ensure_player(gname, mark_dirty=True)
        lvl = self._effective_level(guest_entry)
        if lvl < 15:
            self._say(f"{gname}: reach Level 15 first to unlock {spec['label']} Prestige trials (currently Level {lvl}).")
            return dict(promoted=False, reason='level_too_low', level=lvl, required=15)
        cid = (guest_entry or {}).get('id')
        tref = str(int(cid)) if cid is not None else gname
        try:
            self._sandbox_op('promote_class', tref, int(spec['class_id']))
        except RuntimeError as exc:
            self._say(f"{gname}: Prestige promotion rejected ({exc}).")
            return dict(promoted=False, reason='engine_rejected', error=str(exc))
        feats = tuple(spec.get('feats') or ())
        if feats:
            try:
                self._sandbox_op('perk', tref, ','.join(str(int(f)) for f in feats), '-', '-')
            except RuntimeError:
                pass
        granted = list(prec.get('granted_items') or [])
        new_items = [tpl for tpl in spec.get('items', ()) if tpl not in granted]
        if new_items:
            try:
                self._sandbox_op('grant', tref, 0, 0, ','.join(new_items))
                granted.extend(new_items)
            except RuntimeError:
                pass
        prec['granted_items'] = granted
        prec['prestige_class'] = spec['key']
        prec['advanced_class'] = spec['key']
        prec['class_key'] = spec['key']
        prec['class_id'] = int(spec['class_id'])
        prec['class_label'] = spec['label']
        prec['awakened'] = True
        affs = list(prec.get('affiliations') or ())
        composed = sandbox_mod.compose_player_title(affs, spec['label'])
        prec['composed_title'] = composed
        prec['rank'] = composed
        self._dirty_players.add(gname)
        self._save_players()
        self.sync_vault_snapshots()
        self._say(f"[PRESTIGE ASCENSION] {gname} ascended to {composed}! {spec['blurb']}")
        return dict(promoted=True, prestige_class=spec['key'], class_id=spec['class_id'], title=composed)

    def _open_class_promotion_menu(self, cid: int, pname: str, guest, *, page: int = 1):
        prec = self._ensure_player(pname)
        lvl = self._effective_level(guest)
        cur_lbl = prec.get('composed_title') or prec.get('class_label') or prec.get('class_key') or 'Soldier'
        if page == 2:
            spec = {
                'button': 'Class Promote',
                'title': 'LEVEL 8+ CLASS PROMOTION',
                'text': (
                    f"Hero: {pname} (Lv {lvl} — {cur_lbl})\n\n"
                    "Force Disciplines require Level 8+ and are blocked once Non-Force specialized:"
                ),
                'rows': [
                    '1. Guardian (1:1 BAB, Force Jump)',
                    '2. Sentinel (Force Immunity, Balanced)',
                    '3. Consular (Force Focus, High FP)',
                    '4. << Non-Force Advanced Classes',
                ],
                'back': 'Close',
            }
            callbacks = [
                lambda p=pname, g=guest: self._promote_player_class(p, g, 'guardian'),
                lambda p=pname, g=guest: self._promote_player_class(p, g, 'sentinel'),
                lambda p=pname, g=guest: self._promote_player_class(p, g, 'consular'),
                lambda c=int(cid), p=pname, g=guest: self._open_class_promotion_menu(c, p, g, page=1),
            ]
        else:
            spec = {
                'button': 'Class Promote',
                'title': 'LEVEL 8+ CLASS PROMOTION',
                'text': (
                    f"Hero: {pname} (Lv {lvl} — {cur_lbl})\n\n"
                    "Non-Force Specialists require Level 8+, lock out the Force, and use pure vanilla feats/saves:"
                ),
                'rows': [
                    '1. Commando (d12 HP, 1:1 BAB, 1 Feat/Lv)',
                    '2. Bounty Hunter (1:1 BAB, +6 Def, Sneak)',
                    '3. Tech Specialist (High Saves, 8 Sk/Lv)',
                    '4. Force Disciplines (Guardian/Consular) >>',
                ],
                'back': 'Close',
            }
            callbacks = [
                lambda p=pname, g=guest: self._promote_player_class(p, g, 'commando'),
                lambda p=pname, g=guest: self._promote_player_class(p, g, 'bounty_hunter'),
                lambda p=pname, g=guest: self._promote_player_class(p, g, 'tech_specialist'),
                lambda c=int(cid), p=pname, g=guest: self._open_class_promotion_menu(c, p, g, page=2),
            ]
        self.send_remote_menu(int(cid), spec, callbacks)

    def _grant_xp_and_credits(self, guest_entry, xp_delta, credit_delta):
        guest = guest_entry.get('guest') or {}
        cid = guest_entry.get('id')
        gname = guest.get('name') or guest_entry.get('name')
        tref = str(int(cid)) if cid is not None else gname
        prec = self._ensure_player(gname, mark_dirty=True)

        bonuses = factions_mod.passive_bonuses_for_player(prec)
        scaled_xp = (
            int(round(max(0, xp_delta) * self.config.xp_multiplier * bonuses['xp_mult']))
            if xp_delta > 0 else 0
        )
        credit_mult = float(getattr(self.config, 'credit_multiplier', 1.0))
        cr_delta = (
            int(round(max(0, credit_delta) * credit_mult * bonuses['credit_mult']))
            if credit_delta > 0 else 0
        )
        if (scaled_xp > 0 or cr_delta > 0) and tref:
            try:
                res = self._sandbox_op('grant', tref, scaled_xp, cr_delta, '-')
                if scaled_xp > 0:
                    prec['xp_granted'] += scaled_xp
                if cr_delta > 0:
                    prec['credits_granted'] += cr_delta
                    if 'credits' in res:
                        prec['server_credits'] = int(res['credits'])
                    else:
                        prec['server_credits'] = int(prec.get('server_credits') or 0) + cr_delta
            except RuntimeError as err:
                self.last_give_error = f'{tref} grant: {err}'
        return scaled_xp

    def _give_item_to_guest(self, client_or_name, tpl):
        try:
            res = self._sandbox_op('grant', client_or_name, 0, 0, tpl)
            return bool(res.get('ok', True))
        except RuntimeError as err:
            self.last_give_error = f'{client_or_name} {tpl}: {err}'
            return False

    def _find_guest_by_name(self, clients, name):
        for c in clients or ():
            g = c.get('guest') or {}
            if str(g.get('name') or c.get('name') or '').lower() == str(name).lower():
                return c
        return None

    def _nearest_guest(self, clients, pos):
        best, best_d = None, 9999.0
        for c in clients or ():
            g = c.get('guest') or {}
            gpos = g.get('position')
            if gpos:
                d = math.dist(pos[:2], gpos[:2])
                if d < best_d:
                    best, best_d = c, d
        return best if best_d <= 8.5 else None

    def _effective_level(self, guest_entry):
        g = guest_entry.get('guest') or {}
        gname = g.get('name') or guest_entry.get('name') or 'Traveller'
        prec = self._ensure_player(gname)
        max_lvl = 50 if self.config.galaxy_mode in ('k2', 'combined') else 20
        class_lvl_sum = sum(
            int(c.get('level') or 0)
            for c in (g.get('classes') or ())
            if isinstance(c, dict)
        )
        lvl = max(
            int(g.get('level') or 1),
            class_lvl_sum,
            d20_level_from_xp(int(g.get('xp') or 0), max_level=max_lvl),
            d20_level_from_xp(int(prec.get('xp_granted') or 0), max_level=max_lvl),
        )
        prec['last_level'] = lvl
        return lvl

    def _handle_trial_request(self, guest_entry, side):
        g = guest_entry.get('guest') or {}
        gname = g.get('name') or guest_entry.get('name')
        prec = self._ensure_player(gname)
        lvl = self._effective_level(guest_entry)
        req_lvl = self.config.jedi_unlock_level
        order_label = 'Jedi Order' if side == 'jedi' else 'Sith Academy'
        target_fid = 'jedi_order' if side == 'jedi' else 'sith_academy'
        spec_order = factions_mod.FACTION_BY_ID.get(target_fid)
        if spec_order is not None:
            conflicts = factions_mod.check_join_conflicts(spec_order, prec.get('affiliations') or ())
            if conflicts:
                rnames = ', '.join(f"{c.name} ({c.faction_id})" for c in conflicts)
                self._say(f"[RIVAL CONFLICT] {gname}: cannot join {spec_order.name} while allied with {rnames}. Use '!leave <faction>' first.")
                return dict(accepted=False, reason='rival_conflict', conflicts=[c.faction_id for c in conflicts])
        if prec.get('nonforce_locked') or prec.get('advanced_class') in ('commando', 'bounty_hunter', 'tech_specialist'):
            self._say(f"{gname}: committed non-Force {prec.get('rank') or prec.get('class_key')} builds cannot awaken to the Force.")
            return dict(accepted=False, reason='nonforce_locked')
        if prec.get('awakened'):
            self._say(f"{gname}, you already walk as {prec.get('rank')} of the {prec.get('faction').title()}.")
            return dict(accepted=False, reason='already_awakened')
        if lvl < req_lvl:
            self._say(
                f"{gname}, you are Level {lvl}. Earn Level {req_lvl} through camps and bounties before challenging the {order_label} Trials!"
            )
            return dict(accepted=False, reason='level_too_low', level=lvl, required=req_lvl)
        if gname in self.trials:
            self._say(f"{gname}, your {order_label} Trial Champion already awaits you in the field!")
            return dict(accepted=False, reason='already_in_trial')

        gpos = g.get('position') or [0.0, 0.0, 0.0]
        champ_pos = (float(gpos[0]) + 4.5, float(gpos[1]) + 2.0, float(gpos[2]))
        champ_tpls = ('g_assaultdroid01', 'g_darkjedi01') if side == 'jedi' else ('g_darkjedi02', 'g_darkjedi01')
        champ_name = 'Trial Arbiter Droid' if side == 'jedi' else 'Korriban Duelist Shade'
        res = self._spawn_hostile_creature(champ_tpls, champ_pos, tier='champion', allow_near_hub=True)
        if not res:
            self._say(f"{gname}, the Trial grounds are unsettled — wait a moment and try again.")
            return dict(accepted=False, reason='spawn_failed')
        champ_id, _tpl, _hp = res
        self.trials[gname] = dict(
            side=side, champion_id=champ_id, champion_name=champ_name,
            spawned_at=time.monotonic(), missing_since=None,
        )
        self._say(f"[{order_label.upper()} TRIAL] {gname}, defeat {champ_name} (ID {champ_id}) to earn your lightsaber!")
        return dict(accepted=True, champion_id=champ_id, side=side)

    def _apply_perk_op(self, target_ref, feats, spells, fp_bonus):
        if not feats and not spells and int(fp_bonus or 0) <= 0:
            return True
        f_arg = ','.join(str(int(f)) for f in feats) if feats else '-'
        s_arg = ','.join(str(int(s)) for s in spells) if spells else '-'
        fp_arg = str(max(0, int(fp_bonus or 0)))
        try:
            self._sandbox_op('perk', target_ref, f_arg, s_arg, fp_arg)
            return True
        except RuntimeError as err:
            self.last_give_error = f'{target_ref} perk: {err}'
            return False

    def _sync_faction_rank_and_perks(self, guest_entry, spec: factions_mod.FactionSpec, prec: dict):
        g = (guest_entry or {}).get('guest') or {}
        cid = (guest_entry or {}).get('id')
        gname = g.get('name') or (guest_entry or {}).get('name')
        tref = str(int(cid)) if cid is not None else gname
        fid = spec.faction_id
        rep = int((prec.get('reputation') or {}).get(fid, 0))
        _, rank_title = factions_mod.rank_for_reputation(spec, rep)
        prec.setdefault('faction_ranks', {})[fid] = rank_title
        if prec.get('faction') in (fid, 'jedi' if fid == 'jedi_order' else ('sith' if fid == 'sith_academy' else '')):
            prec['rank'] = rank_title

        unlocked = list(prec.get('unlocked_perks') or [])
        newly_unlocked = []
        for perk in factions_mod.unlocked_perks_for_rep(spec, rep):
            key = f'{fid}:{perk.rank_index}'
            if key in unlocked:
                continue
            self._apply_perk_op(tref, perk.feats, perk.spells, perk.fp_bonus)
            for tpl in perk.items:
                self._give_item_to_guest(tref, tpl)
            unlocked.append(key)
            newly_unlocked.append(perk.label)
        prec['unlocked_perks'] = unlocked
        if newly_unlocked:
            self._say(f"[PERK UNLOCKED] {gname} ({spec.name} — {rank_title}): {newly_unlocked[-1]}")
        return rank_title, newly_unlocked

    def _complete_trial(self, guest_entry, trial):
        g = guest_entry.get('guest') or {}
        cid = guest_entry.get('id')
        gname = g.get('name') or guest_entry.get('name')
        target_ref = str(int(cid)) if cid is not None else gname
        side = trial['side']
        fid = 'jedi_order' if side == 'jedi' else 'sith_academy'
        spec = factions_mod.FACTION_BY_ID[fid]
        prec = self._ensure_player(gname, mark_dirty=True)

        affs = list(prec.get('affiliations') or [])
        if fid not in affs:
            affs.append(fid)
        prec['affiliations'] = affs
        rep_map = dict(prec.get('reputation') or {})
        gain = max(0, 100 - int(rep_map.get(fid, 0)))
        if gain > 0:
            factions_mod.apply_reputation_delta(prec, fid, gain)
        else:
            rep_map.setdefault(fid, 100)
            prec['reputation'] = rep_map
        prec['faction'] = side
        prec['awakened'] = True
        prec['rank'] = 'Padawan' if side == 'jedi' else 'Sith Acolyte'
        if side == 'jedi':
            prec['alignment'] = max(85, int(prec.get('alignment', 50)))
        else:
            prec['alignment'] = min(15, int(prec.get('alignment', 50)))
        try:
            self._sandbox_op('set_alignment', target_ref, int(prec['alignment']))
            self._synced_align[gname] = int(prec['alignment'])
            pvp_order = self._pvp_order_of(prec)
            self._sandbox_op('pvp', 'order', target_ref, pvp_order)
            self._synced_order[gname] = pvp_order
        except RuntimeError:
            pass

        saber = 'g_w_lghtsbr01' if side == 'jedi' else 'g_w_lghtsbr02'
        robe = 'g_a_jedirobe01' if side == 'jedi' else 'g_a_clothes05'
        self._give_item_to_guest(target_ref, saber)
        self._give_item_to_guest(target_ref, robe)
        rank_title, _ = self._sync_faction_rank_and_perks(guest_entry, spec, prec)
        self._save_players()
        self._say(f"[ASCENSION] {gname} passed the Trial and awakened as a {rank_title} ({spec.name})!")

    def _default_player_faction(self, prec: dict, raw_faction: str = ''):
        if str(raw_faction or '').strip():
            return factions_mod.resolve_faction(raw_faction)
        hq_spec, _ = factions_mod.hq_npcs_for_zone(self.zone.zone_id, galaxy_mode=self.config.galaxy_mode)
        if hq_spec is not None:
            return hq_spec
        for fid in prec.get('affiliations') or ():
            if fid in factions_mod.FACTION_BY_ID:
                return factions_mod.FACTION_BY_ID[fid]
        return None

    def _join_faction(self, guest_entry, raw_faction: str):
        g = guest_entry.get('guest') or {}
        gname = g.get('name') or guest_entry.get('name')
        prec = self._ensure_player(gname, mark_dirty=True)
        spec = factions_mod.resolve_faction(raw_faction)
        if spec is None and not str(raw_faction or '').strip():
            spec, _ = factions_mod.hq_npcs_for_zone(self.zone.zone_id, galaxy_mode=self.config.galaxy_mode)
        if spec is None:
            names = ', '.join(f.faction_id for f in factions_mod.FACTIONS)
            self._say(f"{gname}: unknown faction '{raw_faction}'. Options: {names}")
            return dict(joined=False, reason='unknown_faction')

        affs = list(prec.get('affiliations') or [])
        conflicts = factions_mod.check_join_conflicts(spec, affs)
        if conflicts:
            rnames = ', '.join(f"{c.name} ({c.faction_id})" for c in conflicts)
            self._say(f"[RIVAL CONFLICT] {gname}: cannot join {spec.name} while allied with {rnames}. Use '!leave <faction>' first.")
            return dict(joined=False, reason='rival_conflict', conflicts=[c.faction_id for c in conflicts])

        if spec.faction_id in affs:
            rep = int((prec.get('reputation') or {}).get(spec.faction_id, 0))
            _, rtitle = factions_mod.rank_for_reputation(spec, rep)
            self._say(f"{gname}: already a {rtitle} of {spec.name} ({rep} rep).")
            return dict(joined=True, already=True, faction=spec.faction_id, rank=rtitle, rep=rep)

        if spec.trial_required:
            side = 'jedi' if spec.faction_id == 'jedi_order' else 'sith'
            res = self._handle_trial_request(guest_entry, side)
            return dict(joined=False, trial=res)
        if spec.faction_id == 'mandalorians' and prec.get('awakened'):
            self._say(f"{gname}: Force-awakened characters cannot swear into the Mandalorian Clans.")
            return dict(joined=False, reason='force_locked_out')

        affs.append(spec.faction_id)
        prec['affiliations'] = affs
        rep_map = dict(prec.get('reputation') or {})
        join_delta = max(0, 100 - int(rep_map.get(spec.faction_id, 0)))
        if join_delta > 0:
            factions_mod.apply_reputation_delta(prec, spec.faction_id, join_delta)
        else:
            rep_map.setdefault(spec.faction_id, 100)
            prec['reputation'] = rep_map
        rep_map = prec.get('reputation') or {}
        if prec.get('faction') in ('', 'freelancer') or spec.faction_id == 'mandalorians':
            prec['faction'] = spec.faction_id
        if spec.faction_id in ('the_exchange', 'black_vulkars', 'genoharadan'):
            prec['alignment'] = min(30, int(prec.get('alignment', 50)))
        elif spec.faction_id in ('republic_fleet', 'hidden_beks', 'wookiee_resistance'):
            prec['alignment'] = max(70, int(prec.get('alignment', 50)))
        cid = guest_entry.get('id')
        tref = str(int(cid)) if cid is not None else gname
        try:
            self._sandbox_op('set_alignment', tref, int(prec['alignment']))
            self._synced_align[gname] = int(prec['alignment'])
        except RuntimeError:
            pass
        rank_title, _ = self._sync_faction_rank_and_perks(guest_entry, spec, prec)
        cls_key = prec.get('advanced_class') or prec.get('class_key') or 'soldier'
        cls_spec = sandbox_mod.ADVANCED_CLASS_SPECS.get(cls_key) or sandbox_mod.CLASS_BY_KEY.get(cls_key)
        cls_lbl = prec.get('class_label') or (cls_spec['label'] if isinstance(cls_spec, dict) else (cls_spec.label if cls_spec else 'Soldier'))
        composed_title = sandbox_mod.compose_player_title(prec.get('affiliations') or (), cls_lbl)
        prec['composed_title'] = composed_title
        self._save_players()
        hq_lbl = factions_mod.hq_zone_for_mode(spec.faction_id, self.config.galaxy_mode)
        self._say(f"[AFFILIATION] {gname} swore into {spec.name} as {rank_title} ({composed_title}, {rep_map[spec.faction_id]} rep, HQ: {hq_lbl})!")
        return dict(joined=True, faction=spec.faction_id, rank=rank_title, title=composed_title, rep=rep_map[spec.faction_id])

    def _leave_faction(self, guest_entry, raw_faction: str):
        g = guest_entry.get('guest') or {}
        gname = g.get('name') or guest_entry.get('name')
        prec = self._ensure_player(gname, mark_dirty=True)
        spec = self._default_player_faction(prec, raw_faction)
        affs = list(prec.get('affiliations') or [])
        if spec is None or spec.faction_id not in affs:
            self._say(f"{gname}: you are not currently affiliated with '{raw_faction or 'that faction'}'.")
            return dict(left=False)
        fid = spec.faction_id
        affs.remove(fid)
        prec['affiliations'] = affs
        factions_mod.apply_reputation_delta(prec, fid, -100, floor=0)
        rep_map = dict(prec.get('reputation') or {})
        prec.get('faction_ranks', {}).pop(fid, None)
        if prec.get('faction') in (fid, 'jedi' if fid == 'jedi_order' else ('sith' if fid == 'sith_academy' else '')):
            prec['faction'] = affs[0] if affs else 'freelancer'
            prec['rank'] = (prec.get('faction_ranks') or {}).get(prec['faction'], 'Spacer')
            cls_key = prec.get('advanced_class') or prec.get('class_key') or 'soldier'
            cls_spec = sandbox_mod.ADVANCED_CLASS_SPECS.get(cls_key) or sandbox_mod.CLASS_BY_KEY.get(cls_key)
            cls_lbl = prec.get('class_label') or (cls_spec['label'] if isinstance(cls_spec, dict) else (cls_spec.label if cls_spec else 'Soldier'))
            prec['composed_title'] = sandbox_mod.compose_player_title(affs, cls_lbl)
            if fid in ('jedi_order', 'sith_academy'):
                prec['awakened'] = False
                cid = guest_entry.get('id')
                tref = str(int(cid)) if cid is not None else gname
                try:
                    pvp_order = self._pvp_order_of(prec)
                    self._sandbox_op('pvp', 'order', tref, pvp_order)
                    self._synced_order[gname] = pvp_order
                except RuntimeError:
                    pass
        fq = prec.get('active_faction_quest')
        if isinstance(fq, dict) and fq.get('faction_id') == fid:
            prec['active_faction_quest'] = None
        self._save_players()
        self._say(f"[DEFECTED] {gname} left {spec.name} (standing reduced to {rep_map[fid]}).")
        return dict(left=True, faction=fid, rep=rep_map[fid])

    def _assign_or_turn_in_faction_quest(self, guest_entry, raw_faction: str = ''):
        g = guest_entry.get('guest') or {}
        gname = g.get('name') or guest_entry.get('name')
        prec = self._ensure_player(gname, mark_dirty=True)
        fq = prec.get('active_faction_quest')
        if isinstance(fq, dict):
            spec = factions_mod.FACTION_BY_ID.get(fq.get('faction_id', ''))
            if spec and int(fq.get('progress', 0)) >= int(fq.get('target', 3)):
                xp_got = self._grant_xp_and_credits(guest_entry, int(fq.get('xp_reward', 650)), int(fq.get('credit_reward', 350)))
                rep_gain = int(fq.get('rep_reward', 125))
                rep_res = factions_mod.apply_reputation_delta(prec, spec.faction_id, rep_gain)
                rep_map = dict(prec.get('reputation') or {})
                prec['quests_completed'] = int(prec.get('quests_completed') or 0) + 1
                prec['active_faction_quest'] = None
                rank_title, _ = self._sync_faction_rank_and_perks(guest_entry, spec, prec)
                self._save_players()
                rc_txt = (
                    ' | Rivals: ' + ', '.join(f'{k}->{nv}' for k, (_, nv) in rep_res['rival_changes'].items())
                    if rep_res.get('rival_changes')
                    else ''
                )
                self._say(f"[FACTION QUEST COMPLETE] {gname}: +{rep_gain} {spec.name} rep ({rep_map[spec.faction_id]}), {xp_got} XP, Rank {rank_title}{rc_txt}!")
                return dict(completed=True, faction=spec.faction_id, rep=rep_map[spec.faction_id], rank=rank_title)
            self._say(f"{gname}, active faction contract ({(spec.name if spec else fq.get('faction_id'))}): {fq.get('title')} ({fq.get('progress', 0)}/{fq.get('target', 3)}).")
            return dict(assigned=False, quest=fq)

        spec = self._default_player_faction(prec, raw_faction)
        if spec is None:
            self._say(f"{gname}: join a group first with '!join <faction>' (see '!factions') before taking a faction contract.")
            return dict(assigned=False, reason='no_faction')
        if spec.faction_id not in (prec.get('affiliations') or ()):
            self._say(f"{gname}: swear in with '!join {spec.faction_id}' before taking {spec.name} contracts.")
            return dict(assigned=False, reason='not_affiliated', faction=spec.faction_id)

        lvl = self._effective_level(guest_entry)
        rep = int((prec.get('reputation') or {}).get(spec.faction_id, 0))
        _, rtitle = factions_mod.rank_for_reputation(spec, rep)
        res = self.ai_router.generate_npc_interaction(
            f"{spec.name} officer", gname, lvl, rtitle, f"Assign a dynamic {spec.name} mission.", self.zone.label
        )
        default_title, default_desc = self.rng.choice(spec.dynamic_quests)
        title = res.get('quest_title') if res.get('quest_kind') == 'hunt_camp' and res.get('quest_title') else default_title
        target = max(2, min(5, int(res.get('target_count') or 3)))
        prec['active_faction_quest'] = dict(
            faction_id=spec.faction_id,
            title=title,
            target=target,
            progress=0,
            rep_reward=125,
            xp_reward=650,
            credit_reward=350,
            is_hidden=False,
        )
        self._save_players()
        self._say(f"[{spec.short_label.upper()} QUEST] {gname}: {title} ({target} camp kills, +125 rep). {default_desc}")
        return dict(assigned=True, quest=prec['active_faction_quest'])

    def _handle_hidden_quest(self, guest_entry, raw_faction: str = ''):
        g = guest_entry.get('guest') or {}
        gname = g.get('name') or guest_entry.get('name')
        prec = self._ensure_player(gname, mark_dirty=True)
        spec = self._default_player_faction(prec, raw_faction)
        if spec is None:
            self._say(f"{gname}: join a faction first ('!join <faction>') to uncover secret missions.")
            return dict(accepted=False, reason='no_faction')
        fid = spec.faction_id
        if fid not in (prec.get('affiliations') or ()):
            self._say(f"{gname}: you must join {spec.name} before accessing their secret contracts.")
            return dict(accepted=False, reason='not_affiliated', faction=fid)
        hq = spec.hidden_quest
        rep = int((prec.get('reputation') or {}).get(fid, 0))
        ok_feat, feat_msg = factions_mod.can_access_faction_feature(prec, fid, min_rep=hq.rep_required)
        if not ok_feat:
            self._say(f"[HIDDEN LOCKED] {gname}: '{hq.title}' — {feat_msg}")
            reason_code = 'rival_conflict' if 'Blocked by rival' in feat_msg else 'rep_too_low'
            return dict(accepted=False, reason=reason_code, rep=rep, required=hq.rep_required)
        if fid in (prec.get('hidden_completed') or ()):
            self._say(f"{gname}: you already completed {spec.name}'s secret operation '{hq.title}'.")
            return dict(accepted=False, reason='already_completed')
        if gname in self.hidden_spawns:
            self._say(f"{gname}: {hq.target_name} is already marked on your perimeter!")
            return dict(accepted=False, reason='already_active')

        gpos = g.get('position') or [0.0, 0.0, 0.0]
        spawn_pt = (float(gpos[0]) + 4.2, float(gpos[1]) + 2.0, float(gpos[2]))
        res = self._spawn_hostile_creature((hq.target_tpl, 'g_darkjedi01', 'g_mandalor01'), spawn_pt, tier='champion', allow_near_hub=True)
        if not res:
            self._say(f"{gname}: covert grounds unsettled — retry '!hidden {fid}' in a moment.")
            return dict(accepted=False, reason='spawn_failed')
        cid, _tpl, _hp = res
        self.hidden_spawns[gname] = dict(
            faction_id=fid, champion_id=cid, champion_name=hq.target_name,
            spawned_at=time.monotonic(), missing_since=None,
        )
        prec['active_faction_quest'] = dict(
            faction_id=fid,
            title=hq.title,
            target=1,
            progress=0,
            rep_reward=200,
            xp_reward=900,
            credit_reward=500,
            is_hidden=True,
        )
        self._save_players()
        self._say(f"[HIDDEN QUEST] {gname}: {hq.title} — {hq.prompt} (ID {cid})")
        return dict(accepted=True, champion_id=cid, faction=fid, title=hq.title)

    def _complete_hidden_quest(self, guest_entry, hidden_spawn):
        g = guest_entry.get('guest') or {}
        cid = guest_entry.get('id')
        gname = g.get('name') or guest_entry.get('name')
        tref = str(int(cid)) if cid is not None else gname
        fid = hidden_spawn['faction_id']
        spec = factions_mod.FACTION_BY_ID[fid]
        hq = spec.hidden_quest
        prec = self._ensure_player(gname, mark_dirty=True)

        xp_got = self._grant_xp_and_credits(guest_entry, 900, 500)
        factions_mod.apply_reputation_delta(prec, fid, 200)
        rep_map = dict(prec.get('reputation') or {})
        for tpl in hq.reward_items:
            self._give_item_to_guest(tref, tpl)
        self._apply_perk_op(tref, hq.bonus_feats, hq.bonus_spells, hq.bonus_fp)
        unlocked = list(prec.get('unlocked_perks') or [])
        if f'{fid}:hidden' not in unlocked:
            unlocked.append(f'{fid}:hidden')
        prec['unlocked_perks'] = unlocked
        completed_list = list(prec.get('hidden_completed') or [])
        if fid not in completed_list:
            completed_list.append(fid)
        prec['hidden_completed'] = completed_list
        prec['quests_completed'] = int(prec.get('quests_completed') or 0) + 1
        fq = prec.get('active_faction_quest')
        if isinstance(fq, dict) and fq.get('faction_id') == fid and fq.get('is_hidden'):
            prec['active_faction_quest'] = None
        rank_title, _ = self._sync_faction_rank_and_perks(guest_entry, spec, prec)
        self._save_players()
        self._say(
            f"[SECRET VICTORY] {gname} completed '{hq.title}' ({xp_got} XP, +200 {spec.name} rep -> {rank_title})! Earned {hq.perk_label or 'Relic Cache'}!"
        )

    def _talk_to_hq_npc(self, guest_entry, legend_rec, speech=''):
        g = guest_entry.get('guest') or {}
        gname = g.get('name') or guest_entry.get('name')
        fid = legend_rec.get('faction_id')
        role = legend_rec.get('role')
        prec = self._ensure_player(gname)
        lvl = self._effective_level(guest_entry)
        if speech and (role == 'quest_broker' or dq_mod.looks_like_quest_inquiry(speech)):
            if not self.board_offers and self.zone.zone_id != sandbox_mod.EBON_HAWK_ZONE_ID:
                self.board_offers = dq_mod.generate_board_offers(
                    self.ai_router,
                    self.zone,
                    self.rng,
                    planet_hunting_zone=sandbox_mod.PLANET_HUNTING_ZONE.get(self.zone.planet),
                    player_level=lvl,
                )
            ans = dq_mod.answer_npc_with_quest_board(
                self.ai_router,
                str(legend_rec.get('name') or 'Arbiter'),
                str(role or 'arbiter'),
                gname,
                lvl,
                str(prec.get('rank') or 'Traveller'),
                speech,
                self.zone.label,
                self.board_offers,
                list(prec.get('active_dynamic_quests') or []),
            )
            self._say(f"[{legend_rec['name']}] {ans['reply']}")
            return ans
        if role == 'quest_broker':
            cid = guest_entry.get('id')
            if cid is not None:
                self._open_job_board_menu(int(cid), gname, guest_entry)
            return dict(broker=True)
        if not fid:
            if role == 'bounty':
                return self._assign_or_turn_in_bounty(guest_entry)
            if role in ('jedi', 'sith'):
                return self._join_faction(guest_entry, 'jedi_order' if role == 'jedi' else 'sith_academy')
            return None

        spec = factions_mod.FACTION_BY_ID.get(fid)
        rep = int((prec.get('reputation') or {}).get(fid, 0))
        _, rtitle = factions_mod.rank_for_reputation(spec, rep)
        if speech:
            res = self.ai_router.generate_npc_interaction(
                f"{spec.name} {role}", gname, lvl, rtitle, speech, self.zone.label
            )
            self._say(f"[{legend_rec['name']}] {res['reply']}")
        else:
            self._say(f"[{legend_rec['name']} — {legend_rec.get('title', role)}] {legend_rec.get('greeting', spec.join_blurb)}")
        if role == 'leader':
            return self._join_faction(guest_entry, fid)
        if role == 'officer':
            return self._assign_or_turn_in_faction_quest(guest_entry, fid)
        if role == 'secret':
            return self._handle_hidden_quest(guest_entry, fid)
        if role == 'quartermaster':
            ok_qm, qm_msg = factions_mod.can_access_faction_feature(prec, fid, min_rep=100)
            if not ok_qm and 'Blocked by rival' in qm_msg:
                self._say(f"[{legend_rec['name']}] {qm_msg}")
                return dict(quartermaster=False, faction=fid, blocked=True, reason='rival_conflict')
            perks = factions_mod.unlocked_perks_for_rep(spec, rep)
            if fid in (prec.get('affiliations') or ()):
                self._sync_faction_rank_and_perks(guest_entry, spec, prec)
                self._save_players()
            self._say(f"[{legend_rec['name']}] {spec.name} Armory ({rtitle}): {len(perks)} rank tier(s) active. Try '!perks' or '!rep'.")
            return dict(quartermaster=True, faction=fid, tiers=len(perks))
        return None

    def _sync_player_dynamic_journals(self, pname: str, *, guest_entry=None, notify: bool = True):
        prec = self._ensure_player(pname)
        quests = list(prec.get('active_dynamic_quests') or [])
        if not quests:
            return 0
        tref = pname
        if isinstance(guest_entry, dict) and guest_entry.get('id') is not None:
            tref = str(int(guest_entry['id']))
        pushed = 0
        for q in quests:
            if not isinstance(q, dict):
                continue
            payload = dq_mod.format_dynamic_quest_journal(q, notify=notify)
            b64 = base64.b64encode(json.dumps(payload, separators=(',', ':')).encode('utf-8')).decode('ascii')
            try:
                self._sandbox_op('journal_to', tref, b64)
                pushed += 1
            except RuntimeError:
                pass
        return pushed

    def _despawn_dynamic_quest_props(self, qid: str):
        sp = self.dq_spawns.pop(str(qid), None)
        if not isinstance(sp, dict):
            return
        ids = []
        for k in ('corpse_id', 'clue_id', 'salvage_id', 'champion_id'):
            if sp.get(k):
                ids.append(int(sp[k]))
        for arr_k in ('suspect_ids', 'node_ids'):
            for oid in (sp.get(arr_k) or ()):
                if oid:
                    ids.append(int(oid))
        for oid in ids:
            try:
                self._sandbox_op('remove_object', oid)
            except RuntimeError:
                try:
                    self._sandbox_op('kill', oid)
                except RuntimeError:
                    pass

    def _quest_spawn_spot(self, idx: int = 0):
        pool = list(getattr(self, 'outer_anchors', ()) or ())
        if not pool:
            pool = list(getattr(self, 'anchors', ()) or ())
        if not pool:
            hub = self.districts.get('hub_plaza') or (0.0, 0.0, 0.0)
            return (hub[0] + 4.0 + idx * 1.6, hub[1] + 2.5, hub[2])
        pt = pool[idx % len(pool)]
        return self._safe_point((float(pt[0]) + (idx % 3) * 0.9, float(pt[1]) - (idx % 2) * 0.9, float(pt[2])), clearance=0.75)

    def _materialize_player_quests_for_zone(self, pname: str, *, guest_entry=None):
        prec = self._ensure_player(pname)
        quests = list(prec.get('active_dynamic_quests') or [])
        if not quests:
            return 0
        hub_pt = self.districts.get('hub_plaza') or (0.0, 0.0, 0.0)
        owner_party = self._party_of(pname)
        owner_pid = int(owner_party['id']) if owner_party else 0
        made = 0
        for q in quests:
            if not isinstance(q, dict) or q.get('completed'):
                continue
            qid = str(q.get('qid') or q.get('id') or '')
            if not qid or qid in self.dq_spawns:
                continue
            arch = str(q.get('archetype') or '')
            target_z = str(q.get('target_zone') or q.get('origin_zone') or q.get('zone_id') or '').lower()
            origin_z = str(q.get('origin_zone') or q.get('zone_id') or '').lower()
            if arch == 'murder_investigation':
                if self.zone.zone_id not in (origin_z, target_z):
                    continue
                scene_spot = self._quest_spawn_spot(0)
                clue_spot = self._safe_point((scene_spot[0] + 1.6, scene_spot[1] + 1.1, scene_spot[2]), clearance=0.7)
                sp_rec = dict(zone_id=self.zone.zone_id, owner=pname, party_id=owner_pid, corpse_id=0, clue_id=0, suspect_ids=[])
                victim = str(q.get('victim_name') or q.get('victim') or 'Murdered Courier')[:36]
                try:
                    c_res = self._sandbox_op(
                        'spawn_placeable', dq_mod.PLC_CORPSE, f'dq_corpse_{qid}', f'dq_corpse_{qid}',
                        f'{scene_spot[0]:.2f}', f'{scene_spot[1]:.2f}', f'{scene_spot[2]:.2f}',
                        '0.0', f'{victim} (Corpse)'
                    )
                    if c_res.get('id'):
                        sp_rec['corpse_id'] = int(c_res['id'])
                        self._sandbox_op('interact_register', int(c_res['id']), f'dq_corpse_{qid}')
                except RuntimeError:
                    pass
                try:
                    k_res = self._sandbox_op(
                        'spawn_placeable', dq_mod.PLC_METAL_CASE, f'dq_clue_{qid}', f'dq_clue_{qid}',
                        f'{clue_spot[0]:.2f}', f'{clue_spot[1]:.2f}', f'{clue_spot[2]:.2f}',
                        '0.0', 'Encrypted Evidence Case'
                    )
                    if k_res.get('id'):
                        sp_rec['clue_id'] = int(k_res['id'])
                        self._sandbox_op('interact_register', int(k_res['id']), f'dq_clue_{qid}')
                except RuntimeError:
                    pass
                suspects = list(q.get('suspects') or ())
                for s_idx, sus in enumerate(suspects[:2]):
                    sname = str(sus.get('name') or f'Suspect {s_idx + 1}')
                    sspot = self._safe_point((hub_pt[0] - 2.6 + s_idx * 5.0, hub_pt[1] + 2.4, hub_pt[2]), clearance=0.75)
                    try:
                        sinfo = sandbox_mod.spawn_and_equip_bot(
                            self.host,
                            dict(name=sname, tag=f'dq_sus_{qid}_{s_idx}', class_key='scoundrel', faction='suspect'),
                        )
                        sid = int(sinfo['id'])
                        try:
                            self._sandbox_op('set_faction', sid, 5)
                        except RuntimeError:
                            pass
                        try:
                            self.host.cmd(f"moveto {float(sspot[0]):.2f} {float(sspot[1]):.2f} run=0 @dq_sus_{qid}_{s_idx}")
                        except RuntimeError:
                            pass
                        self._sandbox_op('interact_register', sid, f'dq_suspect_{qid}_{s_idx}')
                        sp_rec['suspect_ids'].append(sid)
                    except RuntimeError:
                        pass
                q['scene_pos'] = [round(scene_spot[0], 1), round(scene_spot[1], 1)]
                self.dq_spawns[qid] = sp_rec
                made += 1
            elif arch == 'salvage_recovery' and self.zone.zone_id == target_z:
                spot = self._quest_spawn_spot(1)
                try:
                    f_res = self._sandbox_op(
                        'spawn_placeable', dq_mod.PLC_FOOTLOCKER, f'dq_salvage_{qid}', f'dq_salvage_{qid}',
                        f'{spot[0]:.2f}', f'{spot[1]:.2f}', f'{spot[2]:.2f}',
                        '0.0', 'Stranded Supply Cache'
                    )
                    if f_res.get('id'):
                        oid = int(f_res['id'])
                        self._sandbox_op('interact_register', oid, f'dq_salvage_{qid}')
                        self.dq_spawns[qid] = dict(zone_id=self.zone.zone_id, owner=pname, party_id=owner_pid, salvage_id=oid)
                        made += 1
                except RuntimeError:
                    pass
            elif arch == 'sabotage_sweep' and self.zone.zone_id == target_z:
                cnt = max(1, min(4, int(q.get('target_count') or 2)))
                nids = []
                for ni in range(cnt):
                    spot = self._quest_spawn_spot(ni + 2)
                    try:
                        n_res = self._sandbox_op(
                            'spawn_placeable', dq_mod.PLC_COMP_PANEL, f'dq_node_{qid}_{ni}', f'dq_node_{qid}_{ni}',
                            f'{spot[0]:.2f}', f'{spot[1]:.2f}', f'{spot[2]:.2f}',
                            '0.0', f'Hostile Relay #{ni + 1}'
                        )
                        if n_res.get('id'):
                            oid = int(n_res['id'])
                            self._sandbox_op('interact_register', oid, f'dq_node_{qid}_{ni}')
                            nids.append(oid)
                    except RuntimeError:
                        pass
                if nids:
                    self.dq_spawns[qid] = dict(zone_id=self.zone.zone_id, owner=pname, party_id=owner_pid, node_ids=nids)
                    made += 1
            elif arch == 'bounty_execution' and self.zone.zone_id == target_z:
                spot = self._quest_spawn_spot(3)
                try:
                    lvl = self._effective_level(guest_entry) if guest_entry else 4
                    hp_val = 220 + lvl * 35
                    s_res = self._sandbox_op(
                        'spawn', 'g_darkjedi01', f'{spot[0]:.2f}', f'{spot[1]:.2f}', f'{spot[2]:.2f}',
                        1, str(hp_val)
                    )
                    cid = int(s_res.get('id') or 0)
                    if cid:
                        try:
                            self._sandbox_op('set_faction', cid, 1)
                        except RuntimeError:
                            pass
                        self.dq_spawns[qid] = dict(zone_id=self.zone.zone_id, owner=pname, party_id=owner_pid, champion_id=cid)
                        made += 1
                except RuntimeError:
                    pass
        return made

    def _accept_dynamic_quest(self, pname: str, guest_entry: dict, quest: dict):
        prec = self._ensure_player(pname, mark_dirty=True)
        quests = list(prec.get('active_dynamic_quests') or [])
        orig_qid = str(quest.get('qid') or quest.get('id') or '')
        offer_id = str(quest.get('offer_id') or orig_qid)
        if any(
            (str(q.get('qid') or q.get('id') or '') == orig_qid)
            or (offer_id and not q.get('completed') and str(q.get('offer_id') or q.get('qid') or '') == offer_id)
            for q in quests
        ):
            self._say(f"{pname}: contract '{quest.get('title')}' is already active in your Journal (J).")
            return False
        active_incomplete = [q for q in quests if not q.get('completed')]
        if len(active_incomplete) >= 3:
            self._say(f"{pname}: max 3 active dynamic contracts — finish or !abandon one first.")
            return False
        in_use = bool(orig_qid and orig_qid in self.dq_spawns)
        if not in_use and orig_qid:
            for oname, oprec in (self.players or {}).items():
                if oname == pname or not isinstance(oprec, dict):
                    continue
                if any(
                    str(oq.get('qid') or oq.get('id') or '') == orig_qid
                    for oq in (oprec.get('active_dynamic_quests') or ())
                    if isinstance(oq, dict)
                ):
                    in_use = True
                    break
        qcopy = json.loads(json.dumps(quest))
        if offer_id:
            qcopy['offer_id'] = offer_id
        if in_use or not orig_qid:
            qcopy['qid'] = uuid.uuid4().hex[:8]
        quests.append(qcopy)
        prec['active_dynamic_quests'] = quests
        self._dirty_players.add(pname)
        self._materialize_player_quests_for_zone(pname, guest_entry=guest_entry)
        self._sync_player_dynamic_journals(pname, guest_entry=guest_entry, notify=True)
        self._save_players()
        tz = str(qcopy.get('target_zone') or qcopy.get('origin_zone') or qcopy.get('zone_id') or '')
        brief = qcopy.get('briefing') or qcopy.get('objective') or ''
        self._say(
            f"[CONTRACT ACCEPTED] {pname}: '{qcopy['title']}' added to KotOR Journal [J] -> Sector {tz} ({brief})."
        )
        return True

    def _complete_dynamic_quest(self, pname: str, guest_entry: dict, quest: dict, resolution: str = 'standard'):
        if quest.get('completed'):
            return False
        prec = self._ensure_player(pname, mark_dirty=True)
        cid = guest_entry.get('id') if isinstance(guest_entry, dict) else None
        tref = str(int(cid)) if cid is not None else pname
        rw = dict(quest.get('rewards') or {})
        xp_amt = max(50, int(quest.get('xp_reward') or rw.get('xp') or 450))
        cr_amt = max(25, int(quest.get('credit_reward') or rw.get('credits') or 250))
        rep_amt = int(quest.get('rep_reward') or rw.get('reputation') or 100)
        inf_amt = int(quest.get('influence_reward') or rw.get('influence') or 2)
        op_amt = int(quest.get('opinion_reward') or rw.get('opinion') or 8)
        align_d = int(quest.get('alignment_delta') or rw.get('alignment_delta') or 0)
        rpair = quest.get('reward_item') or ()
        item_tpl = str((rpair[0] if isinstance(rpair, (list, tuple)) and rpair else '') or rw.get('item_tpl') or 'g_i_medeqpmnt04')
        grant_item = True

        if resolution == 'bribe':
            cr_amt += max(300, int(quest.get('bribe_credits') or cr_amt // 2))
            rep_amt = max(20, rep_amt // 3)
            op_amt = -10
            align_d = -12
            quest['outcome'] = 'bribed'
        elif resolution == 'false_accuse':
            xp_amt = max(50, xp_amt // 4)
            cr_amt = 0
            rep_amt = -40
            inf_amt = -1
            op_amt = -20
            align_d = -8
            grant_item = False
            quest['outcome'] = 'false_verdict'
        else:
            quest['outcome'] = 'righteous_conviction' if quest.get('archetype') == 'murder_investigation' else 'completed'

        xp_got = 0
        if guest_entry is not None:
            xp_got = self._grant_xp_and_credits(guest_entry, xp_amt, cr_amt)
            if grant_item and item_tpl and not is_unique_item(item_tpl):
                self._give_item_to_guest(tref, item_tpl)
            if resolution != 'false_accuse' and getattr(self, 'craft_mgr', None) is not None:
                self.craft_mgr.grant_salvage_core(pname, 'salvage_core_t1', 1)
                planet = getattr(self.zone, 'planet', 'Dantooine') or 'Dantooine'
                sv = craft_mod.roll_planet_survey(self.craft_mgr.server_seed, planet, craft_mod.current_epoch_index())
                self.craft_mgr.add_material_lot(pname, 'ore', planet, sv, 1)
        else:
            prec['xp_granted'] = int(prec.get('xp_granted') or 0) + xp_amt
            prec['credits_granted'] = int(prec.get('credits_granted') or 0) + cr_amt

        fid = str(quest.get('faction_id') or rw.get('faction_id') or '').strip()
        if not fid:
            fid = dq_mod._default_faction_for_planet(self.zone.planet)[0]
        if fid and fid in factions_mod.FACTION_BY_ID:
            factions_mod.apply_reputation_delta(prec, fid, rep_amt)
            if guest_entry is not None:
                self._sync_faction_rank_and_perks(guest_entry, factions_mod.FACTION_BY_ID[fid], prec)

        prec['influence'] = int(prec.get('influence') or 0) + inf_amt
        patron = str(quest.get('patron_name') or quest.get('patron') or self.zone.planet)
        opinions = dict(prec.get('npc_opinions') or {})
        opinions[patron] = max(-100, min(100, int(opinions.get(patron, 0)) + op_amt))
        prec['npc_opinions'] = opinions

        cur_align = int(prec.get('alignment', 50))
        new_align = max(0, min(100, cur_align + align_d))
        prec['alignment'] = new_align
        if guest_entry is not None and align_d != 0:
            try:
                self._sandbox_op('set_alignment', tref, new_align)
                self._synced_align[pname] = new_align
            except RuntimeError:
                pass

        quest['completed'] = True
        prec['quests_completed'] = int(prec.get('quests_completed') or 0) + 1
        prec['dynamic_quests_completed'] = int(prec.get('dynamic_quests_completed') or 0) + 1
        self._dirty_players.add(pname)
        self._despawn_dynamic_quest_props(str(quest.get('qid') or quest.get('id') or ''))
        self._sync_player_dynamic_journals(pname, guest_entry=guest_entry, notify=True)
        self._save_players()
        tag_lbl = '[BOTCHED ARBITRATION]' if resolution == 'false_accuse' else '[CONTRACT COMPLETE]'
        item_note = f", Item={item_tpl}" if grant_item else ', No Bonus Gear'
        self._say(
            f"{tag_lbl} {pname} resolved '{quest.get('title')}': "
            f"+{xp_got or xp_amt} XP, +{cr_amt} cr{item_note}, {rep_amt:+d} Rep({fid or 'Local'}), "
            f"{inf_amt:+d} Influence, Opinion({patron})={opinions[patron]}, Align={new_align}."
        )
        return True

    def _open_job_board_menu(self, cid: int, pname: str, guest_entry: dict):
        prec = self._ensure_player(pname)
        lvl = self._effective_level(guest_entry)
        if not self.board_offers:
            self.board_offers = dq_mod.generate_board_offers(
                self.ai_router,
                self.zone,
                self.rng,
                planet_hunting_zone=sandbox_mod.PLANET_HUNTING_ZONE.get(self.zone.planet),
                player_level=lvl,
            )
        active = [q for q in (prec.get('active_dynamic_quests') or []) if not q.get('completed')]
        rows = []
        actions = []
        for idx, off in enumerate(self.board_offers[:3]):
            rows.append(f"{idx + 1}. {off['title']} ({off.get('target_zone', '')})"[:62])
            actions.append(lambda p=pname, g=guest_entry, q=off: self._accept_dynamic_quest(p, g, q))
        rows.append('4. New Murder Investigation (Arbiter)')
        def _spawn_murder(p=pname, g=guest_entry, l=lvl):
            m_q = dq_mod.generate_on_spot_quest(
                self.ai_router,
                self.zone,
                'murder_investigation',
                p,
                l,
                rng=self.rng,
                planet_hunting_zone=sandbox_mod.PLANET_HUNTING_ZONE.get(self.zone.planet),
            )
            self._accept_dynamic_quest(p, g, m_q)
        actions.append(_spawn_murder)
        if active:
            rows.append(f"5. Inspect Active ({active[0]['title']})"[:62])
            actions.append(lambda q=active[0], p=pname: self._say(f"[ACTIVE CASE] {p}: {q['title']} | {q.get('briefing') or q.get('objective') or ''}"))
        else:
            rows.append('5. Refresh Local Job Board')
            def _refresh(c=cid, p=pname, g=guest_entry, l=lvl):
                self.board_offers = dq_mod.generate_board_offers(
                    self.ai_router,
                    self.zone,
                    self.rng,
                    planet_hunting_zone=sandbox_mod.PLANET_HUNTING_ZONE.get(self.zone.planet),
                    player_level=l,
                )
                self._open_job_board_menu(c, p, g)
            actions.append(_refresh)
        spec = {
            'button': 'Job Board',
            'title': f'{self.zone.planet.upper()} JOB BOARD'[:40],
            'text': f'Active Dynamic Contracts: {len(active)}/3\nSelect a generated contract or Murder Arbitration (updates KotOR Journal [J]):',
            'rows': rows,
            'back': 'Close',
        }
        self.send_remote_menu(cid, spec, actions)

    def _apply_starting_world(self, pname: str, guest_entry: dict, raw_zone: str, *, allow_already_chosen: bool = False):
        prec = self._ensure_player(pname, mark_dirty=True)
        if prec.get('origin_chosen') and not allow_already_chosen:
            return False
        mode = self.config.galaxy_mode
        default_zid = '301nar' if mode == 'k2' else 'tar_m02aa'
        zid = sandbox_mod.resolve_starting_zone(raw_zone)
        if not zid or zid == 'choose' or zid not in sandbox_mod.ZONE_BY_ID:
            zid = default_zid
        zspec = sandbox_mod.ZONE_BY_ID[zid]
        if mode == 'k1' and zspec.game_id != 'k1':
            self._say(f"{pname}: {zspec.label} requires Combined or KotOR II server mode; starting on {default_zid}.")
            zspec = sandbox_mod.ZONE_BY_ID[default_zid]
        elif mode == 'k2' and zspec.game_id != 'k2':
            self._say(f"{pname}: {zspec.label} requires Combined or KotOR I server mode; starting on {default_zid}.")
            zspec = sandbox_mod.ZONE_BY_ID[default_zid]
        prec['origin_chosen'] = True
        prec['starting_zone'] = zspec.zone_id
        prec['ship_planet'] = sandbox_mod.PLANET_SPACEPORT.get(zspec.planet, zspec.zone_id)
        self._dirty_players.add(pname)
        self._save_players()
        if zspec.zone_id != self.zone.zone_id:
            return self._travel_to_zone(
                pname,
                zspec.zone_id,
                guest_entry=guest_entry,
                bypass_cross_planet_check=True,
            )
        self._say(f"[STARTING WORLD] {pname} begins their journey on {zspec.label}.")
        return True

    def _open_starting_world_menu(self, cid: int, pname: str, guest_entry: dict, page: int = 0):
        worlds = list(sandbox_mod.starting_worlds_for_mode(self.config.galaxy_mode))
        if len(worlds) <= 5:
            rows = [f"{i + 1}. {w['planet']} ({w['zone_id']})"[:62] for i, w in enumerate(worlds)]
            actions = [
                lambda p=pname, g=guest_entry, z=w['zone_id']: self._apply_starting_world(p, g, z, allow_already_chosen=False)
                for w in worlds
            ]
            title = 'CHOOSE STARTING WORLD'
        else:
            page_size = 4
            total_pages = (len(worlds) + page_size - 1) // page_size
            cur_page = int(page) % total_pages
            chunk = worlds[cur_page * page_size:(cur_page + 1) * page_size]
            rows = [
                f"{i + 1}. [{w.get('game_id', 'k1').upper()}] {w['planet']} ({w['zone_id']})"[:62]
                for i, w in enumerate(chunk)
            ]
            actions = [
                lambda p=pname, g=guest_entry, z=w['zone_id']: self._apply_starting_world(p, g, z, allow_already_chosen=False)
                for w in chunk
            ]
            next_page = (cur_page + 1) % total_pages
            rows.append(f"{len(chunk) + 1}. More Worlds (Page {next_page + 1}/{total_pages})"[:62])
            actions.append(
                lambda c=cid, p=pname, g=guest_entry, np=next_page: self._open_starting_world_menu(c, p, g, page=np)
            )
            title = f'CHOOSE STARTING WORLD ({cur_page + 1}/{total_pages})'[:40]
        spec = {
            'button': 'Origin World',
            'title': title,
            'text': 'Pick the planet where your character begins.\nEach world pairs a Safe Hub with an adjacent Hunting Ground:',
            'rows': rows,
            'back': f'Stay ({self.zone.planet})'[:16],
        }
        self.send_remote_menu(cid, spec, actions)

    def _resolve_murder_verdict(self, pname: str, guest_entry: dict, quest: dict, suspect_idx: int, mode: str = 'accuse'):
        if quest.get('completed'):
            self._say(f"{pname}: case '{quest.get('title')}' is already closed.")
            return False
        suspects = list(quest.get('suspects') or ())
        if not (0 <= suspect_idx < len(suspects)):
            self._say(f"{pname}: no suspect #{suspect_idx + 1} in '{quest.get('title')}'.")
            return False
        suspect = suspects[suspect_idx]
        if not (quest.get('corpse_examined') and quest.get('evidence_examined')):
            self._say(
                f"[ARBITER] {pname}: inspect BOTH the Victim Corpse and Evidence Case at the crime scene before delivering a verdict!"
            )
            return False
        if mode == 'bribe':
            self._say(
                f"[CORRUPT VERDICT] {pname} pockets {quest.get('bribe_credits', 400)} hush-money credits from {suspect['name']} and buries the file!"
            )
            return self._complete_dynamic_quest(pname, guest_entry, quest, resolution='bribe')
        culprit_idx = int(quest.get('culprit_index', 0))
        if suspect_idx == culprit_idx:
            self._say(
                f"[JUSTICE SERVED] {pname} exposed {suspect['name']} with physical forensics!"
            )
            return self._complete_dynamic_quest(pname, guest_entry, quest, resolution='standard')
        self._say(
            f"[FALSE ACCUSATION] {pname} falsely condemned {suspect['name']}! The real killer slipped away."
        )
        return self._complete_dynamic_quest(pname, guest_entry, quest, resolution='false_accuse')

    def _open_murder_suspect_menu(self, cid: int, pname: str, guest_entry: dict, quest: dict, suspect_idx: int):
        suspects = list(quest.get('suspects') or ())
        if not (0 <= suspect_idx < len(suspects)):
            return
        sus = suspects[suspect_idx]
        bribe_amt = int(quest.get('bribe_credits') or 350)
        evidence_note = (
            'Scene Evidence: BODY + CLUE VERIFIED.'
            if (quest.get('corpse_examined') and quest.get('evidence_examined'))
            else 'Warning: Inspect victim corpse & evidence case before accusing!'
        )
        spec = {
            'button': 'Interrogate',
            'title': f"SUSPECT: {sus.get('name', 'Suspect')}"[:40],
            'text': f"Case: {quest.get('title')}\nRole: {sus.get('title', 'Witness')}\n{evidence_note}",
            'rows': [
                '1. Ask for Alibi (Statement)',
                '2. Press with Forensics (Testimony)',
                f"3. Accuse {sus.get('name', 'Suspect')} of Murder"[:62],
                f'4. Take Hush Money ({bribe_amt} cr, Dark)'[:62],
            ],
            'back': 'Leave',
        }
        def _ask(mode):
            interr = list(quest.get('interrogated') or [])
            if suspect_idx not in interr:
                interr.append(suspect_idx)
                quest['interrogated'] = interr
            line = dq_mod.interrogate_suspect(self.ai_router, quest, suspect_idx, mode, pname, self.zone.label)
            self._say(f"[{sus.get('name')}] {line}")
        self.send_remote_menu(
            cid,
            spec,
            [
                lambda: _ask('alibi'),
                lambda: _ask('confront'),
                lambda p=pname, g=guest_entry, q=quest, idx=suspect_idx: self._resolve_murder_verdict(p, g, q, idx, mode='accuse'),
                lambda p=pname, g=guest_entry, q=quest, idx=suspect_idx: self._resolve_murder_verdict(p, g, q, idx, mode='bribe'),
            ],
        )

    def _assign_or_turn_in_bounty(self, guest_entry):
        g = guest_entry.get('guest') or {}
        gname = g.get('name') or guest_entry.get('name')
        prec = self._ensure_player(gname)
        q = prec.get('active_quest')
        if q and q.get('kills', 0) >= q.get('target', 3):
            xp_got = self._grant_xp_and_credits(guest_entry, 650, 300)
            prec['quests_completed'] += 1
            prec['active_quest'] = None
            if not prec.get('composed_title'):
                if not prec.get('awakened'):
                    prec['rank'] = f"Veteran Merc (T{min(5, prec['quests_completed'])})"
                elif prec['faction'] == 'jedi' and prec['quests_completed'] >= 4:
                    prec['rank'] = 'Jedi Knight'
                elif prec['faction'] == 'sith' and prec['quests_completed'] >= 4:
                    prec['rank'] = 'Sith Marauder'
            self._save_players()
            self._say(f"[BOUNTY COMPLETE] {gname} earned {xp_got} XP, 300 cr — Rank: {prec['rank']}!")
            return dict(completed=True, rank=prec['rank'])
        if q:
            self._say(f"{gname}, bounty active: {q['title']} ({q['kills']}/{q['target']} kills).")
            return dict(assigned=False, quest=q)
        lvl = self._effective_level(guest_entry)
        res = self.ai_router.generate_npc_interaction('bounty', gname, lvl, prec['rank'], 'Need a bounty contract.', self.zone.label)
        target = max(2, min(6, int(res.get('target_count') or 3)))
        title = res.get('quest_title') or 'Clear Wild Packs & Raiders'
        prec['active_quest'] = dict(title=title, target=target, kills=0)
        self._save_players()
        self._say(f"[NEW BOUNTY] {gname}: {title} ({target} camp kills). {res['reply']}")
        return dict(assigned=True, quest=prec['active_quest'])
