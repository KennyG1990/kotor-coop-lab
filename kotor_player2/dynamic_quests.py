"""Grounded LLM Dynamic Quest & Manaan-Style Murder-Mystery Engine (`kotor_player2/dynamic_quests.py`).

Generates infinitely repeatable, end-to-end playable KotOR MMO quests across 5 verified
in-engine archetypes (`cull_hunt`, `bounty_execution`, `salvage_recovery`, `sabotage_sweep`,
`murder_investigation`).

Design rule ("Grounded Capability Compiler"):
  1. Code locks the target zone, clickable 3D prop/NPC bindings (`spawn_placeable` / `spawn`),
     and forensic truth tables (`culprit_index`, contradictions, rewards) BEFORE any LLM text runs.
  2. The LLM authors in-universe KotOR titles, briefings, alibis, clues, and dialogue inside
     strict JSON schemas, falling back deterministically offline.
  3. NPCs answering player questions (`"Is there anything I can do here?"`) receive the exact
     live job-board offers & case files in their system prompt, so they never invent quests
     the server cannot physically execute and reward across XP, Credits, Items, Reputation,
     Patron Opinion/Influence, and Alignment.
"""
import hashlib
import random
import uuid

from . import factions as factions_mod, quest_journal, sandbox as sandbox_mod

QUEST_ARCHETYPES = (
    'cull_hunt',
    'bounty_execution',
    'salvage_recovery',
    'sabotage_sweep',
    'murder_investigation',
)

# Verified placeables.2da row IDs from test-install/data/2da.bif
PLC_CORPSE = 42          # PLC_GenCrps
PLC_METAL_CASE = 138     # PLC_Bag02 (forensic locker / contraband case)
PLC_COMP_PANEL = 23      # PLC_CompPnl (network relay / security terminal)
PLC_FOOTLOCKER = 39      # PLC_FootLker (salvage stash)

# Verified non-unique retail reward templates (is_unique_item == False)
QUEST_REWARD_ITEMS = (
    ('g_w_vbroswrd04', 'Echani Vibroblade'),
    ('g_w_blstrrfl001', 'Heavy Blaster Rifle'),
    ('g_w_dsrptpstl001', 'Disruptor Pistol'),
    ('g_a_class5001', 'Heavy Combat Suit'),
    ('g_a_clothes05', 'Noble Acolyte Robes'),
    ('g_i_medeqpmnt04', 'Advanced Medpac'),
    ('g_i_frarmbnds01', 'Arkanian Energy Shield'),
    ('g_w_iongren01', 'Ion Grenade'),
)

PLANET_PATRON_FACTION = {
    'Korriban': ('sith_academy', 'Sith Academy Oversight'),
    'Dantooine': ('jedi_order', 'Enclave Peacekeepers'),
    'Taris': ('hidden_beks', 'Upper City Directorate'),
    'Tatooine': ('hunters_lodge', "Anchorhead Hunter's Lodge"),
    'Manaan': ('republic_fleet', 'Ahto High Court'),
    'Kashyyyk': ('wookiee_resistance', 'Czerka & Elder Arbiter'),
    'Lehon': ('jedi_order', 'Expedition Command'),
    'Mandalore Sector': ('mandalorians', 'Crusader Arbiters'),
    'Nar Shaddaa': ('the_exchange', 'Exchange Refugee Relief'),
    'Telos': ('republic_fleet', 'Citadel Restoration Security'),
    'Dxun': ('mandalorians', 'Mandalorian Clan Arbiters'),
}

PLANET_FLAVOR = {
    'Korriban': dict(
        broker_name='Inquisitor Drexus',
        broker_title='Sith Academy Investigator',
        broker_tpl='g_sithcomm01',
        hostile_label='Valley Tuk\'ata & Rogue Acolytes',
        fugitives=('Darth Karrid\'s Deserter', 'Apprentice Vaelen'),
        victims=('Acolyte Taren', 'Overseer Malrik', 'Archivist Soren'),
        suspects=(
            ('Apprentice Korren', 'Sith Hopeful', 'g_darkjedi01'),
            ('Quartermaster Vexis', 'Academy Supply Clerk', 'n_sithsoldier'),
            ('Acolyte Nyssa', 'Tomb Excavations Lead', 'g_darkjedi02'),
        ),
        locations=('Dreshdae Cantina Dock', 'Tomb Threshold', 'Czerka Loading Ramp'),
    ),
    'Dantooine': dict(
        broker_name='Marshal Brenna',
        broker_title='Enclave Security Liaison',
        broker_tpl='n_repoff',
        hostile_label='Rampaging Kath Hounds & Raiders',
        fugitives=('Ex-Padawan Jarek', 'Mandalorian Scout Vorn'),
        victims=('Settler Daron Shen', 'Padawan Lirra', 'Merchant Hollis'),
        suspects=(
            ('Foreman Garik', 'Agricorps Surveyor', 'n_commm'),
            ('Mercenary Tyla', 'Off-World Bodyguard', 'g_mandalor01'),
            ('Initiate Kaelen', 'Archives Runner', 'n_commm'),
        ),
        locations=('Matale Boundary Wall', 'Enclave Hangar Alcove', 'Courtyard Creek'),
    ),
    'Taris': dict(
        broker_name='Inspector Garren',
        broker_title='Upper City Arbiter',
        broker_tpl='n_repoff',
        hostile_label='Black Vulkar Swoopers & Rakghouls',
        fugitives=('Rikard the Swoop Slicer', 'Bounty Enforcer Krax'),
        victims=('Courier Selene', 'Cantina Broker Zeth', 'Republic Informant Dax'),
        suspects=(
            ('Tech Slicer Mylo', 'Lower Lift Operator', 'g_blkvulkgang01'),
            ('Senator Aid Veris', 'Promenade Attache', 'n_commm'),
            ('Swoop Mechanic Kora', 'Cantina Mechanic', 'n_commf'),
        ),
        locations=('Upper Promenade Skywalk', 'Offworlder Apartments', 'Cantina Side-Alley'),
    ),
    'Tatooine': dict(
        broker_name='Fixer Grell',
        broker_title='Anchorhead Contract Broker',
        broker_tpl='n_czerkaoff',
        hostile_label='Dune Wraids & Tusken Raiders',
        fugitives=('Sand-Skiff Killer Marok', 'Deserter Sergo'),
        victims=('Moisture Farmer Orin', 'Czerka Auditor Rell', 'Jawa Trader Bikk'),
        suspects=(
            ('Czerka Guard Talen', 'Docking Bay Sentry', 'n_czerkaoff'),
            ('Scavenger Rasha', 'Dune Salvager', 'n_commf'),
            ('Pilot Vargo', 'Ore Hauler Captain', 'n_commm'),
        ),
        locations=('Docking Pad West', 'Cantina Back Wall', 'Czerka Freight Yard'),
    ),
    'Manaan': dict(
        broker_name='Judge Shael',
        broker_title='Ahto Arbitration Court',
        broker_tpl='n_selkath',
        hostile_label='Sith Saboteurs & War Droids',
        fugitives=('Sith Agent Vash', 'GenoHaradan Whisper Kex'),
        victims=('Diplomat Corwin', 'Selkath Kolto Chemist Nalo', 'Mercenary Valik'),
        suspects=(
            ('Embassy Attaché Dorn', 'Republic Liaison', 'n_repoff'),
            ('Deck Officer Krel', 'Ahto Dockmaster', 'n_commm'),
            ('Courier Sira', 'Kolto Freight Runner', 'n_commf'),
        ),
        locations=('Ahto East Walk', 'Republic Courtyard', 'Submersible Airlock'),
    ),
    'Kashyyyk': dict(
        broker_name='Warchief\'s Envoy Rorrak',
        broker_title='Canopy Port Arbiter',
        broker_tpl='n_czerkaoff',
        hostile_label='Shadowlands Kinrath & Czerka Poachers',
        fugitives=('Head Poacher Krag', 'Slicer Vexx'),
        victims=('Wookiee Scout Grarr', 'Czerka Botanist Lyn', 'Dock Rig-Hand Pekk'),
        suspects=(
            ('Hunter Vorak', 'Czerka Trophy Guide', 'n_czerkaoff'),
            ('Mechanic Jekk', 'Basket Lift Technician', 'n_commm'),
            ('Smuggler Vree', 'Spice Courier', 'n_commf'),
        ),
        locations=('Czerka Crane Walk', 'Lift Landing Bay', 'Elder Watch-Post'),
    ),
    'Nar Shaddaa': dict(
        broker_name='Atton\'s Contact Tarek',
        broker_title='Refugee Dock Broker',
        broker_tpl='g_sithcomm01',
        hostile_label='Exchange Enforcers & Dock Thugs',
        fugitives=('Saquesh\'s Courier', 'Serocco Marauder'),
        victims=('Refugee Pilot Mira', 'Dock Slicer Vorn', 'Freight Quartermaster Kel'),
        suspects=(
            ('Borvo the Smuggler', 'Pylon Salvager', 'g_sithcomm01'),
            ('Odis the Dockhand', 'Cargo Bay Mechanic', 'g_sithass01'),
            ('Visa Rhen', 'Exchange Debt Collector', 'g_darkjedi01'),
        ),
        locations=('Refugee Landing Pad', 'Pylon Three Alcove', 'Jekk\'Jekk Tarr Freight Gate'),
    ),
    'Telos': dict(
        broker_name='Lt. Grenn (Citadel Watch)',
        broker_title='TSF Investigations Chief',
        broker_tpl='g_sithcomm01',
        hostile_label='Black Market Thugs & Rogue Droids',
        fugitives=('Czerka Saboteur Dax', 'Bounty Hunter Batono'),
        victims=('Ithorian Botanist Opo', 'TSF Deputy Harlan', 'Shuttle Tech Venn'),
        suspects=(
            ('Contractor Lorso', 'Czerka Liaison', 'g_sithcomm01'),
            ('Slicer Corrun', 'Docking Monitor', 'g_sithass01'),
            ('Mercenary Zherron', 'Cantina Regular', 'g_darkjedi01'),
        ),
        locations=('Entertainment Promenade', 'Docking Module 126', 'Ithorian Vivarium Gate'),
    ),
    'Dxun': dict(
        broker_name='Mandalorian Scout Kelborn',
        broker_title='Clan Ordo Pathfinder',
        broker_tpl='n_mandalorian',
        hostile_label='Jungle Cannoks, Bomas & Zakkeg Beasts',
        fugitives=('Deserter Kex', 'Sith Assassin Cell Lead'),
        victims=('Clan Tracker Zuka', 'Supply Runner Bral', 'Recon Probe Tech'),
        suspects=(
            ('Warrior Davrel', 'Perimeter Sentry', 'n_mandalorian'),
            ('Technician Xarga', 'Armory Quartermaster', 'g_sithass01'),
            ('Sith Stalker Vash', 'Cloaked Infiltrator', 'g_darkjedi01'),
        ),
        locations=('Mandalorian Cache Ridge', 'Crashed Shuttle Ravine', 'Perimeter Turret Gate'),
    ),
}

_MURDER_CASES = (
    dict(
        method='Point-blank disruptor burn matching a modified Arkanian emitter.',
        weapon_label='Modified Disruptor Casing',
        guilty_clue='Traces of synthetic kolto coolant and a forged dock clearance coded to {guilty}.',
        guilty_alibi='I spent all cycle checking cargo manifests at the main terminal—never went near {loc}.',
        innocent_alibi='I was calibrating lift relays in plain sight of the docking guards at {loc}.',
        motive='Silencing an audit into illegal off-world spice and kolto smuggling.',
    ),
    dict(
        method='Clean high-frequency vibroblade strike from behind while the victim was distracted.',
        weapon_label='Serrated Vibroblade Shard',
        guilty_clue='Encrypted comlink logs showing urgent threats sent by {guilty} ten minutes before death.',
        guilty_alibi='My comlink was broken all morning! Nobody can place me anywhere near {loc}.',
        innocent_alibi='I argued over pay earlier, yes—but four witnesses saw me at the cantina bar during the shift change.',
        motive='Covering up stolen Syndicate credit chips before an investigation convened.',
    ),
    dict(
        method='Targeted neuro-toxin dart fired inside an isolated corridor blind spot.',
        weapon_label='Cracked Toxin Vial',
        guilty_clue='Custom boot-tread resin from {guilty}\'s work boots tracked beside the victim at {loc}.',
        guilty_alibi='Wait—those seals aren\'t mine! Everyone wears standard-issue boots around {loc}!',
        innocent_alibi='I heard the body drop and stayed back waiting for local security rather than tampering with the scene.',
        motive='Eliminating a rival heir before they testified to the planet authorities.',
    ),
)

_QUESTION_HINTS = (
    'anything i can do',
    'any work',
    'any quest',
    'any jobs',
    'any contracts',
    'any bounties',
    'what happened',
    'who was murdered',
    'murder',
    'help you',
    'need help',
    'got a job',
    'job for me',
    'work for me',
    'trouble here',
    'what can i do',
    'job board',
    'investigation',
    'bounty',
    'contract',
    'tasks',
    'assignments',
    'missions',
    'leads',
)


def looks_like_quest_inquiry(text: str) -> bool:
    """Return True when natural player speech is asking an NPC for work, quests, or murder leads."""
    low = ' '.join(str(text or '').strip().lower().split())
    if not low or low.startswith('!'):
        return False
    return any(hint in low for hint in _QUESTION_HINTS)


def _clip(text, n):
    clean = ' '.join(str(text or '').split())
    if len(clean) <= n:
        return clean
    clipped = clean[:max(0, int(n))].rsplit(' ', 1)[0].rstrip(' ,;:')
    return clipped if len(clipped) >= max(8, int(n) // 2) else clean[:max(0, int(n))]


def _planet_flavor_for(planet: str) -> dict:
    return PLANET_FLAVOR.get(planet) or PLANET_FLAVOR['Taris']


def _hunt_zone_for(zone_spec, planet_hunting_zone=None) -> str:
    if not zone_spec.is_safe_zone and zone_spec.kind not in ('hq', 'sanctuary', 'cantina', 'ship'):
        return zone_spec.zone_id
    if isinstance(planet_hunting_zone, str) and planet_hunting_zone.strip():
        cand = planet_hunting_zone.strip().lower()
    else:
        table = planet_hunting_zone if isinstance(planet_hunting_zone, dict) else sandbox_mod.PLANET_HUNTING_ZONE
        cand = table.get(zone_spec.planet)
    if cand and cand in sandbox_mod.ZONE_BY_ID:
        return cand
    return 'tar_m03aa'


def _default_faction_for_planet(planet: str) -> tuple[str, str]:
    fid, name = PLANET_PATRON_FACTION.get(planet, ('hunters_lodge', 'Galactic Arbiters'))
    if fid not in factions_mod.FACTION_BY_ID:
        return ('hunters_lodge', name)
    return (fid, name)


def build_deterministic_quest(zone_spec, archetype: str, *, player_level: int = 1,
                              rng=None, planet_hunting_zone=None, custom_hint: str = '') -> dict:
    """Construct a complete, 100% playable quest contract grounded to KotOR world primitives."""
    r = rng or random.Random()
    arch = archetype if archetype in QUEST_ARCHETYPES else 'cull_hunt'
    planet = zone_spec.planet if zone_spec.planet in PLANET_FLAVOR else 'Taris'
    flav = _planet_flavor_for(planet)
    qid = uuid.uuid4().hex[:8]
    fid, patron_label = _default_faction_for_planet(planet)
    broker_name = flav['broker_name']
    target_zone_id = _hunt_zone_for(zone_spec, planet_hunting_zone)
    target_zone_spec = sandbox_mod.ZONE_BY_ID.get(target_zone_id) or zone_spec
    loc_name = r.choice(flav['locations'])
    reward_tpl, reward_name = r.choice(QUEST_REWARD_ITEMS)
    lvl_scale = max(1, min(20, int(player_level or 1)))
    base_xp = 380 + lvl_scale * 70
    base_cr = 180 + lvl_scale * 45

    if arch == 'cull_hunt':
        target_count = r.randint(3, 5)
        title = f"{planet}: Cull {flav['hostile_label']}"
        briefing = (
            f"Hostile packs are surging in {target_zone_spec.label}. "
            f"Eliminate {target_count} hostiles there to secure the sector."
        )
        return dict(
            qid=qid,
            archetype='cull_hunt',
            title=_clip(title, 64),
            briefing=_clip(briefing, 240),
            patron_name=broker_name,
            patron_label=patron_label,
            faction_id=fid,
            origin_zone=zone_spec.zone_id,
            target_zone=target_zone_id,
            target_zone_label=target_zone_spec.label,
            planet=planet,
            target_count=target_count,
            progress=0,
            completed=False,
            outcome='',
            xp_reward=base_xp,
            credit_reward=base_cr,
            rep_reward=110,
            influence_reward=10,
            opinion_reward=12,
            alignment_delta=0,
            reward_item=(reward_tpl, reward_name),
        )

    if arch == 'bounty_execution':
        fugitive_name = r.choice(flav['fugitives'])
        title = f"Bounty: {fugitive_name}"
        briefing = (
            f"Track down armed fugitive {fugitive_name} inside {target_zone_spec.label} "
            f"and terminate the threat before they escape off-world."
        )
        return dict(
            qid=qid,
            archetype='bounty_execution',
            title=_clip(title, 64),
            briefing=_clip(briefing, 240),
            patron_name=broker_name,
            patron_label=patron_label,
            faction_id=fid,
            origin_zone=zone_spec.zone_id,
            target_zone=target_zone_id,
            target_zone_label=target_zone_spec.label,
            planet=planet,
            target_count=1,
            progress=0,
            completed=False,
            outcome='',
            target_name=_clip(fugitive_name, 32),
            target_tpl='g_mandalor01' if planet != 'Korriban' else 'g_darkjedi01',
            target_taunt=f"So {broker_name} sent another dog after me? Draw your weapon!",
            xp_reward=int(round(base_xp * 1.35)),
            credit_reward=int(round(base_cr * 1.45)),
            rep_reward=140,
            influence_reward=12,
            opinion_reward=15,
            alignment_delta=0,
            reward_item=(reward_tpl, reward_name),
        )

    if arch == 'salvage_recovery':
        item_obj_lbl = r.choice((
            'Encrypted Syndicate Strongbox',
            'Stolen Kolto Manifesto Case',
            'Black-Market Hyperdrive Core',
        ))
        title = f"Recover: {item_obj_lbl}"
        briefing = (
            f"Intercept and recover the {item_obj_lbl} stashed in {target_zone_spec.label}. "
            f"Expect hostile guards around the drop site."
        )
        return dict(
            qid=qid,
            archetype='salvage_recovery',
            title=_clip(title, 64),
            briefing=_clip(briefing, 240),
            patron_name=broker_name,
            patron_label=patron_label,
            faction_id=fid,
            origin_zone=zone_spec.zone_id,
            target_zone=target_zone_id,
            target_zone_label=target_zone_spec.label,
            planet=planet,
            target_count=1,
            progress=0,
            completed=False,
            outcome='',
            object_label=_clip(item_obj_lbl, 32),
            guard_tpls=('g_blkvulkgang01', 'g_assaultdroid01'),
            xp_reward=int(round(base_xp * 1.25)),
            credit_reward=int(round(base_cr * 1.35)),
            rep_reward=120,
            influence_reward=10,
            opinion_reward=14,
            alignment_delta=2,
            reward_item=(reward_tpl, reward_name),
        )

    if arch == 'sabotage_sweep':
        title = f"Slice {planet} Relay Nodes"
        briefing = (
            f"Locate and slice 2 compromised security consoles in {target_zone_spec.label} "
            f"to purge hostile surveillance feeds."
        )
        return dict(
            qid=qid,
            archetype='sabotage_sweep',
            title=_clip(title, 64),
            briefing=_clip(briefing, 240),
            patron_name=broker_name,
            patron_label=patron_label,
            faction_id=fid,
            origin_zone=zone_spec.zone_id,
            target_zone=target_zone_id,
            target_zone_label=target_zone_spec.label,
            planet=planet,
            target_count=2,
            progress=0,
            completed=False,
            outcome='',
            node_labels=('North Sector Relay', 'Perimeter Security Node'),
            nodes_done=[],
            xp_reward=int(round(base_xp * 1.30)),
            credit_reward=int(round(base_cr * 1.40)),
            rep_reward=125,
            influence_reward=12,
            opinion_reward=14,
            alignment_delta=0,
            reward_item=(reward_tpl, reward_name),
        )

    # Murder Investigation & Arbitration (runs right in the active zone!)
    suspect_pool = list(flav['suspects'])
    r.shuffle(suspect_pool)
    pair = suspect_pool[:2]
    culprit_idx = r.randint(0, 1)
    victim_name = r.choice(flav['victims'])
    tmpl = r.choice(_MURDER_CASES)
    guilty_name = pair[culprit_idx][0]
    innocent_idx = 1 - culprit_idx
    suspects = []
    for idx_s, (sname, stitle, stpl) in enumerate(pair):
        is_guilty = (idx_s == culprit_idx)
        alibi_raw = tmpl['guilty_alibi'] if is_guilty else tmpl['innocent_alibi']
        suspects.append(dict(
            index=idx_s,
            name=_clip(sname, 30),
            title=_clip(stitle, 32),
            tpl=stpl,
            alibi=_clip(alibi_raw.format(loc=loc_name), 220),
            confront_line=_clip(
                "You found that?! Keep your voice down—make me an offer, or draw your weapon!"
                if is_guilty
                else "That forensic log actually clears me—look at the timestamp and check who tried to bury it!",
                220,
            ),
        ))
    title = f"Murder Case: {victim_name}"
    briefing = (
        f"{victim_name} was slain near {loc_name} in {zone_spec.label}. "
        f"Inspect the body & physical evidence, interrogate both suspects, and deliver your verdict."
    )
    return dict(
        qid=qid,
        archetype='murder_investigation',
        title=_clip(title, 64),
        briefing=_clip(briefing, 240),
        patron_name=broker_name,
        patron_label=patron_label,
        faction_id=fid,
        origin_zone=zone_spec.zone_id,
        target_zone=zone_spec.zone_id,
        target_zone_label=zone_spec.label,
        planet=planet,
        target_count=3,  # corpse + evidence + verdict
        progress=0,
        completed=False,
        outcome='',
        victim_name=_clip(victim_name, 32),
        location_label=_clip(loc_name, 36),
        corpse_note=_clip(tmpl['method'], 220),
        evidence_label=_clip(tmpl['weapon_label'], 32),
        evidence_note=_clip(tmpl['guilty_clue'].format(guilty=guilty_name, loc=loc_name), 220),
        motive=_clip(tmpl['motive'], 180),
        suspects=suspects,
        culprit_index=culprit_idx,
        innocent_index=innocent_idx,
        corpse_examined=False,
        evidence_examined=False,
        interrogated=[],
        clues_found=[],
        bribe_credits=int(round(base_cr * 1.9)),
        xp_reward=int(round(base_xp * 1.55)),
        credit_reward=int(round(base_cr * 1.6)),
        rep_reward=175,
        influence_reward=15,
        opinion_reward=20,
        alignment_delta=5,
        reward_item=(reward_tpl, reward_name),
    )


def generate_on_spot_quest(ai_router, zone_spec, archetype: str, player_name: str, player_level: int,
                           *, rng=None, planet_hunting_zone=None, custom_hint: str = '') -> dict:
    """Compile a deterministic playable contract, then let LLM polish narrative inside strict schema."""
    quest = build_deterministic_quest(
        zone_spec, archetype, player_level=player_level,
        rng=rng, planet_hunting_zone=planet_hunting_zone, custom_hint=custom_hint,
    )
    if ai_router is None:
        return quest

    if quest['archetype'] == 'murder_investigation':
        schema = dict(
            type='object',
            additionalProperties=False,
            properties=dict(
                title=dict(type='string', minLength=5, maxLength=64),
                briefing=dict(type='string', minLength=12, maxLength=240),
                motive=dict(type='string', minLength=8, maxLength=180),
            ),
            required=['title', 'briefing', 'motive'],
        )
        s0, s1 = quest['suspects'][0]['name'], quest['suspects'][1]['name']
        guilty = quest['suspects'][quest['culprit_index']]['name']
        sys_p = (
            f"You are designing a Star Wars KotOR murder mystery on {zone_spec.label} ({zone_spec.planet}). "
            f"Fixed engine facts (NEVER alter names/places): Victim={quest['victim_name']}, Suspects={s0} & {s1}, "
            f"Real Culprit={guilty}, Evidence={quest['evidence_label']}. "
            f"Do NOT spoil who did it in briefing; explain the victim and urgency in 1-2 KotOR sentences."
        )
        usr_p = f"Create murder case narrative for {player_name} (Lv {player_level}). Hint: {custom_hint[:100]}"
        try:
            res, _, _ = ai_router._call_structured(
                [dict(role='system', content=sys_p), dict(role='user', content=usr_p)],
                'sandbox_dynamic_murder',
                schema,
                lambda v: dict(
                    title=_clip(v['title'], 64),
                    briefing=_clip(v['briefing'], 240),
                    motive=_clip(v['motive'], 180),
                ),
                max_tokens=220,
                wait=10,
            )
            if res.get('title'):
                quest['title'] = res['title']
            if res.get('briefing'):
                quest['briefing'] = res['briefing']
            if res.get('motive'):
                quest['motive'] = res['motive']
        except Exception:
            pass
    else:
        schema = dict(
            type='object',
            additionalProperties=False,
            properties=dict(
                title=dict(type='string', minLength=5, maxLength=64),
                briefing=dict(type='string', minLength=12, maxLength=240),
            ),
            required=['title', 'briefing'],
        )
        sys_p = (
            f"You are a KotOR MMO quest writer on {zone_spec.label}. Fixed mechanics: "
            f"archetype={quest['archetype']}, target_zone={quest['target_zone_label']}, count={quest['target_count']}. "
            f"Write an immersive, concise title & 1-sentence briefing matching ONLY those mechanics."
        )
        usr_p = f"Write contract for {player_name} (Lv {player_level})."
        try:
            res, _, _ = ai_router._call_structured(
                [dict(role='system', content=sys_p), dict(role='user', content=usr_p)],
                'sandbox_dynamic_quest',
                schema,
                lambda v: dict(title=_clip(v['title'], 64), briefing=_clip(v['briefing'], 240)),
                max_tokens=160,
                wait=10,
            )
            if res.get('title'):
                quest['title'] = res['title']
            if res.get('briefing'):
                quest['briefing'] = res['briefing']
        except Exception:
            pass
    return quest


def generate_board_offers(ai_router, zone_spec, rng=None, *, planet_hunting_zone=None, player_level: int = 1) -> list[dict]:
    """Build 3 live playable Job Board contracts per zone (always 1 Murder Mystery + 2 field contracts)."""
    r = rng or random.Random()
    offers = []
    field_choices = ['cull_hunt', 'bounty_execution', 'salvage_recovery', 'sabotage_sweep']
    r.shuffle(field_choices)
    for arch in ('murder_investigation', field_choices[0], field_choices[1]):
        q = build_deterministic_quest(
            zone_spec, arch, player_level=player_level,
            rng=r, planet_hunting_zone=planet_hunting_zone,
        )
        offers.append(q)
    return offers


def answer_npc_with_quest_board(ai_router, npc_name: str, npc_role: str, player_name: str,
                                player_level: int, player_rank: str, speech: str,
                                zone_label: str, board_offers: list[dict], active_quests: list[dict]) -> dict:
    """Have an NPC answer player speech strictly grounded in live executable board_offers & active_quests."""
    board_summary = '\n'.join(
        f"- Offer {idx}: [{q['archetype']}] {q['title']} @ {q['target_zone_label']} — {q['briefing']}"
        for idx, q in enumerate(board_offers or ())
    ) or '- None available right now.'
    active_summary = '\n'.join(
        f"- Active: {q['title']} ({q.get('progress', 0)}/{q.get('target_count', 1)}) @ {q['target_zone_label']}"
        for q in (active_quests or ())
    ) or '- None active.'

    # Grounded offline/deterministic reply referencing the exact top matching offer
    top_offer = (board_offers or [None])[0]
    low = str(speech or '').lower()
    if any(k in low for k in ('murder', 'kill', 'body', 'dead', 'crime', 'arbitrat')):
        murder_offer = next((o for o in (board_offers or ()) if o.get('archetype') == 'murder_investigation'), top_offer)
        top_offer = murder_offer
    elif any(k in low for k in ('bounty', 'hunt', 'fight', 'camp')):
        combat_offer = next((o for o in (board_offers or ()) if o.get('archetype') in ('cull_hunt', 'bounty_execution')), top_offer)
        top_offer = combat_offer

    if top_offer is not None:
        fallback_reply = (
            _clip(f"{npc_name}: '{top_offer['title']}' needs doing ({top_offer['briefing']})", 132)
            + ' Use !jobs.'
        )
        fallback_idx = next((i for i, o in enumerate(board_offers) if o['qid'] == top_offer['qid']), 0)
    else:
        fallback_reply = f"{npc_name}: Sector is quiet right now, {player_name}. Check back soon."
        fallback_idx = -1

    if ai_router is None:
        return dict(reply=_clip(fallback_reply, 145), suggested_offer_index=fallback_idx)

    schema = dict(
        type='object',
        additionalProperties=False,
        properties=dict(
            reply=dict(type='string', minLength=8, maxLength=220),
            suggested_offer_index=dict(type='integer', minimum=-1, maximum=max(0, len(board_offers or ()) - 1)),
        ),
        required=['reply', 'suggested_offer_index'],
    )
    sys_p = (
        f"You are {npc_name} ({npc_role}) in {zone_label} (Star Wars KotOR Real-Time MMO). "
        f"Speaking to {player_name} ({player_rank}, Lv {player_level}).\n"
        f"HARD GROUNDING RULE: NEVER invent quests, planets, or NPCs outside the real board below!\n"
        f"LIVE PLAYABLE CONTRACTS HERE:\n{board_summary}\n"
        f"PLAYER ACTIVE CONTRACTS:\n{active_summary}\n"
        f"Answer in 1-2 sharp in-character sentences pitching a real contract above if asked for work, "
        f"and set suggested_offer_index to its offer number (-1 if just chatting)."
    )
    try:
        res, _, _ = ai_router._call_structured(
            [dict(role='system', content=sys_p), dict(role='user', content=str(speech or '')[:200])],
            'sandbox_grounded_npc_quest_pitch',
            schema,
            lambda v: dict(
                reply=_clip(v['reply'], 220),
                suggested_offer_index=int(v['suggested_offer_index']),
            ),
            max_tokens=190,
            wait=10,
        )
        idx = int(res.get('suggested_offer_index', -1))
        if not (-1 <= idx < len(board_offers or ())):
            idx = fallback_idx
        reply_text = _clip(str(res.get('reply') or '').strip(), 145)
        if board_offers and ('!jobs' not in reply_text) and not any(str(o.get('title') or '') in reply_text for o in board_offers):
            suffix = ' (Use !jobs)'
            reply_text = _clip(reply_text, 145 - len(suffix)) + suffix
        return dict(reply=reply_text, suggested_offer_index=idx)
    except Exception:
        return dict(reply=_clip(fallback_reply, 145), suggested_offer_index=fallback_idx)


def interrogate_suspect(ai_router, quest: dict, suspect_idx: int, mode: str,
                        player_name: str, zone_label: str) -> str:
    """Generate a suspect interrogation reply strictly locked to the case file & discovered clues."""
    suspects = quest.get('suspects') or []
    if not (0 <= suspect_idx < len(suspects)):
        return "The suspect says nothing."
    sus = suspects[suspect_idx]
    discovered = list(quest.get('clues_found') or [])
    if mode == 'confront' and discovered:
        fallback = sus.get('confront_line') or "I have nothing more to say!"
    else:
        fallback = sus.get('alibi') or "I was nowhere near the crime scene."

    if ai_router is None:
        return _clip(fallback, 220)

    is_guilty = (suspect_idx == int(quest.get('culprit_index', 0)))
    schema = dict(
        type='object',
        additionalProperties=False,
        properties=dict(line=dict(type='string', minLength=8, maxLength=220)),
        required=['line'],
    )
    sys_p = (
        f"You are {sus['name']} ({sus['title']}) in {zone_label}, questioned by {player_name} about the murder of {quest.get('victim_name')}.\n"
        f"GROUND TRUTH: You {'ARE the killer' if is_guilty else 'are INNOCENT'}. Your fixed alibi: {sus['alibi']}\n"
        f"Discovered clues so far: {'; '.join(discovered) or 'None yet.'}\n"
        f"Reply in 1-2 in-character sentences ({'react defensively or try to buy silence' if (mode == 'confront' and is_guilty) else 'stick consistently to your alibi'}). "
        f"NEVER invent new suspects or contradictions."
    )
    usr_p = (
        f"Confront you with physical evidence: {'; '.join(discovered)}"
        if mode == 'confront' else
        "Where were you when the murder happened?"
    )
    try:
        res, _, _ = ai_router._call_structured(
            [dict(role='system', content=sys_p), dict(role='user', content=usr_p[:220])],
            'sandbox_murder_interrogation',
            schema,
            lambda v: dict(line=_clip(v['line'], 220)),
            max_tokens=160,
            wait=10,
        )
        return res['line'] or _clip(fallback, 220)
    except Exception:
        return _clip(fallback, 220)


def format_dynamic_quest_journal(quest: dict, *, notify: bool = True) -> dict:
    """Build a base64-ready `coopjournal` payload syncing `quest` into native KotOR `journal.gui`."""
    qid = str(quest.get('qid') or '0000')[:10]
    plot_id = f'dq_{qid}'[:32]
    title = _clip(quest.get('title') or 'Galaxy Contract', 100)
    planet_key = str(quest.get('planet') or '').strip().lower()
    planet_id = quest_journal.PLANET_IDS.get(planet_key, -1)
    completed = bool(quest.get('completed'))
    outcome = str(quest.get('outcome') or '')
    arch = quest.get('archetype')

    lines = [
        f"Patron: {quest.get('patron_name')} ({quest.get('patron_label')})",
        f"Sector: {quest.get('target_zone_label')}",
        '',
        str(quest.get('briefing') or ''),
        '',
    ]
    if arch == 'murder_investigation':
        lines.append(f"[{'Done' if quest.get('corpse_examined') else 'Open'}] Examine Body ({quest.get('victim_name')})")
        lines.append(f"[{'Done' if quest.get('evidence_examined') else 'Open'}] Inspect Evidence ({quest.get('evidence_label')})")
        interrogated = set(quest.get('interrogated') or ())
        for idx_s, s in enumerate(quest.get('suspects') or ()):
            lines.append(f"[{'Done' if idx_s in interrogated else 'Open'}] Question {s['name']}")
        if quest.get('clues_found'):
            lines.append('')
            lines.append('Forensic Notes:')
            for c in quest['clues_found'][:4]:
                lines.append(f"• {c}")
        if completed:
            state = 95 if outcome == 'false_verdict' else 100
            lines.append('')
            lines.append(f"Verdict: {outcome.replace('_', ' ').title()}")
        else:
            steps = int(bool(quest.get('corpse_examined'))) + int(bool(quest.get('evidence_examined')))
            state = 10 + steps * 15
    else:
        prog = int(quest.get('progress') or 0)
        tgt = max(1, int(quest.get('target_count') or 1))
        lines.append(f"Progress: {prog}/{tgt}")
        if completed:
            state = 100
            lines.append('Contract completed and rewards delivered.')
        else:
            state = 10 + min(80, int(round(80.0 * prog / tgt)))

    body = '\n'.join(lines).strip()[:3500]
    return dict(
        plot_id=plot_id,
        title=title,
        state=int(state),
        text=body,
        completed=completed,
        planet_id=int(planet_id),
        notify=bool(notify),
    )
