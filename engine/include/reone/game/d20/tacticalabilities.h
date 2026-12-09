/*
 * Copyright (c) 2026 The reone project contributors
 *
 * This program is free software: you can redistribute it and/or modify
 * it under the terms of the GNU General Public License as published by
 * the Free Software Foundation, either version 3 of the License, or
 * (at your option) any later version.
 *
 * This program is distributed in the hope that it will be useful,
 * but WITHOUT ANY WARRANTY; without even the implied warranty of
 * MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
 * GNU General Public License for more details.
 *
 * You should have received a copy of the GNU General Public License
 * along with this program.  If not, see <https://www.gnu.org/licenses/>.
 */

#pragma once

#include <memory>
#include <string>
#include <utility>
#include <vector>

namespace reone {

namespace game {

class Creature;
class CreatureAttributes;
class Game;
class Object;
class Spell;

/**
 * Runtime Star Wars d20 / SW5e tactical combat maneuvers (`COMBAT-1`) and
 * Force powers / Lv 25-50 capstones (`FORCE-1`) injected into `spells.2da`
 * at rows 300..311 without modifying any retail game files.
 */
namespace tactical_abilities {

constexpr int kTacticalRoll = 300;
constexpr int kSuppressingFire = 301;
constexpr int kSunderingStrike = 302;
constexpr int kTauntRally = 303;
constexpr int kTutaminis = 304;
constexpr int kForcePull = 305;
constexpr int kForceRepulse = 306;
constexpr int kForceStep = 307;
constexpr int kBattleStrike = 308;
constexpr int kForceLightsabers = 309;
constexpr int kDarkRegenerate = 310;
constexpr int kVoidDrain = 311;

constexpr int kFirstAbility = kTacticalRoll;
constexpr int kLastAbility = kVoidDrain;

constexpr int kMaxSunderPenalty = 4;
constexpr int kMaxForceBlades = 3;
constexpr float kTutaminisAbsorbFraction = 0.65f;
constexpr float kTutaminisFpReturnFraction = 0.50f;
constexpr float kBossTauntWindowSec = 18.0f;

struct AbilityExecResult {
    bool ok {false};
    std::string reason;
};

inline bool isCustomAbility(int spellId) {
    return spellId >= kFirstAbility && spellId <= kLastAbility;
}

inline bool isForceAbility(int spellId) {
    return spellId >= kTutaminis && spellId <= kVoidDrain;
}

int abilityFromName(const std::string &name);
const char *abilityName(int spellId);
float cooldownSeconds(int spellId);

bool isTutaminisDamageFlags(int damageFlags);

/**
 * Compute `{damagePrevented, fpRestored}` for one incoming Energy/Force hit
 * under active Tutaminis, strictly capping FP restored at `remainingFpBudget`
 * and `maxFp - currentFp`.
 */
std::pair<int, int> computeTutaminisAbsorption(
    int incomingDamage,
    int remainingFpBudget,
    int currentFp,
    int maxFp);

/** Diminishing taunt durations against boss enemies (`4s -> 2s -> 0s` immune). */
float computeBossTauntDuration(bool isBoss, int recentBossTauntCount);

/** Wave 2 abilities due to `attributes` based on class, level, and alignment. */
std::vector<int> abilitiesDue(const CreatureAttributes &attributes, int goodEvil);

bool isBossLike(const Creature &creature);

/** Resolve lightsaber model resref for orbiting Force Lightsabers, ignoring blasters/vibroblades. */
std::string resolveForceBladeModelName(const Creature &creature);

AbilityExecResult executeCustomAbility(
    Game &game,
    Creature &caster,
    const std::shared_ptr<Object> &target,
    const Spell &spell,
    bool cheat = false);

} // namespace tactical_abilities

} // namespace game

} // namespace reone
