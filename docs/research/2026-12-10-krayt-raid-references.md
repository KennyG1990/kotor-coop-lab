# Krayt dragon raid boss: design references from other games

**Date:** 2026-12-10. **Type:** research note. This is design reference material, not a spec. It gathers proven mechanics for a recurring krayt dragon raid boss on Tatooine that players fight directly, sized for groups of level-50 players, with a possible mid-game version. All mechanics are summarised in our own words. No game text is copied.

**Sources and limits.** Primary sources were used where they could be reached:
- the SWGEmu Core3 server scripts on GitHub, for Star Wars Galaxies creature data;
- developer posts from Star Wars: Galaxy of Heroes (SWGoH), read through the devtrackers.gg mirror because the EA forum URLs now redirect;
- warcraft.wiki.gg, for World of Warcraft (WoW);
- the SWG Restoration wiki;
- jedipedia.net, for Star Wars: The Old Republic (SWTOR) data;
- consolegameswiki, for Final Fantasy XIV (FFXIV);
- Fextralife and GamerGuides, for Monster Hunter (MH).

Some pages refused a direct fetch: swg.fandom.com (HTTP 402) and swgoh.wiki, monsterhunterwiki.org, game.capcom.com manuals and strategywiki.org (HTTP 403). Claims that rest only on a search-engine snippet of those pages are marked **(snippet only)**. Claims with no reachable source are marked **unverified**.

---

## 1. Star Wars Galaxies (SWG) krayt dragons

### 1.1 The kinds, from server data (pre-Combat-Upgrade era)

Source: the SWGEmu Core3 mobile templates in https://github.com/swgemu/Core3/tree/unstable/MMOCoreORB/bin/scripts/mobile/tatooine (`juvenile_canyon_krayt_dragon.lua`, `canyon_krayt_dragon.lua`, `giant_canyon_krayt_dragon.lua`, `krayt_dragon_adolescent.lua`, `krayt_dragon_grand.lua`, `krayt_dragon_ancient.lua`). SWGEmu recreates the 2003-2005 game (before the Combat Upgrade). Its `level` field is that era's creature difficulty rating, not a player level. HAM is SWG's pool of Health, Action and Mind.

| Kind | Level | HAM (base-max) | Hit damage | Model scale | Attacks | Loot roll |
|---|---|---|---|---|---|---|
| Juvenile canyon krayt | 122 | 54,000-64,000 | 745-1,200 | 0.5 | posture-down attack, area attack | 55% |
| Canyon krayt | 275 | 321,000-392,000 | 1,520-2,750 | 0.75 | area attack, stun attack | 70% |
| Giant canyon krayt | 300 | 385,000-471,000 | 1,645-3,000 | 1.2 | area attack, area knockdown | 75% |
| Krayt dragon adolescent | 336 | 410,000-501,000 | 2,270-4,250 | 0.85 | area combo, area knockdown | 80% |
| Grand krayt dragon | 336 | 410,000-501,000 | 2,270-4,250 | 2.35 | area combo, area knockdown, +100 state accuracy | 80% |
| Krayt dragon ancient | 336 | 410,000-501,000 | 2,270-4,250 | 2.05 | area combo, area knockdown, +100 state accuracy | 80% |

- All six are aggressive pack killers, and none can be tamed. Every kind except the juvenile also has the "stalker" flag, so it follows its target. Adult resists are 195 on most damage types; canyon krayts have 160.
- The Grand and the Ancient share the adolescent's stat line. What sets them apart is model size and a +100 state-accuracy bonus that makes their knockdowns land reliably. In SWG the top tier was mostly the same numbers on a bigger body with a guaranteed knockdown.
- Every kind uses area attacks, and the adults add knockdown. A group standing close together gets knocked down together. This is our inference from the templates.
- The spawn table `tatooine_hard_krayt_ne.lua` (https://github.com/swgemu/Core3/blob/unstable/MMOCoreORB/bin/scripts/mobile/spawn/tatooine/tatooine_hard_krayt_ne.lua) has these entries:
  - canyon packs: up to 4 at once, difficulty 122-276, weight 50;
  - giant canyon packs: up to 4, difficulty 275-304, weight 30;
  - Grand: up to 2, difficulty 320-350, weight 15;
  - Ancient: up to 2, difficulty 320-350, weight 15.
- Harvest from a Grand or Ancient: 1,000 carnivore meat, 950 bristly hide and 905 mammal bone.

### 1.2 Later (NGE) levels (snippet only)

The swg.fandom.com page https://swg.fandom.com/wiki/Krayt_Dragon was not fetched; these figures come from its search snippet:
- Adolescent: level 77, spawns near the Tusken bunker.
- Canyon: level 85-89.
- Giant Canyon: level 87-89, 115-135k health, marked as a boss.
- Grand: level 88 with 135k health, though the page also gives 82-89 and 115-130k.
- Ancient: level 90 with 135-142k health. Killing one awards a badge.

The Krayt Graveyard page (https://swg.fandom.com/wiki/Krayt_Graveyard) describes a static spawn of level 80-90 krayts (snippet only). The NGE player level cap was 90, so the Ancient was a level-cap creature.

### 1.3 Drops and their crafting uses

The loot groups and items live in https://github.com/swgemu/Core3/tree/unstable/MMOCoreORB/bin/scripts/loot/groups/creature and `.../loot/items/creature/`.
- **Common group:** either a krayt composite armor segment or krayt dragon scales, 50/50.
- **Pearl group:** always a krayt dragon pearl. The pearl's object is a lightsaber module, `object/tangible/component/weapon/lightsaber/lightsaber_module_krayt_dragon_pearl.iff`.
- **Tissue groups:** The Grand, Ancient and adolescent roll the rare-tissue group, which gives common tissue 70%, uncommon 24% and rare 6%. Canyon krayts roll the uncommon-tissue group.
- **What the items do:**
  - Scales are an armor-segment enhancement: +4 to +8 to each of six resistance types, with 1-11 uses.
  - The composite segment is an armor component: effectiveness 10-25 and integrity 5,000-10,000.
  - Rare tissue is a blaster power-handler enhancement: +30 to +60 maximum damage and 0.3 to 0.6 faster attacks. It drops only from creatures of level 125 or higher.
- **Odds per Ancient kill (derived):** 80% chance of one item. That gives about 12% for a pearl (0.8 × 0.15) and about 1% for rare tissue (0.8 × 0.20 × 0.06). This assumes Core3's denominator of 10,000,000, which the group weights add up to.
- **SWG Restoration**, a live emulator server (https://swgr.org/wiki/loot_guide/):
  - A regular krayt pearl is worth keeping only in high condition.
  - The Ancient Krayt Pearl is very rare and highly sought after.
  - Scratched pearls are junk.
  - Scales are worth keeping at 20+, and 22+ is prized.
- **Restoration Armorsmith page** (https://swgr.org/wiki/armorsmith/): Scales go into the battle-armor segment enhancement slot at up to +25 Health each, or +525 Health for a full suit.
- Pearl quality grades, such as flawless pearls coming from Ancients, appear only in a 2007 archived forum snippet. **Unverified.**

### 1.4 Long-term goals SWG attached to krayts

- **Champion Krayt Killer** collection (https://swgr.org/wiki/rare_dna_samples/): kill 200 juveniles, 150 adolescents, 125 canyon krayts, 100 Grands and 75 Ancients. The reward is a title plus XP, and the collection is a prerequisite for two badge collections.
  - Static spawns: two Grands and one Ancient near the Krayt Graveyard point of interest, plus other fixed adolescent and Grand camps.
  - Juveniles, canyon krayts and Ancients also roam a wide area around the graveyard.
- **Ancient badge:** Killing an Ancient awards an "Ancient Krayt Dragon Hunter" badge, per the fandom snippet and the Restoration badges page (https://swgr.org/wiki/badges/) (snippet only).
- **Difficulty tiers named after creatures** (https://swgr.org/wiki/difficulty_modes/): Restoration's instance tiers are Womp Rat (easy), Bantha (normal), Rancor (hard) and Krayt Dragon (nightmare).
  - Easy drops no valuable loot.
  - Hard and Nightmare remove low-value items from the loot tables.
  - Nightmare adds Legendary item versions and may add mechanics.
  - Each tier scales NPC health, accuracy, damage, defense, knockdown immunity and armor. The page publishes no numbers.

### 1.5 How players fought them

- **Group roles:** General SWG advice is a melee tank in the best armor, a Doctor or Combat Medic healer and ranged damage dealers. This comes from snippets of an archived hunting guide and the SWG Infinity dungeon guides (https://www.swginfinity.com/guides/dungeon-guides). Neither is specific to krayts.
- **Kiting, pet tanks and group size:** Creature Handler pet tanks, kiting with ranged professions and typical group sizes for an Ancient are **unverified**. No reachable source covered them.

---

## 2. Star Wars: Galaxy of Heroes, the Krayt Dragon raid

**Date correction:** the raid launched with the **3 May 2023** title update, not in 2022 (https://devtrackers.gg/swgoh/p/d2f6ea1f-title-update-5-3-2023). It was previewed in the February and April 2023 Road Ahead posts (https://devtrackers.gg/swgoh/p/03091886-road-ahead-february-2023, https://devtrackers.gg/swgoh/p/4fb0d562-road-ahead-april-2023).

### 2.1 Structure (from the February 2023 post)

- **One phase.** The raid revamp made phase counts variable, and Krayt has a single phase. A phase advances only after enough attempts are submitted, never mid-fight.
- **Attempts:**
  - Each attempt has a maximum score that rises with difficulty, and reaching it ends the attempt.
  - Only submitted attempts count, so players can retry freely.
  - Points pool at guild level, so players no longer compete against guildmates.
  - The raid runs its full duration even if it is finished early.
- **Difficulty:** The base level is about Gear 10. Each player picks optional modifiers per attempt, which add challenge and multiply that player's points. This lets guilds of very different strength run the same raid.
- **Factions allowed:** Hutt Cartel, Jawa, Mandalorian, Old Republic and Tusken. Tusken is the starting faction (title update post).
- **Design intent (developers):** two challenges, controlling the boss with debuffs and dealing burst damage in short windows.

### 2.2 Boss mechanics (from the April 2023 preview, still being balanced then)

- **Scoring:** Only damage dealt while the krayt has no bonus Protection counts.
- **Bite (basic attack):** Hits and Dazes the target and splashes everyone else. While Enraged it Stuns the target and Dazes the whole team.
- **Acid Spray:** Instantly kills any swallowed ally, strips the team's buffs, hits everyone and stacks several debuffs. While Enraged those debuffs cannot be resisted or removed.
- **Swallow Whole:** Takes one ally out of the fight.
  - While someone is inside, the krayt gains 20 Defiance stacks and moves 25% slower.
  - Clearing all Defiance frees the ally.
  - Swallowing the last ally ends the battle.
- **Burrow:**
  - The krayt gains 20% bonus Protection. While it holds, only explosives can hurt it, and they deal 400% damage.
  - It then surfaces with **Emerge**, true damage to everyone that grows with the Protection still left, plus a team-wide Stun.
- **Apex Predator (the enrage):**
  - An Enrage meter fills with turns taken and Turn Meter removed. At 100% the krayt is Enraged.
  - The battle ends after 5 Enraged turns.
  - Past 50,000 points, every 5,000 more give the krayt stacking Offense, and each increment is larger than the last.
- **Fearsome Defiance:** Each debuff strips Defiance stacks: Stun or Fear 8, Ability Block 6, Daze 4, Blind 3, Stagger 2, Tenacity Down 1. With no stacks left, the krayt becomes immune to those debuffs.
- **Event tools:**
  - Explosive bundles go off after 5 hits. While the krayt is in Burrow and not Enraged, a blast also knocks back its Turn Meter.
  - A Fire Ballista ability fires two true-damage hits that Daze, Stagger and Stun.
  - Replant Explosives restores bundles, up to 3 at once.
  - Hutt Cartel units double explosive damage. Tusken units cut the ballista cooldown.
- **Difficulty levels 1-6:**
  - Each level needs better gear (Gear 12, then Relic 1, 3, 5, 7 and 8).
  - Each adds stats or damage reduction, and some add abilities: Slam, a Swallow buff, an Acid Spray blind and a Burrow cleanse.
  - Levels 4-6 were kept secret before launch.

### 2.3 Rewards

- **Raid economy (title update post):**
  - Three currencies are spent in shipments, so players choose items instead of getting random drops.
  - There are 15 solo milestones and 9 guild milestones.
  - Early milestones front-load Mk I and Mk II raid tokens.
- **Tracks (February post):**
  - The guild track gives every member the same reward, set by the guild's total. A member needs at least one attempt to qualify.
  - The personal track pays on the player's own points.
  - Raid currency comes only from the featured raid.
- **Reception:** Forum posts complained that maximum Krayt rewards paid less than the old raids for large guilds (https://forums.ea.com/discussions/swgoh-general-discussion-en/krayt-dragon-rewards-need-an-overhaul/3918374) (snippet only).

---

## 3. SWTOR and other Star Wars games

- **SWTOR:** No krayt world boss was found. The nearest is the Sith Warrior class-story boss "Sand Demon" on Tatooine (https://swtor.jedipedia.net/en/npc/sand-demon-2).
  - It is a level 26 elite boss. Its internal ID is `ancient_krayt_dragon`, but it uses another creature's body.
  - Abilities:
    - an acidic-claws passive;
    - Infectious Bite (30 s cooldown);
    - Quake Stomp (35 s, 4 m);
    - a ranged Spit (3 s, 30 m);
    - Maul;
    - normal melee.
  - Its lair is in the Krayt Dragon Graveyard (snippet only).
  - SWTOR's Tatooine world boss and the Dread Masters content are not krayt-related, so they are skipped.
  - SWTOR's codex reportedly calls krayts rare and possibly extinct in its era, about 300 years after KotOR (snippet only).
- **KotOR (the base game):** The Eastern Dune Sea krayt is killed by Komad's plan: lure it with a bantha onto a field of mines (http://www.gamebanshee.com/starwarskotor/locations/easterndunesea.php).
  - The reward is a Krayt Dragon Pearl, which is listed among the lightsaber upgrades (http://www.gamebanshee.com/starwarskotor/upgrades/lightsaber.php). Killing Komad as well gives a second pearl.
  - Whether the vanilla krayt can be fought head-on is **unverified** from these sources.
- **LEGO Star Wars: The Skywalker Saga:** A side quest (https://www.gamepressure.com/lego-star-wars-the-skywalker-saga/tuskens-and-dragons/zafb20).
  - A Jedi uses the Force to make a Tusken dance, which lures the krayt out of its lair.
  - Players fight it while staying out of its attack range. A guide says it telegraphs every attack (https://gameranx.com/features/id/299290/article/lego-star-wars-how-to-unlock-yaddle-by-fighting-the-krayt-dragon/, snippet only).
  - The reward is a character (Yaddle) and a kyber brick.
- **Others:** Star Wars Commander had a krayt unit (snippet only). No fightable krayt was found in Star Wars Outlaws, Fortnite, Battlefront, Jedi: Fallen Order or Jedi: Survivor. That absence is **unverified**; the searches just found nothing.

---

## 4. WoW and FFXIV boss archetypes for a burrowing desert beast

### 4.1 Ouro the Sandworm (Temple of Ahn'Qiraj)

Source: https://warcraft.wiki.gg/wiki/Ouro_the_Sandworm. Server-side spell list: https://azerothcore.org/doxygen/df/d39/boss__ouro_8cpp.html.

**Phase 1 (100-20%):**
- **Sweep:** 360° physical knockback. It throws the tank out, and a second tank must take over.
- **Sand Blast:** a 180° frontal cone with 45-yard range, every 20-25 s, on the top-threat player. It hits for about 3,500-4,500 that resistances cannot reduce, and it wipes the victim's threat.
- **Submerge:**
  - Ouro gets a random chance to submerge about every 90 s, never mid-cast.
  - He always submerges if nobody is in melee range.
  - While under he is untargetable.
- **Dirt mounds:** They chase players and quake for about 1,000 per hit, and they keep hitting anyone who stands on them.
- **Ground Rupture:** about 2,000 to anyone standing on the spot where he surfaces.
- **Scarabs:** a wave on every surfacing. Each locks onto one player and despawns after 45 s.

**Phase 2 (below 20%):**
- He enrages: +150% attack speed and +100% damage.
- He no longer submerges.
- He throws boulders (about 6,000) if nobody is in melee.
- The phase is a pure damage race. There is no fixed timer.

**Type:** Mostly a mechanics fight in phase 1 (tank rotation, facing, mounds), then a stat check below 20%. Several tanks stay in melee after he surfaces so he does not burrow again. Healers stand behind, out of the cone.

### 4.2 Onyxia

Source: https://warcraft.wiki.gg/wiki/Onyxia_(tactics), which covers the patch 3.2.2 level-80 version for 10 and 25 players.

- **Phase 1 (100-65%), on the ground:**
  - Flame Breath, a 45-yard cone.
  - Cleave, which hits the target and up to 10 nearby players.
  - Wing Buffet, a frontal knockback that ignores armor.
  - Tail Sweep, a 30-yard knockback behind her.
  - Only the tank stands at her head, and melee stands at her flanks.
- **Phase 2 (65-40%), in the air:**
  - She has no threat table and melee cannot reach her.
  - Fireballs hit an 8-yard area.
  - Two waves of 20 whelps arrive at the start of the phase and every 90 s.
  - Lair Guards arrive every 30 s, with a 5-second-cast Blast Nova and a fire-cleave weapon buff.
  - **Deep Breath:** an emote, then a fly-through that burns a lane about 10 yards wide. Players dodge sideways.
- **Phase 3 (below 40%), on the ground again:**
  - Bellowing Roar fears everyone for 3 s, and lava erupts during the fear.
  - All the phase 1 abilities return, and whelps still trickle in.
- **Raid make-up:**
  - 10 players: 2 tanks, 2 healers and 6 damage dealers.
  - 25 players: 2 tanks, 5 healers and 18 damage dealers.
- **Original level-60 differences:**
  - She dropped threat between phases.
  - Wing Buffet cut threat.
  - Deep Breath was rarer.
  - No guards appeared in the air phase.
- **Common wipes:** standing at her head or tail, missing a Deep Breath lane, failing to clear whelps or guards.
- **Type:** A mechanics fight with add control. There is no hard enrage. Pressure comes from the add waves.

### 4.3 Patchwerk (Naxxramas)

Source: https://warcraft.wiki.gg/wiki/Patchwerk, which covers the 10 and 25 player versions.

- **Hateful Strike, every 1 s:**
  - It never hits the top-threat tank.
  - It picks the player with the highest current health among the melee players ranked second or third on threat.
  - It hits for 27,750-32,250 on 10 players and 79,000-81,000 on 25.
  - So 25 players need two off-tanks.
- **Frenzy at 5%:** +40% attack speed and +25% damage. It works as a soft enrage, and tanks use their emergency cooldowns.
- **Berserk at 6:00:** +150% attack and move speed, +500% damage and taunt immunity. It cannot be survived.
- **Required damage:** about 12,000 DPS on 10 players and 36,200 DPS on 25, roughly 2,000 per damage dealer.
- **Type:** The textbook gear check, also called tank and spank. The test is sustained damage, tank armor and healer throughput, with almost no movement.

### 4.4 Ragnaros (Molten Core, original)

Source: the 2005 Ten Ton Hammer guide (https://www.tentonhammer.com/guides/mc-boss-guide-boss-10-ragnaros). Timings are confirmed by the Season of Discovery page (https://warcraft.wiki.gg/wiki/Ragnaros_(Season_of_Discovery)). warcraft.wiki.gg has no reachable page for the original encounter.

- **Submerge:**
  - At 3:00 he sinks and summons 8 Sons of Flame.
  - He returns after 90 s or as soon as every Son is dead.
  - The cycle repeats every 3 minutes.
  - Banished Sons count as dead, so banishing the last one brings him back early.
- **Sons of Flame:** They carry a mana-burn aura. The raid focuses one at a time.
- **Abilities:**
  - Wrath of Ragnaros knocks back all melee about every 25 s, so a spare tank stands ready to catch him.
  - A second knockback hits a random ranged player and everyone near them every 20-30 s.
  - Magma Blast hits random players for 4,000-6,000 if nobody is in melee.
  - Melt Weapon damages the weapons of players who hit him.
- **Damage target:** He should be at about 30-40% before the first submerge.
- **Type:** A damage race with an add phase and a gear gate (fire resistance). The submerge cycle is the timer: every cycle that does not end in a kill adds another add wave.

### 4.5 Acidmaw and Dreadscale (Northrend Beasts, Trial of the Crusader)

Source: https://warcraft.wiki.gg/wiki/Northrend_Beasts.

- **Two worms:**
  - One is mobile and the other is rooted. They burrow and swap roles when they come back up.
  - The mobile worm bites its tank and leaves slime pools.
  - The rooted worm sprays and spits at random players and has a 15-yard knockback Sweep.
- **Cross-cure:**
  - Acidmaw's Paralytic Toxin slowly freezes a player.
  - The cure is to run to a player with Dreadscale's Burning Bile and take one fire tick.
- **Kill order:** If one worm dies, the other enrages for at least +50% damage. Groups kill both close together.
- **The whole encounter:** three stages, Gormok, then the worms, then Icehowl.
  - Icehowl charges a marked player's position. If he hits nobody, he slams into the wall, is stunned for about 5 s and takes extra damage. If he hits anyone, they die and he enrages.
  - Each beast berserks (+500%) 15 minutes after arriving.
  - In heroic, the stages start on a timer of about 2-3 minutes, so bosses overlap.
- **Type:** A mechanics fight with a timer that pushes bosses on top of each other.

### 4.6 Heigan the Unclean (Naxxramas): "the dance"

Source: https://warcraft.wiki.gg/wiki/Heigan_the_Unclean.

- **The floor:** four zones erupt in sequence, and one zone is safe at a time. The safe zone sweeps back and forth: 1-2-3-4-3-2-1-2 and so on.
- **Cycle:** 90 s with slow eruptions while he fights normally, then 45 s with fast eruptions while he channels on a platform players must leave.
- **No enrage:** Some kills ran past 30 minutes.
- **Type:** A pure movement test, the archetype the "dance" fight label comes from. Gear barely matters.

### 4.7 FFXIV Giant Tunnel Worm (Cutter's Cry)

Source: https://ffxiv.consolegameswiki.com/wiki/Cutter's_Cry, a level 38 dungeon.

- **While burrowed:**
  - It travels underground and damages anyone standing on its sand traps.
  - It erupts with Earthbreak, which hits hard around the exit point.
  - Bottomless Desert makes a whirlpool that pulls the whole party to the centre. Players then run out before it emerges there.
- **On the surface:** a frontal attack, so the tank faces it away, and a random-target damage-over-time attack.
- Spreading out while it is underground reduces how many players one eruption hits.
- **Type:** A light mechanics fight. It is the cleanest sandworm template: pull in, then punish whoever stays at the emergence point.

---

## 5. Monster Hunter giant sand monsters

### 5.1 Diablos (MH World)

Source: https://monsterhunterworld.wiki.fextralife.com/Diablos. Sonic bomb behaviour is from the MH3U page (https://monsterhunterwiki.org/wiki/Diablos_(MH3U), snippet only).

- **Burrowing:**
  - It tunnels fast and bursts up under a hunter.
  - The tunnelling shakes the ground and staggers people nearby.
  - An audio cue warns before it emerges.
- **Sound weakness:**
  - Loud sound (a Screamer Pod, Noios or Hunting Horn waves) forces it out of the sand and staggers it. It can build up resistance to this over the fight.
  - In MH3U, a Sonic Bomb thrown while it is underground leaves it stuck as if in a pit trap. This fails while it is enraged or about to leave the area (snippet only).
- **Charge:** Its horn charge can turn mid-run. If it hits a wildspire (a rock spire), its horns get stuck and it is briefly helpless.
- **Stamina and rage:**
  - It is most dangerous at the start of the fight. Kiting it until it tires makes it slower and less aggressive.
  - When enraged, its burrow attack covers a wider area.
- **Breakable parts:** horns, back, chest, wings and head, plus a tail that can be cut and carved.
  - Breaking the horns and the back gives specific materials at each rank.
  - Cutting the tail gives carves and a chance at a gem.
- **Weaknesses:** Ice works best on it. Paralysis is its best status ailment.

### 5.2 Jhen Mohran (MH3/MH3U)

Source: https://gamerguides.com/monster-hunter-3-ultimate/guide/the-monsters/elder-dragon/jhen-mohran.

- **The arena:** It is fought from a **sandship** because of its size. Ship weapons are ballistas and a cannon, plus a Dragonator that stops its Board attack on the bow.
- **Boarding:** When it swims alongside, hunters jump onto its back and attack the cracked fins, its weak spots. A hunter who falls off is picked up by the ship.
- **Its attacks on the ship:**
  - Side Barge rams one side of the ship, so players move to the other side.
  - Rock Toss throws rocks at hunters.
  - Body Slam lands it on the deck, so players retreat to the ammunition store.
  - Board is a leap at the bow.
- **Breakable parts:** fangs (each break makes it lurch hard), arms, and cracked fins that take two breaks each.
- **Rage:** Attack rises to 120%. Defense and speed stay the same.
- **Other ship tools:** A gong and a ballista binder can interrupt attacks (https://www.monsterhunterwiki.org/wiki/Jhen_Mohran_(MH3U)/Outdated, snippet only).

### 5.3 Dah'ren Mohran (MH4/MH4U)

Source: https://gamerguides.com/monster-hunter-4/guide/the-monsterdex/elder-dragons/dahren-mohran.

- **Phase 1, the ship phase:**
  - Hunters damage it from range and sometimes climb onto it for melee.
  - The Dragonator stops its frontal ram, which does heavy damage to the ship.
- **Phase 2:**
  - Artillery slows its approach, and the fight ends in melee.
  - It adds a belly flop and a sand vortex.
- **Ship defenses:** the Gong and the Ballista Binder stop most attacks, but both have cooldowns.
- **Ship integrity:** Too many hits on the ship fail the quest.
- **Its attacks:** boulders knock hunters back or disable cannons, and a tusk sweep can be rolled through.
- **Breakable parts:**
  - arms (one break each);
  - the horn, which ballista and cannon shots can break;
  - a weak spot behind the skull;
  - a back weak point reached by climbing a ridge on its side.
- **Rewards from its body:**
  - Mining nodes on its back give rare ores and a very rare stone.
  - Dealing enough damage tips it over, opening the mouth for two extra carves.
  - Eight carves in total.
- **Pacing:** Killing it too early in phase 2 makes it die outside the carving area, so groups let it come in first.

### 5.4 Kulve Taroth Siege (MH World): the recurring multi-party template

Source: https://monsterhunterworld.wiki.fextralife.com/Kulve+Taroth+Siege.

- **Players:** 16 hunters from one Gathering Hub, in parties of four, against one monster.
- **Shared progress:** Every party's tracks and part breaks count toward the same siege. The goal is to break its horns.
- **Failure:** a party fails a run when time runs out or after 3 faints.
- **Rewards:** They depend on progress level and include weapons with randomly assigned stats.
- **Schedule:** It alternated every two weeks with the Safi'jiiva siege.

---

## 6. General raid design principles (WoW)

- **Hard and soft enrage** (https://warcraft.wiki.gg/wiki/Enrage_timer):
  - A hard enrage wipes the group at a fixed time, usually 5-10 minutes.
  - A soft enrage raises the pressure gradually, by time mark, health threshold or player mistakes. Examples: +15% damage every 30 s (Gruul), the boss getting stronger with each kill (Mandokir), healing cut by 99% in the last phase (Chimaeron).
  - The stated purpose is urgency, making damage matter, and stopping undergeared groups from simply out-healing a boss forever.
- **Fight types:**
  - **DPS race** (https://warcraft.wiki.gg/wiki/DPS_race): a built-in clock (enrage, stacking buff or stacking raid damage) with a few mechanics. Once a group outgears it, it becomes tank and spank.
  - **Tank and spank** (https://warcraft.wiki.gg/wiki/Tank_and_spank): the simplest fight, often used as a gear check (Patchwerk, Gruul, Sludgefist).
  - **Dance fight:** the opposite end. Heigan (section 4.6) shows a movement test with no enrage at all.
- **Flexible raiding, introduced in patch 5.4** (Ion Hazzikostas, "Raid Philosophy Part 2", reposted at https://www.wowhead.com/news/warlords-pvp-gearing-blog-patch-5-4-7-hotfixes-for-april-28-raid-philosophy-part-236385):
  - It was a separate difficulty for any group size from 10 to 25, about 20-25% easier than Normal, with every mechanic kept.
  - The same post says Raid Finder forced the team to soften mechanics where one player's mistake wipes the group, because random groups share no history of learning the fight.
- **Warlords of Draenor, patch 6.0.2:**
  - Flexible scaling was extended to Raid Finder, Normal and Heroic, at 10 to 30 players. Mythic became a fixed difficulty tuned for 20 players (https://warcraft.wiki.gg/wiki/Flexible_Raid).
  - The developers' reason for the fixed size: balancing 10-player against 25-player Heroic never worked, because some bosses were easier at one size and some at the other. A single size let them tune for competitive raiders ("Raiding Azeroth Part 3", reproduced at https://www.engadget.com/2014-04-30-raid-design-evolution-and-warlords-of-draenor.html).
- **How flexible scaling works** (https://warcraft.wiki.gg/wiki/Flexible_Raid):
  - Boss health and damage scale more slowly than raid throughput, so bigger groups are slightly favoured.
  - Below 10 players nothing scales down; the fight stays at 10-player difficulty.
  - Most abilities have no fixed breakpoints. Each extra player adds about a 20% chance that an ability hits one more target.
  - A few abilities keep hard breakpoints, such as one more add at a set player count.
  - A 2013 developer proposal replaced breakpoints with weighted odds. The page does not confirm it was shipped.

---

## 7. Mechanics worth borrowing for a krayt raid

1. **Submerge-and-surface cycle with a punished exit point.** The krayt burrows on a timer and travels under the sand. It bursts out under a marked spot and hits hard there, and it may first pull players toward that spot. A rumble and an audio cue warn before each eruption. *(WoW Ouro: submerge, dirt mounds, Ground Rupture; FFXIV Giant Tunnel Worm: Bottomless Desert, Earthbreak; MH Diablos: sound cue and ground shake.)*
2. **Melee must stay engaged.** If nobody is in melee, the krayt burrows at once or hurls rocks or acid at the back line. This stops pure kiting of the boss. *(Ouro: submerge and boulders; Ragnaros: Magma Blast.)*
3. **A frontal acid cone that wipes the tank's threat, plus a 360° tail sweep knockback.** This forces two or three tanks to rotate and keeps everyone else at the flanks. *(Ouro: Sand Blast, Sweep; Onyxia: Flame Breath, Tail Sweep, Wing Buffet.)*
4. **An off-tank soak hit.** A heavy bite lands on the healthiest melee player who is second or third on threat, never the main tank. This is a direct test of tanks and healers. *(WoW Patchwerk: Hateful Strike.)*
5. **Two-stage enrage tuned per tier.** A soft enrage below a health threshold (Ouro +150% attack speed at 20%, Patchwerk Frenzy at 5%) plus a hard enrage at about 6-10 minutes. This makes the fight a gear check without making it only a gear check. *(WoW Ouro, Patchwerk; warcraft.wiki.gg enrage design.)*
6. **Burrow add phase that ends on a timer or a kill.** While the krayt is under, Tusken raiders, sand creatures or juvenile krayts pour in. The krayt resurfaces after N seconds or when the adds are dead, whichever comes first. Each cycle that does not end in a kill adds another wave. *(WoW Ragnaros: Sons of Flame.)*
7. **Tunnel charge lanes in place of an air phase.** The krayt crosses the arena underground and leaves a lane of collapsing sand that players sidestep. This is the burrowing beast's answer to a dragon's flying phase. *(WoW Onyxia: Deep Breath.)*
8. **Roar at phase changes.** A short fear or stun when the krayt surfaces for the last phase, while hazards keep firing. *(Onyxia: Bellowing Roar with lava eruptions; SWGoH: Emerge stuns the whole team.)*
9. **Swallow Whole, with a rescue by crowd control.** The krayt swallows a player and gains Defiance stacks. The group's stuns, fears and other crowd control strip the stacks, and clearing them spits the player out. If the next acid attack lands first, the swallowed player dies. This turns Force powers and stun gadgets into raid tools against a boss that is otherwise immune to crowd control. *(SWGoH: Swallow Whole, Fearsome Defiance.)*
10. **Armored burrow state with burst windows.** While the krayt has its burrow armor, normal damage does little and only special tools work, such as sonic charges, siege bolts or thermal detonators. Breaking the armor opens a short window for big cooldowns. Explosives amplify the damage; they never kill it. *(SWGoH: Burrow Protection and explosive bundles; SWGoH design goal of burst windows.)*
11. **Sound flushes it out.** A sonic grenade or sonic emitter thrown at the burrow track forces the krayt up and staggers it. It builds resistance over the fight, and the trick fails while it is enraged. *(MH Diablos: Screamer Pod, Sonic Bomb.)*
12. **Bait a charge into terrain.** The krayt marks a player and charges that spot. If it hits a rock spire it is stunned for a few seconds and takes extra damage. If it hits a player, that player is downed and the krayt enrages. *(WoW Icehowl; MH Diablos horns stuck in a wildspire.)*
13. **Siege weapons and an interrupt gong.** Players man Tusken ballistae or emplaced repeaters against the krayt's armor, and a shared alarm or gong on a cooldown interrupts its biggest attack. *(MH Jhen and Dah'ren Mohran: ballista, cannon, Dragonator, gong; SWGoH: Fire Ballista.)*
14. **Part breaks that change the loot.** Breaking the horns, cracking its armor plates or wounding its mouth gives bonus loot, raises the pearl chance, or weakens an attack. A final "tip-over" moment allows extra harvesting. *(MH Diablos part breaks; Dah'ren Mohran mining nodes and mouth carves.)*
15. **A mid-game pair of krayts.** Two canyon krayts, one mobile and one rooted, swap roles on each burrow. A debuff from one cures the other's, and killing one enrages the survivor. *(WoW Acidmaw and Dreadscale.)*
16. **Moving safe zones across sand quadrants.** In one phase, sand eruptions sweep the arena in a learnable pattern that speeds up. This gives the "dance" half of the fight. *(WoW Heigan.)*
17. **Flexible scaling, with a fixed top tier.** Scale health and damage more slowly than group size, and let each extra player add a chance for an ability to hit one more target. Keep the hardest tier at one fixed group size so it can be tuned exactly. *(WoW Flexible and Mythic raids.)*
18. **Creature-named difficulty tiers that filter loot.** For example Womp Rat → Bantha → Rancor → Krayt Dragon. Higher tiers drop the junk from the loot tables and add legendary versions. Personal modifiers can multiply score. *(SWG Restoration difficulty modes; SWGoH difficulty modifiers.)*
19. **A recurring hunt with long-term goals.** Size tiers from juvenile to Ancient, as in SWG, give a natural mid-game and level-50 ladder. Kill-count collections give titles. Progress is shared across parties, and the boss returns on a rotation. *(SWG krayt kinds, Champion Krayt Killer and Ancient badge; MH Kulve Taroth siege; SWGoH guild and personal milestones.)*
20. **SWG-style loot split.** Pearls are lightsaber crystals and the rare chase item (about 12% per Ancient kill in SWGEmu data). Scales are armor enhancements. Tissue enhances blaster damage, with a rare tier at about 1%. *(SWG loot tables.)*
