---
id: EVENT-2
title: Recurring Krayt Dragon Hunt (Galaxy-Wide Dune Sea World Event, Hide Layers Past the 30,000 HP Cap, SW5e Greater Krayt Numbers)
repo: kotor-unscripted
milestone: v0.9.0-mmo-pillars
status: Todo
labels: enhancement, world, raid, combat, multiplayer, spec-sheet, repo:kotor-unscripted
source_ref: kotor-coop/kotor_player2/{mmo_director.py,mmo_events.py,mmo_raids.py,flashpoint.py,sandbox_cluster.py,sandbox_server.py,factions.py}; kotor-coop/engine/src/libs/game/coopfree.cpp; SW5e (sw5e.com), Monster Manual: Krayt Dragon, Greater and Adult (mechanics and numbers used as they are, Ken 2026-12-10; no SW5e text copied); Ken's request, 2026-12-10
commits: -
validation: Pending
---

# [EVENT-2] Recurring Krayt Dragon Hunt

## Problem

Ken (2026-12-10) wants a recurring krayt dragon fight that is a serious server event. The krayt should be much stronger than Darth Malak.

The game already has a krayt boss, but it is an ordinary world boss:

- `BOSS_BY_ZONE['tat_m18aa']` ("Elder Krayt Matriarch", template `g_kraytdragon01`, wraid adds, 2,000 XP) uses the shared 4-phase world-boss code in `mmo_director.py`.
- It respawns every `boss_respawn_sec` (600 s), so nobody needs to plan for it or gather a group.
- Its HP is `max(2000, 480 × boss_hp_multiplier × group × level)`: 2,400 for a solo player at level 20. The level-20 Star Forge Malak has 12,000-24,000.
- Its Force Ward phase calls an assault droid and a Sith trooper as guards, which makes no sense for a beast.
- No test run on record has shown it spawning. Nobody has checked that the huge `c_kraytdragon` model moves and fights in this engine.

A second limit decides the design. `tune_npc` in `coopfree.cpp` clamps any creature's max HP to 30,000, so no boss can be bigger than that today.

## Reconciliation

Already built and reused, not rebuilt:

- **World-boss slot** (`BOSS_BY_ZONE`, `_spawn_world_boss`, the tick in `_update_combat_and_spawns`): spawn, player-count HP surge, phase announcements, the ward-shatter rule (`WARD_BREAKING_ORDNANCE_SPELLS`, 2-player combos), kill rewards with the party synergy bonus, and `raids_mod.award_world_boss_rewards` (which already drops a Krayt Skull on Tatooine).
- **EVENT-1** (`GalaxyEventManager`, `mmo_events.py`):
  - the scheduled cross-shard `[EVENT ALERT]` countdown and the RCON `event start` pattern;
  - the participant record (damage, healing or soaking inside the event radius);
  - the shared victory cache, claim window and duplicate-claim refusal;
  - timeout cleanup and the `active_event` lock.
- **RAID-3**: the legendary-action cadence (3 points per 9 s cycle, `min(3, engaged players)` opportunities), the `push` effect and the krayt action table. EVENT-2 owns the krayt's numbers from now on (see below).
- **Raid telegraphs** (`RaidTelegraphEngine`, `aoe_resolve` cone, circle and ring): the venom cone and the surfacing circle.
- **COND-1**: Frightened, Poisoned (KotOR `PoisonEffect`), Knockdown for prone, and crowd-control diminishing returns on `isBossLike` targets.
- **COMBAT-2**: the save DC, `10 + level/2 + ability modifier`.
- **Rewards and progress**:
  - RAID-2's Krayt Skull trophy (`HOUSE-1`) and the vanilla Krayt Dragon Pearl item (`tat18_dragonprl`);
  - `WORLD_BOSS_UNIQUE_LOOT`;
  - BOUNTY-1's elite progress;
  - FACTION-3's apex-hunt Krayt culling;
  - the Tusken Storyteller's krayt rumour (`factions.py`).

Changed rather than duplicated:

- The 600 s respawn of the Dune Sea world boss is replaced by the hunt schedule. Every other zone keeps it.
- Ward guards become a per-boss field in `BOSS_BY_ZONE`, defaulting to today's droid and trooper. The krayt's are wraids. This also fixes the other beast bosses.
- RAID-3's krayt table: Sand Swimmer costs 2 points (SW5e's Greater Krayt), not 3.

New:

- The hunt schedule and window.
- Hide layers, a host-side HP pool made of several engine HP bars, which goes past the 30,000 cap.
- One engine op, `min_one_hp`.
- The krayt's stat conversion and its action table.

Found on the way (pre-existing, filed separately): the 30,000 HP clamp means several raid bosses never reach their designed HP:

- Star Forge at level 50 with 4 or more players (36,000+);
- Ravager (38,000+);
- Trayus (42,000+).

## Scope & Target Functions

**Phase 0: does the krayt fight in this engine?** This must pass before anything else is built.

- In a hidden 2-client game in `tat_m18aa`, run `coopsandbox spawn g_kraytdragon01`.
- Record its HP, its natural attacks (number per round and damage), and its idle, walk, attack, hit and death animations.
- Record its pathing on the Dune Sea walkmesh, and whether players can hit it and it can hit them (its hit radius against KotOR melee range).
- Capture frames from host and guest, and look at them.
- If the model cannot walk or fight, the spec falls back to a stationary krayt that turns to face its targets, with all its threat in telegraphs and melee reach. Decide this before Phase 1.

**Phase 1: the hunt (existing systems only).**

- `mmo_events.py`: a `KraytHuntManager` beside `GalaxyEventManager`, sharing its participant record, victory cache and cleanup helpers rather than copying them.
- `sandbox_cluster.py`: the galaxy-wide schedule and alerts. At T-15 min it makes sure the Tatooine Dune Sea shard is running, using the existing on-demand start.
- `sandbox_server.py`:
  - config `krayt_hunt_interval_sec` (default 14,400 s), `krayt_hunt_jitter` (0.2) and `krayt_hunt_window_sec` (1,800 s);
  - RCON `krayt start|status|stop`.
- `mmo_chat_commands.py`: `!krayt`, which shows the countdown, or the live hunt's distance, bearing and current hide layer.
- `mmo_director.py`:
  - `tat_m18aa` gets `hunt_managed`, which skips the 600 s respawn;
  - hide layers;
  - per-boss ward guards;
  - the venom cone through `RaidTelegraphEngine`, with its own recharge roll.
- `coopfree.cpp`:
  - `coopsandbox min_one_hp <obj_id> 0|1`, which calls `Creature::setMinOneHP`;
  - `tune_npc` gains an optional `[ab_bonus|-]` argument. It also gains DROID-1's `[ac_bonus|-]` if DROID-1 has not added it yet; whichever spec lands first adds it, and the other reuses it.
  - Both do nothing unless called.

**Phase 2: the full action table** (after RAID-3 and COND-1):

- the legendary actions on RAID-3's cadence;
- Frightful Presence;
- Detect;
- Swat Away's push.

## Design & Contracts

**Schedule.**

- A hunt opens every `krayt_hunt_interval_sec`, plus or minus `jitter`, so players cannot set a clock by it.
- Galaxy-wide alerts go out at 15, 5 and 1 minutes before it opens. Tatooine shards also show a tremor effect.
- When the window opens and at least one player is in the Dune Sea, the krayt surfaces at the boss anchor (the existing anchor rules, 50-95 m from the hub).
- The window runs `krayt_hunt_window_sec`. A krayt still alive at the end dives and escapes: there are no rewards, and the escape is announced galaxy-wide.
- If no player enters the Dune Sea before the window closes, the hunt is skipped and the next one is scheduled.
- Only one hunt runs at a time on the server.
- Between hunts, the Dune Sea has no world boss.

**Stats: SW5e's Greater Krayt Dragon (CR 23).** The numbers are used as they are and converted only where KotOR's scale differs.

- **Level.** CR 23 is 3 above a party of level-20 heroes. The krayt's level is the highest engaged player level + 3, kept between 20 and 50.
- **Abilities.** STR 30, DEX 10, CON 29, INT 5, WIS 15, CHA 7. These are the same d20 scale as KotOR.
- **Armour and attack.**
  - SW5e gives it AC 22 and +17 to hit, which is +3 AC and +6 attack above the CR 23 norm (AC 19, +11).
  - Converted: the engine's level-matched raid-boss AC + 3 (through DROID-1's `ac_bonus` argument) and level-matched attack + 6 (a new optional `ab_bonus` argument beside it).
- **DCs.** COMBAT-2's `10 + level/2 + modifier`, using Con for the poisons and Wis for Frightful Presence.
- **Damage.**
  - Melee is SW5e's multiattack (bite 2d10+10 plus 3d4 toxin, two claws at 2d6+10 plus 3d4 toxin), about 76 per 3 s round at level 20.
  - SW5e level-20 heroes and KotOR level-20 heroes have similar HP, so level 20 uses SW5e's numbers.
  - Above level 20, every krayt damage figure is multiplied by `level / 20`, so each hit takes the same share of a level-matched hero's HP. At level 50 that is ×2.5.
  - Phase 0 measures the template's own natural attacks, and `tune_npc`'s `dmg_mult` (up to the engine's 5.0) is set to reach the target.
- **Poison.** A failed Con save against the bite applies KotOR poison (`PoisonEffect`). Antidotes and poison immunity work as they do in vanilla.
- **No Legendary Resistance**, because SW5e lists none for the krayt. COND-1's diminishing returns stop chains of stuns and fear.

**Hide layers (the HP pool past the cap).**

- The krayt's HP is several engine HP bars, called hide layers. Layer HP = `min(30000, 15000 + 500 × (level − 20))`, which is 15,000 at level 20 and 30,000 from level 50.
- Layers = `4 + ceil(max(0, engaged − 4) / 4)`. For example, 4 at 1-4 players, 6 at 12 players and 11 at 32 players. A late joiner raises the count only while the first layer is up, the same rule as today's world-boss HP surge.
- While layers remain, `min_one_hp` is on. When the krayt's HP reaches 1, the host refills it with `sethp` and starts the next layer. On the last layer `min_one_hp` is off, and the kill counts normally.
- The boss HUD shows the current layer's HP (well under the int16 replication limit). The layer count shows in the event banner and in `!krayt`.
- **Comparison:**

  | Boss | Level 20, 4 players | Level 50, 4 players | Level 50, 32 players |
  |---|---|---|---|
  | Star Forge Malak | 24,000 | 30,000 (clamped from 36,000) | 30,000 |
  | Krayt hunt | 60,000 | 120,000 | 330,000 |

- **Target:** an 8-player group at matched level kills it in 15-25 minutes. Tune it by changing the layer count, never the damage.

**Each layer break** (the krayt's phase change):

1. The krayt roars, which is a new Frightful Presence (Phase 2).
2. It dives with Sand Swimmer, which costs no points here.
3. It resurfaces 8 s later at a telegraphed point in the arena: a 6 m circle that does surfacing damage and knocks players down.
4. While it is under the sand, wraids erupt there, one per 4 engaged players (the existing `add_tpl`).
5. The second layer break raises the existing ward as **Armoured Hide**: 80% damage reduction, wraid guards, broken by thermal or sonic ordnance or a 2-player combo (the existing shatter rule). Thermal detonators are how the vanilla krayt was beaten.

**Actions.**

- **Poisonous Saliva** (Phase 1):
  - a 27 m cone (SW5e's 90 ft), 53° wide (a 5e cone is as wide as it is long), with a 3.2 s windup;
  - 15d8 toxin × `level / 20`, plus poison on a failed Con save;
  - per RAID-3's conversion, the save becomes "get out of the cone".
  - Recharge is SW5e's: at the start of each 3 s round, roll a d6, and 5-6 readies it.
- **Legendary actions** (Phase 2, RAID-3 cadence, 3 points per 9 s cycle):
  - Detect (1): an Awareness check (d20 + level/2 + Wis modifier) against the Stealth of each stealthed player within 36 m. Players it beats are revealed.
  - Tail Attack (1): a 3 m telegraphed circle on its target, 2d8+10 × `level / 20`.
  - Swat Away (2, from SW5e's Adult Krayt):
    - a 90° 6 m cone, doing claw damage and a 4.5 m push along the walkmesh (RAID-3's `push`);
    - knockdown on a Str save failed by 5 or more.
  - Sand Swimmer (2):
    - a 4.5 m ring telegraph around the krayt; anyone inside takes 2d6+10 × `level / 20` and is knocked down;
    - it then dives and resurfaces at a telegraphed point 6 s later.
- **Frightful Presence** (Phase 2): on engage and at each layer break.
  - Range 36 m (120 ft), a Wis save against the DC, Frightened for 30 s (1 SW5e minute).
  - A new save at the end of each 3 s round.
  - A player who saves is immune for the rest of that hunt (SW5e: 24 hours).
  - COND-1's Fear diminishing returns apply.

**Arena and leash.**

- The arena is 40 m around wherever the krayt is. It chases no further than 60 m from its anchor.
- With no engaged player inside 60 m for 60 s, it dives and resurfaces at its anchor. Only the current layer refills.
- A wipe does not reset the hunt. Damage done stays done until the window closes, as with today's world boss ("zero 100%-reset cheese"). Players who die respawn and run back.

**Rewards** (EVENT-1's participation rules: damage, healing an engaged ally, or a soak within 60 m during the fight):

- Each participant gets:
  - XP and credits at twice the Star Forge Malak values for their level (7,000 XP and 5,000 credits at level 20; 13,000 and 10,000 at level 50), with today's party synergy bonus;
  - the Krayt Skull trophy;
  - one `WORLD_BOSS_UNIQUE_LOOT` roll;
  - BOUNTY-1 elite progress;
  - Tusken faction reputation (+75).
- SW5e's XP is not used: its CR 23 value (50,000) is far off KotOR's scale.
- One Krayt Dragon Pearl drops into the shared victory cache per kill, claimed by the first eligible player.
- First kill per character: the chat title "Krayt Slayer" through BOUNTY-1's titles.
- The kill is announced galaxy-wide with the participant count and fight time.

**Co-op and networking.**

- The host runs everything. Clients receive only the existing spawn, telegraph, resolve, HUD and chat messages, so the protocol does not change.
- The friend co-op path and story mode never start a hunt.
- `min_one_hp` and `ab_bonus` change nothing unless called.

## Acceptance Criteria

- Phase 0's recorded result in a hidden 2-client game: the krayt spawns, plays its animations, reaches and is reached in melee, and paths without sticking; or the stationary fallback is chosen and recorded.
- An RCON-started hunt sends galaxy-wide alerts at 15, 5 and 1 min. The krayt surfaces in `tat_m18aa`, shows a 4-layer pool for 2 players, and refills between layers without dying. It dies only on the last layer.
- Poisonous Saliva telegraphs a 27 m cone. A player who leaves it takes nothing; a player inside takes the converted damage and can be poisoned.
- The second layer break raises Armoured Hide with wraid guards, and a thermal detonator breaks it.
- An unkilled krayt escapes at the window's end with no rewards. A killed krayt pays every participant once, and a non-participant's claim on the cache is refused.
- The 600 s respawn no longer runs in `tat_m18aa`, and other zones' world bosses are unchanged.

## Negative & Edge-Case Checks

- Two hunts never overlap. An RCON `krayt start` during a live hunt is refused.
- A hunt that opens with nobody on Tatooine waits for the first arrival until the window ends, then skips cleanly with no orphaned creatures.
- A shard restart mid-hunt ends the hunt with no rewards and reschedules it. No `min_one_hp` creature survives the restart.
- The layer count never drops mid-fight, and never rises after the first layer.
- `min_one_hp` on a dead or missing object is refused. With the op never called, engine behaviour is identical to today.
- A downed player inside the venom cone takes no further damage beyond what REVIVE-1 already allows.

## Validation

- Pending:
  - Phase 0's probe record, with frames;
  - unit tests for the schedule, layer maths, recharge roll and rewards in `tests/test_galaxy_invasions.py`;
  - a C++ test for `min_one_hp`;
  - a live hidden-game hunt with Player2 test clients, start to kill, plus the escape path;
  - after the engine change, `tools/smoke_reone.py` (free and story) and `tools/friend_seat_bot_check.py`.
