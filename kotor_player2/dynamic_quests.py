"""Grounded Multi-Step Dynamic Quest Engine & Stage Graph (`kotor_player2/dynamic_quests.py`).

Implements `QUEST-1` (multi-step stage graphs + physical inventory item loops) and `QUEST-2`
(12 mechanically distinct multi-step archetypes across all 16 KotOR I & II worlds + anti-repeat),
plus `FACTION-2` lore faction induction quests (`faction_induction`).

Design rule ("Grounded Capability Compiler / Plan-Diff-Validate-Apply"):
  1. Deterministic server code locks every zone, stage state machine (`stages[]`, `stage_index`),
     verified `.utc` / placeable bindings, real K1/K2 retail item templates (`is_unique_item == False`),
     and forensic truth tables BEFORE any LLM prose runs.
  2. Turn-ins requiring recovered items verify the player's actual engine `inventory` and atomically
     remove the item via `take_item` — never trusting boolean flags alone.
  3. Player2 / OpenRouter LLMs author titles, briefings, clues, and NPC pitches within strict JSON
     schemas, falling back deterministically offline with zero blocking on shard ticks.
"""
import math
import random
import re
import uuid

from . import factions as factions_mod, quest_journal, sandbox as sandbox_mod

_CTRL_RE = re.compile(r'[\x00-\x1f\x7f]')


def _safe_int(val, default: int = 0, *, minimum: int | None = None, maximum: int | None = None) -> int:
    """Coerce numeric value to finite int, rejecting bool, None, NaN, and Inf."""
    if isinstance(val, bool) or val is None:
        return default
    try:
        num = float(val) if isinstance(val, (int, float, str)) else float(int(val))
    except (TypeError, ValueError, OverflowError):
        return default
    if not math.isfinite(num):
        return default
    out = int(num)
    if minimum is not None and out < minimum:
        out = minimum
    if maximum is not None and out > maximum:
        out = maximum
    return out

QUEST_ARCHETYPES = (
    'stolen_heirloom_recovery',
    'murder_investigation',
    'bounty_execution',
    'salvage_recovery',
    'sabotage_sweep',
    'cull_hunt',
    'vip_escort_extraction',
    'smuggler_courier_run',
    'hostage_rescue',
    'droid_repair_fetch',
    'faction_diplomacy_mediation',
    'dark_nexus_purification',
)

SPECIAL_ARCHETYPES = ('faction_induction',)

ARCHETYPE_TIERS = {
    'stolen_heirloom_recovery': 'trivial',
    'murder_investigation': 'meaningful',
    'bounty_execution': 'contract',
    'salvage_recovery': 'trivial',
    'sabotage_sweep': 'contract',
    'cull_hunt': 'trivial',
    'vip_escort_extraction': 'meaningful',
    'smuggler_courier_run': 'trivial',
    'hostage_rescue': 'meaningful',
    'droid_repair_fetch': 'trivial',
    'faction_diplomacy_mediation': 'meaningful',
    'dark_nexus_purification': 'meaningful',
    'faction_induction': 'faction_induction',
}

ALL_16_PLANETS = (
    'Taris',
    'Dantooine',
    'Tatooine',
    'Kashyyyk',
    'Manaan',
    'Korriban',
    'Lehon',
    'Mandalore Sector',
    'Peragus',
    'Telos',
    'Nar Shaddaa',
    'Dxun',
    'Onderon',
    'Dantooine K2',
    'Korriban K2',
    'Malachor V',
)

K2_PLANETS = frozenset({
    'Peragus',
    'Telos',
    'Nar Shaddaa',
    'Dxun',
    'Onderon',
    'Dantooine K2',
    'Korriban K2',
    'Malachor V',
})

# Verified placeables.2da row IDs from test-install/data/2da.bif
PLC_CORPSE = 42          # PLC_GenCrps
PLC_METAL_CASE = 138     # PLC_Bag02 (forensic locker / dropped heirloom container)
PLC_COMP_PANEL = 23      # PLC_CompPnl (network relay / security terminal / extraction beacon)
PLC_FOOTLOCKER = 39      # PLC_FootLker (salvage stash)
PLC_CRYSTAL = 133        # PLC_RakatHol (1.00m x 1.00m x 0.50m crystal/nexus shrine prop, K1+K2)

# Verified non-unique retail reward templates (is_unique_item == False)
QUEST_REWARD_ITEMS = (
    ('g_w_vbroswrd04', 'Echani Vibroblade'),
    ('g_w_blstrrfl001', 'Heavy Blaster Rifle'),
    ('g_w_dsrptpstl001', 'Disruptor Pistol'),
    ('g_a_class5001', 'Heavy Combat Suit'),
    ('g_a_clothes05', 'Noble Acolyte Robes'),
    ('g_i_medeqpmnt02', 'Advanced Medpac'),
    ('g_i_frarmbnds01', 'Arkanian Energy Shield'),
    ('g_w_iongren01', 'Ion Grenade'),
)

K2_QUEST_REWARD_ITEMS = (
    ('w_melee_05', 'Zabrak Vibroblade'),
    ('w_blaste_05', 'Repeating Blaster'),
    ('a_medium_01', 'Cinnagar War Suit'),
    ('a_light_01', 'Reinforced Flight Suit'),
    ('g_i_medeqpmnt02', 'Advanced Medpac'),
    ('g_w_iongren01', 'Ion Grenade'),
    ('g_w_fraggren01', 'Frag Grenade'),
    ('a_belt_01', 'Tech Specialist Belt'),
)

# Verified low-resale K1/K2 items used for physical inventory pickup & turn-in loops
QUEST_PROOF_ITEMS = {
    'stolen_heirloom_recovery': (
        ('g_a_clothes05', 'Stolen Heirloom Robes'),
        ('a_light_01', 'Stolen Traveler Garb'),
    ),
    'bounty_execution': (
        ('g_w_iongren01', 'Encrypted Bounty Beacon'),
        ('g_w_iongren01', 'Encrypted Bounty Beacon'),
    ),
    'salvage_recovery': (
        ('g_w_fraggren01', 'Salvaged Ordnance Core'),
        ('g_w_fraggren01', 'Salvaged Ordnance Core'),
    ),
    'cull_hunt': (
        ('g_i_belt001', 'Apex Predator Trophy'),
        ('a_belt_01', 'Apex Predator Trophy'),
    ),
    'smuggler_courier_run': (
        ('g_w_stungren01', 'Sealed Courier Capacitor'),
        ('g_w_stungren01', 'Sealed Courier Capacitor'),
    ),
    'droid_repair_fetch': (
        ('g_w_iongren01', 'Astromech Ion Regulator'),
        ('g_w_iongren01', 'Astromech Ion Regulator'),
    ),
}

PLANET_PATRON_FACTION = {
    'Taris': ('hidden_beks', 'Upper City Directorate'),
    'Dantooine': ('jedi_order', 'Enclave Peacekeepers'),
    'Tatooine': ('hunters_lodge', "Anchorhead Hunter's Lodge"),
    'Kashyyyk': ('wookiee_resistance', 'Czerka & Elder Arbiter'),
    'Manaan': ('republic_fleet', 'Ahto High Court'),
    'Korriban': ('sith_academy', 'Sith Academy Oversight'),
    'Lehon': ('jedi_order', 'Expedition Command'),
    'Mandalore Sector': ('mandalorians', 'Crusader Arbiters'),
    'Peragus': ('republic_fleet', 'Peragus Drift Watch'),
    'Telos': ('republic_fleet', 'Citadel Restoration Security'),
    'Nar Shaddaa': ('the_exchange', 'Exchange Refugee Relief'),
    'Dxun': ('mandalorians', 'Mandalorian Clan Arbiters'),
    'Onderon': ('republic_fleet', 'Iziz Royalist Security'),
    'Dantooine K2': ('hunters_lodge', 'Khoonda Frontier Militia'),
    'Korriban K2': ('sith_academy', 'Dreshdae Ruin Salvagers'),
    'Malachor V': ('mandalorians', 'Trayus Vanguard Scouts'),
}

PLANET_FLAVOR = {
    'Korriban': dict(
        broker_name='Inquisitor Drexus',
        broker_title='Sith Academy Investigator',
        broker_tpl='g_sithcomm01',
        hostile_label="Valley Tuk'ata & Rogue Acolytes",
        fugitives=("Darth Karrid's Deserter", 'Apprentice Vaelen'),
        victims=('Acolyte Taren', 'Overseer Malrik', 'Archivist Soren'),
        suspects=(
            ('Apprentice Korren', 'Sith Hopeful', 'g_darkjedi01'),
            ('Quartermaster Vexis', 'Academy Supply Clerk', 'g_sithcomm01'),
            ('Acolyte Nyssa', 'Tomb Excavations Lead', 'g_darkjedi02'),
        ),
        locations=('Dreshdae Cantina Dock', 'Tomb Threshold', 'Czerka Loading Ramp'),
        thief_name='Tomb Scavenger Vex',
        vip_name='Archivist Kelros',
        hostage_name='Hopeful Talia',
        droid_name='T7 Tomb Probe',
        disputants=('Acolyte Jorak', 'Quartermaster Krel'),
        destination_planet='Dantooine',
    ),
    'Dantooine': dict(
        broker_name='Marshal Brenna',
        broker_title='Enclave Security Liaison',
        broker_tpl='g_sithcomm01',
        hostile_label='Rampaging Kath Hounds & Raiders',
        fugitives=('Ex-Padawan Jarek', 'Mandalorian Scout Vorn'),
        victims=('Settler Daron Shen', 'Padawan Lirra', 'Merchant Hollis'),
        suspects=(
            ('Foreman Garik', 'Agricorps Surveyor', 'g_sithcomm01'),
            ('Mercenary Tyla', 'Off-World Bodyguard', 'g_mandalor01'),
            ('Initiate Kaelen', 'Archives Runner', 'g_assaultdroid01'),
        ),
        locations=('Matale Boundary Wall', 'Enclave Hangar Alcove', 'Courtyard Creek'),
        thief_name='Poacher Varn',
        vip_name='Surveyor Casus',
        hostage_name='Farmer Orin',
        droid_name='T3 Agricorps Unit',
        disputants=('Patriarch Matale', 'Settler Sandral'),
        destination_planet='Taris',
    ),
    'Taris': dict(
        broker_name='Inspector Garren',
        broker_title='Upper City Arbiter',
        broker_tpl='g_sithcomm01',
        hostile_label='Black Vulkar Swoopers & Rakghouls',
        fugitives=('Rikard the Swoop Slicer', 'Bounty Enforcer Krax'),
        victims=('Courier Selene', 'Cantina Broker Zeth', 'Republic Informant Dax'),
        suspects=(
            ('Tech Slicer Mylo', 'Lower Lift Operator', 'g_blkvulkgang01'),
            ('Senator Aid Veris', 'Promenade Attache', 'g_sithcomm01'),
            ('Swoop Mechanic Kora', 'Cantina Mechanic', 'g_assaultdroid01'),
        ),
        locations=('Upper Promenade Skywalk', 'Offworlder Apartments', 'Cantina Side-Alley'),
        thief_name='Vulkar Pickpocket Rix',
        vip_name='Swoop Tuner Holda',
        hostage_name='Informant Sera',
        droid_name='B-4D Hangar Servo',
        disputants=('Bek Rider Jax', 'Vulkar Broker Tal'),
        destination_planet='Manaan',
    ),
    'Tatooine': dict(
        broker_name='Fixer Grell',
        broker_title='Anchorhead Contract Broker',
        broker_tpl='g_sithcomm01',
        hostile_label='Dune Wraids & Tusken Raiders',
        fugitives=('Sand-Skiff Killer Marok', 'Deserter Sergo'),
        victims=('Moisture Farmer Orin', 'Czerka Auditor Rell', 'Jawa Trader Bikk'),
        suspects=(
            ('Czerka Guard Talen', 'Docking Bay Sentry', 'g_sithcomm01'),
            ('Scavenger Rasha', 'Dune Salvager', 'g_mandalor01'),
            ('Pilot Vargo', 'Ore Hauler Captain', 'g_assaultdroid01'),
        ),
        locations=('Docking Pad West', 'Cantina Back Wall', 'Czerka Freight Yard'),
        thief_name='Sand-Rat Slicer Dax',
        vip_name='Jawa Broker Ukk',
        hostage_name='Prospectress Nila',
        droid_name='GNK Moisture Relay',
        disputants=('Czerka Agent Krel', 'Water Guild Elder'),
        destination_planet='Kashyyyk',
    ),
    'Manaan': dict(
        broker_name='Judge Shael',
        broker_title='Ahto Arbitration Court',
        broker_tpl='g_sithcomm01',
        hostile_label='Sith Saboteurs & War Droids',
        fugitives=('Sith Agent Vash', 'GenoHaradan Whisper Kex'),
        victims=('Diplomat Corwin', 'Selkath Kolto Chemist Nalo', 'Mercenary Valik'),
        suspects=(
            ('Embassy Attache Dorn', 'Republic Liaison', 'g_sithcomm01'),
            ('Deck Officer Krel', 'Ahto Dockmaster', 'g_assaultdroid01'),
            ('Courier Sira', 'Kolto Freight Runner', 'g_darkjedi01'),
        ),
        locations=('Ahto East Walk', 'Republic Courtyard', 'Submersible Airlock'),
        thief_name='Sith Spy Koris',
        vip_name='Kolto Chemist Shasa',
        hostage_name='Selkath Witness Nil',
        droid_name='Ahto Harbor Sorter',
        disputants=('Republic Envoy Vex', 'Sith Attache Mar'),
        destination_planet='Dantooine',
    ),
    'Kashyyyk': dict(
        broker_name="Warchief's Envoy Rorrak",
        broker_title='Canopy Port Arbiter',
        broker_tpl='g_sithcomm01',
        hostile_label='Shadowlands Kinrath & Czerka Poachers',
        fugitives=('Head Poacher Krag', 'Slicer Vexx'),
        victims=('Wookiee Scout Grarr', 'Czerka Botanist Lyn', 'Dock Rig-Hand Pekk'),
        suspects=(
            ('Hunter Vorak', 'Czerka Trophy Guide', 'g_mandalor01'),
            ('Mechanic Jekk', 'Basket Lift Technician', 'g_sithcomm01'),
            ('Smuggler Vree', 'Spice Courier', 'g_assaultdroid01'),
        ),
        locations=('Czerka Crane Walk', 'Lift Landing Bay', 'Elder Watch-Post'),
        thief_name='Poacher Gorr',
        vip_name='Botanist Lynara',
        hostage_name='Scout Worr',
        droid_name='Canopy Winch Probe',
        disputants=('Wookiee Elder Ral', 'Czerka Foreman Brak'),
        destination_planet='Tatooine',
    ),
    'Lehon': dict(
        broker_name='Expedition Scholar Maren',
        broker_title='Rakatan Beach Researcher',
        broker_tpl='g_sithcomm01',
        hostile_label='Dark Rakatan Marauders & War Droids',
        fugitives=('Crashed Raider Capt. Toren', 'Exiled Force Stalker'),
        victims=('Scout Varn', 'Castaway Pilot Kex', 'Archaeologist Ren'),
        suspects=(
            ('Elder Researcher Dax', 'Temple Ruin Mapper', 'g_sithcomm01'),
            ('Sith Castaway Vash', 'Beach Raider', 'g_darkjedi01'),
            ('Survey Droid MK-4', 'Beacon Log Keeper', 'g_assaultdroid01'),
        ),
        locations=('Crashed Shuttle Dunes', 'North Temple Stairs', 'Coastal Beacon Reef'),
        thief_name='Elder Relic Looter',
        vip_name='Pilot Saren',
        hostage_name='Scholar Tinn',
        droid_name='Star-Chart Astromech',
        disputants=('Elder Priest Ors', 'The One Scout'),
        destination_planet='Manaan',
    ),
    'Mandalore Sector': dict(
        broker_name='Crusader Arbiter Keldor',
        broker_title='Beskar Arena Overseer',
        broker_tpl='g_mandalor01',
        hostile_label='Mercenary Boarders & Rogue War Droids',
        fugitives=('Honorless Marauder Skir', 'Syndicate Slicer Tor'),
        victims=('Recruit Orin', 'Beskar Apprentice Vex', 'Turret Tech Jek'),
        suspects=(
            ('Armor Smith Bral', 'Forge Overseer', 'g_mandalor01'),
            ('Deck Mercenary Hax', 'Freight Guard', 'g_sithcomm01'),
            ('Acolyte Spy Kael', 'Infiltrator', 'g_darkjedi01'),
        ),
        locations=('Crucible Duel Pit', 'Armory Bulkhead', 'Docking Clamps'),
        thief_name='Dishonored Marauder',
        vip_name='Beskar Forgemaster',
        hostage_name='Captured Clan Scout',
        droid_name='Gorgon Combat Drone',
        disputants=('Clan Ordo Duelist', 'Clan Skirata Enforcer'),
        destination_planet='Tatooine',
    ),
    'Peragus': dict(
        broker_name='Shift Supervisor Coorta',
        broker_title='Peragus Drift Salvage Coordinator',
        broker_tpl='g_sithcomm01',
        hostile_label='Malfunctioning Mining Droids & Sith Assassins',
        fugitives=('HK-50 Saboteur Unit', 'Coorta Raider Krel'),
        victims=('Miner Harbinger Dax', 'Medbay Chief Toren', 'Turbolift Tech Lin'),
        suspects=(
            ('Docking Mechanic Ril', 'Fuel Pipe Monitor', 'g_sithcomm01'),
            ('Security Guard Vorn', 'Administration Watch', 'g_assaultdroid01'),
            ('Stowaway Stalker', 'Cloaked Saboteur', 'g_sithass01'),
        ),
        locations=('Administration Fuel Concourse', 'Mining Tunnels Gate', 'Harbinger Airlock'),
        thief_name='Mining Droid Thief',
        vip_name='Medbay Survivor Elara',
        hostage_name='Trapped Miner Jekk',
        droid_name='3C-FD Utility Probe',
        disputants=('Fuel Guild Rep', 'Ore Extraction Foreman'),
        destination_planet='Telos',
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
        thief_name='Black-Market Runner',
        vip_name='Ithorian Botanist Chodo',
        hostage_name='Witness Batono',
        droid_name='B-4D4 Protocol Droid',
        disputants=('Ithorian Envoy Moza', 'Czerka Rep Lorso'),
        destination_planet='Nar Shaddaa',
    ),
    'Nar Shaddaa': dict(
        broker_name="Atton's Contact Tarek",
        broker_title='Refugee Dock Broker',
        broker_tpl='g_sithcomm01',
        hostile_label='Exchange Enforcers & Dock Thugs',
        fugitives=("Saquesh's Courier", 'Serocco Marauder'),
        victims=('Refugee Pilot Mira', 'Dock Slicer Vorn', 'Freight Quartermaster Kel'),
        suspects=(
            ('Borvo the Smuggler', 'Pylon Salvager', 'g_sithcomm01'),
            ('Odis the Dockhand', 'Cargo Bay Mechanic', 'g_sithass01'),
            ('Visa Rhen', 'Exchange Debt Collector', 'g_darkjedi01'),
        ),
        locations=('Refugee Landing Pad', 'Pylon Three Alcove', "Jekk'Jekk Tarr Freight Gate"),
        thief_name='Serocco Pickpocket',
        vip_name='Refugee Leader Hussef',
        hostage_name='Nadaa Captive',
        droid_name='T3 Pylon Astromech',
        disputants=('Refugee Spokesman Hussef', 'Serocco Chief'),
        destination_planet='Dxun',
    ),
    'Dxun': dict(
        broker_name='Mandalorian Scout Kelborn',
        broker_title='Clan Ordo Pathfinder',
        broker_tpl='g_sithcomm01',
        hostile_label='Jungle Cannoks, Bomas & Zakkeg Beasts',
        fugitives=('Deserter Kex', 'Sith Assassin Cell Lead'),
        victims=('Clan Tracker Zuka', 'Supply Runner Bral', 'Recon Probe Tech'),
        suspects=(
            ('Warrior Davrel', 'Perimeter Sentry', 'g_sithcomm01'),
            ('Technician Xarga', 'Armory Quartermaster', 'g_sithass01'),
            ('Sith Stalker Vash', 'Cloaked Infiltrator', 'g_darkjedi01'),
        ),
        locations=('Mandalorian Cache Ridge', 'Crashed Shuttle Ravine', 'Perimeter Turret Gate'),
        thief_name='Sith Relic Stalker',
        vip_name='Clan Medic Bralor',
        hostage_name='Downed Scout Xarga',
        droid_name='Dxun Sensor Probe',
        disputants=('Warrior Davrel', 'Hunter Kelborn'),
        destination_planet='Onderon',
    ),
    'Onderon': dict(
        broker_name='Captain Bostuco',
        broker_title='Iziz Royal Guard Liaison',
        broker_tpl='g_sithcomm01',
        hostile_label='Vaklu Saboteurs & Palace Mercenaries',
        fugitives=('Vaklu Bomb Slicer', 'Sith Courier Tobin'),
        victims=('Royal Scribe Kiph', 'Merchant Panar', 'Gate Captain Anda'),
        suspects=(
            ('Royalist Captain Riiken', 'Merchant Quarter Guard', 'g_sithcomm01'),
            ('Separatist Aide Anda', 'Cantina Organizer', 'g_sithass01'),
            ('Beast-Rider Liaison', 'Palace Courier', 'g_darkjedi01'),
        ),
        locations=('Iziz Western Square', 'Cantina Balcony', 'Skyramp Customs Gate'),
        thief_name='Starport Visa Forger',
        vip_name='Doctor Dhagon Ghent',
        hostage_name='Sullustan Witness Sull',
        droid_name='Skyramp Turret Drone',
        disputants=('Master Kavar Envoy', 'General Vaklu Aide'),
        destination_planet='Telos',
    ),
    'Dantooine K2': dict(
        broker_name='Administrator Adare',
        broker_title='Khoonda Settlement Leader',
        broker_tpl='g_sithcomm01',
        hostile_label='Azgul Mercenaries & Laigrek Swarms',
        fugitives=('Azgul Scout Captain', 'Salvager Dopak'),
        victims=('Militia Corporal Zherron', 'Ruins Salvager Jorran', 'Historian Akkere'),
        suspects=(
            ('Mechanic Akkere', 'Hydrospanner Tinker', 'g_sithcomm01'),
            ('Mercenary Dopak', 'Khoonda Lookout', 'g_sithass01'),
            ('Force Seeker Disciple', 'Sublevel Chronicler', 'g_darkjedi01'),
        ),
        locations=('Khoonda Front Steps', 'Ruined Enclave Courtyard', 'Kinrath Cave Rim'),
        thief_name='Enclave Relics Thug',
        vip_name='Salvager Jorran',
        hostage_name='Captured Militia Scout',
        droid_name='Khoonda Turret Controller',
        disputants=('Commander Zherron', 'Mercenary Chief Azgul'),
        destination_planet='Nar Shaddaa',
    ),
    'Korriban K2': dict(
        broker_name='Excavation Scout Lonn',
        broker_title='Dreshdae Ash-Watch Arbiter',
        broker_tpl='g_sithcomm01',
        hostile_label='Hssiss Stalkers & Sith Tomb Wraiths',
        fugitives=('Sith Assassin Shade', 'Tomb Looter Vorn'),
        victims=('Jedi Seeker Lonna Vash', 'Salvager Rix', 'Czerka Scout Tal'),
        suspects=(
            ('Salvager Krel', 'Dreshdae Ruin Guide', 'g_sithcomm01'),
            ('Silent Assassin', 'Shyrack Watcher', 'g_sithass01'),
            ('Rogue Apprentice', 'Ludo Tomb Seeker', 'g_darkjedi01'),
        ),
        locations=('Ruined Dreshdae Docks', 'Shyrack Cave Rim', 'Sith Academy Threshold'),
        thief_name='Holocron Thief Shade',
        vip_name='Expedition Guide Lonn',
        hostage_name='Trapped Salvager Krel',
        droid_name='Tomb Telemetry Droid',
        disputants=('Jedi Explorer Echo', 'Sith Ruin Guard'),
        destination_planet='Onderon',
    ),
    'Malachor V': dict(
        broker_name='Vanguard Recon Officer Vex',
        broker_title='Trayus Storm Watch',
        broker_tpl='g_sithcomm01',
        hostile_label='Storm Beasts & Sith Marauder Shades',
        fugitives=('Trayus Dread Assassin', 'Shattered Sith Vanguard'),
        victims=('Mandalorian Pathfinder', 'Republic Shadow Recon', 'Lost Padawan Shade'),
        suspects=(
            ('Shattered Assassin', 'Trayus Bridge Watch', 'g_sithass01'),
            ('Crusader Remnant', 'Storm Valley Scout', 'g_sithcomm01'),
            ('Trayus Chronicler', 'Obsidian Corridor Shade', 'g_darkjedi01'),
        ),
        locations=('Depths Lightning Ridge', 'Trayus Bridge Approach', 'Storm Beast Crater'),
        thief_name='Trayus Relic Thief',
        vip_name='Storm-Stranded Scout',
        hostage_name='Imprisoned Recon Initiate',
        droid_name='Remote Recon Sphere',
        disputants=('Trayus Sentinel Shade', 'Mandalorian Echo'),
        destination_planet='Dxun',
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
        guilty_clue="Custom boot-tread resin from {guilty}'s work boots tracked beside the victim at {loc}.",
        guilty_alibi="Wait—those seals aren't mine! Everyone wears standard-issue boots around {loc}!",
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
    lim = _safe_int(n, 0, minimum=0)
    clean = ' '.join(_CTRL_RE.sub(' ', str(text or '')).split())
    if len(clean) <= lim:
        return clean
    clipped = clean[:lim].rsplit(' ', 1)[0].rstrip(' ,;:')
    return clipped if len(clipped) >= max(8, lim // 2) else clean[:lim]


def _planet_flavor_for(planet: str, game_id: str = 'k1') -> dict:
    p = str(planet or '').strip()
    if str(game_id or 'k1').strip().lower() == 'k2':
        if p == 'Dantooine':
            p = 'Dantooine K2'
        elif p == 'Korriban':
            p = 'Korriban K2'
    return PLANET_FLAVOR.get(p) or PLANET_FLAVOR['Taris']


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
    return zone_spec.zone_id if zone_spec.game_id == 'k2' else 'tar_m03aa'


def _default_faction_for_planet(planet: str) -> tuple[str, str]:
    fid, name = PLANET_PATRON_FACTION.get(planet, ('hunters_lodge', 'Galactic Arbiters'))
    if fid not in factions_mod.FACTION_BY_ID:
        return ('hunters_lodge', name)
    return (fid, name)


def _reward_item_for(planet: str, r: random.Random, *, game_id: str = 'k1', exclude=()) -> tuple[str, str]:
    is_k2 = (str(game_id or '').lower() == 'k2') or (planet in K2_PLANETS)
    pool = K2_QUEST_REWARD_ITEMS if is_k2 else QUEST_REWARD_ITEMS
    banned = {str(x or '').strip().lower() for x in (exclude or ()) if str(x or '').strip()}
    if banned:
        filtered = tuple(item for item in pool if str(item[0]).strip().lower() not in banned)
        if filtered:
            pool = filtered
    return r.choice(pool)


def _proof_item_for(arch: str, planet: str, *, game_id: str = 'k1') -> tuple[str, str]:
    pair = QUEST_PROOF_ITEMS.get(arch)
    if not pair:
        return '', ''
    is_k2 = (str(game_id or '').lower() == 'k2') or (planet in K2_PLANETS)
    return pair[1] if is_k2 else pair[0]


def _challenger_tpl_for(planet: str, k1_tpl: str, k2_tpl: str = 'g_sithcomm01', *, game_id: str = 'k1') -> str:
    is_k2 = (str(game_id or '').lower() == 'k2') or (planet in K2_PLANETS)
    return k2_tpl if is_k2 else k1_tpl


def _make_stage(idx: int, kind: str, label: str, *, target_count: int = 1,
                required_item_tpl: str = '', required_item_label: str = '',
                zone_id: str = '', meta: dict | None = None) -> dict:
    return dict(
        idx=_safe_int(idx, 0, minimum=0),
        kind=str(kind),
        label=_clip(label, 96),
        done=False,
        progress=0,
        target_count=_safe_int(target_count, 1, minimum=1),
        required_item_tpl=str(required_item_tpl or '').strip().lower(),
        required_item_label=str(required_item_label or ''),
        zone_id=str(zone_id or ''),
        meta=dict(meta or {}),
    )


def current_stage(quest: dict) -> dict | None:
    """Return the active stage dict in `quest['stages']`, or None when legacy/complete."""
    if not isinstance(quest, dict) or quest.get('completed'):
        return None
    stages = quest.get('stages')
    if not isinstance(stages, list) or not stages:
        return None
    idx = _safe_int(quest.get('stage_index'), 0)
    if idx < 0:
        return stages[0] if isinstance(stages[0], dict) else None
    if idx < len(stages):
        return stages[idx] if isinstance(stages[idx], dict) else None
    return stages[-1] if isinstance(stages[-1], dict) else None


def advance_stage(quest: dict, *, detail: str = '', amount: int = 1) -> tuple[bool, bool]:
    """Increment current stage progress; advance `stage_index` cleanly. Returns `(stage_changed, all_done)`."""
    st = current_stage(quest)
    if st is None:
        return False, bool(quest.get('completed')) if isinstance(quest, dict) else False
    tgt = _safe_int(st.get('target_count'), 1, minimum=1)
    prog = _safe_int(st.get('progress'), 0, minimum=0)
    amt = _safe_int(amount, 1, minimum=1)
    st['progress'] = min(tgt, prog + amt)
    if detail:
        notes = list(quest.get('clues_found') or ())
        if detail not in notes:
            notes.append(detail)
        quest['clues_found'] = notes[-6:]
    if st['progress'] < tgt:
        quest['progress'] = st['progress']
        return False, False
    st['done'] = True
    stages = quest['stages']
    cur_idx = _safe_int(quest.get('stage_index'), 0, minimum=0, maximum=len(stages) - 1)
    if cur_idx + 1 < len(stages):
        quest['stage_index'] = cur_idx + 1
        next_st = stages[cur_idx + 1] if isinstance(stages[cur_idx + 1], dict) else {}
        quest['progress'] = _safe_int(next_st.get('progress'), 0, minimum=0)
        quest['target_count'] = _safe_int(next_st.get('target_count'), 1, minimum=1)
        return True, False
    return True, True


def quest_requires_item(quest: dict) -> tuple[str, str]:
    """Return `(item_tpl, item_label)` when the current stage checks live inventory."""
    st = current_stage(quest)
    if isinstance(st, dict):
        tpl = str(st.get('required_item_tpl') or '').strip().lower()
        if tpl and st.get('kind') in ('return_turnin', 'deliver_item'):
            return tpl, str(st.get('required_item_label') or tpl)
    if not isinstance(quest, dict):
        return '', ''
    if st is None or st.get('kind') in ('return_turnin', 'deliver_item'):
        tpl_top = str(quest.get('required_item_tpl') or '').strip().lower()
        if tpl_top:
            return tpl_top, str(quest.get('required_item_label') or tpl_top)
    return '', ''


def select_next_archetypes(
    recent_archetypes=None,
    count: int = 3,
    *,
    rng=None,
    prefer_tiers=None,
    preferred_archetypes=None,
) -> list[str]:
    """Select `count` distinct quest archetypes avoiding `recent_archetypes[-4:]` to eliminate repeat fatigue."""
    r = rng or random.Random()
    recent = [str(a) for a in (recent_archetypes or ())][-4:]
    recent_set = set(recent)
    fresh = [a for a in QUEST_ARCHETYPES if a not in recent_set]
    stale = [a for a in QUEST_ARCHETYPES if a in recent_set and a != (recent[-1] if recent else '')]
    r.shuffle(fresh)
    r.shuffle(stale)
    pref_set = {str(a) for a in (preferred_archetypes or ()) if a}
    if pref_set:
        fresh = [a for a in fresh if a in pref_set] + [a for a in fresh if a not in pref_set]
        stale = [a for a in stale if a in pref_set] + [a for a in stale if a not in pref_set]
    picked = []
    if prefer_tiers:
        for tier in prefer_tiers:
            cand = next((a for a in fresh if ARCHETYPE_TIERS.get(a) == tier and a not in picked), None)
            if cand:
                picked.append(cand)
    for pool in (fresh, stale, list(QUEST_ARCHETYPES)):
        for a in pool:
            if len(picked) >= count:
                break
            if a not in picked:
                picked.append(a)
        if len(picked) >= count:
            break
    return picked[:count]


def conquest_stance_for_player(zone_owner: str, player_faction: str) -> str:
    owner = str(zone_owner or '').strip().lower()
    pfid = str(player_faction or '').strip().lower()
    if owner and pfid and owner == pfid:
        return 'occupation'
    if owner and owner != pfid:
        return 'resistance'
    return 'frontier'


def decorate_quest_for_doctrine_and_conquest(
    quest: dict,
    *,
    faction_id: str = '',
    career_snapshot: dict | None = None,
    zone_owner: str = '',
) -> dict:
    """Attach canonical Doctrine + Occupation/Resistance conquest framing onto newly generated offers."""
    if not isinstance(quest, dict):
        return quest
    fid = str(faction_id or '').strip().lower()
    doc = factions_mod.doctrine_for_faction(fid) if fid else None
    snap = dict(career_snapshot or {})
    if fid and not snap:
        snap = {'stage_name': 'Initiate'}
    stance = conquest_stance_for_player(zone_owner, fid)
    quest['faction_doctrine_id'] = doc.doctrine_id if doc else ''
    quest['doctrine_name'] = doc.name if doc else ''
    quest['career_stage'] = str(snap.get('stage_name') or '')
    quest['conquest_stance'] = stance
    quest['zone_owner'] = str(zone_owner or '').strip().lower()
    if stance == 'occupation':
        fshort = factions_mod.FACTION_BY_ID[fid].short_label if fid in factions_mod.FACTION_BY_ID else fid
        if not str(quest.get('title') or '').startswith('[Occupation]'):
            quest['title'] = _clip(f"[Occupation] {quest.get('title') or 'Sector Patrol'}", 64)
        quest['briefing'] = _clip(f"[{fshort} Occupation Duty] {quest.get('briefing') or ''}", 240)
    elif stance == 'resistance':
        oshort = factions_mod.FACTION_BY_ID[zone_owner].short_label if zone_owner in factions_mod.FACTION_BY_ID else zone_owner
        if not str(quest.get('title') or '').startswith('[Resistance]'):
            quest['title'] = _clip(f"[Resistance] {quest.get('title') or 'Undermine Cell'}", 64)
        quest['briefing'] = _clip(f"[Underground Resistance vs {oshort}] {quest.get('briefing') or ''}", 240)
    return quest


def build_faction_induction_quest(faction_spec: factions_mod.FactionSpec, zone_spec,
                                  *, player_level: int = 1, galaxy_mode: str = 'k1', rng=None) -> dict:
    """Build a lore-authentic multi-step faction initiation quest (`faction_induction`)."""
    r = rng or random.Random()
    ind = factions_mod.induction_for_faction(faction_spec.faction_id)
    if ind is None:
        raise ValueError(f'Missing FactionInductionSpec for {faction_spec.faction_id}')
    planet = getattr(zone_spec, 'planet', 'Taris')
    is_k2 = (getattr(zone_spec, 'game_id', 'k1') == 'k2') or (galaxy_mode == 'k2' and faction_spec.faction_id in ('mandalorians', 'hunters_lodge'))
    proof_tpl = ind.proof_item_k2 if is_k2 else ind.proof_item_k1
    challenger_tpl = ind.challenger_tpl_k2 if is_k2 else ind.challenger_tpl_k1
    hq_zid = factions_mod.hq_zone_for_mode(faction_spec.faction_id, galaxy_mode) or getattr(zone_spec, 'zone_id', 'tar_m02aa')
    leader = next((n for n in faction_spec.npcs if n.role == 'leader'), faction_spec.npcs[0])
    qid = uuid.uuid4().hex[:8]
    lvl_scale = _safe_int(player_level, 1, minimum=1, maximum=20)
    stages = []
    s_idx = 0
    if ind.requires_code_trial:
        stages.append(_make_stage(
            s_idx, 'moral_choice_nexus',
            f"Meditate & answer Code Trial ({faction_spec.short_label} Pillar)",
            zone_id=hq_zid,
            meta=dict(prompt=ind.code_prompt, choices=list(ind.code_choices), role='code_trial'),
        ))
        s_idx += 1
    stages.append(_make_stage(
        s_idx, 'defeat_or_confront',
        f"Best {ind.challenger_name}" + (' (Combat or Coerce)' if ind.supports_confront else ''),
        zone_id=hq_zid,
        meta=dict(target_name=ind.challenger_name, target_tpl=challenger_tpl,
                  supports_confront=ind.supports_confront, confront_label=ind.confront_label),
    ))
    s_idx += 1
    stages.append(_make_stage(
        s_idx, 'loot_pickup',
        f"Collect {ind.proof_label} ({proof_tpl})",
        zone_id=hq_zid,
        meta=dict(drop_tpl=proof_tpl, drop_label=ind.proof_label, drop_claimed=False),
    ))
    s_idx += 1
    stages.append(_make_stage(
        s_idx, 'return_turnin',
        f"Present {ind.proof_label} to {leader.name} at {hq_zid}",
        required_item_tpl=proof_tpl,
        required_item_label=ind.proof_label,
        zone_id=hq_zid,
        meta=dict(turnin_npc=leader.name, faction_id=faction_spec.faction_id),
    ))
    reward_tpl, reward_name = _reward_item_for(planet, r, game_id=('k2' if is_k2 else 'k1'), exclude=(proof_tpl,))
    return dict(
        qid=qid,
        archetype='faction_induction',
        quest_tier='faction_induction',
        faction_induction_id=faction_spec.faction_id,
        title=_clip(f"{faction_spec.short_label}: {ind.title}", 64),
        briefing=_clip(ind.lore_pitch, 240),
        patron_name=leader.name,
        patron_label=f"{faction_spec.name} Recruiter",
        faction_id=faction_spec.faction_id,
        origin_zone=hq_zid,
        target_zone=hq_zid,
        target_zone_label=getattr(zone_spec, 'label', hq_zid),
        planet=planet,
        stages=stages,
        stage_index=0,
        target_count=1,
        progress=0,
        completed=False,
        outcome='',
        required_item_tpl=proof_tpl,
        required_item_label=ind.proof_label,
        quest_item_tag=f'dq_item_{qid}',
        target_name=_clip(ind.challenger_name, 32),
        target_tpl=challenger_tpl,
        supports_confront=ind.supports_confront,
        clues_found=[],
        xp_reward=420 + lvl_scale * 60,
        credit_reward=200 + lvl_scale * 35,
        rep_reward=100,
        influence_reward=15,
        opinion_reward=18,
        alignment_delta=(15 if faction_spec.faction_id in ('jedi_order', 'republic_fleet', 'hidden_beks', 'wookiee_resistance')
                         else (-15 if faction_spec.faction_id in ('sith_academy', 'black_vulkars', 'the_exchange', 'genoharadan') else 0)),
        reward_item=(reward_tpl, reward_name),
        oath_complete_line=ind.oath_complete_line,
    )


def build_deterministic_quest(zone_spec, archetype: str, *, player_level: int = 1,
                              rng=None, planet_hunting_zone=None, custom_hint: str = '',
                              planet_override: str = '') -> dict:
    """Construct a complete, 100% playable multi-step quest contract grounded to KotOR world primitives."""
    r = rng or random.Random()
    arch = archetype if archetype in QUEST_ARCHETYPES else 'stolen_heirloom_recovery'
    planet = planet_override or (zone_spec.planet if zone_spec.planet in PLANET_FLAVOR else 'Taris')
    game_id = 'k2' if (getattr(zone_spec, 'game_id', 'k1') == 'k2' or planet in K2_PLANETS) else 'k1'
    flav = _planet_flavor_for(planet, game_id=game_id)
    qid = uuid.uuid4().hex[:8]
    fid, patron_label = _default_faction_for_planet(planet)
    broker_name = flav['broker_name']
    target_zone_id = _hunt_zone_for(zone_spec, planet_hunting_zone)
    # Keep safe-hub/local errands & murder investigations anchored locally where the patron stands when needed
    local_only_archs = (
        'stolen_heirloom_recovery',
        'murder_investigation',
        'droid_repair_fetch',
        'faction_diplomacy_mediation',
    )
    active_target_zone = zone_spec.zone_id if arch in local_only_archs else target_zone_id
    target_zone_spec = sandbox_mod.ZONE_BY_ID.get(active_target_zone) or zone_spec
    loc_name = r.choice(flav['locations'])
    pre_proof_tpl = _proof_item_for(arch, planet, game_id=game_id)[0]
    reward_tpl, reward_name = _reward_item_for(planet, r, game_id=game_id, exclude=(pre_proof_tpl,))
    lvl_scale = _safe_int(player_level, 1, minimum=1, maximum=20)
    base_xp = 380 + lvl_scale * 70
    base_cr = 180 + lvl_scale * 45
    tier = ARCHETYPE_TIERS.get(arch, 'contract')

    if arch == 'stolen_heirloom_recovery':
        proof_tpl, proof_label = _proof_item_for(arch, planet, game_id=game_id)
        thief_name = flav.get('thief_name') or 'Relic Thief'
        thief_tpl = _challenger_tpl_for(planet, 'g_blkvulkgang01', 'g_sithass01', game_id=game_id)
        stages = [
            _make_stage(0, 'defeat_or_confront', f"Track & confront or defeat {thief_name}",
                        zone_id=active_target_zone,
                        meta=dict(target_name=thief_name, target_tpl=thief_tpl, supports_confront=True)),
            _make_stage(1, 'loot_pickup', f"Loot {proof_label} ({proof_tpl}) from dropped pack",
                        zone_id=active_target_zone,
                        meta=dict(drop_tpl=proof_tpl, drop_label=proof_label, drop_claimed=False)),
            _make_stage(2, 'return_turnin', f"Return {proof_label} to {broker_name}",
                        required_item_tpl=proof_tpl, required_item_label=proof_label,
                        zone_id=zone_spec.zone_id, meta=dict(turnin_npc=broker_name)),
        ]
        return dict(
            qid=qid, archetype=arch, quest_tier=tier,
            title=_clip(f"Stolen Relic: {thief_name}", 64),
            briefing=_clip(
                f"{thief_name} robbed a citizen near {loc_name}. Confront or defeat them, "
                f"recover the {proof_label}, and return it to {broker_name}.", 240),
            patron_name=broker_name, patron_label=patron_label, faction_id=fid,
            origin_zone=zone_spec.zone_id, target_zone=active_target_zone,
            target_zone_label=target_zone_spec.label, planet=planet,
            stages=stages, stage_index=0, target_count=1, progress=0,
            completed=False, outcome='',
            required_item_tpl=proof_tpl, required_item_label=proof_label,
            quest_item_tag=f'dq_item_{qid}',
            target_name=_clip(thief_name, 32), target_tpl=thief_tpl,
            clues_found=[],
            xp_reward=base_xp, credit_reward=base_cr,
            rep_reward=105, influence_reward=10, opinion_reward=12, alignment_delta=3,
            reward_item=(reward_tpl, reward_name),
        )

    if arch == 'cull_hunt':
        target_count = r.randint(3, 4)
        proof_tpl, proof_label = _proof_item_for(arch, planet, game_id=game_id)
        stages = [
            _make_stage(0, 'defeat_or_confront', f"Eliminate {target_count} hostiles in {target_zone_spec.label}",
                        target_count=target_count, zone_id=active_target_zone),
            _make_stage(1, 'loot_pickup', f"Collect {proof_label} ({proof_tpl})",
                        zone_id=active_target_zone, meta=dict(drop_tpl=proof_tpl, drop_label=proof_label, drop_claimed=False)),
            _make_stage(2, 'return_turnin', f"Turn in {proof_label} to {broker_name}",
                        required_item_tpl=proof_tpl, required_item_label=proof_label,
                        zone_id=zone_spec.zone_id, meta=dict(turnin_npc=broker_name)),
        ]
        return dict(
            qid=qid, archetype=arch, quest_tier=tier,
            title=_clip(f"{planet}: Cull {flav['hostile_label']}", 64),
            briefing=_clip(
                f"Hostile packs are surging in {target_zone_spec.label}. Eliminate {target_count} hostiles, "
                f"collect the {proof_label}, and report back.", 240),
            patron_name=broker_name, patron_label=patron_label, faction_id=fid,
            origin_zone=zone_spec.zone_id, target_zone=active_target_zone,
            target_zone_label=target_zone_spec.label, planet=planet,
            stages=stages, stage_index=0, target_count=target_count, progress=0,
            completed=False, outcome='',
            required_item_tpl=proof_tpl, required_item_label=proof_label,
            quest_item_tag=f'dq_item_{qid}', clues_found=[],
            xp_reward=base_xp, credit_reward=base_cr,
            rep_reward=110, influence_reward=10, opinion_reward=12, alignment_delta=0,
            reward_item=(reward_tpl, reward_name),
        )

    if arch == 'bounty_execution':
        fugitive_name = r.choice(flav['fugitives'])
        proof_tpl, proof_label = _proof_item_for(arch, planet, game_id=game_id)
        ftpl = _challenger_tpl_for(planet, 'g_mandalor01' if planet != 'Korriban' else 'g_darkjedi01', 'g_darkjedi01', game_id=game_id)
        stages = [
            _make_stage(0, 'defeat_or_confront', f"Hunt & defeat fugitive {fugitive_name} in {target_zone_spec.label}",
                        zone_id=active_target_zone, meta=dict(target_name=fugitive_name, target_tpl=ftpl)),
            _make_stage(1, 'loot_pickup', f"Recover {proof_label} ({proof_tpl})",
                        zone_id=active_target_zone, meta=dict(drop_tpl=proof_tpl, drop_label=proof_label, drop_claimed=False)),
            _make_stage(2, 'return_turnin', f"Claim bounty payout from {broker_name}",
                        required_item_tpl=proof_tpl, required_item_label=proof_label,
                        zone_id=zone_spec.zone_id, meta=dict(turnin_npc=broker_name)),
        ]
        return dict(
            qid=qid, archetype=arch, quest_tier=tier,
            title=_clip(f"Bounty: {fugitive_name}", 64),
            briefing=_clip(
                f"Track armed fugitive {fugitive_name} inside {target_zone_spec.label}, "
                f"seize their {proof_label}, and turn it in to {broker_name}.", 240),
            patron_name=broker_name, patron_label=patron_label, faction_id=fid,
            origin_zone=zone_spec.zone_id, target_zone=active_target_zone,
            target_zone_label=target_zone_spec.label, planet=planet,
            stages=stages, stage_index=0, target_count=1, progress=0,
            completed=False, outcome='',
            required_item_tpl=proof_tpl, required_item_label=proof_label,
            quest_item_tag=f'dq_item_{qid}',
            target_name=_clip(fugitive_name, 32), target_tpl=ftpl,
            target_taunt=f"So {broker_name} sent another dog after me? Draw your weapon!",
            clues_found=[],
            xp_reward=int(round(base_xp * 1.35)), credit_reward=int(round(base_cr * 1.45)),
            rep_reward=140, influence_reward=12, opinion_reward=15, alignment_delta=0,
            reward_item=(reward_tpl, reward_name),
        )

    if arch == 'salvage_recovery':
        item_obj_lbl = r.choice((
            'Encrypted Syndicate Strongbox',
            'Stolen Kolto Manifesto Case',
            'Black-Market Hyperdrive Core',
        ))
        proof_tpl, proof_label = _proof_item_for(arch, planet, game_id=game_id)
        gtpl = _challenger_tpl_for(planet, 'g_assaultdroid01', 'g_assaultdroid01', game_id=game_id)
        stages = [
            _make_stage(0, 'defeat_or_confront', f"Clear Cache Sentry guarding {item_obj_lbl}",
                        zone_id=active_target_zone, meta=dict(target_name='Cache Sentry Unit', target_tpl=gtpl)),
            _make_stage(1, 'loot_pickup', f"Loot {proof_label} ({proof_tpl}) from {item_obj_lbl}",
                        zone_id=active_target_zone, meta=dict(drop_tpl=proof_tpl, drop_label=proof_label, drop_claimed=False)),
            _make_stage(2, 'return_turnin', f"Deliver {proof_label} to {broker_name}",
                        required_item_tpl=proof_tpl, required_item_label=proof_label,
                        zone_id=zone_spec.zone_id, meta=dict(turnin_npc=broker_name)),
        ]
        return dict(
            qid=qid, archetype=arch, quest_tier=tier,
            title=_clip(f"Recover: {item_obj_lbl}", 64),
            briefing=_clip(
                f"Destroy the sentinel guarding {item_obj_lbl} in {target_zone_spec.label}, "
                f"salvage the {proof_label}, and return it to {broker_name}.", 240),
            patron_name=broker_name, patron_label=patron_label, faction_id=fid,
            origin_zone=zone_spec.zone_id, target_zone=active_target_zone,
            target_zone_label=target_zone_spec.label, planet=planet,
            stages=stages, stage_index=0, target_count=1, progress=0,
            completed=False, outcome='',
            object_label=_clip(item_obj_lbl, 32),
            required_item_tpl=proof_tpl, required_item_label=proof_label,
            quest_item_tag=f'dq_item_{qid}',
            guard_tpls=(gtpl, 'g_sithcomm01'), clues_found=[],
            xp_reward=int(round(base_xp * 1.25)), credit_reward=int(round(base_cr * 1.35)),
            rep_reward=120, influence_reward=10, opinion_reward=14, alignment_delta=2,
            reward_item=(reward_tpl, reward_name),
        )

    if arch == 'sabotage_sweep':
        stages = [
            _make_stage(0, 'interact_prop', f"Slice 2 compromised relays in {target_zone_spec.label}",
                        target_count=2, zone_id=active_target_zone, meta=dict(prop_role='sabotage_nodes')),
            _make_stage(1, 'return_turnin', f"Report purge completion to {broker_name}",
                        zone_id=zone_spec.zone_id, meta=dict(turnin_npc=broker_name)),
        ]
        return dict(
            qid=qid, archetype=arch, quest_tier=tier,
            title=_clip(f"Slice {planet} Relay Nodes", 64),
            briefing=_clip(
                f"Locate and slice 2 compromised security consoles in {target_zone_spec.label}, "
                f"then report back to {broker_name}.", 240),
            patron_name=broker_name, patron_label=patron_label, faction_id=fid,
            origin_zone=zone_spec.zone_id, target_zone=active_target_zone,
            target_zone_label=target_zone_spec.label, planet=planet,
            stages=stages, stage_index=0, target_count=2, progress=0,
            completed=False, outcome='',
            node_labels=('North Sector Relay', 'Perimeter Security Node'), nodes_done=[],
            required_item_tpl='', required_item_label='', clues_found=[],
            xp_reward=int(round(base_xp * 1.30)), credit_reward=int(round(base_cr * 1.40)),
            rep_reward=125, influence_reward=12, opinion_reward=14, alignment_delta=0,
            reward_item=(reward_tpl, reward_name),
        )

    if arch == 'vip_escort_extraction':
        vip_name = flav.get('vip_name') or 'Stranded Envoy'
        atpl = _challenger_tpl_for(planet, 'g_mandalor01', 'g_sithass01', game_id=game_id)
        stages = [
            _make_stage(0, 'talk_npc', f"Locate and rally {vip_name}",
                        zone_id=active_target_zone, meta=dict(npc_role='vip', npc_name=vip_name)),
            _make_stage(1, 'defeat_or_confront', "Defeat Ambush Assassin targeting extraction route",
                        zone_id=active_target_zone, meta=dict(target_name='Extraction Ambusher', target_tpl=atpl)),
            _make_stage(2, 'escort_vip', f"Guide {vip_name} to the Extraction Beacon",
                        zone_id=active_target_zone, meta=dict(prop_role='extract_beacon')),
            _make_stage(3, 'return_turnin', f"Confirm safe extraction with {broker_name}",
                        zone_id=zone_spec.zone_id, meta=dict(turnin_npc=broker_name)),
        ]
        return dict(
            qid=qid, archetype=arch, quest_tier=tier,
            title=_clip(f"Escort: {vip_name}", 64),
            briefing=_clip(
                f"Rally {vip_name} in {target_zone_spec.label}, clear any ambush along the extraction corridor, "
                f"and reach the Extraction Beacon.", 240),
            patron_name=broker_name, patron_label=patron_label, faction_id=fid,
            origin_zone=zone_spec.zone_id, target_zone=active_target_zone,
            target_zone_label=target_zone_spec.label, planet=planet,
            stages=stages, stage_index=0, target_count=1, progress=0,
            completed=False, outcome='',
            target_name=_clip(vip_name, 32), target_tpl=atpl,
            required_item_tpl='', required_item_label='', clues_found=[],
            xp_reward=int(round(base_xp * 1.45)), credit_reward=int(round(base_cr * 1.40)),
            rep_reward=145, influence_reward=14, opinion_reward=16, alignment_delta=5,
            reward_item=(reward_tpl, reward_name),
        )

    if arch == 'smuggler_courier_run':
        proof_tpl, proof_label = _proof_item_for(arch, planet, game_id=game_id)
        dest_planet = flav.get('destination_planet') or 'Manaan'
        dest_zid = zone_spec.zone_id  # Also allow in-sector Starport Courier Drop so single-shard stays 100% completable
        stages = [
            _make_stage(0, 'loot_pickup', f"Collect {proof_label} ({proof_tpl}) from Lockbox",
                        zone_id=zone_spec.zone_id, meta=dict(drop_tpl=proof_tpl, drop_label=proof_label, drop_claimed=False)),
            _make_stage(1, 'deliver_item', f"Deliver {proof_label} to Courier Receiver ({dest_planet} Relay)",
                        required_item_tpl=proof_tpl, required_item_label=proof_label,
                        zone_id=dest_zid, meta=dict(prop_role='courier_drop', dest_planet=dest_planet)),
        ]
        return dict(
            qid=qid, archetype=arch, quest_tier=tier,
            title=_clip(f"Courier Run: {dest_planet} Manifest", 64),
            briefing=_clip(
                f"Collect the sealed {proof_label} from the Dead-Drop Lockbox and deliver it cleanly "
                f"to the Starport Courier Receiver bound for {dest_planet}.", 240),
            patron_name=broker_name, patron_label=patron_label, faction_id=fid,
            origin_zone=zone_spec.zone_id, target_zone=zone_spec.zone_id,
            target_zone_label=zone_spec.label, planet=planet,
            stages=stages, stage_index=0, target_count=1, progress=0,
            completed=False, outcome='',
            required_item_tpl=proof_tpl, required_item_label=proof_label,
            quest_item_tag=f'dq_item_{qid}', clues_found=[],
            xp_reward=int(round(base_xp * 1.05)), credit_reward=int(round(base_cr * 1.15)),
            rep_reward=95, influence_reward=8, opinion_reward=10, alignment_delta=0,
            reward_item=(reward_tpl, reward_name),
        )

    if arch == 'hostage_rescue':
        hostage_name = flav.get('hostage_name') or 'Captured Spacer'
        gtpl = _challenger_tpl_for(planet, 'g_mandalor01', 'g_sithcomm01', game_id=game_id)
        stages = [
            _make_stage(0, 'defeat_or_confront', f"Defeat Captor Warden holding {hostage_name}",
                        zone_id=active_target_zone, meta=dict(target_name='Captor Warden', target_tpl=gtpl)),
            _make_stage(1, 'talk_npc', f"Unseal restraints and free {hostage_name}",
                        zone_id=active_target_zone, meta=dict(npc_role='hostage', npc_name=hostage_name)),
            _make_stage(2, 'return_turnin', f"Confirm rescue with {broker_name}",
                        zone_id=zone_spec.zone_id, meta=dict(turnin_npc=broker_name)),
        ]
        return dict(
            qid=qid, archetype=arch, quest_tier=tier,
            title=_clip(f"Rescue: {hostage_name}", 64),
            briefing=_clip(
                f"{hostage_name} is held hostage in {target_zone_spec.label}. Eliminate the Captor Warden, "
                f"release {hostage_name}, and report back.", 240),
            patron_name=broker_name, patron_label=patron_label, faction_id=fid,
            origin_zone=zone_spec.zone_id, target_zone=active_target_zone,
            target_zone_label=target_zone_spec.label, planet=planet,
            stages=stages, stage_index=0, target_count=1, progress=0,
            completed=False, outcome='',
            target_name=_clip(hostage_name, 32), target_tpl=gtpl,
            required_item_tpl='', required_item_label='', clues_found=[],
            xp_reward=int(round(base_xp * 1.40)), credit_reward=int(round(base_cr * 1.30)),
            rep_reward=140, influence_reward=14, opinion_reward=16, alignment_delta=6,
            reward_item=(reward_tpl, reward_name),
        )

    if arch == 'droid_repair_fetch':
        proof_tpl, proof_label = _proof_item_for(arch, planet, game_id=game_id)
        droid_name = flav.get('droid_name') or 'Disabled Astromech'
        stages = [
            _make_stage(0, 'interact_prop', f"Diagnose damaged {droid_name} chassis",
                        zone_id=zone_spec.zone_id, meta=dict(prop_role='disabled_droid', droid_name=droid_name)),
            _make_stage(1, 'loot_pickup', f"Retrieve spare {proof_label} ({proof_tpl})",
                        zone_id=zone_spec.zone_id, meta=dict(drop_tpl=proof_tpl, drop_label=proof_label, drop_claimed=False)),
            _make_stage(2, 'deliver_item', f"Install {proof_label} into {droid_name}",
                        required_item_tpl=proof_tpl, required_item_label=proof_label,
                        zone_id=zone_spec.zone_id, meta=dict(prop_role='disabled_droid', droid_name=droid_name)),
        ]
        return dict(
            qid=qid, archetype=arch, quest_tier=tier,
            title=_clip(f"Repair: {droid_name}", 64),
            briefing=_clip(
                f"{droid_name} locked down near {loc_name}. Diagnose the fault, recover a {proof_label}, "
                f"and install it to restore telemetry.", 240),
            patron_name=broker_name, patron_label=patron_label, faction_id=fid,
            origin_zone=zone_spec.zone_id, target_zone=zone_spec.zone_id,
            target_zone_label=zone_spec.label, planet=planet,
            stages=stages, stage_index=0, target_count=1, progress=0,
            completed=False, outcome='',
            required_item_tpl=proof_tpl, required_item_label=proof_label,
            quest_item_tag=f'dq_item_{qid}', clues_found=[],
            xp_reward=base_xp, credit_reward=base_cr,
            rep_reward=100, influence_reward=10, opinion_reward=12, alignment_delta=2,
            reward_item=(reward_tpl, reward_name),
        )

    if arch == 'faction_diplomacy_mediation':
        d0, d1 = flav.get('disputants') or ('Settler Delegate', 'Syndicate Representative')
        stages = [
            _make_stage(0, 'talk_npc', f"Hear both claims: {d0} & {d1}",
                        target_count=2, zone_id=zone_spec.zone_id, meta=dict(disputants=[d0, d1])),
            _make_stage(1, 'interact_prop', "Audit the Disputed Charter Terminal",
                        zone_id=zone_spec.zone_id, meta=dict(prop_role='charter_terminal')),
            _make_stage(2, 'moral_choice_nexus', "Rule on the Dispute (Peace, Favor Warlord, or Tribute)",
                        zone_id=zone_spec.zone_id, meta=dict(
                            role='mediation_verdict',
                            prompt=f"Mediate between {d0} and {d1} regarding {loc_name} rights:",
                        )),
        ]
        return dict(
            qid=qid, archetype=arch, quest_tier=tier,
            title=_clip(f"Mediate: {d0} vs {d1}", 64),
            briefing=_clip(
                f"Tensions flare between {d0} and {d1} near {loc_name}. Hear both parties, "
                f"verify the Charter Terminal, and issue your binding ruling.", 240),
            patron_name=broker_name, patron_label=patron_label, faction_id=fid,
            origin_zone=zone_spec.zone_id, target_zone=zone_spec.zone_id,
            target_zone_label=zone_spec.label, planet=planet,
            stages=stages, stage_index=0, target_count=2, progress=0,
            completed=False, outcome='',
            disputants=[d0, d1], interviewed=[],
            required_item_tpl='', required_item_label='', clues_found=[],
            xp_reward=int(round(base_xp * 1.45)), credit_reward=int(round(base_cr * 1.35)),
            rep_reward=150, influence_reward=16, opinion_reward=18, alignment_delta=0,
            reward_item=(reward_tpl, reward_name),
        )

    if arch == 'dark_nexus_purification':
        gtpl = _challenger_tpl_for(planet, 'g_darkjedi01', 'g_darkjedi01', game_id=game_id)
        stages = [
            _make_stage(0, 'defeat_or_confront', f"Defeat Force Anomaly Guardian in {target_zone_spec.label}",
                        zone_id=active_target_zone, meta=dict(target_name='Anomaly Guardian', target_tpl=gtpl)),
            _make_stage(1, 'moral_choice_nexus', "Cleanse (Light) or Siphon (Dark) the Fractured Nexus",
                        zone_id=active_target_zone, meta=dict(role='force_nexus')),
            _make_stage(2, 'return_turnin', f"Report Nexus outcome to {broker_name}",
                        zone_id=zone_spec.zone_id, meta=dict(turnin_npc=broker_name)),
        ]
        return dict(
            qid=qid, archetype=arch, quest_tier=tier,
            title=_clip(f"Force Rift: {planet} Nexus", 64),
            briefing=_clip(
                f"A destabilized Force Echo pulses in {target_zone_spec.label}. Strike down its Guardian "
                f"and decide whether to purify the Nexus or claim its dark resonance.", 240),
            patron_name=broker_name, patron_label=patron_label, faction_id=fid,
            origin_zone=zone_spec.zone_id, target_zone=active_target_zone,
            target_zone_label=target_zone_spec.label, planet=planet,
            stages=stages, stage_index=0, target_count=1, progress=0,
            completed=False, outcome='',
            target_name='Anomaly Guardian', target_tpl=gtpl,
            required_item_tpl='', required_item_label='', clues_found=[],
            xp_reward=int(round(base_xp * 1.50)), credit_reward=int(round(base_cr * 1.45)),
            rep_reward=160, influence_reward=15, opinion_reward=18, alignment_delta=0,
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
    stages = [
        _make_stage(0, 'interact_prop', f"Inspect {victim_name}'s body & Evidence Case",
                    target_count=2, zone_id=zone_spec.zone_id, meta=dict(prop_role='murder_forensics')),
        _make_stage(1, 'talk_npc', 'Question suspects & check alibis',
                    target_count=1, zone_id=zone_spec.zone_id, meta=dict(role='murder_suspects')),
        _make_stage(2, 'moral_choice_nexus', 'Deliver binding Arbitration Verdict (suspect menu)',
                    zone_id=zone_spec.zone_id, meta=dict(role='murder_verdict')),
    ]
    return dict(
        qid=qid,
        archetype='murder_investigation',
        quest_tier='meaningful',
        title=_clip(title, 64),
        briefing=_clip(briefing, 240),
        patron_name=broker_name,
        patron_label=patron_label,
        faction_id=fid,
        origin_zone=zone_spec.zone_id,
        target_zone=zone_spec.zone_id,
        target_zone_label=zone_spec.label,
        planet=planet,
        stages=stages,
        stage_index=0,
        target_count=3,  # corpse + evidence + verdict
        progress=0,
        completed=False,
        outcome='',
        required_item_tpl='',
        required_item_label='',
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
    """Compile a deterministic playable contract, then optionally polish narrative inside strict schema."""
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
            f"You are a KotOR Persistent Galaxy quest writer on {zone_spec.label}. Fixed mechanics: "
            f"archetype={quest['archetype']}, target_zone={quest['target_zone_label']}, "
            f"item={quest.get('required_item_label') or 'none'}. "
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


def generate_board_offers(ai_router, zone_spec, rng=None, *, planet_hunting_zone=None,
                          player_level: int = 1, recent_archetypes=None) -> list[dict]:
    """Build 3 diverse multi-step Job Board contracts respecting `recent_archetypes` anti-repeat memory."""
    r = rng or random.Random()
    recent = list(recent_archetypes or ())[-4:]
    tiers = ['meaningful', 'contract', 'trivial']
    r.shuffle(tiers)
    chosen = select_next_archetypes(
        recent,
        count=3,
        rng=r,
        prefer_tiers=tuple(tiers),
    )
    offers = []
    for arch in chosen:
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
    active_lines = []
    for q in (active_quests or ()):
        st = current_stage(q) or {}
        st_lbl = st.get('label') or f"{q.get('progress', 0)}/{q.get('target_count', 1)}"
        active_lines.append(f"- Active: {q['title']} ({st_lbl})")
    active_summary = '\n'.join(active_lines) or '- None active.'

    top_offer = (board_offers or [None])[0]
    low = str(speech or '').lower()
    if any(k in low for k in ('murder', 'kill', 'body', 'dead', 'crime', 'arbitrat')):
        top_offer = next((o for o in (board_offers or ()) if o.get('archetype') == 'murder_investigation'), top_offer)
    elif any(k in low for k in ('stole', 'robe', 'thief', 'heirloom')):
        top_offer = next((o for o in (board_offers or ()) if o.get('archetype') == 'stolen_heirloom_recovery'), top_offer)
    elif any(k in low for k in ('bounty', 'hunt', 'fight', 'camp')):
        top_offer = next((o for o in (board_offers or ()) if o.get('archetype') in ('cull_hunt', 'bounty_execution')), top_offer)

    if top_offer is not None:
        fallback_reply = (
            _clip(f"{npc_name}: '{top_offer['title']}' needs doing ({top_offer['briefing']})", 132)
            + ' Check the job board.'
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
        f"You are {npc_name} ({npc_role}) in {zone_label} (Star Wars KotOR Persistent Galaxy). "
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
                suggested_offer_index=(
                    fallback_idx
                    if isinstance(v.get('suggested_offer_index'), bool)
                    else _safe_int(v.get('suggested_offer_index'), fallback_idx)
                ),
            ),
            max_tokens=190,
            wait=10,
        )
        raw_idx = res.get('suggested_offer_index', -1)
        idx = fallback_idx if isinstance(raw_idx, bool) else _safe_int(raw_idx, fallback_idx)
        if not (-1 <= idx < len(board_offers or ())):
            idx = fallback_idx
        reply_text = _clip(str(res.get('reply') or '').strip(), 145)
        if board_offers and ('job board' not in reply_text.lower()) and not any(str(o.get('title') or '') in reply_text for o in board_offers):
            suffix = ' The job board has work.'
            reply_text = _clip(reply_text, 145 - len(suffix)) + suffix
        return dict(reply=reply_text, suggested_offer_index=idx)
    except Exception:
        return dict(reply=_clip(fallback_reply, 145), suggested_offer_index=fallback_idx)


def interrogate_suspect(ai_router, quest: dict, suspect_idx: int, mode: str,
                        player_name: str, zone_label: str) -> str:
    """Generate a suspect interrogation reply strictly locked to the case file & discovered clues."""
    suspects = quest.get('suspects') or []
    sidx = _safe_int(suspect_idx, -1)
    if sidx < 0 or sidx >= len(suspects):
        return 'The suspect says nothing.'
    sus = suspects[sidx]
    discovered = list(quest.get('clues_found') or [])
    if mode == 'confront' and discovered:
        fallback = sus.get('confront_line') or 'I have nothing more to say!'
    else:
        fallback = sus.get('alibi') or 'I was nowhere near the crime scene.'

    if ai_router is None:
        return _clip(fallback, 220)

    is_guilty = (sidx == _safe_int(quest.get('culprit_index'), 0))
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
        'Where were you when the murder happened?'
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
    """Build a base64-ready `coopjournal` payload syncing `quest` & its stages into native KotOR `journal.gui`."""
    qid = str(quest.get('qid') or '0000')[:10]
    plot_id = f'dq_{qid}'[:32]
    title = _clip(quest.get('title') or 'Galaxy Contract', 100)
    planet_key = str(quest.get('planet') or '').replace(' K2', '').strip().lower()
    planet_id = quest_journal.PLANET_IDS.get(planet_key, -1)
    completed = bool(quest.get('completed'))
    outcome = str(quest.get('outcome') or '')
    arch = quest.get('archetype')
    stages = quest.get('stages') if isinstance(quest.get('stages'), list) else None
    cur_idx = _safe_int(quest.get('stage_index'), 0, minimum=0)

    lines = [
        f"Patron: {quest.get('patron_name')} ({quest.get('patron_label')})",
        f"Sector: {quest.get('target_zone_label')}",
    ]
    tier_lbl = str(quest.get('quest_tier') or ARCHETYPE_TIERS.get(arch, 'contract')).replace('_', ' ').title()
    lines.append(f"Arc Type: {tier_lbl}")
    lines.extend(['', str(quest.get('briefing') or ''), ''])

    if arch == 'murder_investigation':
        lines.append(f"[{'Done' if quest.get('corpse_examined') else 'Open'}] Examine Body ({quest.get('victim_name')})")
        lines.append(f"[{'Done' if quest.get('evidence_examined') else 'Open'}] Inspect Evidence ({quest.get('evidence_label')})")
        raw_int = quest.get('interrogated')
        interrogated = set(raw_int) if isinstance(raw_int, (list, tuple, set)) else set()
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
            state = 10 + steps * 20
    elif stages:
        done_count = sum(1 for s in stages if isinstance(s, dict) and s.get('done'))
        for idx_st, st in enumerate(stages):
            if not isinstance(st, dict):
                continue
            mark = 'Done' if (completed or st.get('done')) else ('Now' if idx_st == cur_idx else 'Next')
            extra = ''
            st_tgt = _safe_int(st.get('target_count'), 1, minimum=1)
            st_prog = _safe_int(st.get('progress'), 0, minimum=0)
            if st_tgt > 1 and not st.get('done'):
                extra = f" ({min(st_prog, st_tgt)}/{st_tgt})"
            lines.append(f"[{mark}] {st.get('label')}{extra}")
        req_tpl, req_lbl = quest_requires_item(quest)
        if req_tpl and not completed:
            lines.append(f"Required Item: {req_lbl} ({req_tpl})")
        if quest.get('clues_found'):
            lines.append('')
            lines.append('Chronicle Notes:')
            for c in quest['clues_found'][:3]:
                lines.append(f"• {c}")
        if completed:
            state = 100
            lines.append('')
            lines.append('Contract completed and rewards delivered.')
        else:
            state = 10 + min(80, int(round(80.0 * done_count / max(1, len(stages)))))
    else:
        tgt = _safe_int(quest.get('target_count'), 1, minimum=1)
        prog = min(tgt, _safe_int(quest.get('progress'), 0, minimum=0))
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
