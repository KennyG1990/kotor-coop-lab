# Custom Party System, 3-Tier Alignment PvP, Sanctuary Rules & OIT Particle Fix

**Date:** 2026-12-01  
**Branch:** `self-directed-build` (`kotor-coop`) / `self-directed-levelup` (`kotor-coop-player2`)

---

## 1. Honest Architecture Critique: Why Naive PvP Rules Fail in KotOR MMO

Marking every non-party player unconditionally hostile (`getIsEnemy == true`) introduces two severe gameplay regressions:
1. **Hub Spawn Camping:** Dedicated arrival hubs (`hub_plaza`) and Medbay revivals become unplayable if higher-level Dark/Light players camp entry points or farm freshly evacuated players.
2. **Accidental Raid-Boss Team Kills:** KotOR AoE Force powers (`Force Storm`, `Force Wave`, `Insanity`) automatically hit every creature treated as `getIsEnemy == true` in radius. If ungrouped same-alignment or Neutral parties cooperate on a World Boss, one `Force Wave` turns an ally raid into a bloodbath.

### Solution: 3-Tier Disposition Matrix + Sanctuary Shield

1. **Priority 1 — Custom Party Immunity:** Members sharing `customPartyOf(guestId)` always resolve `getIsFriend == true` and `getIsEnemy == false` across melee, feats, hostile Force powers, and AoE spells—overriding Light-vs-Dark alignment differences when partying together for World Bosses. `collectFactionMembers` in `script/routine/impl/main.cpp` scopes `Heal (28)`, `Cure (8)`, and `Force Aura/Valor` exclusively to custom party mates, and `coopchatsession.cpp` isolates `coopteam` (`[Party]`).
2. **Priority 2 — Sanctuary Protection:** Players inside `hq`/`sanctuary` zones, within `16.0m` of `hub_plaza`, or within a `5.0s` post-Medbay evacuation grace window cannot initiate or receive non-duel PvP attacks (`target_invalid`).
3. **Priority 3 — Light (`>= 65`) vs Dark (`<= 35`) Auto-War & Explicit Neutral Escalation:** Outside sanctuary, Light and Dark players are automatically flagged `getIsEnemy == true`. Same-alignment and Neutral non-party players start `getIsNeutral == true` (safe from accidental AoE during Boss raids), and any explicit player-targeted attack (`coopattack`, `coopfeat`, or hostile single-target `cooppower`) invokes `reputes.triggerPartyPvp(actorId, targetId)` to flip both full parties into active PvP.

---

## 2. Implemented Surfaces

### C++ Engine (`kotor-coop-player2`)
- `reputes.h` / `reputes.cpp`: `setPvpGuest`, `setCustomParty`, `sameCustomParty`, `setSanctuaryProtected`, `setFfaPvp`, `triggerPartyPvp`, `clearPvpHostilityFor`, `clearAllPvpHostility`, and updated `getIsEnemy`/`getIsFriend`/`getIsNeutral`.
- `coopcommand.cpp`: Free Mode guest PvP bypass on `creature->isPuppet()` paired with same-party & sanctuary guards plus `triggerPartyPvp` escalation.
- `script/routine/impl/main.cpp`: Custom-party scoping inside `collectFactionMembers`.
- `coopchatsession.cpp`: Free Mode `ChatChannel::Team` (`coopteam`) scoped by `customPartyOf(guestId)`.
- `coopfree.cpp`: `coopsandbox set_alignment`, `coopsandbox party <set|clear|clear_all>`, and `coopsandbox pvp <sanctuary|ffa|hostile|peace|status>`.
- `engine.h` / `engine.cpp` & `game.cpp`: `capturebg <path> <frames> [stride] | status | stop` non-blocking frame capture and `camera free|third`.
- `emitter.cpp`, `glsl/f_oit_particles.glsl`, `glsl/f_oit_model.glsl`: Fixed OIT black-square / dark-slate billboard occlusion (`Texture::Blending::Additive` routed as `Lighten`, dark RGB8 particle corner discard/alpha feathering, and dynamic non-static empty-texel guard on Step F6 glass refraction).

### Python Dedicated Server & Tests (`kotor-coop`)
- `kotor_player2/sandbox_server.py`: `!party [status|create|invite|accept|leave|kick]` (4-player cap), `!rally [teammate]` (party-only +45% heal within 22m, 20s CD), `!align [light|dark|neutral|0..100]`, `!pvp [on|off|status]`, `!peace`, party synergy XP/credit sharing (`+12%` per mate up to `+36%`), Medbay 5s sanctuary grace, and Outlaw Bounties (`+150 cr` per non-war gank claimed on defeat).
- `tests/test_sandbox_server.py`: `SandboxPartyAndPvpTests` covering party lifecycle, sanctuary boundary, alignment sync, `!rally` cooldown/isolation, synergy rewards, and outlaw bounty claims.
- `tools/mmo_party_pvp_video_harness.py`: 1-server 4-client headless OpenGL verification & FFmpeg H.264 multi-POV encoding harness.
