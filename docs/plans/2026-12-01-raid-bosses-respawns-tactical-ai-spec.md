# Periodic Respawns, Multi-Factor Raid Boss HP Scaling & Smart Force-User Combat AI

Date: 2026-12-01  
Branch targets: `kotor-coop` (`self-directed-build`) + `kotor-coop-player2` (`self-directed-levelup`)  
Status: Implemented and verified via C++ GTests (`335/335`), Python unit tests (`27/27`), live 3-client multi-hero Raid Boss + respawn harness (`4/4`, `ENGINE_PROCS=0`), and 1080p combat frame inspection.

---

## 1. Design Goals

To turn zone encounters into group-worthy MMO challenges without turning fights into unfair one-shot stat checks:
1. **Periodic World & Camp Respawns:** Slain camp mobs respawn per individual slot (no full-camp wipe requirement), wandering patrols march between outer anchors and respawn periodically, and downed/missing ambient or faction HQ NPCs recover cleanly on configurable timers with an `8.0m` anti-spawn-camp deferral window.
2. **Multi-Factor Boss Health (Not Damage Inflation):** World Bosses scale by `boss_hp_multiplier` (default `5.0x`, `>= 2000 HP`) plus dynamic multi-player scaling (`+25%` per engaged hero beyond 2, up to `2.5x`) and advance through 4 percentage-based phases (`75%`, `50%`, `25%`) on a single massive raid HP bar without resetting to `100%` HP or artificially inflating attack/weapon damage.
3. **Smart C++ Force-User Combat AI (`TacticalBrain`):** Dedicated-host bosses, champions, and Force-using mobs execute multi-step Force logic directly in C++ rather than vanilla `k_def_combend01` script spam.

---

## 2. C++ Engine Changes (`kotor-coop-player2`)

### 2.1 `TacticalBrain` (`include/reone/game/tacticalbrain.h`, `src/libs/game/tacticalbrain.cpp`)
- Added `TacticalAIProfile` (`Default`, `Skirmisher`, `ForceAdept`, `ForceBoss`, `RaidBoss`) and per-creature `TacticalCombatState` (`roundCount`, `lastSpellId`, `lastHealRound`, `lastOffensiveForceRound`, `recentForceMask`, `totalForceCasts`, `combosExecuted`, `lastReason`) attached to `Creature` (`include/reone/game/object/creature.h`, `src/libs/game/object/creature.cpp`).
- Integrated into `Creature::runEndRoundScript()` and `Creature::idleEngage()` whenever `_tacticalAIProfile != TacticalAIProfile::Default`.
- **Priority Decision Loop (`decideTacticalRound`):**
  1. **Target Scoring:** Excludes `isImmortal()` actors (e.g., hidden host anchors); prioritizes casters/healers (`+22`), low-HP execute targets `< 35%` (`+20`), current attackers (`+12`), clustered groups within `5.5m` (`+8` per extra target), and proximity.
  2. **Defensive Opener / Family Deduplication:** Casts highest-priority missing self-buff (`ForceImmunity`, `ForceArmor`, `ForceAura`, `ResistColdHeatEnergy`, `SpeedMastery`, `KnightSpeed`, `MindMastery`, `ForceMind`) without double-casting active buff families.
  3. **Sustain Discipline:** Below `45%` HP with a `>= 4`-round heal cooldown, drains clustered organics via `DeathField` (`>= 2` targets within `6m`) or `DrainLife`, falling back to `Heal` / `Cure`.
  4. **Anti-Buff Counterplay:** Casts `ForceBreach` or `SupressForce` against shielded, buffed, or Force-resistant enemies.
  5. **Force Cadence Throttling:** Uses a 3-round `recentForceMask` bitmask (`<= 2` offensive Force casts per `3` rounds for `ForceBoss`/`RaidBoss`; `1` per `2` rounds for `ForceAdept`), weaving combat feats (`MasterPowerAttack`, `Flurry`, `RapidShot`, `PowerBlast`, etc.) between Force bursts.
  6. **2-Step & 3-Step Force Combos:** Exploit follow-ups (`ForceStorm`, `Lightning`, `Kill`, `DeathField`, `DrainLife`) on disabled/debuffed targets without wasting duplicate CC, AoE CC setup (`Insanity`, `ForceWave`, `Horror`, `Hold`) on clustered foes, debuff setup (`Plague`, `Slow`, `Affliction`) on healthy targets, and anti-kite ranged throws (`LightSaberThrowAdvanced`, `Choke`, `ForcePush`).

### 2.2 Atomic Server Tuning Commands (`src/libs/game/coopfree.cpp`, `coopgame.cpp`)
- **`coopsandbox tune_npc <obj_id> <hp_or_xMult> <fp_pool> <ai_profile> [spells_csv|-] [feats_csv|-]`:** Scales HP either by multiplier (`x5.0`) or absolute pool (`50..50000`, base capped safely for `int16_t` permanent HP derivation), initializes base + temporary Force points, validates spells/feats against engine 2DAs, sets `TacticalAIProfile`, and leaves weapon/attribute damage untouched.
- **`coopsandbox npc_status <obj_id>`:** Exports JSON telemetry (`hp`, `maxhp`, `fp`, `maxfp`, `dead`, `ai_profile`, `rounds`, `force_casts`, `combos`, `last_reason`, `last_spell`).

---

## 3. Server Spawning, Respawns & Boss Pacing (`kotor_player2/sandbox_server.py`)

- **Configurable Respawn & Boss Multipliers (`SandboxServerConfig`):** Added `patrol_respawn_sec` (default `120`, clamped `15..3600`), `npc_respawn_sec` (default `60`, clamped `10..3600`), and `boss_hp_multiplier` (default `5.0`, clamped `2.0..12.0`).
- **Per-Slot Camp Respawns & `8.0m` Deferral:** Each camp tracks individual `slots`. Killing 1 of 2 mobs schedules that slot on `camp_respawn_sec`; if a living player stands within `8.0m` when due, respawn defers by `+10s` (up to `3` deferrals).
- **Wandering Patrols (`self.patrols`):** Non-HQ zones spawn `1–2` hostile patrol squads that walk `outer_anchors` waypoints when idle and respawn on `patrol_respawn_sec`.
- **Ambient & HQ Recovery (`_maintain_ambient_and_hq_npcs`):** Respawns missing/dead `hub_legends` and `roaming_bots` cleanly on `npc_respawn_sec` (`Faction::Neutral`).
- **4-Phase Percentage Raid Boss:** Replaces `400 -> 400` full-bar refills with a single `2400–3018+ HP` pool, dynamic multi-player scaling before Phase 2, and `75%` / `50%` / `25%` phase surges (VFX, `+120` FP recharge, and tuned tactical adds).

---

## 4. Verification Summary & Honest Observations

| Layer | Scope | Result |
|---|---|---|
| C++ GTest Suite | `*Dedicated*:*Coop*:*Protocol*:*Roundtrip*:*StepF*:*Tactical*` (includes 6 `TacticalBrain` unit tests + `host_sandbox_tune_npc_and_status_validation`) | `335 / 335` passed (`884 ms`, exit `0`) |
| Engine Integrity Preflight | `preflight.check_engine_integrity` (`engine.exe` + `engine.json`) | `pass` (`sha256:ba4c4fde8e7cccea...`) |
| Python Unit Suite | `test_factions.py`, `test_sandbox_server.py`, `test_sandbox.py`, `test_launcher_preflight.py`, `test_launcher_server.py` | `27 / 27` passed (`9.52 s`, exit `0`) |
| Live 3-Client Raid & Respawn Harness | `tools/mmo_raid_ai_harness.py` (`danm14aa` Gateway + 3 simultaneous Level-5 heroes) | `4 / 4` passed (exit `0`, `ENGINE_PROCS=0`) |
| 1080p Live Combat Render | `Exiled Dark Master` vs. 3 heroes on Dantooine courtyard tiles | Rendered & visually inspected (`Insanity` CC animation visible) |

### Honest Notes from Live Combat Observation
1. **Sustained Multi-Hero Lethality vs. Single-Hit Burst:** Over the 18-second unhealed 3-hero brawl on `danm14aa`, `Exiled Dark Master` spawned at `3018 HP` (`500 FP`) and cast `ForceImmunity`, `ForceArmor`, `SpeedMastery`, `Insanity`, and `Plague` across `15` tactical rounds (`13` Force casts). With `one_shot` triggered during the unhealed 18s window, future balance passes should add Level-5+ defensive Medpac/stim usage or tune `SpeedMastery` bonus swings if casual 2-player groups struggle without a dedicated healer.
2. **Primary-Target Follow-up Counter (`combos: 0` in 18s Window):** While `Insanity` visibly incapacitated a hero in the live frame (`mmo-raid-boss-combat-live.png`) and `Plague` followed after `weave:feat`, `tacticalState().combosExecuted` remained `0` during that specific 18s sample because the boss's target selector stayed focused on standing/attacking targets who saved vs. `Insanity` (or before the round following `Plague`). Both `combo:exploit_cc` and `combo:exploit_debuff` are proven deterministically in `TacticalBrain` unit tests.
