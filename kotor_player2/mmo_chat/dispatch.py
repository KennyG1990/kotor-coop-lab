"""Reading chat lines and menu picks, and the command gate (admin-only commands, world hints for players)."""
from __future__ import annotations

import math
import time
from .. import dynamic_quests as dq_mod
from .. import factions as factions_mod
from .. import mmo_comlink as comlink_mod
from .. import mmo_crafting as craft_mod
from .. import mmo_economy as econ_mod
from .. import mmo_raids as raids_mod
from .. import mmo_ship_fleet as fleet_mod
from .. import mmo_vendors as vendors_mod
from .. import sandbox as sandbox_mod
from .. import story_director as story_mod


class ChatDispatchMixin:
    """Reading chat lines and menu picks, and the command gate (admin-only commands, world hints for players)."""

    @staticmethod
    def _diegetic_redirect_hint(vlow: str) -> str:
        if vlow in ('!travel', '!zones', '!flashpoint', '!raid', '!board'):
            return "Use your Starship / Ebon Hawk Docking Terminal at any Spaceport for off-world travel, or use Local Transit / exits on-planet."
        if vlow in ('!conquest', '!warmap', '!councils'):
            return "Inspect Warfronts & Faction Councils at a Control Beacon, Ebon Hawk Ramp, or Comlink."
        if vlow in ('!shop', '!buy', '!sell', '!bank', '!vendor', '!vendors', '!bazaar', '!trade'):
            return "Trade at physical Quartermasters, Hub Bazaars, Galactic Vault terminals, or by clicking another player."
        if vlow in ('!craft', '!re', '!repair', '!survey', '!harvester', '!harvesters'):
            return "Use a Master Crafting Workbench in hubs or click Resource Veins in the wilderness."
        if vlow in ('!join', '!jedi', '!sith', '!factions', '!rep', '!perks', '!leave', '!quest', '!hidden', '!prestige'):
            return "Speak with physical Faction HQ Leaders/Officers or open an Operations Board."
        if vlow in ('!unstuck', '!rest', '!align', '!pvp', '!peace', '!party', '!group', '!ops', '!rally', '!taunt', '!status', '!where', '!radar', '!hire', '!dismiss', '!merc', '!mercs', '!squad', '!lieutenant', '!lt', '!bounty', '!title', '!titles', '!event', '!holodeck', '!practice'):
            return "Use world terminals (Kolto Station, Operations Board, Combat Holodeck), click players/mercs directly, or press ESC -> Mod Menu."
        return "Player !commands are disabled. Interact physically with Ebon Hawk, terminals, NPCs, or other players."

    def _is_admin_player(self, speaker: str) -> bool:
        who = str(speaker or '').strip().lower()
        if not who:
            return False
        admins = {
            str(a or '').strip().lower()
            for a in (getattr(getattr(self, 'config', None), 'admin_players', None) or ())
            if str(a or '').strip()
        }
        return who in admins

    def _process_chat_and_clicks(self, net, by_id=None, *, chat_lines=None, chat_events=None):
        by_id = by_id or {}
        clients = net.get('clients') or []
        clients_by_cid = {}
        for c in clients:
            if not isinstance(c, dict):
                continue
            try:
                if c.get('id') is not None:
                    clients_by_cid[int(c['id'])] = c
            except (TypeError, ValueError):
                pass

        for leg in net.get('legends') or ():
            if not isinstance(leg, dict):
                continue
            tag = str(leg.get('tag') or '')
            reqs = int(leg.get('talkRequests') or 0)
            if tag in self.hub_legends and reqs > self.hub_legends[tag]['talkRequests']:
                self.hub_legends[tag]['talkRequests'] = reqs
                guest = self._nearest_guest(clients, self.hub_legends[tag]['pos'])
                if not guest:
                    continue
                self._talk_to_hq_npc(guest, self.hub_legends[tag])

        parsed_entries = []
        if chat_events is not None:
            ev_list = list(chat_events)
            sig_list = [
                (
                    int(ev.get('sender') or 0),
                    str(ev.get('name') or ''),
                    str(ev.get('text') or ''),
                    round(float(ev.get('time') or 0.0), 3),
                )
                for ev in ev_list
                if isinstance(ev, dict)
            ]
            prev_ev = getattr(self, 'seen_chat_events_window', [])
            overlap_ev = 0
            for k in range(min(len(prev_ev), len(sig_list)), 0, -1):
                if list(prev_ev[-k:]) == list(sig_list[:k]):
                    overlap_ev = k
                    break
            new_ev = sig_list[overlap_ev:]
            self.seen_chat_events_window = sig_list
            if chat_lines is not None:
                self.seen_chat_window = list(chat_lines)
            for sender_id, _ev_name, ev_text, _ev_time in new_ev:
                if sender_id <= 0 or sender_id == 0xFFFFFFFE:
                    continue
                guest = clients_by_cid.get(sender_id)
                if not guest:
                    continue
                speaker = str((guest.get('guest') or {}).get('name') or guest.get('name') or '').strip()
                msg = ev_text.strip()
                if not speaker or ':' in speaker or not msg:
                    continue
                parsed_entries.append((speaker, guest, msg))
        else:
            if chat_lines is None:
                try:
                    chat_lines = self.host.cmd('coopchat 100').get('output', [])
                except RuntimeError:
                    chat_lines = []
            else:
                chat_lines = list(chat_lines)
            prev = self.seen_chat_window
            overlap = 0
            for k in range(min(len(prev), len(chat_lines)), 0, -1):
                if list(prev[-k:]) == list(chat_lines[:k]):
                    overlap = k
                    break
            new_lines = list(chat_lines[overlap:])
            self.seen_chat_window = list(chat_lines)

            # Reject any spoofed colon prefixes in registered names and attribute longest valid client name first.
            valid_named_clients = []
            for c in clients:
                if not isinstance(c, dict):
                    continue
                cname = str((c.get('guest') or {}).get('name') or c.get('name') or '').strip()
                if not cname or ':' in cname or cname in ('Server', 'Combat'):
                    continue
                valid_named_clients.append((cname, c))
            valid_named_clients.sort(key=lambda pair: len(pair[0]), reverse=True)

            for line in new_lines:
                if isinstance(line, dict):
                    try:
                        sender_id = int(line.get('sender') or 0)
                    except (TypeError, ValueError):
                        continue
                    if sender_id <= 0 or sender_id == 0xFFFFFFFE:
                        continue
                    guest = clients_by_cid.get(sender_id)
                    if not guest:
                        continue
                    speaker = str((guest.get('guest') or {}).get('name') or guest.get('name') or '').strip()
                    msg = str(line.get('text') or '').strip()
                    if not speaker or ':' in speaker or not msg:
                        continue
                    parsed_entries.append((speaker, guest, msg))
                    continue
                if not isinstance(line, str) or ':' not in line:
                    continue
                matched_pair = None
                body = ''
                low_line = line.lower()
                for cname, cobj in valid_named_clients:
                    prefix = f'{cname.lower()}:'
                    if low_line.startswith(prefix):
                        matched_pair = (cname, cobj)
                        body = line[len(cname) + 1:]
                        break
                if matched_pair is None:
                    continue
                speaker, guest = matched_pair
                msg = body.strip()
                if not msg:
                    continue
                parsed_entries.append((speaker, guest, msg))

        now = time.monotonic()
        for speaker, guest, msg in parsed_entries:
            mlow = msg.lower()
            if mlow.startswith('/w '):
                msg = '!w ' + msg[3:]
            elif mlow.startswith('/whisper '):
                msg = '!w ' + msg[9:]
            elif mlow.startswith('/tell '):
                msg = '!w ' + msg[6:]
            elif mlow == '/r' or mlow.startswith('/r '):
                msg = '!r' + msg[2:]
            if not msg.startswith('!'):
                low_msg = msg.lower()
                pool_npcs = list(self.hub_legends.values())
                if isinstance(self.quest_broker, dict):
                    pool_npcs.insert(0, self.quest_broker)
                addressed_npc = next(
                    (
                        nrec for nrec in pool_npcs
                        if str(nrec.get('name') or '').lower() in low_msg
                        or str(nrec.get('role') or '').lower() in ('leader', 'officer', 'secret', 'quartermaster', 'arbiter')
                        and f" {str(nrec.get('role') or '').lower()}" in f" {low_msg}"
                    ),
                    None,
                )
                is_dialogue_intent = (
                    dq_mod.looks_like_quest_inquiry(msg)
                    or addressed_npc is not None
                    or any(tok in low_msg for tok in (
                        'join ', 'induction', 'trial', 'mandalorian', 'jedi', 'sith', 'lore',
                        'chronicle', 'turn in', 'turnin', 'recovered', 'hello', 'greetings',
                        'who are you', 'tell me',
                    ))
                )
                if is_dialogue_intent and pool_npcs:
                    gpos = (guest.get('guest') or {}).get('position') or self.districts.get('hub_plaza') or (0.0, 0.0, 0.0)
                    cand = addressed_npc
                    best_d = 18.5
                    if cand is None:
                        for nrec in pool_npcs:
                            npos = nrec.get('pos')
                            d = math.dist(gpos[:2], npos[:2]) if (isinstance(npos, (list, tuple)) and len(npos) >= 2 and isinstance(gpos, (list, tuple)) and len(gpos) >= 2) else 5.0
                            if d <= best_d:
                                best_d = d
                                cand = nrec
                    if cand is not None:
                        self._dispatch_grounded_npc_dialogue(guest, cand, msg)
                continue
            self._active_guest_names.add(speaker)
            verb, _, arg_rest = msg.partition(' ')
            vlow = verb.lower()
            arg = arg_rest.strip()

            if vlow == '!_menu':
                tokens = arg.split()
                if not tokens:
                    continue
                tok0 = tokens[0].lower()
                cid_num = guest.get('id')
                menu_key = None
                if cid_num is not None and int(cid_num) in self._pending_menus:
                    menu_key = int(cid_num)
                elif speaker in self._pending_menus:
                    menu_key = speaker
                if menu_key is None:
                    continue
                actions = self._pending_menus.get(menu_key)
                if actions is None:
                    continue
                is_bound = hasattr(actions, 'player_name') and hasattr(actions, 'created_at')
                if is_bound:
                    if actions.player_name and actions.player_name.lower() != speaker.lower():
                        # Bound to another player (e.g. stale reused cid) -> drop mismatching cid entry
                        if isinstance(menu_key, int):
                            removed = self._pending_menus.pop(menu_key, None)
                            if removed is not None:
                                self._invoke_menu_dismiss(removed)
                        continue
                    if actions.cid is not None and cid_num is not None and int(cid_num) != int(actions.cid):
                        continue
                    if actions.ttl > 0.0 and (now - actions.created_at) > actions.ttl:
                        self._pending_menus.pop(menu_key, None)
                        self._invoke_menu_dismiss(actions)
                        self._say_private(speaker, guest, '[MENU] Menu expired — interact again.')
                        continue
                    if len(tokens) >= 2 and tokens[1] != actions.nonce:
                        continue
                    if tok0 in ('close', 'cancel', 'abort', '-1'):
                        self._pending_menus.pop(menu_key, None)
                        self._invoke_menu_dismiss(actions)
                        continue
                    if actions.origin_pos is not None and actions.max_dist and actions.max_dist > 0.0:
                        gpos = (guest.get('guest') or {}).get('position')
                        if isinstance(gpos, (list, tuple)) and len(gpos) >= 2:
                            dist = math.dist(gpos[:2], actions.origin_pos[:2])
                            if dist > actions.max_dist:
                                self._pending_menus.pop(menu_key, None)
                                self._invoke_menu_dismiss(actions)
                                self._say_private(speaker, guest, '[MENU] Moved too far away — menu closed.')
                                continue
                elif tok0 in ('close', 'cancel', 'abort', '-1'):
                    self._pending_menus.pop(menu_key, None)
                    continue

                try:
                    pick_idx = int(tokens[0])
                except ValueError:
                    continue
                self._pending_menus.pop(menu_key, None)
                if 0 <= pick_idx < len(actions):
                    fn = actions[pick_idx]
                    if callable(fn):
                        fn()
                continue

            if vlow in ('!settime', '!spawn') and not self._is_admin_player(speaker):
                self._say_to_player(speaker, guest, f"{speaker}: {vlow} is restricted to Server Admins / RCON.")
                continue

            if (
                vlow not in ('!_startzone', '!_menu', '!g', '!gchat', '!w', '!tell', '!whisper', '!r', '!o', '!opschat')
                and not self._is_admin_player(speaker)
                and not bool(getattr(getattr(self, 'config', None), 'allow_player_chat_commands', False))
            ):
                self._say_to_player(speaker, guest, f"[WORLD] {speaker}: {self._diegetic_redirect_hint(vlow)}")
                continue

            if vlow == '!_startzone':
                if arg.lower() == 'choose':
                    prec = self._ensure_player(speaker)
                    if not prec.get('origin_chosen'):
                        cid_num = guest.get('id')
                        if cid_num is not None:
                            self._open_starting_world_menu(int(cid_num), speaker, guest, page=0)
                elif arg:
                    self._apply_starting_world(speaker, guest, arg, allow_already_chosen=False)
                continue
            elif vlow == '!origin':
                prec = self._ensure_player(speaker)
                if prec.get('origin_chosen'):
                    self._say(
                        f"[ORIGIN] {speaker}: starting world already locked ({prec.get('starting_zone') or self.zone.zone_id}) — fly the Ebon Hawk to travel!"
                    )
                elif not arg:
                    cid_num = guest.get('id')
                    if cid_num is not None:
                        self._open_starting_world_menu(int(cid_num), speaker, guest, page=0)
                else:
                    self._apply_starting_world(speaker, guest, arg, allow_already_chosen=False)
                continue
            elif vlow == '!flashpoint':
                if sandbox_mod.is_ship_zone(self.zone.zone_id):
                    sinfo = self._ship_instance_for(speaker, refresh_owner=True)
                    if not sinfo['is_captain']:
                        self._say_to_player(
                            speaker,
                            guest,
                            f"[STARSHIP] Only Party Leader {sinfo['owner']} can launch Flashpoints from {sinfo['owner']}'s {sinfo['hull_name']}.",
                        )
                        continue
                    self._chart_ebon_hawk_course(speaker, 'fp_enclave', clients)
                    self._disembark_ebon_hawk_crew(speaker, guest, 'fp_enclave', clients)
                else:
                    self._say(f"[STARSHIP REQUIRED] {speaker}: board your Starship ('!board' at any Spaceport) and chart Flashpoint from the Galaxy Map.")
                continue
            elif vlow == '!raid':
                if self.flashpoint is None:
                    self._say_to_player(
                        speaker, guest,
                        f"{speaker}: '!raid reset' / '!raid status' can only be used inside a Flashpoint or Raid instance.",
                    )
                    continue
                sub = str(arg or '').strip().lower()
                if sub == 'reset':
                    rres = self.flashpoint.reset_encounter(reason='manual', actor=speaker)
                    if not rres.get('ok'):
                        wait_s = int(max(1, round(float(rres.get('retry_in_sec') or 1))))
                        self._say_to_player(
                            speaker, guest,
                            f"{speaker}: raid reset on cooldown ({wait_s}s remaining).",
                        )
                else:
                    title, detail = self.flashpoint.current_objective()
                    self._say_to_player(
                        speaker, guest,
                        f"[RAID STATUS] Stage {self.flashpoint.stage} | Clears {self.flashpoint.clears} | Wipe Resets {getattr(self.flashpoint, 'wipe_resets', 0)} | {title} — {detail}",
                    )
                continue
            elif vlow == '!ship':
                s_parts = arg.strip().split()
                s_sub = s_parts[0].lower() if s_parts else 'list'
                s_rest = ' '.join(s_parts[1:]).strip() if len(s_parts) > 1 else ''
                if s_sub in ('menu', 'hangar'):
                    cid_s = guest.get('id')
                    if cid_s is not None:
                        comlink_mod.open_ship_hangar_menu(self, int(cid_s), speaker, guest)
                elif s_sub in ('fleet', 'ops', 'info'):
                    if s_rest.lower() in ('menu', 'ui'):
                        cid_s = guest.get('id')
                        if cid_s is not None:
                            comlink_mod.open_ship_fleet_menu(self, int(cid_s), speaker, guest)
                    else:
                        self._say_to_player(speaker, guest, fleet_mod.format_fleet_summary(self, speaker))
                elif s_sub in ('list', 'hulls', 'status'):
                    unlocked = set(self._player_unlocked_ships(self._ensure_player(speaker, refresh_from_disk=True)))
                    active_key = self._active_ship_hull_for(speaker).key
                    rows = []
                    for h in self._available_ship_hulls():
                        if h.key in unlocked:
                            tag = '[ACTIVE]' if h.key == active_key else '[OWNED]'
                        else:
                            cost_val, _disc = self._effective_hull_unlock_cost(speaker, h)
                            tag = f'[{cost_val} cr]'
                        rows.append(f"{h.short_name} ({h.key}) {tag}")
                    self._say_to_player(
                        speaker,
                        guest,
                        "[STARSHIP HANGAR] " + " | ".join(rows) + " :: Use '!ship unlock <hull>', '!ship select <hull>', '!ship stage <hull> <planet>', '!ship shuttle [hull]', '!ship crew ...', '!ship upgrade ...', '!ship mission ...'.",
                    )
                elif s_sub == 'unlock' and s_rest:
                    _ok, msg = self._unlock_ship_hull(speaker, guest, s_rest)
                    self._say_to_player(speaker, guest, msg)
                elif s_sub in ('select', 'switch', 'active') and s_rest:
                    _ok, msg = self._select_ship_hull(speaker, guest, s_rest)
                    self._say_to_player(speaker, guest, msg)
                elif s_sub == 'stage':
                    st_toks = s_parts[1:]
                    if len(st_toks) >= 2:
                        _ok, msg = fleet_mod.stage_ship(self, guest, speaker, st_toks[0], ' '.join(st_toks[1:]))
                    elif len(st_toks) == 1:
                        _ok, msg = fleet_mod.stage_ship(self, guest, speaker, '', st_toks[0])
                    else:
                        msg = f"[STAGE] {speaker}: usage '!ship stage <hull> <planet>' (or '!ship stage <planet>')."
                    self._say_to_player(speaker, guest, msg)
                elif s_sub == 'shuttle':
                    _ok, msg = fleet_mod.shuttle_to_ship(self, guest, speaker, s_rest, clients=clients)
                    self._say_to_player(speaker, guest, msg)
                elif s_sub == 'crew':
                    c_toks = s_parts[1:]
                    c_sub = c_toks[0].lower() if c_toks else 'status'
                    c_arg = ' '.join(c_toks[1:]).strip() if len(c_toks) > 1 else ''
                    if c_sub == 'hire' and c_arg:
                        _ok, msg = fleet_mod.hire_or_promote_crew(self, guest, speaker, c_arg)
                    elif c_sub == 'fire' and c_arg:
                        _ok, msg = fleet_mod.fire_crew(self, speaker, c_arg)
                    elif c_sub == 'escrow' and c_arg:
                        _ok, msg = fleet_mod.deposit_fuel_escrow(self, guest, speaker, c_arg)
                    elif c_sub in ('menu', 'ui'):
                        cid_s = guest.get('id')
                        if cid_s is not None:
                            comlink_mod.open_ship_crew_menu(self, int(cid_s), speaker, guest)
                        continue
                    else:
                        msg = fleet_mod.format_fleet_summary(self, speaker)
                    self._say_to_player(speaker, guest, msg)
                elif s_sub == 'mission':
                    m_toks = s_parts[1:]
                    m_sub = m_toks[0].lower() if m_toks else 'claim'
                    m_arg = ' '.join(m_toks[1:]).strip() if len(m_toks) > 1 else 'ore'
                    if m_sub == 'start':
                        _ok, msg = fleet_mod.start_salvage_mission(self, guest, speaker, m_arg)
                    else:
                        _ok, msg = fleet_mod.claim_salvage_missions(self, speaker)
                    self._say_to_player(speaker, guest, msg)
                elif s_sub in ('upgrade', 'bay'):
                    u_toks = s_parts[1:]
                    if not u_toks or u_toks[0].lower() in ('list', 'status'):
                        msg = fleet_mod.format_fleet_summary(self, speaker)
                    elif len(u_toks) >= 2 and sandbox_mod.resolve_ship_hull(u_toks[0]) is not None:
                        _ok, msg = fleet_mod.upgrade_deck_bay(self, guest, speaker, u_toks[0], ' '.join(u_toks[1:]))
                    else:
                        _ok, msg = fleet_mod.upgrade_deck_bay(self, guest, speaker, '', ' '.join(u_toks))
                    self._say_to_player(speaker, guest, msg)
                elif s_sub == 'invite' and s_rest:
                    _ok, msg = self._invite_to_ship(speaker, guest, s_rest, clients)
                    self._say_to_player(speaker, guest, msg)
                elif s_sub in ('kick', 'uninvite', 'revoke') and s_rest:
                    _ok, msg = self._kick_from_ship(speaker, guest, s_rest, clients)
                    self._say_to_player(speaker, guest, msg)
                elif s_sub == 'board':
                    self._board_ship(speaker, guest, s_rest, clients=clients)
                else:
                    self._say_to_player(
                        speaker,
                        guest,
                        "[STARSHIP] Usage: '!ship list|fleet|unlock|select|stage|shuttle|crew|mission|upgrade|invite|kick|board|menu'.",
                    )
                continue
            elif vlow == '!board' and not arg:
                self._board_ship(speaker, guest, '', clients=clients)
                continue
            elif vlow in ('!jobs', '!board', '!case', '!verdict'):
                prec = self._ensure_player(speaker)
                lvl = self._effective_level(guest)
                if vlow == '!verdict':
                    active_m = [q for q in (prec.get('active_dynamic_quests') or []) if not q.get('completed') and q.get('archetype') == 'murder_investigation']
                    if not active_m:
                        self._say(f"{speaker}: no active Murder Investigation. Use '!jobs murder' or talk to the Planetary Arbiter.")
                        continue
                    q = active_m[0]
                    parts_v = arg.lower().split()
                    if not parts_v:
                        sus_list = ' | '.join(f"{i + 1}: {s['name']}" for i, s in enumerate(q.get('suspects') or ()))
                        self._say(f"[CASE] {q['title']} | Body={bool(q.get('corpse_examined'))} Clue={bool(q.get('evidence_examined'))} | Verdict: !verdict <1|2|bribe> ({sus_list})")
                    elif parts_v[0] == 'bribe':
                        idx_v = (int(parts_v[1]) - 1) if len(parts_v) > 1 and parts_v[1].isdigit() else int(q.get('culprit_index', 0))
                        self._resolve_murder_verdict(speaker, guest, q, idx_v, mode='bribe')
                    elif parts_v[0] in ('1', '2'):
                        self._resolve_murder_verdict(speaker, guest, q, int(parts_v[0]) - 1, mode='accuse')
                    else:
                        self._say(f"{speaker}: usage !verdict 1 | !verdict 2 | !verdict bribe")
                    continue
                if vlow == '!case':
                    active_dq = [q for q in (prec.get('active_dynamic_quests') or []) if not q.get('completed')]
                    if not active_dq:
                        self._say(f"{speaker}: no active dynamic contracts or murder cases. Use '!jobs' or click the Arbiter.")
                    else:
                        q0 = active_dq[0]
                        extra = f" | Body={bool(q0.get('corpse_examined'))} Clue={bool(q0.get('evidence_examined'))}" if q0.get('archetype') == 'murder_investigation' else ''
                        self._say(f"[CASE] {speaker}: '{q0['title']}'{extra} -> {q0.get('briefing') or q0.get('objective') or ''}")
                    continue
                if not self.board_offers and not sandbox_mod.is_ship_zone(self.zone.zone_id):
                    cmgr = getattr(self, 'conquest_mgr', None)
                    t_snap = cmgr.get_territory(self.zone.zone_id) if cmgr is not None else None
                    self.board_offers = story_mod.StoryDirector.compose_offers_for_player(
                        prec,
                        self.zone,
                        player_name=speaker,
                        player_level=lvl,
                        planet_hunting_zone=sandbox_mod.PLANET_HUNTING_ZONE.get(self.zone.planet),
                        rng=self.rng,
                        zone_owner=str((t_snap or {}).get('owner') or ''),
                    )
                sub_parts = arg.lower().split()
                sub = sub_parts[0] if sub_parts else ''
                if sub in ('murder', 'mystery', 'arbitrate'):
                    mq = dq_mod.generate_on_spot_quest(
                        self.ai_router,
                        self.zone,
                        'murder_investigation',
                        speaker,
                        lvl,
                        rng=self.rng,
                        planet_hunting_zone=sandbox_mod.PLANET_HUNTING_ZONE.get(self.zone.planet),
                    )
                    self._accept_dynamic_quest(speaker, guest, mq)
                elif sub == 'accept':
                    idx_s = (int(sub_parts[1]) - 1) if len(sub_parts) > 1 and sub_parts[1].isdigit() else 0
                    if 0 <= idx_s < len(self.board_offers):
                        self._accept_dynamic_quest(speaker, guest, self.board_offers[idx_s])
                    else:
                        self._say(f"{speaker}: pick contract #1..#{max(1, len(self.board_offers))} from '!jobs'.")
                elif sub == 'refresh':
                    cmgr = getattr(self, 'conquest_mgr', None)
                    t_snap = cmgr.get_territory(self.zone.zone_id) if cmgr is not None else None
                    self.board_offers = story_mod.StoryDirector.compose_offers_for_player(
                        prec,
                        self.zone,
                        player_name=speaker,
                        player_level=lvl,
                        planet_hunting_zone=sandbox_mod.PLANET_HUNTING_ZONE.get(self.zone.planet),
                        rng=self.rng,
                        zone_owner=str((t_snap or {}).get('owner') or ''),
                    )
                    summary = ' | '.join(f"{i + 1}) {o['title']}" for i, o in enumerate(self.board_offers[:3]))
                    self._say(f"[JOB BOARD] {self.zone.planet}: {summary} (or '!jobs accept 1' / '!jobs murder')")
                else:
                    summary = ' | '.join(f"{i + 1}) {o['title']} [{o.get('target_zone', '')}]" for i, o in enumerate(self.board_offers[:3]))
                    self._say(f"[JOB BOARD] {summary or 'No contracts here.'} | Accept: '!jobs accept <1..3>' or '!jobs murder'")
                continue
            elif vlow == '!help':
                self._say(
                    'Commands: !menu | !shop | !buy | !sell | !bank | !trade | !vendor | !craft | !attune | !ops | !o | '
                    '!guild | !g | /w <p> | !r | !recap | !status | !jobs | !story | !turnin | !party | !hire | !dismiss | !merc | !bounty | !title | !event | !rift | !travel <z> | !boss'
                )
            elif vlow == '!guild':
                self._handle_guild_command(speaker, guest, arg, clients)
            elif vlow in ('!g', '!gchat'):
                ok, msg = self.guild_mgr.guild_chat(self, speaker, guest, arg, clients)
                if not ok:
                    self._say_private(speaker, guest, msg)
            elif vlow in ('!w', '!tell', '!whisper'):
                w_target, _, w_body = arg.partition(' ')
                ok, msg = self.whisper_mgr.whisper(self, speaker, guest, w_target, w_body, clients)
                if not ok:
                    self._say_private(speaker, guest, msg)
            elif vlow == '!r':
                ok, msg = self.whisper_mgr.reply(self, speaker, guest, arg, clients)
                if not ok:
                    self._say_private(speaker, guest, msg)
            elif vlow == '!recap':
                prec = self._ensure_player(speaker, refresh_from_disk=True)
                rec = str(prec.get('last_death_recap') or '').strip()
                self._say_private(
                    speaker,
                    guest,
                    f"[DEATH RECAP] {speaker}: {rec}" if rec else f"{speaker}: no recent defeat recorded.",
                )
            elif vlow in ('!menu', '!comlink'):
                cid = guest.get('id')
                if cid is None:
                    self._say(f'{speaker}: Comlink UI requires an active game client connection.')
                else:
                    comlink_mod.open_main_comlink(self, int(cid), speaker, guest)
            elif vlow == '!shop':
                alow = arg.strip().lower()
                if alow == 'menu':
                    cid = guest.get('id')
                    if cid is not None:
                        comlink_mod.open_shop_menu(self, int(cid), speaker, guest)
                elif not alow:
                    self._say(econ_mod.format_shop_summary(self))
                elif alow.isdigit() and 1 <= int(alow) <= 5:
                    self._say(econ_mod.format_shop_summary(self, int(alow)))
                else:
                    self._say(f"{speaker}: usage '!shop [1..5 | menu]' or '!buy <code> [qty]'.")
            elif vlow == '!buy':
                parts = arg.split()
                if not parts:
                    self._say(f"{speaker}: usage '!buy <code_or_name> [qty=1]'. Type '!shop' for tiers.")
                else:
                    qty = 1
                    item_q = arg.strip()
                    if len(parts) >= 2 and parts[-1].isdigit():
                        qty = int(parts[-1])
                        item_q = ' '.join(parts[:-1])
                    _, msg = econ_mod.buy_item(self, guest, speaker, item_q, qty)
                    self._say(msg)
            elif vlow == '!sell':
                parts = arg.split()
                if not parts:
                    self._say(f"{speaker}: usage '!sell <item_or_#> [qty=1]'.")
                else:
                    qty = 1
                    item_q = arg.strip()
                    if len(parts) >= 2 and parts[-1].isdigit():
                        qty = int(parts[-1])
                        item_q = ' '.join(parts[:-1])
                    _, msg = econ_mod.sell_item(self, guest, speaker, item_q, qty)
                    self._say(msg)
            elif vlow == '!bank':
                parts = arg.split()
                sub = parts[0].lower() if parts else ''
                if not sub or sub == 'status':
                    self._say(econ_mod.bank_summary(self, guest, speaker))
                elif sub == 'menu':
                    cid = guest.get('id')
                    if cid is not None:
                        comlink_mod.open_bank_menu(self, int(cid), speaker, guest)
                elif sub in ('deposit', 'dep', 'store') and len(parts) >= 2:
                    qty = 1
                    target_tok = parts[1]
                    if len(parts) >= 3 and parts[-1].isdigit():
                        qty = int(parts[-1])
                        target_tok = ' '.join(parts[1:-1])
                    _, msg = econ_mod.bank_deposit(self, guest, speaker, target_tok, qty)
                    self._say(msg)
                elif sub in ('withdraw', 'get', 'take') and len(parts) >= 2:
                    qty = 1
                    target_tok = parts[1]
                    if len(parts) >= 3 and parts[-1].isdigit():
                        qty = int(parts[-1])
                        target_tok = ' '.join(parts[1:-1])
                    _, msg = econ_mod.bank_withdraw(self, guest, speaker, target_tok, qty)
                    self._say(msg)
                else:
                    self._say(f"{speaker}: usage '!bank [deposit <amt|item> [qty] | withdraw <amt|item|#> [qty] | menu]'.")
            elif vlow == '!trade':
                self._handle_trade_command(speaker, guest, arg, clients)
            elif vlow in ('!vendor', '!vendors'):
                vendors_mod.handle_vendor_command(self, speaker, guest, arg, clients)
            elif vlow == '!bazaar':
                vendors_mod.handle_bazaar_command(self, speaker, guest, arg, clients)
            elif vlow == '!survey':
                craft_mod.handle_survey_command(self, speaker, guest, arg)
            elif vlow == '!craft':
                craft_mod.handle_craft_command(self, speaker, guest, arg, clients)
            elif vlow in ('!harvester', '!harvesters'):
                craft_mod.handle_harvester_command(self, speaker, guest, arg)
            elif vlow == '!re':
                craft_mod.handle_re_command(self, speaker, guest, arg)
            elif vlow == '!repair':
                craft_mod.handle_repair_command(self, speaker, guest, arg)
            elif vlow == '!respec':
                _, msg = econ_mod.respec_player(self, guest, speaker, confirm=(arg.strip().lower() == 'confirm'))
                self._say(msg)
            elif vlow == '!taunt':
                comlink_mod.taunt_nearest_hostile(self, guest, speaker)
            elif vlow in ('!holodeck', '!practice'):
                self._handle_holodeck_command(speaker, guest, arg, clients, now)
            elif vlow == '!status':
                prec = self._ensure_player(speaker)
                lvl = self._effective_level(guest)
                bcur, btot = self._boss_human_phase()
                if self.boss and self.boss['id']:
                    boss_state = f"{self.boss['name']} P{bcur}/{btot}"
                elif self._zone_is_safe() or self.zone.kind in ('hq', 'sanctuary', 'cantina'):
                    boss_state = 'Sanctuary'
                else:
                    boss_state = 'Respawning'
                aff_str = ','.join(prec.get('affiliations') or ()) or 'freelancer'
                party = self._party_of(speaker)
                p_str = f"Party#{party['id']}({len(party['members'])})" if party else 'Solo'
                aval = int(prec.get('alignment', 50))
                aband = self._alignment_band(aval)
                self._say(
                    f"{speaker} ({prec.get('class_key') or 'soldier'}@{prec.get('district') or 'hub_plaza'}): "
                    f"Lv {lvl}, {prec['rank']}, {p_str}, Align {aval}({aband}), PvP {int(prec.get('pvp_kills') or 0)}/{int(prec.get('pvp_deaths') or 0)}, "
                    f"Bounty {int(prec.get('bounty_credits') or 0)}cr, Groups [{aff_str}], Quests {prec['quests_completed']} | {boss_state}"
                )
            elif vlow in ('!party', '!group'):
                self._handle_party_command(speaker, guest, arg, clients)
            elif vlow == '!ops':
                self._handle_ops_command(speaker, guest, arg, clients)
            elif vlow in ('!o', '!opschat'):
                ok_oc, msg_oc = self.ops_mgr.ops_chat(self, speaker, guest, arg, clients)
                if not ok_oc:
                    self._say_private(speaker, guest, msg_oc)
            elif vlow == '!attune':
                ap = arg.strip().split()
                if ap and ap[0].lower() in ('use', 'bind') and len(ap) >= 2:
                    _, msg_a = raids_mod.use_transponder_key(self, speaker, ap[1])
                else:
                    msg_a = raids_mod.format_attunement_status(self, speaker, arg)
                self._say_to_player(speaker, guest, msg_a)
            elif vlow == '!rally':
                self._handle_rally_command(speaker, guest, arg, clients, by_id, now)
            elif vlow == '!rift':
                self._handle_rift_command(speaker, guest, arg, now)
            elif vlow == '!claim':
                self._handle_claim_command(speaker, guest, now)
            elif vlow == '!align':
                self._handle_align_command(speaker, guest, arg)
            elif vlow == '!pvp':
                self._handle_pvp_command(speaker, guest, arg, now)
            elif vlow == '!peace':
                self._handle_peace_command(speaker, guest, now)
            elif vlow == '!zones':
                flt = arg.lower()
                matches = [
                    z for z in sandbox_mod.SANDBOX_ZONES
                    if not flt or flt in z.zone_id or flt in z.planet.lower() or flt in z.label.lower() or flt in z.kind.lower()
                ]
                if not matches:
                    self._say(f"{speaker}: no zones matching '{arg}'.")
                else:
                    bits = [f"{z.zone_id}({'HQ' if z.kind == 'hq' else z.planet})" for z in matches[:11]]
                    tail = f" (+{len(matches) - 11} more)" if len(matches) > 11 else ''
                    self._say(f"[ZONES] {' | '.join(bits)}{tail}")
            elif vlow in ('!where', '!radar'):
                gpos = (guest.get('guest') or {}).get('position') or self.districts.get('hub_plaza') or (0.0, 0.0, 0.0)
                prec = self._ensure_player(speaker)
                near_parts = []
                # Nearest live camp
                live_camps = [c for c in self.camps if c.get('mobs')]
                if live_camps:
                    nc = min(live_camps, key=lambda c: math.dist(gpos[:2], c['anchor'][:2]))
                    cdist, cdir = self._compass_bearing(gpos, nc['anchor'])
                    near_parts.append(f"Camp {nc['name']} {cdist:.0f}m {cdir}")
                live_pats = [p for p in self.patrols if p.get('mob_id') is not None and p.get('waypoints')]
                if live_pats:
                    np = min(live_pats, key=lambda p: math.dist(gpos[:2], p['waypoints'][p['wp_idx'] % len(p['waypoints'])][:2]))
                    ppos = np['waypoints'][np['wp_idx'] % len(np['waypoints'])]
                    pdist, pdir = self._compass_bearing(gpos, ppos)
                    near_parts.append(f"Patrol {pdist:.0f}m {pdir}")
                stocked_chests = [r for r in self.container_timers.values() if r.get('has_loot') and r.get('pos')]
                if stocked_chests:
                    nr = min(stocked_chests, key=lambda r: math.dist(gpos[:2], r['pos'][:2]))
                    rdist, rdir = self._compass_bearing(gpos, nr['pos'])
                    near_parts.append(f"Chest {rdist:.0f}m {rdir}")
                if self.hub_legends:
                    nleg = min(self.hub_legends.values(), key=lambda l: math.dist(gpos[:2], (l.get('pos') or gpos)[:2]))
                    ldist, ldir = self._compass_bearing(gpos, nleg.get('pos') or gpos)
                    near_parts.append(f"{nleg['name']} {ldist:.0f}m {ldir}")
                self._say(f"[RADAR] {self.zone.zone_id} ({prec.get('district') or 'hub_plaza'}): {' | '.join(near_parts) or 'area clear'}")
            elif vlow == '!boss':
                if not self.boss:
                    self._say(f"[BOSS] {self.zone.label} is a Sanctuary / HQ (no World Boss here).")
                elif self.boss.get('id') is None:
                    eta = max(0, int(round(float(self.boss.get('dead_until') or 0.0) - now)))
                    self._say(f"[BOSS] {self.boss['name']} is defeated — respawns in {eta}s.")
                else:
                    gpos = (guest.get('guest') or {}).get('position') or (0.0, 0.0, 0.0)
                    bdist, bdir = self._compass_bearing(gpos, self.boss['anchor'])
                    bcur, btot = self._boss_human_phase()
                    bid = int(self.boss['id'])
                    bhp = self.boss['maxhp']
                    bmhp = self.boss['maxhp']
                    try:
                        st = self._sandbox_op('npc_status', bid)
                        if int(st.get('maxhp') or 0) > 0:
                            bhp = int(st.get('hp') or bhp)
                            bmhp = int(st.get('maxhp') or bmhp)
                    except RuntimeError:
                        pass
                    pct = int(round((bhp * 100.0) / max(1, bmhp)))
                    self._say(f"[BOSS] {self.boss['name']} P{bcur}/{btot} | {bhp}/{bmhp} HP ({pct}%) | {bdist:.0f}m {bdir}")
            elif vlow == '!unstuck':
                cd_left = float(self._unstuck_cd.get(speaker, 0.0)) - now
                g = guest.get('guest') or {}
                if int(g.get('hp') or 0) <= 0 or speaker in self._downed_players:
                    self._say(f"{speaker}: wait for Medbay evacuation before using !unstuck.")
                elif cd_left > 0.0:
                    self._say(f"{speaker}: !unstuck ready in {int(math.ceil(cd_left))}s.")
                else:
                    prec = self._ensure_player(speaker)
                    dname = (prec.get('district') or 'hub_plaza') if arg.lower() == 'local' else 'hub_plaza'
                    dpt = self.districts.get(dname) or self.districts.get('hub_plaza') or (0.0, 0.0, 0.0)
                    cid = guest.get('id')
                    tref = str(int(cid)) if cid is not None else speaker
                    dpt = self._safe_point(dpt, clearance=0.75)
                    self._move_guest(tref, dpt)
                    prec['district'] = dname
                    self._dirty_players.add(speaker)
                    self._save_players()
                    self._unstuck_cd[speaker] = now + 15.0
                    self._say(f"[UNSTUCK] {speaker} returned cleanly to {dname}.")
            elif vlow in ('!time', '!settime'):
                if vlow == '!settime' and arg:
                    aliases = {'dawn': 6.0, 'day': 12.5, 'noon': 12.5, 'dusk': 18.25, 'sunset': 18.25, 'night': 0.5, 'midnight': 0.0}
                    try:
                        target_hr = aliases[arg.lower()] if arg.lower() in aliases else float(arg)
                        hr = self.broadcast_world_clock(target_hr, enabled=True)
                        self._say(f"[WORLD TIME] Solar clock set to {int(hr):02d}:{int((hr % 1) * 60):02d} ({self.world_phase_name(hr)}).")
                    except ValueError:
                        self._say(f"{speaker}: usage !settime <0..24 | dawn|day|dusk|night>")
                else:
                    hr = self.current_world_hour(now)
                    self._say(f"[WORLD TIME] {int(hr):02d}:{int((hr % 1) * 60):02d} ({self.world_phase_name(hr)}, cycle={int(self.config.day_night_cycle_sec)}s).")
            elif vlow == '!abandon':
                prec = self._ensure_player(speaker)
                cleared = []
                if prec.get('active_quest') is not None:
                    prec['active_quest'] = None
                    cleared.append('bounty')
                if prec.get('active_faction_quest') is not None:
                    prec['active_faction_quest'] = None
                    cleared.append('faction quest')
                if speaker in self.trials:
                    cleared.append('trial')
                if speaker in self.hidden_spawns:
                    cleared.append('hidden quest')
                dq_list = list(prec.get('active_dynamic_quests') or [])
                incomplete_dq = [q for q in dq_list if not q.get('completed')]
                if incomplete_dq:
                    for qd in incomplete_dq:
                        self._despawn_dynamic_quest_props(str(qd.get('qid') or qd.get('id') or ''))
                    prec['active_dynamic_quests'] = [q for q in dq_list if q.get('completed')]
                    cleared.append('dynamic contracts')
                self._despawn_personal_champion(speaker)
                if cleared:
                    self._dirty_players.add(speaker)
                    self._save_players()
                    self._say(f"[ABANDON] {speaker} abandoned {', '.join(cleared)}.")
                else:
                    self._say(f"{speaker}: you have no active quest or trial to abandon.")
            elif vlow == '!rest':
                hub_pt = self.districts.get('hub_plaza') or (0.0, 0.0, 0.0)
                gpos = (guest.get('guest') or {}).get('position') or hub_pt
                cd_left = float(self._rest_cd.get(speaker, 0.0)) - now
                near_hostile = False
                for camp in self.camps:
                    if camp.get('mobs') and math.dist(gpos[:2], camp['anchor'][:2]) <= 18.0:
                        near_hostile = True
                        break
                if self.boss and self.boss.get('id') and math.dist(gpos[:2], self.boss['anchor'][:2]) <= 22.0:
                    near_hostile = True
                if not self._zone_is_safe():
                    self._say(f"{speaker}: !rest is only available inside a City Hub / Safe Zone (not in hostile open-world zones).")
                elif near_hostile:
                    self._say(f"{speaker}: cannot !rest while enemies threaten nearby!")
                elif cd_left > 0.0:
                    self._say(f"{speaker}: !rest ready in {int(math.ceil(cd_left))}s.")
                else:
                    cid = guest.get('id')
                    tref = str(int(cid)) if cid is not None else speaker
                    try:
                        self._sandbox_op(
                            'move', tref,
                            f'{float(gpos[0]):.2f}', f'{float(gpos[1]):.2f}', f'{float(gpos[2]):.2f}', 9999,
                        )
                        self._give_item_to_guest(tref, 'g_i_medeqpmnt01')
                        self._rest_cd[speaker] = now + 30.0
                        self._say(f"[REST] {speaker} recovered full vitality at hub_plaza and packed a spare Medpac.")
                    except RuntimeError:
                        self._say(f"{speaker}: unable to rest right now.")
            elif vlow == '!factions':
                parts = [
                    f"{f.faction_id}({factions_mod.hq_zone_for_mode(f.faction_id, self.config.galaxy_mode)})"
                    for f in factions_mod.FACTIONS
                ]
                self._say(f"[FACTIONS] {' | '.join(parts)}")
            elif vlow == '!echoes':
                prec = self._ensure_player(speaker, refresh_from_disk=True)
                held = list(prec.get('revan_echoes') or ())
                all_keys = ('star_forge', 'ravager', 'malachor', 'rift')
                marks = [f"{k}:{'OK' if k in held else '--'}" for k in all_keys]
                self._say(f"[REVAN ECHOES] {speaker} ({len(held)}/4): {' | '.join(marks)}")
            elif vlow == '!join':
                self._join_faction(guest, arg)
            elif vlow == '!leave':
                self._leave_faction(guest, arg)
            elif vlow == '!rep':
                prec = self._ensure_player(speaker)
                affs = list(prec.get('affiliations') or ())
                rep_map = prec.get('reputation') or {}
                if not affs and not rep_map:
                    self._say(f"{speaker}: no faction standings yet. Use '!factions' and visit an HQ recruiter for lore induction.")
                else:
                    bits = []
                    for fid in sorted(set(affs) | set(rep_map.keys())):
                        sp = factions_mod.FACTION_BY_ID.get(fid)
                        val = int(rep_map.get(fid, 0))
                        _, rtitle = factions_mod.rank_for_reputation(sp, val) if sp else (0, 'Member')
                        mark = '*' if fid in affs else ''
                        conflicts = factions_mod.active_rival_conflicts(prec, fid)
                        c_tag = '!RIVAL' if conflicts else ''
                        bits.append(f"{mark}{sp.short_label if sp else fid}: {rtitle} ({val}{c_tag})")
                    self._say(f"[REP] {speaker}: {' | '.join(bits)}")
            elif vlow == '!perks':
                prec = self._ensure_player(speaker)
                bonuses = factions_mod.passive_bonuses_for_player(prec)
                unlocked = prec.get('unlocked_perks') or []
                self._say(f"[PERKS] {speaker}: {len(unlocked)} unlocked ({', '.join(unlocked) or 'none'}) | XP x{bonuses['xp_mult']}, Credits x{bonuses['credit_mult']}, Drop +{int(bonuses['drop_bonus'] * 100)}%")
            elif vlow == '!quest':
                self._assign_or_turn_in_faction_quest(guest, arg)
            elif vlow == '!hidden':
                self._handle_hidden_quest(guest, arg)
            elif vlow == '!talk':
                lt = self.merc_mgr.lieutenant_for_owner(speaker) if (hasattr(self, 'merc_mgr') and self.merc_mgr is not None) else None
                if not arg:
                    npc_names = ', '.join(f"{r['name']}({r['role']})" for r in self.hub_legends.values())
                    lt_hint = f", {lt['name']}(lieutenant)" if lt is not None else ''
                    self._say(f"{speaker}: NPCs here: {npc_names or 'none'}{lt_hint}. Use '!talk <role_or_name> [message]'.")
                else:
                    who_q, _, speech_q = arg.partition(' ')
                    wlow = who_q.lower()
                    lt_handled = False
                    if lt is not None:
                        lt_name_low = str(lt.get('name') or '').strip().lower()
                        alow = arg.strip().lower()
                        if lt_name_low and (alow == lt_name_low or alow.startswith(lt_name_low + ' ')):
                            self.merc_mgr.talk_to_lieutenant(self, guest, speaker, arg[len(lt_name_low):].strip(), now=now)
                            lt_handled = True
                        elif wlow in ('lieutenant', 'lt') or (wlow and wlow in lt_name_low.split()):
                            self.merc_mgr.talk_to_lieutenant(self, guest, speaker, speech_q.strip(), now=now)
                            lt_handled = True
                    elif wlow in ('lieutenant', 'lt') and hasattr(self, 'merc_mgr') and self.merc_mgr is not None:
                        self.merc_mgr.talk_to_lieutenant(self, guest, speaker, speech_q.strip(), now=now)
                        lt_handled = True
                    if not lt_handled:
                        npc_pool = list(self.hub_legends.values())
                        if isinstance(self.quest_broker, dict):
                            npc_pool.append(self.quest_broker)
                        match = next(
                            (
                                rec for rec in npc_pool
                                if wlow == str(rec.get('role') or '').lower()
                                or wlow in ('arbiter', 'broker') and rec.get('role') == 'quest_broker'
                                or wlow in str(rec.get('name') or '').lower()
                                or wlow == str(rec.get('tag') or '').lower()
                            ),
                            None,
                        )
                        if match is None:
                            self._say(f"{speaker}: no command NPC matching '{who_q}' here.")
                        else:
                            self._talk_to_hq_npc(guest, match, speech=speech_q.strip())
            elif vlow == '!prestige':
                self._promote_prestige_class(speaker, guest, arg)
            elif vlow == '!class':
                req_cls = arg.lower()
                if req_cls not in self.STARTER_KITS:
                    self._say(f"{speaker}: choose !class soldier, scout, or scoundrel.")
                else:
                    n_new = self._grant_starter_kit(guest, req_cls, announce=False)
                    self._say(f"[CLASS] {speaker} locked {req_cls.title()} loadout ({n_new} new kit items delivered).")
            elif vlow == '!spawn':
                req_d = arg.lower()
                if req_d not in self.districts:
                    self._say(f"{speaker}: districts here are {', '.join(self.districts.keys())}.")
                else:
                    cid = guest.get('id')
                    tref = str(int(cid)) if cid is not None else speaker
                    prec = self._ensure_player(speaker)
                    prec['district'] = req_d
                    self._dirty_players.add(speaker)
                    self._move_guest(tref, self.districts[req_d])
                    self._save_players()
                    self._say(f"[SPAWN] {speaker} deployed to district {req_d}.")
            elif vlow == '!loot':
                self._claim_nearby_chest(guest, time.monotonic())
            elif vlow == '!travel':
                if sandbox_mod.is_ship_zone(self.zone.zone_id):
                    sinfo = self._ship_instance_for(speaker, refresh_owner=True)
                    if not sinfo['is_captain']:
                        self._say_to_player(
                            speaker,
                            guest,
                            f"[STARSHIP] Only Party Leader {sinfo['owner']} can pilot {sinfo['owner']}'s {sinfo['hull_name']} (or '!party leave' to fly solo).",
                        )
                        continue
                    spec_dest = sandbox_mod.resolve_zone(arg)
                    dest_id = spec_dest.zone_id if spec_dest is not None else str(arg or '').strip().lower()
                    if self._chart_ebon_hawk_course(speaker, dest_id, clients):
                        self._disembark_ebon_hawk_crew(speaker, guest, dest_id, clients)
                else:
                    self._travel_to_zone(speaker, arg, guest_entry=guest)
            elif vlow == '!bounty':
                alow_b = arg.strip().lower()
                if alow_b in ('daily', 'local', 'camp'):
                    self._assign_or_turn_in_bounty(guest)
                elif alow_b == 'menu':
                    cid_b = guest.get('id')
                    if cid_b is not None:
                        comlink_mod.open_bounties_and_titles_menu(self, int(cid_b), speaker, guest)
                elif alow_b.startswith('claim') and hasattr(self, 'bounty_mgr') and self.bounty_mgr is not None:
                    _, msg_b = self.bounty_mgr.claim_completed(self, guest, speaker, alow_b[5:].strip())
                    self._say(msg_b)
                elif hasattr(self, 'bounty_mgr') and self.bounty_mgr is not None:
                    for ln in self.bounty_mgr.format_weekly_lines(self, speaker):
                        self._say(ln)
                else:
                    self._assign_or_turn_in_bounty(guest)
            elif vlow in ('!title', '!titles'):
                if hasattr(self, 'bounty_mgr') and self.bounty_mgr is not None:
                    tp = arg.strip().split()
                    if tp and tp[0].lower() in ('set', 'equip') and len(tp) >= 2:
                        _, msg_t = self.bounty_mgr.set_active_title(self, speaker, ' '.join(tp[1:]), guest_entry=guest)
                        self._say(msg_t)
                    elif tp and tp[0].lower() in ('clear', 'none', 'off'):
                        _, msg_t = self.bounty_mgr.set_active_title(self, speaker, 'clear', guest_entry=guest)
                        self._say(msg_t)
                    elif tp and tp[0].lower() == 'menu' and guest.get('id') is not None:
                        comlink_mod.open_titles_menu(self, int(guest['id']), speaker, guest, page=0)
                    else:
                        self._say(self.bounty_mgr.format_title_summary(self, speaker))
            elif vlow == '!hire':
                if hasattr(self, 'merc_mgr') and self.merc_mgr is not None:
                    _, msg_h, _ = self.merc_mgr.hire_merc(self, guest, speaker, arg or 'tank')
                    self._say(msg_h)
            elif vlow == '!dismiss':
                if hasattr(self, 'merc_mgr') and self.merc_mgr is not None:
                    _, msg_d = self.merc_mgr.dismiss_for_owner(self, speaker, arg or 'all')
                    self._say(msg_d)
            elif vlow in ('!merc', '!mercs', '!squad'):
                if hasattr(self, 'merc_mgr') and self.merc_mgr is not None:
                    if arg.strip().lower() == 'menu' and guest.get('id') is not None:
                        comlink_mod.open_mercenary_menu(self, int(guest['id']), speaker, guest, page=0)
                    else:
                        self._say(self.merc_mgr.format_roster(self, speaker))
            elif vlow in ('!lieutenant', '!lt'):
                if hasattr(self, 'merc_mgr') and self.merc_mgr is not None:
                    lp = arg.strip().split(None, 1)
                    lsub = lp[0].lower() if lp else 'status'
                    larg = lp[1].strip() if len(lp) > 1 else ''
                    if lsub in ('summon', 'call', 'spawn'):
                        _, msg_lt, _ = self.merc_mgr.summon_lieutenant(self, guest, speaker, larg, now=now)
                        self._say_to_player(speaker, guest, msg_lt)
                    elif lsub in ('dismiss', 'unsummon', 'retire'):
                        _, msg_lt = self.merc_mgr.dismiss_lieutenant(self, speaker)
                        self._say_to_player(speaker, guest, msg_lt)
                    elif lsub in ('personality', 'persona', 'bio'):
                        _, msg_lt = self.merc_mgr.customize_lieutenant(self, speaker, personality=larg)
                        self._say_to_player(speaker, guest, msg_lt)
                    elif lsub in ('rename', 'name'):
                        _, msg_lt = self.merc_mgr.customize_lieutenant(self, speaker, name=larg)
                        self._say_to_player(speaker, guest, msg_lt)
                    elif lsub == 'talk':
                        self.merc_mgr.talk_to_lieutenant(self, guest, speaker, larg, now=now)
                    elif lsub == 'menu' and guest.get('id') is not None:
                        comlink_mod.open_lieutenant_menu(self, int(guest['id']), speaker, guest)
                    else:
                        self._say_to_player(speaker, guest, self.merc_mgr.format_lieutenant_status(self, speaker))
            elif vlow == '!event':
                if hasattr(self, 'event_mgr') and self.event_mgr is not None:
                    self._say(self.event_mgr.status_summary(self, now))
            elif vlow == '!jedi':
                self._join_faction(guest, 'jedi_order')
            elif vlow == '!sith':
                self._join_faction(guest, 'sith_academy')
            elif vlow in ('!tech', '!spec', '!commando', '!hunter', '!gunslinger'):
                self._say(
                    f"{speaker}: {vlow} chat commands are retired — use quickbar Ion/Sonic/Thermal Grenades in combat "
                    "and Row 2 on any Operations Board for Level 8+ Class Promotion."
                )
            elif vlow in ('!story', '!chronicle'):
                prec = self._ensure_player(speaker, refresh_from_disk=True)
                self._say(story_mod.format_story_chronicle(prec))
            elif vlow == '!turnin':
                prec = self._ensure_player(speaker)
                gpos = (guest.get('guest') or {}).get('position') or self.districts.get('hub_plaza') or (0.0, 0.0, 0.0)
                npc_pool = list(self.hub_legends.values())
                if isinstance(self.quest_broker, dict):
                    npc_pool.append(self.quest_broker)
                near_patron = any(
                    math.dist(gpos[:2], (nr.get('pos') or gpos)[:2]) <= 16.0
                    for nr in npc_pool
                )
                if not near_patron:
                    self._say(f"{speaker}: approach your Quest Broker or Faction Leader NPC first before turning in.")
                    continue
                active_ti = next(
                    (
                        q for q in (prec.get('active_dynamic_quests') or ())
                        if isinstance(q, dict) and not q.get('completed')
                        and ((dq_mod.current_stage(q) or {}).get('kind') == 'return_turnin')
                    ),
                    None,
                )
                if active_ti is None:
                    any_act = next((q for q in (prec.get('active_dynamic_quests') or ()) if isinstance(q, dict) and not q.get('completed')), None)
                    if any_act is not None:
                        self._handle_dynamic_quest_turnin(speaker, guest, any_act)
                    else:
                        self._say(f"{speaker}: no active dynamic contract waiting for turn-in.")
                else:
                    self._handle_dynamic_quest_turnin(speaker, guest, active_ti)
            elif vlow in ('!conquest', '!warmap'):
                self._handle_conquest_command(speaker, guest, arg)
            elif vlow == '!councils':
                cid = int((guest or {}).get('id') or 0)
                comlink_mod.open_influence_book_menu(self, cid, speaker, guest, page=0)
            elif vlow == '!ask':
                pool_npcs = list(self.hub_legends.values())
                if isinstance(self.quest_broker, dict):
                    pool_npcs.insert(0, self.quest_broker)
                npc_target = pool_npcs[0] if pool_npcs else dict(name='Sector Envoy', role='envoy', faction_id='', title='Information Broker')
                self._dispatch_grounded_npc_dialogue(guest, npc_target, arg or 'What news in this sector?')
            else:
                self._say(f"{speaker}: unknown command '{verb}'. Type !help.")
