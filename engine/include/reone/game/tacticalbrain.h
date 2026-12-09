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

#include <cstdint>
#include <string>
#include <vector>

#include <glm/vec3.hpp>

#include "reone/game/types.h"

namespace reone {

namespace game {

class Creature;
class Game;

namespace tactical {

enum class TacticalAIProfile : uint8_t {
    Default = 0,
    Skirmisher = 1,
    ForceAdept = 2,
    ForceBoss = 3,
    RaidBoss = 4
};

TacticalAIProfile parseTacticalAIProfile(const std::string &name);
const char *tacticalAIProfileName(TacticalAIProfile profile);

struct TacticalCombatState {
    int roundCount {0};
    int lastSpellId {-1};
    int lastHealRound {-100};
    int lastBuffRound {-100};
    int lastDebuffRound {-100};
    uint32_t lastDebuffTargetId {0};
    int lastOffensiveForceRound {-100};
    uint32_t recentForceMask {0}; /**< Bit 0 = last round used offensive Force, bit 1 = two rounds ago, etc. */
    int totalForceCasts {0};
    int combosExecuted {0};
    std::string lastReason;
};

struct TacticalActor {
    uint32_t id {0};
    glm::vec3 position {0.0f};
    int hitPoints {0};
    int maxHitPoints {1};
    bool droid {false};
    bool immortal {false};
    bool caster {false};
    bool disabled {false};
    bool immuneStun {false};
    bool debuffed {false};
    bool buffed {false};
    bool forceResistant {false};
    bool shielded {false};
    uint32_t target {0};
    std::vector<int> activeSpells;

    float hpRatio() const {
        return maxHitPoints > 0 ? static_cast<float>(hitPoints) / static_cast<float>(maxHitPoints) : 0.0f;
    }

    bool hasActiveSpell(int spellId) const;
};

struct TacticalSpellInfo {
    SpellType type {SpellType::All};
    int forceCost {10};
    float range {15.0f};
    bool hostile {false};
};

struct TacticalView {
    TacticalActor self;
    TacticalAIProfile profile {TacticalAIProfile::Default};
    int forcePoints {0};
    float attackRange {2.5f};
    bool ranged {false};
    uint32_t forcedTauntTargetId {0};
    std::vector<TacticalActor> enemies;
    std::vector<TacticalActor> allies;
    std::vector<TacticalSpellInfo> knownSpells;
    std::vector<FeatType> knownFeats;
};

enum class TacticalDecisionKind {
    None,
    Attack,
    CastSpell,
    UseFeat
};

struct TacticalDecision {
    TacticalDecisionKind kind {TacticalDecisionKind::None};
    uint32_t targetId {0};
    SpellType spell {SpellType::All};
    FeatType feat {FeatType::Invalid};
    std::string reason;
    bool isComboFollowup {false};
};

TacticalDecision decideTacticalRound(const TacticalView &view, TacticalCombatState &state);
void runTacticalCombatRound(Game &game, Creature &creature);

} // namespace tactical

} // namespace game

} // namespace reone
