# Adversarial Audit, Breakage Fixes & MMO QoL Pass (`2026-12-01`)

## 1. Objective
Adversarially stress-test the highest-risk subsystems across the 16-player multi-shard KotOR sandbox, C++ tactical AI, faction/trial progression, launcher persistence, and player quality-of-life (QoL) commands — deliberately trying to break chat parsing, shard round-trips, rival checks, character sheets, Force combos, and respawn/cleanup timers, fixing every uncovered bug in C++ and Python, and certifying everything live.

---

## 2. Uncovered Bugs & Fixes Applied (`11` Real Defects Fixed)

### Engine / C++ (`kotor-coop-player2`)
1. **Client `baseFp` Clamped to `40` After Jedi/Sith Ascension (`src/libs/game/coopprogress.cpp`):**
   - `applyCoopCharacterSheet` previously ignored `sheet.baseFp` when restoring `maxForcePoints`, capping Force-Sensitive clients around `40 + modifier` instead of honoring `+60..+150` faction perks.
   - **Fix:** Preserve `wantFp = std::max(sheet.baseFp, sheet.hasFeat(ForceSensitive) ? 40 : 0)`. Live client `coopsheet` now reports `maxForce >= 60` (`61` verified live at Lv 8 Padawan).
2. **`coopsandbox grant` Accepted Invalid/Missing Item Blueprints (`src/libs/game/coopfree.cpp`):**
   - Invalid or non-existent ResRefs passed to `coopsandbox grant` were not checked against `gffs.get(..., ResType::Uti)` before adding to inventory.
   - **Fix:** Validate `validItemResRef` + `ResType::Uti` lookup; invalid/missing templates are skipped into `out["skipped"]` cleanly without poisoning character bags.
3. **TacticalAI Missed `combo:exploit_cc` When Clustered Ally Was Stunned (`src/libs/game/tacticalbrain.cpp`):**
   - `4a` AoE Force Storm / Death Field follow-ups only checked `target->disabled`, ignoring a disabled/debuffed companion standing inside `kClusterRadius (5.5m)` when the primary target saved.
   - **Fix:** Added `countDisabledOrDebuffedInCluster(...)` (`+14.0f` target score bias for disabled/debuffed targets and cluster-wide `4a` trigger when `organicClusterAll >= 2`).
4. **Live `EffectType` Horror/Fear & `Plague` Sub-Ticks Were Invisible to `TacticalBrain` (`src/libs/game/tacticalbrain.cpp`):**
   - Live playtesting showed KotOR scripts often apply `EffectType::Frightened` / `EffectType::Confused` or periodic `Poison`/`Disease`/`AbilityDecrease` sub-ticks with `eff.spellId == UINT32_MAX`.
   - **Fix:** Added `EffectType::Frightened` & `EffectType::Confused` to `isDisabledCreature` and added `isDebuffedCreature` checking all debuff `EffectType` variants directly in `populateActor`.
5. **Multi-Buff Raid Bosses Stalled 4 Straight Rounds Self-Buffing & Looped `Plague` (`include/reone/game/tacticalbrain.h`, `src/libs/game/tacticalbrain.cpp`):**
   - Live fight telemetry (`rounds: 12`, `combos: 0`) revealed bosses spent Rounds 1–4 chaining `20, 17, 40, 22` (`buff:opener`) while heroes took melee hits, then repeated `Plague (38)` on targets that saved.
   - **Fix:** Paced `buff:opener` (`(state.roundCount - state.lastBuffRound) >= 3`) so bosses pivot straight to `combo:aoe_cc` / `combo:exploit_cc` on Round 2+, and guarded `4c. combo:debuff_setup` per-target (`lastDebuffTargetId` / `lastDebuffRound < 3`) so saves fall through to direct Force strikes (`ForceStorm` / `Lightning`).

### Server / Python (`kotor-coop`)
6. **1–2 Character Faction Substring False Matches (`kotor_player2/factions.py`):**
   - `resolve_faction('e')` or `'a'` matched arbitrary substrings (`jedi_order`). Required `len(clean) >= 3` before substring fallback.
7. **Multi-Shard `players.json` Clobber & Missing Arrival Refresh (`kotor_player2/sandbox_server.py`):**
   - Departed travelers remained cached in Shard A's `self.players`; Shard A never reloaded from disk on return transfers and unconditionally overwrote disk `players.json`.
   - **Fix:** Track `_dirty_players` + `_active_guest_names`, evict departed travelers cleanly on `redirect_guest`/`_travel_to_zone`, reload player records from shared disk on arrival, and selectively merge dirty/active records under `shared_players_lock`.
8. **100-Line Chat Ring-Buffer Replay Storm, Prefix Collision & Missing Trial Rival Guard (`kotor_player2/sandbox_server.py`):**
   - `< 100` index slicing broke at `99 -> 100` (`coopchat 100` cap) and `seen_chat_tail[-20:]` replayed all 100 lines when `>= 21` chat lines arrived in one tick. Additionally, `!joined` matched `!join`, and `!jedi`/`!sith` bypassed rival conflict checks.
   - **Fix:** Exact suffix-prefix `seen_chat_window` overlap delta, exact `vlow` verb matching with unknown-command hints, and `check_join_conflicts` inside `_handle_trial_request`.
9. **Orphaned Trial & Hidden Quest Champions After Disconnect / `!travel` (`kotor_player2/sandbox_server.py`):**
   - Traveling away, defecting, or disconnecting left personal Trial/Hidden champions standing indefinitely in `danm14aa`.
   - **Fix:** Added `_despawn_personal_champion`, cleanup on `!travel` / `redirect_guest` / `!abandon`, `>15s` disconnect reaper, and `300s` expiry timeout. Also swapped `SpeedMastery(37)` off the Raid Boss spell list in favor of `ResistColdHeatEnergy(40)` + `ForceMind(22)`.
10. **`launcher_app.py` Dropped Server Tuning Flags & Countdown Boss Phase Numbering (`sandbox_cluster.py`, `sandbox_server.py`, `launcher_app.py`):**
    - Forwarded `patrol_respawn_sec`, `npc_respawn_sec`, `boss_hp_multiplier`, `public_host`, and `idle_shard_ttl_sec` in `start_sandbox_server`, and aligned `!status`/`write_status` to human boss phases (`1..4`) via `_boss_human_phase()`.
11. **Travel Alias & `!unstuck` Sanctuary UX (`sandbox.py`, `sandbox_server.py`):**
    - Added friendly `ZONE_ALIASES` / `resolve_zone(query)` (e.g. `jedi enclave` -> `danm13`, `sith academy` -> `korr_m35aa`, `hidden beks` -> `tar_m11aa`, `dantooine` -> `danm14aa`), and fixed `!unstuck` to rescue back to `hub_plaza` sanctuary by default (rather than back into `frontier_camp` mob packs).

---

## 3. Player Quality-of-Life Commands Added
- `!travel <zone_id | friendly name>` — Supports aliases (`!travel jedi enclave`, `!travel sith academy`, `!travel hidden beks`, `!travel dantooine`, etc.).
- `!zones [filter]` — Lists installed shards/planets or filters by tag (`!zones hq`, `!zones taris`).
- `!where` / `!radar` — Reports current zone, district, and compass bearings + distances to nearest live camp, patrolling squad, unlooted chest, and HQ/mentor NPCs.
- `!boss` — Reports World Boss name, current `P{phase}/{total}`, HP percentage, compass bearing/distance, or respawn timer.
- `!rest` — Sanctuary-gated recovery inside `hub_plaza` (`<= 16m`, out of combat; `30s` cooldown) restoring HP/FP and packing a spare Medpac.
- `!unstuck [local]` — Emergency recall back to `hub_plaza` sanctuary (`15s` cooldown; refuses mid-Medbay-evacuation).
- `!abandon` — Abandons active bounty/faction/hidden quests and cleanly despawns active personal Trial/Hidden champions.

---

## 4. Honest Notes & Intentional Constraints Discovered Live
- **Guest Anti-Spam Chat Limiter (`CoopChatPolicy`):** The engine's host policy intentionally enforces `5` chat messages per `5.0s` per guest (`sender != 0`). Rapid bursts above 5 commands within 5 seconds are dropped server-side (`ChatVerdict::RateLimited`). Long-term QoL improvement could exempt recognized `!` commands from rate-limiting or surface a client feedback toast when rate-limited.
- **No Unattended AFK Invulnerability in `frontier_camp`:** Guests round-robined into `frontier_camp` (`camp` zones outside `hub_plaza`) can be attacked by camp packs if idle (`[DOWNED]` -> `3s` Medbay evac).

---

## 5. Verification Summary
- **C++ GoogleTests:** `339 / 339` passed (`5665 ms`), including `8 / 8` `TacticalBrain` suites covering cluster combos, multi-buff pacing, and repeat-debuff prevention.
- **Python Test Suite (`pytest`):** `33 / 33` passed (`12.64s`) across `test_factions.py`, `test_sandbox_server.py`, `test_sandbox.py`, `test_launcher_preflight.py`, and `test_launcher_server.py`.
- **Live 2-Shard 2-Client Harness (`tools/mmo_adversarial_qol_harness.py`):** `4 / 4` passed (`exit 0`, zero leftover engine processes):
  1. Guest flood limiter (`accepted_flood: 5` of 20), 105-line host chat ring-buffer wrap (`ring_len: 100`), command fuzzing (`bogus_1: 1`, `bogus_2: 1`, `join_x_rejected: true`), zero replay/crashes.
  2. Multi-shard round-trip (`!travel hidden beks` -> join `hidden_beks` -> concurrent Gateway XP write -> `!travel dantooine`) preserved `hidden_beks` (`rep: 100`) without `players.json` clobber.
  3. Rival conflict guard blocked `!jedi` while in `the_exchange`, `!abandon` cleaned up Trial Champion `#661`, `#665` Trial granted Padawan with client `coopsheet` `maxForce: 61 >= 60`.
  4. QoL suite (`!zones hq`, `!boss`, `!where`, negative & positive `!rest`, `!unstuck`) + 2-hero clustered `Exiled Dark Master` fight (`2008` maxHP, `rounds: 3`, `force_casts: 3`, `combos: 2`, `reasons: ["buff:opener", "combo:exploit_cc"]`, `spells: [20, 25]`, `no_speed_mastery: true`, `one_shot: false`, `shots_ok: true`).
