"""Galaxy Factions, Gangs, HQ Command Structures, Reputation, Hidden Quests & Engine Perks.

Defines all 11 joinable orders, gangs, syndicates, tribes, and secret societies across KotOR 1:
- Orders (Level-8 Trial required): Jedi Order (`danm13`), Sith Academy (`korr_m35aa`)
- Gangs / Syndicates / Guilds: Hidden Beks (`tar_m11aa`), Black Vulkars (`tar_m10aa`),
  The Exchange (`tar_m08aa`), Bounty Hunters' Guild (`tat_m17ad`)
- Corps / Tribes / Factions / Secret Orders: Czerka Corporation (`tat_m17ag`),
  Sand People (`tat_m20aa`), Wookiee Resistance (`kas_m23aa`),
  GenoHaradan (`manm26ab`), Republic Fleet Command (`manm26ae`)
"""
from dataclasses import dataclass
import math
import time


@dataclass(frozen=True)
class FactionNpcSpec:
    tag: str
    name: str
    role: str           # 'leader' | 'officer' | 'quartermaster' | 'secret'
    title: str
    class_key: str      # valid key in sandbox.CLASS_BY_KEY
    greeting: str


@dataclass(frozen=True)
class RankPerkSpec:
    rank_index: int     # 0-based into spec.ranks
    label: str
    feats: tuple = ()
    spells: tuple = ()
    fp_bonus: int = 0
    xp_bonus: float = 0.0
    credit_bonus: float = 0.0
    drop_bonus: float = 0.0
    items: tuple = ()


@dataclass(frozen=True)
class HiddenQuestSpec:
    title: str
    rep_required: int
    prompt: str
    target_name: str
    target_tpl: str
    reward_items: tuple
    bonus_feats: tuple = ()
    bonus_spells: tuple = ()
    bonus_fp: int = 0
    perk_label: str = ''


@dataclass(frozen=True)
class FactionInductionSpec:
    faction_id: str
    title: str
    lore_pitch: str
    challenger_name: str
    challenger_tpl_k1: str
    challenger_tpl_k2: str
    proof_item_k1: str
    proof_item_k2: str
    proof_label: str
    oath_complete_line: str
    requires_code_trial: bool = False
    code_prompt: str = ''
    code_choices: tuple = ()     # tuple of (label, passes, response)
    supports_confront: bool = False
    confront_label: str = 'Intimidate / Negotiate Proof'


@dataclass(frozen=True)
class FactionSpec:
    faction_id: str
    name: str
    short_label: str
    hq_zone: str
    category: str       # 'order' | 'gang' | 'syndicate' | 'guild' | 'corp' | 'tribe' | 'secret' | 'military'
    rivals: tuple
    trial_required: bool
    join_blurb: str
    ranks: tuple        # tuple of (rep_threshold, rank_title)
    npcs: tuple         # tuple of FactionNpcSpec
    rank_perks: tuple   # tuple of RankPerkSpec
    hidden_quest: HiddenQuestSpec
    dynamic_quests: tuple


FACTIONS = (
    FactionSpec(
        faction_id='jedi_order',
        name='Jedi Order',
        short_label='Jedi',
        hq_zone='danm13',
        category='order',
        rivals=('sith_academy', 'the_exchange', 'genoharadan'),
        trial_required=True,
        join_blurb='Guardians of the Light headquartered at the Dantooine Jedi Enclave.',
        ranks=((0, 'Enclave Hopeful'), (100, 'Padawan'), (250, 'Jedi Knight'), (450, 'Jedi Master'), (700, 'Council Sentinel')),
        npcs=(
            FactionNpcSpec('p2legend_hq_jedi_leader', 'Master Vandar Tokare', 'leader', 'Council Grand Master', 'consular',
                           'The Force moves through these halls, initiate. Prove your calm before claiming a saber.'),
            FactionNpcSpec('p2legend_hq_jedi_officer', 'Master Zhar Lestin', 'officer', 'Padawan Instructor', 'guardian',
                           'Steel and serenity alike require trial in the field. Ask me for Council assignments.'),
            FactionNpcSpec('p2legend_hq_jedi_secret', 'Master Dorak', 'secret', 'Chronicler of the Enclave', 'sentinel',
                           'Deep beneath Dantooine sleep visions of an older darkness. Earn our trust first.'),
            FactionNpcSpec('p2legend_hq_jedi_qm', 'Enclave Quartermaster Talia', 'quartermaster', 'Armory Keeper', 'guardian',
                           'Robes, crystals, and Enclave battle focus belong to those who serve the Light.'),
        ),
        rank_perks=(
            RankPerkSpec(1, 'Padawan Initiation (Force Sensitive, Lightsaber, Force Push, +60 FP, +10% XP)',
                         feats=(116, 43, 55), spells=(23,), fp_bonus=60, xp_bonus=0.10),
            RankPerkSpec(2, 'Knight Mastery (Adv. Jedi Defense, Knight Speed, +40 FP)',
                         feats=(1,), spells=(34,), fp_bonus=40),
            RankPerkSpec(4, 'Council Sentinel Blessing (Master Jedi Defense, Force Wave, Heal, +50 FP, +20% XP)',
                         feats=(24,), spells=(26, 28), fp_bonus=50, xp_bonus=0.20, items=('g_a_jedirobe02',)),
        ),
        hidden_quest=HiddenQuestSpec(
            title='Echoes of the Star Forge',
            rep_required=250,
            prompt='A fallen shadow lingers near Dantooine ruins. Strike down the Rogue Dark Shade.',
            target_name='Rogue Dark Shade',
            target_tpl='g_darkjedi005',
            reward_items=('g_a_kghtrobe01', 'g_w_sbrcrstl09', 'g_i_belt006'),
            bonus_feats=(89,),
            perk_label='Council Lore: Force Focus Advanced',
        ),
        dynamic_quests=(
            ('Purge the Kath Pack Threat', 'Thin dangerous predators encroaching on Enclave settlers.'),
            ('Track Rogue Dark Acolytes', 'Intercept fallen Force-users operating along frontier roads.'),
            ('Secure Ancient Holocron Shards', 'Defeat Tomb/Ruins scavengers threatening Jedi relics.'),
        ),
    ),
    FactionSpec(
        faction_id='sith_academy',
        name='Sith Academy',
        short_label='Sith',
        hq_zone='korr_m35aa',
        category='order',
        rivals=('jedi_order', 'republic_fleet'),
        trial_required=True,
        join_blurb='Aspirants of Passion trained in Dreshdae and the Korriban Sith Academy.',
        ranks=((0, 'Hopeful'), (100, 'Sith Acolyte'), (250, 'Sith Marauder'), (450, 'Sith Assassin'), (700, 'Dark Lord')),
        npcs=(
            FactionNpcSpec('p2legend_hq_sith_leader', 'Master Uthar Wynn', 'leader', 'Academy Headmaster', 'consular',
                           'Strength decides who walks out of Korriban alive, acolyte. Impress me and claim prestige.'),
            FactionNpcSpec('p2legend_hq_sith_officer', 'Yuthura Ban', 'officer', 'Senior Sith Instructor', 'guardian',
                           'A true Sith takes territory and destroys rivals cleanly. Request prestige tasks here.'),
            FactionNpcSpec('p2legend_hq_sith_secret', 'Lashowe', 'secret', 'Tomb Rival & Seeker', 'sentinel',
                           'Old tombs hold artifacts Uthar locks away. Prove your ruthlessness for the hidden key.'),
            FactionNpcSpec('p2legend_hq_sith_qm', 'Overseer Harkun', 'quartermaster', 'Armory Overseer', 'guardian',
                           'Crimson focus crystals and Academy iron are earned in blood, never begged for.'),
        ),
        rank_perks=(
            RankPerkSpec(1, 'Sith Awakening (Force Sensitive, Lightsaber, Shock, +60 FP, +10% XP)',
                         feats=(116, 43, 55), spells=(43,), fp_bonus=60, xp_bonus=0.10),
            RankPerkSpec(2, 'Marauder Wrath (Power Attack, Lightning, Choke, +40 FP)',
                         feats=(28,), spells=(35, 9), fp_bonus=40),
            RankPerkSpec(4, 'Dark Lord Sovereignty (Master Power Attack, Force Storm, +50 FP, +20% XP)',
                         feats=(83,), spells=(25,), fp_bonus=50, xp_bonus=0.20, items=('g_a_clothes05',)),
        ),
        hidden_quest=HiddenQuestSpec(
            title='Blood of Ajunta Pall',
            rep_required=250,
            prompt='A tomb usurper claims the ancient blade right. Destroy the Tomb Usurper.',
            target_name='Tomb Usurper',
            target_tpl='g_darkjedi005',
            reward_items=('g_a_clothes05', 'g_w_lghtsbr02', 'g_w_sbrcrstl08', 'g_i_gauntlet04'),
            bonus_feats=(90,),
            perk_label='Sith Dominance: Force Focus Mastery',
        ),
        dynamic_quests=(
            ('Break Weak Hopefuls', 'Crush feral Tuk\'ata packs and rival scavengers for prestige.'),
            ('Silence Korriban Dissidents', 'Eliminate deserting dark acolytes before Uthar notices.'),
            ('Tribute from the Ash Valley', 'Reclaim stolen Sith war-tech from rogue patrol droids.'),
        ),
    ),
    FactionSpec(
        faction_id='hidden_beks',
        name='Hidden Beks',
        short_label='Beks',
        hq_zone='tar_m11aa',
        category='gang',
        rivals=('black_vulkars',),
        trial_required=False,
        join_blurb='Honor-bound Lower City swoop gang resisting Vulkar terror under Gadon Thek.',
        ranks=((0, 'Rookie Rider'), (100, 'Street Runner'), (250, 'Enforcer'), (450, 'Lieutenant'), (700, 'Bek Captain')),
        npcs=(
            FactionNpcSpec('p2legend_hq_bek_leader', 'Gadon Thek', 'leader', 'Bek Founder & Boss', 'scoundrel',
                           'Even blind I can size up a shooter. Keep faith with the Beks and Taris backs you.'),
            FactionNpcSpec('p2legend_hq_bek_officer', 'Zaerdra', 'officer', 'First Lieutenant', 'soldier',
                           'Black Vulkars hit our couriers every hour. Grab a contract and teach them manners.'),
            FactionNpcSpec('p2legend_hq_bek_secret', 'Bek Scout Jax', 'secret', 'Prototype Watcher', 'scout',
                           'Someone slipped an accelerator schematic down to the Lower tunnels. Get rep and ask again.'),
            FactionNpcSpec('p2legend_hq_bek_qm', 'Bek Quartermaster Dax', 'quartermaster', 'Garage Quartermaster', 'scout',
                           'Tuned carbines, armor plates, and stimpacks ready for riders in good standing.'),
        ),
        rank_perks=(
            RankPerkSpec(1, 'Bek Grit (Toughness, +5% XP)', feats=(84,), xp_bonus=0.05),
            RankPerkSpec(2, 'Swoop Gunner (Rapid Shot, Weapon Focus Blaster)', feats=(30, 32)),
            RankPerkSpec(4, 'Turf Commander (Improved Toughness, Improved Rapid Shot, +15% Credits)',
                         feats=(123, 92), credit_bonus=0.15, items=('g_a_class5002',)),
        ),
        hidden_quest=HiddenQuestSpec(
            title='Stolen Accelerator Core',
            rep_required=200,
            prompt='A Vulkar saboteur stole our experimental prototype. Hunt down the Vulkar Saboteur.',
            target_name='Vulkar Saboteur',
            target_tpl='g_blkvulkgang01',
            reward_items=('g_a_class5002', 'g_w_blstrpstl005', 'g_i_belt004'),
            bonus_feats=(113,),
            perk_label='Street Duelist Reflexes (Dueling)',
        ),
        dynamic_quests=(
            ('Push Back Black Vulkar Prowlers', 'Clear hostile street gangs out of Lower City lanes.'),
            ('Cull Rakghoul Incursions', 'Clear Under-tunnel monsters before they breach the Bek lift.'),
            ('Intercept Taris Contraband', 'Disrupt hostile raiders hauling stolen swoop parts.'),
        ),
    ),
    FactionSpec(
        faction_id='black_vulkars',
        name='Black Vulkars',
        short_label='Vulkars',
        hq_zone='tar_m10aa',
        category='gang',
        rivals=('hidden_beks',),
        trial_required=False,
        join_blurb='Ruthless Taris cyber-gang seizing Lower City swoop racks by brute force.',
        ranks=((0, 'Prospect'), (100, 'Pit Bruiser'), (250, 'Speed Freak'), (450, 'Cyber Chief'), (700, 'Vulkar Warboss')),
        npcs=(
            FactionNpcSpec('p2legend_hq_vulkar_leader', 'Brejik', 'leader', 'Black Vulkar Boss', 'soldier',
                           'Rules belong to whoever owns the track. Ride hard, break Bek skulls, get paid.'),
            FactionNpcSpec('p2legend_hq_vulkar_officer', 'Kandon Ark', 'officer', 'Operations Chief', 'scoundrel',
                           'Gadon gets soft and old. Take a raid job if you want Vulkar chrome and credits.'),
            FactionNpcSpec('p2legend_hq_vulkar_secret', 'Vexis the Mechanic', 'secret', 'Black-Ops Tuner', 'scout',
                           'We got an off-book hit list tucked under the spice crates. Prove your nerve first.'),
            FactionNpcSpec('p2legend_hq_vulkar_qm', 'Vulkar Enforcer Rusk', 'quartermaster', 'Armory Bruiser', 'soldier',
                           'Heavy vibroblades and scarred battle suits for anyone earning real turf cuts.'),
        ),
        rank_perks=(
            RankPerkSpec(1, 'Garage Brawler (Power Attack, +10% Credits)', feats=(28,), credit_bonus=0.10),
            RankPerkSpec(2, 'Street Cutter (Critical Strike, Weapon Focus Melee)', feats=(8, 37)),
            RankPerkSpec(4, 'Vulkar Chrome Mastery (Imp. Power Attack, Master Critical Strike, +20% Credits)',
                         feats=(17, 81), credit_bonus=0.20, items=('g_a_class6002',)),
        ),
        hidden_quest=HiddenQuestSpec(
            title='Garage Blood Pact',
            rep_required=200,
            prompt='An armored Bek hit-squad leader marked our garage. Wipe out the Bek Hit-Squad Champion.',
            target_name='Bek Hit-Squad Champion',
            target_tpl='g_mandalor01',
            reward_items=('g_a_class6002', 'g_w_vbroswrd03', 'g_i_gauntlet03'),
            bonus_feats=(51,),
            perk_label='Melee Mastery (Weapon Specialization Melee)',
        ),
        dynamic_quests=(
            ('Smash Rival Swoop Crews', 'Take down opposing gang patrols and raiders for protection cuts.'),
            ('Strip Security Patrols', 'Crack hostile patrol droids for black-market servomotors.'),
            ('Dominate Outer Hunting Lanes', 'Collect trophy kills to remind Taris who owns the streets.'),
        ),
    ),
    FactionSpec(
        faction_id='the_exchange',
        name='The Exchange',
        short_label='Exchange',
        hq_zone='tar_m08aa',
        category='syndicate',
        rivals=('republic_fleet', 'jedi_order'),
        trial_required=False,
        join_blurb='Galactic crime syndicate moving spice, black-market hardware, and bounties.',
        ranks=((0, 'Smuggler Contact'), (100, 'Syndicate Courier'), (250, 'Cartel Enforcer'), (450, 'Vigo'), (700, 'Syndicate Baron')),
        npcs=(
            FactionNpcSpec('p2legend_hq_exch_leader', 'Davik Kang', 'leader', 'Taris Exchange Crime Lord', 'scoundrel',
                           'Power is merely credit balance with a sharper trigger. Earn for The Exchange and thrive.'),
            FactionNpcSpec('p2legend_hq_exch_officer', 'Calo Nord', 'officer', 'Chief Syndicate Enforcer', 'soldier',
                           'One. Two. Finish your contracts quickly and nobody asks questions.'),
            FactionNpcSpec('p2legend_hq_exch_secret', 'Hutt Broker Zax', 'secret', 'Ledger Whisperer', 'scoundrel',
                           'Someone skims off Davik\'s off-world crates. Hit 200 standing and I\'ll name the target.'),
            FactionNpcSpec('p2legend_hq_exch_qm', 'Exchange Quartermaster Hudrow', 'quartermaster', 'Vault Keeper', 'scout',
                           'Smuggled heavy pistols and syndicate shielding for proven earners.'),
        ),
        rank_perks=(
            RankPerkSpec(1, 'Cartel Shrewdness (Empathy, +15% Credits)', feats=(10,), credit_bonus=0.15),
            RankPerkSpec(2, 'Dual-Trigger Finesse (Two-Weapon Fighting, Ambidexterity)', feats=(9, 3)),
            RankPerkSpec(4, 'Syndicate Vigo Privilege (Adv. Two-Weapon Fighting, Skill Focus Persuade, +25% Credits)',
                         feats=(85, 73), credit_bonus=0.25, items=('g_a_class7001',)),
        ),
        hidden_quest=HiddenQuestSpec(
            title="Davik's Off-World Ledger",
            rep_required=200,
            prompt='A rogue auditor fled with encrypted Exchange accounts. Silence the Rogue Syndicate Auditor.',
            target_name='Rogue Syndicate Auditor',
            target_tpl='g_mandalor02',
            reward_items=('g_w_blstrpstl006', 'g_a_class7001', 'g_i_belt010'),
            bonus_feats=(46,),
            perk_label='Cartel Gunfighter (Weapon Specialization Blaster)',
        ),
        dynamic_quests=(
            ('Collect Syndicate Debt', 'Eliminate stubborn raiders dodging Exchange tariffs.'),
            ('Clear Smuggler Shipping Lanes', 'Destroy beasts and patrols delaying spice freighters.'),
            ('Seize Rival Stockpiles', 'Secure high-risk combat targets across outer zones.'),
        ),
    ),
    FactionSpec(
        faction_id='hunters_lodge',
        name="Hunters' Lodge",
        short_label='Hunters Lodge',
        hq_zone='tat_m17ad',
        category='guild',
        rivals=(),
        trial_required=False,
        join_blurb='Independent Rim marksmen operating out of the Anchorhead Hunting Lodge.',
        ranks=((0, 'Freelance Tracker'), (100, 'Licensed Hunter'), (250, 'Trophy Marksman'), (450, 'Master Stalker'), (700, 'Apex Grandhunter')),
        npcs=(
            FactionNpcSpec('p2legend_hq_bh_leader', 'Fazil the Huntmaster', 'leader', 'Lodge Guildmaster', 'scout',
                           'No politics here — only clean contracts, paid marks, and steady aim.'),
            FactionNpcSpec('p2legend_hq_bh_officer', 'Marshal Cassus', 'officer', 'Contract Dispatcher', 'soldier',
                           'Got fresh prey prowling every starport perimeter. Ask me for work anytime.'),
            FactionNpcSpec('p2legend_hq_bh_secret', 'Mandalorian Veteran Ordo', 'secret', 'Apex Contract Holder', 'soldier',
                           'Real prey isn\'t listed on the public board. Earn 200 Lodge rep to hear the big mark.'),
            FactionNpcSpec('p2legend_hq_bh_qm', 'Lodge Armorer Greel', 'quartermaster', 'Lodge Armory Master', 'scout',
                           'Long-range carbines, heavy repeaters, and hunting visors stocked for Lodge blood.'),
        ),
        rank_perks=(
            RankPerkSpec(1, 'Guild Marksmanship (Sniper Shot, +10% Drop Bonus)', feats=(31,), drop_bonus=0.10),
            RankPerkSpec(2, 'Long-Range Precision (Weapon Focus Rifle, Imp. Sniper Shot)', feats=(33, 20)),
            RankPerkSpec(4, 'Apex Stalker Edge (Master Sniper Shot, Weapon Spec Rifle, +20% Drop Bonus)',
                         feats=(77, 47), drop_bonus=0.20, items=('g_a_class8001',)),
        ),
        hidden_quest=HiddenQuestSpec(
            title='Apex Trophy Contract',
            rep_required=200,
            prompt='A rogue Mandalorian hunter poached our top Guild client. Defeat the Rogue Mandalorian Hunter.',
            target_name='Rogue Mandalorian Hunter',
            target_tpl='g_mandalor02',
            reward_items=('g_w_hvyblstr02', 'g_a_class8001', 'g_i_mask05'),
            bonus_feats=(49,),
            perk_label='Heavy Ordinance Training (Weapon Spec Heavy Weapons)',
        ),
        dynamic_quests=(
            ('Cull Desert Predators', 'Clear high-danger wildlife packs for Guild pelts and bounties.'),
            ('Eliminate Wanted Mercenaries', 'Bring down rogue raiders operating outside Anchorhead.'),
            ('Track Rogue Assassin Droids', 'Recover targeting cores from malfunctioning combat droids.'),
        ),
    ),
    FactionSpec(
        faction_id='czerka_corp',
        name='Czerka Corporation',
        short_label='Czerka',
        hq_zone='tat_m17ag',
        category='corp',
        rivals=('wookiee_resistance', 'sand_people'),
        trial_required=False,
        join_blurb='Galactic megacorporation funding aggressive mining, slaving, and droid R&D.',
        ranks=((0, 'Contractor'), (100, 'Security Operative'), (250, 'Regional Factor'), (450, 'Executive Director'), (700, 'Board Enforcer')),
        npcs=(
            FactionNpcSpec('p2legend_hq_cz_leader', 'Greeta Holda', 'leader', 'Tatooine Czerka Director', 'scoundrel',
                           'Profit solves what diplomacy merely delays. Protect Czerka assets and collect hazard pay.'),
            FactionNpcSpec('p2legend_hq_cz_officer', 'Protocol Officer Krel', 'officer', 'Compliance Liaison', 'scout',
                           'Every eliminated threat raises quarterly margin. Request field contracts here.'),
            FactionNpcSpec('p2legend_hq_cz_secret', 'Security Chief Dax', 'secret', 'Black-Budget R&D Lead', 'soldier',
                           'Our off-grid prototype went rogue outside Anchorhead. Prove corporate loyalty first.'),
            FactionNpcSpec('p2legend_hq_cz_qm', 'Czerka Requisitions Officer', 'quartermaster', 'Corporate Vault Lead', 'scout',
                           'Corporate implants, heavy shields, and military-issue rifles for top performers.'),
        ),
        rank_perks=(
            RankPerkSpec(1, 'Corporate Technician (Gear Head, +15% Credits)', feats=(12,), credit_bonus=0.15),
            RankPerkSpec(2, 'R&D Cybernetics (Implant Lv 1, Skill Focus Repair)', feats=(14, 74)),
            RankPerkSpec(4, 'Executive Cyber-Suite (Implant Lv 2 & Lv 3, +25% Credits)',
                         feats=(15, 16), credit_bonus=0.25, items=('g_i_frarmbnds04',)),
        ),
        hidden_quest=HiddenQuestSpec(
            title='Project Sandcrawler Blackfile',
            rep_required=200,
            prompt='A classified Czerka assault unit went rogue with executive data. Scrap the Rogue Droid Prototype.',
            target_name='Rogue Droid Prototype',
            target_tpl='g_assaultdroid01',
            reward_items=('g_i_implant301', 'g_w_blstrrfl004', 'g_i_frarmbnds04'),
            bonus_feats=(75,),
            perk_label='Corporate Override (Skill Focus Security)',
        ),
        dynamic_quests=(
            ('Pacify Mining Perimeters', 'Drive off hostile wildlife stalling Czerka sandcrawlers.'),
            ('Audit Hostile Raider Camps', 'Clear unauthorized scavengers near frontier outposts.'),
            ('Salvage Haywire War Droids', 'Destroy defective units and recover proprietary circuitry.'),
        ),
    ),
    FactionSpec(
        faction_id='sand_people',
        name='Sand People',
        short_label='Tuskens',
        hq_zone='tat_m20aa',
        category='tribe',
        rivals=('czerka_corp',),
        trial_required=False,
        join_blurb='Fierce Tatooine dune tribes defending sacred oasis territory with Gaffi steel.',
        ranks=((0, 'Outsider'), (100, 'Dune Scout'), (250, 'Gaffi Warrior'), (450, 'Bantha Champion'), (700, 'Tribal War-Chief')),
        npcs=(
            FactionNpcSpec('p2legend_hq_tusken_leader', 'Tusken Chieftain', 'leader', 'Enclave War-Chief', 'soldier',
                           'Few off-worlders earn breath inside our canyon. Hunt with honor and the desert opens.'),
            FactionNpcSpec('p2legend_hq_tusken_officer', 'Gaffi War-Leader', 'officer', 'Raiding Pack Master', 'scout',
                           'Water thieves and metal beasts spoil the sands. Strike them down for tribal standing.'),
            FactionNpcSpec('p2legend_hq_tusken_secret', 'Storyteller Elder', 'secret', 'Keeper of the Sands', 'scoundrel',
                           'Old legends speak of a Krayt-haunted alpha roaming the dunes. Earn 200 rep first.'),
        ),
        rank_perks=(
            RankPerkSpec(1, 'Desert Endurance (Great Fortitude, +10% XP)', feats=(13,), xp_bonus=0.10),
            RankPerkSpec(2, 'Gaffi Frenzy (Flurry, Weapon Focus Melee)', feats=(11, 37)),
            RankPerkSpec(4, 'Dune Warlord Vitality (Improved Flurry, Master Toughness)',
                         feats=(91, 124), items=('g_a_class6002',)),
        ),
        hidden_quest=HiddenQuestSpec(
            title='Pearl of the Shifting Dunes',
            rep_required=200,
            prompt='An enormous beast terrorizes the sacred ridge. Slay the Dune Stalker Alpha.',
            target_name='Dune Stalker Alpha',
            target_tpl='g_wraid02',
            reward_items=('g_w_gaffi001', 'g_a_class6002', 'g_i_belt005'),
            bonus_feats=(51,),
            perk_label='Gaffi Mastery (Weapon Specialization Melee)',
        ),
        dynamic_quests=(
            ('Drive Out Dune Predators', 'Hunt savage wraids and stalkers near tribal waterlines.'),
            ('Repel Off-World Intruders', 'Clear armed trespassers encroaching on desert territory.'),
            ('Scrap Metal Watchers', 'Smash hostile frontier droids intruding on canyon trails.'),
        ),
    ),
    FactionSpec(
        faction_id='wookiee_resistance',
        name='Wookiee Resistance',
        short_label='Wookiees',
        hq_zone='kas_m23aa',
        category='tribe',
        rivals=('czerka_corp',),
        trial_required=False,
        join_blurb='Rwookrrorro defenders fighting Czerka slavers and Shadowlands horrors under Freyyr.',
        ranks=((0, 'Honor Ally'), (100, 'Canopy Guard'), (250, 'Bowcaster Warden'), (450, 'Elder Champion'), (700, 'Wroshyr Liberator')),
        npcs=(
            FactionNpcSpec('p2legend_hq_wook_leader', 'Freyyr', 'leader', 'Chieftain of Rwookrrorro', 'soldier',
                           'Stand against slavers and predators, friend, and the canopy itself stands behind you.'),
            FactionNpcSpec('p2legend_hq_wook_officer', 'Worrroznor', 'officer', 'Village War-Captain', 'soldier',
                           'Czerka thugs and wild beasts prowl beneath the walkways. Aid our patrols for honor.'),
            FactionNpcSpec('p2legend_hq_wook_secret', 'Shadowlands Guide Rorworr', 'secret', 'Deep-Canopy Hunter', 'scout',
                           'Deep below the lifts lurks a nightmare kinrath alpha. Prove your strength at 200 rep.'),
        ),
        rank_perks=(
            RankPerkSpec(1, 'Wroshyr Vigor (Wookiee Endurance, +10% XP)', feats=(95,), xp_bonus=0.10),
            RankPerkSpec(2, 'Canopy Defender (Toughness, Weapon Focus Rifle)', feats=(84, 33)),
            RankPerkSpec(4, 'Elder Sentinel Might (Improved Toughness, Weapon Spec Rifle)',
                         feats=(123, 47), items=('g_w_bowcstr001',)),
        ),
        hidden_quest=HiddenQuestSpec(
            title='Shadowlands Ritual Blade',
            rep_required=200,
            prompt='A monstrous alpha stalks hunters in the lower canopy. Slay the Shadowlands Beast Champion.',
            target_name='Shadowlands Beast Champion',
            target_tpl='g_kinrath02',
            reward_items=('g_w_bowcstr002', 'g_w_vbroswrd04', 'g_i_gauntlet04'),
            bonus_feats=(13,),
            perk_label='Life-Debt Resilience (Great Fortitude)',
        ),
        dynamic_quests=(
            ('Break Czerka Slaver Raids', 'Eliminate hostile mercenary patrols threatening Wookiee lifts.'),
            ('Thin Shadowlands Packs', 'Cut back wild beasts climbing toward village walkways.'),
            ('Destroy Armed Security Units', 'Smash corporate patrols guarding illicit cages.'),
        ),
    ),
    FactionSpec(
        faction_id='genoharadan',
        name='GenoHaradan',
        short_label='GenoHaradan',
        hq_zone='manm26ab',
        category='secret',
        rivals=('republic_fleet', 'jedi_order'),
        trial_required=False,
        join_blurb='Shadow guild manipulating galactic history from hidden chambers in Ahto City.',
        ranks=((0, 'Unseen Initiate'), (100, 'Silent Knife'), (250, 'Veiled Handler'), (450, 'Shadow Arbiter'), (700, 'Overseer of Five')),
        npcs=(
            FactionNpcSpec('p2legend_hq_geno_leader', 'Hulas', 'leader', 'Master Overseer', 'scoundrel',
                           'History remembers queens and generals. We decide which of them live past sunset.'),
            FactionNpcSpec('p2legend_hq_geno_officer', 'Silent Handler Vorn', 'officer', 'Contract Courier', 'scout',
                           'Clean targets, zero noise. Accept a covert elimination contract when ready.'),
            FactionNpcSpec('p2legend_hq_geno_secret', 'Shadow Mask Rael', 'secret', 'Inner Circle Watcher', 'scoundrel',
                           'A rogue assassin threatens exposure. Reach 200 standing to unlock the Fifth Mark.'),
        ),
        rank_perks=(
            RankPerkSpec(1, 'Unseen Blade (Sneak Attack 1d6, Skill Focus Stealth, +15% Drop Bonus)',
                         feats=(60, 71), drop_bonus=0.15),
            RankPerkSpec(2, 'Shadow Evasion (Sneak Attack 2d6, Lightning Reflexes)', feats=(61, 22)),
            RankPerkSpec(4, 'Fifth-Mark Phantom (Sneak Attack 3d6, Uncanny Dodge, +25% Drop Bonus)',
                         feats=(62, 56), drop_bonus=0.25, items=('g_i_mask06',)),
        ),
        hidden_quest=HiddenQuestSpec(
            title='The Fifth Mark',
            rep_required=200,
            prompt='A rogue high-value Force assassin broke the covenant. Silence the High-Value Rogue Mark.',
            target_name='High-Value Rogue Mark',
            target_tpl='g_darkjedi02',
            reward_items=('g_w_vbroshort03', 'g_i_mask06', 'g_i_frarmbnds03'),
            bonus_feats=(57,),
            perk_label='Phantom Instinct (Uncanny Dodge II)',
        ),
        dynamic_quests=(
            ('Erase Unwanted Witnesses', 'Execute high-risk targets beyond city jurisdiction.'),
            ('Purge Compromised Operatives', 'Clear rogue squads threatening GenoHaradan anonymity.'),
            ('Covert Asset Recovery', 'Eliminate field threats and recover encrypted drop caches.'),
        ),
    ),
    FactionSpec(
        faction_id='republic_fleet',
        name='Republic Fleet Command',
        short_label='Republic',
        hq_zone='manm26ae',
        category='military',
        rivals=('sith_academy', 'the_exchange', 'genoharadan'),
        trial_required=False,
        join_blurb='Republic intelligence and vanguard command defending kolto routes from Manaan.',
        ranks=((0, 'Auxiliary'), (100, 'Ensign'), (250, 'SpecForce Lieutenant'), (450, 'Fleet Commander'), (700, 'Vanguard Admiral')),
        npcs=(
            FactionNpcSpec('p2legend_hq_rep_leader', 'Roland Wann', 'leader', 'Republic Ambassador', 'scoundrel',
                           'Without Manaan\'s kolto, the fleet bleeds out. Stand with the Republic and hold the line.'),
            FactionNpcSpec('p2legend_hq_rep_officer', 'Commander Grann', 'officer', 'SpecForce Dispatcher', 'soldier',
                           'Sith saboteurs and syndicate raiders test our perimeter daily. Sign onto a sortie.'),
            FactionNpcSpec('p2legend_hq_rep_secret', 'Intel Officer Shen', 'secret', 'Fleet Counter-Intel', 'scout',
                           'Sith infiltration reached Ahto East\'s vents. Build 200 standing for classified orders.'),
            FactionNpcSpec('p2legend_hq_rep_qm', 'Republic Quartermaster Vex', 'quartermaster', 'Armory Officer', 'soldier',
                           'Standardized Fleet battle suits and SpecForce carbines reserved for active duty.'),
        ),
        rank_perks=(
            RankPerkSpec(1, 'Fleet Resolve (Iron Will, +10% XP)', feats=(21,), xp_bonus=0.10),
            RankPerkSpec(2, 'SpecForce Drill (Weapon Focus Rifle, Medium Armor)', feats=(33, 6)),
            RankPerkSpec(4, 'Vanguard Command (Heavy Armor, Master Power Blast, +15% XP, +10% Credits)',
                         feats=(4, 82), xp_bonus=0.15, credit_bonus=0.10, items=('g_a_class9001',)),
        ),
        hidden_quest=HiddenQuestSpec(
            title='Kolto Sabotage Ring',
            rep_required=200,
            prompt='A Sith commando infiltrator planted charges near kolto conduits. Defeat the Sith Infiltrator Commander.',
            target_name='Sith Infiltrator Commander',
            target_tpl='g_sithcomm01',
            reward_items=('g_a_class9001', 'g_w_blstrcrbn003', 'g_i_mask04'),
            bonus_feats=(29,),
            perk_label='SpecForce Ordinance (Power Blast)',
        ),
        dynamic_quests=(
            ('Disrupt Sith Forward Squads', 'Neutralize hostile Sith and mercenary cells across sectors.'),
            ('Defend Outer Supply Routes', 'Clear beast packs and raiders threatening kolto convoys.'),
            ('Reclaim Compromised Relay Nodes', 'Eliminate rogue security droids outside embassy range.'),
        ),
    ),
    FactionSpec(
        faction_id='mandalorians',
        name='Mandalorian Clans',
        short_label='Mandalorian',
        hq_zone='liv_m99aa',
        category='military',
        rivals=('jedi_order', 'sith_academy', 'republic_fleet'),
        trial_required=False,
        join_blurb='Honor-bound Neo-Crusader warriors staging from the Mandalore Sector Crusader War-Station.',
        ranks=((0, 'Verd Recruit'), (100, 'Clan Warrior'), (250, 'Neo-Crusader'), (450, 'Supercommando'), (700, 'Rally Master')),
        npcs=(
            FactionNpcSpec('p2legend_hq_mando_leader', 'Rally Master Rohlan', 'leader', 'Crusader Rally Master', 'soldier',
                           'A Mandalorian is forged by trial and iron, not mysticism. Swear the Resol\'nare and claim your armor.'),
            FactionNpcSpec('p2legend_hq_mando_officer', 'Field Marshal Cassus', 'officer', 'Crusader War Marshal', 'soldier',
                           'The galaxy breeds fat targets and weak sentries. Take a clan contract and prove your aim.'),
            FactionNpcSpec('p2legend_hq_mando_secret', 'Veteran Neo-Crusader Jagi', 'secret', 'Concord Dawn Duelist', 'scout',
                           'Only warriors holding 200 Clan standing hear of the rogue warlord stain on our honor.'),
            FactionNpcSpec('p2legend_hq_mando_qm', 'Beskar Armorer Kelborn', 'quartermaster', 'Beskar Forge Master', 'scoundrel',
                           'Heavy Mandalorian battleplate, disruptor barrels, and thermal charges forged for the Clans.'),
        ),
        rank_perks=(
            RankPerkSpec(1, "Beskar Grit (Toughness, Weapon Focus Heavy Weapons, +10% XP)", feats=(84, 35), xp_bonus=0.10),
            RankPerkSpec(2, "Crusader Arsenal (Improved Rapid Shot, Improved Toughness)", feats=(92, 123)),
            RankPerkSpec(4, "Supercommando Forge (Heavy Armor, Weapon Spec Heavy Weapons, +15% XP, +15% Credits)",
                         feats=(4, 49), xp_bonus=0.15, credit_bonus=0.15, items=('g_a_class9003',)),
        ),
        hidden_quest=HiddenQuestSpec(
            title='Oath of Concord Dawn',
            rep_required=200,
            prompt='A dishonored mercenary marauds under stolen Neo-Crusader banners. Defeat the Dishonored Clan Marauder.',
            target_name='Dishonored Clan Marauder',
            target_tpl='g_mandalor03',
            reward_items=('g_a_class9003', 'g_w_dsrptpstl002', 'g_i_frarmbnds07'),
            bonus_feats=(49,),
            perk_label='Clan Ordnance Mastery (Weapon Specialization Heavy Weapons)',
        ),
        dynamic_quests=(
            ('Hunt Worthy Apex Quarry', 'Drop frontier packs and armored raiders to temper clan steel.'),
            ('Purge Cowardly Ambushes', 'Crush hostile gang patrols and corsairs across outer sectors.'),
            ('Test Beskar Against Steel', 'Destroy rogue heavy combat droids on contested worlds.'),
        ),
    ),
)

FACTION_BY_ID = {f.faction_id: f for f in FACTIONS}
FACTIONS_BY_HQ_ZONE = {f.hq_zone: f for f in FACTIONS}

FACTION_ALIASES = {
    'jedi': 'jedi_order',
    'jedi_order': 'jedi_order',
    'order': 'jedi_order',
    'enclave': 'jedi_order',
    'sith': 'sith_academy',
    'sith_academy': 'sith_academy',
    'academy': 'sith_academy',
    'bek': 'hidden_beks',
    'beks': 'hidden_beks',
    'hidden_bek': 'hidden_beks',
    'hidden_beks': 'hidden_beks',
    'vulkar': 'black_vulkars',
    'vulkars': 'black_vulkars',
    'black_vulkar': 'black_vulkars',
    'black_vulkars': 'black_vulkars',
    'exchange': 'the_exchange',
    'the_exchange': 'the_exchange',
    'davik': 'the_exchange',
    'bounty': 'hunters_lodge',
    'hunters': 'hunters_lodge',
    'bounty_hunters': 'hunters_lodge',
    'hunters_lodge': 'hunters_lodge',
    'lodge': 'hunters_lodge',
    'guild': 'hunters_lodge',
    'czerka': 'czerka_corp',
    'czerka_corp': 'czerka_corp',
    'sand': 'sand_people',
    'tusken': 'sand_people',
    'tuskens': 'sand_people',
    'sand_people': 'sand_people',
    'wookiee': 'wookiee_resistance',
    'wookiees': 'wookiee_resistance',
    'rwookrrorro': 'wookiee_resistance',
    'wookiee_resistance': 'wookiee_resistance',
    'geno': 'genoharadan',
    'genoharadan': 'genoharadan',
    'republic': 'republic_fleet',
    'fleet': 'republic_fleet',
    'republic_fleet': 'republic_fleet',
    'mando': 'mandalorians',
    'mandalorian': 'mandalorians',
    'mandalorians': 'mandalorians',
    'clans': 'mandalorians',
    'crusaders': 'mandalorians',
}


def resolve_faction(query: str):
    """Resolve user-entered faction ID, alias, or display substring to a FactionSpec."""
    clean = str(query or '').strip().lower().replace('-', '_').replace(' ', '_')
    if not clean:
        return None
    if clean in FACTION_ALIASES:
        return FACTION_BY_ID.get(FACTION_ALIASES[clean])
    if clean in FACTION_BY_ID:
        return FACTION_BY_ID[clean]
    if len(clean) < 3:
        return None
    for fid, spec in FACTION_BY_ID.items():
        if clean in fid or clean in spec.name.lower().replace(' ', '_') or clean in spec.short_label.lower():
            return spec
    return None


def rank_for_reputation(spec: FactionSpec, rep: int):
    """Return `(rank_index, rank_title)` for `rep` reputation."""
    val = int(rep or 0)
    idx_out = 0
    title_out = spec.ranks[0][1]
    for idx, (thresh, title) in enumerate(spec.ranks):
        if val >= thresh:
            idx_out = idx
            title_out = title
    return idx_out, title_out


def unlocked_perks_for_rep(spec: FactionSpec, rep: int):
    """Return all `RankPerkSpec` unlocked at or below `rep` reputation."""
    rank_idx, _ = rank_for_reputation(spec, rep)
    return [perk for perk in spec.rank_perks if rank_idx >= perk.rank_index]


def check_join_conflicts(spec: FactionSpec, joined_ids):
    """Return list of currently-joined rival `FactionSpec` objects blocking join."""
    joined_set = set(joined_ids or ())
    conflicts = []
    for fid in joined_set:
        if fid == spec.faction_id:
            continue
        other = FACTION_BY_ID.get(fid)
        if not other:
            continue
        if fid in spec.rivals or spec.faction_id in other.rivals:
            conflicts.append(other)
    return conflicts


def passive_bonuses_for_player(prec: dict) -> dict:
    """Aggregate passive XP, credit, and drop multipliers across joined faction ranks."""
    xp_bonus = 0.0
    credit_bonus = 0.0
    drop_bonus = 0.0
    affiliations = list((prec or {}).get('affiliations') or ())
    rep_map = (prec or {}).get('reputation') or {}
    for fid in affiliations:
        spec = FACTION_BY_ID.get(fid)
        if not spec:
            continue
        rep = _safe_rep_int(rep_map.get(fid), 0)
        for perk in unlocked_perks_for_rep(spec, rep):
            xp_bonus += float(perk.xp_bonus)
            credit_bonus += float(perk.credit_bonus)
            drop_bonus += float(perk.drop_bonus)
    return dict(
        xp_mult=round(1.0 + min(1.0, xp_bonus), 3),
        credit_mult=round(1.0 + min(1.0, credit_bonus), 3),
        drop_bonus=round(min(0.45, drop_bonus), 3),
    )


def hq_zone_for_mode(faction_id: str, galaxy_mode: str = 'k1') -> str:
    """Return HQ zone for `faction_id`, upgrading Mandalorians -> Dxun Camp & Hunters -> Nar Shaddaa only when K2 is active."""
    fid = str(faction_id or '').strip().lower()
    spec = FACTION_BY_ID.get(fid)
    mode = str(galaxy_mode or 'k1').strip().lower()
    if mode in ('k2', 'combined'):
        if fid == 'mandalorians':
            return '402dxn'
        if fid == 'hunters_lodge':
            return '301nar'
    return spec.hq_zone if spec is not None else ''


def hq_npcs_for_zone(zone_id: str, galaxy_mode: str = 'k1'):
    """Return `(FactionSpec, tuple[FactionNpcSpec, ...])` if `zone_id` is a faction HQ in `galaxy_mode`, else `(None, ())`."""
    zid = str(zone_id or '').strip().lower()
    mode = str(galaxy_mode or 'k1').strip().lower()
    for spec in FACTIONS:
        if hq_zone_for_mode(spec.faction_id, mode) == zid:
            return spec, spec.npcs
    return None, ()


RIVAL_BLOCK_THRESHOLD = 100


def effective_rivals(faction_id: str) -> tuple[str, ...]:
    """Return symmetrically closed tuple of rival faction IDs for `faction_id`."""
    fid = str(faction_id or '').strip().lower()
    spec = FACTION_BY_ID.get(fid)
    if spec is None:
        return ()
    rivals = {
        other.faction_id
        for other in FACTIONS
        if other.faction_id != fid and (other.faction_id in spec.rivals or fid in other.rivals)
    }
    return tuple(sorted(rivals))


def _parse_rep_int(val) -> int | None:
    if isinstance(val, bool) or val is None:
        return None
    if isinstance(val, float) and not math.isfinite(val):
        return None
    try:
        return int(val)
    except (TypeError, ValueError, OverflowError):
        return None


def _safe_rep_int(val, default: int = 0) -> int:
    parsed = _parse_rep_int(val)
    return parsed if parsed is not None else int(default)


def apply_reputation_delta(prec: dict, faction_id: str, delta: int, *, floor: int = 0) -> dict:
    """Apply positive or negative reputation change, deducting 50% from rivals on positive gains."""
    fid = str(faction_id or '').strip().lower()
    spec = FACTION_BY_ID.get(fid)
    if spec is None or not isinstance(prec, dict):
        return {'ok': False, 'faction_id': '', 'old': 0, 'new': 0, 'rival_changes': {}, 'revoked_perks': []}

    rep_map = dict(prec.get('reputation') or {})
    old = _safe_rep_int(rep_map.get(fid), 0)
    d = _parse_rep_int(delta)
    if d is None:
        return {'ok': False, 'faction_id': fid, 'old': old, 'new': old, 'rival_changes': {}, 'revoked_perks': []}
    if d == 0:
        prec['reputation'] = rep_map
        return {'ok': True, 'faction_id': fid, 'old': old, 'new': old, 'rival_changes': {}, 'revoked_perks': []}

    rival_changes: dict[str, tuple[int, int]] = {}
    revoked_perks: list[str] = []

    def _prune_perks_for(target_fid: str, target_rep: int) -> None:
        t_spec = FACTION_BY_ID.get(target_fid)
        if t_spec is None:
            return
        r_idx, r_title = rank_for_reputation(t_spec, target_rep)
        ranks_map = prec.setdefault('faction_ranks', {})
        ranks_map[target_fid] = r_title
        unlocked = list(prec.get('unlocked_perks') or ())
        if not unlocked:
            return
        drop_keys = {
            f'{target_fid}:{perk.rank_index}'
            for perk in t_spec.rank_perks
            if r_idx < perk.rank_index
        }
        if not drop_keys:
            return
        kept = []
        for k in unlocked:
            if k in drop_keys:
                revoked_perks.append(k)
            else:
                kept.append(k)
        if len(kept) != len(unlocked):
            prec['unlocked_perks'] = kept

    if d > 0:
        new = old + d
        rep_map[fid] = new
        loss = max(1, int(round(d * 0.50)))
        for rid in effective_rivals(fid):
            r_old = _safe_rep_int(rep_map.get(rid), 0)
            if r_old > 0:
                r_new = max(0, r_old - loss)
                rep_map[rid] = r_new
                rival_changes[rid] = (r_old, r_new)
                _prune_perks_for(rid, r_new)
    else:
        new = max(_safe_rep_int(floor, 0), old + d)
        rep_map[fid] = new
        _prune_perks_for(fid, new)

    prec['reputation'] = rep_map
    prec.setdefault('faction_ranks', {})[fid] = rank_for_reputation(spec, new)[1]
    return {
        'ok': True,
        'faction_id': fid,
        'old': old,
        'new': new,
        'rival_changes': rival_changes,
        'revoked_perks': revoked_perks,
    }


award_reputation = apply_reputation_delta


def active_rival_conflicts(prec: dict, faction_id: str) -> list[tuple[str, int]]:
    """Return list of `(rival_fid, standing)` pairs at or above `RIVAL_BLOCK_THRESHOLD`."""
    rep_map = (prec or {}).get('reputation') or {}
    out: list[tuple[str, int]] = []
    for rid in effective_rivals(faction_id):
        val = _safe_rep_int(rep_map.get(rid), 0)
        if val >= RIVAL_BLOCK_THRESHOLD:
            out.append((rid, val))
    return out


def can_access_faction_feature(prec: dict, faction_id: str, min_rep: int = 100) -> tuple[bool, str]:
    """Verify character holds `min_rep` in `faction_id` and has no rival at Rank 1+ (`>= 100`)."""
    fid = str(faction_id or '').strip().lower()
    spec = FACTION_BY_ID.get(fid)
    if spec is None:
        return False, 'Unknown faction.'
    rep = _safe_rep_int(((prec or {}).get('reputation') or {}).get(fid), 0)
    min_req = _safe_rep_int(min_rep, 100)
    if rep < min_req:
        return False, f'Requires {min_req} {spec.name} standing (current: {rep}).'
    for rid, r_rep in active_rival_conflicts(prec or {}, fid):
        r_name = FACTION_BY_ID[rid].name if rid in FACTION_BY_ID else rid
        return False, f'Blocked by rival standing: {r_name} ({r_rep} >= {RIVAL_BLOCK_THRESHOLD}).'
    return True, ''


FACTION_INDUCTIONS: dict[str, FactionInductionSpec] = {
    'jedi_order': FactionInductionSpec(
        faction_id='jedi_order',
        title='Three Trials of the Jedi Enclave',
        lore_pitch=(
            'A Jedi does not rush into battle for glory. Attune at the Enclave Code Pillar, '
            'best our Trial Arbiter Sentinel in disciplined combat, and return the attuned Adegan Shard.'
        ),
        challenger_name='Trial Arbiter Sentinel',
        challenger_tpl_k1='g_assaultdroid01',
        challenger_tpl_k2='g_assaultdroid01',
        proof_item_k1='g_w_sbrcrstl01',
        proof_item_k2='u_l_crys_01',
        proof_label='Attuned Adegan Crystal',
        oath_complete_line='Emotion, yet peace. Stand as a Padawan of the Jedi Order.',
        requires_code_trial=True,
        code_prompt='Jedi Code Meditations: How must a Padawan meet hatred and fear?',
        code_choices=(
            ('Through serenity, knowledge, and harmony in the Force.', True,
             'Master Vandar nods: "Truth spoken in calm. Proceed to the combat arbiter."'),
            ('Through domination so enemies never rise again.', False,
             'Master Vandar frowns: "Passion clouds judgment. Reflect on the Code and meditate again."'),
            ('By hoarding power until none dare challenge me.', False,
             'Master Vandar warns: "That path leads to Korriban, not Dantooine. Try again."'),
        ),
    ),
    'sith_academy': FactionInductionSpec(
        faction_id='sith_academy',
        title='Trials of Korriban Prestige',
        lore_pitch=(
            'At Korriban, titles are torn from the fallen, never typed in chat. Decipher the Sith Code Pillar, '
            'cut down the Rival Korriban Acolyte, and bring back their crimson crystal to prove your chains are broken.'
        ),
        challenger_name='Rival Korriban Acolyte',
        challenger_tpl_k1='g_darkjedi02',
        challenger_tpl_k2='g_darkjedi01',
        proof_item_k1='g_w_sbrcrstl01',
        proof_item_k2='u_l_crys_01',
        proof_label='Crimson Prestige Crystal',
        oath_complete_line='Through victory, your chains are broken. Rise as a Sith Acolyte.',
        requires_code_trial=True,
        code_prompt='Korriban Obelisk Inscription: What grants a Sith true freedom?',
        code_choices=(
            ('Passion fuels strength, power breaks every chain.', True,
             'Master Uthar smiles coldly: "You understand the Code. Now strike down your rival."'),
            ('Submission to Republic laws and Jedi patience.', False,
             'Master Uthar laughs in disgust: "Slave philosophy! Answer the Code again or perish."'),
            ('Avoiding conflict to stay comfortable in the cantina.', False,
             'Master Uthar snarls: "Weakness breeds rot. Recite the Code with conviction."'),
        ),
    ),
    'mandalorians': FactionInductionSpec(
        faction_id='mandalorians',
        title="Rite of the Resol'nare",
        lore_pitch=(
            "You don't type a slogan to wear Neo-Crusader iron. Face Clan Challenger Vexor in single combat, "
            "claim the Beskar Oath Belt from the proving ground, and present it to me in person."
        ),
        challenger_name='Clan Challenger Vexor',
        challenger_tpl_k1='g_mandalor01',
        challenger_tpl_k2='g_sithcomm01',
        proof_item_k1='g_i_belt001',
        proof_item_k2='a_belt_01',
        proof_label='Beskar Oath Belt',
        oath_complete_line="Ib'tuur jatne tuur ash'ad kyr'amur. Welcome to the Mandalorian Clans, Verd!",
    ),
    'hidden_beks': FactionInductionSpec(
        faction_id='hidden_beks',
        title='Swoop Garage Proof',
        lore_pitch=(
            'Anyone can shout Bek colors in a bar. A Black Vulkar saboteur slipped near our Lower City ramp; '
            'drop him, grab the stolen Ion Swoop Stabilizer, and put it in my hands.'
        ),
        challenger_name='Vulkar Garage Saboteur',
        challenger_tpl_k1='g_blkvulkgang01',
        challenger_tpl_k2='g_sithass01',
        proof_item_k1='g_w_iongren01',
        proof_item_k2='g_w_iongren01',
        proof_label='Swoop Ion Stabilizer',
        oath_complete_line='Solid steel and steady nerve. Ride with the Hidden Beks!',
    ),
    'black_vulkars': FactionInductionSpec(
        faction_id='black_vulkars',
        title='Blooding on the Lower Track',
        lore_pitch=(
            'If you want Vulkar chrome, earn it the hard way. Break the Bek Enforcer scouting our turf, '
            'lift his Frag Detonator Case, and bring the hardware back to Brejik.'
        ),
        challenger_name='Bek Turf Enforcer',
        challenger_tpl_k1='g_blkvulkgang01',
        challenger_tpl_k2='g_sithcomm01',
        proof_item_k1='g_w_fraggren01',
        proof_item_k2='g_w_fraggren01',
        proof_label='Stolen Frag Ignition Case',
        oath_complete_line='Brutal and loud. Welcome to the Black Vulkars!',
    ),
    'the_exchange': FactionInductionSpec(
        faction_id='the_exchange',
        title='First Ledger Collection',
        lore_pitch=(
            'The Exchange values results, quiet or loud. A defaulting spice broker hides near the estate perimeter; '
            'coerce or neutralize him, seize the Stun-Sealed Credit Case, and bring it to Davik.'
        ),
        challenger_name='Defaulting Spice Broker',
        challenger_tpl_k1='g_mandalor01',
        challenger_tpl_k2='g_sithass01',
        proof_item_k1='g_w_stungren01',
        proof_item_k2='g_w_stungren01',
        proof_label='Stun-Sealed Credit Ledger',
        oath_complete_line='Your accounts balance nicely. The Exchange welcomes another operative.',
        supports_confront=True,
        confront_label='Intimidate Broker (Demand Ledger)',
    ),
    'hunters_lodge': FactionInductionSpec(
        faction_id='hunters_lodge',
        title='Licensed Hunter Mark',
        lore_pitch=(
            'Every Guild hunter earns their license over real prey. Track the Wanted Rim Poacher outside camp, '
            'claim his Ion Bounty Beacon, and turn it in to the Huntmaster.'
        ),
        challenger_name='Wanted Rim Poacher',
        challenger_tpl_k1='g_mandalor01',
        challenger_tpl_k2='g_sithcomm01',
        proof_item_k1='g_w_iongren01',
        proof_item_k2='g_w_iongren01',
        proof_label='Ion Bounty Beacon',
        oath_complete_line='Clean mark, clean tag. Your Hunters Lodge license is active.',
    ),
    'czerka_corp': FactionInductionSpec(
        faction_id='czerka_corp',
        title='Corporate Asset Recovery',
        lore_pitch=(
            'Czerka onboarding requires proof of asset defense. Neutralize the Sandcrawler Rogue Guard, '
            'recover the Proprietary Ion Relay, and deliver it to Regional Director Holda.'
        ),
        challenger_name='Rogue Salvage Mercenary',
        challenger_tpl_k1='g_mandalor01',
        challenger_tpl_k2='g_assaultdroid01',
        proof_item_k1='g_w_iongren01',
        proof_item_k2='g_w_iongren01',
        proof_label='Proprietary Ion Relay',
        oath_complete_line='Efficiency verified. Your Czerka security clearance is active.',
    ),
    'sand_people': FactionInductionSpec(
        faction_id='sand_people',
        title='Respect of the Shifting Dunes',
        lore_pitch=(
            'No off-worlder breathes free among our tents on words alone. Defeat the Czerka Dune Trespasser, '
            'recover our Adrenal Oasis Vial, and lay it before the Chieftain.'
        ),
        challenger_name='Czerka Dune Trespasser',
        challenger_tpl_k1='g_mandalor01',
        challenger_tpl_k2='g_sithcomm01',
        proof_item_k1='g_i_adrnaline001',
        proof_item_k2='g_i_adrnaline001',
        proof_label='Sacred Oasis Vial',
        oath_complete_line='The sands remember courage. Walk among the Tribes as Dune Scout.',
    ),
    'wookiee_resistance': FactionInductionSpec(
        faction_id='wookiee_resistance',
        title='Stand Against the Slavers',
        lore_pitch=(
            'Honor under the Wroshyr canopy is bought by protecting our people. Crush the Czerka Slaver Overseer, '
            'claim the Stun-Restraint Override, and bring it back to Freyyr.'
        ),
        challenger_name='Czerka Slaver Overseer',
        challenger_tpl_k1='g_mandalor01',
        challenger_tpl_k2='g_sithcomm01',
        proof_item_k1='g_w_stungren01',
        proof_item_k2='g_w_stungren01',
        proof_label='Slaver Restraint Override',
        oath_complete_line='Our debt to you begins today, ally. Rwookrrorro stands with you!',
    ),
    'genoharadan': FactionInductionSpec(
        faction_id='genoharadan',
        title='The Unseen Audition',
        lore_pitch=(
            'Whispered oaths mean nothing to the Five. Silence the Compromised Informant quietly, '
            'retrieve the Ciphered Stun Seal, and return to Hulas without witnesses.'
        ),
        challenger_name='Compromised Informant',
        challenger_tpl_k1='g_darkjedi01',
        challenger_tpl_k2='g_sithass01',
        proof_item_k1='g_w_stungren01',
        proof_item_k2='g_w_stungren01',
        proof_label='Ciphered Whisper Seal',
        oath_complete_line='Clean work. The shadows of GenoHaradan now cloak your name.',
        supports_confront=True,
        confront_label='Extract Cipher Quietly',
    ),
    'republic_fleet': FactionInductionSpec(
        faction_id='republic_fleet',
        title='Ahto Kolto Security Sweep',
        lore_pitch=(
            'Republic Auxiliaries earn their commission on the line. Intercept the Sith Saboteur probing Ahto vents, '
            'recover the Ion Cipher Charge, and report back to Ambassador Roland Wann.'
        ),
        challenger_name='Sith Embassy Saboteur',
        challenger_tpl_k1='g_sithcomm01',
        challenger_tpl_k2='g_sithcomm01',
        proof_item_k1='g_w_iongren01',
        proof_item_k2='g_w_iongren01',
        proof_label='Sith Cipher Charge',
        oath_complete_line='By authority of Republic Fleet Command, welcome aboard, Ensign.',
    ),
}


def induction_for_faction(faction_id: str) -> FactionInductionSpec | None:
    return FACTION_INDUCTIONS.get(str(faction_id or '').strip().lower())


def hq_place_words(faction_id: str, galaxy_mode: str = 'k1') -> str:
    """Where a faction's HQ is, as a local would say it: 'Jedi Enclave Landing Pad on Dantooine' (never a zone id)."""
    from . import sandbox as sandbox_mod
    zone = sandbox_mod.ZONE_BY_ID.get(hq_zone_for_mode(faction_id, galaxy_mode))
    if zone is None:
        return 'their stronghold'
    place = str(zone.label).split(' — ')[-1].split(' - ')[-1].strip()
    planet = str(zone.planet or '').strip()
    return f'{place} on {planet}' if planet and planet.lower() not in place.lower() else place


def format_faction_lore_lead(spec: FactionSpec, galaxy_mode: str = 'k1') -> str:
    """What a local says about joining `spec`: who to seek, where, and which trial. Plain spoken words only."""
    leader = next((n for n in spec.npcs if n.role == 'leader'), spec.npcs[0] if spec.npcs else None)
    ind = induction_for_faction(spec.faction_id)
    who = leader.name if leader is not None else f'the {spec.name}'
    trial = f' and ask for the {ind.title}' if ind is not None else ''
    return f'To join the {spec.name}, seek {who} at the {hq_place_words(spec.faction_id, galaxy_mode)}{trial}.'


def immutable_hq_faction_id(zone_id: str, galaxy_mode: str = 'combined') -> str:
    """Return canonical joinable `faction_id` if `zone_id` is any faction's immutable HQ, else `''`."""
    zid = str(zone_id or '').strip().lower()
    if not zid:
        return ''
    mode = str(galaxy_mode or 'k1').strip().lower()
    for spec in FACTIONS:
        if hq_zone_for_mode(spec.faction_id, mode) == zid:
            return spec.faction_id
    for spec in FACTIONS:
        if spec.hq_zone == zid or getattr(spec, 'k2_hq_zone', '') == zid:
            return spec.faction_id
    return ''


PRESTIGE_BASE_REP = 1200
PRESTIGE_CHAPTER_STEP = 500
EXCOMMUNICATION_COOLDOWN_SEC = 1800.0


@dataclass(frozen=True)
class FactionCareerStage:
    stage_num: int
    name: str
    min_rep: int
    summary: str


CAREER_STAGES: tuple[FactionCareerStage, ...] = (
    FactionCareerStage(1, 'Aspirant', -1, 'Pre-induction probation under HQ Lead supervision via Lore Trial.'),
    FactionCareerStage(2, 'Initiate', 0, 'Sworn member receiving Doctrine dispatches and HQ sanctuary.'),
    FactionCareerStage(3, 'Operative', 250, 'Cross-planet Conquest beacon clearance and signature rank perks.'),
    FactionCareerStage(4, 'Officer', 450, 'Authorized for Field Rally Warrants, Sponsorships, and Patrol Command.'),
    FactionCareerStage(5, 'Exemplar', 700, 'Senior pillar unlocking endless Prestige Chapters without PvP stat creep.'),
)


@dataclass(frozen=True)
class FactionDoctrineSpec:
    doctrine_id: str
    name: str
    faction_ids: tuple[str, ...]
    preferred_archetypes: tuple[str, ...]
    favored_resolutions: tuple[str, ...]
    tenet_summary: str


FACTIONS_DOCTRINES: tuple[FactionDoctrineSpec, ...] = (
    FactionDoctrineSpec(
        doctrine_id='doctrine_order_stewardship',
        name='Order Stewardship',
        faction_ids=('jedi_order', 'republic_fleet'),
        preferred_archetypes=('faction_diplomacy_mediation', 'hostage_rescue', 'vip_escort_extraction', 'dark_nexus_purification'),
        favored_resolutions=('standard', 'diplomatic', 'merciful'),
        tenet_summary='Preserve civilian lives, mediate conflicts cleanly, and defend Republic & Enclave wards.',
    ),
    FactionDoctrineSpec(
        doctrine_id='doctrine_sith_supremacy',
        name='Sith Supremacy',
        faction_ids=('sith_academy',),
        preferred_archetypes=('dark_nexus_purification', 'bounty_execution', 'sabotage_sweep', 'murder_investigation'),
        favored_resolutions=('standard', 'ruthless', 'bribe'),
        tenet_summary='Break rival willpower, seize ancient artifacts, and prove dominance in open conflict.',
    ),
    FactionDoctrineSpec(
        doctrine_id='doctrine_underworld_racket',
        name='Underworld Racket',
        faction_ids=('the_exchange', 'black_vulkars', 'hidden_beks'),
        preferred_archetypes=('smuggler_courier_run', 'stolen_heirloom_recovery', 'sabotage_sweep', 'bounty_execution'),
        favored_resolutions=('standard', 'bribe', 'coerce'),
        tenet_summary='Control swoop racks, move high-risk cargo, and squeeze or protect district ledgers.',
    ),
    FactionDoctrineSpec(
        doctrine_id='doctrine_corporate_cartel',
        name='Corporate Cartel',
        faction_ids=('czerka_corp',),
        preferred_archetypes=('salvage_recovery', 'droid_repair_fetch', 'vip_escort_extraction', 'sabotage_sweep'),
        favored_resolutions=('standard', 'bribe'),
        tenet_summary='Secure ore veins, audit rogue machinery, and safeguard high-margin off-world convoys.',
    ),
    FactionDoctrineSpec(
        doctrine_id='doctrine_apex_hunt_clan',
        name='Apex Hunt Clan',
        faction_ids=('mandalorians', 'hunters_lodge'),
        preferred_archetypes=('bounty_execution', 'cull_hunt', 'hostage_rescue', 'murder_investigation'),
        favored_resolutions=('standard', 'duel', 'trophy'),
        tenet_summary='Claim worthy trophies, honor clean single combat, and track high-value marks across worlds.',
    ),
    FactionDoctrineSpec(
        doctrine_id='doctrine_homeland_mysticism',
        name='Homeland Mysticism',
        faction_ids=('sand_people', 'wookiee_resistance', 'genoharadan'),
        preferred_archetypes=('cull_hunt', 'stolen_heirloom_recovery', 'murder_investigation', 'dark_nexus_purification'),
        favored_resolutions=('standard', 'stealth', 'merciful'),
        tenet_summary='Reclaim ancestral relics, drive trespassers from sacred ground, and guard hidden traditions.',
    ),
)

DOCTRINE_BY_ID: dict[str, FactionDoctrineSpec] = {d.doctrine_id: d for d in FACTIONS_DOCTRINES}
DOCTRINE_BY_FACTION: dict[str, FactionDoctrineSpec] = {
    fid: d for d in FACTIONS_DOCTRINES for fid in d.faction_ids
}


def doctrine_for_faction(faction_id: str) -> FactionDoctrineSpec | None:
    fid = str(faction_id or '').strip().lower()
    return DOCTRINE_BY_FACTION.get(fid)


def are_factions_rival(fid_a: str, fid_b: str) -> bool:
    a = str(fid_a or '').strip().lower()
    b = str(fid_b or '').strip().lower()
    if not a or not b or a == b:
        return False
    return b in effective_rivals(a)


def format_roman(num: int) -> str:
    n = max(1, int(num or 1))
    table = (
        (1000, 'M'), (900, 'CM'), (500, 'D'), (400, 'CD'),
        (100, 'C'), (90, 'XC'), (50, 'L'), (40, 'XL'),
        (10, 'X'), (9, 'IX'), (5, 'V'), (4, 'IV'), (1, 'I'),
    )
    parts = []
    for val, sym in table:
        while n >= val:
            parts.append(sym)
            n -= val
    return ''.join(parts)


def prestige_chapter_for_rep(rep: int) -> int:
    r = int(rep or 0)
    if r < PRESTIGE_BASE_REP:
        return 0
    return 1 + ((r - PRESTIGE_BASE_REP) // PRESTIGE_CHAPTER_STEP)


def censure_record(prec: dict, fid: str, *, now: float | None = None) -> dict:
    ts = float(time.time() if now is None else now)
    norm_fid = str(fid or '').strip().lower()
    cmap = (prec or {}).get('faction_censure') if isinstance(prec, dict) else None
    raw = cmap.get(norm_fid) if isinstance(cmap, dict) else None
    if not isinstance(raw, dict):
        return {
            'strikes': 0,
            'status': 'good_standing',
            'excommunicated_until': 0.0,
            'remaining_sec': 0.0,
            'reasons': [],
        }
    strikes = max(0, int(raw.get('strikes') or 0))
    ex_until = float(raw.get('excommunicated_until') or 0.0)
    rem = max(0.0, ex_until - ts)
    affs = set((prec or {}).get('affiliations') or ())
    if rem > 0.0 or (strikes >= 3 and norm_fid not in affs):
        status = 'excommunicated'
    elif strikes >= 2:
        status = 'probation'
    elif strikes == 1:
        status = 'warning'
    else:
        status = 'good_standing'
    return {
        'strikes': strikes,
        'status': status,
        'excommunicated_until': ex_until,
        'remaining_sec': round(rem, 2),
        'reasons': list(raw.get('reasons') or ()),
    }


def career_snapshot_for_player(prec: dict, fid: str, *, now: float | None = None) -> dict:
    norm_fid = str(fid or '').strip().lower()
    spec = FACTION_BY_ID.get(norm_fid)
    if spec is None:
        return {}
    affs = set((prec or {}).get('affiliations') or ())
    rep = int(((prec or {}).get('reputation') or {}).get(norm_fid, 0))
    doc = doctrine_for_faction(norm_fid)
    cen = censure_record(prec, norm_fid, now=now)
    is_member = norm_fid in affs
    if not is_member:
        stage = CAREER_STAGES[0]
        rank_title = 'Aspirant'
    else:
        stage = CAREER_STAGES[1]
        for st in CAREER_STAGES[1:]:
            if rep >= st.min_rep:
                stage = st
        _, rank_title = rank_for_reputation(spec, rep)
    chapter = prestige_chapter_for_rep(rep) if is_member else 0
    roman = format_roman(chapter) if chapter >= 1 else ''
    prestige_title = f"{rank_title} Chapter {roman}" if chapter >= 1 else rank_title
    can_warrant = bool(is_member and stage.stage_num >= 4 and cen['status'] == 'good_standing')
    return {
        'faction_id': norm_fid,
        'faction_name': spec.name,
        'short_label': spec.short_label,
        'affiliated': is_member,
        'stage_num': stage.stage_num,
        'stage_name': stage.name,
        'rank_title': rank_title,
        'rep': rep,
        'prestige_chapter': chapter,
        'prestige_roman': roman,
        'prestige_title': prestige_title,
        'doctrine_id': doc.doctrine_id if doc else '',
        'doctrine_name': doc.name if doc else '',
        'preferred_archetypes': tuple(doc.preferred_archetypes) if doc else (),
        'favored_resolutions': tuple(doc.favored_resolutions) if doc else (),
        'can_use_officer_warrant': can_warrant,
        'censure_strikes': cen['strikes'],
        'censure_status': cen['status'],
        'excommunicated_remaining_sec': cen['remaining_sec'],
    }


def record_censure_strike(prec: dict, fid: str, reason: str, *, now: float | None = None) -> dict:
    ts = float(time.time() if now is None else now)
    norm_fid = str(fid or '').strip().lower()
    if norm_fid not in FACTION_BY_ID or not isinstance(prec, dict):
        return censure_record({}, '')
    cmap = prec.setdefault('faction_censure', {})
    rec = cmap.setdefault(norm_fid, {'strikes': 0, 'excommunicated_until': 0.0, 'reasons': []})
    strikes = max(0, int(rec.get('strikes') or 0)) + 1
    rec['strikes'] = strikes
    reasons = [str(r) for r in (rec.get('reasons') or ()) if r]
    if reason:
        reasons.append(str(reason)[:64])
    rec['reasons'] = reasons[-10:]
    if strikes >= 3:
        rec['excommunicated_until'] = ts + EXCOMMUNICATION_COOLDOWN_SEC
        affs = [a for a in (prec.get('affiliations') or ()) if str(a).strip().lower() != norm_fid]
        prec['affiliations'] = affs
        if str(prec.get('active_conquest_faction') or '').strip().lower() == norm_fid:
            prec['active_conquest_faction'] = affs[-1] if affs else ''
        apply_reputation_delta(prec, norm_fid, -150)
    return censure_record(prec, norm_fid, now=ts)


def complete_atonement_penance(prec: dict, fid: str, *, now: float | None = None) -> tuple[bool, str]:
    ts = float(time.time() if now is None else now)
    norm_fid = str(fid or '').strip().lower()
    spec = FACTION_BY_ID.get(norm_fid)
    if spec is None or not isinstance(prec, dict):
        return False, 'Unknown faction.'
    cen = censure_record(prec, norm_fid, now=ts)
    if cen['status'] == 'excommunicated':
        return False, f"Excommunicated from {spec.name}. Must wait cooldown and pass re-induction."
    if cen['strikes'] <= 0:
        return False, f"Your standing with {spec.name} is already clear."
    cmap = prec.setdefault('faction_censure', {})
    cmap[norm_fid] = {'strikes': 0, 'excommunicated_until': 0.0, 'reasons': []}
    return True, f"{spec.name} Probation & Censure cleared via HQ Atonement Penance."


def can_reinduct_after_excommunication(prec: dict, fid: str, *, now: float | None = None) -> tuple[bool, str]:
    ts = float(time.time() if now is None else now)
    norm_fid = str(fid or '').strip().lower()
    spec = FACTION_BY_ID.get(norm_fid)
    if spec is None or not isinstance(prec, dict):
        return True, ''
    cen = censure_record(prec, norm_fid, now=ts)
    if cen['status'] == 'excommunicated' and cen['remaining_sec'] > 0.0:
        mins = max(1, int((cen['remaining_sec'] + 59) // 60))
        return False, f"Excommunicated from {spec.name}: re-induction barred for {mins}m."
    if cen['status'] == 'excommunicated' and cen['remaining_sec'] <= 0.0:
        cmap = prec.setdefault('faction_censure', {})
        cmap[norm_fid] = {'strikes': 0, 'excommunicated_until': 0.0, 'reasons': []}
    return True, ''



